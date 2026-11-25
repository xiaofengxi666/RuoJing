"""Attributable links from project decisions to work, acceptance and recorded playtests."""
import hashlib
import json
import re

from .acceptance import contract_hash
from .playtesting import is_controlled_visual
from .retrieval import rank
from .storage import safe_join


DECISION_KINDS = {"decision", "interface"}


def memory_id(run_id, kind, task_id, source, text):
    # Preserve the identities already used by project memory.
    key = json.dumps([run_id, kind, task_id, source, text], ensure_ascii=False)
    return "mem_" + hashlib.sha256(key.encode()).hexdigest()[:20]


def note_decision_id(run_id, note):
    return memory_id(run_id, "decision", note.get("task_id"), "team_note", note["text"])


def decision_revisions(ctx):
    known = dict(ctx.state.get("decision_revisions", {}))
    for note in ctx.state.get("team_notes", []):
        if note.get("kind") in DECISION_KINDS:
            known[note_decision_id(ctx.run_id, note)] = 1
    return known


def note_evidence(ctx, args):
    from .runtime.tools import ToolFailure
    if not (args.decision_ids or args.files or args.criterion_ids):
        return {}
    if args.decision_ids and args.kind != "handoff":
        raise ToolFailure("采用已有决定时使用 kind=handoff，并说明本任务如何使用这条决定")
    if not args.decision_ids and args.kind not in DECISION_KINDS:
        raise ToolFailure("关联文件和验收项时，请记录决定或填写采用的 decision_ids")
    known = decision_revisions(ctx)
    if any(identity not in known for identity in args.decision_ids):
        raise ToolFailure("决定编号不在本轮项目记忆或团队笔记中，请核对原始编号")
    contract = ctx.state.get("acceptance") or {}
    criteria = {row["id"]: row for row in contract.get("criteria", [])}
    if any(key not in criteria for key in args.criterion_ids):
        raise ToolFailure("criterion_ids 须引用当前验收清单中的编号")
    evidence = {}
    if args.decision_ids:
        evidence["decisions"] = [{"id": key, "revision": known[key]} for key in dict.fromkeys(args.decision_ids)]
    if args.criterion_ids:
        evidence["contract_hash"] = contract_hash(contract)
        evidence["criteria"] = [{k: criteria[key][k] for k in ("id", "description", "method")}
                                for key in dict.fromkeys(args.criterion_ids)]
    if args.files:
        store, pid = ctx.services.storage, ctx.project_id
        root = store.game_dir(pid).resolve()
        versions = ctx.state.get("file_revisions", {})
        files = {}
        for raw in args.files:
            try:
                path = safe_join(root, raw).relative_to(root).as_posix()
                key = store.game_file_key(pid, path)
                revision, _ = store.game_file_digest(pid, path)
            except (OSError, ValueError):
                raise ToolFailure("引用的工程文件不存在或路径无效") from None
            if not revision or versions.get(key) != revision:
                raise ToolFailure(f"请先 read_file 核对 {path} 的当前版本，再记录决定引用")
            files[key] = dict(path=path, revision=revision)
        evidence["files"] = list(files.values())
    return evidence


def _scenarios(run):
    """Match the contract revision and criterion actually checked in a browser report."""
    by_criterion = {}
    for task in run.get("tasks", []):
        for entry in [*task.get("playtests", []), *(task.get("experience") or {}).get("evidence", [])]:
            identity, contract = entry.get("id"), entry.get("contract_hash")
            if not identity or not contract or not entry.get("revision") or entry.get("run_id") != run["id"]:
                continue
            scenario = entry.get("scenario") or {}
            if not scenario.get("name") or entry.get("device") not in {"desktop", "mobile"}:
                continue
            scene = dict(id=identity, name=scenario["name"], device=entry["device"], revision=entry["revision"])
            expected_url = f"/files/{run['project_id']}/runtime/playtests/{identity}/report.json"
            if re.fullmatch(r"pt_[a-f0-9]{32}", identity) and entry.get("report_url") == expected_url:
                scene["report_url"] = expected_url
            checks = [] if is_controlled_visual(entry) else [
                row for row in entry.get("checks", []) if isinstance(row.get("passed"), bool)]
            review = entry.get("visual_review") or {}
            visual = []
            if review.get("contract_hash") == contract and review.get("revision") == entry["revision"]:
                visual = [row for row in review.get("assessments", []) if row.get("status") in {"passed", "failed"}]
            for method, rows in (("playtest", checks), ("visual_review", visual)):
                for check in rows:
                    if criterion := check.get("criterion_id"):
                        by_criterion.setdefault((contract, criterion, method), {})[identity] = scene
    return by_criterion


def collect_links(items, run):
    notes = [n for n in run.get("notes", []) if n.get("kind") in DECISION_KINDS or n.get("decisions")]
    if not notes:
        return
    memories = {item["id"]: item for item in items if item["kind"] == "decision"}
    tasks = {task["id"]: task for task in run.get("tasks", [])}
    # A run may finish after the user has already edited its recalled decision.
    texts = {(item["id"], item.get("revision", 1)): item["text"]
             for item in run.get("context", {}).get("project_memories", []) if item["kind"] == "decision"}
    texts.update({(note_decision_id(run["id"], n), 1): n["text"] for n in notes if n["kind"] in DECISION_KINDS})
    scenarios = _scenarios(run)
    for note in notes:
        source = note["kind"] in DECISION_KINDS
        refs = [dict(id=note_decision_id(run["id"], note), revision=1)] if source else note.get("decisions", [])
        task = tasks.get(note.get("task_id"), {})
        criteria = [{**row, "scenarios": list(scenarios.get((note["contract_hash"], row["id"], row["method"]), {}).values())}
                    for row in note.get("criteria", [])]
        for ref in refs:
            item = memories.get(ref["id"])
            if item is None:
                continue
            link = dict(relation="source" if source else "adopted", run_id=run["id"], task_id=note.get("task_id"),
                        title=task.get("title") or note.get("task_id") or "", role=note.get("role") or task.get("role"),
                        reason=note["text"], decision_revision=ref["revision"], files=note.get("files", []),
                        criteria=criteria, version_id=run.get("version_id"), contract_hash=note.get("contract_hash"))
            if not source and (original := texts.get((ref["id"], ref["revision"]))):
                link["decision_text"] = original
            links = item.setdefault("decision_links", [])
            # On replay, refresh evidence for the same posted note, including legacy links without a report URL.
            fields = ("relation", "run_id", "task_id", "decision_revision", "reason", "files", "contract_hash")
            for previous in links:
                if (all(previous.get(k) == link[k] for k in fields)
                        and [c["id"] for c in previous["criteria"]] == [c["id"] for c in criteria]):
                    previous.update(link)
                    break
            else:
                links.append(link)


def link_text(link):
    fields = [link["title"], link.get("task_id") or "", link.get("role") or "", link["reason"], link.get("decision_text", ""),
              *(f["path"] for f in link["files"])]
    for row in link["criteria"]:
        fields.extend([row["id"], row["description"], *(s["name"] for s in row["scenarios"])])
    return " ".join(fields)


def recalled_links(links, query, limit=8):
    if len(links) <= limit:
        return list(links)
    scores = rank(query, [link_text(link) for link in links])
    first = next((i for i, link in enumerate(links) if link["relation"] == "source"), 0)
    chosen = sorted(range(len(links)), key=lambda i: (i == first, scores[i], i), reverse=True)[:limit]
    return [links[i] for i in sorted(chosen)]


def expand_merged_decisions(items):
    """Build a read-only view of Dream merges. Each link keeps its original decision and revision."""
    decisions = {item["id"]: item for item in items if item["kind"] == "decision"}
    inherited = {}
    for item in decisions.values():
        if item["state"] != "merged" or not item.get("decision_links"):
            continue
        keeper = item
        seen = set()
        while keeper and keeper["enabled"] and keeper["state"] == "merged" and keeper["id"] not in seen:
            seen.add(keeper["id"])
            keeper = decisions.get(keeper.get("merged_into"))
        if keeper and keeper["enabled"] and keeper["state"] == "active":
            inherited.setdefault(keeper["id"], []).extend(
                dict(link, merged_from=item["id"]) for link in item["decision_links"])
    return [{**item, "decision_links": [*item.get("decision_links", []), *inherited[item["id"]]]}
            if item["id"] in inherited else item for item in items]


def trace_prompt(item, budget):
    links = item.get("decision_links", [])
    lines = []
    for index, link in enumerate(links):
        # Reserve space for each task, even when an earlier note cites many files or scenes.
        remaining = len(links) - index
        share = (budget - remaining + 1) // remaining
        if share <= 0:
            break
        relation = "决定来源" if link["relation"] == "source" else "任务记录采用"
        parts = [f"  {relation} v{link['decision_revision']} · {link['run_id']}/{link['task_id']} "
                 f"· {link['role'] or ''} {link['title']}"]
        if link.get("merged_from"):
            parts.append(f"归并自 {link['merged_from']}")
        if link["criteria"]:
            parts.append("验收 " + "、".join(row["id"] for row in link["criteria"]))
        original = link["reason"] if link["relation"] == "source" else link.get("decision_text")
        if original and original != item.get("text"):
            parts.append("当时约定 " + original)
        parts.extend(f"{file['path']}@{file['revision'][:12]}" for file in link["files"])
        for row in link["criteria"]:
            parts.extend(f"{row['id']} 历史试玩 {scene['name']}（{scene['device']}，{scene['id']}）"
                         for scene in row["scenarios"])
        if link["relation"] == "adopted":
            parts.append("采用理由 " + link["reason"])
        parts.extend(f"{row['id']} {row['description']}" for row in link["criteria"])
        line = "；".join(parts)
        lines.append(line if len(line) <= share else line[:share - 1] + "…")
        budget -= len(lines[-1]) + 1
    return "\n".join(lines)
