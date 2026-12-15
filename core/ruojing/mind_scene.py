"""Scene planning and measured playback hints, never visual scores."""
import math

# Keep this independent of the game's genre, style, and choice of renderer.
STAGING = ("先扣掉小屏界面占位，等比摆主体、目标和路径。缩小看轮廓，能认出谁在行动、作用在哪吗？"
           "有纵深时用大小和明暗分主次。先调位置和尺度，再补细节。")
HANDOFF = ("离散操作先记住本次目标，行动后反馈落到它身上再切换，防止连按跳步。"
           "若有接替，同一对象带着自身标记移动。")


def _clean(report):
    return (report.get("ok") and not report.get("errors") and not report.get("blocked_inputs")
            and not report.get("blocked_requests") and not report.get("visual_setup")
            and len(report.get("steps", ())) == len(report.get("scenario", {}).get("steps", ())))


def _number(value):
    return type(value) in (int, float) and -10_000_000 < value < 10_000_000 and math.isfinite(value)


def scene_crop(report):
    """Flag the same wide layer on two consecutive phone inputs, only where the asset was confirmed."""
    if not _clean(report) or report.get("device") != "mobile":
        return None
    actions = report.get("scenario", {}).get("steps", ())
    if any(s.get("at_ms") is not None for s in actions):
        return None
    seen = {}
    for frame in report.get("screenshots", ()):
        index, width, height = (frame.get(k) for k in ("step_index", "width", "height"))
        if (frame.get("sequence") or type(index) is not int or not 0 <= index < len(actions)
                or not all(type(v) is int and v > 0 for v in (width, height))
                or actions[index].get("action") not in {"key", "touch", "click"}
                or report["steps"][index].get("reloaded")):
            continue
        runtime = frame.get("runtime") or {}
        if not isinstance(runtime, dict) or not isinstance(runtime.get("wide_layers"), list):
            continue
        assets = runtime.get("assets")
        if not isinstance(assets, list):
            continue
        for layer in runtime["wide_layers"][:4]:
            if not isinstance(layer, dict):
                continue
            path, kind, rect = (layer.get(k) for k in ("path", "kind", "rect"))
            if (not isinstance(path, str) or not path or path not in assets
                    or kind not in ("img", "canvas") or not isinstance(rect, list) or len(rect) != 4
                    or not all(type(n) is int and _number(n) for n in rect)):
                continue
            left, top, right, bottom = rect
            if (left > -width / 4 or right < width * 1.25 or right - left < 2 * width
                    or min(bottom, height) - max(top, 0) < height / 3):
                continue
            identity = (path, kind, width, height, *rect)
            if seen.get(identity) == index - 1:
                return dict(steps=[index - 1, index], layer=kind, width=right - left, viewport=width,
                            width_percent=round(100 * width / (right - left), 1),
                            guide="两次操作后手机只能显示这层图像的中间部分。对照实拍核对主体两侧和互动目标。"
                                  "若关键轮廓被截断，可将主体与铺满画面的背景分开布局。全景留白或有意特写可保留。")
            seen[identity] = index
    return None


def canvas_scale(report):
    """Look for repeatable unequal scaling on a large visible, fill-fitted canvas."""
    if not _clean(report):
        return None
    seen = {}
    actions = report.get("scenario", {}).get("steps", ())
    for i, (step, action) in enumerate(zip(report.get("steps", ()), actions)):
        if action.get("action") not in {"key", "click", "touch"} or step.get("reloaded"):
            seen.clear()
            continue
        obs = step.get("observation") or {}
        viewport = obs.get("viewport") or {}
        vw, vh = viewport.get("width"), viewport.get("height")
        if not all(_number(v) and v > 0 for v in (vw, vh)):
            continue
        for box in obs.get("canvas_rects", ()):
            if not isinstance(box, dict):
                continue
            bitmap = box.get("bitmap")
            if not isinstance(bitmap, list) or len(bitmap) != 2:
                continue
            x, y, w, h = (box.get(k) for k in ("x", "y", "width", "height"))
            if (not all(type(v) is int and 0 < v < 10_000_000 for v in bitmap)
                    or not all(_number(v) and v >= 1 for v in (w, h)) or not all(map(_number, (x, y)))):
                continue
            coverage = max(0, min(vw, x+w) - max(0, x)) * max(0, min(vh, y+h) - max(0, y))
            if coverage < vw * vh * .5:
                continue
            sx, sy = w / bitmap[0], h / bitmap[1]
            if min(sx, sy) >= .88 * max(sx, sy):
                continue
            size = (*bitmap, round(w), round(h))
            if seen.get(size) == i-1:
                return dict(steps=[i-1, i], bitmap=bitmap, display=list(size[2:]),
                            x_to_y=round(sx/sy, 3),
                            guide="主画布横纵缩放不等。结合绘图变换和实拍核对主体轮廓、圆形和远近尺度。"
                                  "若已补偿或为有意造型则保留，否则等比绘制并按可用区域重排。")
            seen[size] = i
    return None


def _labels(step):
    data = (step.get("runtime") or {}).get("scene_labels")
    if not isinstance(data, dict):
        return None
    values, points = data.get("values"), data.get("centres")
    if (not isinstance(values, list) or len(values) != 2 or not all(_number(v) and v >= 0 for v in values)
            or not isinstance(points, list) or len(points) != 2
            or not all(isinstance(p, list) and len(p) == 2 and all(type(k) is int and 0 <= k <= 100 for k in p)
                       for p in points) or math.dist(*points) < 14
            or type(data.get("elapsed_ms")) is not int or not 0 <= data["elapsed_ms"] <= 500):
        return None
    return data


def _transition(left, right, i):
    before, after = _labels(left), _labels(right)
    if not before or not after or left.get("reloaded") or right.get("reloaded"):
        return None
    a, b = before["values"]
    c, d = after["values"]
    if len({a, b, d}) != 3 or b != c or any(math.dist(p, q) > 4 for p, q in zip(before["centres"], after["centres"])):
        return None
    return dict(kind="fixed_labels", steps=[i-1, i], values=[[a, b], [c, d]], centres_percent=after["centres"],
                elapsed_ms=after["elapsed_ms"],
                guide="输入后两处数字已递进，标记中心近似不动。若是对象交接，请在图和代码中追踪原目标、"
                      "反馈落点与接替者。先完成对原目标的动作，再让同一接替者带着线索移动，避免整组换掉。"
                      "只测到标记，固定信息栏可保留。")


def _pair(step):
    strip = (step.get("runtime") or {}).get("choice_strip")
    if not isinstance(strip, dict):
        return None
    values = strip.get("values")
    if (not isinstance(values, list) or len(values) != 2
            or not all(_number(v) and v >= 0 for v in values)
            or type(strip.get("top_percent")) is not int or not 0 <= strip["top_percent"] <= 100
            or type(strip.get("controls")) is not int or not 2 <= strip["controls"] <= 12):
        return None
    return strip


def scene_reading(report):
    """Require a moving pair in one real route, with at least one active input in between."""
    if not _clean(report):
        return None
    steps = report.get("steps", ())
    actions = report.get("scenario", {}).get("steps", ())
    timed = any(action.get("at_ms") is not None for action in actions)
    for i in range(1, len(steps)):
        if any(actions[k].get("action") not in {"key", "touch", "click"} for k in (i-1, i)):
            continue
        if not timed and (hint := _transition(steps[i-1], steps[i], i)):
            return hint
        before, after = _pair(steps[i-1]), _pair(steps[i])
        if not before or not after or before["controls"] != after["controls"]:
            continue
        a, b = before["values"]
        c, d = after["values"]
        if a == b or b != c or c == d or abs(after["top_percent"] - before["top_percent"]) > 8:
            continue
        return dict(steps=[i-1, i], values=[[a, b], [c, d]], top_percent=after["top_percent"],
                    controls=after["controls"],
                    guide="两次数值随输入递进，和按钮同在底栏。暂时遮住底栏，对照实拍和源码，"
                          "能指出各数值对应的对象吗？若只在栏里看得到，先让对象各自带上已公开的线索，"
                          "让预告对象在下一步接替当前对象。保留操作和必要文字。画布内容需看图核实。")
    return None


def scene_frames(summary, stills):
    """Use adjacent original frames only when both were actually captured."""
    insight = summary.get("scene_reading") or {}
    pair = insight.get("steps")
    if (not summary.get("ok") or not isinstance(pair, list) or len(pair) != 2
            or not all(type(n) is int for n in pair) or pair[0] < 0 or pair[1] != pair[0]+1
            or pair[1] >= len(summary["scenario"]["steps"])):
        return []
    frames = []
    for index, label in zip(pair, ("before input", "after input")):
        found = [s for s in stills if s.get("step_index") == index and s.get("file")]
        if len(found) != 1:
            return []
        frames.append((index, 0, label, found[0]))
    return frames
