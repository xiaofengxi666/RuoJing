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


FRAME_START = """(() => {
  const samples=[], intervals=[]; let previous=null, running=true, start=null, frame=0, taskCount=0, taskMax=0;
  const supported=globalThis.PerformanceObserver?.supportedEntryTypes?.includes('longtask') === true;
  const collect=entries=>{for(const entry of entries){
    const at=entry.startTime;
    if((start!==null && at>=start)||intervals.some(([from,to])=>at>=from&&at<=to)){
      ++taskCount; taskMax=Math.max(taskMax,entry.duration);
    }
  }};
  const observer=supported ? new PerformanceObserver(list=>collect(list.getEntries())) : null;
  observer?.observe({type:'longtask'});
  const tick=t=>{if(!running)return;if(start!==null){
    if(previous!==null){samples.push(t-previous);if(samples.length>300)samples.shift();}
    previous=t;
  }frame=requestAnimationFrame(tick);};
  frame=requestAnimationFrame(tick);
  globalThis.__ruojingFrameInterval=active=>{
    if(active){start=performance.now();previous=null;}
    else if(start!==null){intervals.push([start,performance.now()]);start=null;}
  };
  globalThis.__ruojingFrameSample=()=>{
    running=false;cancelAnimationFrame(frame);
    if(observer){collect(observer.takeRecords());observer.disconnect();}
    return {samples,long_task_count:supported ? taskCount : null,max_long_task_ms:supported ? taskMax : null};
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


class PerformanceProbe:
    def __init__(self, cdp):
        self.cdp = cdp
        self.context = None
        self.before = {}
        self.report = dict(mode="diagnostic_only", available=False, gpu="unverified",
            note="只采样试玩操作与等待区段，排除首次加载、截图与自检。请在同机、同浏览器、同场景及种子下比较。",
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
                response = await self.cdp.send("Runtime.evaluate", {"expression": FRAME_START, "contextId": self.context})
                if response.get("exceptionDetails"):
                    raise ValueError("帧采样初始化失败")
                self.report["available"] = True
        except Exception as error:
            self.report["error"] = str(error)[:300] or "性能采样初始化超时"

    async def interval(self, active):
        if self.report["available"]:
            try:
                async with asyncio.timeout(PROBE_TIMEOUT_SECONDS):
                    await self.cdp.send("Runtime.evaluate", {
                        "expression": f"globalThis.__ruojingFrameInterval({str(active).lower()})",
                        "contextId": self.context,
                    })
            except (ValueError, OSError, TimeoutError) as error:
                self.report.update(available=False, error=str(error)[:300] or "无法记录性能采样区段")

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
                self.report["long_task_count"] = sample["long_task_count"]
                self.report["max_long_task_ms"] = sample["max_long_task_ms"]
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
