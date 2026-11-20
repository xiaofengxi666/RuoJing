"""Bounded, attributable failure evidence across repair and replanning rounds.

This is a derived index of runtime facts, not a judge or an inferred root cause.
Original task records, rollout journals and file-change logs remain authoritative.
"""
import hashlib
import json
import re
import unicodedata

from .plan_tasks import task_session_id

MAX_ISSUES = 64
MAX_OBSERVATIONS = 6
MAX_ATTEMPTS = 4


def excerpt(value, limit=600):
    text = str(value or "").strip()
    return text if len(text) <= limit else text[:limit - 1] + "…"


def identity(kind, detail, *, anchor=""):
    # Only normalize formatting. Numbers, filenames and distinct error messages
    # stay distinct; no semantic/causal equivalence is claimed.
    normalized = re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(detail))).strip()
    raw = json.dumps([kind, anchor, normalized], ensure_ascii=False)
    return "failure_" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]


def issue_identity(issue):
    return identity("acceptance", issue.get("detail", ""), anchor=str(issue.get("id") or ""))


def task_reference(run, task):
    return dict(run_id=run.get("id"), task_id=task["id"], session_id=task_session_id(task))


def check_evidence(record):
    checks = record.get("checks") or record.get("engine_checks") or {}
    return {name: {key: value[key] for key in ("ok", "revision") if key in value}
            for name, value in list(checks.items())[:8] if isinstance(value, dict)}


def attempt_record(run, task):
    changes = task.get("changes") or []
    errors = task.get("tool_errors") or []
    return dict(
        **task_reference(run, task), role=task["role"], round=task.get("recovery_round", "initial"),
        status=task["status"], termination_reason=task.get("termination_reason", ""),
        checks=check_evidence(task),
        intended_work=excerpt(task.get("instructions"), 400),
        reported_result=excerpt(task.get("result")), error=excerpt(task.get("error")),
        changes=[{key: item[key] for key in ("path", "deleted", "edits") if key in item} for item in changes[:12]],
        omitted_changes=max(0, len(changes) - 12),
        evidence_refs=[ref for review in (task.get("review_results") or [])
                       for ref in review.get("evidence_refs", [])][:12],
        tool_errors=[dict(tool=error.get("tool"), call_id=error.get("call_id"),
                          error=excerpt(error.get("error"), 300)) for error in errors[-4:]],
        omitted_tool_errors=max(0, len(errors) - 4),
    )


def refresh(run):
    """Rebuild deterministically, including superseded tasks; safe after restart.

Absence from a later verdict never marks an issue resolved. The index does not
change task/QA state or override the existing acceptance rules.
"""
    issues = {}
    tasks = run.get("tasks") or []

    def observe(task, kind, detail, *, anchor="", source="", extra=None):
        if not detail:
            return
        key = identity(kind, detail, anchor=anchor)
        item = issues.setdefault(key, dict(id=key, kind=kind, detail=excerpt(detail, 1000),
            occurrences=0, task_ids=[], rounds=[], observations=[], attempts=[]))
        observation = dict(**task_reference(run, task), source=source,
                           round=task.get("recovery_round", "initial"), **(extra or {}))
        item["occurrences"] += 1
        if task["id"] not in item["task_ids"]:
            item["task_ids"].append(task["id"])
        if observation["round"] not in item["rounds"]:
            item["rounds"].append(observation["round"])
        item["observations"] = [*item["observations"], observation][-MAX_OBSERVATIONS:]
        item["last_task_index"] = order

    for order, task in enumerate(tasks):
        if task.get("status") in {"failed", "incomplete"}:
            observe(task, "task", task.get("error") or task.get("termination_reason") or "未完成",
                    anchor=task["id"], source="task_outcome",
                    extra=dict(status=task["status"], termination_reason=task.get("termination_reason", "")))
        for error in task.get("tool_errors") or []:
            observe(task, "tool", error.get("error"), anchor=str(error.get("tool") or ""), source="tool_error",
                    extra=dict(tool=error.get("tool"), call_id=error.get("call_id")))
        for name in ("qa", "experience", "peer_review_report"):
            verdict = task.get(name) or {}
            for issue in verdict.get("issues") or []:
                source = "peer_review" if name == "peer_review_report" else name
                review = next((item for item in task.get("review_results", []) if item.get("source") == source), None)
                issue_refs = []
                if review:
                    for ref in review.get("evidence_refs", []):
                        if not issue.get("path") or not ref.get("path") or ref["path"] == issue["path"]:
                            issue_refs.append(ref)
                observe(task, "acceptance", issue.get("detail"), anchor=str(issue.get("id") or ""), source=name,
                        extra=dict(severity=issue.get("severity"), owner=issue.get("owner"),
                                   revision=verdict.get("revision"), reported_passed=verdict.get("passed"),
                                   review_result_id=review.get("id") if review else None,
                                   evidence_refs=issue_refs,
                                   checks=check_evidence(verdict),
                                   acceptance_results=[dict(id=row.get("id"), status=row.get("status"),
                                       detail=excerpt(row.get("detail"), 250))
                                       for row in (verdict.get("acceptance_results") or [])[:8]]))

    for task in tasks:
        if task.get("status") in {"pending", "running"} or task.get("role") in {"qa", "playtester", "producer"}:
            continue
        for key in set(task.get("failure_ids") or []):
            if key in issues:
                issues[key]["attempts"].append(attempt_record(run, task))

    ordered = sorted(issues.values(), key=lambda item: item["last_task_index"], reverse=True)
    repeated = sum(max(0, len(item["rounds"]) - 1) for item in ordered)
    for item in ordered:
        item["attempt_count"] = len(item["attempts"])
        item["attempts"] = item["attempts"][-MAX_ATTEMPTS:]
        item["omitted_observations"] = max(0, item["occurrences"] - len(item["observations"]))
        # These lists also stay bounded; full provenance remains in the run.
        item["task_ids"] = item["task_ids"][-MAX_OBSERVATIONS:]
        item["round_count"] = len(item["rounds"])
        item["rounds"] = item["rounds"][-MAX_OBSERVATIONS:]
        item.pop("last_task_index")
    evidence = dict(version=1, issues=ordered[:MAX_ISSUES], total_issues=len(ordered),
                    omitted_issues=max(0, len(ordered) - MAX_ISSUES), repeated_across_rounds=repeated)
    run["failure_evidence"] = evidence
    return evidence


def ids_for_tasks(run, tasks):
    """Carry earlier causes forward when a failed repair is itself replanned."""
    selected = {task["id"] for task in tasks}
    inherited = {key for task in tasks for key in task.get("failure_ids") or []}
    evidence = refresh(run)
    inherited.update(item["id"] for item in evidence["issues"]
                     if selected.intersection(item["task_ids"]))
    return sorted(inherited)


def brief(run, task=None, *, budget=5000):
    evidence = run.get("failure_evidence") or refresh(run)
    selected = set(task.get("failure_ids") or []) if task is not None else None
    items = [item for item in evidence["issues"] if selected is None or item["id"] in selected]
    if not items:
        return ""
    lines = ["# 跨轮修复证据（历史事实）",
             "先检查现有工程，说明本轮方案相对已试方法的变化，再修改和复验。",
             "以下是历史观测与专家自述，不是当前通过证明；文件改动也不等于问题已解决。",
             "原文可按运行/任务/会话标识在运行回放和任务文件差异中核对。"]
    for item in items[:8]:
        lines.append(f"\n- {item['id']}：{excerpt(item['detail'], 300)}（{item['round_count']} 个轮次，{item['attempt_count']} 次制作尝试）")
        for attempt in item["attempts"][-2:]:
            paths = "、".join(change.get("path", "") for change in attempt["changes"])
            errors = "；".join(f"{error['tool']}：{error['error']}" for error in attempt["tool_errors"])
            lines.append(f"  已试 {attempt['session_id']}（{attempt['round']} / {attempt['status']}）："
                         f"改动文件 {excerpt(paths, 180) or '未记录'}；自述 {excerpt(attempt['reported_result'], 200) or '未记录'}；"
                         f"错误 {excerpt(attempt['error'] or errors, 180) or '未记录'}。")
        for observation in item["observations"][-2:]:
            checks = "; ".join(f"{name}={value.get('ok')}@{value.get('revision', '未知')}"
                               for name, value in observation.get("checks", {}).items())
            lines.append(f"  观测 {observation['session_id']}（{observation['round']} / {observation['source']}）："
                         f"版本 {observation.get('revision') or '未记录'}；检查 {excerpt(checks, 220) or '见原报告'}"
                         + (f"；工具 {observation['tool']} / 调用 {observation.get('call_id')}" if observation.get("tool") else "")
                         + "。")
    omitted = max(0, len(items) - 8) + evidence["omitted_issues"]
    if omitted:
        lines.append(f"另有 {omitted} 项历史问题未展开，请核对完整运行记录。")
    text = "\n".join(lines)
    suffix = "\n…证据摘要已截断；完整事实保留在运行记录与回放中。"
    return text if len(text) <= budget else text[:max(0, budget - len(suffix))] + suffix[:budget]
