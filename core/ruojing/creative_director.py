"""Translate verified play traces into bounded, reproducible mechanic experiments."""
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel

from .iteration import ValidationBrief
from .play_lab_search import LOSSES, STARTS, WINS, Trace, action_name, phase, reward, signature
from .world.evidence import INVALID_RECORD, world_input
from .world.model import WorldRoute

Mechanic = Literal["rewind", "switch", "cargo"]


class CreativeCue(BaseModel):
    kind: Literal["lost", "loop", "idle", "gain"]
    route: WorldRoute
    step: int
    detail: str


class CreativeIdea(BaseModel):
    id: Mechanic
    title: str
    cue: CreativeCue | None
    transfer: str
    controls: str
    brief: ValidationBrief


class CreativeDeck(BaseModel):
    revision: str
    fingerprint: str
    ideas: list[CreativeIdea]
    warnings: list[str]


DESIGNS = {
    "rewind": ("雾港回声", "先看航线，再逐站选左或右。失误时可回溯一次，重选该站。",
        ValidationBrief(question="在容易失手的地方给一次重选，玩家会主动纠错而不是直接重开吗？",
            features=["记忆航线", "一次回溯"], keep_if="首次失误后，玩家能不经提示使用回溯，换边并完成航程。",
            change_if="玩家误以为回溯会重置整局，或只靠盲猜反复重开。")),
    "switch": ("潮汐换轨", "预看整条航线。首站任选，之后换边耗一格电；允许漏掉一盏灯。",
        ValidationBrief(question="把后续路线和换轨成本一起亮出来，玩家会主动放弃眼前的一盏灯吗？",
            features=["全程预告", "有限换轨"], keep_if="玩家能指出应该略过哪盏灯，并在电量用完前规划出通关路线。",
            change_if="两次尝试后仍逐灯追赶，或不明白为何无法换轨。")),
    "cargo": ("满载归航", "每站选装载或入库。超载会清空船舱，已入库的货物安全；终点自动入库。",
        ValidationBrief(question="让未入库的收益承担超载风险，玩家会根据下一站的货量改变决定吗？",
            features=["连站累积", "主动入库"], keep_if="玩家会为后续大单提前入库，并能解释为什么放弃当站货物。",
            change_if="玩家反复超载却不知道损失了什么，或无需查看后续货量就能过关。")),
}


def _cues(route, trace):
    signals = trace.signal_steps()
    for index, step in enumerate(trace.scenario.steps, 1):
        before, after = trace.states[index - 1:index + 1]
        if phase(before) in WINS | LOSSES:
            break
        for kind, (position, detail) in signals.items():
            if index == position:
                yield CreativeCue(kind=kind, route=route, step=index, detail=f"{detail} · {action_name(step)[:60]}")
        metric = reward(after)
        if metric and type(before.get(metric)) in (int, float) and after[metric] > before[metric]:
            yield CreativeCue(kind="gain", route=route, step=index,
                              detail=f"第 {index} 步 {metric} 从 {before[metric]} 增至 {after[metric]} · {action_name(step)[:60]}")


def _cargo_goal(loads, limit):
    banked = {0: 0}
    for amount in loads:
        choices = {0: max(score + load for load, score in banked.items())}
        for load, score in banked.items():
            if load + amount <= limit:
                choices[load + amount] = score
        banked = choices
    return max(score + load for load, score in banked.items())


def _inputs(trace):
    actions = []
    for index, step in enumerate(trace.scenario.steps, 1):
        before, after = map(phase, trace.states[index - 1:index + 1])
        if before in WINS | LOSSES:
            break
        action = world_input(trace.report["steps"][index - 1]["action"])
        if action and not (before in STARTS and after not in STARTS):
            actions.append((index, action[0], step.duration_ms))
    return actions


def _course(mechanic, model, trace, cue):
    actions = _inputs(trace) if trace else []
    count = min(8, max(5, len(actions)))
    position = sum(index < cue.step for index, *_ in actions) if cue else count // 2
    start = max(0, min(len(actions) - count, position - count // 2))
    window = actions[start:start + count]
    pivot = min(count - 2, max(1, position - start))
    seed = [trace.scenario.seed, actions] if actions else [model.revision, model.canvas_revision]
    digest = sha256(signature(seed).encode()).digest()
    stations = [value % 2 for value in digest[:count]]
    lanes = {"key:ArrowLeft": 0, "key:KeyA": 0, "key:ArrowRight": 1, "key:KeyD": 1}
    for index, (_, action, _) in enumerate(window):
        stations[index] = lanes.setdefault(action, len(lanes) % 2)
    goal, limit = count, 1
    mapping = "相同操作映射到同一航道"
    if mechanic == "switch":
        side = stations[pivot - 1]
        stations[pivot:pivot + 2] = [1 - side, side]
        if stations.count(1 - side) == 1:
            stations[-1 if pivot + 2 < count else 0] = 1 - side
        switches = sum(left != right for left, right in zip(stations, stations[1:]))
        limit, goal = switches - 2, count - 1
        mapping = "按操作分配航道，再加入换轨挑战"
    elif mechanic == "cargo":
        stations = [1 + value % 3 for value in digest[:count]]
        for index, (_, action, _) in enumerate(window):
            repeated = index > 0 and action == window[index - 1][1]
            stations[index] = min(3, stations[index - 1] + 1) if repeated else 1
        stations[pivot] = 3
        limit = 4 + digest[-1] % 2
        goal = _cargo_goal(stations, limit)
        mapping = "连续相同操作逐站加货，最多 3 箱"
    detail = {"rewind": "起雾，需凭记忆选边", "switch": "设置折返，考验换轨取舍", "cargo": "放置 3 箱大单"}[mechanic]
    basis = f"取 {len(window)} 次操作，{mapping}" if actions else "按当前设计版本生成"
    course = dict(mechanic=mechanic, stations=stations, focus=pivot + 1, goal=goal, limit=limit)
    return course, f"{basis}。共 {count} 站，第 {pivot + 1} 站{detail}。"


def directions(model, reports):
    routes = {route.id: route for route in model.routes}
    traces, cues = {}, {}
    for _, report in reports:
        try:
            trace = Trace.read(report)
            if trace.problem:
                continue
            route = routes[report["id"]]
            for cue in _cues(route, trace):
                cues.setdefault(cue.kind, cue)
            traces[route.id] = trace
        except INVALID_RECORD:
            continue
    ideas, courses = [], {}
    for mechanic, (title, controls, brief) in DESIGNS.items():
        cue = {"rewind": cues.get("lost"), "switch": cues.get("loop") or cues.get("idle"),
               "cargo": cues.get("gain")}[mechanic]
        trace = traces[cue.route.id] if cue else next(iter(traces.values()), None)
        courses[mechanic], transfer = _course(mechanic, model, trace, cue)
        ideas.append(CreativeIdea(id=mechanic, title=title, cue=cue, transfer=transfer, controls=controls, brief=brief))
    ideas.sort(key=lambda idea: idea.cue is None)
    return ideas, courses


def creative_focus(model, reports):
    ideas, _ = directions(model, reports)
    return [dict(title=idea.title, question=idea.brief.question, mechanics=idea.brief.features,
                 clue=dict(report=idea.cue.route.id, step=idea.cue.step, observation=idea.cue.detail) if idea.cue else None)
            for idea in ideas]
