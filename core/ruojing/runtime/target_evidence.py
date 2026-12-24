"""Match verified browser reports to the requested behavior, without driving the game."""
import re

from ..playtest_evidence import LATE_MS
from ..playtesting import DEVICE_INPUTS, is_controlled_visual
from ..production_audio import confirmed_change

_END = {"won", "win", "victory", "clear", "cleared", "lost", "lose", "dead", "over", "gameover",
        "game_over", "ending", "ended", "end", "done", "result", "results", "结算", "胜利", "失败"}
_WON = {"won", "win", "victory", "clear", "cleared", "胜利"}
_MENU = {"menu", "title", "home", "intro", "start", "ready", "首页"}
_NON_PLAYING = _END | _MENU | {"paused", "pause", "settings", "options", "loading", "help", "credits"}
_NEED = {
    "button": "改字后按钮的点击或触控、结果变化与实拍",
    "button_width": "按钮最小宽度符合要求的实拍与计算样式",
    "restart": "取得进度后真实重开，核对新局状态和重置值的 expect.area=restart 断言与截图",
    "undo": "已有进度后再操作一次并撤回的状态断言和实拍，需保留上一步进度",
    "landing_jump": "同种子定时起跳、落地时收到第二次输入的状态及再次离地的断言与实拍",
    "coop": "两位玩家分别操作、共同进展、通关、重开后的断言与实拍",
    "gameplay": "原有操作与游戏进展的实测断言",
    "victory_animation": "胜利时的 ending 断言与对应的 burst 动画连拍",
}


def _state(frame):
    value = (frame or {}).get("state")
    return value if isinstance(value, dict) else {}


def _phase(state):
    return str(state.get("phase") or state.get("status") or state.get("screen") or "").casefold()


def _observations(report):
    return {-1: report.get("initial") or {},
            **{s["index"]: s.get("observation") or {} for s in report.get("steps", ())}}


def _inputs(report):
    """Use the recorded action and its result, never a label or an earlier unrelated input."""
    inputs = DEVICE_INPUTS[report["device"]].intersection(report.get("input_actions", ()))
    for step in report.get("steps", ()):
        if (step["action"]["action"] in inputs and not step.get("blocked_input")
                and not step.get("error") and step.get("observation")):
            yield step


def _changed(step):
    check = step.get("check") or {}
    return (check.get("source") in {"state", "text", "event"}
            and check.get("operator") not in {None, "unchanged"} and confirmed_change(check))


def _captured(report, step):
    """A passive follow-up can photograph the result before another input."""
    shots = {shot.get("step_index") for shot in report["screenshots"]}
    index = step["index"]
    if index in shots:
        return True
    for later in report["steps"][index + 1:]:
        if later["action"]["action"] not in {"inspect", "wait"}:
            break
        if later["index"] in shots and _state(later.get("observation")) == _state(step["observation"]):
            return True
    return False


def _visible(report, plan):
    if not (label := plan.get("label")):
        return True
    frames = _observations(report)
    for shot in report["screenshots"]:
        frame = frames.get(shot.get("step_index"), {})
        if plan.get("button"):
            if any(c.get("interactable") and c.get("text", "").strip() == label for c in frame.get("controls", ())):
                return True
        elif label in frame.get("text", ""):
            return True
    return False


def _button_width(report, plan):
    frames = _observations(report)
    for shot in report["screenshots"]:
        buttons = [c for c in frames.get(shot.get("step_index"), {}).get("controls", ())
                   if c.get("visible") and c.get("tag") == "button"]
        if buttons and all(c.get("min_width") == f"{plan['min_width_px']}px" for c in buttons):
            return True
    return False


def _button(report, plan):
    frames = _observations(report)
    for step in _inputs(report):
        if not _changed(step) or not (point := step.get("input_point")) or not _captured(report, step):
            continue
        before = frames.get(step["index"] - 1, {})
        for c in before.get("controls", ()):
            if (c.get("interactable") and c.get("text", "").strip() == plan["label"]
                    and c["x"] <= point[0] < c["x"] + c["width"] and c["y"] <= point[1] < c["y"] + c["height"]):
                if plan.get("old_label", "").casefold() in {"开始", "开始游戏", "start", "play"}:
                    phase = _phase(_state(step["observation"]))
                    if not phase or phase in _NON_PLAYING:
                        continue
                return True
    return False


def _restart(report, plan, *, after=-1):
    frames = _observations(report)
    initial = _state(frames[-1])
    victory = "victory_animation" in plan.get("goals", ()) or "victory_animation" in plan.get("preserve", ())
    result = ("unverified", "缺少" + ("胜利后" if victory else "") + _NEED["restart"])
    for step in _inputs(report):
        index, check = step["index"], step.get("check") or {}
        if index <= after or check.get("area") != "restart" or not _changed(step):
            continue
        before, new = _state(frames.get(index - 1)), _state(step["observation"])
        phase = _phase(before)
        if phase in _MENU or _phase(new) in _NON_PLAYING or not index:
            continue
        if victory and phase not in _WON:
            continue
        if plan.get("from_ending") and (phase not in _END or not _phase(new)):
            continue
        # The first observed play step may already include a move. Only fill
        # gaps in initial values, never replace an explicit starting counter.
        start = next((_state(frames.get(i)) for i in range(index) if _phase(_state(frames.get(i))) == _phase(new)), {})
        initial_values = {**start, **initial}
        if plan.get("reset_moves"):
            if not before.get("moves"):
                continue
            initial_values["moves"] = 0
        # Score can persist across rounds. Only require it to reset when the
        # route explicitly asserts that field as its restart condition.
        fields = ["moves", "steps", "turns"]
        if check.get("path") == "score":
            fields.append("score")
        counters = {k: initial_values[k] for k in fields
                    if type(initial_values.get(k)) in (int, float) and type(before.get(k)) in (int, float)
                    and before[k] != initial_values[k]}
        # In mid-game, changing a coordinate back to its starting value is
        # ordinary movement. A restart must also reset observed progress.
        if phase not in _END and not (check["source"] == "state" and check["path"] in counters):
            continue
        for key, expected in counters.items():
            if type(new.get(key)) in (int, float) and new[key] != expected:
                return "P0", f"第 {index} 步重开后 {key} 未重置，实际 {new[key]}，预期 {expected}"
        if not _captured(report, step) or any(type(new.get(k)) not in (int, float) for k in counters):
            continue
        result = ("passed", "")
    return result


_UNDO_FIELDS = {
    "count": ("count", "counter", "checkedCount"),
    "score": ("score", "points"),
    "moves": ("moves", "steps", "turns"),
    "board": ("board", "grid", "cells", "tiles"),
    "position": ("position", "pos", "playerPosition"),
    "item": ("item", "currentItem", "itemId", "card", "currentCard", "caption", "stamp", "stampId"),
}
_UNDO_LOCKS = {"repeat": "连续第二次", "ending": "结算后", "restart": "重开后"}


def _undo_control(step, frame, plan):
    """Resolve the recorded input, never the maker's step label or assertion name."""
    action = step["action"]
    if action["action"] == "key":
        if plan.get("undo_button") and not plan.get("undo_key"):
            return None
        key = action.get("key", "")
        return key if key == plan.get("undo_key", "KeyZ") else None
    if plan.get("undo_key") and action["action"] == "click":
        return None
    selector, point = action.get("selector"), step.get("input_point")
    for control in frame.get("controls", ()):
        identity = control.get("id") or ""
        if plan.get("undo_button") and identity != plan["undo_button"]:
            continue
        if not (re.fullmatch(r"(?:btn[-_]?)?undo(?:[-_]?(?:btn|button|move))?", identity, re.I)
                or re.search(r"撤回|撤销|悔棋|\bundo\b", control.get("text", ""), re.I)):
            continue
        if not control.get("interactable"):
            continue
        if point:
            if not (control["x"] <= point[0] < control["x"] + control["width"]
                    and control["y"] <= point[1] < control["y"] + control["height"]):
                continue
        elif not identity or selector != "#" + identity:
            continue
        return identity or selector


def _undo_difference(expected, actual, fields, index):
    missing = None
    for key in sorted(fields):
        if key not in expected or key not in actual:
            missing = missing or key
            continue
        if expected[key] != actual[key] or type(expected[key]) is not type(actual[key]):
            return "P0", (f"第 {index} 步撤回后 {key} 不符，实际 {str(actual[key])[:80]}，"
                          f"预期 {str(expected[key])[:80]}")
    if missing:
        return "unverified", f"第 {index} 步撤回缺少 {missing} 观测"


def _undo(report, plan):
    """Check a decision and its inverse within one route, including requested lockouts."""
    frames = _observations(report)
    inputs = {s["index"] for s in _inputs(report)}
    requested = set(plan.get("undo_guards", ()))
    verified = set()
    progress = False
    decision = applied = None
    guard = None
    missing = "缺少" + _NEED["undo"]
    for step in report["steps"]:
        i = step["index"]
        frame = frames.get(i - 1, {})
        before, after = _state(frame), _state(frames[i])
        action = step["action"]["action"]
        check = step.get("check") or {}
        if step.get("error") or step.get("reloaded"):
            return "unverified", "撤回路线中断，需在同一局内验证"
        if action in {"inspect", "wait"}:
            continue
        if i not in inputs:
            decision = guard = None
            continue
        control = _undo_control(step, frame, plan)
        path = check.get("path")
        observed = (check.get("source") == "state" and check.get("passed") and path in before and path in after
                    and check.get("actual") == after[path] and check.get("previous") == before[path])
        changed = (observed and path not in {"phase", "status", "screen", "canUndo"} and _changed(step)
                   and check.get("area") in {"progress", "controls"})
        if control:
            if guard in requested and applied and control == applied[0]:
                fields = applied[1] | {"phase"} if "phase" in before else applied[1]
                if issue := _undo_difference(before, after, fields, i):
                    return issue
                if observed and path in fields and before[path] == after[path]:
                    verified.add(guard)
            elif decision and decision[1] == before:
                original, _, field, prior = decision
                fields = {field} | ({"phase"} if "phase" in original else set())
                for name, aliases in _UNDO_FIELDS.items():
                    present = set(aliases).intersection(original)
                    if name == "position" and "position" in plan.get("undo_fields", ()) and not present:
                        present = {"x", "y"}
                    if name in plan.get("undo_fields", ()) and not present:
                        fields.add(name)
                    fields.update(present)
                if issue := _undo_difference(original, after, fields, i):
                    return issue
                if prior and changed and path in fields and _captured(report, step):
                    applied = control, fields
                    guard = "repeat"
                elif not prior:
                    missing = "只验证了第一步撤回，请先取得进度，再做一次操作并撤回，排除整局重置"
                progress = prior
            decision = None
        else:
            decision = guard = None
            if check.get("area") in {"start", "restart"} or _phase(after) in _NON_PLAYING or after.get("canUndo") is False:
                progress = False
            if _phase(after) in _END and check.get("area") == "ending" and observed:
                guard = "ending"
            elif check.get("area") == "restart" and observed and _changed(step) and _phase(after) not in _NON_PLAYING:
                guard, progress = "restart", False
            elif (changed and after.get("canUndo") is not False
                  and _phase(before) not in _NON_PLAYING and _phase(after) not in _NON_PLAYING):
                decision = before, after, path, progress
                progress = True

        # A disabled or hidden mobile control is evidence of unavailability, not a dispatched tap.
        if (report["device"] == "mobile" and applied and guard in requested and after.get("canUndo") is False
                and _captured(report, step) and any(c.get("id") == applied[0] and not c.get("interactable")
                and (c.get("enabled") is False or c.get("visible") is False)
                for c in frames[i].get("controls", ()))):
            verified.add(guard)
    if not applied:
        return "unverified", missing
    if requested - verified:
        labels = "、".join(label for name, label in _UNDO_LOCKS.items() if name in requested - verified)
        return "unverified", f"缺少{labels}撤回无效的状态断言或手机禁用实拍"
    return "passed", ""


def _grounded(state):
    for key in ("grounded", "onGround", "isGrounded", "on_ground"):
        if isinstance(state.get(key), bool):
            return state[key]
    phase = _phase(state)
    if phase in {"ground", "standing", "landed", "grounded"}:
        return True
    if phase in {"air", "airborne", "jump", "jumping"}:
        return False


def _landing_jump(report, plan):
    capture = report.get("capture_trial") or {}
    if report["scenario"].get("seed") is None or not capture.get("aligned"):
        return False
    times = {t["step"]: t for t in report.get("input_timing", ())}
    images = {t["step"]: t for t in capture.get("input_timing", ())}
    first = None
    for step in _inputs(report):
        index = step["index"]
        timed = times.get(index, {})
        before = step.get("input_state")
        if (not isinstance(before, dict) or not _changed(step) or _grounded(before) is not True
                or _grounded(_state(step["observation"])) is not False
                or step["action"].get("at_ms") is None
                or any("actual_ms" not in t or t.get("target_ms") != step["action"]["at_ms"]
                       or not 0 <= t.get("late_ms", LATE_MS) < LATE_MS for t in (timed, images.get(index, {})))):
            continue
        if first is None:
            first = timed["actual_ms"]
            continue
        frame = before.get("frame")
        landed = before.get("lastLandingFrame", before.get("landedFrame"))
        if (timed["actual_ms"] > first and _captured(report, step) and (before.get("justLanded") is True
                or _phase(before) == "landed" or type(frame) is int and type(landed) is int and frame == landed >= 0)):
            return True
    return False


def _coop(report, plan):
    players = {}
    progress = ending = None
    for step in _inputs(report):
        if not _changed(step):
            continue
        check = step["check"]
        path = check.get("path", "")
        participant = re.match(r"^(?i:p(?:layer)?_?([12])|players\.([01]))(?:[._]|$|[A-Z])", path)
        if participant and check["source"] == "state":
            player = int(participant[1]) if participant[1] else int(participant[2]) + 1
            action = step["action"]
            players[player] = (action["action"], action.get("key") if action["action"] == "key"
                               else tuple(step.get("input_point") or ()))
        elif len(set(players.values())) == 2 and check["area"] == "progress":
            progress = step["index"]
        elif (progress is not None and check["area"] == "ending"
              and _phase(_state(step["observation"])) in _WON):
            ending = step["index"]
    if ending is None:
        return "unverified", "缺少" + _NEED["coop"]
    return _restart(report, dict(from_ending=True), after=ending)


def _victory(report, plan):
    burst = report.get("burst") or {}
    sequence = next((s["sequence"] for s in report["screenshots"]
                     if s.get("step_index") == burst.get("step_index") and s.get("sequence")), ())
    if len(sequence) != 4 or len({f.get("sha256") for f in sequence}) < 2:
        return False
    return any(step["index"] == burst.get("step_index") and _changed(step)
               and step["check"]["area"] == "ending" and _phase(_state(step["observation"])) in _WON
               for step in _inputs(report))


def _gameplay(report, plan):
    return {"controls", "progress"} <= {s["check"]["area"] for s in _inputs(report) if _changed(s)}


def _performance(report, plan):
    """A browser viewport never attests to a particular class of hardware."""
    peak = next((s["index"] for s in report.get("steps", ()) if s["action"].get("purpose") == "peak"), None)
    phase = _phase(_state(_observations(report).get(peak)))
    if (peak is None or phase in _MENU | _END | {"paused", "pause"}
            or not any(s["index"] <= peak and _changed(s) and s["check"]["area"] in {"controls", "progress"}
                       for s in _inputs(report))):
        return "unverified", "缺少局内实际操作及 purpose=peak 压力采样"
    trial = report.get("performance_trial") or {}
    sample = report.get("performance") or {}
    if trial:
        if not trial.get("ok") or trial.get("source_step") != peak:
            return "unverified", "局内压力步骤的复测未完成"
        sample = trial.get("performance") or {}
    elif sample.get("source_step") != peak:
        return "unverified", "缺少与局内压力步骤对应的独立采样"
    frames = sample.get("frames") or {}
    count = frames.get("sample_count", 0)
    p95 = frames.get("p95_frame_ms")
    if (not sample.get("available") or not frames.get("sufficient_sample") or count < 60
            or p95 is None or sample.get("max_long_task_ms") is None):
        return "unverified", f"性能采样不足（{count} 帧），需至少 60 帧及长任务数据"
    detail = f"{count} 帧，P95 帧时间 {p95}ms，最长任务 {sample['max_long_task_ms']}ms"
    if plan.get("physical_device"):
        return "unverified", detail + "，模拟视口无法证明目标真机性能"
    if not (fps := plan.get("fps")):
        return "unverified", detail + "，尚未约定帧率目标"
    # Chromium RAF timestamps are quantized. 16.7 ms is a nominal 60 Hz frame.
    if round(p95, 1) > round(1000 / fps, 1) or sample["max_long_task_ms"] >= 200:
        return "P0", detail + f"，未达到 {fps:g} FPS 的帧时间要求"
    return "passed", detail


_MATCH = dict(button=_button, button_width=_button_width, landing_jump=_landing_jump,
              victory_animation=_victory, gameplay=_gameplay)
_MEASURE = dict(restart=_restart, performance=_performance, coop=_coop, undo=_undo)


def target_report(plan, device, reports, *, findings=None):
    """Each requirement needs a coherent route. Separate requirements may use separate routes."""
    rows = [r for r in reversed(reports) if r["device"] == device and r["ok"] and r["screenshots"]
            and r.get("entry") == "index.html" and not r.get("standalone") and not r.get("evidence_scope")
            and not is_controlled_visual(r)]
    if device == "mobile" and plan.get("max_width"):
        rows = [r for r in rows if 0 < (r.get("initial") or {}).get("viewport", {}).get("width", 0) <= plan["max_width"]]
    needs = list(dict.fromkeys([*plan.get("goals", ()), *plan.get("preserve", ())]))
    if plan.get("area") == "restart" and "restart" not in needs:
        needs.append("restart")
    errors, undo_errors = [], []
    target = None
    if plan["scope"] == "edit" or plan.get("label"):
        target = next((r for r in rows if _visible(r, plan)), None)
        if not target:
            errors.append(("unverified", "缺少显示目标文字的实拍" if plan.get("label") else "缺少本轮界面截图", ""))
    if plan["scope"] == "prototype" or (plan["scope"] != "edit" and not (set(plan.get("goals", ())) - {"undo"})
                                        and not plan.get("area")):
        target = next((r for r in rows if any(_changed(s) for s in _inputs(r))), None)
        if not target:
            errors.append(("unverified", "缺少真实输入后可观察到状态变化的 expect 断言与截图", ""))
    for need in needs:
        if need in _MEASURE:
            issues = undo_errors if need == "undo" else errors
            samples = [(*_MEASURE[need](r, plan), r) for r in rows]
            failed = [(level, detail, r["id"]) for level, detail, r in samples if level == "P0"]
            passed = next((r for level, _, r in samples if level == "passed"), None)
            if failed:
                issues.extend(failed)
            elif not passed:
                missing = "缺少性能采样" if need == "performance" else "缺少" + _NEED[need]
                level, detail, row = samples[0] if samples else ("unverified", missing, {})
                issues.append((level, detail, row.get("id", "")))
            target = target or passed
            continue
        match = next((r for r in rows if _MATCH[need](r, plan) and (need != "button" or _visible(r, plan))), None)
        if not match:
            errors.append(("unverified", "缺少" + _NEED[need], ""))
        elif not target or need in {"button", "victory_animation"}:
            target = match
    if findings is not None:
        # Suppress a redundant missing-evidence message only for the failed criterion on this device.
        failed_routes = {r["id"] for r in reports if not r["ok"] and r["device"] == device}
        for area, issues in (("target", errors), ("undo", undo_errors)):
            reported = any(f["area"] == area and failed_routes.intersection(f["evidence"]) for f in findings.items.values())
            for level, detail, evidence in issues:
                if not reported or level != "unverified":
                    findings.add(area, level, f"{device} {detail}", evidence)
    return None if errors or undo_errors else target


def assess_targets(plan, reports, findings):
    """Checkpoints and submission require independent review of the same target on each device."""
    from .review_findings import independent_review

    targets, missing_reviews = [], []
    for device in plan["devices"]:
        target = target_report(plan, device, reports, findings=findings)
        targets.append(target)
        if target and independent_review(target):
            continue
        if target and plan.get("review"):
            missing_reviews.append(device)
        if plan.get("require_visual"):
            detail = "缺少独立视觉评审" if target else "缺少可供独立视觉评审的目标实拍"
            findings.add("visual", "unverified", f"{device} {detail}", target["id"] if target else "")
    return targets, missing_reviews
