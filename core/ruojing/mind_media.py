"""On-demand joins between the asset catalog and verified, revision-bound playtest observations."""
import json
import math
import re
from typing import Literal

from pydantic import BaseModel

from .capabilities import BROWSER_ENGINES
from .experience_goals import GoalObservation, goal_progress, goal_report_path
from .mind_assets import MindAsset, MotionBinding, asset_catalog, canvas_motions, media_canvas
from .playtest_assets import compare_performance
from .playtesting import confirmed_event_count, scenario_key
from .storage import FileConflictError
from .web_artifact import DSL_ENTRY, web_build_files
from .world.evidence import (INVALID_RECORD, MAX_ROUTES, read_world_report, recorded_report, state_fields,
                             world_input, world_reports)


class EvidenceFrame(BaseModel):
    url: str
    sha256: str
    elapsed_ms: int
    label: str


class MotionEvent(BaseModel):
    seq: int
    event: str
    target: str | None = None
    clip: str | None = None
    time_ms: float | None = None
    marker: Literal["unlinked", "matched", "mismatch"] = "unlinked"


class MediaStep(BaseModel):
    step: int
    action: str
    label: str
    duration_ms: int
    changes: list[str]
    events: list[MotionEvent]
    audio_peak: dict[str, float]
    rendered_models: list[str]
    frame_assets: list[str]
    frames: list[EvidenceFrame]


class FrameBudget(BaseModel):
    sampling: Literal["route", "peak", "peak_replay"]
    source_step: int | None
    count: int
    p95_ms: float | None
    max_task_ms: float | None
    fps_target: int | None
    status: Literal["within", "over", "unmeasured"]


class PerformanceComparison(BaseModel):
    comparable: bool
    reasons: list[str]
    baseline_revision: str | None = None
    baseline_url: str | None = None
    p95_delta_ms: float | None = None


class MediaRoute(BaseModel):
    id: str
    name: str
    source: Literal["regression", "delivery", "recorded", "goal"]
    report_url: str
    revision: str
    device: str
    seed: int | None
    viewport: str
    baseline_id: str | None
    baseline_revision: int | None
    contract_hash: str | None
    run_id: str | None
    split_capture: bool
    goal_check: bool
    steps: list[MediaStep]
    recording: list[EvidenceFrame]
    performance: FrameBudget
    comparison: PerformanceComparison | None
    warnings: list[str]


class MindAssetGraph(BaseModel):
    revision: str
    canvas_revision: str | None
    assets: list[MindAsset]
    animations: list[MotionBinding]
    routes: list[MediaRoute]
    goal: str | None
    human: GoalObservation | None
    warnings: list[str]


def _number(value):
    return value if type(value) in (int, float) and 0 <= value <= 1e15 and math.isfinite(value) else None


def _sample(report):
    trial = report.get("performance_trial")
    sample = (trial or report).get("performance") or {}
    if not trial and "source_step" not in sample:
        return sample, "route", None
    mode = "peak_replay" if trial else "peak"
    index = (trial or sample).get("source_step")
    if ((trial and trial.get("ok") is not True) or type(index) is not int or not 0 <= index < len(report["steps"])
            or report["steps"][index]["action"].get("purpose") != "peak"):
        return {}, mode, None
    return sample, mode, index + 1


def frame_budget(report, fps):
    sample, sampling, step = _sample(report)
    frames = sample.get("frames") or {}
    count = frames.get("sample_count")
    count = count if type(count) is int and count >= 0 else 0
    p95 = _number(frames.get("p95_frame_ms"))
    longest = _number(sample.get("max_long_task_ms"))
    status = "unmeasured"
    if (sample.get("available") is True and frames.get("sufficient_sample") is True
            and count >= 60 and p95 is not None and longest is not None):
        # Follow the existing delivery stall limit and Chromium's 0.1 ms RAF precision.
        if longest >= 200:
            status = "over"
        elif fps:
            status = "over" if round(p95, 1) > round(1000 / fps, 1) else "within"
    return FrameBudget(sampling=sampling, source_step=step, count=count, p95_ms=p95, max_task_ms=longest,
                       fps_target=fps, status=status)


def _comparison(store, pid, baseline, report):
    if not baseline or baseline.get("source") != "recorded" or baseline.get("evidence_id") == report["id"]:
        return None
    try:
        original = recorded_report(store, pid, baseline)
        before, mode, step = _sample(original)
        after, current_mode, current_step = _sample(report)
        compared = compare_performance({**original, "performance": before}, {**report, "performance": after})
        reasons = compared["reasons"]
        if (mode, step) != (current_mode, current_step) or (mode != "route" and step is None):
            reasons.append("主路线与独立压力采样或压力步骤不同")
        if original["device"] != report["device"] or bool(original.get("capture_trial")) != bool(report.get("capture_trial")):
            reasons.append("设备或截图采样方式不同")
        if any(s.get("frames", {}).get("sufficient_sample") is not True or
               _number(s.get("frames", {}).get("p95_frame_ms")) is None for s in (before, after)):
            reasons.append("缺少有效的 P95 帧间隔采样")
        delta = None if reasons else round(compared["changes"]["frames.p95_frame_ms"]["delta"], 3)
        return PerformanceComparison(comparable=not reasons, reasons=reasons, p95_delta_ms=delta,
                                     baseline_revision=original["revision"], baseline_url=original["report_url"])
    except INVALID_RECORD:
        return PerformanceComparison(comparable=False, reasons=["原始录制、截图或采样数据无法核对"])


def _frame(report, frame):
    name = frame["file"]
    if not re.fullmatch(r"[\w.-]+\.(?:png|jpg|jpeg|webp)", name):
        raise ValueError("无效的帧路径")
    return EvidenceFrame(url=report["report_url"].removesuffix("report.json") + name,
                         elapsed_ms=frame["elapsed_ms"], sha256=frame["sha256"], label=frame.get("label", "")[:100])


def _models(report, assets, warnings):
    by_step = {}
    for sample in report.get("model_observations", []):
        if not isinstance(sample, dict) or type(sample.get("schema")) is not int or sample["schema"] != 1:
            continue
        index = sample.get("step_index")
        if type(index) is not int or not -1 <= index < len(report["steps"]):
            warnings.append("模型观测缺少可靠的步骤编号，未绑定到画面。")
            continue
        if not isinstance(sample.get("models"), list):
            continue
        for row in sample["models"][:128]:
            if not isinstance(row, dict) or row.get("attached") is not True or row.get("rendered") is not True:
                continue
            asset = assets.get(row["target"]) if isinstance(row.get("target"), str) else None
            if not asset or asset.kind != "model" or not asset.sha256 or asset.sha256 != row.get("sha256"):
                warnings.append("部分模型采样与工程文件无法匹配。")
                continue
            by_step.setdefault(index, set()).add(asset.path)
    return by_step


def _events(before, after, models, assets, warnings):
    state = after.get("state")
    if not isinstance(state, dict) or "events" not in state:
        return []
    if (before.get("stateError") or after.get("stateError") or before.get("nonfinite") or after.get("nonfinite")
            or confirmed_event_count(before, after, "") is None):
        warnings.append("事件序列缺失、重置或不连续，相关步骤未推断事件。")
        return []
    result = []
    for row in state["events"]:
        if row["seq"] <= before["state"]["event_seq"] or not row["event"].strip():
            continue
        item = MotionEvent(seq=row["seq"], event=row["event"][:100])
        target, clip = row.get("target"), row.get("clip")
        if isinstance(clip, str) and clip and isinstance(target, str) and target in assets:
            item.target, item.clip = target, clip[:120]
            item.time_ms = _number(row.get("time_ms"))
            if target in models:
                matches = [candidate for candidate in assets[target].clips if candidate.name == clip]
                if len(matches) == 1 and matches[0].markers and item.time_ms is not None:
                    matched = any(marker.event == row["event"] and marker.time_ms == item.time_ms
                                  for marker in matches[0].markers)
                    item.marker = "matched" if matched else "mismatch"
        result.append(item)
    return result


def _steps(report, assets, warnings):
    models = _models(report, assets, warnings)
    frames, painted = {}, {}
    for shot in report["screenshots"]:
        index = shot.get("step_index")
        if type(index) is not int or not -1 <= index < len(report["steps"]):
            continue
        # Contact sheets have no single timestamp. Link the verified component frames instead.
        group = frames.setdefault(index, [])
        if shot.get("sequence"):
            if shot.get("before"):
                group.append(_frame(report, {**shot["before"], "label": "操作前"}))
            for position, frame in enumerate(shot["sequence"], 1):
                group.append(_frame(report, {**frame, "label": f"连拍 {position}"}))
            continue
        group.append(_frame(report, shot))
        if shot.get("blank_canvas"):
            warnings.append("个别画布接近单色，请核对原图。")
        if shot.get("blank_canvas") is False:
            for path in (shot.get("runtime") or {}).get("assets", []):
                if path in assets and assets[path].sha256 and assets[path].kind == "image":
                    painted.setdefault(index, set()).add(path)
    steps = []
    before = report["initial"]
    for index, row in enumerate([{"action": {}, "observation": before}, *report["steps"]], -1):
        action, after = row["action"], row["observation"]
        if index >= 0 and row["index"] != index:
            raise ValueError("步骤顺序无效")
        label = world_input(action) if action else None
        observed = models.get(index, set())
        changes, events = [], []
        if index >= 0 and not row.get("reloaded"):
            left, right = state_fields(before), state_fields(after)
            for name in sorted(left.keys() & right.keys(), key=lambda name: (name != "phase", name)):
                if type(left[name]) != type(right[name]) or left[name] != right[name]:
                    changes.append(f"{name[:80]}  {str(left[name])[:64]} → {str(right[name])[:64]}")
            events = _events(before, after, observed, assets, warnings)
        audio = (row.get("runtime") or {}).get("audio_peak") or {}
        steps.append(MediaStep(step=index + 1, action=label[1] if label else action.get("action", "初始画面"),
            label=action.get("label", "")[:100], duration_ms=action.get("duration_ms", 0),
            changes=changes[:8], events=events, rendered_models=sorted(observed),
            frame_assets=sorted(painted.get(index, set())),
            frames=sorted({f.url: f for f in frames.get(index, [])}.values(), key=lambda f: f.elapsed_ms),
            audio_peak={key: audio[key] for key in ("music", "sfx") if _number(audio.get(key)) is not None}))
        before = after
    return steps


def _route(store, pid, source, report, assets, baselines, checks, fps):
    warnings = []
    scenario = report["scenario"]
    baseline = baselines.get(scenario_key(scenario))
    env = report.get("capture_environment") or {}
    recording = (report.get("recording") or {}).get("frames") or []
    if report.get("capture_trial") and report["capture_trial"].get("aligned") is not True:
        raise ValueError("分次采样未对齐")
    if (report.get("recording") or {}).get("truncated") or (report.get("recording") or {}).get("error"):
        warnings.append("时序录制不完整，已保留可核对的帧。")
    # Evenly spaced links to original recording frames, not synthesized stills.
    sampled = recording if len(recording) <= 12 else [recording[round(i * (len(recording) - 1) / 11)] for i in range(12)]
    return MediaRoute(id=report["id"], name=report["name"], source=source,
        report_url=report["report_url"], revision=report["revision"], device=report["device"],
        seed=scenario.get("seed"), viewport=f'{env.get("width", "?")} × {env.get("height", "?")}',
        baseline_id=baseline["id"] if baseline else None, baseline_revision=baseline["revision"] if baseline else None,
        contract_hash=report.get("contract_hash"), run_id=report.get("run_id"),
        split_capture=bool(report.get("capture_trial")), goal_check=report["id"] in checks,
        steps=_steps(report, assets, warnings), recording=[_frame(report, frame) for frame in sampled],
        performance=frame_budget(report, fps), comparison=_comparison(store, pid, baseline, report),
        warnings=list(dict.fromkeys(warnings)))


def _goal_routes(store, pid, revision, reports, checks, warnings):
    """An explicit goal replay can live outside the general regression report."""
    missing = checks - {r["id"] for _, r in reports}
    if not missing:
        return
    try:
        rows = json.loads(goal_report_path(store, pid).read_bytes())["results"]
        for row in rows:
            evidence = row.get("evidence")
            if evidence and evidence["id"] in missing and len(reports) < MAX_ROUTES:
                reports.append(("goal", read_world_report(store, pid, revision, evidence, summary=True)))
                missing.remove(evidence["id"])
    except INVALID_RECORD:
        warnings.append("部分体验目标的复测原件不可用。")


def asset_graph(store, pid, expected_revision, fps=None):
    # Linked screenshots and measurements are evidence. A same-size edit that keeps
    # its modification time must not leave them attached to the new content.
    revision = store.game_revision(pid, verify_content=True)
    if revision != expected_revision:
        raise FileConflictError("工程或模型来源已改变，请刷新项目概览。")
    canvas = media_canvas(store, pid)
    warnings = []
    assets = asset_catalog(store, pid, revision, warnings)
    animations = canvas_motions(canvas, warnings)
    routes, goal, human = [], None, None
    engine = store.get_project(pid)["engine"]
    browser = engine in BROWSER_ENGINES
    if engine == "dsl":
        try:
            web_build_files(store, pid, revision)
        except FileConflictError:
            browser = False
            warnings.append("没有可核对的本版 DSL 网页，请重新导出后再复测。")
    if browser:
        baselines = store.baselines.regression_items(pid)
        # Old DSL locks used index.html before the browser resolved the export path.
        resolved = [dict(b, scenario=dict(b["scenario"], entry=DSL_ENTRY))
                    if engine == "dsl" and b["scenario"].get("entry", "index.html") == "index.html" else b
                    for b in baselines]
        reports = world_reports(store, pid, revision, resolved, warnings, include_preview=False)
        checks = set()
        try:
            progress = goal_progress(store, pid)
            if progress.goal:
                goal, human = progress.goal.question, progress.human
                checks = {row.evidence_id for row in progress.checks if row.status == "passed" and row.evidence_id}
                _goal_routes(store, pid, revision, reports, checks, warnings)
        except FileConflictError:
            raise
        except INVALID_RECORD:
            warnings.append("体验目标不可用，请核对项目记录。")
        by_scenario = {scenario_key(b["scenario"]): b for b in resolved}
        for source, report in reports:
            try:
                routes.append(_route(store, pid, source, report, assets, by_scenario, checks, fps))
            except INVALID_RECORD:
                warnings.append("部分路线的媒体记录不完整，已排除。")
        if engine == "dsl":
            web_build_files(store, pid, revision)
        if store.baselines.regression_items(pid) != baselines:
            raise FileConflictError("体验锁已变化，请重新读取。")
    elif engine not in BROWSER_ENGINES:
        warnings.append("此引擎仅显示工程资产和画布设计，浏览器实测适用于 Web 与导出网页的 DSL。")
    if store.game_revision(pid, verify_content=True) != revision or media_canvas(store, pid) != canvas:
        raise FileConflictError("读取期间工程、画布或模型来源已变化，请刷新概览。")
    return MindAssetGraph(revision=revision, canvas_revision=(canvas or {}).get("revision"),
        assets=list(assets.values()), animations=animations, routes=routes, goal=goal, human=human,
        warnings=list(dict.fromkeys(warnings)))
