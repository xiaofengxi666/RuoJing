"""Request-boundary guards: write-payload folding, tool-call repair, tag sanitization, and cache-friendly durable context.

All transforms operate on outbound request copies only; persisted session history
and rollout journals remain untouched.
"""
from __future__ import annotations

import json
import os
import re
from collections import deque
from typing import Any

from .context import STEERING_HEADER

PROVENANCE_KEY = "_provenance"
PROVENANCE_RUNTIME = "runtime"
WRITE_BLOCK_KEY = "_write_blocked"
DURABLE_CONTEXT_KEY = "_durable_context"

BLOCKED_WRITE_TOOLS = frozenset({"write_file", "edit_file", "patch_files"})

# Single source of truth for both rendering and write_file rejection so they cannot drift.
WRITE_ELISION_PLACEHOLDER_TEMPLATE = (
    "[已折叠被拦截或已覆盖的写入载荷：{tool}，约 {chars} 字符；"
    "原始参数保留在本地日志中。如需重写请先 read_file 核对当前文件。]"
)
_PLACEHOLDER_PATTERN = re.compile(
    r"^\s*"
    + re.escape(WRITE_ELISION_PLACEHOLDER_TEMPLATE)
    .replace(re.escape("{tool}"), r"[a-z][a-z0-9_]{0,39}")
    .replace(re.escape("{chars}"), r"[0-9]+")
    + r"\s*$"
)

_SYNTHETIC_TOOL_CALL_ID_PREFIX = "rj_tc_"
_SYNTHETIC_DANGLING_CONTENT = "工具结果缺失，不能确认是否执行或成功。请先核对实际状态，不要直接重复有副作用的操作。"

# Locked denylist of XML-like authority/injection tag names.
# Updating this set requires updating LOCKED_BLOCKED_TAG_COUNT in tests/test_request_guards.py.
BLOCKED_TAG_NAMES = frozenset({
    "system",
    "system-reminder",
    "system_reminder",
    "developer",
    "instruction",
    "instructions",
    "role",
    "memory",
    "current_date",
    "think",
    "analysis",
    "soul",
    "self_update",
    "durable_context_data",
    "durable_context_update",
    "active_goal",
    "tool_receipt_ledger",
    "runtime_notice",
    "acceptance_contract",
    "hook_reminder",
})

# Locked denylist of RuoJing internal plain-text authority markers.
# Updating this tuple requires updating LOCKED_BLOCKED_MARKER_COUNT in tests/test_request_guards.py.
BLOCKED_MARKERS = (
    "[运行时历史交接摘要请求]",
    "[工具回执账本]",
    "[运行状态]",
    "运行时检查提醒：",
    STEERING_HEADER,
    "收到并行同伴发给你的定向团队笔记（已自动送达，无需重复调用 read_notes 查询这些条目）：",
    "# 本次固定验收清单",
)

_TAG_NAME_GROUP = "|".join(sorted((re.escape(name) for name in BLOCKED_TAG_NAMES), key=len, reverse=True))
_BLOCKED_TAG_RE = re.compile(rf"<(/?)({_TAG_NAME_GROUP})(?=[\s/>])([^>]*)>", re.IGNORECASE)


def render_write_elision_placeholder(tool: str, chars: int) -> str:
    return WRITE_ELISION_PLACEHOLDER_TEMPLATE.format(tool=tool, chars=max(0, int(chars)))


def is_write_elision_placeholder(text: str | None) -> bool:
    """Whole-payload match: blocks imitating the folded placeholder while allowing quoting it in prose/code."""
    if not isinstance(text, str) or not text:
        return False
    return bool(_PLACEHOLDER_PATTERN.match(text))


def _fold_tool_arguments(tool_name: str, raw_args: str, *, min_chars: int) -> tuple[str, int]:
    if not isinstance(raw_args, str) or len(raw_args) < min_chars:
        return raw_args, 0
    try:
        parsed = json.loads(raw_args)
    except (ValueError, TypeError):
        return raw_args, 0
    if not isinstance(parsed, dict):
        return raw_args, 0
    saved = 0
    changed = False
    if tool_name == "write_file":
        content = parsed.get("content")
        if isinstance(content, str) and len(content) >= min_chars and not is_write_elision_placeholder(content):
            placeholder = render_write_elision_placeholder(tool_name, len(content))
            if len(placeholder) < len(content):
                parsed["content"] = placeholder
                saved += len(content) - len(placeholder)
                changed = True
    elif tool_name == "edit_file":
        for field in ("old", "new"):
            val = parsed.get(field)
            if isinstance(val, str) and len(val) >= min_chars and not is_write_elision_placeholder(val):
                placeholder = render_write_elision_placeholder(tool_name, len(val))
                if len(placeholder) < len(val):
                    parsed[field] = placeholder
                    saved += len(val) - len(placeholder)
                    changed = True
        edits = parsed.get("edits")
        if isinstance(edits, list):
            new_edits = []
            for op in edits:
                if not isinstance(op, dict):
                    new_edits.append(op)
                    continue
                op_copy = dict(op)
                for field in ("old", "new"):
                    val = op_copy.get(field)
                    if isinstance(val, str) and len(val) >= min_chars and not is_write_elision_placeholder(val):
                        placeholder = render_write_elision_placeholder(tool_name, len(val))
                        if len(placeholder) < len(val):
                            op_copy[field] = placeholder
                            saved += len(val) - len(placeholder)
                            changed = True
                new_edits.append(op_copy)
            if changed:
                parsed["edits"] = new_edits
    elif tool_name == "patch_files":
        files = parsed.get("files")
        if isinstance(files, list):
            new_files = []
            for entry in files:
                if not isinstance(entry, dict):
                    new_files.append(entry)
                    continue
                entry_copy = dict(entry)
                content = entry_copy.get("content")
                if isinstance(content, str) and len(content) >= min_chars and not is_write_elision_placeholder(content):
                    placeholder = render_write_elision_placeholder(tool_name, len(content))
                    if len(placeholder) < len(content):
                        entry_copy["content"] = placeholder
                        saved += len(content) - len(placeholder)
                        changed = True
                edits = entry_copy.get("edits")
                if isinstance(edits, list):
                    new_edits = []
                    for op in edits:
                        if not isinstance(op, dict):
                            new_edits.append(op)
                            continue
                        op_copy = dict(op)
                        for field in ("old", "new"):
                            val = op_copy.get(field)
                            if isinstance(val, str) and len(val) >= min_chars and not is_write_elision_placeholder(val):
                                placeholder = render_write_elision_placeholder(tool_name, len(val))
                                if len(placeholder) < len(val):
                                    op_copy[field] = placeholder
                                    saved += len(val) - len(placeholder)
                                    changed = True
                        new_edits.append(op_copy)
                    entry_copy["edits"] = new_edits
                new_files.append(entry_copy)
            if changed:
                parsed["files"] = new_files
    if not changed:
        return raw_args, 0
    return json.dumps(parsed, ensure_ascii=False), saved


def _extract_write_path(raw_args: str) -> str | None:
    if not isinstance(raw_args, str):
        return None
    try:
        parsed = json.loads(raw_args)
    except (ValueError, TypeError):
        return None
    path = parsed.get("path") if isinstance(parsed, dict) else None
    if not isinstance(path, str) or not path.strip():
        return None
    return os.path.normcase(os.path.normpath(path.strip().replace("\\", "/")))


def fold_blocked_write_payloads(
    messages: list[dict],
    *,
    min_chars: int = 400,
    elide_superseded_writes: bool = False,
) -> tuple[list[dict], int]:
    """Fold large payloads of blocked/failed write calls on the outbound request copy.

    ``elide_superseded_writes`` is opt-in (default False) because folding earlier
    successful writes mutates the leading prompt prefix and can invalidate provider
    prefix caches.
    """
    to_fold: dict[tuple[int, int], str] = {}
    successful_writes: dict[str, list[tuple[int, int]]] = {}

    i = 0
    n = len(messages)
    while i < n:
        msg = messages[i]
        if msg.get("role") == "assistant" and msg.get("tool_calls"):
            calls = msg.get("tool_calls") or ()
            j = i + 1
            results_by_id: dict[str, dict] = {}
            while j < n and messages[j].get("role") == "tool":
                cid = messages[j].get("tool_call_id")
                if isinstance(cid, str):
                    results_by_id[cid] = messages[j]
                j += 1
            for pos, tc in enumerate(calls):
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") or {}
                tname = fn.get("name")
                cid = tc.get("id")
                if tname not in BLOCKED_WRITE_TOOLS or not isinstance(cid, str):
                    continue
                result_msg = results_by_id.get(cid)
                if result_msg is None:
                    continue
                if WRITE_BLOCK_KEY in result_msg:
                    to_fold[(i, pos)] = tname
                elif elide_superseded_writes and tname == "write_file":
                    outcome = result_msg.get("_tool_outcome")
                    ok = outcome.get("status") == "成功" if isinstance(outcome, dict) else True
                    if ok and (path := _extract_write_path(fn.get("arguments", ""))):
                        successful_writes.setdefault(path, []).append((i, pos))
            i = j
        else:
            i += 1

    if elide_superseded_writes:
        for occurrences in successful_writes.values():
            for key in occurrences[:-1]:
                to_fold[key] = "write_file"

    if not to_fold:
        return list(messages), 0

    total_saved = 0
    output = list(messages)
    affected_indices = {idx for idx, _ in to_fold}
    for idx in affected_indices:
        msg = output[idx]
        new_calls = []
        msg_changed = False
        for pos, tc in enumerate(msg.get("tool_calls") or ()):
            tname = to_fold.get((idx, pos))
            if tname and isinstance(tc, dict) and isinstance(tc.get("function"), dict):
                raw_args = tc["function"].get("arguments", "")
                folded_args, saved = _fold_tool_arguments(tname, raw_args, min_chars=min_chars)
                if saved > 0:
                    new_fn = {**tc["function"], "arguments": folded_args}
                    new_calls.append({**tc, "function": new_fn})
                    total_saved += saved
                    msg_changed = True
                    continue
            new_calls.append(tc)
        if msg_changed:
            output[idx] = {**msg, "tool_calls": new_calls}
    return output, total_saved


def _valid_call_id(value: object) -> bool:
    return isinstance(value, str) and value.strip() not in {"", "None", "missing_tool_call_id"}


def _runtime_notice(message: dict) -> bool:
    return (message.get("role") == "user" and message.get(PROVENANCE_KEY) == PROVENANCE_RUNTIME
            and not message.get("_history_user") and isinstance(message.get("content"), str)
            and not message["content"].startswith(STEERING_HEADER))


def repair_tool_call_messages(messages: list[dict]) -> tuple[list[dict], dict[str, int]]:
    """Repair dangling tool calls, orphan tool results, and duplicate/empty tool_call_ids.

    Operates on a request copy so strict providers (OpenAI, Anthropic, DeepSeek, Gemini)
    never reject a resumed or multi-provider transcript with HTTP 400.
    """
    stats = {"relabelled_ids": 0, "inserted_synthetic": 0, "dropped_orphans": 0}
    reserved = {call["id"] for message in messages for call in message.get("tool_calls") or ()
                if isinstance(call, dict) and _valid_call_id(call.get("id"))}
    seen_ids: set[str] = set()
    repaired: list[dict] = []
    i = 0
    n = len(messages)

    while i < n:
        msg = messages[i]
        role = msg.get("role")
        if role == "assistant" and msg.get("tool_calls"):
            raw_calls = msg.get("tool_calls") or ()
            new_calls: list[dict] = []
            expected_order: list[str] = []
            remap_queue: dict[str, deque[str]] = {}
            batch_changed = False
            for pos, tc in enumerate(raw_calls):
                if not isinstance(tc, dict):
                    batch_changed = True
                    continue
                orig_id = tc.get("id")
                needs_relabel = not _valid_call_id(orig_id) or orig_id in seen_ids
                if needs_relabel:
                    assigned = f"{_SYNTHETIC_TOOL_CALL_ID_PREFIX}{i}_{pos}"
                    while assigned in seen_ids or assigned in reserved:
                        assigned += "_x"
                    new_calls.append({**tc, "id": assigned})
                    stats["relabelled_ids"] += 1
                    batch_changed = True
                else:
                    assigned = orig_id
                    new_calls.append(tc)
                seen_ids.add(assigned)
                expected_order.append(assigned)
                if _valid_call_id(orig_id):
                    remap_queue.setdefault(orig_id, deque()).append(assigned)

            if new_calls:
                repaired.append({**msg, "tool_calls": new_calls} if batch_changed else msg)
            elif msg.get("content"):
                repaired.append({key: value for key, value in msg.items() if key != "tool_calls"})

            j = i + 1
            matched_by_id: dict[str, dict] = {}
            idless: list[dict] = []
            notices: list[dict] = []
            while j < n:
                tmsg = messages[j]
                if _runtime_notice(tmsg):
                    notices.append(tmsg)
                    j += 1
                    continue
                if tmsg.get("role") != "tool":
                    break
                raw_tid = tmsg.get("tool_call_id")
                if not _valid_call_id(raw_tid) and isinstance(tmsg.get("_tool_outcome"), dict):
                    raw_tid = tmsg["_tool_outcome"].get("call_id")
                if not _valid_call_id(raw_tid):
                    idless.append(tmsg)
                elif remap_queue.get(raw_tid):
                    target_id = remap_queue[raw_tid].popleft()
                    if target_id != tmsg.get("tool_call_id"):
                        tmsg = {**tmsg, "tool_call_id": target_id}
                    matched_by_id[target_id] = tmsg
                else:
                    stats["dropped_orphans"] += 1
                j += 1

            missing_ids = [cid for cid in expected_order if cid not in matched_by_id]
            if len(idless) == len(missing_ids) == 1:
                target_id = missing_ids[0]
                expected = new_calls[expected_order.index(target_id)].get("function") or {}
                if not idless[0].get("name") or idless[0]["name"] == expected.get("name"):
                    matched_by_id[target_id] = {**idless.pop(), "tool_call_id": target_id}
            stats["dropped_orphans"] += len(idless)

            for cid in expected_order:
                if cid in matched_by_id:
                    repaired.append(matched_by_id[cid])
                else:
                    repaired.append({
                        "role": "tool",
                        "tool_call_id": cid,
                        "content": _SYNTHETIC_DANGLING_CONTENT,
                    })
                    stats["inserted_synthetic"] += 1
            repaired.extend(notices)
            i = j
        elif role == "tool":
            stats["dropped_orphans"] += 1
            i += 1
        else:
            repaired.append(msg)
            i += 1

    return repaired, stats


def _escape_text(text: str) -> tuple[str, int]:
    count = 0

    def _replace_tag(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return f"&lt;{match.group(1)}{match.group(2)}{match.group(3)}&gt;"

    escaped = _BLOCKED_TAG_RE.sub(_replace_tag, text)
    for marker in BLOCKED_MARKERS:
        if marker in escaped:
            occurrences = escaped.count(marker)
            if marker.startswith("[") and marker.endswith("]"):
                replacement = "［" + marker[1:-1] + "］"
            elif marker.startswith("# "):
                replacement = "＃ " + marker[2:]
            else:
                replacement = "「非运行时文本」" + marker
            escaped = escaped.replace(marker, replacement)
            count += occurrences
    return escaped, count


def sanitize_request_messages(messages: list[dict]) -> tuple[list[dict], int]:
    """Escape forged framework authority tags and internal markers in untrusted messages.

    Covers the entire conversation on the outbound request copy without mutating
    stored history. System messages and runtime-provenance messages are trusted.
    """
    total_escapes = 0
    sanitized: list[dict] = []
    for msg in messages:
        role = msg.get("role")
        if role == "system" or msg.get(PROVENANCE_KEY) == PROVENANCE_RUNTIME:
            sanitized.append(msg)
            continue
        if role not in {"user", "tool"}:
            sanitized.append(msg)
            continue
        content = msg.get("content")
        if isinstance(content, str):
            if role == "tool" and msg.get("_has_status_line") and "\n\n[运行状态] " in content:
                head, sep, tail = content.rpartition("\n\n[运行状态] ")
                new_head, count = _escape_text(head)
                if count:
                    sanitized.append({**msg, "content": new_head + sep + tail})
                    total_escapes += count
                else:
                    sanitized.append(msg)
            else:
                new_content, count = _escape_text(content)
                if count:
                    sanitized.append({**msg, "content": new_content})
                    total_escapes += count
                else:
                    sanitized.append(msg)
        elif isinstance(content, list):
            new_parts = []
            msg_escapes = 0
            for part in content:
                if isinstance(part, dict) and part.get("type") == "text" and isinstance(part.get("text"), str):
                    new_text, count = _escape_text(part["text"])
                    if count:
                        new_parts.append({**part, "text": new_text})
                        msg_escapes += count
                    else:
                        new_parts.append(part)
                else:
                    new_parts.append(part)
            if msg_escapes:
                sanitized.append({**msg, "content": new_parts})
                total_escapes += msg_escapes
            else:
                sanitized.append(msg)
        else:
            sanitized.append(msg)
    return sanitized, total_escapes


class DurableContextChannel:
    """Prompt-cache friendly durable context: one frozen snapshot + append-only delta updates.

    Never mutates the leading snapshot in place across turns so consecutive model calls
    share the full prior request as a byte-stable prefix. Merges accumulated deltas into
    a fresh snapshot only when the delta count or byte threshold is exceeded.
    """

    def __init__(self, *, max_deltas: int = 8, max_delta_bytes: int = 32_768):
        self.max_deltas = max(1, int(max_deltas))
        self.max_delta_bytes = max(256, int(max_delta_bytes))
        self._snapshot: dict[str, Any] | None = None
        self._current: dict[str, Any] = {}
        self._deltas: list[dict[str, Any]] = []
        self._delta_bytes: int = 0

    @staticmethod
    def _render_block(tag: str, fields: dict[str, Any]) -> str:
        body = json.dumps(fields, ensure_ascii=False, sort_keys=True)
        return f"<{tag}>\n{body}\n</{tag}>"

    def _make_message(self, tag: str, fields: dict[str, Any]) -> dict[str, Any]:
        return {
            "role": "user",
            "content": self._render_block(tag, fields),
            PROVENANCE_KEY: PROVENANCE_RUNTIME,
            DURABLE_CONTEXT_KEY: True,
        }

    def update(self, **fields: Any) -> dict[str, Any] | None:
        """Record changed durable fields and return the message to append (or None if unchanged)."""
        changed = {k: v for k, v in fields.items() if self._current.get(k) != v}
        if not changed:
            return None
        self._current.update(changed)
        if self._snapshot is None:
            self._snapshot = self._make_message("durable_context_data", dict(self._current))
            self._deltas.clear()
            self._delta_bytes = 0
            return self._snapshot
        delta_msg = self._make_message("durable_context_update", changed)
        delta_size = len(delta_msg["content"].encode("utf-8"))
        if len(self._deltas) + 1 > self.max_deltas or self._delta_bytes + delta_size > self.max_delta_bytes:
            self._snapshot = self._make_message("durable_context_data", dict(self._current))
            self._deltas.clear()
            self._delta_bytes = 0
            return self._snapshot
        self._deltas.append(delta_msg)
        self._delta_bytes += delta_size
        return delta_msg

    @property
    def snapshot_message(self) -> dict[str, Any] | None:
        return self._snapshot

    @property
    def delta_messages(self) -> list[dict[str, Any]]:
        return list(self._deltas)

    def render_messages(self) -> list[dict[str, Any]]:
        if self._snapshot is None:
            return []
        return [self._snapshot, *self._deltas]

    def to_state(self) -> dict[str, Any]:
        return {
            "max_deltas": self.max_deltas,
            "max_delta_bytes": self.max_delta_bytes,
            "snapshot": self._snapshot,
            "current": dict(self._current),
            "deltas": list(self._deltas),
            "delta_bytes": self._delta_bytes,
        }

    @classmethod
    def from_state(cls, data: dict[str, Any] | None) -> "DurableContextChannel":
        if not isinstance(data, dict):
            return cls()
        channel = cls(
            max_deltas=int(data.get("max_deltas", 8)),
            max_delta_bytes=int(data.get("max_delta_bytes", 32_768)),
        )
        snap = data.get("snapshot")
        channel._snapshot = dict(snap) if isinstance(snap, dict) else None
        cur = data.get("current")
        channel._current = dict(cur) if isinstance(cur, dict) else {}
        deltas = data.get("deltas")
        channel._deltas = [dict(d) for d in deltas if isinstance(d, dict)] if isinstance(deltas, list) else []
        channel._delta_bytes = int(data.get("delta_bytes", 0) or 0)
        return channel
