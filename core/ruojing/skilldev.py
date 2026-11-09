"""Human-triggered, bounded Web Skill comparisons; candidates never enter live context.

Workspace JSON is the transaction boundary for publication and version history.
Evaluation artifacts are isolated per arm and immutable once referenced by a report.
"""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from pydantic import BaseModel, ConfigDict, Field

from .events import now
from .harness_benchmark import EVALUATED_RUN_STATUSES
from .library import LibraryConflict, SkillInput
from .runtime.rollout import RunLease
from .storage import _write_json, new_id, safe_join
from .usage import UsageLedger
from .workspaces import WorkspaceSkillInput

DEVELOPMENT_CASES = ("fix-restart",)
HOLDOUT_CASES = ("create-grid", "add-pause", "fix-mobile-layout", "extend-input-module")


class CandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    skill: WorkspaceSkillInput
    target_id: str | None = Field(None, pattern=r"^wsk_[A-Za-z0-9_]+$")
    expected_version: int | None = Field(None, ge=1)


class CandidateAction(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)


class EvaluationInput(CandidateAction):
    repeat: int = Field(1, strict=True, ge=1, le=3)
    max_requests: int = Field(12, strict=True, ge=2, le=40)
    max_run_tokens: int = Field(80000, strict=True, ge=10000, le=1000000)
    timeout: int = Field(180, strict=True, ge=30, le=600)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def harness():
    from .benchmark import suite
    spec = suite()
    # Changes to prompts, tools, model admission or graders invalidate previous evidence.
    root = Path(__file__).parent
    code = hashlib.sha256(spec["sha256"].encode())
    for folder in (root, root / "runtime", root / "tools", root / "roles", root / "engines", root / "engines/guides"):
        for path in sorted(folder.iterdir()):
            if path.is_file() and path.suffix in {".py", ".md"}:
                code.update(path.relative_to(root).as_posix().encode())
                code.update(path.read_bytes())
    return {"id": "skill-web-ab-v2", "sha256": code.hexdigest(), "suite": spec["sha256"],
            "development": list(DEVELOPMENT_CASES), "holdout": list(HOLDOUT_CASES)}, spec


def gate(records, expected):
    """Fixed denominators, independent checks, no claims based on replay/unknown results."""
    reasons = []
    pairs = {(row["case"], row["repetition"], row["arm"]): row for row in records}
    if not expected or len(pairs) != len(records) or set(pairs) != set(expected):
        reasons.append("固定任务对照不完整")
    for key in expected:
        row = pairs.get(key, {})
        if row.get("request_limit_hit"):
            reasons.append("有任务用尽本次评测的模型请求次数，需统一预算后重新评测")
        elif row.get("pause_reason") == "run_token_budget":
            reasons.append("有任务因 Token 预算暂停，需统一预算后重新评测")
        elif (row.get("mode") != "live" or row.get("replayed") or row.get("error_type")
                or row.get("run_status") not in EVALUATED_RUN_STATUSES
                or row.get("timed_out") or not row.get("usage_complete")
                or not row.get("model_responses") or not row.get("after", {}).get("checks")):
            reasons.append("存在失败、中断、回放或未知用量，不能据此发布")
        if key[2] != "candidate":
            continue
        checks = row.get("after", {}).get("checks", {})
        if not row.get("success") or not checks or not all(v is True for v in checks.values()):
            reasons.append("候选未通过全部固定任务与留出任务")
        if not row.get("skill_used"):
            reasons.append("候选技能未被实际使用，尚不能证明效果")
        base = pairs.get((*key[:2], "baseline"), {})
        if any(passed and checks.get(name) is not True for name, passed in base.get("after", {}).get("checks", {}).items()):
            reasons.append("候选出现已通过检查的退化")
    metrics = {}
    for arm in ("baseline", "candidate"):
        rows = [r for r in records if r["arm"] == arm]
        complete = bool(rows) and all(r.get("usage_complete") for r in rows)
        metrics[arm] = dict(attempts=len(rows), successes=sum(bool(r.get("success")) for r in rows),
            model_requests=sum(r.get("model_requests", 0) for r in rows),
            total_tokens=sum(sum(r.get("usage", {}).values()) for r in rows) if complete else None)
    return {"eligible": not reasons, "reasons": list(dict.fromkeys(reasons)), "metrics": metrics}


class SkillDevelopment:
    def __init__(self, services):
        self.services = services
        self.workspaces = services.workspaces
        self.jobs = {}

    def list(self, pid):
        items = copy.deepcopy(self.workspaces.get(pid).get("skill_candidates", []))
        for item in items:
            item["evaluation_scope"] = dict(development=list(DEVELOPMENT_CASES), holdout=list(HOLDOUT_CASES))
            if item["status"] == "evaluating" and (pid, item["id"]) not in self.jobs:
                item["status"] = "interrupted"
        return items

    @staticmethod
    def _candidate(data, cid, version=None):
        item = next((c for c in data.get("skill_candidates", []) if c["id"] == cid), None)
        if item is None:
            raise KeyError(cid)
        if version is not None and item["version"] != version:
            raise LibraryConflict("候选状态已更新，请刷新后重试")
        return item

    def create(self, pid, body, *, source_evidence=None):
        with self.services.storage._lock:
            data = self.workspaces.get(pid)
            if len(data.get("skill_candidates", [])) >= 100:
                raise ValueError("每个项目最多保留 100 个候选")
            baseline = next((s for s in data["skills"] if s["id"] == body.target_id), None)
            if body.target_id and baseline is None:
                raise KeyError(body.target_id)
            if baseline and baseline["version"] != body.expected_version:
                raise LibraryConflict("目标技能已变化，请重新创建候选")
            source = body.skill.source_run_id
            if source:
                run = self.services.storage.find_run(source)
                if run["project_id"] != pid or run["status"] != "completed":
                    raise ValueError("候选来源须为本项目已完成的运行")
            item = dict(id=new_id("evo"), version=1, status="draft", created_at=now(),
                skill=body.skill.model_dump(exclude={"expected_version"}), baseline=copy.deepcopy(baseline),
                target_id=body.target_id, evaluations=[], actor="user")
            if source_evidence is not None:
                item["source_evidence"] = copy.deepcopy(source_evidence)
            data.setdefault("skill_candidates", []).append(item)
            self.workspaces.save(pid, data)
            return copy.deepcopy(item)

    def create_from_failure(self, pid, pattern_id, expected_digest):
        from .failure_patterns import analyze
        with self.services.storage._lock:
            pattern = next((item for item in analyze(self.services.storage, pid)["patterns"] if item["id"] == pattern_id), None)
            if pattern is None:
                raise KeyError(pattern_id)
            if pattern["digest"] != expected_digest:
                raise LibraryConflict("失败证据已变化，请刷新后重新检查")
            if pattern["draft"] is None:
                raise ValueError("该问题需要先检查配置或执行原因，暂不自动生成技能候选")
            for item in self.workspaces.get(pid).get("skill_candidates", []):
                source = item.get("source_evidence") or {}
                if source.get("id") == pattern_id and source.get("digest") == expected_digest:
                    return copy.deepcopy(item)
            evidence = {key: value for key, value in pattern.items() if key != "draft"}
            return self.create(pid, CandidateInput(skill=WorkspaceSkillInput(**pattern["draft"])), source_evidence=evidence)

    def _root(self, pid, cid):
        return safe_join(self.services.storage.project_dir(pid), "skilldev/" + cid)

    def start(self, pid, cid, body):
        from .benchmark import run_case
        cfg = copy.deepcopy(self.services.settings.section("llm"))
        if not cfg.get("model") or not cfg.get("base_url"):
            raise ValueError("请先配置真实模型连接")
        from urllib.parse import urlsplit
        if not cfg.get("api_key") and urlsplit(cfg["base_url"]).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("请先配置模型凭据；本地服务可留空")
        browser = self.services.engines["web"].browser()
        if not browser:
            raise ValueError("真实 A/B 需要已安装的 Chromium 浏览器")
        if self.jobs:
            raise LibraryConflict("已有技能评测正在执行，请等待结束")
        self._candidate(self.workspaces.get(pid), cid, body.expected_version)
        lease = RunLease(self._root(pid, cid))
        try:
            with self.services.storage._lock:
                data = self.workspaces.get(pid)
                item = self._candidate(data, cid, body.expected_version)
                if item["status"] == "published":
                    raise ValueError("已发布候选不能重新评测，请创建新候选")
                if self.services.storage.get_project(pid)["engine"] != "web":
                    raise ValueError("当前独立判定器仅支持 Web；其他引擎暂不能评测发布")
                for skill in (item["skill"], item["baseline"]):
                    if skill and (not skill["enabled"] or skill.get("engines") and "web" not in skill["engines"]):
                        raise ValueError("候选与基线须启用并适用于 Web")
                identity, spec = harness()
                eid = new_id("eval")
                item.update(status="evaluating", version=item["version"] + 1, active_evaluation=eid)
                item.pop("gate", None)
                self.workspaces.save(pid, data)
                snapshot = copy.deepcopy(item)
            job = asyncio.create_task(self._evaluate(pid, snapshot, eid, cfg, browser, body, identity, spec, run_case))
            self.jobs[(pid, cid)] = job
            def finished(task):
                self.jobs.pop((pid, cid), None)
                lease.close()
                if not task.cancelled():
                    task.exception()  # Failure is persisted below; consume background exceptions.
            job.add_done_callback(finished)
            return snapshot
        except BaseException:
            lease.close()
            raise

    async def _evaluate(self, pid, candidate, eid, cfg, browser, body, identity, spec, runner):
        output = self._root(pid, candidate["id"]) / eid
        output.mkdir(parents=True, exist_ok=False)
        expected = [(case, rep, arm) for case in identity["development"] + identity["holdout"]
                    for rep in range(1, body.repeat + 1) for arm in ("baseline", "candidate")]
        report = dict(id=eid, candidate_id=candidate["id"], candidate_hash=digest(candidate["skill"]),
            baseline_hash=digest(candidate["baseline"]), harness=identity, created_at=now(),
            model={k: cfg.get(k) for k in ("model", "temperature", "max_tokens", "reasoning_effort", "explicit_cache", "model_limits")},
            endpoint_hash=digest(cfg.get("base_url")), limits=body.model_dump(exclude={"expected_version"}),
            status="running", records=[], expected=expected)
        args = SimpleNamespace(**body.model_dump(exclude={"expected_version", "repeat"}),
            currency="unknown", input_price=None, output_price=None, execution_mode="team")
        status = "failed"
        try:
            _write_json(output / "report.json", report)
            for rep in range(1, body.repeat + 1):
                for case in (c for c in spec["cases"] if c["id"] in identity["development"] + identity["holdout"]):
                    # Alternate execution order to reduce a systematic first-arm advantage.
                    order = ("baseline", "candidate") if rep % 2 else ("candidate", "baseline")
                    for arm in order:
                        skill = candidate["baseline"] if arm == "baseline" else candidate["skill"]
                        fields = {k: v for k, v in (skill or {}).items() if k in SkillInput.model_fields and k != "expected_version"}
                        folder = output / f"{case['id']}-{rep}-{arm}"
                        folder.mkdir()
                        # An arm receives neither the other arm's work nor its grader results.
                        def record_call(call, *, trial_arm=arm, trial_case=case["id"], trial_repeat=rep):
                            UsageLedger(self.services.storage).record(pid, "skill_evaluation", call,
                                candidate_id=candidate["id"], evaluation_id=eid, arm=trial_arm,
                                case=trial_case, repetition=trial_repeat)
                        result = await runner(case, spec, folder, browser, cfg, args,
                                              skill=fields or None, on_model_call=record_call)
                        result.update(arm=arm, repetition=rep)
                        report["records"].append(result)
                        _write_json(output / "report.json", report)
            report["gate"] = gate(report["records"], expected)
            status = "evaluated"
        except BaseException as error:
            # Provider exception text can contain credentials. Never copy it into reports.
            report["error_type"] = type(error).__name__
            if isinstance(error, asyncio.CancelledError):
                status = "interrupted"
            report["gate"] = {"eligible": False, "reasons": ["评测中断或失败，需重新运行"]}
        finally:
            report.update(status=status, finished_at=now())
            _write_json(output / "report.json", report)
            with self.services.storage._lock:
                data = self.workspaces.get(pid)
                item = self._candidate(data, candidate["id"])
                item.update(status=status, version=item["version"] + 1, gate=report["gate"])
                item["evaluations"].append(dict(id=eid, checksum=digest(report), status=status, finished_at=report["finished_at"]))
                self.workspaces.save(pid, data)

    def report(self, pid, cid):
        data = self.workspaces.get(pid)
        item = self._candidate(data, cid)
        eid = item.get("active_evaluation")
        if not eid:
            raise ValueError("此候选尚未执行评测")
        path = safe_join(self._root(pid, cid), eid + "/report.json")
        report = json.loads(path.read_text("utf-8"))
        completed = next((e for e in item["evaluations"] if e["id"] == eid), None)
        if completed and completed["checksum"] != digest(report):
            raise ValueError("评测报告校验失败，不能发布")
        return report

    def publish(self, pid, cid, version):
        with self.services.storage._lock:
            data = self.workspaces.get(pid)
            item = self._candidate(data, cid, version)
            if item["status"] != "evaluated":
                raise ValueError("候选须先完成真实 A/B 评测")
            report = self.report(pid, cid)
            identity, _ = harness()
            if (report["harness"] != identity or report["candidate_hash"] != digest(item["skill"])
                    or report["baseline_hash"] != digest(item["baseline"])):
                raise LibraryConflict("评测条件或候选已变化，请重新评测")
            decision = gate(report["records"], [tuple(k) for k in report["expected"]])
            if not decision["eligible"]:
                raise ValueError("；".join(decision["reasons"]))
            body = WorkspaceSkillInput(**item["skill"], expected_version=(item["baseline"] or {}).get("version"))
            # One atomic workspace write commits active skill, history and publication together.
            item.update(status="published", version=item["version"] + 1, published_at=now(), published_by="user")
            return self.workspaces.save_skill(pid, body, item["target_id"], data=data,
                origin=dict(candidate_id=cid, evaluation_id=report["id"], harness=identity["sha256"], actor="user"))

    async def shutdown(self):
        jobs = list(self.jobs.values())
        for job in jobs:
            job.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)
