"""Durable, bounded diffs of individual Storage mutations attributed to a task.

The storage lock supplies exact before/after bytes. This never snapshots the
whole workspace across an await, so concurrent tasks cannot claim each other's
edits. External engine/MCP/Blender writes are outside this capture boundary.
"""
import difflib
import hashlib
import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import PurePosixPath

from .events import now
from .paths import filesystem_path

SINK = ContextVar("ruojing_game_change_sink", default=None)
MAX_SOURCE = 128_000
MAX_LINES = 4_000
MAX_DIFF = 24_000
MAX_RECORDS = 500
MAX_LOG_BYTES = 8 * 1024 * 1024


@contextmanager
def capture(sink):
    token = SINK.set(sink)
    try:
        yield
    finally:
        SINK.reset(token)


def notify(pid, path, before, after):
    if before != after and (sink := SINK.get()) is not None:
        sink(pid, path, before, after)


def digest(value):
    return hashlib.sha256(value).hexdigest() if value is not None else None


def make_change(path, before, after):
    from .storage import TEXT_SUFFIXES
    row = dict(path=path, status="added" if before is None else "deleted" if after is None else "modified",
               before_revision=digest(before), after_revision=digest(after),
               before_size=len(before or b""), after_size=len(after or b""), diff="", binary=False,
               truncated=False, reason=None)
    if PurePosixPath(path).suffix.lower() not in TEXT_SUFFIXES or any(b"\0" in value for value in (before or b"", after or b"")):
        row.update(binary=True, reason="binary")
        return row
    if max(row["before_size"], row["after_size"]) > MAX_SOURCE:
        row.update(truncated=True, reason="file_limit")
        return row
    try:
        old, new = (value.decode("utf-8") for value in (before or b"", after or b""))
    except UnicodeDecodeError:
        row.update(binary=True, reason="encoding")
        return row
    left, right = old.splitlines(keepends=True), new.splitlines(keepends=True)
    if max(len(left), len(right)) > MAX_LINES:
        row.update(truncated=True, reason="line_limit")
        return row
    pieces, length = [], 0
    for line in difflib.unified_diff(left, right, fromfile="a/" + path if before is not None else "/dev/null",
                                     tofile="b/" + path if after is not None else "/dev/null"):
        # Preserve the missing-final-newline distinction; a displayed patch must
        # not silently claim a line terminator that wasn't written.
        if not line.endswith("\n"):
            line += "\n\\ No newline at end of file\n"
        if length + len(line) > MAX_DIFF:
            pieces.append(line[:MAX_DIFF - length])
            row.update(truncated=True, reason="diff_limit")
            break
        pieces.append(line)
        length += len(line)
    row["diff"] = "".join(pieces)
    return row


def log_path(storage, pid, rid, tid):
    from .storage import safe_join
    # Run lookup is performed by the API, and internal contexts use persisted run
    # identities. Hash both IDs so neither can become a caller-controlled path.
    run_key = hashlib.sha256(rid.encode()).hexdigest()
    task_key = hashlib.sha256(tid.encode()).hexdigest()
    return filesystem_path(safe_join(storage.project_dir(pid), f"runtime/changes/{run_key}/{task_key}.jsonl"))


def valid_change(row):
    return (row.get("kind") == "change"
            and all(isinstance(row.get(key), str) for key in ("path", "diff", "at", "task_id"))
            and row.get("status") in {"added", "modified", "deleted"}
            and all(type(row.get(key)) is int and row[key] >= 0 for key in ("index", "before_size", "after_size"))
            and row["index"] > 0
            and all(type(row.get(key)) is bool for key in ("binary", "truncated"))
            and all(row.get(key) is None or isinstance(row[key], str)
                    for key in ("reason", "before_revision", "after_revision", "role", "tool", "call_key")))


def read_changes(storage, pid, rid, tid):
    path = log_path(storage, pid, rid, tid)
    rows, incomplete, limited = [], False, False
    if not path.is_file():
        return dict(changes=[], incomplete=False, limited=False)
    with path.open("rb") as stream:
        raw = stream.read(MAX_LOG_BYTES + 1)
    if len(raw) > MAX_LOG_BYTES:
        incomplete = True
        raw = raw[:MAX_LOG_BYTES]
    for line in raw.splitlines(keepends=True):
        if not line.endswith(b"\n"):
            incomplete = True
            continue
        try:
            row = json.loads(line)
            if row.get("kind") == "limit":
                limited = True
            elif valid_change(row) and row["task_id"] == tid and len(rows) < MAX_RECORDS:
                if row["index"] != (rows[-1]["index"] + 1 if rows else 1):
                    incomplete = True
                rows.append(row)
            else:
                incomplete = True
        except (ValueError, TypeError, AttributeError):
            incomplete = True
    return dict(changes=rows, incomplete=incomplete, limited=limited)


def net_changes(records):
    """Compare only the endpoints of each uninterrupted chain of task-owned writes."""
    by_path = {}
    for row in records["changes"]:
        by_path.setdefault(row["path"], []).append(row)
    result = []
    for path, rows in by_path.items():
        before = rows[0].get("before_revision")
        after = rows[-1].get("after_revision")
        complete = not (records["incomplete"] or records["limited"])
        previous = before
        for row in rows:
            start, end = row.get("before_revision"), row.get("after_revision")
            if (row["truncated"] or previous != start or "before_revision" not in row or "after_revision" not in row
                    or (start is None) != (row["status"] == "added")
                    or (end is None) != (row["status"] == "deleted")
                    or any(not re.fullmatch(r"[0-9a-f]{64}", rev) for rev in (start, end) if rev is not None)):
                complete = False
                break
            previous = end
        if not complete:
            status = "needs_review"
        elif before == after:
            status = "temporary" if before is None else "restored"
        elif before is None:
            status = "added"
        elif after is None:
            status = "deleted"
        else:
            status = "modified"
        result.append(dict(path=path, status=status, operations=len(rows)))
    return result


def record_change(ctx, pid, path, before, after):
    if pid != ctx.project_id or not ctx.run_id or not ctx.task_id:
        return
    try:
        target = log_path(ctx.services.storage, pid, ctx.run_id, ctx.task_id)
        # Called inside Storage's RLock, including when dispatched by to_thread.
        saved = read_changes(ctx.services.storage, pid, ctx.run_id, ctx.task_id)
        if saved["limited"] or saved["incomplete"]:
            return
        row = {**make_change(path, before, after), "kind": "change", "at": now(),
               "index": len(saved["changes"]) + 1, "task_id": ctx.task_id, "role": ctx.role,
               "tool": ctx.active_tool, "call_key": ctx.active_call_key}
        data = (json.dumps(row, ensure_ascii=False) + "\n").encode("utf-8")
        current_size = target.stat().st_size if target.exists() else 0
        if len(saved["changes"]) >= MAX_RECORDS or current_size + len(data) > MAX_LOG_BYTES - 100:
            data = b'{"kind":"limit"}\n'
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("ab") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    except (OSError, ValueError) as error:
        # A diff recording failure must never invite replaying a completed write.
        ctx.emit("log", {"level": "warning", "message": f"文件修改已执行，但任务差异未能保存：{type(error).__name__}"})
