"""Plan numeric DSL edits against source bytes and commit a compiled batch atomically."""
import difflib
import json
from dataclasses import dataclass
from pathlib import PurePosixPath

from .engines import base
from .preview import ordinary_file
from .storage import FileConflictError, content_revision

TARGET = r"^[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*(\.[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*)?$"


class PropertyError(ValueError):
    def __init__(self, message, code="DSL_CHECK_FAILED"):
        super().__init__(message)
        self.code = code


def read_sources(storage, pid):
    root = storage.game_dir(pid)
    sources = {}
    for path in sorted(root.iterdir()):
        if path.name.endswith((".rj", ".rj.ts")):
            ordinary_file(root, path.name)
            sources[path.name] = storage.read_game_bytes_snapshot(pid, path.name)[0]
    return sources


async def run_source_command(engine, root, command, sources, **arguments):
    cmd = engine.compiler_cmd()
    if not cmd:
        raise PropertyError("未找到 Node 或 DSL 编译器", "DSL_COMPILER_MISSING")
    inputs = [{"path": name, "source": data.decode("utf-8")} for name, data in sources.items()]
    code, log = await base.run_process([*cmd, command], cwd=root, timeout=60,
                                       input=json.dumps(dict(inputs=inputs, **arguments)).encode())
    try:
        result = json.loads(log)
        if code or result["ok"] is not True:
            message = result.get("error") or "\n".join(base.format_diagnostic(d) for d in result.get("diagnostics", [])[:15])
            raise PropertyError(message or "候选源码未通过编译", "DSL_EDIT_REJECTED")
        return result
    except (json.JSONDecodeError, KeyError, TypeError, AttributeError) as error:
        raise PropertyError("编译器未返回有效结果，请检查 DSL 编译器版本") from error


async def property_values(engine, storage, pid):
    with storage._lock:
        revision = storage.source_revision(pid)
        sources = read_sources(storage, pid)
    result = await run_source_command(engine, storage.game_dir(pid), "properties", sources)
    if storage.source_revision(pid) != revision:
        raise FileConflictError("读取 DSL 属性期间源码已改变，请重新读取")
    return result["properties"]


@dataclass
class PropertyPlan:
    revision: str
    files: list[tuple[str, bytes, bytes]]

    def commit(self, storage, pid, *, apply):
        with storage._lock:
            if storage.source_revision(pid) != self.revision:
                raise FileConflictError("编辑期间源码已改变，未写入；请重新读取源码核对当前值后再试")
            if apply:
                storage.apply_game_changes(pid, [(name, after, content_revision(before))
                                                 for name, before, after in self.files], [])
            return storage.source_revision(pid)

    def diff(self):
        return "\n".join(line for name, before, after in self.files
                         for line in difflib.unified_diff(before.decode().splitlines(), after.decode().splitlines(),
                                                         fromfile=name, tofile=name, n=1, lineterm=""))


async def plan_edits(engine, storage, pid, edits, source_revision=None):
    with storage._lock:
        revision = storage.source_revision(pid)
        if source_revision not in (None, revision):
            raise FileConflictError("源码版本冲突，请重新 dsl_outline 后再编辑")
        sources = read_sources(storage, pid)
        natives = [PurePosixPath(name).stem for name in storage.revision_files(pid, authoring_only=True)
                   if PurePosixPath(name).parent == PurePosixPath("native/web") and name.endswith((".js", ".mjs"))]
    changed = await plan_source_edits(engine, storage.game_dir(pid), sources, edits, natives)
    return PropertyPlan(revision, changed)


async def plan_source_edits(engine, root, sources, edits, natives=()):
    """Compile edits against these exact bytes, including isolated search candidates."""
    result = await run_source_command(engine, root, "plan-edit", sources, natives=natives, edits=edits)
    try:
        files = result["files"]
        names = [item["path"] for item in files]
        if not 1 <= len(files) <= len(edits) or len(set(names)) != len(names):
            raise ValueError
        changed = []
        for item in files:
            name, changes = item["path"], item["edits"]
            before = after = sources[name]
            if not name.endswith(".rj") or not 1 <= len(changes) <= 2 * len(edits):
                raise ValueError
            limit = len(before)
            for edit in changes:
                start, old, new = edit["offset"], edit["before"].encode("ascii"), edit["after"].encode("ascii")
                end = start + len(old)
                if type(start) is not int or not 0 <= start < end <= limit or before[start:end] != old:
                    raise ValueError
                after = after[:start] + new + after[end:]
                limit = start
            changed.append((name, before, after))
        return changed
    except (ValueError, TypeError, AttributeError, KeyError) as error:
        raise PropertyError("编译器未返回有效编辑计划，未写入源码") from error
