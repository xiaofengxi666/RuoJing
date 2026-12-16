"""Human-triggered, bounded Web and Godot Skill comparisons; candidates never enter live context.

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

from .benchmark_effects import arm_result, budget_stop, delivery_effect, delivery_pair
from .events import now
from .harness_benchmark import EVALUATED_RUN_STATUSES, execution_order, provenance
from .library import LibraryConflict, SkillInput
from .runtime.harness import load_harness
from .runtime.rollout import RunLease
from . import skill_trials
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


def evaluation_suite(engine):
    if engine == "godot":
        from .godot_skill_benchmark import suite
    else:
        from .benchmark import suite
    return suite()


def harness(engine="web"):
    spec = evaluation_suite(engine)
    components = {"suite": spec["sha256"], "harness_sha": load_harness().sha256, **provenance()}
    if engine == "godot":
        components.pop("web_runtime_sha", None)
    checksum = digest(components)
    if engine == "godot":
        return {"id": "skill-godot-input-v1", "engine": engine, "sha256": checksum, **components,
                **{split: [c["id"] for c in spec["cases"] if c["split"] == split]
                   for split in ("development", "holdout")}}, spec
    return {"id": "skill-web-ab-v2", "sha256": checksum, **components,
            "development": list(DEVELOPMENT_CASES), "holdout": list(HOLDOUT_CASES)}, spec


def gate(records, expected, *, spec=None, identity=None, limits=None, harnesses=None):
    """Fixed denominators, independent checks, no claims based on replay/unknown results."""
    reasons = []
    fixed_checks = {}
    if spec:
        engine = spec.get("engine", "web")
        if engine == "godot":
            fixed_checks = {case["id"]: {"runtime", *(step[0] for step in case["steps"])} for case in spec["cases"]}
        else:
            from .benchmark import expected_check_names
            fixed_checks = {case["id"]: expected_check_names(case["acceptance"]) for case in spec["cases"]}
    planned = {} if identity is None else {
        "suite_sha": identity["suite"], "runtime_sha": identity["runtime_sha"],
        "tool_schema_sha": identity["tool_schema_sha"]}
    if identity and "web_runtime_sha" in identity and (not spec or spec.get("engine", "web") == "web"):
        planned["web_runtime_sha"] = identity["web_runtime_sha"]
        if not identity["web_runtime_sha"]:
            reasons.append("Web 试玩探针或引擎资源的版本无法确认")
    if identity is not None and harnesses is None:
        planned["harness_sha"] = identity["harness_sha"]
    pairs = {(row["case"], row["repetition"], row["arm"]): row for row in records}
    complete_plan = bool(expected and len(set(expected)) == len(expected) and len(pairs) == len(records) and set(pairs) == set(expected))
    if not complete_plan:
        reasons.append("固定任务对照不完整")
    comparable = set()
    for key in expected:
        row = pairs.get(key, {})
        checks = (row.get("after") or {}).get("checks") or {}
        matches_plan = all(row.get(field) == value for field, value in planned.items())
        if harnesses is not None:
            matches_plan &= all(row.get(field) == value for field, value in harnesses[key[2]].items())
            successful_calls = [call for call in row.get("model_calls", []) if call.get("status") == "completed"]
            if not successful_calls or any(call.get("network_attempts") != 1 for call in successful_calls):
                reasons.append("缺少可确认的真实模型请求")
        candidate_used = row.get("harness_patch_used" if harnesses is not None else "skill_used")
        if row.get("model_responses") and not matches_plan:
            reasons.append("题组实际使用的题集、运行代码、工具或 Harness 与评测计划不同")
        if row.get("error_type") == "UnconfirmedUsage":
            reasons.append("先前请求的用量未知，此题已停止继续请求")
        if row.get("error_type") == "BudgetExhausted":
            reasons.append("先前尝试已用尽此题的请求或 Token 额度")
        matches_suite = not spec or (row.get("engine") == engine and row.get("suite_sha") == spec["sha256"]
                                     and set(checks) == fixed_checks.get(key[0]))
        if not matches_suite:
            reasons.append("评测的引擎、题集或预定断言不完整")
        observed = (row.get("mode") == "live" and not (row.get("replayed") or row.get("error_type"))
                    and row.get("model_responses") and checks and all(type(v) is bool for v in checks.values())
                    and all((row.get(k) or {}).get("evaluated") is not False for k in ("before", "after"))
                    and type(row.get("success")) is bool and
                    (not row["success"] or row.get("run_status") == "completed" and all(checks.values())))
        if (observed and matches_plan and matches_suite and (row.get("run_status") in EVALUATED_RUN_STATUSES or budget_stop(row))
                and (key[2] != "candidate" or candidate_used)):
            comparable.add(key)
        if row.get("request_limit_hit"):
            reasons.append("有任务用尽本次评测的模型请求次数，需统一预算后重新评测")
        elif row.get("pause_reason") == "run_token_budget":
            reasons.append("有任务因 Token 预算暂停，需统一预算后重新评测")
        elif (row.get("mode") != "live" or row.get("replayed") or row.get("error_type")
                or row.get("run_status") not in EVALUATED_RUN_STATUSES
                or row.get("timed_out") or not row.get("usage_complete")
                or not row.get("model_responses") or not checks
                or any((row.get(stage) or {}).get("evaluated") is False for stage in ("before", "after"))):
            reasons.append("存在失败、中断、回放或未知用量，不能据此发布")
        if key[2] != "candidate":
            continue
        if harnesses is None and (not row.get("success") or not checks or not all(v is True for v in checks.values())):
            reasons.append("候选未通过全部固定任务与留出任务")
        if not candidate_used:
            reasons.append("候选 Harness 补丁未被实际使用" if harnesses is not None else "候选技能未被实际使用，尚不能证明效果")
        base = pairs.get((*key[:2], "baseline"), {})
        if not base.get("before_revision") or base["before_revision"] != row.get("before_revision"):
            reasons.append("基线和候选的初始工程不同")
        if any(passed and checks.get(name) is not True for name, passed in ((base.get("after") or {}).get("checks") or {}).items()):
            reasons.append("候选出现已通过检查的退化")
    metrics = {}
    for arm in ("baseline", "candidate"):
        rows = [r for r in records if r["arm"] == arm]
        totals = [r.get("trial_totals") or skill_trials.trial_totals(r, [], 0) for r in rows]
        metrics[arm] = dict(attempts=len(rows), successes=sum(bool(r.get("success")) for r in rows),
            **{key: sum(t[key] for t in totals) if totals and all(t[key] is not None for t in totals) else None
               for key in ("model_requests", "total_tokens")})
    measured = []
    for case, rep in dict.fromkeys(key[:2] for key in expected):
        a, b = (case, rep, "baseline"), (case, rep, "candidate")
        if a in pairs and b in pairs:
            base, candidate = pairs[a], pairs[b]
            matched = (a in comparable and b in comparable and base.get("before_revision")
                       and base["before_revision"] == candidate.get("before_revision")
                       and base["after"]["checks"].keys() == candidate["after"]["checks"].keys())
            measured.append(delivery_pair(case, rep, arm_result(base, limits), arm_result(candidate, limits), matched))
    return dict(eligible=not reasons, reasons=list(dict.fromkeys(reasons)), metrics=metrics, delivery_pairs=measured,
                delivery_effect=delivery_effect(measured, len(expected) // 2, valid_plan=complete_plan))


class SkillDevelopment:
    def __init__(self, services):
        self.services = services
        self.workspaces = services.workspaces
        self.jobs = {}

    def list(self, pid):
        items = copy.deepcopy(self.workspaces.get(pid).get("skill_candidates", []))
        engine = self.services.storage.get_project(pid)["engine"]
        if engine == "godot" and items:
            from .godot_skill_benchmark import suite
            cases = suite()["cases"]
            scope = {split: [case["id"] for case in cases if case["split"] == split] for split in ("development", "holdout")}
        else:
            scope = dict(development=list(DEVELOPMENT_CASES), holdout=list(HOLDOUT_CASES)) if engine == "web" else {}
        for item in items:
            if scope:
                item["evaluation_scope"] = {**scope, "engine": engine}
            if item["status"] == "evaluating" and (pid, item["id"]) not in self.jobs:
                item["status"] = "interrupted"
            item["can_resume"] = bool(item.get("evaluation_plan_sha") and item["status"] in {"failed", "interrupted"})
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

    def start(self, pid, cid, body, *, resume=False):
        from .benchmark import run_case
        engine = self.services.storage.get_project(pid)["engine"]
        if engine not in {"web", "godot"}:
            raise ValueError("当前独立行为评测支持 Web 和 Godot 项目")
        cfg = copy.deepcopy(self.services.settings.section("llm"))
        if not cfg.get("model") or not cfg.get("base_url"):
            raise ValueError("请先配置真实模型连接")
        from urllib.parse import urlsplit
        if not cfg.get("api_key") and urlsplit(cfg["base_url"]).hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("请先配置模型凭据；本地服务可留空")
        executable = self.services.engines["godot"].executable() if engine == "godot" else self.services.engines["web"].browser()
        if not executable:
            raise ValueError("请在设置中配置 Godot 4 可执行文件" if engine == "godot" else "真实 A/B 需要已安装的 Chromium 浏览器")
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
                for skill in (item["skill"], item["baseline"]):
                    if skill and (not skill["enabled"] or skill.get("engines") and engine not in skill["engines"]):
                        raise ValueError(f"候选与基线须启用并适用于 {engine}")
                identity, spec = harness(engine) if engine == "godot" else harness()
                previous = None
                if resume:
                    if item["status"] not in {"evaluating", "interrupted", "failed"} or not item.get("evaluation_plan_sha"):
                        raise LibraryConflict("此候选没有可继续的评测，请开始新一轮 A/B")
                    previous = self.report(pid, cid)
                    body = EvaluationInput(expected_version=body.expected_version, **previous["limits"])
                cases = [case["id"] for case in spec["cases"] if case["id"] in identity["development"] + identity["holdout"]]
                order = [[case, rep, arm] for rep in range(1, body.repeat + 1)
                         for index, case in enumerate(cases) for arm in execution_order(index + rep - 1)]
                binary = Path(executable).resolve()
                plan = dict(candidate_id=cid, candidate_hash=digest(item["skill"]), baseline_hash=digest(item["baseline"]),
                    harness=identity, engine=engine, expected=order, limits=body.model_dump(exclude={"expected_version"}),
                    model={k: cfg.get(k) for k in ("model", "temperature", "max_tokens", "truncation_max_tokens",
                                                   "reasoning_effort", "explicit_cache", "model_limits")},
                    endpoint_hash=digest(cfg.get("base_url")), executable_hash=digest(
                        [str(binary), [binary.stat().st_size, binary.stat().st_mtime_ns] if binary.is_file() else None]))
                plan_sha = digest(plan)
                if resume:
                    if (previous.get("id") != item["active_evaluation"] or item["evaluation_plan_sha"] != plan_sha or previous.get("plan_sha") != plan_sha
                            or digest({k: previous.get(k) for k in plan}) != plan_sha):
                        raise LibraryConflict("评测题面、配置、模型或环境已改变，请重新开始 A/B")
                    eid = item["active_evaluation"]
                    report = previous
                    report["resumes"] += 1
                    item["evaluations"] = [entry for entry in item["evaluations"] if entry["id"] != eid]
                else:
                    eid = new_id("eval")
                    report = dict(id=eid, **plan, plan_sha=plan_sha, created_at=now(), records=[], resumes=0, status="running")
                    output = self._root(pid, cid) / eid
                    output.mkdir(parents=True, exist_ok=False)
                    if engine == "godot":
                        _write_json(output / "suite.json", spec)
                    _write_json(output / "report.json", report)
                item["evaluation_plan_sha"] = plan_sha
                item.update(status="evaluating", version=item["version"] + 1, active_evaluation=eid)
                item.pop("gate", None)
                self.workspaces.save(pid, data)
                snapshot = copy.deepcopy(item)
            job = asyncio.create_task(self._evaluate(pid, snapshot, report, cfg, executable, body, spec, run_case))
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

    async def _evaluate(self, pid, candidate, report, cfg, executable, body, spec, runner):
        eid = report["id"]
        output = self._root(pid, candidate["id"]) / eid
        expected = [tuple(key) for key in report["expected"]]
        cases = {case["id"]: case for case in spec["cases"]}
        args = SimpleNamespace(**body.model_dump(exclude={"expected_version", "repeat"}),
            currency="unknown", input_price=None, output_price=None, execution_mode="team")
        status = "failed"
        try:
            if report["resumes"]:
                report["records"] = await asyncio.to_thread(skill_trials.completed_trials, output, report)
            done = {(row["case"], row["repetition"], row["arm"]) for row in report["records"]}
            report.update(status="running")
            for field in ("gate", "finished_at", "error_type"):
                report.pop(field, None)
            _write_json(output / "report.json", report)
            for key in expected:
                if key in done:
                    continue
                case, rep, arm = key
                skill = candidate["baseline"] if arm == "baseline" else candidate["skill"]
                fields = {k: v for k, v in (skill or {}).items() if k in SkillInput.model_fields and k != "expected_version"}
                attempt, previous_calls, previous_tokens = skill_trials.prior_usage(output, key)
                folder = skill_trials.trial_directory(output, key, attempt)
                folder.mkdir()
                calls = skill_trials.TrialCalls(folder)
                def record_call(call):
                    calls.finish(call)
                    UsageLedger(self.services.storage).record(pid, "skill_evaluation", call,
                        candidate_id=candidate["id"], evaluation_id=eid, arm=arm,
                        case=case, repetition=rep, attempt=attempt)
                trial_args = copy.copy(args)
                trial_args.max_requests -= len(previous_calls)
                trial_args.max_run_tokens -= previous_tokens or 0
                if previous_tokens is None or min(trial_args.max_requests, trial_args.max_run_tokens) <= 0:
                    result = dict(case=case, mode="live", success=False, run_status="interrupted",
                        error_type="UnconfirmedUsage" if previous_tokens is None else "BudgetExhausted",
                        model_requests=0, model_responses=0, usage_complete=True,
                        usage=dict(prompt_tokens=0, completion_tokens=0))
                else:
                    # Web seed files are read from disk by the runner. Check the suite on
                    # both sides of execution before giving this attempt a reusable receipt.
                    if evaluation_suite(report["engine"])["sha256"] != spec["sha256"]:
                        raise LibraryConflict("当前题集与本轮计划不同")
                    result = await runner(cases[case], spec, folder, executable, cfg, trial_args, skill=fields or None,
                                          on_model_call=record_call, on_model_start=calls.start)
                    if evaluation_suite(report["engine"])["sha256"] != spec["sha256"]:
                        raise LibraryConflict("评测期间题集已变化")
                if previous_calls:
                    result["prior_model_calls"] = previous_calls
                result["trial_totals"] = skill_trials.trial_totals(result, previous_calls, previous_tokens)
                result.update(arm=arm, repetition=rep, attempt=attempt)
                if result.get("case") != case:
                    raise ValueError("评测结果的题号与计划不符")
                commit = asyncio.create_task(asyncio.to_thread(skill_trials.commit_trial, output, key, attempt, report["plan_sha"], result))
                try:
                    await asyncio.shield(commit)
                except asyncio.CancelledError:
                    await commit
                    raise
                report["records"].append(result)
                _write_json(output / "report.json", report)
            report["gate"] = gate(report["records"], expected, spec=spec, identity=report["harness"], limits=report["limits"])
            status = "evaluated"
        except BaseException as error:
            # Provider exception text can contain credentials. Never copy it into reports.
            report["error_type"] = type(error).__name__
            if isinstance(error, asyncio.CancelledError):
                status = "interrupted"
            report["gate"] = {"eligible": False, "reasons": ["评测中断或失败，可继续本轮或重新评测"]}
        finally:
            report.update(status=status, finished_at=now())
            _write_json(output / "report.json", report)
            with self.services.storage._lock:
                data = self.workspaces.get(pid)
                item = self._candidate(data, candidate["id"])
                item.update(status=status, version=item["version"] + 1,
                            gate={k: v for k, v in report["gate"].items() if k != "delivery_pairs"})
                item["evaluations"].append(dict(id=eid, checksum=digest(report), status=status,
                    engine=report["engine"], verdict=report["gate"].get("delivery_effect", {}).get("verdict"),
                    finished_at=report["finished_at"]))
                self.workspaces.save(pid, data)

    def report(self, pid, cid, evaluation_id=None):
        data = self.workspaces.get(pid)
        item = self._candidate(data, cid)
        eid = evaluation_id or item.get("active_evaluation")
        if not eid:
            raise ValueError("此候选尚未执行评测")
        if eid != item.get("active_evaluation") and not any(entry["id"] == eid for entry in item["evaluations"]):
            raise KeyError(eid)
        path = safe_join(self._root(pid, cid), eid + "/report.json")
        report = json.loads(path.read_text("utf-8"))
        completed = next((e for e in item["evaluations"] if e["id"] == eid), None)
        if completed and completed["checksum"] != digest(report):
            raise ValueError("评测报告校验失败，不能发布")
        return report

    def failure_patterns(self, pid):
        from .failure_patterns import analyze
        report = analyze(self.services.storage, pid)
        candidates = self.workspaces.get(pid).get("skill_candidates", [])
        for pattern in report["patterns"]:
            history = []
            for item in candidates:
                source = item.get("source_evidence") or {}
                skill = item["skill"]
                same_source = (source.get("project_id") == pid and source.get("engine") == pattern["engine"]
                               and source.get("role") == pattern["role"])
                explicit_role = pattern["role"] in skill.get("roles", [])
                if not (same_source or explicit_role) or (skill["engines"] and pattern["engine"] not in skill["engines"]):
                    continue
                for entry in item["evaluations"]:
                    if entry.get("engine", pattern["engine"]) == pattern["engine"]:
                        history.append(dict(candidate_id=item["id"], candidate_name=skill["name"],
                            evaluation_id=entry["id"], finished_at=entry.get("finished_at", ""), verdict=entry.get("verdict")))
            pattern["comparisons"] = sorted(history, key=lambda e: e["finished_at"], reverse=True)
        return report

    def report_details(self, pid, cid, evaluation_id=None):
        report = self.report(pid, cid, evaluation_id)
        # Older immutable reports can still be viewed after a candidate is re-evaluated.
        decision = report.get("gate") or {}
        if "delivery_effect" not in decision and report.get("expected") and report.get("harness"):
            spec = evaluation_suite(report.get("engine", "web"))
            original_suite = spec["sha256"] == report["harness"].get("suite")
            measured = gate(report["records"], list(map(tuple, report["expected"])), spec=spec if original_suite else None,
                            identity=report["harness"], limits=report.get("limits"))
            pairs = measured["delivery_pairs"]
            if not original_suite:
                # Keep the actual historical assertions visible when the old rubric is unavailable.
                for pair in pairs:
                    pair.update(comparable=False, verdict="证据不足")
            report["derived_delivery"] = dict(delivery_pairs=pairs, delivery_effect=measured["delivery_effect"] if original_suite
                                              else delivery_effect(pairs, len(report["expected"]) // 2, valid_plan=False))
        return report

    def publish(self, pid, cid, version):
        with self.services.storage._lock:
            data = self.workspaces.get(pid)
            item = self._candidate(data, cid, version)
            if item["status"] != "evaluated":
                raise ValueError("候选须先完成真实 A/B 评测")
            report = self.report(pid, cid)
            engine = self.services.storage.get_project(pid)["engine"]
            identity, spec = harness(engine) if engine == "godot" else harness()
            if (report["harness"] != identity or report["candidate_hash"] != digest(item["skill"])
                    or report["baseline_hash"] != digest(item["baseline"])):
                raise LibraryConflict("评测条件或候选已变化，请重新评测")
            expected = [(case, rep, arm) for case in identity["development"] + identity["holdout"]
                        for rep in range(1, report["limits"]["repeat"] + 1) for arm in ("baseline", "candidate")]
            if report.get("plan_sha"):
                checked = skill_trials.completed_trials(self._root(pid, cid) / report["id"], report)
                if checked != report["records"]:
                    raise ValueError("已完成题组与评测报告不符")
            decision = gate(report["records"], expected, spec=spec, identity=identity)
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
