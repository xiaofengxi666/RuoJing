"""Bounded, observation-driven mutations of an existing browser route."""
import json
from collections import defaultdict, deque
from dataclasses import dataclass
from itertools import chain
from typing import Literal

from pydantic import BaseModel, Field

from .playtesting import DEVICE_INPUTS, KEYS, PlayScenario, PlayStep
from .round_outcome import (LOSSES, PHASE_FIELDS, SCORE_ENDS, STARTS, WINS, phase,
                            phase_field, resolve_round)
from .strategy_search import REWARDS
from .turn_order import delivery_count, order_variants, turn_budget
from .world_evidence import world_input
from .world_state import assertion_paths, read_state, state_signature

Goal = Literal["win", "score", "explore"]
PHASES = PHASE_FIELDS
PHASE_NODES = {"state:" + key for key in PHASES}
reported_phase = phase
DIRECTIONS = (("ArrowRight", "ArrowDown", "ArrowLeft", "ArrowUp"), ("KeyD", "KeyS", "KeyA", "KeyW"))
MAX_ROUTE_MS = 20_000
MAX_OBSERVED_STEPS = 4


class LabTrial(BaseModel):
    id: str
    report_url: str
    frame_url: str | None
    change: str
    actions: list[str]
    phase: str | None
    score: int | float | None
    new_states: int
    discovery: str | None = None
    signals: list[str]
    problem: str | None


class LabDecision(BaseModel):
    page: int
    strategy: Literal["observed", "one_step", "quickjs", "dsl", "previous_inputs", "fallback"]
    candidates: int
    proposed: int
    applied: bool
    candidate_key: str
    samples: int
    conflicts: int
    reason: str
    mapping: str | None = None
    rules_sha: str | None = None
    config_sha: str | None = None
    logic_seed: int | None = None
    hz: int | None = None


class LabResult(BaseModel):
    revision: str
    source_name: str
    seed: int
    device: str
    goal: Goal
    metric: str | None
    budget: int
    status: Literal["confirmed", "unstable", "not_found", "already_won"]
    best_index: int | None
    detail: str
    suggestion: str
    trials: list[LabTrial]
    ordering: Literal["off", "shadow", "rank"] = "off"
    decisions: list[LabDecision] = Field(default_factory=list)


def reward(fields):
    return next((key for key in REWARDS if type(fields.get(key)) in (int, float)), None) or delivery_count(fields)


def signature(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def action_key(step):
    data = step.model_dump(exclude={"label", "capture", "expect", "purpose", "burst", "framing"})
    # PlayStep defaults are integer zero. Pydantic reads them from saved JSON as floats.
    data.update(x=float(step.x), y=float(step.y))
    return signature(data)


def action_name(step):
    action = world_input(step.model_dump())
    if action:
        return action[1].removeprefix("按键 ")
    return "等待" if step.action == "wait" else "观察"


def make_route(source, steps):
    scenario = PlayScenario(name="自主探索 · " + source.name.removeprefix("自主探索 · ")[:108], entry=source.entry,
                            device=source.device, seed=source.seed if source.seed is not None else 123,
                            width=source.width, height=source.height, steps=steps)
    if scenario.step_budget_ms() > MAX_ROUTE_MS:
        raise ValueError("自主探索单条路线的操作预算为 20 秒，请录制更短的路线。")
    return scenario


def seed_route(report):
    source = PlayScenario.model_validate(report["scenario"])
    if (source.visual_setup or source.standalone or any(step.allow_blocked or step.action not in
            DEVICE_INPUTS[source.device] | {"wait", "inspect"} for step in source.steps)
            or any(row.get("reloaded") for row in report["steps"])):
        raise ValueError("请选择无受控预设、无重新加载、设备匹配的正常试玩。")
    steps = [step.model_copy(update=dict(label=action_name(step)[:120], expect=None, capture=False,
                                         framing=[], purpose=None, burst=False)) for step in source.steps]
    return make_route(source, steps)


@dataclass
class Trace:
    scenario: PlayScenario
    report: dict
    states: list[dict]
    problem: str | None
    full_states: list[str | None]
    drift_step: int | None = None

    @classmethod
    def read(cls, report):
        scenario = PlayScenario.model_validate(report["scenario"])
        rows = report["steps"]
        required = assertion_paths(report["scenario"]["steps"])
        observations = [report.get("initial") or {}, *(row.get("observation") or {} for row in rows)]
        readings = [read_state(obs, required) for obs in observations]
        states = [item.fields for item in readings]
        full_states = [state_signature(obs, required) for obs in observations]
        inputs = [step.action if step.action != "wait" else "key" for step in scenario.steps
                  if step.action in DEVICE_INPUTS[scenario.device] or step.hold]
        problem = None
        if (not report["ok"] or report.get("blocked_inputs") or report.get("blocked_requests")
                or report.get("control_settle_timeouts") or not report.get("screenshots")
                or not inputs or report["input_actions"] != inputs or len(rows) != len(scenario.steps)
                or any(row.get("reloaded") or row.get("action") != step.model_dump()
                       for row, step in zip(rows, scenario.steps))):
            problem = "；".join(report.get("errors", []))[:180] or "操作未完整执行、被阻止或页面未稳定"
        elif not all(states):
            problem = "缺少连续可读的游戏状态，请检查 __ruojingInspect()"
        return cls(scenario, report, states, problem, full_states)

    def state_key(self, index):
        """A difference in a summarized array or a dropped field still invalidates a replay."""
        return self.full_states[index]

    def first_drift(self, reference):
        """Compare the initial state and identical input prefix only, using full signatures."""
        if self.state_key(0) != reference.state_key(0):
            return 0
        prefix = zip(reference.keys, self.keys, reference.full_states[1:], self.full_states[1:])
        for index, (original, changed, before, after) in enumerate(prefix, 1):
            if original != changed:
                break
            if before != after:
                return index
        return None

    @property
    def state_keys(self):
        return tuple(self.state_key(i) for i in range(len(self.states)))

    @property
    def keys(self):
        return tuple(action_key(step) for step in self.scenario.steps)

    @property
    def final(self):
        return self.states[-1]

    @property
    def visited(self):
        return set(self.state_keys)

    def discovery(self, reference):
        known = reference.visited
        for index, state in enumerate(self.states[1:], 1):
            if self.state_key(index) in known:
                continue
            before = self.states[index - 1]
            changed = [key for key in dict.fromkeys([*state, *before])
                       if signature(before.get(key)) != signature(state.get(key))]
            changed.sort(key=lambda key: key not in PHASES + REWARDS)
            values = [f"{key}: {signature(before.get(key))} → {signature(state.get(key))}" for key in changed[:3]]
            if not values:
                return f"第 {index} 步的原始状态出现差异，请查看报告中的集合和未展示字段。"
            return f"第 {index} 步首次进入起点路线未见的状态 · " + "，".join(values)
        return None

    def signal_steps(self):
        seen = {self.state_key(0): 0}
        signals = {}
        for index, step in enumerate(self.scenario.steps, 1):
            state = self.states[index]
            key = self.state_key(index)
            if phase(state) in LOSSES:
                signals["lost"] = (index, f"第 {index} 步进入失败状态")
                break
            if step.action in DEVICE_INPUTS[self.scenario.device] or step.hold:
                if key == self.state_key(index - 1):
                    signals.setdefault("idle", (index, f"第 {index} 步操作后未见字段变化"))
                elif key in seen:
                    prior = f"第 {seen[key]} 步" if seen[key] else "初始"
                    signals.setdefault("loop", (index, f"第 {index} 步回到{prior}状态"))
            seen[key] = index
        return signals

    def signals(self):
        return [detail for _, detail in self.signal_steps().values()]


def choose_goal(requested, reference, model):
    if requested != "auto":
        return requested
    if phase(reference.final) not in WINS and (phase(reference.final) in LOSSES or any(
            link.kind == "observed" and link.target in PHASE_NODES
            and any(sample.outcome_type in {"win", "loss"} for sample in link.samples) for link in model.links)):
        return "win"
    return "score" if reward(reference.final) else "explore"


def rank(trace, goal, metric, reference):
    outcome = phase(trace.final)
    score = trace.final.get(metric)
    numeric = score if type(score) in (float, int) else float("-inf")
    novel = len(trace.visited - reference.visited)
    if goal == "score":
        return outcome not in LOSSES, numeric, novel
    if goal == "win":
        return outcome in WINS, outcome not in LOSSES, novel, numeric
    return novel, outcome not in LOSSES, numeric


def unfinished_score(trace, reference):
    """Compare a completed round only with another ending, not its running total."""
    reference_phase = reported_phase(reference.final)
    return (reference_phase in SCORE_ENDS | WINS | LOSSES and
            reported_phase(trace.final) not in SCORE_ENDS | WINS | LOSSES)


def achieved(trace, goal, metric, reference):
    if trace.problem:
        return False
    if goal == "win":
        return phase(trace.final) in WINS and phase(reference.final) not in WINS and phase(trace.states[0]) not in WINS
    if goal == "score":
        score = trace.final.get(metric)
        return (type(score) in (float, int) and score > reference.final[metric] and not unfinished_score(trace, reference)
                and not resolve_round(trace.final).conflict and not resolve_round(reference.final).conflict
                and phase(trace.final) not in LOSSES
                and (phase(reference.final) not in WINS or phase(trace.final) in WINS))
    return bool(trace.visited - reference.visited)


def suggested_inputs(model, fields, goal, metric):
    if goal == "explore":
        return set()
    targets = PHASE_NODES if goal == "win" else {"state:" + metric}
    suggested = set()
    for link in model.links:
        if link.kind != "observed" or link.target not in targets:
            continue
        path = link.target.removeprefix("state:")
        for sample in link.samples:
            if (signature(fields.get(path)) != signature(sample.before) or any(
                    signature(fields.get(key)) != signature(value) for key, value in sample.context.items())):
                continue
            if (goal == "win" and sample.outcome_type == "win" or goal == "score"
                    and type(sample.before) in (int, float) and type(sample.after) in (int, float) and sample.after > sample.before):
                suggested.add(link.source)
    return suggested


def variants(trace, model, reference, goal, metric):
    steps, states = trace.scenario.steps, trace.states
    inputs = [index for index, step in enumerate(steps) if step.action in DEVICE_INPUTS[trace.scenario.device]
              and not (phase(states[index]) in STARTS and phase(states[index + 1]) not in STARTS)]
    if not inputs:
        inputs = [index for index, step in enumerate(steps) if step.action in DEVICE_INPUTS[trace.scenario.device]]
    if not inputs:
        return
    terminal = next((index for index, state in enumerate(states[1:]) if phase(state) in WINS | LOSSES), None)
    if goal == "score" and terminal is None and reported_phase(trace.final) in SCORE_ENDS:
        # The next click would target a hidden button or restart the game.
        # Use the last input in this round, including when a trailing wait settled the score.
        terminal = inputs[-1]
    idle = [index for index in inputs if trace.state_key(index) == trace.state_key(index + 1)]
    pivot = (next((index for index in reversed(inputs) if index <= terminal), inputs[0]) if terminal is not None
             else idle[0] if idle else inputs[-1])
    donors = [steps[index] for index in reversed(inputs) if index <= pivot]
    if trace.scenario.device == "desktop":
        keys = [node.id[4:] for node in model.nodes if node.id.startswith("key:") and node.id[4:] in KEYS]
        for family in DIRECTIONS:
            if any(step.action == "key" and step.key in family for step in donors):
                keys.extend(family)
        donors.extend(PlayStep(action="key", key=code, label=code, duration_ms=steps[pivot].duration_ms)
                      for code in dict.fromkeys(keys))
    choices = {}
    for step in donors:
        choices.setdefault(action_name(step), step)
    ordered = list(choices.values())
    recommended = suggested_inputs(model, states[pivot], goal, metric)
    if recommended:
        ordered.sort(key=lambda step: world_input(step.model_dump())[0] not in recommended)
    if terminal is None and not idle:
        if suggested := suggested_inputs(model, trace.final, goal, metric):
            for step in ordered:
                if world_input(step.model_dump())[0] in suggested:
                    yield [*steps, step]
        if trace is not reference:
            failed = next((step for step, state in zip(reference.scenario.steps, reference.states[1:])
                           if phase(state) in LOSSES and step.action in DEVICE_INPUTS[trace.scenario.device]), None)
            if failed:
                yield [*steps, failed]
    ending = reported_phase(trace.final)
    finished = trace.report if ending in SCORE_ENDS | LOSSES else None
    budget = (turn_budget(trace.scenario, states, metric)
              if goal == "score" and ending in SCORE_ENDS | WINS | LOSSES else None)
    exchanges = []
    if goal == "score":
        earlier = turn_budget(reference.scenario, reference.states, metric) if budget and trace is not reference else None
        exchanges = list(order_variants(trace.scenario, states, metric, finished, budget=budget, earlier=earlier))
    if exchanges:
        for step in ordered:
            if world_input(step.model_dump())[0] in recommended and action_name(step) != action_name(steps[pivot]):
                change = step.model_copy(update={"duration_ms": steps[pivot].duration_ms})
                yield [*steps[:pivot], change, *steps[pivot + 1:]]
        yield from exchanges
    if terminal is None and not idle:
        yield [*steps, steps[pivot]]
    for index in dict.fromkeys([pivot, *reversed(inputs)]):
        current = steps[index]
        for choice in ordered:
            if action_name(choice) != action_name(current):
                if (budget and index in budget.refill and action_name(choice) == action_name(steps[budget.spend[0]])
                        and not budget.affordable(index, probe=True)):
                    continue
                replacement = choice.model_copy(update={"duration_ms": current.duration_ms})
                yield [*steps[:index], replacement, *steps[index + 1:]]
        if index in idle and len(inputs) > 1:
            yield [*steps[:index], *steps[index + 1:]]
        if current.action == "key" and current.duration_ms < 2500:
            longer = current.model_copy(update={"duration_ms": max(100, current.duration_ms * 2)})
            yield [*steps[:index], longer, *steps[index + 1:]]
        if index == pivot and terminal is None:
            for choice in ordered:
                yield [*steps, choice]


def _observed_paths(reference, reports, goal, metric):
    """Join short recorded transitions at identical public states. A path is a trial, never a verdict."""
    if (goal not in {"win", "score"} or not reports or reference.scenario.seed is None
            or goal == "score" and type(reference.final.get(metric)) not in (int, float)):
        return
    if any(step.at_ms is not None for step in reference.scenario.steps):
        return
    # Use unprojected state so two different inventory tails cannot create a false shortcut.
    def keys(report):
        required = assertion_paths(report["scenario"]["steps"])
        return [state_signature(obs, required) for obs in
                [report["initial"], *(row["observation"] for row in report["steps"])]]

    source = reference.scenario
    environment = ("entry", "device", "seed", "width", "height")
    transitions = defaultdict(dict)
    states = {}
    for _, report in reports:
        if (report.get("revision") != reference.report["revision"] or not report["ok"]
                or report["scenario"].get("seed") is None or report.get("control_settle_timeouts")):
            continue
        try:
            route = seed_route(report)
        except ValueError:
            continue
        if (any(getattr(route, k) != getattr(source, k) for k in environment)
                or any(step.at_ms is not None for step in route.steps)):
            continue
        path = keys(report)
        if not all(path) or len(path) != len(route.steps) + 1:
            continue
        for start, end, step, row in zip(path[:-1], path[1:], route.steps, report["steps"], strict=True):
            if step.action not in DEVICE_INPUTS[source.device]:
                continue
            action = action_key(step)
            outgoing = transitions[start]
            if action in outgoing and (outgoing[action] is None or outgoing[action][0] != end):
                outgoing[action] = None  # Same action with conflicting results.
            else:
                outgoing[action] = (end, step)
            states[end] = read_state(row["observation"]).fields
    if not transitions:
        return
    # Keep the longest useful prefix before the first ending, then try progressively earlier forks.
    endings = WINS | LOSSES | SCORE_ENDS
    stop = next((i for i, state in enumerate(reference.states) if reported_phase(state) in endings),
                len(reference.states))
    for index, start in reversed(list(enumerate(keys(reference.report)[:stop]))):
        if start not in transitions:
            continue
        queue, seen = deque([(start, [])]), {start}
        while queue:
            current, tail = queue.popleft()
            for transition in transitions.get(current, {}).values():
                if not transition:
                    continue
                end, step = transition
                if end in seen:
                    continue
                seen.add(end)
                outcome = reported_phase(states[end])
                if outcome in LOSSES:
                    continue
                steps = [*tail, step]
                score = states[end].get(metric)
                if (goal == "win" and outcome in WINS or goal == "score" and type(score) in (int, float)
                        and score > reference.final[metric]
                        and (reported_phase(reference.final) not in endings or outcome in endings)
                        and (phase(reference.final) not in WINS or outcome in WINS)):
                    yield [*source.steps[:index], *steps]
                if len(steps) < MAX_OBSERVED_STEPS and outcome not in endings:
                    queue.append((end, steps))


def candidates(traces, goal, metric, model, *, reports=()):
    reference = traces[0]
    tested = {trace.keys for trace in traces}
    valid = [trace for trace in traces if not trace.problem]
    ordered = sorted(valid, key=lambda item: rank(item, goal, metric, reference), reverse=True)
    alternatives = (steps for trace in ordered for steps in variants(trace, model, reference, goal, metric))
    observed = ((steps, True) for steps in _observed_paths(reference, reports, goal, metric))
    for steps, exact in chain(observed, ((steps, False) for steps in alternatives)):
        key = tuple(action_key(step) for step in steps)
        if key in tested:
            continue
        tested.add(key)
        try:
            yield make_route(reference.scenario, steps), exact
        except ValueError:
            continue


def next_route(traces, goal, metric, model, *, reports=()):
    return next((route for route, _ in candidates(traces, goal, metric, model, reports=reports)), None)
