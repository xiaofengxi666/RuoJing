"""Rank bounded input candidates. No predicted state or old report is a LabTrial."""
import asyncio
from collections import defaultdict
from contextvars import ContextVar
from hashlib import sha256
from itertools import islice

from .play_lab_search import (LOSSES, WINS, LabDecision, Trace, action_key, candidates, phase, signature)
from .playtesting import DEVICE_INPUTS
from .world_evidence import INVALID_RECORD
from .world_hints import previous_routes
from .world_state import read_state

MAX_CANDIDATES = 6

# Only the local benchmark opts in. Keep the exact lookup inputs in memory until
# it can classify them outside the timed search, never in LabDecision or a report.
_lookup_log = ContextVar("world_prediction_lookup_log", default=None)


def _keys(route):
    return tuple(action_key(s) for s in route.steps)


def _compatible(a, b):
    return (all(getattr(a, key) == getattr(b, key) for key in ("entry", "device", "seed", "width", "height"))
            and not (a.visual_setup or a.standalone or a.record or a.audio_check)
            and not any(s.at_ms is not None or s.allow_blocked for s in a.steps))


def _usable(trace, reference, *, require_projection=True):
    report = trace.report
    if (trace.problem or report.get("revision") != reference.report["revision"]
            or report.get("errors") or report.get("nonfinite_state") or not _compatible(trace.scenario, reference.scenario)
            or not all(trace.state_keys)):
        return False
    env = report.get("capture_environment") or {}
    mobile = trace.scenario.device == "mobile"
    if (env.get("seed") != trace.scenario.seed or report.get("device") != trace.scenario.device
            or env.get("width") != (trace.scenario.width or (390 if mobile else 1440))
            or env.get("height") != (trace.scenario.height or (844 if mobile else 900))):
        return False
    if not require_projection:
        return True  # Explicit adapters compare every mapped field against the unprojected states.
    readings = [read_state(o) for o in [report["initial"], *(r["observation"] for r in report["steps"])]]
    return all(r.fields and not r.truncated for r in readings)


def _one_step(routes, traces, reports, goal, metric):
    """Look up just the first unseen action. Never chain approximate states."""
    reference = traces[0]
    sources = [t for t in traces if _usable(t, reference)]
    prefixes = defaultdict(set)
    for trace in sources:
        keys = trace.keys
        for i, state in enumerate(trace.full_states):
            prefixes[keys[:i]].add(state)
    for _, report in reports:
        try:
            trace = Trace.read(report)
            if _usable(trace, reference):
                sources.append(trace)
        except INVALID_RECORD:
            continue
    observations = defaultdict(dict)
    for trace in sources:
        for i, action in enumerate(trace.keys):
            if trace.scenario.steps[i].action not in DEVICE_INPUTS[trace.scenario.device]:
                continue
            bucket = observations[trace.state_key(i), action]
            bucket[trace.report["id"], i] = (trace.state_key(i + 1), trace.states[i], trace.states[i + 1])

    values, conflicts, supporting_reports = [], 0, set()
    log = _lookup_log.get()
    for route in routes:
        keys = _keys(route)
        fork = next((i for i in range(len(keys)) if keys[:i + 1] not in prefixes), None)
        if log is not None:
            starts = tuple(prefixes.get(keys[:fork], ())) if fork is not None else ()
            log.append((len(traces) + 1, starts, keys[fork] if fork is not None else None, observations))
        value = 0
        if fork is not None and len(prefixes[keys[:fork]]) == 1:
            start, = prefixes[keys[:fork]]
            bucket = observations.get((start, keys[fork]), {})
            outcomes = {end for end, _, _ in bucket.values()}
            independent = {identity for identity, _ in bucket}
            if len(outcomes) > 1:
                conflicts += 1
            elif goal == "explore":
                # Only reward an unobserved move at a known fork, never a missing state.
                value = int(not bucket and route.steps[fork].action in DEVICE_INPUTS[route.device])
                supporting_reports.update(independent)
            elif len(independent) >= 2:
                supporting_reports.update(independent)
                _, before, after = next(iter(bucket.values()))
                if goal == "win":
                    value = 1 if phase(after) in WINS else -1 if phase(after) in LOSSES else 0
                elif phase(after) not in LOSSES and all(type(s.get(metric)) in (int, float) for s in (before, after)):
                    value = after[metric] - before[metric]
        values.append(value)
    support = len(supporting_reports)
    if conflicts:
        return None, support, conflicts, "相同状态和操作出现不同结果，沿用原顺序。"
    best = max(range(len(routes)), key=values.__getitem__)
    if (not support or len(set(values)) == 1 or goal != "explore" and values[best] <= 0):
        return None, support, 0, "同条件的一步观测不足以区分候选，沿用原顺序。"
    reason = {"explore": "优先尝试同一局面尚未覆盖的输入。", "score": "优先尝试同一局面下实测增分较多的输入。",
              "win": "优先尝试同一局面下多次实测获胜的输入。"}[goal]
    return best, support, 0, reason


async def ordered_candidate(services, pid, request, traces, goal, metric, model, reports):
    stream = candidates(traces, goal, metric, model, reports=reports)
    first = next(stream, None)
    if not first:
        return None, None
    routes = [first[0]]
    reference = traces[0]

    def decide(strategy, reason, index=0, samples=0, conflicts=0, **metadata):
        apply = request.ordering == "rank" and index != 0
        digest = sha256(signature(_keys(routes[index])).encode()).hexdigest()[:16]
        decision = LabDecision(page=len(traces) + 1, strategy=strategy, candidates=len(routes), proposed=index + 1,
                               applied=apply, candidate_key=digest, samples=samples, conflicts=conflicts,
                               reason=reason, **metadata)
        return routes[index if apply else 0], decision

    if first[1]:
        return decide("observed", "保留本版精确拼接路线的优先级。")
    if not _usable(reference, reference, require_projection=False):
        return decide("fallback", "起点含定时输入或观测不完整，沿用原顺序。")
    routes.extend(route for route, _ in islice(stream, MAX_CANDIDATES - 1))
    if len(routes) == 1:
        return decide("fallback", "只有一个可用候选。")
    try:
        from .world_forward import predict
        async with asyncio.timeout(4):
            prediction = await predict(services, pid, reference, routes, goal, metric)
        if prediction is not None:
            return decide(**prediction)
        if not _usable(reference, reference):
            return decide("fallback", "起点字段已裁剪，沿用原顺序。")
        best, samples, conflicts, reason = _one_step(routes, traces, reports, goal, metric)
        if best is not None:
            return decide("one_step", reason, best, samples, conflicts)
        if request.prefer_previous and not conflicts:
            old = await asyncio.to_thread(previous_routes, services.storage, pid, request.expected_revision)
            actions = {_keys(r) for r in old if _compatible(r, reference.scenario)}
            match = next((i for i, route in enumerate(routes) if _keys(route) in actions), None)
            if match is not None:
                return decide("previous_inputs", "该候选与同条件旧版输入一致，仅建议复测。", match)
        return decide("fallback", reason, samples=samples, conflicts=conflicts)
    except TimeoutError:
        return decide("fallback", "离线排序超时，沿用原顺序。")
    except (*INVALID_RECORD, IndexError, OverflowError, RuntimeError):
        return decide("fallback", "无法核对规则、输入映射或参考轨迹，沿用原顺序。")
