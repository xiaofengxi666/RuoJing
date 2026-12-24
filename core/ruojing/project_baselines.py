"""Creator-pinned play scenarios and the fresh evidence required by each run."""
import json
from contextlib import closing
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .capabilities import BROWSER_ENGINES
from .events import now
from .history import evidence_revision
from .operations import OperationError
from .playtest_evidence import effective_attempts, failure_kind, playtest_status
from .playtesting import (Expectation, HOLD_LEAD_MS, KEYS, PlayScenario, PlayStep, ReplayScenario,
                          gameplay_checks, is_controlled_visual, scenario_key)
from .round_outcome import WINS, phase, resolve_round
from .storage import FileConflictError, _write_json, new_id, safe_join
from .world_state import read_state

MAX_BASELINES = 6
_PHASE_KEYS = ("phase", "status", "mode", "screen", "state")
_PROGRESS_KEYS = ("score", "points", "level", "stage", "wave", "coins", "gold", "hp", "health", "lives", "moves", "turns", "steps", "combo", "kills")
_ENDING_VALUES = {"win", "won", "victory", "lose", "lost", "over", "gameover", "game_over", "ended", "end", "result", "cleared", "clear", "dead"}
_START_VALUES = {"title", "menu", "start", "ready", "intro", "idle", "home"}


class RecordedEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["key", "click", "touch", "wait"]
    t: float = Field(0, ge=0, le=3_600_000)
    code: str = Field("", max_length=32)
    duration_ms: int = Field(150, ge=0, le=5000)
    x: float = Field(0, ge=0, le=1920)
    y: float = Field(0, ge=0, le=1200)
    selector: str = Field("", max_length=200)
    state: dict | None = None


class RecordedTraceIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    device: Literal["desktop", "mobile"] = "desktop"
    width: int | None = Field(None, ge=320, le=1920)
    height: int | None = Field(None, ge=320, le=1200)
    events: list[RecordedEvent] = Field(min_length=1, max_length=64)
    seed: int | None = Field(None, ge=0, le=4294967295, strict=True)


class RecordedBaselineIn(RecordedTraceIn):
    name: str = Field(min_length=2, max_length=120)
    initial_state: dict | None = None
    final_state: dict | None = None
    expect: Expectation | None = None
    replace_id: str | None = Field(None, pattern=r"^base_[a-f0-9]{12}$")
    replace_expected_revision: int | None = Field(None, ge=1, strict=True)


def observed_fields(value, *, arrays=False) -> dict[str, str | int | float | bool]:
    return read_state({"state": value}, ignored=(), arrays=arrays).fields


def infer_state_expectation(initial_state: dict | None, final_state: dict | None) -> Expectation | None:
    """Derive a concrete, jitter-tolerant gameplay assertion from __ruojingInspect() before/after diffs."""
    before = observed_fields(initial_state)
    after = observed_fields(final_state)
    if not after:
        return None
    ending = resolve_round(after)
    if ending.conflict:
        return None
    if ending.label in WINS and phase(before) not in WINS:
        return Expectation.victory(after)
    for key in _PHASE_KEYS:
        if key in after and before.get(key) != after[key]:
            val = after[key]
            lowered_after = str(val).lower()
            if lowered_after.strip() in WINS and ending.label not in WINS:
                continue
            lowered_before = str(before.get(key, "")).lower()
            if lowered_after in _ENDING_VALUES:
                area = "ending"
            elif lowered_before in _START_VALUES:
                area = "start"
            else:
                area = "progress"
            return Expectation(area=area, source="state", path=key, operator="equals", value=val)
    for path, val in after.items():
        leaf = path.rsplit(".", 1)[-1].lower()
        prev = before.get(path)
        if leaf in _PROGRESS_KEYS and type(val) in (int, float) and type(prev) in (int, float) and val != prev:
            op = "greater_than" if val > prev else "less_than"
            return Expectation(area="progress", source="state", path=path, operator=op, value=prev)
    for path, val in after.items():
        if path in before and before[path] != val:
            return Expectation(area="progress", source="state", path=path, operator="changed", value=None)
    for key in _PHASE_KEYS:
        if key in after:
            return Expectation(area="controls", source="state", path=key, operator="equals", value=after[key])
    return None


def freeze_recorded_trace(
    name: str,
    device: Literal["desktop", "mobile"],
    events: list[RecordedEvent | dict],
    *,
    entry: str = "index.html",
    width: int | None = None,
    height: int | None = None,
    seed: int | None = None,
    initial_state: dict | None = None,
    final_state: dict | None = None,
    expect: Expectation | None = None,
) -> PlayScenario:
    """Convert raw human playtest events into a bounded, deterministic PlayScenario."""
    parsed = [ev if isinstance(ev, RecordedEvent) else RecordedEvent.model_validate(ev) for ev in events]
    usable: list[RecordedEvent] = []
    for ev in parsed:
        if ev.kind == "key":
            if ev.code not in KEYS:
                continue
            usable.append(ev)
        elif ev.kind in ("click", "touch"):
            usable.append(ev)
        elif ev.kind == "wait" and ev.duration_ms > 0:
            usable.append(ev)
    if not any(ev.kind in ("key", "click", "touch") for ev in usable):
        raise ValueError("录制记录中没有有效的键盘、点击或触控操作，无法冻结为回归基线")

    assertion = expect.model_copy(update={"criterion_id": None}) if expect is not None else infer_state_expectation(initial_state, final_state)
    if assertion is None:
        # Also inspect last event state as fallback when final_state wasn't passed separately.
        last_state = next((ev.state for ev in reversed(usable) if isinstance(ev.state, dict)), None)
        assertion = infer_state_expectation(initial_state, last_state)
    if assertion is None:
        raise ValueError("未能从录制前后状态自动识别玩法断言；请填写一项预期状态或页面文本断言后再验证保存")

    steps, _ = recorded_steps(usable)
    first_input = next(index for index, step in enumerate(steps) if step.action != "wait")
    steps[first_input].capture = True
    steps[-1].capture = True
    steps[-1].expect = assertion
    return PlayScenario(name=name.strip(), entry=entry, device=device, steps=steps, seed=seed, width=width, height=height)


def recorded_steps(events: list[RecordedEvent]) -> tuple[list[PlayStep], list[int]]:
    steps: list[PlayStep] = []
    positions = []
    budget_ms = 0
    prev_end_t: float | None = None
    for ev in events:
        if prev_end_t is not None and ev.kind != "wait":
            gap = int(round(ev.t - prev_end_t))
            if gap > 280:
                wait_ms = min(gap, 1500)
                steps.append(PlayStep(action="wait", label="等待节拍", duration_ms=wait_ms))
                budget_ms += wait_ms + 150
        dur = max(60, min(2500, int(ev.duration_ms or 150)))
        if ev.kind == "key":
            step = PlayStep(action="key", label=f"按键 {ev.code}", key=ev.code, duration_ms=dur)
        elif ev.kind == "click":
            target_label = ev.selector or f"({int(ev.x)}, {int(ev.y)})"
            step = PlayStep(
                action="click",
                label=f"点击 {target_label}"[:120],
                selector=ev.selector,
                x=float(ev.x),
                y=float(ev.y),
                duration_ms=min(dur, 500),
            )
        elif ev.kind == "touch":
            target_label = ev.selector or f"({int(ev.x)}, {int(ev.y)})"
            step = PlayStep(
                action="touch",
                label=f"触控 {target_label}"[:120],
                selector=ev.selector,
                x=float(ev.x),
                y=float(ev.y),
                duration_ms=min(dur, 800),
            )
        else:
            step = PlayStep(action="wait", label="等待", duration_ms=min(dur, 1500))
        positions.append(len(steps))
        steps.append(step)
        budget_ms += step.duration_ms + 150 + (HOLD_LEAD_MS if step.hold else 0)
        if len(steps) > 40 or budget_ms > PlayScenario.max_step_ms:
            raise ValueError("录制路线含等待节拍后超过 40 步或时长上限，请缩短录制或提前结束回放")
        prev_end_t = ev.t + dur
    return steps, positions


class ProjectBaselines:
    def __init__(self, storage):
        self.storage = storage

    def path(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "playtest-baselines.json")

    def list(self, pid):
        path = self.path(pid)
        items = json.loads(path.read_text("utf-8")) if path.exists() else []
        if not isinstance(items, list) or len(items) > MAX_BASELINES:
            raise ValueError("项目回归基线记录无效")
        return items

    def replay_path(self, pid):
        self.storage.get_project(pid)
        return safe_join(self.storage.project_dir(pid), "runtime/playtest-regression.json")

    def regression_status(self, pid):
        with self.storage._lock:
            path = self.replay_path(pid)
            report = json.loads(path.read_text("utf-8")) if path.exists() else None
            return dict(current_revision=self.storage.game_revision(pid, verify_content=True),
                        items=self.regression_items(pid), report=report)

    def regression_items(self, pid):
        from .example_regression import example_scenarios
        project = self.storage.get_project(pid)
        legacy = [] if project.get("example_revision") else example_scenarios(project)
        return [*legacy, *self.list(pid)]

    def install_template(self, pid, version, scenarios, *, source: Literal["template", "example"] = "template"):
        items = [dict(id=new_id("base"), revision=1, version_id=version["id"], evidence_id=None,
                      source_revision=evidence_revision(version), source=source, scenario=scenario.model_dump())
                 for scenario in scenarios]
        _write_json(self.path(pid), items)

    def save(self, pid, version_id, evidence_id, *, replace_id=None, expected_revision=None):
        with self.storage._lock:
            engine = self.storage.get_project(pid)["engine"]
            if engine not in BROWSER_ENGINES:
                raise ValueError("项目回归基线仅支持 Web 和 DSL 的 Web 导出")
            items = self.list(pid)
            previous = None
            if replace_id is not None:
                previous = next((item for item in items if item["id"] == replace_id), None)
                if previous is None:
                    raise KeyError(replace_id)
                if previous["revision"] != expected_revision:
                    raise FileConflictError("基线已被修改，请刷新后重新选择")
            version = self.storage.history.get(pid, version_id)
            entry = next((entry for task in version["evidence"]["tasks"]
                          for entry in [*(task.get("experience") or {}).get("evidence", []), *task.get("playtests", [])]
                          if entry["id"] == evidence_id), None)
            if entry is None:
                raise KeyError(evidence_id)
            if entry.get("ok") is not True or entry.get("revision") != evidence_revision(version):
                raise ValueError("只能使用选定版本实际通过的试玩记录")
            scenario = PlayScenario.model_validate(entry.get("scenario"))
            if engine == "dsl":
                from .web_artifact import DSL_ENTRY
                if scenario.entry not in {"index.html", DSL_ENTRY}:
                    raise ValueError("DSL 基线只接受导出的 Web 游戏入口")
            inputs = {"touch"} if scenario.device == "mobile" else {"key", "click"}
            expectations = [step.expect for step in scenario.steps if step.expect]
            checks = entry.get("checks", [])
            if (is_controlled_visual(entry) or not inputs.intersection(entry.get("input_actions", []))
                    or not expectations or len(gameplay_checks(entry)) != len(expectations)
                    or not all(check.get("passed") is True for check in checks)):
                raise ValueError("基线需要真实输入和成功的玩法断言，不能使用预设画面或仅有截图的记录")
            for expectation in expectations:
                expectation.criterion_id = None
            definition = scenario.model_dump()
            key = scenario_key(definition)
            for item in items:
                if scenario_key(item["scenario"]) == key:
                    if previous is None or item is previous:
                        return item
                    raise FileConflictError("已有相同场景的基线，请选择不同记录")
            if previous is None and len(items) >= MAX_BASELINES:
                raise ValueError(f"每个项目最多保留 {MAX_BASELINES} 条基线，请明确替换已有基线")
            item = dict(id=replace_id or new_id("base"), revision=previous["revision"] + 1 if previous else 1,
                        version_id=version_id, evidence_id=evidence_id, source_revision=entry["revision"], scenario=definition)
            if previous is None:
                items.append(item)
            else:
                items[items.index(previous)] = item
            _write_json(self.path(pid), items)
            return item


def current_result(run, baseline, revision):
    result = run.get("baseline_results", {}).get(baseline["id"], {})
    if result.get("contract_hash"):
        from .acceptance import contract_hash
        if not run.get("acceptance") or result["contract_hash"] != contract_hash(run["acceptance"]):
            return {}
    if (result.get("run_id") == run["id"] and result.get("baseline_revision") == baseline["revision"]
            and result.get("revision") == revision):
        return result
    return {}


def baseline_result_status(baseline, result):
    status, evidence_id = result.get("status"), result.get("evidence_id")
    if status in {"passed", "failed"} and result.get("report_url") and evidence_id and evidence_id != baseline.get("evidence_id"):
        return status
    return "unverified"


def verified_replay(storage, run, baseline, revision):
    """Resolve a replay against its own frozen route and the current task's contract."""
    from .acceptance import contract_hash
    from .tools.playtest import verified_playtest_report

    result = current_result(run, baseline, revision)
    try:
        report = verified_playtest_report(storage, run["project_id"], result["evidence_id"], result["report_sha"])
        if (report["run_id"] == run["id"] and report["revision"] == revision
                and report.get("contract_hash") == contract_hash(run["acceptance"])
                and scenario_key(report["scenario"]) == scenario_key(baseline["scenario"])):
            return report
    except (KeyError, OSError, TypeError, ValueError):
        return None


def baseline_problems(run, revision, *, failed_only=False):
    problems = []
    for baseline in run.get("project_baselines", []):
        result = current_result(run, baseline, revision)
        status = baseline_result_status(baseline, result)
        if status == "passed":
            continue
        if not failed_only or status == "failed":
            problems.append(f'{baseline["scenario"]["name"]}（{baseline["scenario"]["device"]}）：'
                            + (result.get("detail") or "尚无本轮当前版本的重放证据"))
    return problems


def _unfinished_progress(scenario, checks, observation):
    state = (observation or {}).get("state")
    if not isinstance(state, dict) or str(state.get("phase")).lower() not in _ENDING_VALUES:
        return ""
    last = max((check.get("step", -1) for check in checks), default=-1)
    for step in reversed(scenario["steps"][last + 1:]):
        expected = step.get("expect") or {}
        if (expected.get("area") == "progress" and expected.get("source") == "state"
                and expected.get("operator") == "equals" and type(expected.get("value")) in (int, float)):
            turn = f'，turn={state["turn"]}' if type(state.get("turn")) is int else ""
            return (f'最后观测 phase={state["phase"]}{turn}，后续进度 {expected["path"]}={expected["value"]} 尚未验证。'
                    '请核对结束条件与模板路线')
    return ""


async def replay_baseline(ctx, baseline):
    from .runtime.tools import ToolFailure
    from .tools.playtest import record_playtest

    # This fallback only labels an unverified attempt. record_playtest checks
    # the actual bytes on both sides of playback and supplies the evidence revision.
    result = dict(run_id=ctx.run_id, baseline_revision=baseline["revision"],
                  revision=ctx.services.storage.game_revision(ctx.project_id))
    try:
        scenario_type = ReplayScenario if baseline.get("source") in {"template", "example"} else PlayScenario
        evidence, observation = await record_playtest(ctx, scenario_type.model_validate(baseline["scenario"]))
    except (OSError, ValueError, ToolFailure, OperationError) as error:
        return {**result, "status": "unverified", "detail": str(error)[:1000]}
    result.update(revision=evidence["revision"], evidence_id=evidence["id"], report_url=evidence["report_url"])
    if evidence.get("report_sha"):
        result["report_sha"] = evidence["report_sha"]
    checks = gameplay_checks(evidence)
    failures = []
    for check in checks:
        if check["passed"]:
            continue
        detail = (f'{check["label"]}：{check["path"]} {check["operator"]} {json.dumps(check["value"], ensure_ascii=False)}，'
                  f'实际 {json.dumps(check["actual"], ensure_ascii=False)}')
        if check.get("win_guard") is not None:
            detail += f'，本局未确认获胜，观测标签 {check.get("observed_phase") or "未知"}'
            if check["win_guard"]:
                detail += (f'，要求阶段 {json.dumps(check["win_guard"], ensure_ascii=False)}'
                           f'，实际 {json.dumps(check.get("observed_guard"), ensure_ascii=False)}')
        failures.append(detail)
    failures.extend(f'{c["label"]}：{c.get("detail") or "自检未通过"}' for c in evidence["checks"]
                    if c.get("source") == "self_test" and not c["passed"])
    if not evidence["ok"]:
        status = playtest_status(evidence) if observation is not None or evidence["checks"] else "unverified"
        if baseline.get("source") == "template" and not failures:
            if hint := _unfinished_progress(baseline["scenario"], checks, observation):
                failures.append(hint)
        return {**result, "status": status, "detail": "；".join([*failures, *evidence["errors"]])[:1000] or "试玩未通过"}
    inputs = {"touch"} if evidence["device"] == "mobile" else {"click", "key"}
    if not inputs.intersection(evidence["input_actions"]) or len(checks) != sum(bool(step.get("expect")) for step in baseline["scenario"]["steps"]):
        return {**result, "status": "unverified", "detail": "缺少实际输入或玩法断言"}
    return {**result, "status": "passed", "detail": f'{len(checks)} 项玩法断言通过'}


async def retry_measurement(ctx, baseline, result, budget, ready):
    """Allow one extra page for a transient fault, charged to the maker's remaining pages."""
    from .tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages

    first = ctx.state.get("playtests", {}).get(result.get("evidence_id"))
    if (result["status"] != "unverified" or not first or failure_kind(first) not in {"browser", "late", "capture"}
            or used_playtest_pages(budget) >= PLAYTEST_PAGE_LIMIT or not ready()
            or ctx.services.storage.game_revision(ctx.project_id) != result["revision"]):
        return result
    # A pinned baseline runs in an isolated, non-production browser context.
    # No new maker step, model call, or mutation is required for the retry.
    budget["used_playtest_pages"] = used_playtest_pages(budget) + 1
    retry = await replay_baseline(ctx, baseline)
    if retry["revision"] != result["revision"]:
        return dict(result, detail="复测期间工程版本变化，请重新验证。")
    second = ctx.state["playtests"].get(retry.get("evidence_id"))
    if retry["status"] == "passed" and (not second or len(effective_attempts([first, second])) != 1):
        retry.update(status="unverified", detail="复测缺少与原路线一致的有效采样")
    retry["previous_attempt"] = result
    return retry


async def replay_project_baselines(services, pid, revision, *, baseline_id=None, report_path=None, game_node_id=None,
                                   extra_items=(), goal_snapshot=None):
    from .experience_goals import feedback_context, goal_report_path, replay_selection
    from .iteration import ensure_idle
    from .runtime.rollout import RunLease
    from .runtime.tools import ToolContext
    from .verification import assert_revision

    store = services.storage
    def selected_items():
        items = [*store.baselines.regression_items(pid), *extra_items]
        if goal_snapshot is not None:
            identities, _ = replay_selection(store, pid, goal_snapshot)
            return [item for item in items if item["id"] in identities]
        if baseline_id is None:
            return items
        selected = [item for item in items if item["id"] == baseline_id]
        if not selected:
            raise FileConflictError("所选试玩场景已移除，请重新选择")
        return selected

    if store.get_project(pid)["engine"] not in BROWSER_ENGINES:
        raise ValueError("试玩回归仅支持 Web 和 DSL 的网页版本")
    lease = RunLease(store.project_dir(pid) / "runtime" / "project")
    try:
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            baselines = selected_items()
            target = None
            if report_path is None and not game_node_id and not baseline_id:
                # Optional goal metadata must not block an ordinary project replay.
                try:
                    target = feedback_context(store, pid, revision).target
                except (ValueError, OSError):
                    if goal_snapshot is not None:
                        raise
            if goal_snapshot is not None:
                report_path = goal_report_path(store, pid)
        if not baselines:
            raise ValueError("请先从版本历史保留一条已通过的试玩场景")

        context = ToolContext(services, pid, role="playtester", verification_revision=revision)
        results = []
        for baseline in baselines:
            assert_revision(store, pid, revision)
            if report_path is None and not game_node_id and not extra_items:
                context.state["hint_baseline"] = [baseline["id"], baseline["revision"]]
            result = await replay_baseline(context, baseline)
            scenario = baseline["scenario"]
            evidence = context.state.get("playtests", {}).get(result.get("evidence_id"))
            results.append(dict(baseline_id=baseline["id"], name=scenario["name"], device=scenario["device"],
                                baseline_revision=baseline["revision"], status=result["status"], detail=result["detail"],
                                evidence=evidence))

        with store._lock:
            assert_revision(store, pid, revision)
            if selected_items() != baselines:
                raise FileConflictError("运行期间回归基线已改变，请重新检查当前基线")
            report = dict(id=new_id("regression"), revision=revision, completed_at=now(), results=results)
            if game_node_id is not None:
                report.update(game_node_id=game_node_id, baseline_id=baseline_id)
            if target:
                report.update(experience_goal_id=target["id"], experience_goal_token=target["token"])
            _write_json(report_path or store.baselines.replay_path(pid), report)
            if report_path is None and not game_node_id and not extra_items:
                from .world_hints import remember_hint
                for item in results:
                    if item["status"] == "failed" and item["evidence"]:
                        remember_hint(store, pid, item["evidence"], baseline=item)
            return dict(current_revision=revision, items=baselines, report=report)
    finally:
        lease.close()


async def record_project_baseline(services, pid: str, body: RecordedBaselineIn) -> dict:
    """Freeze a recorded human playtest trace into a PlayScenario, verify it in an isolated browser, and save it."""
    from .runtime.rollout import RunLease
    from .web_artifact import DSL_ENTRY

    store = services.storage
    project = store.get_project(pid)
    engine = project["engine"]
    if engine not in BROWSER_ENGINES:
        raise ValueError("试玩录制冻结仅支持 Web 和 DSL 的网页版本")
    if body.replace_id is not None and body.replace_expected_revision is None:
        raise ValueError("替换已有基线时须提供 replace_expected_revision")

    entry = DSL_ENTRY if engine == "dsl" else "index.html"
    scenario = freeze_recorded_trace(
        body.name,
        body.device,
        body.events,
        entry=entry,
        width=body.width,
        height=body.height,
        seed=body.seed,
        initial_state=body.initial_state,
        final_state=body.final_state,
        expect=body.expect,
    )
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        return await verify_project_scenario(services, pid, scenario, body.expected_revision,
                                             replace_id=body.replace_id, replace_expected_revision=body.replace_expected_revision)


async def verify_project_scenario(services, pid, scenario, expected_revision, *, replace_id=None, replace_expected_revision=None):
    """Replay and save a scenario while the caller holds the project lease."""
    from .iteration import ensure_idle
    from .runtime.tools import ToolContext
    from .verification import assert_revision

    store = services.storage
    definition = scenario.model_dump()
    key = scenario_key(definition)

    def check_target():
        ensure_idle(store, pid)
        assert_revision(store, pid, expected_revision)
        items = store.baselines.list(pid)
        previous = None
        if replace_id is not None:
            previous = next((item for item in items if item["id"] == replace_id), None)
            if previous is None:
                raise KeyError(replace_id)
            if previous["revision"] != replace_expected_revision:
                raise FileConflictError("基线已被修改，请刷新后重新选择")
        elif len(items) >= MAX_BASELINES:
            raise ValueError(f"每个项目最多保留 {MAX_BASELINES} 条基线，请明确替换已有基线")
        if any(scenario_key(existing["scenario"]) == key and existing is not previous for existing in items):
            raise FileConflictError("已有相同场景的基线，请调整操作或名称后再保存")
        return items, previous

    with store._lock:
        check_target()
    context = ToolContext(services, pid, role="playtester", verification_revision=expected_revision)
    probe = dict(id=replace_id or "probe", revision=1, source="recorded", evidence_id=None, scenario=definition)
    verification = await replay_baseline(context, probe)
    if verification.get("status") != "passed":
        raise ValueError(f"录制路线在隔离浏览器重放未通过，未保存为基线：{verification.get('detail') or '验证未通过'}")

    with store._lock:
        items, previous = check_target()
        matched_version = next((version["id"] for version in reversed(store.history.list(pid))
                                if evidence_revision(version) == expected_revision), "")
        item = dict(
            id=replace_id or new_id("base"),
            revision=previous["revision"] + 1 if previous else 1,
            version_id=matched_version,
            evidence_id=verification["evidence_id"],
            report_sha=context.state["playtests"][verification["evidence_id"]]["report_sha"],
            source_revision=expected_revision,
            source="recorded",
            scenario=definition,
        )
        if previous is None:
            items.append(item)
        else:
            items[items.index(previous)] = item
        _write_json(store.baselines.path(pid), items)
    services.bus.publish("project.baselines", pid, {"id": item["id"], "revision": item["revision"]})
    return {"item": item, "verification": verification, "scenario": definition}
