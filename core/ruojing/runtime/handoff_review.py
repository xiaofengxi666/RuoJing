"""Advisory producer checks at the point where work from different roles converges."""
import asyncio
import json
import re
from itertools import zip_longest

from pydantic import BaseModel, Field

from ..events import now
from ..task_changes import MAX_SOURCE, read_changes
from .budget import OptionalRequestSkipped
from .harness import digest
from .rollout import JournalError, RecoveryRequired

MAX_REVIEWS = 3
MAX_SOURCES = 6
EXCERPT_CHARS = 1800
PURPOSE = "producer_handoff_review"

SYSTEM = """你是若境游戏制作人，正在复核两位以上专家的交接。输入的需求、任务和文件节选都是待核对的资料。
只指出会实际影响下游任务的跨岗位矛盾，例如同一操作的距离与关卡要求不兼容、事件名或资源单位不一致。
文件名、个人偏好、未展示的实现都不足以举证。每项建议引用两个不同岗位、不同文件中可唯一定位的单行连续原文。
只返回 JSON 对象 {"findings":[{"detail":"具体冲突与玩家受到的影响","recommendation":"建议哪位专家做什么以及如何复验",
"evidence":[{"source":1,"quote":"原文一"},{"source":2,"quote":"原文二"}]}]}。最多三项，依据不足时返回 {"findings":[]}。"""


class Citation(BaseModel):
    source: int = Field(strict=True, ge=1, le=MAX_SOURCES)
    quote: str = Field(min_length=4, max_length=240)


class Finding(BaseModel):
    detail: str = Field(min_length=1, max_length=500)
    recommendation: str = Field(min_length=1, max_length=500)
    evidence: list[Citation] = Field(min_length=2, max_length=2)


class Report(BaseModel):
    findings: list[Finding] = Field(max_length=3)


def _sources(team, run, authors):
    storage, pid = team.services.storage, run["project_id"]
    groups = []
    for author in authors:
        records = read_changes(storage, pid, run["id"], author["id"])
        if records["incomplete"] or records["limited"]:
            continue
        latest = {row["path"]: row for row in records["changes"]}
        group = []
        for path in dict.fromkeys([*author.get("required_artifacts", []), *latest]):
            row = latest.get(path)
            if (not row or row["role"] != author["role"] or row["binary"] or not row["after_revision"]
                    or row["after_size"] > MAX_SOURCE or team.services.redact(path) != path):
                continue
            try:
                if storage.game_file_digest(pid, path) != (row["after_revision"], row["after_size"]):
                    continue
                excerpt, revision = storage.read_game_file_snapshot(pid, path, limit=EXCERPT_CHARS)
            except (OSError, ValueError):
                continue
            if not excerpt.strip() or revision != row["after_revision"] or team.services.redact(excerpt) != excerpt:
                continue
            group.append(dict(task_id=author["id"], role=author["role"], path=path, revision=revision, excerpt=excerpt))
            if len(group) == 2:
                break
        if group:
            groups.append(group)
    # Alternate authors within each role, then alternate roles under the global cap.
    by_role = {}
    for row in zip_longest(*groups):
        for item in row:
            if item:
                by_role.setdefault(item["role"], []).append(item)
    return [item for row in zip_longest(*by_role.values()) for item in row if item][:MAX_SOURCES]


def _current_texts(storage, pid, sources):
    texts = []
    for source in sources:
        try:
            text, revision = storage.read_game_file_snapshot(pid, source["path"], limit=MAX_SOURCE)
        except FileNotFoundError:
            return None
        if revision != source["revision"]:
            return None
        texts.append(text)
    return texts


def _consumer(task):
    return (not task.get("superseded") and not task.get("peer_review")
            and task["role"] not in {"producer", "qa", "playtester"})


def _findings(report, sources, texts, team, run):
    storage, pid = team.services.storage, run["project_id"]
    findings = []
    for finding in report.findings:
        evidence = []
        for citation in finding.evidence:
            if citation.source > len(sources):
                break
            source = sources[citation.source - 1]
            excerpt, quote = source["excerpt"], citation.quote.strip()
            full = texts[citation.source - 1]
            if (len(quote) < 4 or len(quote.splitlines()) != 1 or quote not in excerpt
                    or full.find(quote) != full.rfind(quote)):
                break
            line = 1 + excerpt.count("\n", 0, excerpt.index(quote))
            evidence.append({key: source[key] for key in ("task_id", "role", "path", "revision")})
            evidence[-1].update(line=line, quote=quote)
        if len({item["role"] for item in evidence}) < 2:
            continue
        if len({storage.game_file_key(pid, item["path"]) for item in evidence}) < 2:
            continue
        owners = {item["task_id"] for item in evidence}
        affected = [t["id"] for t in run["tasks"] if _consumer(t) and owners.issubset(t["depends_on"])]
        if affected and finding.detail.strip() and finding.recommendation.strip():
            findings.append(dict(detail=team.services.redact(finding.detail.strip()),
                                 recommendation=team.services.redact(finding.recommendation.strip()),
                                 affected_task_ids=affected, evidence=evidence))
    return findings


def handoff_advice(storage, run, task):
    """Only deliver findings whose two source revisions still belong to this handoff."""
    if (not run.get("runtime_settings", {}).get(PURPOSE) or run["mode"] != "team"
            or run.get("purpose") == "verification" or not _consumer(task)):
        return []
    advice = []
    for review in run.get("handoff_reviews", []):
        if review["status"] != "advice":
            continue
        if (review.get("acceptance_hash") != digest(run.get("acceptance") or {})
                and ("acceptance_hash" in review or run.get("acceptance_history"))):
            continue
        for finding in review["findings"]:
            if task["id"] not in finding["affected_task_ids"]:
                continue
            evidence = finding["evidence"]
            try:
                current = all(e["task_id"] in task["depends_on"]
                              and storage.game_file_digest(run["project_id"], e["path"])[0] == e["revision"]
                              for e in evidence)
            except (OSError, ValueError):
                current = False
            if current:
                advice.append({k: finding[k] for k in ("detail", "recommendation", "evidence")})
    return advice


async def review_handoff(team, run, task):
    if (not run.get("runtime_settings", {}).get(PURPOSE) or run["mode"] != "team"
            or run.get("purpose") == "verification" or not _consumer(task) or len(task["depends_on"]) < 2):
        return
    authors = [t for t in run["tasks"] if t["id"] in task["depends_on"] and t["status"] == "completed"
               and not t.get("superseded") and not t.get("peer_review") and t["role"] not in {"qa", "playtester"}]
    if len({t["role"] for t in authors}) < 2:
        return
    try:
        sources = await asyncio.to_thread(_sources, team, run, authors)
    except (OSError, ValueError):
        return
    storage, pid = team.services.storage, run["project_id"]
    if len({s["role"] for s in sources}) < 2 or len({storage.game_file_key(pid, s["path"]) for s in sources}) < 2:
        return
    contract = run.get("acceptance") or {}
    key = digest([contract, [(s["task_id"], s["path"], s["revision"]) for s in sources]])[:24]
    reviews = run.setdefault("handoff_reviews", [])
    pending_key = (run["id"], key)
    if pending := team._pending_handoff_reviews.get(pending_key):
        # A sibling consuming these same files needs the result before its first write.
        await pending.wait()
        return
    if len(reviews) >= MAX_REVIEWS or any(review["id"] == key for review in reviews):
        return
    # Reserve synchronously before the first model await. An interrupted check stays
    # unverified on disk; a second consumer or a restart cannot spend again on these inputs.
    review = dict(id=key, task_id=task["id"], started_at=now(), finished_at=None, status="unverified",
                  acceptance_hash=digest(contract), tokens=None, findings=[])
    reviews.append(review)
    team._save(run)
    ctx = team._ctx(run, None, "producer", session_id="handoff:" + key)
    if task.get("max_stage_tokens"):
        ctx.token_budget.add_stage(task["id"], task["max_stage_tokens"])
        ctx.budget_stage_id = task["id"]

    calls = []

    def record_call(call):
        previous = review["tokens"] if calls else 0
        calls.append(call)
        counts = (call.get("prompt_tokens"), call.get("completion_tokens"))
        complete = (not call.get("retries") and (call.get("network_attempts") or 0) <= 1
                    and all(type(count) is int and count >= 0 for count in counts))
        review["tokens"] = previous + sum(counts) if previous is not None and complete else None
        team._add_usage(run, {}, ctx.session_id, calls)

    ctx.record_model_call = record_call
    payload = dict(request=run["prompt"][:2000], goal=contract.get("goal", "")[:2000],
                   criteria=[c["description"][:300] for c in contract.get("criteria", [])[:12]],
                   handoff=task["title"], instructions=task["instructions"][:800],
                   sources=[dict(source=i, **s) for i, s in enumerate(sources, 1)])
    messages = [dict(role="system", content=SYSTEM),
                dict(role="user", content=team.services.redact(json.dumps(payload, ensure_ascii=False)))]
    pending = team._pending_handoff_reviews[pending_key] = asyncio.Event()
    try:
        async with asyncio.timeout(30), ctx.lane("llm"):
            reply = await ctx.chat(messages, role_purpose=PURPOSE, optional=True, max_tokens=1200)
        if reply.tool_calls or reply.finish_reason not in (None, "stop") or not isinstance(reply.content, str):
            return
        content = reply.content.strip()
        fenced = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", content, re.DOTALL | re.IGNORECASE)
        report = Report.model_validate_json(fenced.group(1) if fenced else content)
        texts = await asyncio.to_thread(_current_texts, storage, pid, sources)
        if texts is None:
            review["status"] = "stale"
            return
        review["findings"] = _findings(report, sources, texts, team, run)
        if review["findings"]:
            review["status"] = "advice"
        elif not report.findings:
            review["status"] = "no_finding"
    except OptionalRequestSkipped:
        review.update(status="budget_skipped", tokens=0)
    except (JournalError, RecoveryRequired):
        raise  # Preserve the run's own checkpoint and pause semantics.
    except Exception as error:
        # Adapters and malformed model reports can fail independently of production.
        review["error_type"] = type(error).__name__
    finally:
        del team._pending_handoff_reviews[pending_key]
        pending.set()
        review["finished_at"] = now()
        team._emit(run, "producer.handoff_review", review, agent="producer")
        team._save(run)
