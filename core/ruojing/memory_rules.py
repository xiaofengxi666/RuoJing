"""Opt-in project rules. Proposals refer to user input, never generated summaries."""
import hashlib
import json
import re

from .library import LibraryConflict
from .steering_memory import project_steering_text, project_text_spans


CLAUSE_END = re.compile(r"[，。；！？!?;\n]|[,.](?!\d)")
CHANGE = re.compile(
    r"改为|改成|改到|改用|调整为|调整到|调为|调至|调到|设为|设置为|换成|替换|变为|降至|提高到|降低到|"
    r"撤销|撤回|取消|移除|废止|删除|不再|不要|禁止|必须|统一为|固定为|[=:：]|"
    r"\b(?:change|replace|set|remove|withdraw|disable|enable|no longer|must)\b", re.I)


def matches(key, text):
    prefix = r"(?<![A-Za-z0-9_])" if key[0].isascii() and key[0].isalnum() else ""
    suffix = r"(?![A-Za-z0-9_])" if key[-1].isascii() and key[-1].isalnum() else ""
    return bool(re.search(prefix + re.escape(key) + suffix, text, re.I))


def set_key(items, item, key, stamp):
    key = key.strip()
    if key:
        if not item["enabled"] or item["state"] != "active" or item["kind"] not in {"decision", "correction"}:
            raise ValueError("仅能追踪已启用的设计决定或用户修正")
        if not 2 <= len(key) <= 48 or not any(char.isalnum() for char in key) or CLAUSE_END.search(key) or not matches(key, item["text"]):
            raise ValueError("请从记忆正文中选取 2–48 字的连续主题，例如“跳跃高度”")
        if any(other["id"] != item["id"] and other.get("rule_key", "").casefold() == key.casefold() for other in items):
            raise LibraryConflict("该主题已由另一条项目记忆追踪")
    if key == item.get("rule_key", ""):
        raise ValueError("规则追踪状态未变化")
    for change in item.get("rule_proposals", []):
        if change["status"] == "pending":
            change.update(status="closed", reviewed_at=stamp)
    if key:
        item.update(rule_key=key, rule_since=stamp)
    else:
        item.pop("rule_key", None)
        item.pop("rule_since", None)


def _source(run, source):
    if source == "prompt":
        if run.get("purpose") == "verification" or run.get("slot_repair") or run.get("canvas_plan"):
            return None
        return {"text": run.get("prompt") or ""}
    for entry in run.get("steering", []):
        if source == "steering:" + entry.get("id", "") and not entry.get("synthetic") and entry.get("status") != "withdrawn":
            return entry
    return None


def _spans(entry):
    text = entry.get("text", "")
    scope = entry.get("memory_scope", "auto")
    if scope == "project":
        return [(0, len(text))]
    return project_text_spans(text) if scope == "auto" else []


def _change_id(identity, run_id, source, text, start, end):
    data = json.dumps([identity, run_id, source, text, start, end], ensure_ascii=False)
    return "chg_" + hashlib.sha256(data.encode()).hexdigest()[:24]


def source_quote(pid, identity, change, run):
    if not run or run.get("project_id") != pid or run.get("id") != change["run_id"]:
        return None
    source = change["source"]
    entry = _source(run, source) or {}
    text = entry.get("text", "")
    start, end = change["start"], change["end"]
    if not text or _change_id(identity, run["id"], source, text, start, end) != change["id"]:
        return None
    return text[start:end] if any(left <= start < end <= right for left, right in _spans(entry)) else None


def _clauses(text):
    start = 0
    for match in CLAUSE_END.finditer(text):
        yield start, text[start:match.end()]
        start = match.end()
    if start < len(text):
        yield start, text[start:]


def collect_inputs(items, run, stamp):
    """Collect user proposals and return ordinary corrections and the topics to exclude from team notes."""
    rules = [item for item in items if item.get("rule_key") and item["enabled"] and item["state"] == "active"
             and (not run.get("created_at") or run["created_at"] >= item["rule_since"])]
    previous = [change for item in items for change in item.get("rule_proposals", []) if change["run_id"] == run["id"]]
    topics = {change["rule_key"] for change in previous if change.get("rule_key")}
    known = {change["source"] for change in previous}
    known.update(item["source"] for item in items if item["run_id"] == run["id"] and item["source"].startswith("steering:"))
    inputs = [("prompt", _source(run, "prompt"))] if rules else []
    inputs.extend(("steering:" + entry["id"], entry) for entry in run.get("steering", [])
                  if entry.get("status") != "withdrawn" and not entry.get("synthetic"))
    corrections = []
    for source, entry in inputs:
        if source in known or not entry or not (text := entry.get("text")):
            continue
        ordinary = []
        seen = set()
        for left, right in _spans(entry):
            if not rules:
                ordinary.append(text[left:right])
                continue
            for offset, clause in _clauses(text[left:right]):
                quote = clause.strip().rstrip("，,；;").rstrip()
                targets = [rule for rule in rules if matches(rule["rule_key"], quote)]
                if not targets:
                    ordinary.append(clause)
                    continue
                if quote.endswith(("?", "？")) or (source == "prompt" and not CHANGE.search(quote)):
                    continue
                start = left + offset + clause.index(quote)
                end = start + len(quote)
                for rule in targets:
                    if quote.rstrip("。.") == rule["text"].strip().rstrip("。.") or (rule["id"], quote) in seen:
                        continue
                    seen.add((rule["id"], quote))
                    topics.add(rule["rule_key"])
                    identity = _change_id(rule["id"], run["id"], source, text, start, end)
                    rule.setdefault("rule_proposals", []).append(dict(id=identity, status="pending", run_id=run["id"],
                        source=source, start=start, end=end, created_at=stamp, rule_revision=rule["revision"], rule_key=rule["rule_key"]))
        if source != "prompt" and (remaining := "".join(ordinary).strip()):
            corrections.append(("correction", remaining, None, source))
    return corrections, topics


def _mask(text, quotes):
    for quote in sorted(quotes, key=len, reverse=True):
        text = text.replace(quote, "〔规则变更，见项目记忆〕")
    return text


def project_turn(run, changes):
    """Hide historical change requests from new model turns, without editing the source run."""
    if not changes:
        return run
    by_source = {}
    for identity, change in changes:
        if quote := source_quote(run["project_id"], identity, change, run):
            by_source.setdefault(change["source"], set()).add(quote)
    if not by_source:
        return run
    projected = dict(run)
    if "prompt" in by_source:
        projected["prompt"] = _mask(run["prompt"], by_source["prompt"])
    quotes = set().union(*by_source.values())
    for field in ("summary", "plan_summary"):
        if run.get(field):
            projected[field] = _mask(run[field], quotes)
    steering = []
    for entry in run.get("steering", []):
        related = by_source.get("steering:" + entry.get("id", ""))
        if not related:
            steering.append(entry)
            continue
        text = project_steering_text(entry)
        if text is not None:
            visible = dict(entry, text=_mask(text, related), memory_scope="project")
            if text != entry["text"]:
                visible.pop("attachments", None)
            steering.append(visible)
    projected["steering"] = steering
    return projected


def pending_changes(pid, items, runs):
    changes = []
    for item in items:
        if not item.get("rule_key") or item["state"] != "active" or not item["enabled"]:
            continue
        for change in item.get("rule_proposals", []):
            if change["status"] == "pending":
                quote = source_quote(pid, item["id"], change, runs.get(change["run_id"]))
                changes.append(dict(id=change["id"], rule_id=item["id"], source=change["source"], source_quote=quote,
                                    run_id=change["run_id"], created_at=change["created_at"], rule_revision=change["rule_revision"]))
    return sorted(changes, key=lambda change: change["created_at"], reverse=True)


def review_change(storage, pid, item, review, stamp):
    change = next((row for row in item.get("rule_proposals", []) if row["id"] == review["proposal_id"]), None)
    if not change or change["status"] != "pending" or not item.get("rule_key") or not item["enabled"] or item["state"] != "active":
        raise LibraryConflict("提案已处理或规则不再生效，请刷新后核对")
    action = review["action"]
    if action not in {"replace", "withdraw", "ignore"}:
        raise ValueError("请选择替换、撤回或忽略")
    if action != "ignore":
        try:
            run = storage.find_run(change["run_id"], include_events=False)
        except (KeyError, ValueError, OSError):
            run = None
        quote = source_quote(pid, item["id"], change, run)
        if not quote or review.get("source_quote") != quote or not matches(item["rule_key"], quote):
            raise LibraryConflict("无法核实本项目的用户原话，未更改规则")
        if action == "replace":
            text = (review.get("replacement") or quote).strip()
            if not text or len(text) > 1200 or text not in quote or not matches(item["rule_key"], text):
                raise ValueError("新规则须为包含追踪主题的原话连续摘录，最多 1200 字")
    change.update(status=action, reviewed_at=stamp)
    return change, text if action == "replace" else None
