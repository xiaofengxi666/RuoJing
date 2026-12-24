"""Bounded observations of the browser's input and gameplay intervals."""
import asyncio
import contextlib
import hashlib
import math
import os
import platform
import tempfile
import time
from pathlib import Path


FRAMING_PROBE = """ids => {
  const width = innerWidth, height = innerHeight;
  const targets = ids.map(id => {
    const unknown = reason => ({id, status: 'unknown', reason});
    try {
      if (typeof window.__ruojingFraming !== 'function') return unknown('未接入取景观测');
      const points = window.__ruojingFraming(id);
      if (points == null) return unknown('目标不可测');
      if (points instanceof Promise) {
        points.catch(() => {});
        return unknown('需要同步取景观测');
      }
      if (!Array.isArray(points) || !points.length || points.length > 256) return unknown('需要 1–256 个投影点');
      const low = [Infinity, Infinity, Infinity], high = [-Infinity, -Infinity, -Infinity];
      for (let index = 0; index < points.length; index++) {
        const point = points[index];
        if (!Array.isArray(point) || point.length !== 3) return unknown('投影点需要三个坐标');
        for (let axis = 0; axis < 3; axis++) {
          const value = point[axis];
          if (!Number.isFinite(value) || Math.abs(value) > 1e9) return unknown('投影坐标无效');
          low[axis] = Math.min(low[axis], value);
          high[axis] = Math.max(high[axis], value);
        }
      }
      const outside = low.some((value, axis) => value > 1 || high[axis] < -1);
      const clipped = low.some((value, axis) => value < -1 || high[axis] > 1);
      const edge = low[0] < -0.9 || high[0] > 0.9 || low[1] < -0.9 || high[1] > 0.9;
      const status = outside ? 'outside' : clipped ? 'clipped' : edge ? 'edge' : 'safe';
      const pixel = (coord, span) => Number(((1 + coord) * span / 2).toFixed(1));
      return {id, status, points: points.length, depth: [low[2], high[2]],
        bounds_px: [pixel(low[0], width), pixel(-high[1], height), pixel(high[0], width), pixel(-low[1], height)]};
    } catch { return unknown('取景观测异常'); }
  });
  return {width, height, targets};
}"""


FRAME_START = """(() => {
  const samples=[], intervals=[];
  const timings=globalThis.__measureLabInputs ? [] : null;
  let previous=null, running=true, current=null, frame=0, taskCount=0, taskMax=0, taskStep=null, taskStart=null;
  if(timings){
    const mark=e=>{
      if(!e.isTrusted || !current || current.events.length>=4 || e.repeat) return;
      current.events.push([e.type,performance.now(),current.frames.length]);
    };
    for(const type of ['keydown','keyup','click']){
      window.addEventListener(type,mark,{capture:true,passive:true});
    }
  }
  const layouts=[];
  const supported=globalThis.PerformanceObserver?.supportedEntryTypes?.includes('longtask') === true;
  const collect=entries=>{for(const entry of entries){
    const at=entry.startTime;
    const interval=current && at>=current.from ? current : intervals.find(i=>at>=i.from && at<=i.to);
    if(interval){
      ++taskCount;
      if(entry.duration>taskMax){taskMax=entry.duration;taskStep=interval.step;taskStart=at;}
    }
  }};
  const observer=supported ? new PerformanceObserver(list=>collect(list.getEntries())) : null;
  observer?.observe({type:'longtask'});
  const collectLayouts=entries=>{
    for(const entry of entries){
      for(const script of entry.scripts){
        const ms=script.forcedStyleAndLayoutDuration;
        if(ms>0 && layouts.length<128) layouts.push({start:script.startTime,end:script.startTime+script.duration,ms});
      }
    }
  };
  const layoutObserver=globalThis.PerformanceObserver?.supportedEntryTypes?.includes('long-animation-frame')
    ? new PerformanceObserver(list=>collectLayouts(list.getEntries())) : null;
  layoutObserver?.observe({type:'long-animation-frame'});
  const tick=t=>{if(!running)return;if(current){
    if(timings && current.frames.length<1200) current.frames.push(performance.now());
    if(previous!==null){samples.push(t-previous);if(samples.length>300)samples.shift();}
    previous=t;
  }frame=requestAnimationFrame(tick);};
  frame=requestAnimationFrame(tick);
  globalThis.__ruojingFrameInterval=(active,step)=>{
    if(active){
      current={from:performance.now(),step};previous=null;
      if(timings){current.events=[];current.frames=[];timings.push(current);}
    }
    else if(current){current.to=performance.now();intervals.push(current);current=null;}
  };
  globalThis.__ruojingFrameCount=()=>samples.length;
  globalThis.__ruojingFrameSample=()=>{
    running=false;cancelAnimationFrame(frame);
    if(observer){collect(observer.takeRecords());observer.disconnect();}
    if(layoutObserver){collectLayouts(layoutObserver.takeRecords());layoutObserver.disconnect();}
    // Nested script entries can overlap. Report the largest single measured interval.
    const inTask=(start,end)=>taskStart!==null && start>=taskStart && end<=taskStart+taskMax+1;
    const forced=layouts.reduce((max,script)=>inTask(script.start,script.end) ? Math.max(max,script.ms) : max,0);
    const audio=performance.getEntriesByName('ruojing.synth.context','measure').slice(0,16).reduce((max,entry)=>
      inTask(entry.startTime,entry.startTime+entry.duration) ? Math.max(max,entry.duration) : max,0);
    return {samples,timings,long_task_count:supported ? taskCount : null,max_long_task_ms:supported ? taskMax : null,
            first_contentful_paint_ms:performance.getEntriesByName('first-contentful-paint','paint')[0]?.startTime,
            bootstrap_ready_ms:performance.getEntriesByName('ruojing.bootstrap.ready','mark')[0]?.startTime,
            max_long_task_step:taskStep,max_long_task_forced_layout_ms:forced,max_long_task_audio_context_ms:audio};
  };
  return true;
})()"""
METRICS = ("JSHeapUsedSize", "JSHeapTotalSize", "TaskDuration", "ScriptDuration", "LayoutCount", "RecalcStyleCount")
PROBE_TIMEOUT_SECONDS = 3


def frame_statistics(samples):
    values = [float(value) for value in samples[-300:] if type(value) in (int, float) and math.isfinite(value) and value >= 0]
    if not values:
        return {"sample_count": 0, "sufficient_sample": False}
    ordered = sorted(values)
    return dict(sample_count=len(values), sufficient_sample=len(values) >= 60,
                avg_frame_ms=round(sum(values) / len(values), 3),
                p50_frame_ms=round(ordered[math.ceil(len(ordered) * .50) - 1], 3),
                p95_frame_ms=round(ordered[math.ceil(len(ordered) * .95) - 1], 3),
                max_frame_ms=round(ordered[-1], 3),
                long_frames=sum(value > 50 for value in values), long_frame_definition_ms=50)


def input_intervals(intervals, observed):
    """Diagnostic browser-clock deltas. Never convert a rendered frame into a game tick."""
    rows = []
    if not isinstance(intervals, list):
        return rows
    for item in intervals:
        if not isinstance(item, dict):
            continue
        step, events, frames = item.get("step"), item.get("events"), item.get("frames")
        if (type(step) is not int or step not in observed or not isinstance(frames, list) or len(frames) >= 1200
                or not isinstance(events, list) or len(events) not in (1, 2)
                or not all(isinstance(e, list) and len(e) == 3 for e in events)):
            continue
        if [e[0] for e in events] not in (["keydown", "keyup"], ["click"]):
            continue
        sample = observed[step]
        _, down, first = events[0]
        _, up, last = events[-1]
        times = (item.get("from"), down, up, sample, item.get("to"), *frames)
        if (not all(type(t) in (float, int) and math.isfinite(t) for t in times)
                or not item["from"] <= down <= up <= sample <= item["to"]
                or type(first) is not int or type(last) is not int or not 0 <= first <= last <= len(frames)):
            continue
        row = dict(step=step, action="key" if len(events) == 2 else "click",
                   dispatch_ms=round(down - item["from"], 2), sample_ms=round(sample - down, 2),
                   frames=sum(t <= sample for t in frames[first:]))
        if len(events) == 2:
            row.update(hold_ms=round(up - down, 2), held_frames=last - first, release_to_sample_ms=round(sample - up, 2))
        rows.append(row)
    return rows


class PerformanceProbe:
    def __init__(self, cdp):
        self.cdp = cdp
        self.context = None
        self.input_samples = {}
        self.measure_inputs = False
        self.before = {}
        self.report = dict(mode="diagnostic_only", available=False, gpu="unverified",
            note="帧与长任务只采样操作和等待区段。首屏绘制、游戏初始化单列；开始响应从输入算到断言值首次变化。请在同机、同浏览器、同场景及种子下比较。",
            environment=dict(platform=platform.system(), architecture=platform.machine(),
                host_id=hashlib.sha256(platform.node().encode()).hexdigest()[:12], rendering="headless_browser_default"))

    async def _metrics(self):
        response = await self.cdp.send("Performance.getMetrics")
        return {entry["name"]: entry["value"] for entry in response.get("metrics", [])
                if entry.get("name") in METRICS and type(entry.get("value")) in (float, int) and math.isfinite(entry["value"])}

    async def start(self):
        try:
            async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                version = await self.cdp.send("Browser.getVersion", session=False)
                self.report["environment"]["browser"] = version.get("product", "unknown")
                await self.cdp.send("Performance.enable")
                self.before = await self._metrics()
                tree = await self.cdp.send("Page.getFrameTree")
                world = await self.cdp.send("Page.createIsolatedWorld", {
                    "frameId": tree["frameTree"]["frame"]["id"], "worldName": "ruojing-performance"})
                self.context = world["executionContextId"]
                source = "globalThis.__measureLabInputs=true;" + FRAME_START if self.measure_inputs else FRAME_START
                response = await self.cdp.send("Runtime.evaluate", {"expression": source, "contextId": self.context})
                if response.get("exceptionDetails"):
                    raise ValueError("帧采样初始化失败")
                self.report["available"] = True
        except Exception as error:
            self.report["error"] = str(error)[:300] or "性能采样初始化超时"

    async def interval(self, active, step=None):
        if self.report["available"]:
            try:
                async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                    await self.cdp.send("Runtime.evaluate", {
                        "expression": f"globalThis.__ruojingFrameInterval({str(active).lower()},{'null' if step is None else step})",
                        "contextId": self.context,
                    })
            except (ValueError, OSError, TimeoutError) as error:
                self.report.update(available=False, error=str(error)[:300] or "无法记录性能采样区段")

    async def sample_peak(self, budget_ms, step=None):
        """Only called on an independent replay stopped at its peak gameplay step."""
        if not self.report["available"] or budget_ms <= 0:
            return
        await self.interval(True, step)
        deadline = time.monotonic() + min(2.5, budget_ms / 1000)
        try:
            while time.monotonic() < deadline:
                result = await self.cdp.send("Runtime.evaluate", {"expression": "__ruojingFrameCount()",
                                              "contextId": self.context, "returnByValue": True})
                if result.get("result", {}).get("value", 0) >= 60:
                    break
                await asyncio.sleep(.05)
        finally:
            await self.interval(False)

    async def finish(self):
        if not self.report["available"]:
            return self.report
        try:
            async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                response = await self.cdp.send("Runtime.evaluate", {"expression": "globalThis.__ruojingFrameSample()",
                    "contextId": self.context, "returnByValue": True})
                sample = response.get("result", {}).get("value")
                if not isinstance(sample, dict) or not isinstance(sample.get("samples"), list):
                    raise ValueError("帧采样上下文不可用")
                self.report["frames"] = frame_statistics(sample["samples"])
                if self.measure_inputs and sample.get("timings"):
                    self.report["input_intervals"] = input_intervals(sample["timings"], self.input_samples)
                self.report["long_task_count"] = sample["long_task_count"]
                self.report["max_long_task_ms"] = sample["max_long_task_ms"]
                for key in ("first_contentful_paint_ms", "bootstrap_ready_ms"):
                    if type(sample.get(key)) in (int, float) and math.isfinite(sample[key]) and sample[key] >= 0:
                        self.report[key] = round(sample[key], 1)
                if type(sample.get("max_long_task_step")) is int:
                    self.report["max_long_task_step"] = sample["max_long_task_step"]
                if sample.get("max_long_task_forced_layout_ms", 0) > 0:
                    self.report["max_long_task_forced_layout_ms"] = sample["max_long_task_forced_layout_ms"]
                if sample.get("max_long_task_audio_context_ms", 0) > 0:
                    self.report["max_long_task_audio_context_ms"] = round(sample["max_long_task_audio_context_ms"], 1)
                after = await self._metrics()
                self.report["metrics"] = {key: after[key] for key in after if key.startswith("JSHeap")}
                self.report["metric_deltas"] = {key: max(0, after[key] - self.before[key]) for key in after
                    if key in self.before and not key.startswith("JSHeap")}
        except Exception as error:
            self.report.update(available=False, error=str(error)[:300] or "性能采样结束超时")
        return self.report


def directory_usage(path: Path, *, limit=10000):
    count = size = visited = 0
    errors = []
    for directory, dirs, files in os.walk(path, followlinks=False, onerror=lambda error: errors.append(type(error).__name__)):
        folder = Path(directory)
        visited += 1
        if visited > limit:
            return dict(files=count, bytes=size, truncated=True, errors=sorted(set(errors)))
        dirs[:] = [name for name in dirs if not (folder / name).is_symlink()
                   and not getattr(folder / name, "is_junction", lambda: False)()]
        for name in files:
            visited += 1
            if visited > limit:
                return dict(files=count, bytes=size, truncated=True, errors=sorted(set(errors)))
            item = folder / name
            if item.is_symlink():
                continue
            try:
                size += item.stat().st_size
                count += 1
            except OSError as error:
                errors.append(type(error).__name__)
            if count >= limit:
                return dict(files=count, bytes=size, truncated=True, errors=sorted(set(errors)))
    return dict(files=count, bytes=size, truncated=False, errors=sorted(set(errors)))


@contextlib.contextmanager
def tracked_profile(result, *, directory=None):
    temporary = tempfile.TemporaryDirectory(prefix="ruojing-play-", dir=directory, ignore_cleanup_errors=True)
    path = Path(temporary.name)
    try:
        yield str(path)
    finally:
        cleanup = dict(profile=path.name, removed=False)
        try:
            temporary.cleanup()
        except OSError as error:
            cleanup["error"] = type(error).__name__
        cleanup["removed"] = not path.exists()
        if not cleanup["removed"]:
            cleanup.update(directory_usage(path))
            cleanup.setdefault("error", "临时浏览器配置目录仍存在，可能仍被进程占用")
        result["profile_cleanup"] = cleanup


def profile_inventory(root: Path | None = None, *, limit=200):
    root = root or Path(tempfile.gettempdir())
    if not root.is_dir():
        raise ValueError("临时目录统计路径不存在或不是目录")
    entries = []
    for path in sorted(root.glob("ruojing-play-*")):
        if not path.is_dir() or path.is_symlink() or getattr(path, "is_junction", lambda: False)():
            continue
        try:
            entries.append(dict(profile=path.name, age_seconds=round(max(0, time.time() - path.stat().st_mtime)),
                                **directory_usage(path)))
        except OSError as error:
            entries.append(dict(profile=path.name, error=type(error).__name__))
        if len(entries) == limit:
            break
    return dict(profiles=entries, count=len(entries), truncated=len(entries) == limit,
                bytes=sum(entry.get("bytes", 0) for entry in entries),
                note="只读统计；匹配目录可能属于活跃浏览器，不能据此认定为垃圾或删除。")
