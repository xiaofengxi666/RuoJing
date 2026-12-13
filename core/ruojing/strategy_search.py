"""Bounded, same-turn substitutions for a demonstrated winning decision."""
from .decision_probe import decision_window, measured_outcome
from .playtesting import PlayScenario
from .quality_routes import _player_input, observed_choice
from .slide_evidence import _snapshot as slide_snapshot


INPUTS = {"key", "click", "touch"}
REWARDS = ("score", "points", "coins", "collected", "fish", "stars", "progress")
RESOURCES = ("health", "lives", "energy")
COSTS = ("breaches", "leaks", "damageTaken")


def strategy_plan(scenario):
    window = decision_window(scenario)
    if not window or scenario.has_manual_audio():
        return None
    start, marker, metric = window
    steps = scenario.steps
    marked = steps[start].label in {"choice", "wait-turn"} or start == marker and steps[start].purpose == "core"
    if (not marked or steps[marker].label != "choice-result" or not steps[marker].capture
            or steps[marker].action not in INPUTS or any(step.label == "strategy-move" for step in steps)):
        return None
    end = next((index for index, step in enumerate(steps) if step.expect and step.expect.area == "ending"), None)
    if (end is None or end < marker or any(step.hold or step.allow_blocked or step.expect and step.expect.area == "restart"
                                           for step in steps[:end + 1])):
        return None
    grid = steps[start].label == "wait-turn" and metric == "tileId"
    if metric == "tileId" and (not grid or marker != start + 1):
        return None
    return dict(start=start, marker=marker, end=end, grid=grid, metric=metric)


def alternatives(scenario, plan):
    start, marker, end = plan["start"], plan["marker"], plan["end"]
    steps = scenario.steps[:end + 1]
    seen = [_player_input(steps[start])[:2]]
    for index in range(start + 1, end + 1):
        donor = steps[index]
        target = _player_input(donor)[:2]
        if donor.action not in INPUTS or target in seen:
            continue
        seen.append(target)
        substituted = steps.copy()
        substituted[start] = donor.model_copy(update={"label": "strategy-move"})
        clean = [step.model_copy(update=dict(expect=None, purpose=None, burst=False,
                 capture=number in {start - 1, start, marker, end})) for number, step in enumerate(substituted)]
        try:
            route = PlayScenario(name=f"strategy-{index}", seed=scenario.seed, device=scenario.device,
                                 width=scenario.width, height=scenario.height, steps=clean)
        except ValueError:
            continue
        yield index, route


def _frame(report, index):
    return next((shot for shot in report.get("screenshots", ()) if shot.get("step_index") == index
                 and not shot.get("sequence") and not shot.get("blank_canvas")), {})


def _grid_trace(report, plan, original):
    start, marker = plan["start"], plan["marker"]
    if original:
        scenario = PlayScenario.model_validate(report["scenario"])
        _, problem = observed_choice(report, {"wait_turn": True, "metric": "tileId"}, "A", scenario=scenario)
        if problem:
            return None
    layout = None
    tiles = []
    previous = None
    for index in (start - 1, start, marker):
        frame = _frame(report, index)
        board = frame.get("slide_board") or {}
        entry = report["steps"][index] if index >= 0 else {}
        observed = (entry.get("observation") if index >= 0 else report.get("initial")) or {}
        state = slide_snapshot(observed.get("state"))
        slides = max(0, index - start + int(not original))
        if (not state or observed.get("slide_timeout") or state != slide_snapshot(frame.get("state"))
                or not board.get("layout") or layout and board["layout"] != layout or state["slides"] != slides
                or board.get("tile") != str(state["tileId"]) or len(board.get("box", [])) != 4):
            return None
        if previous and (entry.get("blocked_input") or slide_snapshot(entry.get("before_slide_input")) != previous
                         or state["mapId"] != previous["mapId"] or not original and (
                             state["tileId"] == previous["tileId"] or board.get("changed") is not True)):
            return None
        previous = state
        layout = board["layout"]
        tiles.append(board["tile"])
    return dict(layout=layout, tiles=tiles)


def observation(report, scenario, plan, *, original=False):
    start, marker, end = plan["start"], plan["marker"], plan["end"]
    environment = report.get("capture_environment") or {}
    if (not report.get("ok") or report.get("early_ending") or report.get("control_settle_timeouts")
            or report.get("device") != scenario.device
            or environment.get("seed") != scenario.seed or type(environment.get("seed")) is not int
            or not all(environment.get(key) for key in ("width", "height", "device_scale_factor"))
            or len(report.get("steps", ())) <= end or not _frame(report, marker) or not _frame(report, end)):
        return None
    if original and not any(check.get("area") == "ending" and check.get("step") == end and check.get("passed")
                            for check in report.get("checks", ())):
        return None
    before = start - 1
    fields = [field for field in REWARDS + RESOURCES if measured_outcome(report, before, field) is not None]
    if plan["metric"] in COSTS:
        fields.append(plan["metric"])
    result = dict(evidence_id=report["id"], viewport=[environment.get(key) for key in ("width", "height", "device_scale_factor")])
    for name, index in (("before", before), ("checkpoint", marker), ("ending", end)):
        state = {key: measured_outcome(report, index, key) for key in ("phase", "turn", "mapId", "tileId", *fields)}
        if (type(state["turn"]) is not int or state["turn"] < 0 or state["phase"] not in {"playing", "lost", "won"}
                or any(type(state[field]) not in (int, float) for field in fields)):
            return None
        if index >= marker:
            visible = _frame(report, index).get("state")
            if not isinstance(visible, dict) or any(visible.get(key) != value for key, value in state.items()):
                return None
        result[name] = state
    if (result["before"]["phase"] != "playing" or marker < end and result["checkpoint"]["phase"] != "playing"
            or result["ending"]["phase"] not in {"won", "lost"}):
        return None
    if plan["metric"] not in result["checkpoint"]:
        result["objective"] = measured_outcome(report, marker, plan["metric"])
        if result["objective"] is None:
            return None
    turn = result["before"]["turn"]
    for index in range(start, marker + 1):
        turn += int(scenario.steps[index].action in INPUTS)
        actual = measured_outcome(report, index, "turn")
        if type(actual) is not int or actual != turn:
            return None
    if result["ending"]["turn"] < turn:
        return None
    if original and (result["ending"]["phase"] != "won" or plan["metric"] not in COSTS and not any(
            field in REWARDS and result["ending"][field] > result["before"][field] for field in fields)):
        return None
    if plan["grid"]:
        board = _grid_trace(report, plan, original)
        if not board or result["before"]["mapId"] is None or result["before"]["mapId"] != result["checkpoint"]["mapId"]:
            return None
        result.update(board)
    return result


def same_setup(left, right):
    return all(left.get(key) == right.get(key) for key in ("before", "viewport", "layout"))


def prechoice_text_change(original, revised, start):
    def samples(report):
        entries = [report.get("initial"), *(step.get("observation") for step in report["steps"][:start])]
        texts = [(entry or {}).get("text") for entry in entries]
        if len(texts) != start + 1 or any(not isinstance(text, str) or len(text) >= 4000 for text in texts):
            return None
        normalized = [" ".join(text.split()) for text in texts]
        return normalized if any(normalized) else None

    before, after = samples(original), samples(revised)
    if not before or not after:
        return "unverified"
    return "unchanged" if before == after else "changed"


def comparison(original, other, *, preserve_reference=False):
    if not other or not same_setup(original, other):
        return "unverified"
    if original.get("objective") != other.get("objective") or type(original.get("objective")) is not type(other.get("objective")):
        return "unverified"
    stages = ("checkpoint", "ending")
    if any(other[stage][key] != original[stage][key] for stage in stages for key in ("mapId", "turn")):
        return "unverified"
    matched = True
    for stage in stages:
        expected, measured = original[stage], other[stage]
        worse = (any(measured[key] < expected[key] for key in REWARDS + RESOURCES if key in expected)
                 or any(measured[key] > expected[key] for key in COSTS if key in expected))
        if preserve_reference and (worse or measured["phase"] != expected["phase"]):
            return "regressed"
        if stage == "ending" and (worse or measured["phase"] != expected["phase"]):
            return "different"
        if measured["tileId"] != expected["tileId"] or worse:
            matched = False
    return "substitute" if matched else "rejoined"
