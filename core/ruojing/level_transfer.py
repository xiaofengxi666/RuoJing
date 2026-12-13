"""Test reuse of a taught input sequence, not the player's understanding or creativity."""
import json
import re

from .decision_probe import infer_decision, measured_outcome, strategy_window
from .playtesting import PlayScenario, PlayStep, expectation_holds
from .quality_routes import _player_input


_LEVELS = re.compile(
    r"(?:第?[二两三四五六七八九十多]|[2-9]|[1-9]\d+)\s*个?(?:关(?:卡)?(?!键|系|联|闭|于)|块面板|幕|阶段|波)|"
    r"(?:首关|第一关).{0,60}(?:下一关|末关|后续关|最后一关)|"
    r"\b(?:(?:two|three|four|several|multiple|[2-9]|[1-9]\d+)[ -]+(?:levels?|stages?|panels?|waves?)|multi[ -]?level|second level)\b", re.I)
_SKIP = re.compile(r"原型|只做|仅做|概念图|策划案|不(?:要|用|需要|做)[^，。；]{0,12}(?:关|面板|阶段)|"
                   r"单关|只(?:有|需)一关|\b(?:prototype|mockup|single[ -]level|no (?:more|multiple|second) levels?)\b", re.I)
_INPUTS = {"key", "click", "touch"}
_FIELDS = {"level", "stage", "panel", "round", "wave"}


def production_probe(prompt, previous, enabled):
    ordinary = previous if previous and not previous.get("transfer_only") else infer_decision(prompt)
    if ordinary:
        ordinary = {key: value for key, value in ordinary.items() if key != "level_transfer"}
    if not enabled or _SKIP.search(prompt):
        return ordinary
    match = _LEVELS.search(prompt)
    if not match and not (previous or {}).get("level_transfer"):
        return ordinary
    probe = ordinary or dict(source=match[0] if match else previous["source"], transfer_only=True,
                             focus="先安全教会一条规则，末关换局面，观察照搬首关操作会发生什么")
    return dict(probe, level_transfer=True)


def _progress(step):
    check = step.expect
    if (check and check.area == "progress" and check.source == "state" and check.operator == "equals"
            and check.value is not None and check.path != "phase"):
        return check


def needs_transfer(probe, scenario):
    return probe.get("transfer_only") and not any(
        step.label in {"choice", "choice-result", "wait-turn"} for step in scenario.steps)


def level_gates(scenario):
    window = strategy_window(scenario, allow_repeated=True)
    if not window:
        return []
    start, end, _ = window
    return [index for index in range(start + 1, end) if scenario.steps[index].action in _INPUTS
            and (check := _progress(scenario.steps[index])) and check.path in _FIELDS
            and _progress(scenario.steps[index - 1])]


def _equals(expected, actual):
    return expectation_holds("equals", expected, actual, None)


def _same_kind(expected, actual):
    return type(actual) is type(expected) or type(actual) in (int, float) and type(expected) in (int, float)


def _pattern(taught, authored):
    if list(map(_player_input, taught)) == list(map(_player_input, authored)):
        return "identical"

    def controls(steps):
        return [_player_input(step)[:2] for step in steps if step.action in _INPUTS]

    return "timing" if controls(taught) == controls(authored) else "different"


def transfer_plan(scenario, report):
    """Require separate level-entry inputs and a shared, resettable objective in the actual trace."""
    gates = level_gates(scenario)
    if not gates:
        return None
    start, end, _ = strategy_window(scenario, allow_repeated=True)
    steps = scenario.steps
    field = steps[gates[0]].expect.path
    goal = steps[gates[0] - 1].expect
    initial = measured_outcome(report, start - 1, field)
    if (type(initial) is not int or initial not in (0, 1) or goal.path in _FIELDS
            or not any(step.action in _INPUTS for step in steps[start:gates[0]])
            or not any(step.action in _INPUTS for step in steps[gates[-1] + 1:end + 1])):
        return None
    current = initial
    for index in range(start - 1, end + 1):
        if index in gates:
            current += 1
            check = steps[index].expect
            solved = steps[index - 1].expect
            if (check.path != field or not _equals(check.value, current) or solved.path != goal.path
                    or not _equals(goal.value, solved.value)):
                return None
        if (not _equals(current, measured_outcome(report, index, field))
                or measured_outcome(report, index, "phase") != ("won" if index == end else "playing")):
            return None
        if index == start - 1 or index in gates or index + 1 in gates or index == end:
            value = measured_outcome(report, index, goal.path)
            if not _same_kind(goal.value, value) or _equals(goal.value, value) != (index + 1 in gates or index == end):
                return None
    taught = steps[start:gates[0]]
    patterns = [_pattern(taught, steps[gate + 1:stop]) for gate, stop in zip(gates, [*gates[1:], end + 1], strict=True)]
    return dict(field=field, source=initial, target=current, goal=goal.path, solved=goal.value,
                pattern=patterns[-1], patterns=patterns, gates=gates,
                teach_step=start - 1, first_gate=gates[0], entry_step=gates[-1], end_step=end)


def _route(scenario, name, sequence, captures):
    clean = [step.model_copy(update=dict(expect=None, purpose=None, burst=False, capture=index in captures))
             for index, step in enumerate(sequence)]
    return PlayScenario(name="transfer-" + name, device=scenario.device, seed=scenario.seed,
                        width=scenario.width, height=scenario.height, steps=clean)


def transfer_routes(scenario, plan):
    """Keep every intermediate level and gate intact. The idle control follows the copied timing."""
    steps = scenario.steps
    entry, end = plan["entry_step"], plan["end_step"]
    taught = steps[plan["teach_step"] + 1:plan["first_gate"]]
    authored = steps[entry + 1:end + 1]
    idle = [PlayStep(action="wait", label="末关无输入", duration_ms=step.duration_ms)
            if step.action in _INPUTS else step for step in taught]
    variants = {"original": authored}
    if plan["pattern"] != "identical":
        variants["carry"] = taught
    variants["idle"] = idle
    routes = {}
    for name, suffix in variants.items():
        sequence = steps[:entry + 1] + suffix
        captures = {plan["teach_step"], entry, len(sequence) - 1}
        routes[name] = _route(scenario, name, sequence, captures)
    return routes


def campaign_route(scenario, plan):
    """Only spend another page if at least one intermediate solution changes."""
    if all(pattern == "identical" for pattern in plan["patterns"][:-1]):
        return ("original" if plan["pattern"] == "identical" else "carry"), None, {}
    steps = scenario.steps
    sequence = steps[:plan["first_gate"]]
    taught = sequence[plan["teach_step"] + 1:]
    goals = {}
    for gate in plan["gates"]:
        goals[len(sequence) - 1] = steps[gate - 1].expect
        sequence.extend([steps[gate], *taught])
    captures = {plan["teach_step"], plan["first_gate"], len(sequence) - 1}
    return "campaign", _route(scenario, "campaign", sequence, captures), goals


def same_campaign_inputs(before, after):
    def inputs(scenario):
        gates = level_gates(scenario)
        if not gates:
            return None
        return (scenario.device, scenario.seed, [_player_input(step) for step in scenario.steps[:gates[0]]],
                [_player_input(scenario.steps[index]) for index in gates])

    original = inputs(before)
    return original is not None and original == inputs(after)


def comparable_campaign(baseline, previous, report, scenario, plan):
    original = PlayScenario.model_validate(previous["scenario"])
    prior = transfer_plan(original, previous)
    return (prior and plan and prior == baseline["transfer"] and same_campaign_inputs(original, scenario)
            and all(_equals(prior[key], plan[key]) for key in ("source", "target", "field", "goal", "solved", "teach_step"))
            and _same_environment(baseline, previous, report)
            and _matching_prefix(previous, report, plan, plan["first_gate"] - 1))


def _state(report, index):
    return (report["steps"][index].get("observation") or {}).get("state")


def _matching_prefix(reference, raw, plan, through=None):
    stop = plan["entry_step"] if through is None else through
    if min(len(reference["steps"]), len(raw["steps"])) <= stop:
        return False
    for index in range(plan["teach_step"], stop + 1):
        current = _state(raw, index)
        expected = _state(reference, index)
        if not isinstance(current, dict) or json.dumps(current, sort_keys=True) != json.dumps(expected, sort_keys=True):
            return False
    return True


def _same_environment(trial, reference, raw):
    env = raw.get("capture_environment") or {}
    return (raw.get("device") == trial["device"] and type(env.get("seed")) is int and env["seed"] == trial["seed"]
            and env.get("width") and env.get("height") and env == reference.get("capture_environment"))


def campaign_observation(trial, reference, raw, name, report_url):
    """Verify a single continuous run; never stitch independently successful levels together."""
    plan = trial["transfer"]
    patterns = ["identical", *plan["patterns"]]
    width = plan["first_gate"] - plan["teach_step"]
    finish = plan["teach_step"] + width * len(patterns) - 1
    last = finish if name == "original" else len(raw["steps"]) - 1
    result = dict(status="unverified", route=name, report_url=report_url, total=len(patterns), levels=[])
    first_change = next((index for index, pattern in enumerate(plan["patterns"]) if pattern != "identical"),
                        len(plan["gates"]) - 1)
    if (not _same_environment(trial, reference, raw)
            or not _matching_prefix(reference, raw, plan, plan["gates"][first_change])
            or last > finish or last >= len(raw["steps"])):
        return dict(result, issue="设备、种子、视口、照搬前状态或步数不可比")
    frame = next((shot for shot in raw.get("screenshots", []) if shot.get("step_index") == last and not shot.get("sequence")), None)
    if (not frame or not frame.get("file") or frame.get("blank_canvas") or not isinstance(frame.get("state"), dict)
            or json.dumps(frame["state"], sort_keys=True) != json.dumps(_state(raw, last), sort_keys=True)):
        return dict(result, issue="缺少与连续回放状态相符的结果帧")
    result["frame"] = report_url.rsplit("/", 1)[0] + "/" + frame["file"]
    for offset, pattern in enumerate(patterns):
        entry = plan["teach_step"] + width * offset
        level = plan["source"] + offset
        end = min(entry + width - 1, last)
        initial = measured_outcome(raw, entry, plan["goal"])
        if (entry >= end or not _same_kind(plan["solved"], initial) or _equals(plan["solved"], initial)
                or any(not _equals(level, measured_outcome(raw, index, plan["field"])) for index in range(entry, end + 1))
                or any(measured_outcome(raw, index, "phase") != "playing" for index in range(entry, end))):
            return dict(result, issue="换关、重置或操作轨迹不完整")
        phase = measured_outcome(raw, end, "phase")
        progress = measured_outcome(raw, end, plan["goal"])
        solved = _equals(plan["solved"], progress)
        if (not _same_kind(plan["solved"], progress) or phase not in ("playing", "won", "lost")
                or phase == "won" and (level != plan["target"] or not solved)
                or phase == "lost" and solved or phase == "playing" and end < entry + width - 1):
            return dict(result, issue="关卡目标与结局矛盾或证据不足")
        cleared = solved and (phase == "won" if level == plan["target"] else phase == "playing")
        result["levels"].append(dict(level=level, pattern=pattern, step=end, progress=progress, cleared=cleared))
        if not cleared:
            if end != last:
                return dict(result, issue="未达标却继续换关")
            return dict(result, status="lost" if phase == "lost" else "unfinished", stopped_at=level)
    return dict(result, status="won")


def transfer_changes(plan, reports):
    def changes(before, after):
        result = {}
        for field in sorted(before.keys() & after.keys()):
            if field == plan["field"] or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,31}", field):
                continue
            values = [before[field], after[field]]
            if (type(values[0]) in (int, bool) and type(values[0]) is type(values[1])
                    and max(map(abs, values)) <= 1_000_000_000 and values[0] != values[1]):
                result[field] = values
                if len(result) == 3:
                    break
        return result

    original = reports["original"]
    result = {"entries": changes(_state(original, plan["teach_step"]), _state(original, plan["entry_step"]))}
    if "carry" in reports:
        result["results"] = changes(_state(original, plan["end_step"]), _state(reports["carry"], -1))
    return {key: value for key, value in result.items() if value}


def transfer_signal(trial, reports):
    plan, rows = trial["transfer"], trial["routes"]
    entry = plan["entry_step"]
    reference = reports["original"]
    for name, raw in reports.items():
        row = rows[name]
        last = plan["end_step"] if name == "original" else len(raw["steps"]) - 1
        if row.get("issue"):
            continue
        if (not _same_environment(trial, reference, raw)
                or last <= entry or last >= len(raw["steps"]) or not row.get("frame")):
            row["issue"] = "缺少同设备、同种子、同视口的完整记录或结果帧"
        elif (measured_outcome(raw, entry, "phase") != "playing"
              or not _equals(plan["target"], measured_outcome(raw, entry, plan["field"]))
              or len(reference["steps"]) <= entry or not _matching_prefix(reference, raw, plan)):
            row["issue"] = "进入末关前的状态不一致，不能比较"
        elif (row["value"] not in {"won", "lost", "playing"} or not _same_kind(plan["solved"], row.get("progress"))
              or any(not _equals(plan["target"], measured_outcome(raw, index, plan["field"]))
                     for index in range(entry + 1, last + 1))
              or row["value"] == "won" and not _equals(plan["solved"], row["progress"])):
            row["issue"] = "末关编号、结局或共同目标缺失或矛盾"
    if any(row.get("issue") for row in rows.values()):
        return "unverified"
    if rows["original"]["value"] != "won":
        return "reference_changed"
    if rows["idle"]["value"] == "won":
        return "idle_won"
    if "carry" not in rows:
        return "same_inputs_won"
    return {"won": "alternative_won", "lost": "lost", "playing": "unfinished"}[rows["carry"]["value"]]
