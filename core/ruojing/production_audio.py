"""Evaluate the two real audio buses in one continuous player session."""

def _nonzero(audio, bus):
    return audio.get(bus, 0) >= .001


AUDIO_STEPS = {
    "mute": "点击静音控件（mute）",
    "muted_core": "静音时重复同一核心操作（muted_core）",
    "unmute": "点击恢复声音的控件（unmute）",
    "restored_core": "恢复后重复静音时的核心操作（core）",
}


def _audio_route_issue(steps):
    """Return the first unmet part of one route, or None when it proves the full sequence."""
    audible_core = muted_action = None
    muted = unmuted = False
    attempts = {}
    for index, step in enumerate(steps):
        runtime = step.get("runtime") or {}
        action = step["action"]
        purpose, signal = action.get("purpose"), runtime.get("audio_peak", {})
        same_core = (action["action"], action.get("selector"), action.get("key"), action.get("x"), action.get("y"))
        stage, matches = purpose, True
        if purpose == "core":
            audible = _nonzero(signal, "music") and _nonzero(signal, "sfx")
            if not unmuted:
                if audible and not muted:
                    audible_core = same_core
                continue
            stage, matches = "restored_core", same_core == muted_action
            if matches and audible:
                return None
        elif purpose == "mute" or (purpose == "unmute" and muted_action is not None):
            if runtime.get("target") and not step.get("blocked_input"):
                if purpose == "mute":
                    muted = True
                else:
                    unmuted = True
                continue
        elif purpose == "muted_core" and muted:
            matches = audible_core is None or same_core == audible_core
            if matches and not step.get("blocked_input") and set(signal) == {"music", "sfx"} and max(signal.values()) < .001:
                muted_action = same_core
                continue
        else:
            continue

        # A later unrelated input must not hide measurements for the requested action.
        rank = (matches, not step.get("blocked_input"), set(signal) == {"music", "sfx"})
        if stage not in attempts or rank >= attempts[stage][0]:
            attempts[stage] = (rank, index, step)

    if unmuted:
        stage = "restored_core"
    elif muted_action is not None:
        stage = "unmute"
    elif muted:
        stage = "muted_core"
    else:
        stage = "mute"
    expected = AUDIO_STEPS[stage]
    issue = dict(stage=stage, expected=expected, next_action="replay")
    if stage not in attempts:
        return dict(issue, reason="missing_step", detail=f"路线缺少“{expected}”，补全操作后重放。")
    (matches, delivered, _), index, step = attempts[stage]
    action, runtime = step["action"], step.get("runtime") or {}
    signal = runtime.get("audio_peak", {})
    input_fields = ("key",) if action["action"] == "key" else (
        ("selector", "selector_index") if action.get("selector") else ("x", "y"))
    issue.update(step_index=index, label=action.get("label"), audio_peak=signal,
                 input={k: action[k] for k in ("action", *input_fields) if action.get(k) is not None})
    if not delivered or (stage in ("mute", "unmute") and not runtime.get("target")):
        return dict(issue, reason="input_unconfirmed", detail=f"未确认“{expected}”的输入到达目标，核对控件后重放。")
    if not matches:
        return dict(issue, reason="different_input", detail=f"“{expected}”与对照操作的输入不同，使用相同按键或触控目标重放。")
    if set(signal) != {"music", "sfx"}:
        return dict(issue, reason="missing_sample", detail=f"“{expected}”缺少完整的双路采样，检查音频探针接入后重放。")
    names = {"music": "背景音乐", "sfx": "事件音"}
    silent = stage == "muted_core"
    affected = [bus for bus in names if _nonzero(signal, bus) == silent]
    levels = "、".join(f"{names[bus]}峰值 {signal[bus]:g}" for bus in affected)
    message = "检查统一静音开关" if silent else "检查对应声道的恢复和核心动作的声音触发"
    return dict(issue, reason="unexpected_level", next_action="inspect_audio", affected=affected,
                detail=f"“{expected}”实测{levels}，{message}后重放。")


def confirmed_change(check):
    """Require an observed previous value, including an explicitly empty state slot."""
    known = check.get("previous") is not None or (
        check.get("source") == "state" and "previous" in check and check.get("previous_null") is True)
    return check.get("passed") and known and check.get("actual") is not None and check["previous"] != check["actual"]


def trial_issue(steps, main_check, page):
    def failed_step(step):
        if step.get("error") or step.get("blocked_input"):
            return True
        check = step.get("check", {})
        if step["action"]["purpose"] in {"core", "muted_core"}:
            return not confirmed_change(check)
        return bool(check) and not check["passed"]

    failed = next((s for s in steps if failed_step(s)), {})
    if failed or not page["ok"] or not confirmed_change(main_check):
        purpose = failed.get("action", {}).get("purpose")
        stage = "restored_core" if purpose == "core" else purpose or "muted_core"
        check = failed.get("check") or {}
        if (stage == "restored_core" and not failed.get("blocked_input") and not failed.get("error")
                and check.get("source") == "state" and check.get("previous") is not None
                and check["previous"] == check.get("actual")):
            value = repr(check["actual"])[:80]
            return dict(stage=stage, reason="input_unconfirmed", next_action="replay",
                        step_index=failed["index"], label=failed["action"]["label"],
                        detail=f"恢复后重复输入，{check['path']} 仍为 {value}，未确认玩法变化。"
                               "若动作已耗尽或到达边界，用 audio_check.rearm_steps 在静音时回位，"
                               "或用 core_step_index 选择可重复的动作，再判断音效。")
        return dict(stage=stage, reason="input_unconfirmed", next_action="replay",
                    label=failed.get("action", {}).get("label"),
                    detail="音频复测未确认核心动作或回位输入，检查 core_step_index 和 rearm_steps。" +
                           " ".join(page["errors"][:2]))
    return _audio_route_issue(steps)
