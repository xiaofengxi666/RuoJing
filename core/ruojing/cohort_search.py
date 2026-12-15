"""Control-relative, one-decision browser strategies and step-level observations."""
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .play_lab_search import (DIRECTIONS, LOSSES, MAX_ROUTE_MS, STARTS, WINS, Trace, action_key,
                              action_name, phase, phase_field, reward, seed_route, signature)
from .playtesting import DEVICE_INPUTS, PlayScenario, PlayStep
from .strategy_search import COSTS, RESOURCES
from .world_evidence import INVALID_RECORD

Role = Literal["reference", "novice", "explorer", "cautious", "bold"]
ROLES = {"reference": "原路参照", "novice": "生疏型", "explorer": "探路型", "cautious": "谨慎型", "bold": "进取型"}


class CohortRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    route_id: str | None = Field(None, pattern=r"^pt_[a-f0-9]{32}$")
    rounds: int = Field(1, ge=1, le=2, strict=True)


class CohortMember(BaseModel):
    id: str
    role: Role
    name: str
    seed: int
    change: str
    changed_step: int | None
    outcome: Literal["won", "lost", "open", "excluded"]
    phase: str | None
    metric: str | None
    score: int | float | None
    actions: list[str]
    events: dict[int, Literal["lost", "won", "idle", "loop"]]
    problem: str | None
    report_url: str
    frame_url: str | None


class CohortPoint(BaseModel):
    step: int
    reached: int
    lost: int
    idle: int
    loop: int
    won: int


class CohortResult(BaseModel):
    revision: str
    route_id: str
    source_name: str
    device: str
    rounds: int
    members: list[CohortMember]
    curve: list[CohortPoint]
    hotspot: int | None
    advice: str
    warnings: list[str]


def terminal(trace):
    return next((index for index, state in enumerate(trace.states[1:], 1) if phase(state) in WINS | LOSSES),
                len(trace.scenario.steps))


def _decisions(trace):
    return [index for index, step in enumerate(trace.scenario.steps[:terminal(trace)])
            if step.action in DEVICE_INPUTS[trace.scenario.device] and not step.hold
            and (phase(trace.states[index]) not in STARTS
                 or phase(trace.states[index]) == phase(trace.states[index + 1]) == "idle")]


def select_route(reports, route_id):
    choices = []
    for _, report in reports:
        if route_id and report["id"] != route_id:
            continue
        try:
            route = seed_route(report)
            trace = Trace.read(report)
            if trace.problem or phase(trace.states[0]) in WINS | LOSSES:
                continue
            decisions = _decisions(trace)
            if not decisions:
                continue
            stop = terminal(trace)
            name = report["name"].removeprefix("自主探索 · ")[:106]
            route = route.model_copy(update={"name": "群体试玩 · " + name, "steps": route.steps[:stop]})
            priority = phase(trace.states[stop]) in WINS, len(decisions)
            choices.append((priority, report["id"], route))
        except INVALID_RECORD:
            continue
    if not choices:
        raise ValueError("请选择本版有连续状态和开局后操作的普通试玩，最多 40 步、20 秒操作预算。")
    return max(choices, key=lambda item: item[0])[1:]


@dataclass(frozen=True)
class Plan:
    role: Role
    route: PlayScenario
    change: str = "按原操作重新试玩"
    step: int | None = None


def _increased(before, after, key):
    return type(before.get(key)) in (int, float) and type(after.get(key)) in (int, float) and after[key] > before[key]


def _risk(before, after):
    return (phase(after) in LOSSES or any(_increased(after, before, key) for key in (*RESOURCES, "hp"))
            or any(_increased(before, after, key) for key in (*COSTS, "errors", "mistakes")))


def _pause(step):
    return PlayStep(action="wait", label="停顿", duration_ms=step.duration_ms)


def _strategies(trace, inputs):
    steps, states = trace.scenario.steps, trace.states
    if not inputs:
        return

    def substitute(index, donor):
        return donor.model_copy(update={"duration_ms": steps[index].duration_ms})

    first = inputs[0]
    turns = [(left, right) for left, right in zip(inputs, inputs[1:])
             if action_name(steps[left]) != action_name(steps[right])]
    if turns:
        previous, turn = turns[0]
        yield "novice", previous, substitute(previous, steps[turn]), "提前切换操作"
    else:
        yield "novice", first, _pause(steps[first]), "漏掉首次操作"

    known = {steps[index].key for index in inputs if steps[index].action == "key"}
    for index in inputs:
        step = steps[index]
        if step.action == "key":
            family = next((group for group in DIRECTIONS if step.key in group), ())
            for code in family:
                if code not in known:
                    yield "explorer", index, step.model_copy(update={"label": code, "key": code}), "试未走过的方向"
    for index in reversed(inputs[1:]):
        if action_name(steps[first]) != action_name(steps[index]):
            yield "explorer", first, substitute(first, steps[index]), "先试后段的操作"

    risk = next((index for index in inputs if _risk(states[index], states[index + 1])), None)
    pause = risk if risk is not None else turns[0][1] if turns else inputs[-1]
    yield "cautious", pause, _pause(steps[pause]), "在参照出现损失处停手" if risk is not None else "转折或收尾时停手观察"

    for left, right in turns:
        metric = reward(states[left + 1])
        if metric and _increased(states[left], states[left + 1], metric):
            yield "bold", right, substitute(right, steps[left]), f"重复上次提高 {metric} 的操作"
    for left, right in turns:
        yield "bold", right, substitute(right, steps[left]), "转折时继续上一步操作"
    for index in reversed(inputs):
        step = steps[index]
        if step.action == "key" and step.duration_ms < 2500:
            yield "bold", index, step.model_copy(update={"duration_ms": max(150, step.duration_ms * 2)}), "延长按键推进"


def strategies(trace):
    steps = trace.scenario.steps[:terminal(trace)]
    chosen, changes = {}, set()
    for role, index, change, reason in _strategies(trace, _decisions(trace)):
        if role in chosen:
            continue
        current = steps[index]
        identity = index, action_key(change)
        if identity in changes or identity[1] == action_key(current):
            continue
        proposal = [*steps[:index], change, *steps[index + 1:]]
        route = trace.scenario.model_copy(update={"steps": proposal})
        if route.step_budget_ms() > MAX_ROUTE_MS or not any(step.action in DEVICE_INPUTS[route.device] for step in proposal):
            continue
        label = f"{action_name(current)} → {action_name(change)}"
        if current.duration_ms != change.duration_ms:
            label = f"{action_name(current)} {current.duration_ms} → {change.duration_ms} ms"
        chosen[role] = Plan(role, route, f"{reason} · 第 {index + 1} 步 {label}", index + 1)
        changes.add(identity)
    return list(chosen.values())


def observe(plan, trace, control=None):
    problem = trace.problem
    if not problem and control:
        for index in range(plan.step):
            if index >= len(trace.states) or signature(trace.states[index]) != signature(control.states[index]):
                problem = f"第 {index} 步已与参照不同，不能对照" if index else "初始状态与参照不同，不能对照"
                break
    stop = 0 if problem else terminal(trace)
    seen, events = {signature(trace.states[0])}, {}
    for index in range(1, stop + 1):
        step, state = trace.scenario.steps[index - 1], trace.states[index]
        key, ending = signature(state), phase(state)
        if ending in WINS | LOSSES:
            events[index] = "won" if ending in WINS else "lost"
        elif step.action in DEVICE_INPUTS[trace.scenario.device] or step.hold:
            if key == signature(trace.states[index - 1]):
                events[index] = "idle"
            elif key in seen:
                events[index] = "loop"
        seen.add(key)
    outcome = events.get(stop)
    final = trace.states[stop] if not problem else {}
    metric = reward(final)
    report = trace.report
    frame = next((item.get("url") for item in report["screenshots"] if item.get("step_index") == stop - 1), None)
    return CohortMember(id=report["id"], seed=trace.scenario.seed, role=plan.role, name=ROLES[plan.role],
        change=plan.change, changed_step=plan.step, problem=problem, report_url=report["report_url"],
        frame_url=frame if not problem else None, phase=final.get(phase_field(final)), metric=metric,
        score=final.get(metric), actions=[action_name(step) for step in trace.scenario.steps[:stop]], events=events,
        outcome="excluded" if problem else outcome if outcome in {"won", "lost"} else "open")


def _failure_advice(members, step):
    controls = {item.seed: item.outcome for item in members if item.role == "reference"}
    losses = [item for item in members if item.role != "reference" and item.events.get(step) == "lost"]
    example = next((item for item in losses if controls.get(item.seed) == "won"), None)
    if not example:
        return "对应的原路参照也未通关。先用自主探索或手动录制找一条胜局，再检查风险提示是否足够。"
    suggestion = {
        "novice": "检查转折前的提示和误操作后的补救机会。",
        "explorer": "检查岔路或边界是否有足够的方向反馈，试着给错路留一次折返机会。",
        "cautious": "检查停顿时是否能看清倒计时或资源消耗。",
        "bold": "检查连续操作时能否及时看到停止或转向提示。",
    }[example.role]
    return f"种子 {example.seed} 的原路通关，{example.name}从第 {example.changed_step} 步改动后在此失败。{suggestion}"


def difficulty(members):
    valid = [item for item in members if item.role != "reference" and not item.problem]
    curve = []
    for step in range(1, max((len(item.actions) for item in valid), default=0) + 1):
        arrivals = [item.events.get(step) for item in valid if len(item.actions) >= step]
        curve.append(CohortPoint(step=step, reached=len(arrivals), lost=arrivals.count("lost"), won=arrivals.count("won"),
                                 idle=arrivals.count("idle"), loop=arrivals.count("loop")))
    if not valid:
        return curve, None, "没有可对照的策略样本。请检查被排除的原因，或换一条包含多种操作的路线。"
    peak = max(curve, key=lambda point: (point.lost, point.idle + point.loop))
    if peak.lost:
        advice = _failure_advice(members, peak.step)
    elif peak.idle or peak.loop:
        shared = all(item.changed_step > peak.step for item in valid if item.events.get(peak.step) in {"idle", "loop"})
        advice = "这些现象都发生在改动前，请先检查原路线。" if shared else ""
        advice += ("检查输入是否被边界或冷却挡住，以及画面是否给出反馈。未见字段变化不等于操作无效。"
                   if peak.idle >= peak.loop else "检查重复局面是否缺少方向提示；允许折返的玩法不一定有问题。")
    elif any(item.outcome == "open" for item in valid):
        return curve, None, "部分路线在观察窗口内未结束。先延长原路线再测，不能把未结束视为失败。"
    else:
        return curve, None, "这些策略都顺利通过。可换一条更长或选择更多的路线复测，不能据此断定游戏过易。"
    return curve, peak.step, f"第 {peak.step} 步有 {peak.reached} 局到达，{peak.lost} 局失败，{peak.idle} 局未见变化，{peak.loop} 局重访。{advice}"
