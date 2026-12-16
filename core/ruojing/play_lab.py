"""Creator-initiated search. Only fresh, independent previews can confirm a finding."""
import asyncio
from contextlib import closing
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .iteration import ensure_idle
from .operations import OperationError
from .play_lab_search import (LOSSES, SCORE_ENDS, WINS, Goal, LabResult, LabTrial, Trace, achieved, action_name,
                              choose_goal, next_route, phase, phase_field, rank, reported_phase, reward, seed_route,
                              signature, unfinished_score)
from .playtesting import DEVICE_INPUTS, Expectation, scenario_key
from .project_baselines import verify_project_scenario
from .runtime.rollout import RunLease
from .runtime.tools import ToolContext, ToolFailure
from .storage import FileConflictError, _write_json, safe_join
from .verification import assert_revision
from .web_artifact import DSL_ENTRY
from .world_evidence import INVALID_RECORD, state_fields


class LabRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    route_id: str | None = Field(None, pattern=r"^pt_[a-f0-9]{32}$")
    goal: Literal["auto", "win", "score", "explore"] = "auto"
    budget: int = Field(5, ge=3, le=6, strict=True)


class LabPin(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


class Receipt(BaseModel):
    id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")
    report_sha: str = Field(pattern=r"^[a-f0-9]{64}$")


class LabRun(BaseModel):
    request: LabRequest
    goal: Goal
    reports: list[Receipt] = Field(min_length=1, max_length=6)


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/last-play-lab.json")


def select_seed(reports, request):
    choices = []
    for _, report in reports:
        if request.route_id and report["id"] != request.route_id:
            continue
        try:
            scenario = seed_route(report)
        except ValueError:
            if request.route_id:
                raise ValueError("该起点不适用，请选用 40 步、20 秒操作预算内的普通试玩。") from None
            continue
        final = state_fields(report["steps"][-1]["observation"])
        if not final or not state_fields(report["initial"]):
            continue
        outcome = phase(final)
        priority = (reward(final) is not None,) if request.goal == "score" else (outcome in LOSSES, outcome not in WINS)
        choices.append((priority, scenario))
    if not choices:
        raise ValueError("没有当前版本可用的起点。请用时光机对照或回归一条有 __ruojingInspect() 状态的短路线。")
    return max(choices, key=lambda pair: pair[0])[1]


def _checked_trace(report, pid, revision, reference=None):
    trace = Trace.read(report)
    scenario = trace.scenario
    env = report.get("capture_environment", {})
    mobile = scenario.device == "mobile"
    if (report["revision"] != revision or report.get("evidence_scope") != "choice_preview"
            or report["report_url"] != f'/files/{pid}/runtime/playtests/{report["id"]}/report.json'
            or report.get("preview_source") != "play_lab" or scenario.seed is None
            or scenario.entry not in {"index.html", DSL_ENTRY} or scenario.visual_setup or scenario.standalone
            or scenario.audio_check or scenario.record or env.get("visual_setup")
            or report["device"] != scenario.device or env.get("seed") != scenario.seed
            or env.get("width") != (scenario.width or (390 if mobile else 1440))
            or env.get("height") != (scenario.height or (844 if mobile else 900))
            or any(step.expect or step.allow_blocked for step in scenario.steps)):
        raise ValueError("探索报告的版本、设备、种子或预演范围不符。")
    if reference is None:
        if trace.problem:
            raise ValueError("起点重放未完成：" + trace.problem)
    else:
        if scenario.model_dump(exclude={"steps"}) != reference.scenario.model_dump(exclude={"steps"}):
            raise ValueError("探索路线的回放条件不同。")
        if not trace.problem and signature(trace.states[0]) != signature(reference.states[0]):
            trace.problem = "初始状态与起点不同，不能对照"
        if not trace.problem:
            for index, (original, changed) in enumerate(zip(reference.keys, trace.keys), 1):
                if original != changed:
                    break
                if signature(trace.states[index]) != signature(reference.states[index]):
                    trace.problem = f"改动前第 {index} 步状态已经不同，不能对照"
                    break
    return trace


def _reordered(reference, trace):
    """Compare input multisets with the original time slots held fixed."""
    first, second = reference.scenario.steps, trace.scenario.steps
    if len(first) != len(second) or any(a.duration_ms != b.duration_ms for a, b in zip(first, second)):
        return False
    before = [action_name(s) for s in first]
    after = [action_name(s) for s in second]
    return before != after and sorted(before) == sorted(after)


def _change(reference, trace):
    before, after = reference.keys, trace.keys
    differences = [index for index in range(max(len(before), len(after))) if before[index:index + 1] != after[index:index + 1]]
    if not differences:
        return "起点重放"
    index = differences[0]
    if index == len(before):
        return f"追加 {len(after) - index} 步 · {action_name(trace.scenario.steps[index])}"
    if index == len(after):
        return f"缩短至 {index} 步"
    original, changed = reference.scenario.steps[index], trace.scenario.steps[index]
    if _reordered(reference, trace):
        if len(differences) == 2:
            return f"交换第 {index + 1}、{differences[1] + 1} 步的输入 · {action_name(original)} 与 {action_name(changed)}"
        slots = "、".join(str(i + 1) for i in differences)
        return f"调整第 {slots} 步的操作顺序"
    if action_name(original) == action_name(changed):
        change = f"{action_name(changed)} {original.duration_ms} → {changed.duration_ms} ms"
    else:
        change = f"{action_name(original)} → {action_name(changed)}"
    return f"第 {index + 1} 步：{change}" + (f"，共 {len(differences)} 处不同" if len(differences) > 1 else "")


def _late_gain(reference, trace, metric):
    """Describe a verified reversal on aligned turns, without attributing it to a single change."""
    a, b = reference.scenario, trace.scenario
    if (a.device != b.device or a.seed is None or a.seed != b.seed or len(a.steps) != len(b.steps)
            or any(reported_phase(t.final) not in SCORE_ENDS | WINS | LOSSES for t in (reference, trace))):
        return ""
    inputs = DEVICE_INPUTS[a.device]
    first = next((i for i, (x, y) in enumerate(zip(reference.keys, trace.keys)) if x != y), None)
    if (first is None or signature(reference.states[:first + 1]) != signature(trace.states[:first + 1])
            or a.steps[first].action not in inputs or action_name(a.steps[first]) == action_name(b.steps[first])):
        return ""
    points = []
    for i, (x, y) in enumerate(zip(a.steps, b.steps)):
        if (x.action != y.action or x.duration_ms != y.duration_ms
                or x.action not in inputs | {"wait", "inspect"}
                or any(s.hold or s.at_ms is not None or s.end_x is not None for s in (x, y))):
            return ""
        if i < first:
            continue
        old, new = reference.states[i + 1].get(metric), trace.states[i + 1].get(metric)
        if any(type(v) is not int or abs(v) > 10**12 for v in (old, new)):
            return ""
        if x.action in inputs:
            points.append((i + 1, old, new))
        elif (old, new) != points[-1][1:]:
            return ""
    _, old, new = points[0]
    if new >= old:
        return ""
    for n, left, right in points[1:]:
        if right > left:
            return (f"第 {first + 1} 步后，新路线 {new}，原路线 {old}。到第 {n} 步后新路线首次领先，"
                    f"{right} 比 {left}。检查玩家能否提前看见这次取舍，结算时能否找到值得再试的一步。")
    return ""


def _trial(reference, trace, metric, replay):
    final = {} if trace.problem else trace.final
    score = final.get(metric)
    frame = next((item.get("url") for item in trace.report["screenshots"]
                  if item.get("step_index") == len(trace.scenario.steps) - 1), None)
    return LabTrial(id=trace.report["id"], report_url=trace.report["report_url"],
                    frame_url=frame if not trace.problem else None,
                    change="独立复跑" if replay else _change(reference, trace),
                    actions=[f"{action_name(step)} · {step.duration_ms}ms" for step in trace.scenario.steps],
                    phase=final.get(phase_field(final)), score=score if type(score) in (int, float) else None,
                    new_states=0 if trace.problem else len(trace.visited - reference.visited),
                    discovery=None if trace.problem else trace.discovery(reference),
                    signals=[] if trace.problem else trace.signals(), problem=trace.problem)


def _best(traces, goal, metric):
    reference = traces[0]
    winners = [index for index, trace in enumerate(traces[1:], 1) if achieved(trace, goal, metric, reference)]
    return max(winners, key=lambda index: rank(traces[index], goal, metric, reference), default=None)


def summarize(run, traces):
    reference = traces[0]
    metric, goal = reward(reference.final), run.goal
    if goal == "score" and not metric:
        raise ValueError("起点没有可比较的数值得分字段，请改用探索新状态。")
    if run.request.goal not in {"auto", goal}:
        raise ValueError("探索目标与请求不符。")
    if len(traces) > run.request.budget or len({trace.report["id"] for trace in traces}) != len(traces):
        raise ValueError("探索报告重复或超出预算。")
    replay = len(traces) >= 3 and traces[-1].keys in {trace.keys for trace in traces[1:-1]}
    candidates = traces[:-1] if replay else traces
    if len({trace.keys for trace in candidates}) != len(candidates):
        raise ValueError("探索候选操作重复。")
    best = _best(candidates, goal, metric)
    trials = [_trial(reference, trace, metric, replay and index == len(traces) - 1) for index, trace in enumerate(traces)]
    if goal == "score":
        for trial, trace in zip(trials[1:], traces[1:]):
            if not trial.problem and unfinished_score(trace, reference):
                trial.score = None
                trial.problem = "起点已结算，这条路线尚未确认结算，局中分数不能对比。"
    if goal == "win" and phase(reference.final) in WINS:
        status, detail = "already_won", "起点已经获胜，没有把原路线当作新发现。"
        suggestion = "选择失败路线再寻路，或改为探索新状态。"
    elif len(trials) > 1 and all(trial.problem for trial in trials[1:]):
        status, detail = "unstable", "所有候选的状态或输入都无法可靠对照。"
        suggestion = "逐页检查报告中的操作目标和改动前的状态差异，缩短起点后再试。"
    elif best is None:
        status, detail = "not_found", "本次未找到达到目标的可比较路线，不代表目标不可达。"
        suggestion = "检查各次试玩的停滞或失败位置，录制更接近目标的起点后再试。"
    elif (not replay or traces[-1].problem or traces[-1].keys != traces[best].keys
          or signature(traces[best].states) != signature(traces[-1].states)):
        status, detail = "unstable", "候选未通过独立复跑，不能认定结果可复现。"
        suggestion = "先核对初始状态、输入时长和每一步的状态漂移，再判断玩法是否需要调整。"
    else:
        status = "confirmed"
        if goal == "win":
            detail = f"找到获胜路线，独立复跑再次观察到 {trials[best].phase}。"
            suggestion = f"{trials[best].change}。在这个分歧点之前检查方向或风险提示，保留两条路线复测。"
        elif goal == "score":
            detail = f"{metric} 终值由 {trials[0].score} 提高到 {trials[best].score}，独立复跑一致。"
            reversal = _late_gain(reference, traces[best], metric)
            if _reordered(reference, traces[best]):
                hint = reversal or "核对玩家在选择前能否看出资源和下一步收益。"
                suggestion = f"{trials[best].change}。操作次数相同。{hint}"
            elif reversal:
                suggestion = f"{trials[best].change}。{reversal}"
            elif len(reference.keys) == len(traces[best].keys):
                suggestion = f"{trials[best].change}。核对玩家做决定之前能否看出选项差别和收益。"
            else:
                suggestion = f"{trials[best].change}。核对额外输入与收益是否相称，再决定是否调整奖励。"
        else:
            detail = f"相对起点路线发现 {trials[best].new_states} 个不同状态，独立复跑一致。"
            suggestion = f"{trials[best].change}。检查新局面下的操作反馈和返回路径，排除单纯计数增长。"
    return LabResult(revision=run.request.expected_revision, source_name=reference.scenario.name.removeprefix("自主探索 · "),
                     seed=reference.scenario.seed, device=reference.scenario.device,
                     goal=goal, metric=metric, budget=run.request.budget, status=status, best_index=best,
                     detail=detail, suggestion=suggestion, trials=trials)


def load_lab(store, pid, revision, warnings):
    from .tools.playtest import verified_playtest_report

    path = _path(store, pid)
    if not path.exists():
        return None, []
    try:
        run = LabRun.model_validate_json(path.read_bytes())
        if run.request.expected_revision != revision:
            warnings.append("最近的自主探索属于旧版本，未纳入。")
            return None, []
        traces = []
        for receipt in run.reports:
            report = verified_playtest_report(store, pid, receipt.id, receipt.report_sha, allow_preview=True)
            traces.append(_checked_trace(report, pid, revision, traces[0] if traces else None))
        return summarize(run, traces), traces
    except INVALID_RECORD:
        warnings.append("自主探索报告或截图无法核对，未纳入。")
        return None, []


async def explore(services, pid, request):
    from .tools.playtest import PLAY_LAB_PREVIEW_KEY, record_playtest, verify_playtest_files
    from .world_model import world_snapshot

    store, revision = services.storage, request.expected_revision
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        model, reports = await asyncio.to_thread(world_snapshot, store, pid)
        scenario = select_seed(reports, request)
        context = ToolContext(services, pid, role="playtester", verification_revision=revision,
                              active_call_key=PLAY_LAB_PREVIEW_KEY)
        traces, receipts = [], []

        async def play(route):
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            try:
                evidence, _ = await record_playtest(context, route)
            except (OperationError, ToolFailure) as error:
                raise ValueError(str(error)) from None
            assert_revision(store, pid, revision)
            report = verify_playtest_files(store, pid, evidence, allow_preview=True)
            if scenario_key(report["scenario"]) != scenario_key(route.model_dump()):
                raise ValueError("试玩操作与计划不一致。")
            traces.append(_checked_trace(report, pid, revision, traces[0] if traces else None))
            receipts.append(Receipt.model_validate(evidence))

        await play(scenario)
        reference = traces[0]
        goal, metric = choose_goal(request.goal, reference, model), reward(reference.final)
        if goal == "score" and not metric:
            raise ValueError("起点没有可比较的数值得分字段，请改用探索新状态。")
        while len(traces) < request.budget - 1:
            if goal == "win" and any(not trace.problem and phase(trace.final) in WINS for trace in traces):
                break
            candidate = next_route(traces, goal, metric, model)
            if candidate is None:
                break
            await play(candidate)
        best = _best(traces, goal, metric)
        if best is not None:
            await play(traces[best].scenario)
        run = LabRun(request=request, goal=goal, reports=receipts)
        result = summarize(run, traces)
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            _write_json(_path(store, pid), run.model_dump())
        return result


async def pin_exploration(services, pid, request):
    store = services.storage
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, request.expected_revision)
        result, traces = await asyncio.to_thread(load_lab, store, pid, request.expected_revision, [])
        if (not result or result.status != "confirmed" or result.goal == "explore"
                or result.trials[result.best_index].id != request.evidence_id):
            raise FileConflictError("仅能锁定本版最近一次复跑一致的获胜或提分路线，请刷新后重试。")
        trace = traces[result.best_index]
        victory = result.goal == "win"
        path = phase_field(trace.final) if victory else result.metric
        scenario = trace.scenario.model_copy(deep=True)
        scenario.name = "自主探索 · 获胜体验锁" if victory else f"自主探索 · {path} 提分体验锁"
        scenario.steps[-1].capture = True
        scenario.steps[-1].expect = Expectation(area="ending" if victory else "progress", path=path, value=trace.final[path])
        return await verify_project_scenario(services, pid, scenario, request.expected_revision)
