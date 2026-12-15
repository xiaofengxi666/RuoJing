"""Local maker observations from gameplay reports, never an acceptance verdict."""
import json

from .art_review import art_focus
from .decision_probe import measured_outcome
from .game_production import _checked_actions, _within, action_feedback
from .playtesting import MANUAL_AUDIO, PlayStep, expectation_holds, is_controlled_visual, scenario_key
from .quality_routes import _player_input


def route_key(scenario):
    if (not scenario or scenario.get("seed") is None or scenario.get("visual_setup")
            or scenario.get("standalone") or scenario.get("entry", "index.html") != "index.html"):
        return None
    return scenario_key({key: value for key, value in scenario.items() if key != "name"})


def _usable(report):
    return (report.get("ok") and not is_controlled_visual(report) and not report.get("standalone")
            and report.get("entry") == "index.html" and report.get("input_actions")
            and not any(report.get(key) for key in ("errors", "blocked_requests", "blocked_inputs", "nonfinite_state")))


def _frames(report, *indices):
    return [shot["file"] for shot in report.get("screenshots", [])
            if shot.get("step_index") in indices and not shot.get("sequence")]


def _hud_text(observation):
    text = " · ".join(" ".join(item["text"].split()) for item in observation.get("hud", [])
                      if item.get("visible") and item.get("text"))
    return text[:88]


def loss_transition(report):
    if not _usable(report):
        return None
    previous = report.get("initial") or {}
    for index, step in enumerate(report.get("steps", [])):
        current = step.get("observation") or {}
        if (measured_outcome(report, index - 1, "phase") == "playing"
                and measured_outcome(report, index, "phase") == "lost"):
            before, after = _hud_text(previous), _hud_text(current)
            if before and after and before != after:
                return dict(kind="loss_hud", step=index, frames=_frames(report, index - 1, index),
                            hud_before=before, hud_after=after,
                            advice="核对失败原因和判定瞬间的提示，别把下一回合的状态当作失败原因。给出一次可尝试的补救操作。")
        previous = current
    return None


def mobile_type_issue(report):
    if report.get("device") != "mobile":
        return None
    steps = sorted(enumerate(report["steps"]), key=lambda pair: pair[1]["action"].get("purpose") != "peak")
    for index, step in steps:
        observation = step.get("observation") or {}
        samples = observation.get("mobile_type") or {}
        for role, minimum in (("primary", 16), ("auxiliary", 14)):
            sample = samples.get(role)
            if sample and sample["px"] < minimum:
                return dict(kind="small_text", step=index, frames=_frames(report, index), role=role, **sample,
                            recommended_px=minimum, advice="手机关键文字建议 ≥16px，辅助标签 ≥14px。用分行和间距保留信息，复查最长数值与触区。")
    return None


def desktop_type_issue(report):
    """An advisory tied to an actual wide screenshot, never a pass/fail threshold."""
    if report.get("device") != "desktop":
        return None
    for shot in report.get("screenshots", []):
        text = shot.get("desktop_type", {}).get("primary")
        if text and text["px"] < 18:
            return dict(kind="small_text", step=shot["step_index"], frames=[shot["file"]], role="primary",
                        **text, recommended_px=18, viewport=[shot["width"], shot["height"]],
                        advice="宽屏原图的候选文字偏小。若它承载操作、局面或结果，试用约 18px 并拉开层级。"
                               "请按原图核对，次要文字可保留，勿整体放大界面。")
    return None


def _layout_issue(report):
    for index, step in enumerate(report["steps"]):
        observation = step.get("observation") or {}
        viewport = observation.get("viewport") or {}
        if not viewport.get("width") or not viewport.get("height"):
            continue
        for item in observation.get("hud", []):
            if item.get("visible") and (item.get("clipped") or not _within(item, viewport["width"], viewport["height"])):
                return dict(kind="hud_bounds", step=index, frames=_frames(report, index), viewport=viewport,
                            hud={key: item.get(key) for key in ("id", "x", "y", "width", "height", "clipped")},
                            advice="HUD 内容溢出或越过视口。先给长状态预留空间，再看同一步实机图，勿靠隐藏提示解决。")
        if observation.get("overflow"):
            return dict(kind="page_overflow", step=index, frames=_frames(report, index), viewport=viewport,
                        advice="页面宽于视口。核对横向滚动是否挤走状态或控件，先调整容器最小宽度。")
    return None


def _action_issues(report):
    delayed = None
    small = None
    for step in _checked_actions(report):
        action = step["action"]
        if action.get("purpose") != "core":
            continue
        index = step["index"]
        runtime = step.get("runtime") or {}
        target = runtime.get("target")
        if not small and action["action"] == "touch" and target and min(target["width"], target["height"]) < 44:
            small = dict(kind="small_touch", step=index, frames=_frames(report, index - 1, index),
                         width=target["width"], height=target["height"],
                         advice="实际触区小于 44×44 CSS 像素。扩大命中区域并检查相邻按钮，图标不必放大。")
        response = runtime.get("response_ms")
        if (response is not None and response > 250 and not action.get("hold") and action.get("duration_ms", 0) <= 200
                and step["check"].get("source") == "state" and (not delayed or response > delayed["response_ms"])):
            delayed = dict(kind="late_state", step=index, response_ms=response, path=step["check"]["path"],
                           frames=_frames(report, index - 1, index),
                           advice="这是输入到断言字段变化的时间，不是显示延迟。若结算有意延后，先在按下时给出确认，别改判定节奏。")
    return small, delayed


def _action_issue(report):
    small, delayed = _action_issues(report)
    return small or delayed


def _snapshot(state):
    full = json.dumps(state, sort_keys=True)
    if not any(type(state.get(key)) in (int, str, list, dict) for key in ("board", "tiles", "bits", "grid", "mask")):
        return full, None
    board = {key: value for key, value in state.items()
             if key not in ("moves", "touches", "turn", "steps") or type(value) is not int}
    return full, json.dumps(board, sort_keys=True)


def _cycle(values):
    if None in values or len(set(values)) < 2:
        return None
    size = len(values) - 1
    return next((period for period in range(2, size // 2 + 1)
                 if size % period == 0 and values[period:] == values[:-period]), None)


def _rhythm_issue(report):
    """Look for contiguous play, not time spent on menus, deliberate waits or resets."""
    advice = {
        "unchanged_inputs": "连续输入未改变已观测玩法状态。核对是否点空、冷却或缺少可见回应；先解释无效原因，别靠加特效掩盖。",
        "state_loop": "多次回到同一观测状态。核对回退是否有意，给出可离开循环的线索或新选择。",
        "repeated_inputs": "相同操作反复出现，状态仍在变。核对是否只有机械累加；适合时合并重复点击或改变下一次取舍。",
    }
    previous = (report.get("initial") or {}).get("state")
    inputs, states = [], []
    candidates = []
    for index, row in enumerate(report["steps"]):
        before, previous = previous, (row.get("observation") or {}).get("state")
        action = row.get("action") or {}
        if (action.get("action") not in {"key", "click", "touch"} or action.get("purpose") in MANUAL_AUDIO
                or row.get("blocked_input") or (action.get("expect") or {}).get("area") in {"start", "restart", "ending"}
                or not all(isinstance(state, dict) and state.get("phase") == "playing" and len(state) > 1
                           for state in (before, previous))
                or any(before.get(key) != previous.get(key) for key in ("level", "panel", "wave", "stage", "round", "mapId"))):
            inputs, states = [], []
            continue
        if not states:
            states.append(_snapshot(before))
        states.append(_snapshot(previous))
        inputs.append(_player_input(PlayStep.model_validate(action)))
        for size in range(3, len(inputs) + 1):
            segment = inputs[-size:]
            snapshots, boards = zip(*states[-size - 1:], strict=True)
            detail = {}
            if len(set(snapshots)) == 1:
                kind, period = "unchanged_inputs", None
            else:
                period = next((length for length in range(1, 5) if size >= max(4, length * 2)
                               and size % length == 0 and segment[length:] == segment[:-length]), None)
                cycle = _cycle(snapshots)
                if cycle or (board_cycle := _cycle(boards)):
                    kind = "state_loop"
                    detail.update(cycle=cycle or board_cycle, scope="state" if cycle else "board")
                elif period and size >= period * 3:
                    kind = "repeated_inputs"
                else:
                    continue
            candidates.append(dict(kind=kind, step=index - size + 1, end_step=index, actions=size, input_period=period, **detail))
    chosen = []
    for issue in sorted(candidates, key=lambda item: (list(advice).index(item["kind"]), -item["actions"])):
        if any(earlier["kind"] == issue["kind"] or earlier["step"] <= issue["end_step"] and issue["step"] <= earlier["end_step"]
               for earlier in chosen):
            continue
        issue["frames"] = _frames(report, issue["step"] - 1, issue["step"], issue["end_step"])
        chosen.append(issue)
    if chosen:
        primary = chosen[0]
        note = ("忽略操作计数后棋盘反复还原，不能据此认定回合没有代价。核对退出循环的线索。"
                if primary.get("scope") == "board" else advice[primary["kind"]])
        primary["advice"] = note + "不是玩家趣味评分。"
        if len(chosen) > 1:
            primary["other_segments"] = chosen[1:]
        return primary


def design_observations(report):
    card = report.get("polish") or {}
    rhythm, focus = card.get("rhythm"), card.get("focus") or {}
    delayed = focus if focus.get("kind") == "late_state" else None
    if _usable(report):
        rhythm = rhythm or _rhythm_issue(report)
        delayed = delayed or _action_issues(report)[1]
    return rhythm, delayed


def _hud_shift(baseline, candidate):
    def visible(step):
        return {item["id"]: item for item in step["observation"].get("hud", [])
                if item.get("visible") and item.get("id")}

    for index, (previous, current) in enumerate(zip(baseline["steps"], candidate["steps"], strict=True)):
        earlier = visible(previous)
        later = visible(current)
        if earlier and not later:
            return dict(kind="hud_missing", step=index, baseline_frames=_frames(baseline, index), frames=_frames(candidate, index),
                        advice="本步不再观测到具名可见 HUD。检查是改名、隐藏还是移出视口，不能据此认定布局改善。")
        for identity, item in later.items():
            old = earlier.get(identity)
            if old and (abs(old["y"] - item["y"]) >= 12 or abs(old["height"] - item["height"]) >= 12):
                return dict(kind="hud_shift", step=index, hud=identity[:60],
                            y=[old["y"], item["y"]], height=[old["height"], item["height"]],
                            baseline_frames=_frames(baseline, index), frames=_frames(candidate, index),
                            advice="同一步 HUD 纵向位置或高度变化至少 12 CSS 像素。对照原帧检查意外换行或遮挡；设计性改版不算缺陷。")
    return None


def compare_trace(baseline, candidate):
    scenario = candidate["scenario"]
    key = route_key(scenario)
    environment = candidate.get("capture_environment") or {}
    if (not key or key != route_key(baseline.get("scenario")) or not _usable(baseline) or not _usable(candidate)
            or environment != baseline.get("capture_environment") or environment.get("seed") != scenario["seed"]
            or not environment.get("width") or not environment.get("height")
            or baseline["device"] != candidate["device"] or candidate["device"] != scenario["device"]
            or any(len(report["steps"]) != len(scenario["steps"]) for report in (baseline, candidate))):
        return dict(status="unverified", reason="缺少同设备、同种子、同路线的完整操作证据。")
    paths = {"phase"}
    required = set()
    for index, step in enumerate(scenario["steps"]):
        check = step.get("expect")
        if check and check.get("source", "state") == "state":
            path = check.get("path", "phase")
            paths.add(path)
            required.add((index, path))
    samples = 0
    other_change = None
    ordered = sorted(paths)
    for index in range(-1, len(scenario["steps"])):
        for path in ordered:
            previous = measured_outcome(baseline, index, path)
            current = measured_outcome(candidate, index, path)
            if previous is None and current is None and path != "phase" and (index, path) not in required:
                continue
            if previous is None or current is None:
                return dict(status="unverified", step=index, field=path, reason="缺少可比的标量状态，不能确认玩法保持。")
            if not expectation_holds("equals", previous, current, None):
                return dict(status="changed", step=index, field=path, values=[previous, current],
                            baseline_frames=_frames(baseline, index), frames=_frames(candidate, index),
                            advice="首处观测差异。若只想改表现，先核对初态、规则和时序，不能仅凭新版画面择优。")
            samples += 1
        if not other_change:
            observations = [report["initial"] if index == -1 else report["steps"][index]["observation"]
                            for report in (baseline, candidate)]
            before, after = (item["state"] for item in observations)
            for field in sorted((before.keys() & after.keys()) - paths):
                old, new = before[field], after[field]
                if (type(old) in (bool, int) and type(new) in (bool, int)
                        and not expectation_holds("equals", old, new, None)):
                    other_change = dict(status="review", step=index, field=field[:80], values=[old, new],
                                        reason="阶段和断言字段相符，但另有整数或布尔状态变化。核对规则、计时与动画波动，不能据此判优。")
                    break
    if other_change:
        return other_change
    return dict(status="matched", samples=samples, fields=ordered[:8], field_count=len(paths))


def _action_pair(baseline, candidate):
    previous = {step["index"]: step for step in _checked_actions(baseline)}
    issue = _action_issue(baseline) or _action_issue(candidate) or {}
    priority = issue.get("step", (candidate.get("burst") or {}).get("step_index"))
    for step in sorted(_checked_actions(candidate), key=lambda item: item["index"] != priority):
        index = step["index"]
        if step["action"].get("purpose") != "core" or index not in previous:
            continue
        measurements = {}
        runtimes = [item.get("runtime") or {} for item in (previous[index], step)]
        if all(item.get("response_ms") is not None for item in runtimes):
            measurements["response_ms"] = [item["response_ms"] for item in runtimes]
        if step["action"]["action"] == "touch" and all(item.get("target") for item in runtimes):
            measurements["touch_min_px"] = [min(item["target"]["width"], item["target"]["height"]) for item in runtimes]
        bursts = [report.get("burst") or {} for report in (baseline, candidate)]
        if all(item.get("step_index") == index and item.get("changed_pixel_fraction") is not None for item in bursts):
            measurements["changed_pixel_fraction"] = [item["changed_pixel_fraction"] for item in bursts]
        if measurements:
            return dict(step=index, **measurements)
    return None


def polish_card(report, baseline=None):
    if not _usable(report):
        return None
    card = {}
    focus = _layout_issue(report)
    if baseline is not None:
        comparison = compare_trace(baseline, report)
        comparison.update(baseline_id=baseline["id"], baseline_revision=baseline["revision"])
        card["comparison"] = comparison
        if comparison["status"] in ("matched", "review"):
            focus = focus or _hud_shift(baseline, report)
            if pair := _action_pair(baseline, report):
                comparison["action_before_after"] = pair
        else:
            return card
    if focus := (focus or _action_issue(report) or mobile_type_issue(report)
                 or loss_transition(report) or desktop_type_issue(report)):
        card["focus"] = focus
    if rhythm := _rhythm_issue(report):
        card["rhythm"] = rhythm
    if burst := action_feedback(report):
        capture = report["burst"]
        if capture.get("before") and capture.get("sequence"):
            burst["frames"] = [capture["before"]["file"], *[item["file"] for item in capture["sequence"]]]
        if focus:
            burst.pop("advice")
        card["burst"] = burst
    return card or None


def route_focus(reports):
    best = None
    for name, row in reports.items():
        card = row.get("polish") or {}
        status = card.get("comparison", {}).get("status")
        if status == "changed":
            return name, card
        if card.get("focus") or status == "review":
            if not best or not best[1].get("focus"):
                best = name, card
        elif (card.get("rhythm") or card.get("burst")) and not best:
            best = name, card
    return best


def visual_focus(review):
    guidance = {
        "coherence": "从同帧选一个风格锚点，核对透视、轮廓粗细和主光方向；只改最不协调的素材或材质。",
        "readability": "在密集帧先辨认主角、目标和危险，降低装饰对比度，保留危险的形状线索。",
        "feedback": "对照操作前、动作和结果帧，在作用点区分成功与失败，不要仅增加全屏特效。",
        "layout": "在标记区域给最长提示预留空间，保持主要触区不随数值跳动。",
        "assets": "优先修正主体缺图、裁边或占位；统一素材比例和锚点后重看同一镜头。",
    }
    rubric = review.get("production_rubric") or {}
    for score in (0, 1):
        for aspect, advice in guidance.items():
            item = rubric.get(aspect) or {}
            if item.get("score") == score and item.get("frame"):
                return dict(aspect=aspect, frame=item["frame"], score=score, advice=advice)
    style = review.get("style_check") or {}
    if style.get("concerns"):
        layer = style["concerns"][0]
        return dict(aspect="coherence", layer=layer, frame=style["layers"][layer]["frame"], advice=guidance["coherence"])
    return art_focus(review)
