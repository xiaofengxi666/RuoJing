"""Bounded recovery after task execution. Interrupted runs are handled by run_recovery."""
from typing import Literal

from ..acceptance import contract_hash
from ..events import now
from .creation_policy import constrain_plan
from .failures import ids_for_tasks
from .plan_tasks import active_tasks, ensure_selected_checks, planned_task
from .routing import in_session_escalation
from .team_delivery import missing_artifacts


def controlled_graph(run: dict) -> bool:
    """A replacement graph would lose the user's phase allocation or review gate."""
    return any(task.get("max_stage_tokens") or task.get("review_after") for task in run["tasks"])


def fix_limit(run: dict, settings: dict) -> int:
    limit = run.get("production", {}).get("max_fix_rounds", int(settings.get("max_fix_rounds", 2)))
    return max(limit, 4) if run.get("goal_mode") else limit


def replan_limit(run: dict, settings: dict) -> int:
    limit = int(settings.get("max_replans", 1))
    return max(limit, 3) if run.get("goal_mode") else limit


def needs_checkpoint(run: dict, round_no: int) -> bool:
    checkpoints = (run.get("champion") or {}).get("checkpoints") or []
    previous = checkpoints[-1] if checkpoints else {}
    coverage = (previous.get("metrics") or {}).get("coverage") or {}
    contract = run.get("acceptance")
    checksum = contract_hash(contract) if contract else None
    return not coverage or coverage["contract_hash"] != checksum or previous["round"] != round_no


def recovery_path(active: list[dict]) -> Literal["stalled", "build_budget", "unfinished", "review"]:
    """A stalled loop stops all automatic work. The build reserve only allows verified repairs."""
    if any(task.get("termination_reason") in {"stalled_tool_errors", "repeated_tool_errors", "loop_capped"}
           or (task.get("status") != "completed" and (task.get("diagnostics") or {}).get("loop_capped"))
           for task in active):
        return "stalled"
    if any(task.get("termination_reason") == "build_budget" for task in active):
        return "build_budget"
    if any(task["status"] != "completed" for task in active):
        return "unfinished"
    return "review"


def _switch_model(run, task, escalation, round_no, limit, storage, escalate_route):
    prev_reason = task.get("termination_reason", "")
    if escalation["mode"] == "fusion":
        task["fusion_escalated"] = True
        run["fusion_escalations"] = [dict(task_id=task["id"], reason=escalation["reason"], at=now(), in_session=True)]
    else:
        task["model_escalated"] = True
        task["model_tier_override"] = "complex"
        if (run.get("routing") or {}).get("strategy") == "focused":
            escalate_route(run, escalation["reason"])
    task.setdefault("model_switches", []).append(dict(
        round=round_no, from_model=escalation["from_model"], to_model=escalation["to_model"],
        mode=escalation["mode"], reason=prev_reason, at=now(),
    ))
    reopen = dict(
        round=round_no, limit=max(limit, round_no), kind="model_escalation",
        from_model=escalation["from_model"], to_model=escalation["to_model"], task_reason=prev_reason,
    )
    if prev_reason == "missing_artifacts":
        reopen["missing_artifacts"] = missing_artifacts(storage, run, task)
    return reopen


def resume_sessions(run: dict, *, limit: int, llm_cfg: dict | None, storage,
                    on_change, escalate_route) -> list[tuple[dict, dict | None]]:
    """Reopen eligible sessions in order so the first model switch consumes the fusion allowance."""
    if run.get("purpose") == "verification":
        return []
    resumed = []
    active = active_tasks(run)
    for task in active:
        if task.get("peer_review") or task.get("status") not in {"incomplete", "failed"}:
            continue
        escalation = in_session_escalation(run, task, llm_cfg) if llm_cfg is not None else None
        progress = int((task.get("diagnostics") or {}).get("progress_calls", 0))
        round_no = int(task.get("session_resumes", 0)) + 1
        if escalation:
            reopen = _switch_model(run, task, escalation, round_no, limit, storage, escalate_route)
        elif (task["status"] == "incomplete" and task.get("termination_reason") == "max_steps"
              and round_no <= limit and progress > int(task.get("resume_progress", 0))):
            reopen = {"round": round_no, "limit": limit}
        else:
            continue
        task.update(status="pending", error="", finished_at=None, session_resumes=round_no,
                    resume_progress=progress, session_resume=reopen)
        on_change(run, task)
        resumed.append((task, escalation))
    if not resumed:
        return []
    for task in active:
        # The scheduler will skip these again if their upstream still fails.
        if task["status"] == "skipped" and str(task.get("error", "")).startswith("上游任务未成功"):
            task.update(status="pending", error="", finished_at=None)
            on_change(run, task)
    recovery = run.setdefault("recovery", {"replans": 0, "fixes": 0})
    recovery["session_resumes"] = recovery.get("session_resumes", 0) + len(resumed)
    switches = sum(escalation is not None for _, escalation in resumed)
    if switches:
        recovery["session_model_switches"] = recovery.get("session_model_switches", 0) + switches
    return resumed


def prepare_replan(run: dict, plan: dict, unfinished: list[dict], round_no: int, *,
                   roles: dict, engine: str) -> list[dict]:
    """Validate replacements and final reviewers before retiring any existing work."""
    plan = constrain_plan(plan, run, roles, engine)
    tasks = [planned_task(task, engine, roles, run) for task in plan["tasks"]]
    ensure_selected_checks(run, tasks, run["tasks"])
    failure_ids = ids_for_tasks(run, unfinished)
    for task in tasks:
        task.update(failure_ids=list(failure_ids), recovery_round=f"replan:{round_no}")
    for task in unfinished:
        task["superseded"] = True
    return tasks
