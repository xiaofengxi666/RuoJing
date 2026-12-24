"""Select repeatable audio trials from observed play and restart evidence."""
import contextlib

from .playtest_scenarios import (
    AudioCheck, DEVICE_INPUTS, Expectation, PlayScenario, _same_audio_input, _state_value,
    check_expectation, scenario_key,
)
from .production_audio import confirmed_change


def _verified_play_phase(scenario, steps, index, phase):
    """A custom in-game phase needs a confirmed start and continuous same-phase observations."""
    if phase == "playing":
        return True
    if not isinstance(phase, str) or not phase.strip() or phase.casefold().strip() in {
        "title", "menu", "paused", "pause", "won", "lost", "ending", "ended", "over", "gameover", "result"
    }:
        return False
    for position in range(index - 1, -1, -1):
        step, row = scenario.steps[position], steps[position]
        spec, check = step.expect, row.get("check") or {}
        if (row.get("reloaded") or row.get("blocked_input") or row.get("error")
                or _state_value(row.get("observation") or {}, "phase") != phase
                or (spec and (spec.area == "ending" or not check.get("passed")))):
            return False
        if spec and spec.area in {"start", "restart"}:
            return (step.action in DEVICE_INPUTS[scenario.device] and not step.allow_blocked
                    and spec.source == "state" and spec.path == "phase" and spec.operator == "equals"
                    and spec.value == phase == check.get("actual") and confirmed_change(check))
    return False


def verified_custom_play_frame(scenario, steps, index, state):
    """For a custom phase, require a real start and uninterrupted evidence through the pictured action."""
    if not isinstance(state, dict) or type(index) is not int or not 0 <= index < min(len(steps), len(scenario.steps)):
        return False
    phase = state.get("phase")
    if not isinstance(phase, str) or phase.strip().casefold() in {
        "intro", "cover", "end", "done", "complete", "completed", "results", "game_over"
    }:
        return False
    action = scenario.steps[index]
    row = steps[index]
    if (row.get("index") != index or (row.get("observation") or {}).get("state") != state
            or not action.expect or action.expect.area not in {"controls", "progress"}
            or not (row.get("check") or {}).get("passed")):
        return False
    # The verifier inspects steps strictly before its cursor. Include this step as well.
    return _verified_play_phase(scenario, steps, index + 1, phase)


def _observed_restart(scenario, steps, index, expect, previous, phase):
    """Reuse a verified ending and restart for a gain earned by successive different inputs."""
    core = scenario.steps[index]
    current = _state_value(steps[index].get("observation") or {}, expect.path)
    if (type(previous) not in (int, float) or type(current) not in (int, float) or current <= previous
            or current != steps[index]["check"]["actual"] or core.action not in DEVICE_INPUTS[scenario.device]):
        return []
    rearm, ending = [], None
    advanced = False
    for position in range(index + 1, min(len(steps), len(scenario.steps))):
        following, row = scenario.steps[position], steps[position]
        spec, check = following.expect, row.get("check") or {}
        player_input = following.action in DEVICE_INPUTS[scenario.device]
        if (row.get("error") or row.get("blocked_input") or row.get("reloaded") or row.get("index") != position
                or row.get("action") != following.model_dump()
                or following.hold or following.at_ms is not None or following.allow_blocked
                or (not player_input and following.action not in {"wait", "inspect"})
                or (spec and not check.get("passed"))):
            return []
        observed = row.get("observation") or {}
        stage = _state_value(observed, "phase")
        value = _state_value(observed, expect.path)
        if not isinstance(stage, str) or not stage or type(value) not in (int, float):
            return []
        # Keep the entire contiguous segment, including observation steps. Its
        # assertions, timings, source indices and cost must agree with the main run.
        move = following.model_copy(update=dict(purpose=None, burst=False, capture=False, framing=[],
            expect=spec.model_copy(update=dict(check_id=None, criterion_id=None)) if spec else None))
        if spec and spec.area == "restart":
            if (not advanced or not ending or not player_input or stage != phase or value != previous
                    or spec.source != "state" or spec.path != "phase" or spec.operator != "equals"
                    or spec.value != phase or check.get("previous") != ending or check.get("actual") != phase):
                return []
            verify = Expectation(area=expect.area, path=expect.path, value=previous)
            return [*rearm, move.model_copy(update=dict(expect=verify))]
        if ending and stage != ending:
            return []
        if player_input:
            if (ending or not spec or spec.source != "state" or spec.path != expect.path
                    or spec.area not in {"controls", "progress"} or not confirmed_change(check)
                    or check["previous"] != current or check["actual"] != value or value <= current):
                return []
            # If an ordinary repeat already worked, keep the short trial.
            if not advanced and _same_audio_input(core, following):
                return []
            advanced, current = True, value
        elif value != current:
            return []
        if spec and spec.area == "ending" and spec.source == "state" and spec.path == "phase":
            if (spec.operator != "equals" or spec.value != stage or check.get("actual") != stage
                    or stage.strip().casefold() in {"pause", "paused", "menu", "title"} or stage == phase):
                return []
            ending = stage
        rearm.append(move)
    return []


def _observed_rearm(scenario, steps, index):
    """Use a verified return move or a short observed ending/restart, never a state reset."""
    action = scenario.steps[index]
    expect = action.expect
    entry = steps[index]
    if (not expect or expect.source != "state" or expect.area not in {"controls", "progress"} or action.hold
            or action.at_ms is not None
            or entry.get("reloaded") or entry.get("blocked_input") or entry.get("error")
            or index + 1 >= min(len(steps), len(scenario.steps))):
        return []
    observed = entry.get("observation") or {}
    phase = _state_value(observed, "phase")
    if not _verified_play_phase(scenario, steps, index, phase):
        return []
    previous = entry["check"]["previous"]
    empty_slot = entry["check"].get("previous_null") is True or previous == ""
    rearm = []
    finished = False
    for position in range(index + 1, min(index + 5, len(steps), len(scenario.steps))):
        following, row = scenario.steps[position], steps[position]
        check = following.expect
        # A turn-based route can leave time for animation before the verified
        # return move. Replay that exact wait and check the resource again.
        if following.action == "wait" and position == index + 1 and not empty_slot:
            settled = row.get("observation") or {}
            stable = Expectation(area=expect.area, path=expect.path, operator="unchanged")
            if (check or following.hold or following.at_ms is not None or following.allow_blocked
                    or following.capture or following.burst or following.purpose or following.framing
                    or row.get("error") or row.get("blocked_input") or row.get("reloaded") or row.get("check")
                    or row.get("action") != following.model_dump() or row.get("index") != position
                    or settled.get("state") != observed.get("state")
                    or not check_expectation(stable, observed, settled)["passed"]):
                break
            rearm.append(following.model_copy(update=dict(expect=stable)))
            continue
        if (following.action not in {"key", "click", "touch"} or following.allow_blocked or following.hold
                or following.at_ms is not None
                or row.get("error") or row.get("blocked_input") or row.get("reloaded")
                or not check or check.source != "state" or check.operator == "unchanged"
                or not confirmed_change(row.get("check") or {})):
            break
        restored = row.get("observation") or {}
        playing = _state_value(restored, "phase") == phase
        move = following.model_copy(update=dict(purpose=None, burst=False, capture=False, framing=[],
            expect=check.model_copy(update=dict(check_id=None, criterion_id=None))))
        if not empty_slot:
            if not playing or check.area not in {"controls", "progress"} or type(previous) not in (int, float, str, bool):
                break
            verify = Expectation(area=expect.area, path=expect.path, value=previous)
            if confirmed_change(check_expectation(verify, observed, restored)):
                return [*rearm, move.model_copy(update=dict(expect=verify))]
            break
        # A one-use choice may only become available again after an actual replay.
        rearm.append(move)
        if finished:
            if check.area == "restart" and playing and _state_value(restored, expect.path, object()) == previous:
                return rearm
            break
        finished = check.area == "ending"
        if finished and _state_value(restored, "phase") not in ("won", "lost", "ending", "ended"):
            break
        if not finished and (not playing or check.area not in {"controls", "progress"}):
            break
    # Prefer a short return move. Only a one-way gain falls back to the observed ending and restart.
    if not empty_slot:
        return _observed_restart(scenario, steps, index, expect, previous, phase)
    return []


def _rearm_gap(scenario, main, index, trial):
    """Locate a single omitted input before restart. Never rewrite a configured audio trial."""
    rearm = scenario.audio_check.rearm_steps if scenario.audio_check else []
    inputs = DEVICE_INPUTS[scenario.device]
    if not rearm or any(s.at_ms is not None or s.hold or s.allow_blocked
                        or s.action not in inputs | {"wait", "inspect"} for s in [*scenario.steps, *rearm]):
        return
    muted = next((s for s in trial if s["action"].get("purpose") == "muted_core"), None)
    if (not muted or muted.get("error") or muted.get("blocked_input")
            or not confirmed_change(muted.get("check") or {})
            or not confirmed_change(main[index].get("check") or {})):
        return
    levels = (muted.get("runtime") or {}).get("audio_peak") or {}
    if set(levels) != {"music", "sfx"} or max(levels.values()) >= .001:
        return

    # A different route is legitimate. Only suggest an insertion if the entire
    # input sequence, including the setup for the next core, otherwise agrees.
    start = ending = restart = None
    for i, row in enumerate(main):
        action, check = scenario.steps[i], row.get("check") or {}
        if (row.get("index") != i or row.get("error") or row.get("blocked_input") or row.get("reloaded")
                or (action.expect and not check.get("passed"))):
            return
        if (not check.get("passed") or check.get("source") != "state" or check.get("path") != "phase"
                or check.get("operator") != "equals"):
            continue
        if i < index and check["area"] == "start" and action.action in inputs and confirmed_change(check):
            start = i
        if i > index and check["area"] == "ending":
            ending = i
        if i > index and check["area"] == "restart":
            if (start is None or ending is None or action.action not in inputs or not confirmed_change(check)
                    or check["previous"] != main[ending]["check"]["actual"]
                    or check["actual"] != main[start]["check"]["actual"]):
                return
            restart = i
            break
    if restart is None:
        return
    expected = [i for i in (*range(index + 1, restart + 1), *range(start + 1, index))
                if scenario.steps[i].action in inputs]
    actual = [i for i, step in enumerate(rearm) if step.action in inputs]
    if len(expected) != len(actual) + 1:
        return
    gap = next((j for j, (a, b) in enumerate(zip(expected, actual))
                if not _same_audio_input(scenario.steps[a], rearm[b])), None)
    if (gap is None or expected[gap] >= restart
            or any(not _same_audio_input(scenario.steps[a], rearm[b])
                   for a, b in zip(expected[gap + 1:], actual[gap:]))):
        return
    missing = expected[gap]
    step = scenario.steps[missing]
    if not confirmed_change(main[missing].get("check") or {}) or not (step.selector or step.action == "key"):
        return
    first_difference = muted["index"] + 1 + actual[gap]
    if len(trial) <= first_difference or any(s.get("error") or s.get("blocked_input")
            or s.get("check") and not s["check"]["passed"] for s in trial[:first_difference]):
        return
    # Missing rearm input can prevent a later rearm action or leave the restored
    # core ineffective. It does not explain failure of the sound toggle itself.
    failure = next((s for s in trial[first_difference:] if s.get("error") or s.get("blocked_input")
                    or s.get("check") and not s["check"]["passed"]
                    or s["action"].get("purpose") == "core" and not confirmed_change(s.get("check") or {})), None)
    if not failure:
        return
    if failure["index"] > muted["index"] + len(rearm):
        check = failure.get("check") or {}
        if (failure["action"].get("purpose") != "core" or failure.get("error") or failure.get("blocked_input")
                or check.get("source") != "state" or check.get("previous") is None
                or check["previous"] != check.get("actual")):
            return
    return dict(source_step=missing, before_rearm_step=actual[gap], restart_step=restart,
                input=step.model_dump(include={"action", "key"} if step.action == "key"
                                      else {"action", "selector", "selector_index"}, exclude_none=True))


def audio_recheck(scenario: PlayScenario, report: dict):
    """Build a separate trial from verified player inputs, never edit the stored walkthrough."""
    trial = report.get("audio_trial") or {}
    issue = trial.get("issue") or {}
    if (not report.get("ok") or report.get("evidence_scope") or not scenario.auto_audio()
            or scenario.visual_setup or scenario.standalone or scenario.entry != "index.html"
            or report.get("device") != scenario.device or trial.get("device") != scenario.device
            or trial.get("mode") != "configured" or trial.get("ok") is not False
            or issue.get("reason") != "input_unconfirmed" or not issue.get("rearm_gap")
            or scenario_key(report.get("scenario")) != scenario_key(scenario.model_dump())
            or len(report.get("steps", ())) != len(scenario.steps)):
        return
    index, _ = scenario.audio_route()
    if index != trial.get("source_step"):
        return
    gap = _rearm_gap(scenario, report["steps"], index, trial["steps"])
    if not gap or gap != issue["rearm_gap"]:
        return
    payload = scenario.model_dump()
    step = scenario.steps[gap["source_step"]].model_dump(
        exclude={"purpose", "expect", "capture", "burst", "framing"})
    payload["audio_check"]["rearm_steps"].insert(gap["before_rearm_step"], step)
    candidate = PlayScenario.model_validate(payload)
    candidate.audio_route()  # Reapply the combined step and duration limits.
    return candidate


def _infer_audio_route(scenario, steps, candidates, extra_pages):
    """Only replay a toggle that a player could reach before an effective core input."""
    reachable = [i for i in candidates if steps[i].get("mute_selector")]
    if not reachable:
        return None, dict(stage="mute", step_index=candidates[0], reason="mute_control_unavailable", next_action="replay",
                          detail="核心输入前未找到唯一可操作的 [data-rj-mute] 或 #mute，可在 audio_check.mute_selector 指定静音控件。")
    index = next((i for i in reachable if confirmed_change(steps[i].get("check") or {})), None)
    if index is None:
        return None, dict(stage="muted_core", step_index=reachable[0], reason="input_unconfirmed", next_action="replay",
                          detail="核心输入没有产生已确认的变化，请给有效操作添加 core 和玩法断言后重放。")
    if extra_pages < 1:
        return None, dict(stage="mute", step_index=index, reason="page_budget", next_action="replay",
                          detail="当前试玩余量只有主路线一页，音频复测还需一页。可用 audio_check 显式预留复测页。")
    options = AudioCheck(mute_selector=steps[index]["mute_selector"], core_step_index=index)
    if rearm := _observed_rearm(scenario, steps, index):
        # An optional return move must never crowd out an otherwise affordable trial.
        with contextlib.suppress(ValueError):
            return scenario.audio_route(options.model_copy(update={"rearm_steps": rearm})), None
    try:
        plan = scenario.audio_route(options)
    except ValueError as exc:
        return None, dict(stage="mute", step_index=index, reason="route_budget", next_action="replay", detail=str(exc))
    return plan, None
