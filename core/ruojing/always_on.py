"""Durable, bounded schedules; executions use the same recoverable team as interactive work."""
import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .events import now
from .library import LibraryConflict
from .reports import Reports
from .report_outbox import ReportOutbox
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import _write_json, new_id, safe_join
from .submissions import RunInput

TERMINAL = {"completed", "failed", "incomplete", "cancelled"}
DREAM_CHECK_SECONDS = 60
logger = logging.getLogger(__name__)


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


class ScheduleInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=80)
    task: RunInput
    start_at: datetime
    interval_seconds: int = Field(0, ge=0, le=604800)
    max_runs: int = Field(1, ge=1, le=1000)

    @field_validator("start_at")
    @classmethod
    def timezone_required(cls, value):
        if value.tzinfo is None:
            raise ValueError("执行时间必须包含时区")
        return value.astimezone(timezone.utc)

    @field_validator("interval_seconds")
    @classmethod
    def minimum_interval(cls, value):
        if 0 < value < 60:
            raise ValueError("重复任务间隔至少 60 秒；0 表示仅执行一次")
        return value


class SchedulePatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    enabled: bool
    expected_version: int = Field(ge=1)


class AlwaysOn:
    def __init__(self, services, gateway):
        self.services, self.gateway = services, gateway
        self.storage = services.storage
        self.reports = Reports(self.storage)
        self.report_outbox = ReportOutbox(self.storage, self.reports)
        self.dream_checked = {}
        self.worker = None
        self.lease = None
        self.last_error = ""
        self.last_tick_at = None

    def path(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "automations.json")

    def list(self, pid):
        path = self.path(pid)
        return json.loads(path.read_text("utf-8")) if path.exists() else []

    def persist(self, pid, jobs):
        _write_json(self.path(pid), jobs)
        self.services.bus.publish("workspace.schedule", pid, {})

    def create(self, pid, body: ScheduleInput):
        with self.storage._lock:
            jobs = self.list(pid)
            if len(jobs) >= 50:
                raise ValueError("每个工作空间最多 50 个常驻任务")
            # Validate referenced skills/team before saving; does not invoke a model.
            project = self.storage.get_project(pid)
            self.services.context_snapshot(project, body.task.prompt, body.task.skill_ids,
                                           role=body.task.role, knowledge_enabled=body.task.knowledge_enabled)
            if body.task.team_id:
                self.services.library.team_snapshot(body.task.team_id, project["engine"])
            if body.task.mode == "expert" and body.task.role not in self.services.roles:
                raise ValueError("请选择有效的专家")
            if body.task.mode == "auto" and body.task.role:
                raise ValueError("指定专家时请使用单专家模式")
            job = dict(id=new_id("sched"), project_id=pid, name=body.name, task=body.task.model_dump(),
                       interval_seconds=body.interval_seconds, max_runs=body.max_runs if body.interval_seconds else 1,
                       enabled=True, version=1, created_at=now(), next_run_at=body.start_at.isoformat(),
                       run_count=0, active_run_id=None, last_run_id=None, pending=None,
                       last_status="scheduled", last_error="", history=[])
            self.persist(pid, [*jobs, job])
            return job

    def patch(self, pid, identity, body: SchedulePatch):
        with self.storage._lock:
            jobs = self.list(pid)
            job = next((j for j in jobs if j["id"] == identity), None)
            if job is None:
                raise KeyError(identity)
            if job["version"] != body.expected_version:
                raise LibraryConflict("常驻任务状态已变化，请刷新后操作")
            if body.enabled and job["run_count"] >= job["max_runs"]:
                raise ValueError("该任务已达到执行次数上限，请新建任务")
            job.update(enabled=body.enabled, version=job["version"] + 1, last_error="")
            self.persist(pid, jobs)
            return job

    def delete(self, pid, identity, version):
        with self.storage._lock:
            jobs = self.list(pid)
            job = next((j for j in jobs if j["id"] == identity), None)
            if job is None:
                raise KeyError(identity)
            if job["version"] != version:
                raise LibraryConflict("常驻任务状态已变化，请刷新后操作")
            if job["active_run_id"]:
                raise ValueError("请先结束关联运行，再移除常驻任务")
            if job["pending"]:
                # A claim may have been persisted before a crash that also saved
                # its run. Never delete that claim until its run has settled.
                identity_key = self.gateway.identity(pid, "automation", job["pending"]["request_id"])
                try:
                    pending_run = self.gateway.team.get(identity_key)
                except KeyError:
                    pending_run = None
                if pending_run and pending_run["status"] not in TERMINAL:
                    raise ValueError("请先结束关联运行，再移除常驻任务")
            self.persist(pid, [j for j in jobs if j["id"] != identity])

    def start(self):
        if self.worker:
            return
        try:
            self.lease = RunLease(self.storage.root.parent / "runtime" / "always-on")
        except RecoveryRequired:
            self.last_error = "另一个核心进程正在调度"
            return
        self.worker = asyncio.create_task(self._loop(), name="workspace-always-on")

    async def close(self):
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None
        if self.lease:
            self.lease.close()
            self.lease = None

    async def _loop(self):
        while True:
            try:
                self.tick()
            except (OSError, ValueError, KeyError):
                self.last_error = "调度存储暂不可用，已保留任务，稍后重试"
                logger.exception("Workspace scheduler tick failed")
            await asyncio.sleep(5)

    def tick(self, stamp=None):
        stamp = stamp or datetime.now(timezone.utc)
        self.last_tick_at = stamp.isoformat()
        failures = 0
        for project in self.storage.list_projects():
            pid = project["id"]
            try:
                self._project_tick(pid, stamp)
                self._dream_tick(pid, stamp)
            except (OSError, ValueError, KeyError):
                # One disconnected project must not starve other workspaces.
                failures += 1
                logger.exception("Workspace schedule unavailable: %s", pid)
        self.last_error = f"{failures} 个项目的调度记录暂不可用，请检查磁盘与项目目录；其余项目继续执行" if failures else ""

    def _project_tick(self, pid, stamp):
        with self.storage._lock:
            jobs = self.list(pid)
            for job in jobs:
                if job["active_run_id"]:
                    run = self.gateway.team.get(job["active_run_id"])
                    status = run["status"]
                    if status in TERMINAL:
                        job.update(active_run_id=None, last_status=status, last_error=run.get("error", ""))
                        if status != "completed" or job["run_count"] >= job["max_runs"]:
                            job["enabled"] = False
                        self.report_outbox.enqueue(pid, job, run, stamp)
                        job["history"] = [*job["history"], dict(run_id=run["id"], status=status, at=now(), report=None)][-50:]
                        job["version"] += 1
                        self.persist(pid, jobs)
                    elif status in {"interrupted", "awaiting_approval"} and job["last_status"] != status:
                        job.update(enabled=False, last_status=status, last_error="请在制作记录中处理该运行，再恢复常驻任务",
                                   version=job["version"] + 1)
                        self.report_outbox.enqueue(pid, job, run, stamp)
                        self.persist(pid, jobs)
                    continue
                if not job["enabled"] or job["run_count"] >= job["max_runs"]:
                    continue
                if not job["pending"] and utc(job["next_run_at"]) > stamp:
                    continue
                # Do not build an unbounded queue behind a long task or a pending approval.
                if not job["pending"] and self.storage.has_active_runs(pid):
                    continue
                if not job["pending"]:
                    job["pending"] = dict(request_id=f"{job['id']}:{job['run_count'] + 1}", at=stamp.isoformat(),
                                          task=job["task"])
                    job["version"] += 1
                    self.persist(pid, jobs)  # Claim occurrence before submitting it.
                pending = job["pending"]
                try:
                    run = self.gateway.submit(pid, RunInput.model_validate(pending["task"]), channel="automation",
                                              request_id=pending["request_id"])
                except (ValueError, KeyError, RecoveryRequired) as error:
                    job.update(enabled=False, last_status="blocked", last_error=str(error), version=job["version"] + 1)
                    self.persist(pid, jobs)
                    continue
                job.update(active_run_id=run["id"], last_run_id=run["id"], pending=None,
                           run_count=job["run_count"] + 1, last_status=run["status"], last_error="",
                           version=job["version"] + 1,
                           next_run_at=(stamp + timedelta(seconds=job["interval_seconds"])).isoformat())
                self.persist(pid, jobs)

            def settled(entry):
                job = next((item for item in jobs if item["id"] == entry["schedule_id"]), None)
                if job:
                    if job["last_run_id"] == entry["run_id"] and job["last_status"] == entry["status"]:
                        job["last_report"] = entry["name"]
                    for record in job["history"]:
                        if record["run_id"] == entry["run_id"] and record["status"] == entry["status"]:
                            record["report"] = entry["name"]
                    job["version"] += 1
                    self.persist(pid, jobs)
                self.services.bus.publish("workspace.report", pid, entry)

            self.report_outbox.deliver(pid, stamp, settled)

    def _dream_tick(self, pid, stamp):
        last = self.dream_checked.get(pid)
        if last and (stamp - last).total_seconds() < DREAM_CHECK_SECONDS:
            return
        self.dream_checked[pid] = stamp
        if not self.services.settings.get("memory.enabled", True):
            return
        if not self.services.workspaces.get(pid).get("auto_dream", True):
            return
        # 只在项目空闲时整理：运行中、待确认或待恢复的项目不动它的记忆。
        if self.storage.has_active_runs(pid):
            return
        batch = self.storage.memory.idle_dream(pid, stamp)
        if batch and batch["changes"]:
            self.services.bus.publish("project.memory", pid, {"dream": batch["id"]})
