"""Durable human gate before a declared task may start its Agent."""
import json

from .permissions import POLICY_VERSION, fingerprint
from .plan_tasks import task_session_id
from .rollout import RecoveryRequired, SessionJournal, rollout_dir


class TaskApprovalDenied(RecoveryRequired):
    """An explicit stage rejection ends the run; replanning must not bypass it."""


def start_task_revision(task, request):
    """Move the reviewed delivery into history before starting a fresh worker journal."""
    previous = dict(session_id=task_session_id(task), **request)
    for field in ("result", "artifacts", "changes", "steps", "termination_reason", "diagnostics",
                  "tool_errors", "engine_checks", "blender_artifacts", "playtests", "experience", "qa",
                  "peer_review_report", "review_results", "visual_reviews", "strategy_comparisons",
                  "started_at", "finished_at", "codex_thread_id", "claude_code_session_id"):
        if field in task:
            previous[field] = task.pop(field)
    task.setdefault("review_history", []).append(previous)
    task.pop("session_resume", None)
    task.update(status="running", review_pending=False, started_at=None, finished_at=None,
                result="", error="", termination_reason="", artifacts=[])


def require_task_approval(storage, run, task, *, after=False, redact=None):
    if not task.get("review_after" if after else "approval"):
        return
    spec = {key: task.get(key) for key in ("id", "role", "title", "instructions", "depends_on", "required_artifacts",
                                          "canvas_node_ids", "skill_ids", "model", "tools", "retries", "max_stage_tokens")}
    key = "stage"
    if task.get("owned_files"):
        spec["owned_files"] = task["owned_files"]
    if after:
        spec.update(result=task.get("result", ""), artifacts=task.get("artifacts", []),
                    revision=storage.game_revision(run["project_id"]))
        if history := task.get("review_history"):
            spec.update(review_round=len(history), review_feedback=history[-1]["feedback"])
            key = f"stage:revision:{len(history)}"
    target = fingerprint([POLICY_VERSION, run["id"], spec, run.get("acceptance")])
    journal = SessionJournal(rollout_dir(storage, run["project_id"], run["id"]),
        dict(project_id=run["project_id"], run_id=run["id"],
             session_id=("review:" if after else "approval:") + task["id"], role="human"), redact=redact)
    if not journal.latest("checkpoint"):
        journal.append("checkpoint", {"kind": "task_approval", "task_id": task["id"], "messages": []})
    record = journal.tool_record(key)
    tool = "approve_task_result" if after else "approve_task"
    call = dict(id=key, name=tool, arguments=json.dumps(spec, ensure_ascii=False))
    if record and record["type"] == "tool.resolved" and record["data"]["decision"] == "skip":
        raise TaskApprovalDenied(f"用户拒绝阶段「{task['title']}」，本次运行已结束。")
    if record and record["data"].get("approval_target") == target:
        if record["type"] == "tool.completed":
            return
        if after and record["type"] == "tool.resolved" and record["data"]["decision"] == "revise":
            return dict(feedback=record["data"]["value"], revision=spec["revision"], requested_at=record["ts"])
        if record["type"] == "tool.resolved" and record["data"]["decision"] == "retry":
            journal.append("tool.completed", {"key": key, "call": call, "approval_target": target, "ok": True})
            return
    # 旧批准或旧请求绑定的目标与当前不同：产出、工程版本或任务范围在等待期间变了，明确告诉用户为何再问一次。
    changed = bool(record and record["data"].get("approval_target") not in (None, target))
    if after:
        message = (f"阶段「{task['title']}」的产出在等待确认期间有变化（工程版本或任务范围已更新），请重新查看后确认，下游才会开始。拒绝将结束本次运行。"
                   if changed else f"阶段「{task['title']}」已产出，请查看工程中的风格或操作手感，确认后下游才能开始。拒绝将结束本次运行。")
    else:
        message = (f"阶段「{task['title']}」的任务范围已变化，请重新确认；拒绝此阶段将结束本次运行。"
                   if changed else f"阶段「{task['title']}」尚未开始。请确认任务范围；拒绝此阶段将结束本次运行。")
    if not record or record["type"] != "tool.approval_required" or record["data"].get("approval_target") != target:
        permission = dict(policy_version=POLICY_VERSION, tool=tool, decision="ask", rule="task_review" if after else "task_gate",
                          reason=message, target=target, arguments_hash=fingerprint(spec), call_key=key,
                          task_id=task["id"], actor="policy")
        journal.append("permission.decided", permission)
        journal.append("tool.approval_required", {"key": key, "call": call, "approval_target": target,
                                                  "message": message, "permission": permission})
    raise RecoveryRequired(message)
