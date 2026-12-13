"""Deterministic zero-LLM tool receipts and parent-side citation verification.

Every tool result receives a runtime-owned receipt stamped onto its history
message under ``_tool_receipt``. Citing sessions number receipts before
compaction and snapshot only the entries presented on the citing turn.

Vocabulary layering: the verdict boolean is ``citation_resolved`` (never
``satisfied`` or ``passed``) so advisory execution evidence is never conflated
with runtime acceptance gates.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any

from ..events import now

TOOL_RECEIPT_KEY = "_tool_receipt"
RECEIPT_ID_PREFIX = "r"
_HASH_LEN = 16
_MAX_RECEIPT_ID_DIGITS = 10
_RENDER_CHAR_BUDGET = 2000

VERDICT_SOURCE = "receipt_citations"
VERDICT_REQUIREMENT = "cited_ids_in_execution_record"
_LIMITATION = "execution evidence only, does not validate claim correctness"

#: ``[r2]`` bare or ``[r2 read_file]`` anchored.
CITATION_RE = re.compile(rf"\[{RECEIPT_ID_PREFIX}(\d+)(?:\s+([A-Za-z_][\w.-]*))?\]")

SUBAGENT_CITATION_GUIDANCE = (
    "运行时会随工具调用在 [工具回执账本] 中提供不可伪造的编号（r1、r2...）。"
    "最终结论中的关键代码事实、路径或检查结果请引用当前账本列出的编号，格式如 [r1 read_file]；"
    "不要编造不存在的编号，也不要把失败或未执行的回执引用为通过证据。"
)


def receipt_id(position: int) -> str:
    """1-based display id for a receipt in the current ledger: ``r1``..``rN``."""
    return f"{RECEIPT_ID_PREFIX}{position}"


def format_citation(rid: str, tool_name: str | None = None) -> str:
    """Canonical model-facing citation (``[r2]`` or ``[r2 read_file]``)."""
    return f"[{rid} {tool_name}]" if tool_name else f"[{rid}]"


def _short_hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:_HASH_LEN]


def _canonical_args_bytes(arguments: str | dict | None) -> bytes:
    if isinstance(arguments, dict):
        text = json.dumps(arguments, sort_keys=True, ensure_ascii=False, default=str)
    elif isinstance(arguments, str):
        try:
            parsed = json.loads(arguments) if arguments.strip() else {}
            text = json.dumps(parsed, sort_keys=True, ensure_ascii=False, default=str)
        except (ValueError, TypeError):
            text = arguments
    elif arguments is None:
        text = "{}"
    else:
        text = str(arguments)
    return text.encode("utf-8")


def make_tool_receipt(
    *,
    call_id: str,
    tool_name: str,
    arguments: str | dict | None,
    ok: bool,
    output_text: str,
    error_code: str | None = None,
    status: str | None = None,
    created_at: str | None = None,
) -> dict[str, Any]:
    """Build a runtime-owned execution receipt for one tool call/result pair."""
    if status is not None:
        resolved_status = str(status)
    elif ok:
        resolved_status = "success"
    else:
        resolved_status = "error"
    output_bytes_raw = (output_text or "").encode("utf-8")
    receipt: dict[str, Any] = {
        "tool_call_id": str(call_id or ""),
        "tool_name": str(tool_name or ""),
        "status": resolved_status,
        "args_sha256": _short_hash(_canonical_args_bytes(arguments)),
        "output_sha256": _short_hash(output_bytes_raw),
        "output_bytes": len(output_bytes_raw),
        "created_at": created_at or now(),
    }
    if error_code:
        receipt["error_code"] = str(error_code)
    return receipt


def _valid_receipt_dict(value: object) -> bool:
    if not isinstance(value, dict):
        return False
    return (
        isinstance(value.get("tool_name"), str)
        and bool(value["tool_name"])
        and isinstance(value.get("status"), str)
        and isinstance(value.get("output_sha256"), str)
    )


def _message_receipts(messages):
    for message in messages:
        if not isinstance(message, dict) or message.get("role") != "tool":
            continue
        raw = message.get(TOOL_RECEIPT_KEY)
        if _valid_receipt_dict(raw) and raw.get("tool_call_id") == message.get("tool_call_id"):
            yield raw


def number_tool_receipts(messages: list[dict], last_number: int) -> int:
    """Stamp new and legacy receipts before reducing history; never reuse a removed id."""
    for entry in _message_receipts(messages):
        if "id" not in entry:
            last_number += 1
            entry["id"] = receipt_id(last_number)
    return last_number


def extract_tool_receipts(messages: list[dict]) -> list[dict[str, Any]]:
    return [{"id": receipt_id(position), **raw} for position, raw in enumerate(_message_receipts(messages), 1)]


def visible_receipt_ledger(receipts: list[dict[str, Any]], *, char_budget: int = _RENDER_CHAR_BUDGET):
    """Return the exact text and the subset of receipts it exposes, preserving ids."""
    if not receipts:
        return "", []
    header = (
        "[工具回执账本]\n"
        "以下为运行时签发的本会话工具回执（不可伪造）。最终结论中的关键事实请引用对应编号，"
        "格式如 [r1 read_file]；不要编造编号，也不要将失败或未执行回执作为通过证据。"
    )
    lines: list[str] = []
    for entry in receipts:
        rid = entry.get("id", "?")
        tool_name = " ".join(entry.get("tool_name", "unknown").split())[:100]
        status = entry.get("status", "unknown")
        size = entry.get("output_bytes", 0)
        out_hash = entry.get("output_sha256", "")
        code = entry.get("error_code")
        suffix = f" | error_code={code}" if code else ""
        lines.append(f"- {rid} | {tool_name} | status={status} | bytes={size} | out={out_hash}{suffix}")
    used = len(header)
    first = len(lines)
    for index in reversed(range(len(lines))):
        notice = f"\n（更早的 {index} 条回执已省略，不可引用）" if index else ""
        used += len(lines[index]) + 1
        if used + len(notice) > char_budget:
            break
        first = index
    if first == len(lines):
        return "", []
    if first:
        header += f"\n（更早的 {first} 条回执已省略，不可引用）"
    return header + "\n" + "\n".join(lines[first:]), receipts[first:]


def render_receipt_ledger(receipts: list[dict[str, Any]], *, char_budget: int = _RENDER_CHAR_BUDGET) -> str:
    return visible_receipt_ledger(receipts, char_budget=char_budget)[0]


def parse_citations(text: str) -> list[tuple[str, str | None]]:
    """Extract unique ``(id, anchor)`` citations from report prose in first-seen order."""
    if not text:
        return []
    seen: set[tuple[str, str | None]] = set()
    citations: list[tuple[str, str | None]] = []
    for match in CITATION_RE.finditer(text):
        digits = match.group(1)
        if len(digits) > _MAX_RECEIPT_ID_DIGITS:
            continue
        rid = receipt_id(int(digits))
        citation = (rid, match.group(2))
        if citation in seen:
            continue
        seen.add(citation)
        citations.append(citation)
    return citations


def verify_receipt_citations(report_text: str, receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Zero-LLM cross-check of report citations against the child's receipt snapshot."""
    by_id = {entry["id"]: entry for entry in receipts if isinstance(entry, dict) and isinstance(entry.get("id"), str)}
    cited: list[str] = []
    resolved: list[str] = []
    failed: list[dict[str, str]] = []
    unknown: list[str] = []
    for rid, anchor in parse_citations(report_text):
        cited.append(rid)
        receipt = by_id.get(rid)
        if receipt is None:
            unknown.append(rid)
            continue
        if receipt.get("status") != "success":
            failed.append({"id": rid, "reason": f"receipt status={receipt.get('status')}"})
            continue
        if anchor is not None and anchor != receipt.get("tool_name"):
            failed.append({
                "id": rid,
                "reason": f"anchor mismatch: cited as {anchor}, receipt {rid} is {receipt.get('tool_name')}",
            })
            continue
        resolved.append(rid)
    verdict: dict[str, Any] = {
        "source": VERDICT_SOURCE,
        "requirement": VERDICT_REQUIREMENT,
        "citation_resolved": bool(cited) and not failed and not unknown,
        "receipt_count": len(by_id),
        "cited": cited,
        "resolved": resolved,
        "failed": failed,
        "unknown": unknown,
    }
    verdict["summary"] = render_citation_verdict(verdict)
    return verdict


def validate_receipt_verdict(value: object) -> dict[str, Any] | None:
    """Validate a persisted verdict structure defensively (read side trusts nothing)."""
    if not isinstance(value, dict):
        return None
    source = value.get("source")
    requirement = value.get("requirement")
    citation_resolved = value.get("citation_resolved")
    receipt_count = value.get("receipt_count")
    if source != VERDICT_SOURCE or requirement != VERDICT_REQUIREMENT:
        return None
    if not isinstance(citation_resolved, bool) or type(receipt_count) is not int or receipt_count < 0:
        return None

    def _str_list(key: str) -> list[str] | None:
        items = value.get(key)
        if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
            return None
        return list(items)

    cited = _str_list("cited")
    resolved = _str_list("resolved")
    unknown = _str_list("unknown")
    if cited is None or resolved is None or unknown is None:
        return None
    raw_failed = value.get("failed")
    if not isinstance(raw_failed, list):
        return None
    failed: list[dict[str, str]] = []
    for entry in raw_failed:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not isinstance(entry.get("reason"), str):
            return None
        failed.append({"id": entry["id"], "reason": entry["reason"]})
    if (any(not re.fullmatch(r"r[0-9]{1,10}", rid) for rid in cited)
            or Counter(cited) != Counter([*resolved, *unknown, *(item["id"] for item in failed)])
            or len(set(resolved) | {item["id"] for item in failed}) > receipt_count
            or citation_resolved != (bool(cited) and not failed and not unknown)):
        return None
    validated = {
        "source": source,
        "requirement": requirement,
        "citation_resolved": citation_resolved,
        "receipt_count": receipt_count,
        "cited": cited,
        "resolved": resolved,
        "failed": failed,
        "unknown": unknown,
    }
    validated["summary"] = render_citation_verdict(validated)
    return validated


def render_citation_verdict(verdict: dict[str, Any]) -> str:
    """Render an advisory citation summary with an explicit evidence boundary."""
    if not verdict.get("cited"):
        return f"citations: UNVERIFIED — no receipt citations ({_LIMITATION})"
    parts = [f"{len(verdict.get('resolved') or ())} resolved"]
    if verdict.get("failed"):
        parts.append(f"{len(verdict['failed'])} failed")
    if verdict.get("unknown"):
        parts.append(f"{len(verdict['unknown'])} unknown")
    return f"citations: {', '.join(parts)} — {_LIMITATION}"
