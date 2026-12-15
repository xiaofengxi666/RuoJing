"""Recover a run from its task journals. The coordinator owns leases, status and scheduling."""
from .plan_tasks import task_session_id
from .rollout import JournalError, RecoveryRequired, SessionJournal, merge_notes, rollout_dir
from .scheduler import TERMINAL, can_advance


def load_journals(run, storage, redact) -> list[SessionJournal]:
    root = rollout_dir(storage, run["project_id"], run["id"])
    journals = [SessionJournal.existing(path, redact=redact) for path in sorted(root.glob("*.jsonl"))]
    for journal in journals:
        if journal.identity["project_id"] != run["project_id"] or journal.identity["run_id"] != run["id"]:
            raise JournalError("执行日志不属于当前运行。")
        if not journal.latest("checkpoint"):
            raise JournalError("执行日志缺少检查点，不能从头重放。")
    return journals


def pending_calls(journals, registry) -> list[dict]:
    return [item for journal in journals for item in journal.pending(registry)]


def require_stream_checkpoint(run, journals, pending, budget, request_id):
    """Only re-enter the interrupted main sampling step, never a tool or a new session."""
    if (not request_id or run.get("status") != "interrupted" or run.get("pause_reason") != "model_connection"
            or run.get("runtime") != "native" or run.get("mode") != "agent" or run.get("phase") != "tasks"
            or run.get("resume_count") or run.get("recovery_error") or run.get("pending_calls") != [] or pending
            or len(run["tasks"]) != 1 or len(journals) != 1):
        raise RecoveryRequired("运行状态已变化或仍有调用待核对，不能自动续作。")
    task, journal = run["tasks"][0], journals[0]
    checkpoint = journal.latest("checkpoint")
    calls = checkpoint.get("result", {}).get("model_calls", [])
    last = calls[-1] if calls else {}
    if (task["status"] != "pending" or task["role"] != "agent" or journal.identity["role"] != "agent"
            or journal.identity["session_id"] != task_session_id(task) or journal.events[-1]["type"] != "checkpoint"
            or checkpoint.get("execution", {}).get("phase") != "sample" or last.get("request_id") != request_id
            or last.get("source") == "tool" or last.get("purpose") != "task" or last.get("status") != "failed"
            or last.get("error_code") != "incomplete_stream"):
        raise RecoveryRequired("检查点与中断的主模型请求不符，不能自动续作。")
    entries = budget.data["entries"] if budget else []
    if (not entries or entries[-1]["status"] != "unknown"
            or entries[-1].get("accounting", {}).get("request_id") != request_id
            or not budget.snapshot()["remaining"]):
        raise RecoveryRequired("缺少断流请求的预算预留或预算已用尽，不能自动续作。")


def resolve_calls(run, journals, pending, resolutions) -> bool:
    """Validate the full batch first. Return whether a new run-wide grant must be persisted."""
    known = {(item["session_id"], item["key"]) for item in pending}
    supplied = [(item["session_id"], item["key"]) for item in resolutions]
    if len(set(supplied)) != len(supplied) or any(key not in known for key in supplied):
        raise RecoveryRequired("待核对调用已改变，请刷新运行详情后重试。")
    by_session = {j.identity["session_id"]: j for j in journals}
    # Check the entire batch before writing any user's decisions.
    for item in resolutions:
        allow_run = item["decision"] == "allow_run"
        by_session[item["session_id"]].validate_resolution(
            item["key"], "retry" if allow_run else item["decision"], item.get("value", ""),
            scope="run" if allow_run else "call")
    # Explicit skip/retry choices win; otherwise reconnect known paid work on resume/startup.
    resolutions = [*resolutions, *(dict(session_id=item["session_id"], key=item["key"], decision="reconnect")
        for item in pending if item.get("resumable") and (item["session_id"], item["key"]) not in supplied)]
    granted = False
    for item in resolutions:
        journal = by_session[item["session_id"]]
        if item["decision"] == "allow_run":
            # 本次调用照常放行，同时记下范围：同一运行内相同规则和工具的后续调用不再询问。
            grant = journal.resolve(item["key"], "retry", scope="run")
            if grant not in run.setdefault("permission_grants", []):
                run["permission_grants"].append(grant)
                granted = True
        else:
            journal.resolve(item["key"], item["decision"], item.get("value", ""))
    return granted


def restore_tasks(run, journals, pending) -> str | None:
    """Restore task state and return the reason to stay paused, if any."""
    for journal in journals:
        for event in journal.events:
            state = event["data"].get("state", {})
            merge_notes(run.setdefault("notes", []), state.get("team_notes", []))
            for key in ("skill_loads", "skill_reference_reads", "knowledge_reads", "canvas_reads", "game_wiki_searches"):
                if loads := state.get(key):
                    merge_notes(run.setdefault(key, []), loads)

    # Rebuild parked tasks from their journals, including a crash between journaling and the task snapshot.
    by_session = {task_session_id(task): task for task in run["tasks"] if task["status"] not in TERMINAL}
    questions: dict[str, list] = {}
    for item in pending:
        if item.get("scope") == "task" and item["session_id"] in by_session and run["phase"] == "tasks":
            questions.setdefault(item["session_id"], []).append(item)
    for task in run["tasks"]:
        if calls := questions.get(task_session_id(task)):
            task.update(status="waiting_for_user", waiting_calls=calls, finished_at=None)
        elif task["status"] in {"running", "waiting_for_user"}:
            task.update(status="pending", finished_at=None)
            task.pop("waiting_calls", None)
    if pending:
        if len(pending) != sum(map(len, questions.values())):
            return "中断时有工具执行结果未确认，请核对后继续。"
        if not can_advance(run["tasks"]):
            return "等待用户回答任务问题。"
    return None


def answer_questions(run, resolutions, *, storage, redact, registry, on_change) -> None:
    """Answer only parked task calls while independent work is still running."""
    waiting = {task_session_id(task): task for task in run["tasks"]
               if task["status"] == "waiting_for_user"}
    root = rollout_dir(storage, run["project_id"], run["id"])
    journals = {}
    seen = set()
    for resolution in resolutions:
        session_id, key = resolution["session_id"], resolution["key"]
        task = waiting.get(session_id)
        if (not task or resolution["decision"] not in {"answer", "skip"}
                or (session_id, key) in seen):
            raise RecoveryRequired("只能回答正在等待用户的任务级问题，请刷新运行详情后重试。")
        if session_id not in journals:
            journals[session_id] = SessionJournal(root, dict(project_id=run["project_id"], run_id=run["id"],
                session_id=session_id, role=task["role"]), redact=redact)
        journal = journals[session_id]
        if not any(item["key"] == key and item.get("scope") == "task" for item in journal.pending(registry)):
            raise RecoveryRequired("待回答问题已改变，请刷新运行详情后重试。")
        journal.validate_resolution(key, resolution["decision"], resolution.get("value", ""))
        seen.add((session_id, key))
    for item in resolutions:
        journals[item["session_id"]].resolve(item["key"], item["decision"], item.get("value", ""))
    for session_id, journal in journals.items():
        task = waiting[session_id]
        if remaining := journal.pending(registry):
            task["waiting_calls"] = remaining
        else:
            task.update(status="pending", finished_at=None)
            task.pop("waiting_calls", None)
        on_change(task)
