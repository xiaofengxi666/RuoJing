"""Read-only, cross-project attention summaries; execution remains owned by Team."""
from datetime import datetime, timezone

RECENT_COMPLETIONS = 30


def attention(run):
    status = run.get("status")
    if status == "awaiting_approval":
        return "review_plan", "待确认计划", "确认制作范围后继续执行。"
    if status == "running" and any(task.get("status") == "waiting_for_user" for task in run.get("tasks", [])):
        return "answer", "待回答问题", "有任务正在等待回答，其他分支可继续制作。"
    if status == "interrupted":
        if run.get("pause_reason") == "run_token_budget" or (run.get("token_budget") or {}).get("blocked"):
            return "budget", "待调整预算", "本轮额度不足，请检查用量并决定是否继续。"
        pending = run.get("pending_calls") or []
        if any(call.get("reason") == "question" for call in pending):
            return "answer", "待回答问题", "专家需要你的补充信息，回答后可继续制作。"
        if any(call.get("reason") == "approval" for call in pending):
            return "approval", "待确认操作", "请查看待执行操作并决定是否允许。"
        return "resume", "待恢复运行", run.get("recovery_error") or run.get("error") or "核对中断记录后继续。"
    if status == "failed":
        return "failed", "待处理失败", run.get("error") or "查看失败原因与已经保存的产出。"
    if status == "incomplete":
        return "incomplete", "待完善交付", run.get("error") or "本轮仍有任务或验收未完成。"
    return None


def overview(services, team, scheduler):
    items, problems, completed = [], [], []
    counts = dict(running=0, queued=0, awaiting_action=0, pending_reports=0)
    for project in services.storage.list_projects():
        pid = project["id"]
        try:
            records = [*services.storage.active_runs(pid), *services.storage.runs_page(pid, limit=1)["items"],
                       *services.storage.run_index.recent_completed(pid, RECENT_COMPLETIONS)]
            live = {rid: run for rid, run in team.runs.items() if run["project_id"] == pid}
            runs = {run["id"]: run for run in records}
            runs.update(live)
            ordered = sorted(runs.values(), key=lambda run: (run["created_at"], run["id"]), reverse=True)
            for index, run in enumerate(ordered):
                status = run["status"]
                counts["running"] += status in {"planning", "running"}
                counts["queued"] += status == "queued"
                if status == "completed":
                    completed.append(dict(project_id=pid, project_name=project["name"], run_id=run["id"],
                                          title=run["prompt"][:160], finished_at=run.get("finished_at") or run["created_at"]))
                action = attention(run)
                # Old failures remain in history; only the latest result asks for attention.
                if not action or (status in {"failed", "incomplete"} and index != 0):
                    continue
                kind, label, detail = action
                items.append(dict(project_id=pid, project_name=project["name"], run_id=run["id"],
                                  title=run["prompt"][:160], kind=kind, label=label, detail=detail[:500],
                                  created_at=run["created_at"]))
            pending = scheduler.report_outbox.summary(pid)
            counts["pending_reports"] += len(pending)
            if pending:
                problems.append(dict(kind="reports", project_id=pid, project_name=project["name"],
                                     detail=f"{len(pending)} 份成果汇报等待生成，后台会自动重试。"))
        except (OSError, ValueError, KeyError):
            problems.append(dict(kind="project", project_id=pid, project_name=project["name"],
                                 detail="暂时无法读取项目运行记录，请检查项目目录。"))
    running = scheduler.worker is not None and not scheduler.worker.done()
    if scheduler.last_error:
        problems.append(dict(kind="scheduler", detail=scheduler.last_error))
    elif not running:
        problems.append(dict(kind="scheduler", detail="常驻调度器未运行，请检查核心服务状态。"))
    counts["awaiting_action"] = len(items)
    items.sort(key=lambda item: (item["kind"] in {"failed", "incomplete"}, item["created_at"], item["run_id"]))
    completed.sort(key=lambda item: (item["finished_at"], item["run_id"]), reverse=True)
    return dict(checked_at=datetime.now(timezone.utc).isoformat(), counts=counts, items=items, completed=completed[:RECENT_COMPLETIONS],
                problems=problems, scheduler=dict(running=running, last_tick_at=scheduler.last_tick_at))
