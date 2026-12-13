"""Durable, selected-node media workflows. Execution never edits the live canvas."""
import asyncio
import copy
import json
import logging
import re
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .canvas_api import ID, _check_revision, _read
from .canvas_generation import ACTIVE as JOB_ACTIVE, generation_input, generation_sources
from .canvas_media import GENERATION_TYPES
from .storage import _write_json, now

router = APIRouter(prefix="/api/projects/{pid}/canvas/workflows", tags=["canvas"])
log = logging.getLogger(__name__)
ACTIVE = {"queued", "running", "cancelling"}
STOP_NOTICE = "已停止后续节点和本地等待。已提交的服务商任务可能仍在运行或计费，停止不代表服务商已取消或退款。"
RESTART_NOTICE = "服务已重启，工作流已暂停。已完成结果会保留；请核对未确认的服务商任务后再重试。"


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_ids: list[Annotated[str, Field(pattern=ID)]] = Field(min_length=1, max_length=400)
    expected_revision: str | None = None


class StartIn(PreviewIn):
    request_id: str = Field(pattern=ID, max_length=100)


class RetryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str = Field(pattern=ID, max_length=100)
    acknowledge_uncertain: bool = False


class CanvasWorkflows:
    def __init__(self, services, jobs):
        self.svc, self.jobs = services, jobs
        self.running: dict[tuple[str, str], asyncio.Task] = {}
        self._records: dict[str, dict[str, dict]] = {}
        self._versions: dict[str, int] = {}

    def _folder(self, pid):
        self.svc.storage.get_project(pid)
        return self.svc.storage.project_dir(pid) / "canvas-workflows"

    def _save(self, pid, workflow):
        workflow["updated_at"] = now()
        workflow["version"] = workflow.get("version", 0) + 1
        folder = self._folder(pid)
        folder.mkdir(exist_ok=True)
        _write_json(folder / f"{workflow['id']}.json", workflow)
        self._records[pid][workflow["id"]] = workflow
        self._versions[pid] += 1

    def _load(self, pid):
        if pid in self._records:
            return
        self._records[pid], self._versions[pid] = {}, 0
        for path in self._folder(pid).glob("wf_*.json"):
            try:
                workflow = json.loads(path.read_text("utf-8"))
            except (OSError, ValueError):
                continue
            self._records[pid][workflow["id"]] = workflow
            if workflow["status"] in ACTIVE or workflow["status"] == "interrupted":
                # A persisted request ID lets us reconcile a completion that was
                # written just before the process stopped. Never resubmit here.
                for step in workflow["nodes"]:
                    if step["status"] in {"pending", "running"}:
                        job = self._step_job(pid, step)
                        if job:
                            self._receive(workflow, step, job)
                        elif step["status"] == "running":
                            step.update(status="pending", job_id=None)
                completed = all(step["status"] == "completed" for step in workflow["nodes"])
                # The process stopped at an unknown time. Only job receipts can close a running interval.
                self._mark_stopped(workflow, RESTART_NOTICE)
                if completed:
                    workflow.update(status="completed", error="")
                workflow["cancel_requested"] = False
                self._save(pid, workflow)

    @staticmethod
    def public(workflow):
        return {key: copy.deepcopy(workflow[key]) for key in
                ("id", "status", "created_at", "updated_at", "version", "attempt", "source_revision", "error")} | {
            "uncertain": any(step["status"] == "interrupted" for step in workflow["nodes"]),
            "requires_retry_confirmation": any(step["status"] == "interrupted" and not step.get("resumable")
                                               for step in workflow["nodes"]),
            "nodes": [{key: copy.deepcopy(step[key]) for key in
                       ("node_id", "name", "type", "depends_on", "status", "job_id", "error")}
                      | {"resumable": step.get("resumable", False), "timings": copy.deepcopy(step.get("timings", []))}
                      for step in workflow["nodes"]],
        }

    def list(self, pid):
        self._load(pid)
        return [self.public(workflow) for workflow in sorted(self._records[pid].values(),
                key=lambda item: (item["created_at"], item["created_ns"]), reverse=True)]

    def version(self, pid):
        self._load(pid)
        return self._versions[pid]

    def active(self, pid):
        return any(project_id == pid for project_id, _ in self.running)

    def _get(self, pid, workflow_id):
        self._load(pid)
        workflow = self._records[pid].get(workflow_id)
        if not workflow:
            raise HTTPException(404, "批量生成工作流不存在")
        return workflow

    def _plan(self, pid, doc, node_ids, *, owner=None, recovery_jobs=None):
        selected = set(node_ids)
        nodes = {node["id"]: node for node in doc["nodes"]}
        issues, steps = [], []
        latest = {job["node_id"]: job for job in self.jobs.list(pid)}
        recovery_jobs = recovery_jobs or {}
        for node_id in dict.fromkeys(node_ids):
            node = nodes.get(node_id)
            if not node or node["type"] not in GENERATION_TYPES:
                issues.append({"node_id": node_id, "name": node["name"] if node else node_id,
                               "message": "此节点已删除或不是文本、图片、视频、3D 生成节点"})
                continue
            dependencies = [source["id"] for source in generation_sources(doc, node) if source["id"] in selected]
            step = dict(node_id=node_id, name=node["name"], type=node["type"], depends_on=dependencies)
            steps.append(step)
            try:
                reservation = self.jobs.reservations.get((pid, node_id))
                prior = latest.get(node_id)
                if (prior and prior["status"] in JOB_ACTIVE) or (reservation and reservation != owner):
                    raise HTTPException(409, "节点已有生成任务或已被另一个工作流占用")
                if node_id in recovery_jobs and (not prior or prior["id"] != recovery_jobs[node_id]):
                    raise HTTPException(409, "此节点已有更新的生成记录，请处理最新任务")
                if prior and prior["status"] == "interrupted" and not (
                    owner and prior.get("workflow_id") == owner and recovery_jobs.get(node_id) == prior["id"]
                ):
                    raise HTTPException(409, "上次生成结果未确认，请先接回原任务或确认重新生成")
                if node_id in recovery_jobs and prior.get("resumable"):
                    # Reconnection uses the original provider even after the
                    # user's default has changed, just like standalone resume.
                    data = copy.deepcopy(prior["input"])
                    provider = prior["provider_records"][0]["provider"]
                    data["provider"] = provider.removeprefix("video.") if node["type"] == "video" else provider
                else:
                    data = generation_input(self.svc.storage, pid, doc, node, pending=selected)["data"]
                self.jobs._check_provider(node["type"], data)
                if node["type"] in {"image", "video", "model3d", "audio"}:
                    step["provider"] = data["provider"]
            except HTTPException as error:
                issues.append({"node_id": node_id, "name": node["name"], "message": str(error.detail)})
        remaining = {step["node_id"]: step for step in steps}
        ordered = []
        # All consumed connections impose order, including influence edges.
        while remaining:
            ready = [step for step in remaining.values() if not any(dep in remaining for dep in step["depends_on"])]
            if not ready:
                issues.append({"node_id": None, "name": "连线", "message": "所选生成节点存在输入循环，请断开循环连线后再运行"})
                break
            for step in ready:
                ordered.append(step)
                del remaining[step["node_id"]]
        return {"valid": not issues, "nodes": ordered + list(remaining.values()), "issues": issues}

    def preview(self, pid, body):
        self._load(pid)
        doc, revision = _read(self.svc.storage, pid)
        _check_revision(revision, body)
        return {**self._plan(pid, doc or {"nodes": [], "edges": []}, body.node_ids), "revision": revision}

    @staticmethod
    def _require_valid(plan):
        if not plan["valid"]:
            raise HTTPException(400, "；".join(f"{item['name']}：{item['message']}" for item in plan["issues"]))

    def _reserve(self, pid, workflow):
        for step in workflow["nodes"]:
            if step["status"] != "completed":
                self.jobs.reservations[pid, step["node_id"]] = workflow["id"]

    def _release(self, pid, workflow):
        for step in workflow["nodes"]:
            key = pid, step["node_id"]
            if self.jobs.reservations.get(key) == workflow["id"]:
                del self.jobs.reservations[key]

    def _launch(self, pid, workflow):
        self._reserve(pid, workflow)
        task = asyncio.create_task(self._execute(pid, workflow), name=workflow["id"])
        key = pid, workflow["id"]
        self.running[key] = task
        task.add_done_callback(lambda _: self.running.pop(key, None) if self.running.get(key) is task else None)

    @staticmethod
    def _begin_attempt(workflow, queued_at):
        completed = {step["node_id"] for step in workflow["nodes"] if step["status"] == "completed"}
        for step in workflow["nodes"]:
            if step["status"] == "pending":
                ready_at = queued_at if completed.issuperset(step["depends_on"]) else None
                step.setdefault("timings", []).append(dict(attempt=workflow["attempt"], queued_at=queued_at,
                    ready_at=ready_at, started_at=None, finished_at=None, outcome=None))

    @staticmethod
    def _inputs_ready_at(timing, dependencies):
        ready_at = timing["queued_at"]
        for parent in dependencies:
            if parent["status"] != "completed":
                return None
            # Results retained from an earlier attempt were available at enqueue.
            history = parent.get("timings")
            if history and history[-1]["attempt"] == timing["attempt"]:
                finished_at = history[-1]["finished_at"]
                if finished_at is None:
                    return None
                ready_at = max(ready_at, finished_at)
        return ready_at

    def _mark_stopped(self, workflow, notice, stopped_at=None):
        status = "cancelled" if workflow.get("cancel_requested") else "interrupted"
        workflow.update(status=status, error=STOP_NOTICE if status == "cancelled" else notice)
        steps = {step["node_id"]: step for step in workflow["nodes"]}
        for step in steps.values():
            timings = step.get("timings")
            if not timings or timings[-1]["attempt"] != workflow["attempt"]:
                continue
            timing = timings[-1]
            if timing["outcome"] is None:
                timing.update(outcome=status, finished_at=None if timing["started_at"] else stopped_at)
            # Cancellation can precede collecting a parent's already-persisted result.
            if timing["outcome"] in {"cancelled", "interrupted"} and timing["ready_at"] is None:
                ready_at = self._inputs_ready_at(timing, (steps[dep] for dep in step["depends_on"]))
                end = timing["finished_at"]
                if ready_at and (end is None or ready_at <= end):
                    timing["ready_at"] = ready_at

    def start(self, pid, body):
        self._load(pid)
        workflow_id = "wf_" + body.request_id
        if workflow_id in self._records[pid]:
            existing = self._records[pid][workflow_id]
            if set(body.node_ids) != {step["node_id"] for step in existing["nodes"]}:
                raise HTTPException(409, "请求编号已用于另一个节点集合")
            return self.public(existing)
        doc, revision = _read(self.svc.storage, pid)
        _check_revision(revision, body)
        plan = self._plan(pid, doc or {"nodes": [], "edges": []}, body.node_ids)
        self._require_valid(plan)
        workflow = dict(id=workflow_id, status="queued", created_at=now(), created_ns=time.time_ns(), updated_at=now(),
            attempt=1, source_revision=revision, error="", snapshot=copy.deepcopy(doc), cancel_requested=False, retry_ids=[],
            nodes=[dict(**step, status="pending", job_id=None, request_id=uuid.uuid4().hex, error="") for step in plan["nodes"]])
        self._begin_attempt(workflow, workflow["created_at"])
        self._save(pid, workflow)
        self._launch(pid, workflow)
        return self.public(workflow)

    @staticmethod
    def _receive(workflow, step, job):
        if job.get("workflow_id") == workflow["id"] and job["status"] not in JOB_ACTIVE:
            # A reconnect can reuse the job ID, and a cancelled retry can still point at its predecessor.
            for timing in reversed(step.get("timings", [])):
                if timing["attempt"] == job.get("workflow_attempt"):
                    timing.update(outcome=job["status"], finished_at=job.get("finished_at"))
                    break
        step.update(status=job["status"], job_id=job["id"], error=job["error"], resumable=job.get("resumable", False))
        node = next(node for node in workflow["snapshot"]["nodes"] if node["id"] == step["node_id"])
        node["data"]["job_id"] = job["id"]
        if job["status"] == "completed":
            node["data"]["applied_job_id"] = job["id"]
            if node["type"] == "text":
                node["data"].update(output_text=job["text"], result_input=job.get("input"))
            elif job["assets"]:
                node["data"]["asset_id"] = job["assets"][0]["id"]

    def _step_job(self, pid, step):
        job = self.jobs.get(pid, step.get("job_id") or "gen_" + step["request_id"])
        # A retry can stop before creating its replacement job. Retain the
        # original unknown outcome instead of losing the confirmation target.
        if not job and step.get("acknowledge_job_id"):
            job = self.jobs.get(pid, step["acknowledge_job_id"])
        return job

    def _start_step(self, pid, workflow, step, node):
        # Persist intent before submitting or reconnecting a potentially paid job.
        job_id = step["job_id"] if step.get("reconnect") else "gen_" + step["request_id"]
        timing = step["timings"][-1]
        timing["started_at"] = now()
        step.update(status="running", job_id=job_id, error="")
        self._save(pid, workflow)
        try:
            if step.get("reconnect"):
                job = self.jobs.resume(pid, job_id, workflow_id=workflow["id"], workflow_attempt=timing["attempt"])
            else:
                job = self.jobs.start_snapshot(pid, workflow["snapshot"], node, step["request_id"],
                    workflow_id=workflow["id"], workflow_attempt=timing["attempt"],
                    acknowledge_job_id=step.get("acknowledge_job_id"), provider=step.get("provider"))
        except HTTPException as error:
            existing = self._step_job(pid, step)
            if existing:
                self._receive(workflow, step, existing)
            else:
                step.update(status="failed", job_id=None)
            if timing["outcome"] is None:
                timing.update(outcome="failed", finished_at=now())
            step["error"] = str(error.detail)
            return
        if job["status"] not in JOB_ACTIVE:
            self._receive(workflow, step, job)
            if timing["outcome"] is None:
                timing.update(outcome=job["status"], finished_at=now())
        elif job["id"] != job_id:
            step["job_id"] = job["id"]
            self._save(pid, workflow)

    async def _run_nodes(self, pid, workflow):
        nodes = {node["id"]: node for node in workflow["snapshot"]["nodes"]}
        steps = {step["node_id"]: step for step in workflow["nodes"]}
        limit = int(self.svc.settings.get("concurrency.tasks", 2))
        while True:
            running = 0
            for step in steps.values():
                if step["status"] != "running":
                    continue
                if (pid, step["job_id"]) in self.jobs.running:
                    running += 1
                    continue
                self._receive(workflow, step, self.jobs.get(pid, step["job_id"]))
                self.jobs.reservations.pop((pid, step["node_id"]), None)
                self._save(pid, workflow)

            if workflow["cancel_requested"]:
                if not running:
                    return
            else:
                slots = min(limit - running, self.jobs.available_slots(pid))
                newly_waiting = False
                # Preview stores nodes in topological order. Publish each result
                # to the frozen inputs before dispatching its dependents.
                for node_id, step in steps.items():
                    if step["status"] != "pending":
                        continue
                    timing = step["timings"][-1]
                    dependencies = [steps[dep] for dep in step["depends_on"]]
                    if any(parent["status"] not in {"pending", "running", "completed"} for parent in dependencies):
                        step.update(status="blocked", error="上游节点未完成，保留此节点供后续重试。")
                        timing.update(outcome="blocked", finished_at=now())
                    elif all(parent["status"] == "completed" for parent in dependencies):
                        available = slots > 0 and self.jobs.provider_available(step["type"], step.get("provider"))
                        if timing["ready_at"] is None:
                            timing["ready_at"] = self._inputs_ready_at(timing, dependencies) or now()
                            newly_waiting = newly_waiting or not available
                        if not available:
                            continue
                        self._start_step(pid, workflow, step, nodes[node_id])
                        if step["status"] == "running":
                            slots -= 1
                            continue
                    else:
                        continue
                    self.jobs.reservations.pop((pid, node_id), None)
                    self._save(pid, workflow)
                if newly_waiting:
                    self._save(pid, workflow)
                if all(step["status"] not in {"pending", "running"} for step in steps.values()):
                    return
            await self.jobs.wait_for_workflow_update(pid)

    def _cancel_started_job(self, pid, job_id):
        task = self.jobs.running.get((pid, job_id))
        if task is None or task.cancelling():
            return
        try:
            self.jobs.cancel(pid, job_id)
        except (HTTPException, KeyError, OSError, ValueError):
            # A temporarily unreadable job record must not keep this job or its siblings running.
            task.cancel()
            log.exception("Could not read or persist cancellation for %s", job_id)

    async def _interrupt(self, pid, workflow, notice):
        # Retry must see an active workflow until every submitted job is reconciled.
        workflow["status"] = "cancelling"
        stopped_at = now()
        started = [step for step in workflow["nodes"] if step["status"] == "running"]
        try:
            for step in started:
                self._cancel_started_job(pid, step["job_id"])
            for step in started:
                try:
                    job = await self.jobs.wait(pid, step["job_id"]) or self._step_job(pid, step)
                except (KeyError, OSError, ValueError):
                    log.exception("Could not reconcile canvas generation %s", step["job_id"])
                    step.update(status="interrupted", resumable=False, error="暂时无法读取生成记录，请核对任务后重试。")
                    continue
                if job:
                    self._receive(workflow, step, job)
                else:
                    step.update(status="pending", job_id=None)
        finally:
            self._mark_stopped(workflow, notice, stopped_at)

    async def _execute(self, pid, workflow):
        try:
            if not workflow["cancel_requested"]:
                workflow["status"] = "running"
                self._save(pid, workflow)
            await self._run_nodes(pid, workflow)
            if workflow["cancel_requested"]:
                self._mark_stopped(workflow, STOP_NOTICE)
            else:
                completed = all(step["status"] == "completed" for step in workflow["nodes"])
                workflow.update(status="completed" if completed else "failed", error="" if completed else "部分节点未完成。重试会保留已完成结果，仅运行其余节点。")
        except asyncio.CancelledError:
            await self._interrupt(pid, workflow, RESTART_NOTICE)
        except Exception:
            log.exception("Canvas workflow failed: %s", workflow["id"])
            await self._interrupt(pid, workflow, "工作流未完成，已保留进度。请检查生成记录后重试。")
        finally:
            self._release(pid, workflow)
            try:
                self._save(pid, workflow)
            except (KeyError, OSError):
                log.warning("Could not persist canvas workflow %s", workflow["id"])

    def cancel(self, pid, workflow_id):
        workflow = self._get(pid, workflow_id)
        if workflow["status"] in {"queued", "running"}:
            workflow.update(status="cancelling", cancel_requested=True, error=STOP_NOTICE)
            stopped_at = now()
            for step in workflow["nodes"]:
                if step["status"] == "pending":
                    step["timings"][-1].update(outcome="cancelled", finished_at=stopped_at)
                    existing = self._step_job(pid, step)
                    if existing:
                        self._receive(workflow, step, existing)
                    else:
                        step.update(status="cancelled", error="工作流已停止，此节点尚未提交。")
                elif step["status"] == "running" and step.get("job_id"):
                    self._cancel_started_job(pid, step["job_id"])
            self._save(pid, workflow)
            self.jobs.wake_workflows(pid)
        return self.public(workflow)

    def retry(self, pid, workflow_id, body):
        workflow = self._get(pid, workflow_id)
        if body.request_id in workflow["retry_ids"] or workflow["status"] in ACTIVE or workflow["status"] == "completed":
            return self.public(workflow)
        # Reconcile an outcome that may have completed just before interruption.
        for step in workflow["nodes"]:
            if step["status"] != "completed":
                job = self._step_job(pid, step)
                if job:
                    self._receive(workflow, step, job)
        self._save(pid, workflow)
        if self.public(workflow)["requires_retry_confirmation"] and not body.acknowledge_uncertain:
            raise HTTPException(409, "存在结果未确认的任务。请先核对服务商任务，并确认重试可能产生重复计费。")
        remaining = [step["node_id"] for step in workflow["nodes"] if step["status"] != "completed"]
        if not remaining:
            workflow.update(status="completed", error="", cancel_requested=False)
            self._save(pid, workflow)
            return self.public(workflow)
        recovery_jobs = {step["node_id"]: step["job_id"] for step in workflow["nodes"]
                         if step["status"] == "interrupted" and step.get("job_id")}
        plan = self._plan(pid, workflow["snapshot"], remaining, owner=workflow_id, recovery_jobs=recovery_jobs)
        self._require_valid(plan)
        providers = {s["node_id"]: s["provider"] for s in plan["nodes"] if "provider" in s}
        for step in workflow["nodes"]:
            if step["status"] != "completed":
                if step["node_id"] in providers:
                    step["provider"] = providers[step["node_id"]]
                reconnect = step["status"] == "interrupted" and step.get("resumable", False)
                acknowledge = step["job_id"] if step["status"] == "interrupted" and not reconnect else None
                if not reconnect:
                    step.update(job_id=None, request_id=uuid.uuid4().hex)
                step.update(status="pending", error="", reconnect=reconnect, acknowledge_job_id=acknowledge, resumable=False)
        workflow["retry_ids"].append(body.request_id)
        workflow.update(status="queued", cancel_requested=False, error="", attempt=workflow["attempt"] + 1)
        self._begin_attempt(workflow, now())
        self._save(pid, workflow)
        self._launch(pid, workflow)
        return self.public(workflow)

    async def _stop(self, entries):
        for (pid, workflow_id), task in entries:
            # A second cancellation would interrupt reconciliation itself.
            if self._records[pid][workflow_id]["status"] != "cancelling" and not task.cancelling():
                task.cancel()
        await asyncio.gather(*(task for _, task in entries), return_exceptions=True)
        # A coroutine cancelled before its first instruction has no finally
        # block to persist its outcome or release its pending reservations.
        for (pid, workflow_id), task in entries:
            workflow = self._records[pid][workflow_id]
            if task.cancelled() and workflow["status"] in ACTIVE:
                self._mark_stopped(workflow, RESTART_NOTICE, now())
                self._release(pid, workflow)
                self._save(pid, workflow)

    async def close(self):
        await self._stop(list(self.running.items()))

    async def cancel_project(self, pid):
        await self._stop([(key, task) for key, task in self.running.items() if key[0] == pid])
        self._records.pop(pid, None)
        self._versions.pop(pid, None)


def _manager(request, pid, workflow_id=None):
    try:
        request.app.state.services.storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    if workflow_id is not None and not re.fullmatch(ID, workflow_id):
        raise HTTPException(404, "工作流不存在")
    return request.app.state.canvas_workflows


@router.get("")
async def list_workflows(request: Request, pid: str):
    return _manager(request, pid).list(pid)


@router.post("/preview")
async def preview_workflow(request: Request, pid: str, body: PreviewIn):
    return _manager(request, pid).preview(pid, body)


@router.post("", status_code=202)
async def start_workflow(request: Request, pid: str, body: StartIn):
    return _manager(request, pid).start(pid, body)


@router.post("/{workflow_id}/cancel")
async def cancel_workflow(request: Request, pid: str, workflow_id: str):
    return _manager(request, pid, workflow_id).cancel(pid, workflow_id)


@router.post("/{workflow_id}/retry", status_code=202)
async def retry_workflow(request: Request, pid: str, workflow_id: str, body: RetryIn):
    return _manager(request, pid, workflow_id).retry(pid, workflow_id, body)
