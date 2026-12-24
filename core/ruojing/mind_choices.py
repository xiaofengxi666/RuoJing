"""Find the result of two different first choices in a single GameMind walkthrough."""
import json
import re

from .playtesting import DEVICE_INPUTS, check_expectation, is_controlled_visual
from .production_audio import confirmed_change
from .world.evidence import world_input


def _state(row):
    observation = row.get("observation") or {}
    state = observation.get("state")
    if (not isinstance(state, dict) or not state or observation.get("stateError")
            or observation.get("nonfinite") or not state.get("phase")):
        return
    return state


def _same(before, after):
    # Keep booleans, numbers, nested structures and missing fields distinct.
    return json.dumps(before, sort_keys=True) == json.dumps(after, sort_keys=True)


def _outcome(report, index, inputs):
    """A following wait may have the still, but it may not change the measured state."""
    rows = report["steps"]
    state = _state(rows[index])
    if not state:
        return
    for n in range(index, len(rows)):
        row = rows[n]
        if n > index and (row["action"]["action"] in inputs or not _same(_state(row), state)):
            return
        if not row.get("screenshot"):
            continue
        shots = [s for s in report["screenshots"] if s.get("step_index") == n and not s.get("sequence")]
        if len(shots) != 1:
            return
        frame, = shots
        if (frame.get("file") != row["screenshot"] or not re.fullmatch(r"frame-\d{2,3}\.png", frame["file"])
                or not re.fullmatch(r"[a-f0-9]{64}", frame.get("sha256") or "")
                or frame.get("state_error") or frame.get("blank_canvas")
                or not _same(state, frame.get("state"))):
            return
        return frame


def first_choice(scenario, report):
    """A prompt to inspect already recorded results. Never a replay, rubric or pass."""
    rows = report.get("steps", [])
    inputs = DEVICE_INPUTS[scenario.device]
    if (not report.get("ok") or not report.get("screenshots") or report.get("errors")
            or report.get("evidence_scope") or report.get("standalone") or is_controlled_visual(report)
            or report.get("blocked_inputs") or report.get("blocked_requests") or report.get("nonfinite_state")
            or report.get("control_settle_timeouts") or scenario.visual_setup or scenario.standalone
            or scenario.entry != "index.html" or scenario.seed is None or report.get("device") != scenario.device
            or (report.get("capture_environment") or {}).get("seed") != scenario.seed
            or report.get("scenario") != scenario.model_dump() or len(rows) != len(scenario.steps)
            or report.get("input_actions") != [s.action for s in scenario.steps if s.action in inputs]):
        return
    markers = {}
    before = report.get("initial") or {}
    for i, (step, row) in enumerate(zip(scenario.steps, rows)):
        if (row.get("index") != i or row.get("action") != step.model_dump() or row.get("reloaded")
                or row.get("blocked_input") or row.get("error") or step.at_ms is not None or step.hold
                or step.allow_blocked or step.end_x is not None or step.action not in inputs | {"wait", "inspect"}):
            return
        after = row.get("observation") or {}
        if step.expect:
            check = check_expectation(step.expect, before, after)
            mark = step.expect.check_id
            if not check["passed"] or mark in markers or not _same(check, row.get("check")):
                return
            if mark:
                markers[mark] = i
        before = after
    if not {"start", "ending", "restart", "again"} <= markers.keys():
        return
    start, end, restart, again = (markers[k] for k in ("start", "ending", "restart", "again"))
    if not start < end < restart < again or rows[end]["check"].get("area") != "ending":
        return
    first = next((i for i in range(start + 1, end) if scenario.steps[i].action in inputs), None)
    if first is None:
        return
    for i in (start, first, restart, again):
        check = rows[i].get("check") or {}
        area = check.get("area")
        if (scenario.steps[i].action not in inputs or check.get("source") != "state" or not confirmed_change(check)
                or (i in (start, restart) and (area != ("start" if i == start else "restart") or check.get("path") != "phase"))
                or (i in (first, again) and area not in {"progress", "controls"})):
            return
    # A shuffled next round, alternate opening, passive clock or additional move
    # cannot establish a comparable first choice.
    opening, previous = _state(rows[start]), _state(rows[restart - 1])
    if (not opening or not previous or previous["phase"] == opening["phase"]
            or any(s.action in inputs for s in scenario.steps[end + 1:restart])
            or not _same(_state(rows[end]), previous)
            or not _same(_state(rows[restart]), opening)
            or any(rows[i]["action"]["action"] in inputs or not _same(_state(rows[i]), opening)
                   for a, b in ((start, first), (restart, again)) for i in range(a + 1, b))):
        return
    a, b = scenario.steps[first], scenario.steps[again]
    if a.action != b.action or a.duration_ms != b.duration_ms or world_input(rows[first]["action"]) == world_input(rows[again]["action"]):
        return
    left, right = _outcome(report, first, inputs), _outcome(report, again, inputs)
    if not left or not right or left["file"] == right["file"]:
        return
    # Return only bounded, numeric values from checked gameplay fields. Never
    # quote text, selectors or arbitrary state strings from the project.
    differences = {}
    checked = (rows[i]["check"] for i in (first, again, *markers.values()))
    for key in dict.fromkeys(c["path"] for c in checked if c["source"] == "state"):
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]{0,31}", key):
            continue
        values = [s.get(key) for s in (opening, left["state"], right["state"])]
        if all(type(v) in (int, float) and abs(v) <= 1e12 for v in values) and values[1] != values[2]:
            differences[key] = values
            if len(differences) == 2:
                break
    distinct_phase = left["state"]["phase"] != right["state"]["phase"]
    if not differences and not distinct_phase:
        return
    return dict(inputs=[first, again], frames=[left["file"], right["file"]], values=differences,
                different_phase=distinct_phase, same_pixels=left["sha256"] == right["sha256"])


def mobile_choice_frames(summary):
    """Use the mobile slots for the two first moves. Desktop keeps the action and its lead-in."""
    pair = summary.get("first_choice")
    if (not pair or not summary.get("ok") or summary.get("device") != "mobile"
            or summary.get("evidence_scope") or summary.get("errors") or summary.get("result_warning")
            or summary.get("blocked_inputs") or summary.get("blocked_requests") or is_controlled_visual(summary)
            or (summary.get("world_model") or {}).get("review") or pair.get("same_pixels") is not False
            or any(not c.get("passed") for c in summary.get("checks", []))):
        return []
    inputs, files = pair.get("inputs"), pair.get("frames")
    steps = summary["scenario"]["steps"]
    if (not isinstance(inputs, list) or not isinstance(files, list) or len(inputs) != 2 or len(files) != 2
            or not all(type(i) is int for i in inputs) or not 0 <= inputs[0] < inputs[1] < len(steps)
            or (steps[inputs[1]].get("expect") or {}).get("check_id") != "again"):
        return []
    result = []
    for i, filename, label in zip(inputs, files, ("first choice", "replay choice")):
        shots = [f for f in summary["screenshots"] if f.get("file") == filename and not f.get("sequence")]
        if len(shots) != 1:
            return []
        frame, = shots
        n = frame.get("step_index")
        if (type(n) is not int or not i <= n < len(steps) or steps[i].get("action") != "touch"
                or any(step.get("action") not in {"wait", "inspect"} for step in steps[i+1:n+1])
                or not frame.get("sha256") or frame.get("state_error") or frame.get("blank_canvas")):
            return []
        result.append((n, 0, label, frame))
    return result if result[0][3]["sha256"] != result[1][3]["sha256"] else []
