"""A bounded, data-only projection of a native parent's retained conversation."""
import json
import re

from .task_continuity import visible_text
from .tool_receipts import CITATION_RE


SUMMARY_KEY = "_delegation_summary"
MAX_CHARS = 6000
MAX_RECORDS = 16
_REASONING = re.compile(r"<(think|analysis|reasoning)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.I | re.S)
_REFERENCE = re.compile(r"\b(?:out|src)_[a-f0-9]{32}\b")
_OBSERVATIONS = frozenset({
    "list_files", "read_file", "search_files", "goto_definition", "goto_references", "list_assets",
    "write_file", "edit_file", "read_runtime_errors", "engine_validate", "engine_run", "engine_export",
    "play_game", "dsl_check", "lookup_api", "read_canvas",
})


def historical_text(text, redact):
    text = _REASONING.sub("", text)
    text = CITATION_RE.sub("（历史引用已移除）", text)
    return _REFERENCE.sub("（父会话引用）", redact(text)).strip()


def _records(messages, checkpoint):
    pending = {}
    for message in messages:
        role = message.get("role")
        if role != "tool":
            pending.clear()
        if message is checkpoint:
            for entry in message.get(SUMMARY_KEY, {}).get("records", ()):
                yield {**entry, "summary": True}
            continue
        if role in {"user", "tool"} and "_history_user" in message:
            for text in message["_history_user"]:
                if isinstance(text, str) and text.strip():
                    yield {"source": "用户", "text": text}
            continue
        if message.get("_provenance") or message.get("_history_pruned"):
            continue
        if role == "assistant":
            for call in message.get("tool_calls") or ():
                identity = call.get("id")
                if identity:
                    pending[identity] = None if identity in pending else call.get("function")
            if text := visible_text(message.get("content")):
                yield {"source": "父专家", "text": text}
        elif role == "tool":
            identity = message.get("tool_call_id")
            function = pending.pop(identity, None) or {}
            name = function.get("name")
            outcome = message.get("_tool_outcome") or {}
            if (name not in _OBSERVATIONS or outcome.get("tool") != name or outcome.get("call_id") != identity
                    or outcome.get("status") not in {"成功", "失败"}):
                continue
            text = visible_text(message.get("content"))
            if message.get("_has_status_line"):
                text = text.rsplit("\n\n[运行状态] ", 1)[0]
            if name == "read_file" and outcome["status"] == "成功":
                try:
                    arguments = json.loads(function.get("arguments", "{}"))
                except (TypeError, ValueError):
                    arguments = None
                if isinstance(arguments, dict) and isinstance(arguments.get("path"), str):
                    text = arguments["path"] + "\n" + text
            yield {"source": name, "status": outcome["status"], "text": text}


def _project(messages, checkpoint, redact, *, budget, limit, item_limit):
    records = list(_records(messages, checkpoint))
    previous = (checkpoint or {}).get(SUMMARY_KEY, {})
    truncated = bool(previous.get("truncated") or (checkpoint and not previous))
    selected = []
    remaining = budget - 2
    order = sorted(range(len(records)), key=lambda index: (
        records[index]["source"] == "用户", records[index].get("status") == "失败", index), reverse=True)
    for index in order:
        if len(selected) == limit or remaining < 100:
            truncated = True
            break
        record = records[index]
        text = historical_text(record["text"], redact)
        if not text:
            continue
        length = min(len(text), item_limit, remaining - 80)
        while length > 0:
            item = {**record, "text": text[:length] + ("…" if length < len(text) else "")}
            size = len(json.dumps(item, ensure_ascii=False)) + 2
            if size <= remaining:
                selected.append((index, item))
                remaining -= size
                break
            length //= 2
        truncated |= length < len(text)
    return {"records": [item for _, item in sorted(selected)], "truncated": truncated}


def compact_handoff(removed, checkpoint, redact):
    history = ([checkpoint] if checkpoint else []) + removed
    return _project(history, checkpoint, redact, budget=1600, limit=6, item_limit=350)


def capture_snapshot(messages, checkpoint, redact, context_budget):
    data = _project(messages, checkpoint, redact, budget=min(MAX_CHARS, context_budget // 8),
                    limit=MAX_RECORDS, item_limit=900)
    return {"content": json.dumps(data["records"], ensure_ascii=False),
            "message_count": len(data["records"]), "truncated": data["truncated"]}
