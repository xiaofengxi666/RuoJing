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


_HUNK_HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff_hunks(diff_text: str) -> list[dict]:
    """Parse a unified diff into structured hunks with 1-based line ranges and changed lines."""
    hunks: list[dict] = []
    current: dict | None = None
    for raw in (diff_text or "").splitlines():
        match = _HUNK_HEADER.match(raw)
        if match:
            if current is not None:
                hunks.append(current)
            current = {
                "old_start": int(match.group(1)),
                "old_count": int(match.group(2)) if match.group(2) is not None else 1,
                "new_start": int(match.group(3)),
                "new_count": int(match.group(4)) if match.group(4) is not None else 1,
                "added": [],
                "removed": [],
            }
            continue
        if current is None or raw.startswith(("--- ", "+++ ", "\\ ")):
            continue
        if raw.startswith("+"):
            current["added"].append(raw[1:])
        elif raw.startswith("-"):
            current["removed"].append(raw[1:])
    if current is not None:
        hunks.append(current)
    return hunks


def _record_fingerprints(task_records: list[dict]) -> list[tuple[dict, set[str], set[str]]]:
    indexed: list[tuple[dict, set[str], set[str]]] = []
    for record in task_records:
        added_lines: set[str] = set()
        removed_lines: set[str] = set()
        for hunk in parse_diff_hunks(record.get("diff") or ""):
            added_lines.update(line.strip() for line in hunk["added"] if line.strip())
            removed_lines.update(line.strip() for line in hunk["removed"] if line.strip())
        if added_lines or removed_lines:
            indexed.append((record, added_lines, removed_lines))
    return indexed


def attribute_file_hunks(baseline: str, current: str, task_records: list[dict] | None = None) -> list[dict]:
    """Compute baseline->current hunks and attribute each hunk to agent vs external edits."""
    records = list(task_records or ())
    old_lines = baseline.splitlines()
    new_lines = current.splitlines()
    if old_lines == new_lines:
        return []
    indexed = _record_fingerprints(records)
    matcher = difflib.SequenceMatcher(None, old_lines, new_lines)
    attributed: list[dict] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        removed = old_lines[i1:i2]
        added = new_lines[j1:j2]
        added_sig = {line.strip() for line in added if line.strip()}
        removed_sig = {line.strip() for line in removed if line.strip()}
        matched_record = None
        for record, rec_added, rec_removed in reversed(indexed):
            if (added_sig and added_sig <= rec_added) or (not added_sig and removed_sig and removed_sig <= rec_removed):
                matched_record = record
                break
        if matched_record is not None:
            source = "agent"
        elif records:
            source = "external_on_agent_file"
        else:
            source = "external"
        entry = {
            "op": tag,
            "old_start": i1 + 1,
            "old_count": i2 - i1,
            "new_start": j1 + 1,
            "new_count": j2 - j1,
            "added": added,
            "removed": removed,
            "source": source,
        }
        if matched_record is not None:
            entry["task_id"] = matched_record.get("task_id")
            entry["role"] = matched_record.get("role")
            entry["tool"] = matched_record.get("tool")
            entry["change_index"] = matched_record.get("index")
        attributed.append(entry)
    return attributed


def summarize_hunk_attribution(hunks: list[dict]) -> dict:
    """Aggregate agent vs external hunk and line counts."""
    agent_hunks = external_hunks = agent_added = external_added = 0
    by_role: dict[str, int] = {}
    for hunk in hunks:
        added_count = len(hunk.get("added") or ())
        if hunk.get("source") == "agent":
            agent_hunks += 1
            agent_added += added_count
            role = hunk.get("role") or "unknown"
            by_role[role] = by_role.get(role, 0) + 1
        else:
            external_hunks += 1
            external_added += added_count
    return {
        "total_hunks": len(hunks),
        "agent_hunks": agent_hunks,
        "external_hunks": external_hunks,
        "agent_lines_added": agent_added,
        "external_lines_added": external_added,
        "by_role": by_role,
    }


def summarize_task_hunks(records: dict, *, storage=None, pid: str | None = None) -> dict:
    """Summarize hunk counts, role attribution, and post-task external edits for a task's change log."""
    hunks: list[dict] = []
    last_revisions: dict[str, str | None] = {}
    for row in records.get("changes") or ():
        path = row.get("path")
        if isinstance(path, str) and path:
            last_revisions[path] = row.get("after_revision")
        if row.get("binary") or not row.get("diff"):
            continue
        for parsed in parse_diff_hunks(row["diff"]):
            hunks.append({
                "source": "agent",
                "role": row.get("role") or "unknown",
                "task_id": row.get("task_id"),
                "path": path,
                "added": parsed["added"],
                "removed": parsed["removed"],
            })
    externally_modified: list[str] = []
    if storage is not None and pid:
        try:
            live_root = filesystem_path(storage.game_dir(pid))
        except (KeyError, OSError, ValueError):
            live_root = None
        if live_root is not None:
            from .storage import safe_join
            for path, expected_rev in sorted(last_revisions.items()):
                try:
                    target = filesystem_path(safe_join(live_root, path))
                    current_rev = digest(target.read_bytes()) if target.is_file() else None
                except (OSError, ValueError):
                    continue
                if current_rev != expected_rev:
                    externally_modified.append(path)
    summary = summarize_hunk_attribution(hunks)
    return {
        **summary,
        "files_touched": len(last_revisions),
        "externally_modified_paths": externally_modified,
    }

