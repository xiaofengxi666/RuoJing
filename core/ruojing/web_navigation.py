"""Resolve JS/TS positions in a bounded, read-only snapshot of the current game."""
import asyncio
import hashlib
import json
import logging
from collections import OrderedDict
from concurrent.futures import Future
from pathlib import Path
from threading import Lock
from time import perf_counter

from .code_view import MAX_SCAN_BYTES, MAX_SCAN_FILES, _walk_files
from .config import find_executable
from .engines.base import run_process
from .engines.web_bundle import bundled_node
from .paths import filesystem_path, sensitive_project_file

SCRIPT_TYPES = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts", ".jsx", ".tsx")
SOURCE_LIMIT = 2_000_000
SCRIPT = Path(__file__).with_name("engines") / "scripts" / "web_navigation.cjs"
_LOG = logging.getLogger(__name__)
_CACHE_ENTRIES = 64
_MAX_ENTRY_BYTES = 256 * 1024
_cache: OrderedDict[bytes, bytes] = OrderedDict()
_pending: dict[bytes, Future] = {}
_lock = Lock()


def _runtime(settings):
    node = bundled_node() or find_executable(settings.get("engines.node_path", ""), "NODE", ["node"])
    if node:
        base = Path(__file__).resolve().parents[2]
        for folder in (base / "node", base / "web"):
            compiler = folder / "node_modules/typescript/lib/typescript.js"
            if compiler.is_file():
                return node, compiler
    return None


def _snapshot(root, allowed, *, suffixes=SCRIPT_TYPES, source_hash=None):
    root = filesystem_path(root)
    files = {}
    remaining = SOURCE_LIMIT
    paths = _walk_files(root, suffixes, limit=MAX_SCAN_FILES + 1)
    if len(paths) > MAX_SCAN_FILES:
        return None
    for path in paths:
        name = path.relative_to(root).as_posix()
        if sensitive_project_file(name) or not allowed(name):
            continue
        limit = min(remaining, MAX_SCAN_BYTES)
        with path.open("rb") as stream:
            data = stream.read(limit + 1)
        if len(data) > limit or b"\0" in data:
            return None
        remaining -= len(data)
        if source_hash is not None:
            source_hash.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
        files[name] = data.decode("utf-8-sig")
    return files


async def _query(runtime, files, query):
    node, compiler = runtime
    data = json.dumps(dict(files=list(files.items()), query=query), ensure_ascii=False).encode()
    code, output = await run_process([node, "--max-old-space-size=256", str(SCRIPT), str(compiler)],
                                     timeout=8, input=data)
    if code:
        return {"unavailable": "本地语义查询未完成"}
    return json.loads(output)


def _analysis_key(runtime, root, scope, source_digest, query):
    """Cover the authorized input bytes, inline locations, toolchain and full request."""
    node, compiler = map(Path, runtime)
    stat = node.stat()
    identity = (str(root.resolve()), scope, str(node), stat.st_mtime_ns, stat.st_size, str(compiler), query)
    digest = hashlib.sha256(json.dumps(identity, ensure_ascii=False, allow_nan=False).encode())
    digest.update(source_digest)
    for path in (compiler, SCRIPT, SCRIPT.with_name("tuning_impact.cjs"), SCRIPT.with_name("world_bindings.cjs"),
                 SCRIPT.with_name("tuning_forecast.cjs")):
        with path.open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.digest()


async def cached_analysis(runtime, root, scope, source_digest, files, impact):
    """Share only static analysis. Never retain permissions, source text, reports or decisions."""
    query = dict(impact=impact)
    started = perf_counter()
    key = await asyncio.to_thread(_analysis_key, runtime, root, scope, source_digest, query)
    ready = perf_counter()
    with _lock:
        cached = _cache.get(key)
        if cached is not None:
            _cache.move_to_end(key)
        pending = _pending.get(key)
        leader = cached is None and pending is None
        if leader:
            pending = _pending[key] = Future()
    try:
        if cached is not None:
            return json.loads(cached)
        if not leader:
            # A cancelled waiter must not cancel the shared computation, even across event loops.
            return json.loads(await asyncio.shield(asyncio.wrap_future(pending)))
        result = await _query(runtime, files, query)
        encoded = json.dumps(result, allow_nan=False).encode()
        if "forecast" in impact:
            fields = ("rows",)
        elif "world" in impact:
            fields = ("sites",)
        else:
            fields = ("parameters", "constants") if "catalog" in impact else ("reads",)
        if (len(encoded) <= _MAX_ENTRY_BYTES and isinstance(result, dict)
                and not {"unavailable", "error", "invalid"}.intersection(result)
                and all(isinstance(result.get(name), list) for name in (*fields, "warnings"))):
            with _lock:
                _cache[key] = encoded
                while len(_cache) > _CACHE_ENTRIES:
                    _cache.popitem(last=False)
        pending.set_result(encoded)
        return result
    except BaseException as error:
        if leader:
            pending.set_exception(error)
        raise
    finally:
        if leader:
            with _lock:
                _pending.pop(key, None)
        _LOG.debug("static analysis %s fingerprint_ms=%.1f query_ms=%.1f",
                   "miss" if leader else "hit" if cached is not None else "shared",
                   (ready - started) * 1000, (perf_counter() - ready) * 1000)


async def describe_functions(settings, root, active, idle, field, step):
    """Map V8 UTF-16 spans to real function syntax in the exact files served by a replay."""
    runtime = _runtime(settings)
    if not runtime:
        raise ValueError("未找到本地 Node.js 或 TypeScript 语言服务，无法解析函数。")
    files = await asyncio.to_thread(_snapshot, root, lambda _: True)
    if not files:
        raise ValueError("当前工程缺少可分析的独立脚本，或源码超出单次语义查询范围。")
    points = []
    for key, count in active.functions.items():
        if key[0] not in files:
            continue
        # A background tick can contain a conditional write specific to the input.
        # If every block ran while idle, there is no such contrast to investigate.
        controls = idle.blocks.get(key, [])
        if any(all(block[2] for block in group) for group in controls):
            continue
        points.append([*key, count, active.blocks[key], idle.functions[key], controls])
    if len(points) > 2000:
        raise ValueError("本步执行的函数过多，请选择更短的操作。")
    inputs = [step.action]
    if step.hold and step.action != "key":
        inputs.append("key")
    result = await _query(runtime, files, dict(ranges=points, field=field, inputs=inputs))
    if "unavailable" in result:
        raise ValueError(result["unavailable"])
    return result


async def navigate(ctx, args, *, references):
    """Position queries never register read versions or enable a future edit."""
    from .runtime.permissions import evaluate

    if ctx.project["engine"] != "web" or not args.path.lower().endswith(SCRIPT_TYPES):
        return {"unavailable": "仅 Web 工程的 JS/TS 文件支持按位置查询"}
    runtime = _runtime(ctx.services.settings)
    if not runtime:
        return {"unavailable": "本机缺少 Node.js 或 TypeScript 语言服务"}
    store = ctx.services.storage
    root = store.game_dir(ctx.project_id)

    def allowed(path):
        return evaluate(ctx, "read_file", {"path": path}).action == "allow"

    try:
        files = await asyncio.to_thread(_snapshot, root, allowed)
        if files is None:
            return {"unavailable": "源码超出单次语义查询范围"}
        if args.path not in files:
            return {"error": "未找到可读取的源码，请核对工程相对路径及大小写。"}
        return await _query(runtime, files, {**args.model_dump(), "references": references})
    except (OSError, ValueError, TimeoutError):
        return {"unavailable": "无法读取源码或解析语义结果"}
