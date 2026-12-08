"""Bounded screencast recording of a playtest and zero-model temporal facts.

The recorder keeps distinct compositor frames (at most RECORD_FPS per second,
RECORD_MAX_SECONDS long, RECORD_MAX_FRAMES files) together with the scripted
step that was active, plus requestAnimationFrame intervals from an isolated
world. `temporal_facts` turns the series into objective observations — frame
differences, input windows without a visible change, A→B→A flicker, sudden
jumps and rAF jank. These are facts for a reviewer, never a verdict.
"""
import asyncio
import base64
import hashlib
import math
import time
from pathlib import Path

from .visual_diff import frame_mad

RECORD_FPS = 10
RECORD_MAX_SECONDS = 20
RECORD_MAX_FRAMES = 200
RECORD_MAX_SIDE = 640
RAF_MAX_SAMPLES = 2400
# 128×72 luma mean absolute difference thresholds (0–255).
UNCHANGED_MAD = 1.0
FLICKER_HIGH_MAD = 8.0
FLICKER_RETURN_MAD = 2.0
FLICKER_SPAN_MS = 400
JUMP_MIN_MAD = 20.0
JUMP_MEDIAN_FACTOR = 4.0
LONG_FRAME_MS = 50
INPUT_SETTLE_MS = 300
MAX_TEMPORAL_REVIEW_FRAMES = 12
MAX_ANOMALY_FRAMES = 8
MAX_FACT_ITEMS = 12

RAF_START = """(() => {
  const stamps=[]; let running=true, frame=0;
  const tick=t=>{if(!running)return; stamps.push(t); if(stamps.length>%d) stamps.shift(); frame=requestAnimationFrame(tick);};
  frame=requestAnimationFrame(tick);
  globalThis.__ruojingTemporalSample=()=>{running=false; cancelAnimationFrame(frame); return stamps.slice();};
  return performance.now();
})()""" % RAF_MAX_SAMPLES


class TemporalRecorder:
    """Collect throttled screencast frames into `output`; one recorder per scenario."""

    def __init__(self, output: Path, *, fps=RECORD_FPS, max_seconds=RECORD_MAX_SECONDS, max_frames=RECORD_MAX_FRAMES):
        self.output = output
        self.fps = max(1, min(RECORD_FPS, int(fps)))
        self.max_seconds = max(1, min(RECORD_MAX_SECONDS, int(max_seconds)))
        self.max_frames = max(1, min(RECORD_MAX_FRAMES, int(max_frames)))
        self.origin = None  # monotonic origin shared with the scenario's screenshot timestamps
        self.started = None
        self.step_index = -1
        self.steps: dict[int, dict] = {}
        self.frames: list[dict] = []
        self.latest = None  # (bytes, monotonic arrival, step_index)
        self.saved = None
        self.truncated = False
        self.error = None
        self.ticker = None
        self.context = None
        self.raf_origin = None
        self.raf = None

    def _elapsed(self, moment):
        return round((moment - self.origin) * 1000)

    def receive(self, encoded):
        if self.started is None or self.truncated:
            return
        now = time.monotonic()
        if now - self.started > self.max_seconds:
            self.truncated = True
            return
        try:
            self.latest = (base64.b64decode(encoded), now, self.step_index)
        except (ValueError, TypeError):
            self.error = "录制帧无法解码"

    def _flush(self):
        if self.latest is None or self.latest is self.saved:
            return
        data, arrived, step_index = self.latest
        self.saved = self.latest
        sha256 = hashlib.sha256(data).hexdigest()
        if self.frames and self.frames[-1]["sha256"] == sha256:
            return  # The compositor repainted an identical image.
        if len(self.frames) >= self.max_frames:
            self.truncated = True
            return
        name = f"rec-{len(self.frames):03}.jpg"
        (self.output / name).write_bytes(data)
        self.frames.append({"file": name, "elapsed_ms": self._elapsed(arrived), "step_index": step_index,
                            "sha256": sha256})

    async def _tick(self):
        interval = 1 / self.fps
        while not self.truncated:
            await asyncio.sleep(interval)
            self._flush()
            if time.monotonic() - self.started > self.max_seconds:
                self.truncated = True

    async def start(self, cdp, origin):
        self.origin = origin
        self.output.mkdir(parents=True, exist_ok=True)
        try:
            tree = await cdp.send("Page.getFrameTree")
            world = await cdp.send("Page.createIsolatedWorld", {
                "frameId": tree["frameTree"]["frame"]["id"], "worldName": "ruojing-temporal"})
            self.context = world["executionContextId"]
            response = await cdp.send("Runtime.evaluate", {"expression": RAF_START, "contextId": self.context,
                                                           "returnByValue": True})
            if not response.get("exceptionDetails"):
                self.raf_origin = (time.monotonic(), float(response.get("result", {}).get("value") or 0))
        except (ValueError, OSError, TypeError, KeyError) as error:
            self.error = "帧时间采样不可用：" + str(error)[:200]
        cdp.screencast_frame = self.receive
        self.started = time.monotonic()
        try:
            await cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 70, "everyNthFrame": 1,
                                                  "maxWidth": RECORD_MAX_SIDE, "maxHeight": RECORD_MAX_SIDE})
        except (ValueError, OSError) as error:
            # Recording is diagnostic only; the scripted playtest continues without it.
            cdp.screencast_frame = None
            self.error = "无法开始录制：" + str(error)[:200]
            self.truncated = True
            return
        self.ticker = asyncio.create_task(self._tick())

    def step(self, index, step):
        """Mark the scripted step whose input is about to be dispatched."""
        self._flush()
        self.step_index = index
        if self.origin is not None:
            self.steps[index] = {"index": index, "label": step.label, "action": step.action,
                                 "input": step.action in {"click", "key", "touch"} or bool(step.hold),
                                 "expect_unchanged": bool(step.expect and step.expect.operator == "unchanged"),
                                 "start_ms": self._elapsed(time.monotonic())}

    def step_done(self, index):
        if index in self.steps and self.origin is not None:
            self.steps[index]["end_ms"] = self._elapsed(time.monotonic())

    async def finish(self, cdp):
        if self.started is None:
            return self.manifest()
        if self.ticker is not None:
            self.ticker.cancel()
            await asyncio.gather(self.ticker, return_exceptions=True)
        cdp.screencast_frame = None
        try:
            await cdp.send("Page.stopScreencast")
        except (ValueError, OSError) as error:
            self.error = self.error or "停止录制失败：" + str(error)[:200]
        self._flush()
        if self.context is not None and self.raf_origin is not None:
            try:
                response = await cdp.send("Runtime.evaluate", {"expression": "globalThis.__ruojingTemporalSample()",
                                                               "contextId": self.context, "returnByValue": True})
                stamps = response.get("result", {}).get("value")
                if isinstance(stamps, list):
                    self.raf = stamps
            except (ValueError, OSError) as error:
                self.error = self.error or "帧时间采样结束失败：" + str(error)[:200]
        return self.manifest()

    def manifest(self):
        raf = None
        if self.raf is not None and self.raf_origin is not None:
            mono, page = self.raf_origin
            offset = self._elapsed(mono) - page  # page performance.now() → scenario elapsed ms
            stamps = [float(value) for value in self.raf if type(value) in (int, float) and math.isfinite(value)]
            intervals = [b - a for a, b in zip(stamps, stamps[1:])]
            long_frames = [dict(at_ms=round(b + offset), duration_ms=round(b - a, 1))
                           for a, b in zip(stamps, stamps[1:]) if b - a > LONG_FRAME_MS]
            raf = {**frame_time_stats(intervals), "long_frame_times": long_frames[:20],
                   "long_frame_count": len(long_frames)}
        duration = (self.frames[-1]["elapsed_ms"] - self.frames[0]["elapsed_ms"]) if len(self.frames) > 1 else 0
        return {"fps": self.fps, "max_seconds": self.max_seconds, "max_frames": self.max_frames,
                "truncated": self.truncated, "duration_ms": duration,
                "started_ms": self._elapsed(self.started) if self.started is not None else None,
                "frames": [dict(frame) for frame in self.frames],
                "steps": [self.steps[index] for index in sorted(self.steps)],
                "raf": raf, **({"error": self.error} if self.error else {})}


def frame_time_stats(intervals):
    """requestAnimationFrame interval statistics over the whole recording window."""
    values = sorted(value for value in intervals if value >= 0 and math.isfinite(value))
    if not values:
        return {"sample_count": 0, "sufficient_sample": False}
    def quantile(q):
        return round(values[max(0, math.ceil(len(values) * q) - 1)], 3)
    return dict(sample_count=len(values), sufficient_sample=len(values) >= 60,
                avg_frame_ms=round(sum(values) / len(values), 3), p50_frame_ms=quantile(.5),
                p95_frame_ms=quantile(.95), max_frame_ms=round(values[-1], 3),
                long_frames=sum(value > LONG_FRAME_MS for value in values), long_frame_definition_ms=LONG_FRAME_MS)


def frame_label(frame):
    """Stable across reruns of the same scenario, so a temporal finding can be rechecked."""
    index = frame.get("step_index", -1)
    if index is None or index < 0:
        return "录制·操作前"
    return f"录制·第{index + 1}步"


def _pairwise(root: Path, frames, cache):
    def mad(i, j):
        key = (frames[i]["file"], frames[j]["file"])
        if key not in cache:
            cache[key] = frame_mad(root / key[0], root / key[1])
        return cache[key]
    return mad


def temporal_facts(root: Path, recording: dict) -> dict:
    """Objective temporal observations; reading files is the only side effect."""
    frames = recording.get("frames") or []
    steps = recording.get("steps") or []
    cache = {}
    mad = _pairwise(root, frames, cache)
    series = []
    for index in range(len(frames) - 1):
        value = mad(index, index + 1)
        series.append(dict(from_frame=frames[index]["file"], to_frame=frames[index + 1]["file"],
                           at_ms=frames[index + 1]["elapsed_ms"], mad=None if value is None else round(value, 3)))
    flicker = []
    for index in range(len(frames) - 2):
        span = frames[index + 2]["elapsed_ms"] - frames[index]["elapsed_ms"]
        first, second = series[index]["mad"], series[index + 1]["mad"]
        if span > FLICKER_SPAN_MS or first is None or second is None:
            continue
        if first >= FLICKER_HIGH_MAD and second >= FLICKER_HIGH_MAD:
            back = mad(index, index + 2)
            if back is not None and back <= FLICKER_RETURN_MAD:
                flicker.append(dict(frames=[frames[i]["file"] for i in (index, index + 1, index + 2)],
                                    start_ms=frames[index]["elapsed_ms"], end_ms=frames[index + 2]["elapsed_ms"],
                                    step_index=frames[index + 1].get("step_index"),
                                    mad=round(first, 3), return_mad=round(back, 3)))
    # Frames are saved only when the picture changes, so the earlier frame stayed on screen
    # until the later one: a large single step is abrupt however long the gap before it.
    flashed = {name for item in flicker for name in item["frames"][1:2]}
    # The baseline is the typical visible change; a flash would inflate it and hide real cuts.
    positive = sorted(item["mad"] for item in series if item["mad"] and item["mad"] > UNCHANGED_MAD
                      and not {item["from_frame"], item["to_frame"]} & flashed)
    median = positive[len(positive) // 2] if positive else 0.0
    jump_threshold = max(JUMP_MIN_MAD, JUMP_MEDIAN_FACTOR * median)
    jumps = []
    for index, item in enumerate(series):
        if item["mad"] is None or item["mad"] < jump_threshold or {item["from_frame"], item["to_frame"]} & flashed:
            continue
        jumps.append(dict(frames=[item["from_frame"], item["to_frame"]], start_ms=frames[index]["elapsed_ms"],
                          end_ms=frames[index + 1]["elapsed_ms"], step_index=frames[index + 1].get("step_index"),
                          mad=item["mad"]))
    # After a cap is hit no frames arrive, so a later input would look frozen when it was simply not recorded.
    if recording.get("truncated"):
        limit_ms = frames[-1]["elapsed_ms"] if frames else 0
    else:
        limit_ms = (recording.get("started_ms") or 0) + recording.get("max_seconds", RECORD_MAX_SECONDS) * 1000
    unchanged = []
    for step in steps:
        if not step.get("input") or "end_ms" not in step or step["start_ms"] >= limit_ms:
            continue
        start, end = step["start_ms"], step["end_ms"] + INPUT_SETTLE_MS
        before = [i for i, frame in enumerate(frames) if frame["elapsed_ms"] <= start]
        during = [i for i, frame in enumerate(frames) if start < frame["elapsed_ms"] <= end]
        if not before:
            continue
        changes = [mad(before[-1], i) for i in during]
        largest = max((value for value in changes if value is not None), default=0.0)
        if largest < UNCHANGED_MAD:
            unchanged.append(dict(step_index=step["index"], label=step["label"], start_ms=start, end_ms=end,
                                  frames=[frames[before[-1]]["file"], *[frames[i]["file"] for i in during[-1:]]],
                                  new_frames=len(during), max_mad=round(largest, 3),
                                  expected_unchanged=step.get("expect_unchanged", False)))
    return {"method": "luma_mad_128x72", "frame_count": len(frames), "duration_ms": recording.get("duration_ms", 0),
            "thresholds": dict(unchanged=UNCHANGED_MAD, flicker_high=FLICKER_HIGH_MAD, flicker_return=FLICKER_RETURN_MAD,
                               jump=round(jump_threshold, 3)),
            "differences": series[-RECORD_MAX_FRAMES:],
            "unchanged_inputs": unchanged[:MAX_FACT_ITEMS], "flicker": flicker[:MAX_FACT_ITEMS],
            "jumps": jumps[:MAX_FACT_ITEMS], "raf": recording.get("raf"),
            "truncated": recording.get("truncated", False),
            "limitation": "录制仅保存画面有变化的合成帧，并按每秒上限节流；差值是像素事实，不判断动画好坏，也不能证明手感或音画同步。"}


def facts_summary(facts: dict) -> dict:
    """Compact form for model-facing tool output."""
    raf = facts.get("raf") or {}
    return {"frames": facts["frame_count"], "duration_ms": facts["duration_ms"], "truncated": facts["truncated"],
            "unchanged_inputs": [{key: item[key] for key in ("step_index", "label", "expected_unchanged")}
                                 for item in facts["unchanged_inputs"]],
            "flicker": [{key: item[key] for key in ("start_ms", "end_ms", "step_index")} for item in facts["flicker"]],
            "jumps": [{key: item[key] for key in ("start_ms", "end_ms", "step_index", "mad")} for item in facts["jumps"]],
            "raf": {key: raf[key] for key in ("sample_count", "p95_frame_ms", "max_frame_ms", "long_frame_count") if key in raf}}


def select_review_frames(frames, facts, limit=MAX_TEMPORAL_REVIEW_FRAMES, priority=()):
    """Frames of open findings and flagged anomalies first, then uniform samples; returned in time order."""
    if len(frames) <= limit:
        return list(frames)
    index = {frame["file"]: i for i, frame in enumerate(frames)}
    flagged = [index[name] for name in dict.fromkeys(priority) if name in index]
    for group in ("flicker", "jumps", "unchanged_inputs"):
        for item in facts.get(group, []):
            for name in item.get("frames", []):
                if name in index and index[name] not in flagged:
                    flagged.append(index[name])
    chosen = set(flagged[:MAX_ANOMALY_FRAMES])
    remaining = limit - len(chosen)
    if remaining > 0:
        step = (len(frames) - 1) / max(1, remaining - 1) if remaining > 1 else 0
        for k in range(remaining):
            chosen.add(round(k * step) if remaining > 1 else len(frames) - 1)
    position = 0
    while len(chosen) < limit and position < len(frames):
        chosen.add(position)
        position += 1
    return [frames[i] for i in sorted(chosen)[:limit]]
