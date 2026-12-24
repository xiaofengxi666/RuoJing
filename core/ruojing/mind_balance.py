"""Short, untimed decision games. Derive actual inputs from a verified winning walkthrough."""
from contextlib import contextmanager
from dataclasses import dataclass

from .decision_probe import measured_outcome
from .evolution_search import candidate_bytes, neighbors
from .game_tuning import FILE, parse_tuning
from .mind_endings import turn_label_warning, victory
from .playtest_assets import source_manifest
from .playtest_dependencies import DependencyTrace
from .playtesting import Expectation, PlayScenario, check_expectation, scenario_key
from .round_outcome import ending as round_ending
from .storage import content_revision
from .web_artifact import public_web_files, staged_web_files


PREFIX = "choice-preview:mind-balance:"
CAPACITY = ("shield_limit", "mistake_limit", "max_errors", "max_moves", "move_limit", "max_turns", "lives")


def _adjacent(param, lower):
    return next((v for v in neighbors(param) if (v < param.value) == lower), None)


def proposed_change(data, hint):
    parameters = {p.id: p for p in parse_tuning(data).parameters}
    name = hint.parameter if hint else next((key for key in CAPACITY if key in parameters), None)
    param = parameters.get(name)
    if not param:
        return None
    lower = not hint or hint.direction == "lower"
    value = _adjacent(param, lower)
    if value is not None:
        return dict(parameter=name, before=param.value, value=value,
                    tuning_sha=content_revision(candidate_bytes(data, param, value)))


def trial_key(revision, route, change=None):
    choice = f"{change['parameter']}:{change['value']}" if change else "-:-"
    return PREFIX + revision + ":" + choice + ":" + content_revision(scenario_key(route.model_dump()).encode())


@contextmanager
def trial_page(root, revision, route, key, options):
    """Stage only publishable bytes. The experiment is a preview, never a project edit."""
    from .preview import ordinary_file

    _, parameter, value, _ = key.removeprefix(PREFIX).split(":")
    manifest = source_manifest(root)
    original = ordinary_file(root, FILE).read_bytes() if FILE in manifest else None
    payload = original
    change = None
    if parameter != "-":
        if original is None:
            raise ValueError("本工程没有可预演的调参表")
        param = next((p for p in parse_tuning(original).parameters if p.id == parameter), None)
        if not param or float(value) != _adjacent(param, float(value) < param.value):
            raise ValueError("调参预演的参数已改变")
        payload = candidate_bytes(original, param, float(value))
        change = dict(parameter=parameter, before=param.value, value=float(value), tuning_sha=content_revision(payload))
    if key != trial_key(revision, route, change):
        raise ValueError("调参预演与当前工程或输入不一致")
    files = public_web_files(list(manifest))
    if original is not None and manifest[FILE]["hash"] != content_revision(original):
        raise ValueError("调参表已变化")
    with staged_web_files(root, files) as page:
        if payload is not None:
            (page / FILE).write_bytes(payload)
            manifest[FILE] = {"hash": content_revision(payload)}
        trace = DependencyTrace(manifest)
        # Only the unchecked shortcut may stop early. A control must play
        # all the way through both endings and the last restart.
        options.update(allowed_files=files, dependency_trace=trace, source_locations=False, mind_loop="delivery",
                       stop_at_ending=not any(s.expect for s in route.steps))
        yield page, dict(key=key, change=change, tuning_sha=manifest.get(FILE, {}).get("hash")), trace


@dataclass(frozen=True)
class Challenge:
    kind: str
    route: PlayScenario
    recovery: PlayScenario | None


def _step(route, check_id):
    indices = [i for i, s in enumerate(route.steps) if s.expect and s.expect.area == check_id]
    named = [i for i in indices if route.steps[i].expect.check_id == check_id]
    matches = named or indices
    return matches[0] if len(matches) == 1 else None


def _clean(step):
    return step.model_copy(update=dict(capture=False, burst=False, purpose=None, expect=None))


def _challenge(source, kind, fixed, recovery):
    """One fresh page for the shortcut. A second tests forgiveness then the original solution."""
    start = source.steps[0]
    restart = source.steps[_step(source, "restart")]
    # The real restart must reset to the same playable state before running
    # the original actions with all their checks, including the final restart.
    first = [start, *map(_clean, recovery)]
    guarded = [*first, _clean(restart), *source.steps[1:]]
    args = dict(device=source.device, seed=source.seed, width=source.width, height=source.height)
    short = PlayScenario(name="简化走法 · " + kind, steps=[_clean(start), *map(_clean, fixed)], **args)
    # Keep the assertions and the real controls. Only the main route needs a burst.
    stills = {len(first) - 1, len(first), len(guarded) - 1,
              len(first) + _step(source, "ending"), len(first) + _step(source, "restart")}
    guarded = [s.model_copy(update=dict(capture=i in stills, burst=False, purpose=None))
               for i, s in enumerate(guarded)]
    try:
        guard = PlayScenario(name="补救与原解 · " + kind, steps=guarded, **args)
    except ValueError:
        # A doubled route can exceed the 40-step or time cap. Never trim
        # assertions to make it fit, but still check the simple strategy.
        guard = None
    return Challenge(kind, short, guard)


def _valid(report, route, *, shortcut=False):
    env = report.get("capture_environment") or {}
    rows = report.get("steps", [])
    steps = route.steps
    if early := report.get("early_ending"):
        if not shortcut or not 1 < len(rows) < len(steps):
            return False
        phase = round_ending((rows[-1].get("observation") or {}).get("state") or {})
        if phase not in {"won", "lost"} or early != dict(index=len(rows) - 1, planned_steps=len(steps), phase=phase):
            return False
        steps = steps[:len(rows)]
    width, height = (390, 844) if route.device == "mobile" else (1440, 900)
    return (report.get("ok") is True and not any(report.get(k) for k in (
        "errors", "blocked_requests", "blocked_inputs", "control_settle_timeouts", "nonfinite_state"))
        and scenario_key(report["scenario"]) == scenario_key(route.model_dump())
        and report.get("device") == route.device and env.get("seed") == route.seed
        and env.get("touch_emulation_enabled") is (route.device == "mobile")
        and not env.get("visual_setup") and env.get("width") == (route.width or width)
        and env.get("height") == (route.height or height) and len(rows) == len(steps)
        and report.get("input_actions") == [s.action for s in steps if s.action in {"key", "click", "touch"}]
        and all(not r.get("reloaded") and r.get("action") == step.model_dump()
                and isinstance((r.get("observation") or {}).get("state"), dict)
                and (not step.expect or (r.get("check") or {}).get("passed") is True)
                for step, r in zip(steps, rows)))


def _state(report, index):
    return report["steps"][index]["observation"]["state"]


def _outcome(report, index, metric):
    value = measured_outcome(report, index, metric) if metric else None
    return dict(phase=measured_outcome(report, index, "phase"),
                reward=value if type(value) in (int, float) else None)


def _photo(report, index):
    return any(s.get("step_index") == index and not s.get("sequence") and not s.get("state_error")
               and s.get("state") == _state(report, index) for s in report["screenshots"])


def alternate_ending(source, reference):
    """Replay a two-choice turn history with only the final key changed."""
    if (source.device != "desktop" or source.seed is None or source.entry != "index.html"
            or source.visual_setup or source.standalone or source.record or source.has_manual_audio()
            or any(s.at_ms is not None or s.hold or s.allow_blocked or s.framing for s in source.steps)
            or not _valid(reference, source) or _step(source, "start") != 0):
        return
    end, restart = _step(source, "ending"), _step(source, "restart")
    if (not end or not restart or end >= restart or not _photo(reference, end)
            or not victory(_state(reference, end).get("phase"))
            or _state(reference, restart) != _state(reference, 0)):
        return
    actions = [i for i in range(1, end + 1) if source.steps[i].action == "key"]
    keys = {source.steps[i].key for i in actions}
    if (not 2 <= len(actions) <= 14 or len(keys) != 2 or source.steps[0].key in keys
            or source.steps[restart].key in keys or source.steps[0].action != "key"
            or any(s.action not in {"key", "inspect", "wait"} for s in source.steps[1:end + 1])):
        return
    last = actions[-1]
    if (_state(reference, last) != _state(reference, end) or not _state(reference, last).get("result")
            or any(_state(reference, i).get("phase") != "playing" for i in range(last))):
        return
    for turn, i in enumerate(actions, 1):
        before, after = _state(reference, i - 1), _state(reference, i)
        history = after.get("history")
        if (type(after.get("turn")) is not int or after["turn"] != turn or before.get("turn") != turn - 1
                or not isinstance(history, list) or len(history) != turn or history[:-1] != before.get("history")):
            return
    alternative = next(s for s in source.steps[1:last] if s.action == "key" and s.key != source.steps[last].key)
    steps = [_clean(s) for s in source.steps[:last]]
    steps.append(_clean(alternative).model_copy(update=dict(label="最后一回合改选", capture=True)))
    return source.trial_scenario(steps).model_copy(update=dict(name="结算对照 · 最后一步改选"))


def ending_observation(route, reference, report):
    """A new phase alone is insufficient. Check the prefix, rendered result and turn log."""
    last = len(route.steps) - 1
    if (not _valid(report, route) or not _photo(report, last)
            or any(_state(report, i) != _state(reference, i) for i in range(last))):
        return
    before, after = [s["observation"] for s in report["steps"][-2:]]
    state = after["state"]
    label = state.get("result")
    history = state.get("history")
    if (not isinstance(label, str) or not label.strip() or label not in (after.get("text") or "")
            or not isinstance(state.get("phase"), str) or not 1 <= len(state["phase"]) <= 64
            or state["phase"] in ("playing", _state(reference, last)["phase"])
            or type(state.get("turn")) is not int or state["turn"] != _state(reference, last)["turn"]
            or not isinstance(history, list) or len(history) != state["turn"]
            or history[:-1] != before["state"]["history"] or history == _state(reference, last)["history"]):
        return
    return dict(turn=state["turn"], keys=[s.key for s in route.steps[1:] if s.action == "key"],
                result_warning=turn_label_warning(before, after, last))


def paired_ending(source, desktop, variant, phase):
    """A supplemental real route. Keep the checked win and restart, then play the observed alternative."""
    restart, end = _step(source, "restart"), _step(source, "ending")
    last = len(variant.steps) - 1
    if (not restart or not end or not 1 < last <= end < restart or source.seed != desktop.seed
            or source.timed_capture() or source.audio_check or source.has_manual_audio()
            or len(source.steps) != len(desktop.steps) or not phase):
        return
    # Map the demonstrated keyboard action back to its own touch input, never
    # guess a selector or replay coordinates from a different device.
    substitute = next((i for i, s in enumerate(desktop.steps[:last])
                       if s.action == "key" and s.key == variant.steps[-1].key), None)
    if not substitute:
        return
    if source.device == "mobile":
        bindings = {}
        for i, s in enumerate(desktop.steps[1:last + 1], 1):
            if s.action != "key":
                continue
            target = source.steps[i]
            if (target.action != "touch" or not target.selector
                    or bindings.setdefault(s.key, target.selector) != target.selector):
                return
        if len(set(bindings.values())) != 2:
            return
    first = [s.model_copy(update=dict(capture=i in (0, end, restart) or bool(s.purpose)))
             for i, s in enumerate(source.steps[:restart + 1])]
    final = _clean(source.steps[substitute]).model_copy(update=dict(
        label="最后一回合改选，核对另一结局", capture=True,
        expect=Expectation(area="ending", path="phase", value=phase)))
    steps = [*first, *map(_clean, source.steps[1:last]), final]
    return source.trial_scenario(steps).model_copy(update=dict(name="同版双结局-" + source.device))


def paired_result(route, report, reference, turn):
    if not _valid(report, route):
        return False
    last = len(route.steps) - 1
    restart = _step(route, "restart")
    ending = _step(route, "ending")
    return bool(ending and restart and _photo(report, ending) and _photo(report, last)
                and _state(report, ending)["phase"] != _state(report, last)["phase"]
                and _state(report, last).get("turn") == turn
                and all(_state(report, i) == _state(reference, i - restart) for i in range(restart, last))
                and not report.get("result_warning"))


def challenges(source, reference):
    """Use only demonstrated discrete inputs. Never copy a move across a loss or a reset."""
    if (source.device != "desktop" or source.seed is None or source.visual_setup or source.standalone
            or source.has_manual_audio() or source.record
            or source.entry != "index.html" or any(s.at_ms is not None or s.hold or s.allow_blocked or s.framing
                                                   for s in source.steps)
            or not _valid(reference, source)):
        return
    start, end, restart = (_step(source, k) for k in ("start", "ending", "restart"))
    steps = source.steps
    if (start != 0 or end is None or restart is None or not start < end < restart
            or steps[0].action not in {"key", "click"} or steps[restart].action not in {"key", "click"}
            or _state(reference, 0).get("phase") != "playing" or _state(reference, end).get("phase") != "won"
            or _state(reference, restart).get("phase") != "playing" or not _photo(reference, end)):
        return
    actions = [i for i in range(1, end + 1) if steps[i].action == "key"]
    if not 3 <= len(actions) <= 14 or len(set(steps[i].key for i in actions)) < 2:
        return
    last = actions[-1]
    if any(_state(reference, i).get("phase") != "playing" for i in range(last)):
        return
    reserved = {s.key for s in (steps[0], steps[restart]) if s.action == "key"}
    if any(steps[i].action not in {"key", "inspect", "wait"} or steps[i].action == "key" and steps[i].key in reserved
           for i in range(1, end + 1)):
        return
    # Do not treat correcting a deliberate error as an easier winning strategy.
    for field in ("errors", "mistakes", "misses"):
        if any(_state(reference, i).get(field) != _state(reference, 0).get(field) for i in actions):
            return
    for field in ("wave", "turn", "round", "moves", "step"):
        values = [_state(reference, i).get(field) for i in [0, *actions]]
        if not all(type(v) is int for v in values):
            continue
        changes = [b - a for a, b in zip(values, values[1:])]
        advances = [i for i, d in zip(actions, changes) if d == 1]
        if set(changes) <= {0, 1} and len(advances) >= 3 and advances[-1] == last:
            break
    else:
        return
    body = range(1, end + 1)
    if len(advances) == len(actions):
        # Each choice advances the round. A single wrong choice in the middle
        # provides a different control from always pressing the same key.
        keys = list(dict.fromkeys(steps[i].key for i in actions))
        for key in keys[:2]:
            other = [i for i in actions if steps[i].key != key]
            if len(other) < 2:
                continue
            slip = min(other, key=lambda i: abs(actions.index(i) - len(actions) // 2))
            fixed = [steps[i].model_copy(update={"key": key}) if i in actions else steps[i] for i in body]
            recovery = [fixed[i - 1] if i == slip else steps[i] for i in body]
            yield _challenge(source, "重复 " + key, fixed, recovery)
    elif len({steps[i].key for i in advances}) == 1:
        # Separate configuration from the common advance input. Try moving
        # the first adjustment to setup, then try the untouched opening.
        setup = [i for i in actions if i not in advances]
        if not setup or any(steps[i].key == steps[last].key for i in setup):
            return
        swaps = [[i for i in setup if a < i < b] for a, b in zip(advances, advances[1:])]
        swaps = [group for group in swaps if group]
        if len(swaps) < 2:
            return
        # Postpone one adjustment for a wave, then let the player catch
        # up using exactly the original controls in their original order.
        delayed = swaps[0]
        next_wave = next(i for i in advances if i > delayed[-1])
        recovery = []
        for i in body:
            if i not in delayed:
                recovery.append(steps[i])
            if i == next_wave:
                recovery.extend(steps[j] for j in delayed)
        for limit, kind in [(swaps[0][-1], "首次调整提前到开局"), (advances[0], "只做开局布置")]:
            prefix = [steps[i] for i in setup if i <= limit]
            fixed = prefix + [steps[i] for i in body if i not in setup]
            yield _challenge(source, kind, fixed, recovery)


def result(report, route, metric, *, guarded=False):
    """Unfinished or invalid input is never a defeat. Verify the terminal screenshot too."""
    if not _valid(report, route, shortcut=not guarded):
        return None
    end = len(report["steps"]) - 1
    opening = _state(report, 0)
    if opening.get("phase") != "playing":
        return None
    if guarded:
        # The first two reserved stills show recovery and the reset.
        reset = [i for i, step in enumerate(route.steps) if step.capture][1]
        end = reset - 1
        restart = _step(route, "restart")
        if any(not _photo(report, i) or _state(report, i) != opening for i in (reset, restart)):
            return None
        if any(_state(report, i - 1).get("phase") != "playing" for i in range(reset + 1, _step(route, "ending") + 1)
               if route.steps[i].action in {"key", "touch", "click"}):
            return None
    if any(_state(report, i - 1).get("phase") != "playing" for i in range(1, end + 1)
           if route.steps[i].action in {"key", "touch", "click"}):
        return None
    if not _photo(report, end):
        return None
    outcome = _outcome(report, end, metric)
    if outcome["phase"] not in {"won", "lost"}:
        return None
    if guarded:
        index = _step(route, "ending")
        if not _photo(report, index):
            return None
        outcome["solution"] = _outcome(report, index, metric)
    return outcome


def retains(outcome, baseline, metric):
    return bool(outcome and baseline and outcome["phase"] == baseline["phase"] == "won"
                and (not metric or outcome["reward"] is not None and baseline["reward"] is not None
                     and outcome["reward"] >= baseline["reward"]))


def _meets_goal(source, report):
    # Reaching "won" without the requested item or score is a different
    # outcome. Only compare stable state assertions at the end of this run.
    ending, restart = _step(source, "ending"), _step(source, "restart")
    for step in source.steps[ending:restart]:
        check = step.expect
        if (check and check.source == "state" and check.area in {"ending", "progress"}
                and check.operator not in {"changed", "unchanged"}
                and not check_expectation(check, {}, report["steps"][-1]["observation"])["passed"]):
            return False
    return True


async def experiment(source, reference, metric, change, play, remaining):
    """At most two shortcut pages and three controlled follow-ups. No automatic adoption."""
    attempts = []
    trial = dict(status="not_found", reference_id=reference["id"], seed=source.seed, attempts=attempts)
    ending = _step(source, "ending")
    if ending is None or ending >= len(reference.get("steps", [])):
        return None
    main = _outcome(reference, ending, metric)
    if metric and main["reward"] is None:
        return None
    trial.update(solution=main, metric=metric)
    for challenge in challenges(source, reference):
        if remaining() < 1:
            trial.update(status="incomplete", reason="budget")
            break
        baseline = await play(challenge.route, None)
        outcome = result(baseline, challenge.route, metric)
        attempts.append(dict(strategy=challenge.kind, id=baseline["id"], outcome=outcome,
                             keys=[s.key for s in challenge.route.steps[1:len(baseline["steps"])] if s.action == "key"]))
        if not outcome or _state(baseline, 0) != _state(reference, 0):
            trial["status"] = "unverified"
            continue
        if not retains(outcome, main, metric):
            continue
        if not _meets_goal(source, baseline):
            attempts[-1]["goal_met"] = False
            continue
        trial.update(status="shortcut", strategy=challenge.kind)
        if not challenge.recovery:
            trial["reason"] = "recovery_too_long"
            return trial
        if not change or remaining() < 3:
            trial["reason"] = "budget" if change else "no_parameter"
            return trial
        if not baseline["mind_balance"]["loaded"]:
            trial["reason"] = "tuning_not_loaded"
            return trial
        # A winning solution alone is insufficient: a distinct recovery must
        # already work and must still work after the proposed one-notch edit.
        before = await play(challenge.recovery, None)
        guard = result(before, challenge.recovery, metric, guarded=True)
        first_end = next(i for i, s in enumerate(challenge.recovery.steps) if s.capture)
        trial["control"] = dict(id=before["id"], outcome=guard,
                                keys=[s.key for s in challenge.recovery.steps[1:first_end + 1] if s.action == "key"])
        if (not before["mind_balance"]["loaded"] or not guard or guard["phase"] != "won"
                or guard["solution"] != main or _state(before, 0) != _state(reference, 0)):
            trial["reason"] = "recovery_unverified"
            return trial
        other = await play(challenge.route, change)
        weaker = result(other, challenge.route, metric)
        trial["candidate"] = dict(id=other["id"], outcome=weaker, **change)
        if not other["mind_balance"]["loaded"] or not weaker or weaker["phase"] != "lost":
            trial["reason"] = "shortcut_not_removed"
            return trial
        after = await play(challenge.recovery, change)
        checked = result(after, challenge.recovery, metric, guarded=True)
        trial["candidate_control"] = dict(id=after["id"], outcome=checked)
        if failed := next((c for c in after.get("checks", ()) if c.get("passed") is False), None):
            trial["candidate_control"]["failed_check"] = {
                k: failed[k] for k in ("step", "area", "path", "operator", "value", "actual")
                if k in failed and len(str(failed[k])) <= 120}
        if (not after["mind_balance"]["loaded"] or not retains(checked, guard, metric)
                or not retains(checked["solution"], main, metric) or _state(after, 0) != _state(other, 0)):
            trial["reason"] = "recovery_or_solution_changed"
            return trial
        trial["status"] = "suggested"
        return trial
    return trial if attempts else None
