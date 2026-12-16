"""Comparable art direction observations from verified Web gameplay reports."""
import io
import json
from typing import Literal

from PIL import Image, ImageChops
from pydantic import BaseModel, ConfigDict, Field

from .art_review import ART_RUBRIC
from .game_production import GAMEPLAY_PURPOSES, _checked_actions, gameplay_rubric
from .playtest_polish import _usable, route_key, visual_focus
from .playtesting import PlayScenario, is_controlled_visual, verified_custom_play_frame
from .storage import content_revision, safe_join
from .visual import ImageRegion, read_image


class StyleLayer(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    status: Literal["aligned", "drift"]
    frame: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=180)


def art_review_frames(evidence, frames, report):
    """Keep standard gameplay shots and verify custom phases against the original browser observations."""
    actions = (evidence.get("scenario") or {}).get("steps", [])
    eligible = set()
    try:
        scenario = PlayScenario.model_validate(report.get("scenario")) if report and report.get("steps") else None
    except ValueError:
        scenario = None
    for shot in frames:
        index, state = shot.get("step_index"), shot.get("state")
        if (type(index) is not int or not 0 <= index < len(actions) or shot.get("sequence")
                or shot.get("blank_canvas") or shot.get("state_error") or not isinstance(state, dict)
                or actions[index].get("purpose") not in GAMEPLAY_PURPOSES):
            continue
        if state.get("phase") == "playing" or (
                scenario and verified_custom_play_frame(scenario, report["steps"], index, state)):
            eligible.add(shot["file"])
    return eligible


def style_check(layers, frames, *, art_frames=()):
    """Only compare visible layers against the same in-play scene, not a menu or reference image."""
    names = ("scene", "character", "ui", "vfx")
    eligible = {shot["file"] for shot in frames if shot.get("step_index", -1) >= 0 and not shot.get("blank_canvas")
                and not shot.get("state_error") and (shot.get("sequence") or shot["file"] in art_frames
                or isinstance(shot.get("state"), dict) and shot["state"].get("phase") == "playing")}
    unknown = dict(status="unverified", missing=list(names))
    if not isinstance(layers, dict) or set(layers) - set(names):
        return unknown
    try:
        visible = {key: StyleLayer.model_validate(layers[key]).model_dump() for key in names if layers.get(key) is not None}
    except ValueError:
        return unknown
    if (visible.get("scene", {}).get("status") != "aligned" or len(visible) < 2
            or visible["scene"]["frame"] not in eligible
            or any(item["frame"] != visible["scene"]["frame"] for item in visible.values())):
        return unknown
    missing = [key for key in names if key not in visible]
    concerns = [key for key, item in visible.items() if item["status"] == "drift"]
    return dict(status="review" if concerns else "partial" if missing else "aligned",
                layers=visible, concerns=concerns, missing=missing)


def style_concerns(report):
    concerns = {}
    for review in [*report.get("visual_review_history", []), report.get("visual_review") or {}]:
        style = review.get("style_check") or {}
        for layer in style.get("concerns", []):
            if layer in ("character", "ui", "vfx") and layer in style.get("layers", {}):
                concerns.setdefault(layer, set()).add(style["layers"][layer]["frame"])
    return {layer: sorted(frames) for layer, frames in concerns.items()}


def _digest(value):
    return content_revision(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode())


def scored_items(report):
    production = gameplay_rubric(report)
    if not production:
        return {}
    art = report["visual_review"].get("art_rubric") or {}
    return {**production, **art} if set(art) == set(ART_RUBRIC) else production


def _pixels(storage, pid, identity, frame, box):
    path = safe_join(storage.project_dir(pid), f"runtime/playtests/{identity}/{frame['file']}")
    data, meta = read_image(path)
    if any(meta[key] != frame[key] for key in ("sha256", "width", "height")):
        raise ValueError("玩法画面已改变")
    if not (0 <= box[0] < box[2] <= meta["width"] and 0 <= box[1] < box[3] <= meta["height"]):
        raise ValueError("观察区域超出实机截图")
    with Image.open(io.BytesIO(data)) as image:
        return image.crop(box).convert("RGB")


def region_changed(storage, pid, before, after, item):
    """Compare the same original problem area, independent of any candidate score."""
    area = ImageRegion.model_validate(item["region"])
    pair = []
    for report in (before, after):
        shot = next((frame for frame in report["screenshots"] if frame["file"] == item["frame"]), None)
        if not shot:
            raise ValueError("缺少原问题区域对应的实机截图")
        pair.append(shot)
    width, height = pair[0]["width"], pair[0]["height"]
    left, top = int(area.x * width), int(area.y * height)
    box = (left, top, max(left + 1, int((area.x + area.width) * width)),
           max(top + 1, int((area.y + area.height) * height)))
    crops = [_pixels(storage, pid, report["id"], frame, box) for report, frame in zip((before, after), pair)]
    return ImageChops.difference(*crops).getbbox() is not None


def region_objection(storage, pid, previous, current):
    """Veto only: a new score for unchanged pixels in the original problem area is inconclusive."""
    try:
        by_route = {route_key(report["scenario"]): report for report in current}
        for before in previous:
            after = by_route[route_key(before["scenario"])]
            old, new = scored_items(before), scored_items(after)
            if not old or old.keys() != new.keys():
                return "美术分项不可比。"
            for aspect, item in old.items():
                if new[aspect]["score"] <= item["score"]:
                    continue
                if not region_changed(storage, pid, before, after, item):
                    return f"{aspect} 提分但原问题区域画面相同，核对评分与实际改动。"
    except (StopIteration, AttributeError, KeyError, TypeError, ValueError, OSError):
        return "原问题区域或复评截图无法核实，不凭视觉分换版。"
    return None


def scene_response(storage, pid, report):
    """Read at most one pair of adjacent, stable gameplay views, independent of vision services."""
    if not _usable(report):
        return None
    shots = {frame["step_index"]: frame for frame in report.get("screenshots", []) if not frame.get("sequence")}
    for step in _checked_actions(report):
        index = step["index"]
        if step["action"].get("purpose") != "core" or step["check"].get("source") != "state":
            continue
        pair = [shots.get(index - 1), shots.get(index)]
        if not all(frame and not frame.get("blank_canvas") and frame.get("runtime", {}).get("scene_region") for frame in pair):
            continue
        box = pair[0]["runtime"]["scene_region"]
        if pair[1]["runtime"]["scene_region"] != box or len(box) != 4 or not all(type(value) is int for value in box):
            continue
        previous = report["steps"][index - 1]["observation"] if index else report["initial"]
        states = [previous.get("state"), step["observation"].get("state")]
        if not all(isinstance(state, dict) and state.get("phase") == "playing" and _digest(frame.get("state")) == _digest(state)
                   for state, frame in zip(states, pair)):
            continue
        crops = [_pixels(storage, pid, report["id"], frame, box) for frame in pair]
        return dict(step=index, field=step["check"]["path"], frames=[frame["file"] for frame in pair], box=box,
                    identical=ImageChops.difference(*crops).getbbox() is None)
    return None


def _sample(report, rubric):
    scenario = report["scenario"]
    environment = report.get("capture_environment") or {}
    review = report["visual_review"]
    selected = review.get("rubric_frames") or []
    if (not selected or not report.get("run_id") or not report.get("contract_hash")
            or review.get("revision") != report.get("revision") or review.get("contract_hash") != report["contract_hash"]
            or report["device"] != scenario.get("device") or environment.get("seed") != scenario.get("seed")
            or not environment.get("width") or not environment.get("height") or not report.get("input_actions")
            or any(report.get(key) for key in ("errors", "blocked_requests", "blocked_inputs", "nonfinite_state"))
            or len(report["steps"]) != len(scenario["steps"]) or not any(
                step["action"].get("purpose") == "core" and step["check"].get("source") == "state"
                for step in _checked_actions(report))):
        return None
    states = [report["initial"]["state"], *[step["observation"]["state"] for step in report["steps"]]]
    if not all(isinstance(state, dict) and state.get("phase") for state in states):
        return None
    shots = {frame["file"]: frame for frame in report["screenshots"]}
    reviewed = {frame["file"]: frame for frame in review["frames"]}
    layout = []
    for name in selected:
        shot = shots[name]
        index = shot["step_index"]
        if (not shot.get("sha256") or reviewed[name]["sha256"] != shot["sha256"]
                or not -1 <= index < len(report["steps"]) or shot.get("blank_canvas")
                or not shot.get("sequence") and _digest(shot.get("state")) != _digest(states[index + 1])):
            return None
        layout.append((name, index, shot["width"], shot["height"], bool(shot.get("sequence"))))
    cited = {aspect: item["frame"] for aspect, item in rubric.items()}
    scores = {aspect: item["score"] for aspect, item in rubric.items()}
    if not all(type(score) is int and 0 <= score <= (4 if key in ART_RUBRIC else 2)
               and cited[key] in selected for key, score in scores.items()):
        return None
    reference = (review.get("art_reference") or {}).get("sha256")
    for earlier in report.get("visual_review_history", []):
        if not earlier.get("production_rubric"):
            continue
        previous = {**earlier["production_rubric"], **earlier.get("art_rubric", {})}
        if (previous.keys() != scores.keys() or (earlier.get("art_reference") or {}).get("sha256") != reference
                or any((previous[key]["score"], previous[key]["frame"]) != (scores[key], cited[key]) for key in scores)):
            return None
    images = {}
    for aspect, name in cited.items():
        index = shots[name]["step_index"]
        if index >= 0 and report["steps"][index]["action"].get("purpose") in ("core", "peak", "climax"):
            images[aspect] = shots[name]["sha256"]
    view = [environment, layout, cited]
    if reference:
        view.append(reference)
    sample = dict(device=report["device"], scores=scores, trace=_digest(states), view=_digest(view), images=images)
    if concerns := style_concerns(report):
        sample["style_drift"] = sorted(concerns)
        sample["drift_frames"] = concerns
    covered = {}
    for item in [*report.get("visual_review_history", []), review]:
        for layer, evidence in item.get("style_check", {}).get("layers", {}).items():
            frame = evidence["frame"]
            if frame in shots:
                covered.setdefault(layer, {})[frame] = shots[frame]["sha256"]
    if covered:
        sample["style_layers"] = sorted(covered)
        sample["style_frames"] = covered
    return sample


def art_profile(reports):
    """One vote per route. Conflicting repeats cannot be resolved by picking the last review."""
    profile = {}
    for report in reports:
        if (not report.get("ok") or is_controlled_visual(report)
                or report.get("entry") != "index.html" or report.get("standalone") or report.get("evidence_scope")):
            continue
        key = route_key(report.get("scenario"))
        if not key:
            return {}
        identity = _digest([report.get("run_id"), report.get("contract_hash"), key])
        try:
            rubric = scored_items(report)
            sample = _sample(report, rubric) if rubric else None
        except (KeyError, ValueError, TypeError, IndexError):
            sample = None
        if identity in profile and sample != profile[identity]:
            sample = None
        profile[identity] = sample
    return profile if any(profile.values()) else {}


def compare_art(previous, current):
    if not previous or previous.keys() != current.keys():
        return dict(status="unverified", reason="需同一任务、设备、种子、输入与断言的完整复评。")
    gains, losses = set(), set()
    for identity, before in previous.items():
        after = current[identity]
        if not before or not after or before["view"] != after["view"]:
            return dict(status="unverified", reason="量表、实机帧或复评范围不可比，或重复评审冲突。")
        if before["trace"] != after["trace"]:
            return dict(status="changed", reason="逐步状态有变化，先核对玩法、计时与动画，不凭画面选版。")
        if after.get("style_drift"):
            losses.add("coherence")
        if set(before.get("style_drift", [])) - set(after.get("style_layers", [])):
            return dict(status="unverified", reason="改版未拍到原有风格偏差的层，不能据此选版。")
        for layer, frames in before.get("drift_frames", {}).items():
            if layer in after.get("style_drift", []):
                continue
            for frame in frames:
                earlier = before.get("style_frames", {}).get(layer, {}).get(frame)
                later = after.get("style_frames", {}).get(layer, {}).get(frame)
                if not earlier or not later or earlier == later:
                    return dict(status="unverified", reason="原风格偏差没有同帧复评，或该帧像素未变，不能据此选版。")
        for aspect, old in before["scores"].items():
            new = after["scores"][aspect]
            if new != old and (aspect not in before["images"] or aspect not in after["images"]):
                return dict(status="unverified", reason="变分没有引用核心操作、峰值或高潮帧，不能当成局内改善。")
            if new != old and before["images"][aspect] == after["images"][aspect]:
                return dict(status="unverified", reason="同一张引用帧的评分发生变化，不能证明改进。")
            if new > old:
                gains.add(aspect)
            if new < old or new == 0:
                losses.add(aspect)
    if losses:
        return dict(status="review", gains=sorted(gains), concerns=sorted(losses), reason="仍有零分、分项下降或风格偏差，保留原版对照。")
    return dict(status="preferred" if gains else "unchanged", gains=sorted(gains),
                reason="只比较已测路线的局内量表，不能代替验收或玩家偏好。")


def art_direction(report, baseline=None):
    current = art_profile([report])
    if baseline:
        card = compare_art(art_profile([baseline]), current)
        card["baseline_id"] = baseline["id"]
        if card["status"] in {"unverified", "changed"}:
            return card, []
    elif any(current.values()):
        card = dict(status="first")
    else:
        return None, []
    source = baseline or report
    focus = visual_focus(source["visual_review"])
    if not focus:
        source = report
        focus = visual_focus(report["visual_review"])
    if not focus:
        return (card if baseline else None), []
    if focus.get("layer"):
        return dict(card, **focus), []
    aspect = focus["aspect"]
    region = scored_items(source)[aspect].get("region")
    frame = next(shot for shot in report["screenshots"] if shot["file"] == focus["frame"])
    index = frame["step_index"]
    if (not region or frame.get("sequence") or index < 0
            or report["steps"][index]["action"].get("purpose") not in ("core", "peak", "climax")):
        return (card if baseline else None), []
    panels = []
    if baseline:
        old = next(shot for shot in baseline["screenshots"] if shot["file"] == focus["frame"])
        panels.append((baseline["id"], old, "ORIGINAL"))
    else:
        prior = next((shot for shot in report["screenshots"] if shot.get("step_index") == index - 1
                      and not shot.get("sequence")), None)
        if prior:
            panels.append((report["id"], prior, "BEFORE INPUT"))
    panels.append((report["id"], frame, "REVISION" if baseline else "CURRENT"))
    card.update(**focus, step=index, region=region)
    if aspect not in ART_RUBRIC:
        card["advice"] = "先看同一位置去色后能否靠形状读出规则。" + focus["advice"]
    return card, panels
