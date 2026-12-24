"""File dependencies observed by opt-in Chromium replays."""
import asyncio
import hashlib
import json
from pathlib import PurePosixPath
import re
from collections import Counter
from threading import Lock
from urllib.parse import unquote, urlsplit

from .history import manifest_revision
from .storage import IGNORED_DIRS
from .web_artifact import DSL_ENTRY, DSL_WEB


# Unknown formats, HTML, stylesheets, DSL sources and data/configuration files are global.
LOCAL_EXTENSIONS = frozenset(".js .mjs .png .jpg .jpeg .webp .gif .svg .ico .avif .bmp .mp3 .wav .ogg "
                             ".m4a .mp4 .webm .woff .woff2 .ttf .otf .glb .gltf .bin".split())
SHARED = re.compile(r"(?:^|[/_.-])(?:shared|common|global|globals|config|settings|rules|tuning)(?:$|[/_.-])", re.I)
BUILD_RECEIPT = ".rj-generated.json"


def check_build_receipt(root, files):
    """The hidden rjc receipt changes on every build. Check its outputs before discounting that change."""
    for prefix in ("", DSL_WEB.as_posix() + "/"):
        key = prefix + BUILD_RECEIPT
        if key not in files:
            continue
        try:
            receipt = json.loads((root / key).read_bytes())
            outputs = receipt["files"]
            valid = (type(receipt.get("version")) is int and receipt["version"] == 1 and isinstance(outputs, dict)
                     and {"index.html", "src/main.js", "src/rj.js"} <= outputs.keys()
                     and all(prefix + name in files and files[prefix + name]["hash"] == digest
                             for name, digest in outputs.items()))
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            valid = False
        files[key]["verified_outputs"] = valid


class DependencyTrace:
    def __init__(self, files, *, sample_step=None):
        self.files = files
        self.sample_step = sample_step
        self.functions = Counter()
        self.blocks = {}
        self.requested = set()
        self.loaded = set()
        self.executed = set()
        self.issues = set()
        self.coverage_started = False
        self.documents = 0
        self._server_lock = Lock()
        self._served_files = set()
        self._bytes_matched = True

    def served(self, path, data):
        digest = hashlib.sha256(data).hexdigest()
        with self._server_lock:
            self._served_files.add(path)
            if digest != self.files.get(path, {}).get("hash"):
                self._bytes_matched = False

    def verified_load(self, path):
        with self._server_lock:
            return self._bytes_matched and path in self._served_files and path in self.requested and path in self.loaded

    def _path(self, origin, url):
        if not url or url.startswith(("about:", "data:")):
            return None
        parts = urlsplit(url)
        if f"{parts.scheme}://{parts.netloc}" != origin:
            self.issues.add("资源地址无法归属到游戏目录")
            return None
        relative = unquote(parts.path).lstrip("/") or "index.html"
        if (PurePosixPath(relative).as_posix() != relative or ".." in relative.split("/")
                or "\\" in relative or ":" in relative):
            self.issues.add("资源路径无法与工程清单核对")
            return None
        return relative

    def network(self, origin, method, params):
        if method == "Network.requestWillBeSent":
            if path := self._path(origin, params["request"]["url"]):
                self.requested.add(path)
                if not set(PurePosixPath(path).parts).isdisjoint(IGNORED_DIRS):
                    self.issues.add("场景请求了版本清单排除的目录")
                if params.get("type") == "Document":
                    self.documents += 1
                    if self.documents > 1:
                        self.issues.add("跨页面导航的覆盖率不完整")
        elif method == "Network.responseReceived":
            response = params["response"]
            path = self._path(origin, response["url"])
            if path and 200 <= response["status"] < 300:
                self.loaded.add(path)

    async def start(self, cdp):
        try:
            async with asyncio.timeout(3):
                await cdp.send("Profiler.enable")
                await cdp.send("Profiler.startPreciseCoverage", {"callCount": True, "detailed": self.sample_step is not None})
            self.coverage_started = True
        except (ValueError, OSError, TimeoutError):
            self.issues.add("浏览器未启用 JS 精确覆盖率")

    async def sample(self, cdp, *, keep_functions=False):
        """Taking precise coverage resets V8's counters. Retain the union for file-level reports."""
        if not self.coverage_started:
            raise ValueError("浏览器未启用 JS 精确覆盖率")
        async with asyncio.timeout(3):
            coverage = await cdp.send("Profiler.takePreciseCoverage")
        for script in coverage["result"]:
            if not any(r["count"] > 0 for f in script["functions"] for r in f["ranges"]):
                continue
            path = self._path(cdp.origin, script["url"])
            if not path:
                continue
            self.executed.add(path)
            if not keep_functions or not path.lower().endswith((".js", ".mjs", ".cjs")):
                continue
            for function in script["functions"]:
                # The outer range describes calls. Nested ranges override it for branches.
                ranges = function["ranges"]
                if ranges and ranges[0]["count"] > 0:
                    outer = ranges[0]
                    key = path, outer["startOffset"], outer["endOffset"]
                    self.functions[key] += outer["count"]
                    self.blocks.setdefault(key, []).append([
                        (block["startOffset"], block["endOffset"], block["count"]) for block in ranges[1:]])

    async def finish(self, cdp):
        if not self.coverage_started:
            return
        try:
            async with asyncio.timeout(3):
                await self.sample(cdp)
                await cdp.send("Profiler.stopPreciseCoverage")
        except (KeyError, TypeError, ValueError, OSError, TimeoutError):
            self.issues.add("浏览器未完成 JS 精确覆盖率采集")

    def report(self, entry):
        with self._server_lock:
            if not self._bytes_matched:
                self.issues.add("实际响应内容与回放开始时的文件清单不符")
            if self._served_files != self.loaded:
                self.issues.add("游戏服务器与浏览器记录的资源不一致")
        if entry not in self.loaded or not self.executed or not self.executed <= self.loaded <= self.requested:
            self.issues.add("网络记录与脚本覆盖率不完整")
        return dict(version=1, complete=not self.issues, issues=sorted(self.issues),
                    files=self.files, requested=sorted(self.requested), loaded=sorted(self.loaded),
                    executed_scripts=sorted(self.executed))


def _runtime_path(path, entry, before, current):
    """Only byte-identical copies can transfer a DSL source asset dependency to its served path."""
    if entry != DSL_ENTRY or path.startswith(DSL_WEB.as_posix() + "/"):
        return path
    if path.startswith("assets/"):
        target = f"{DSL_WEB.as_posix()}/{path}"
    elif path.startswith("native/web/"):
        target = f"{DSL_WEB.as_posix()}/src/native/{PurePosixPath(path).stem}.js"
    else:
        return None
    if all(files.get(target) == files[path] for files in (before, current)):
        return target
    return None


def dependency_impact(report, current):
    """A diagnostic for this scenario only. Every uncertain comparison requests a fresh run."""
    if (not isinstance(report, dict) or report.get("kind") != "standalone_playtest"
            or report.get("evidence_scope") != "standalone"):
        return dict(decision="rerun", scope="standalone", reason="缺少可核对的完整依赖记录")
    return dict(_compare_dependencies(report, current), scope="standalone")


def can_retry_inputs(report, current):
    """Only for a separately verified ordinary report. This never grants evidence reuse."""
    if (report.get("hint_source") != "ordinary" or report.get("entry") != "index.html"
            or report.get("evidence_scope") or report.get("preview_source") or report.get("standalone")
            or report.get("capture_environment", {}).get("dependency_trace") is not True
            or report.get("manifest_revision") != report.get("revision")):
        return False
    return _compare_dependencies(report, current)["decision"] == "unaffected"


def _compare_dependencies(report, current):
    fallback = dict(decision="rerun", reason="缺少可核对的完整依赖记录")
    trace = report.get("dependencies") or {}
    if (not isinstance(trace, dict) or trace.get("complete") is not True or trace.get("issues") != []
            or type(trace.get("version")) is not int or trace["version"] != 1):
        return fallback
    scenario = report.get("scenario")
    if report.get("ok") is not True or not isinstance(scenario, dict) or scenario.get("seed") is None:
        return {**fallback, "reason": "需要固定种子且已通过的场景"}
    try:
        before = trace["files"]
        if not isinstance(before, dict) or manifest_revision(before) != report["revision"]:
            return fallback
        fields = ("requested", "loaded", "executed_scripts")
        if any(not isinstance(trace.get(key), list) for key in fields):
            return fallback
        requested, loaded, scripts = (set(trace[key]) for key in fields)
        if (not scripts or report["entry"] != scenario.get("entry", "index.html") or report["entry"] not in loaded
                or not scripts <= loaded <= requested or not loaded <= before.keys()):
            return fallback
    except (AttributeError, KeyError, TypeError, ValueError):
        return fallback
    changed = sorted(path for path in before.keys() | current.keys() if before.get(path) != current.get(path))
    result = dict(changed_files=changed)
    dsl_receipt = (DSL_WEB / BUILD_RECEIPT).as_posix()
    if (dsl_receipt in before or dsl_receipt in current) and report["entry"] != DSL_ENTRY:
        return {**result, "decision": "rerun", "reason": "需要核对标准 DSL 网页入口"}
    receipt = dsl_receipt if report["entry"] == DSL_ENTRY else BUILD_RECEIPT
    if report["entry"] == DSL_ENTRY or receipt in before or receipt in current:
        if not all(files.get(receipt, {}).get("verified_outputs") is True for files in (before, current)):
            return {**result, "decision": "rerun", "reason": "DSL 构建清单与文件内容不符"}
    if not changed:
        return {**result, "decision": "unchanged", "reason": "文件版本相同"}
    global_files, affected = [], []
    for path in changed:
        if path == receipt:
            continue
        if path not in before or path not in current:
            global_files.append(path)
            continue
        runtime = _runtime_path(path, report["entry"], before, current)
        if runtime is None or SHARED.search(path) or PurePosixPath(path).suffix.lower() not in LOCAL_EXTENSIONS:
            global_files.append(path)
        elif runtime in requested or path in requested:
            affected.append(path)
    if global_files:
        return {**result, "decision": "rerun", "reason": "全局文件或文件清单变化", "matched_files": global_files}
    if affected:
        return {**result, "decision": "rerun", "reason": "场景请求过的文件变化", "matched_files": affected}
    return {**result, "decision": "unaffected", "reason": "改动均位于该次回放未请求的局部文件"}
