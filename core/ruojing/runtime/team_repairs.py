"""Recover a stalled plan, resume sessions and schedule bounded repair rounds."""
from typing import TYPE_CHECKING
from ..events import now
from .adapters import CLI_RUNTIMES
from . import repair_plan, team_recovery
from .evolution import DEFAULT_PATIENCE, check_saturation_stop
from .routing import CAPACITY_FAILURES, needs_escalation
from .peer_review import schedule_reviews
from .prompts import PROGRESS_LIMIT
from . import tuning_integration
from . import team_champions

if TYPE_CHECKING:
    from .team import Team


async def recover(team: "Team", run: dict, project: dict) -> None:
    """Unfinished work goes back to the producer; a failed final QA verdict becomes fix tasks.
    Each path has its own budget, so a failed fix round can still be replanned."""
    if team_recovery.controlled_graph(run):
        return
    settings = run.get("runtime_settings") or team.services.settings.section("agent")
    max_replans = team_recovery.replan_limit(run, settings)
    max_fixes = team_recovery.fix_limit(run, settings)
    recovery = run.setdefault("recovery", {"replans": 0, "fixes": 0})
    if run.get("tuning_review"):
        # No free-form replanning after approval. Only bounded repairs under the same contract.
        while recovery["fixes"] < max_fixes:
            round_no = recovery["fixes"] + 1
            request = tuning_integration.repair_request(team.services, run, round_no)
            if not request or not team._fix_round(run, project, round_no, max_fixes=max_fixes, request=request):
                break
            recovery["fixes"] = round_no
            team._save(run)
            await team._run_tasks(run)
        return
    latest_checkpoint = None
    if max_fixes > 0 and team_recovery.needs_checkpoint(run, recovery["fixes"]):
        label = f"第 {recovery['fixes']} 轮修复后" if recovery["fixes"] else "初始制作与验收"
        latest_checkpoint = team_champions.checkpoint(team, run, label, recovery["fixes"])
    patience = int(settings.get("champion_patience", DEFAULT_PATIENCE))
    while True:
        if team._pending_steering(run):
            return
        if run.get("goal_mode") and latest_checkpoint:
            if latest_checkpoint["critical_regression"]:
                team_champions.restore_if_regressed(team, run, latest_checkpoint, "本轮修复引发严重退化")
            stopped, stop_reason = check_saturation_stop(run, patience=patience)
            if stopped:
                team_champions.restore_if_regressed(team, run, latest_checkpoint, "修复进入饱和且末轮弱于历史最佳版本")
                team._emit(run, "log", {"level": "warning", "message": stop_reason})
                team._save(run)
                return
        active = team._active_tasks(run)
        path = team_recovery.recovery_path(active)
        if path == "stalled":
            team._emit(run, "log", {"level": "warning",
                "message": "工具调用反复失败或结果持续不变，已保留成果并停止自动重规划；修正阻碍后可发起新任务。"})
            return
        if path == "unfinished":
            if not team._resume_sessions(run, settings):
                if recovery["replans"] >= max_replans:
                    if run.get("goal_mode"):
                        team_champions.restore_if_regressed(team, run, latest_checkpoint, "重规划预算已用尽且末轮存在退化")
                    return
                if needs_escalation(active):
                    team._escalate_route(run, "局部任务未能完成，升级后在现有成果上重新规划")
                if not await replan(team, run, project, recovery["replans"] + 1):
                    if run.get("goal_mode"):
                        team_champions.restore_if_regressed(team, run, latest_checkpoint, "重规划未产生新计划且末轮存在退化")
                    return
        else:
            next_round = recovery["fixes"] + 1
            if next_round > max_fixes or not team._fix_round(run, project, next_round, max_fixes=max_fixes):
                if run.get("goal_mode"):
                    reason = ("修复预算已用尽且末轮存在退化" if path == "build_budget"
                              else "修复轮次结束且末轮弱于历史最佳版本")
                    team_champions.restore_if_regressed(team, run, latest_checkpoint, reason)
                return
            recovery["fixes"] = next_round
            team._save(run)
        await team._run_tasks(run)
        if max_fixes > 0:
            latest_checkpoint = team_champions.checkpoint(team, run, f"第 {recovery['fixes']} 轮修复后", recovery["fixes"])


def resume_sessions(team: "Team", run: dict, settings: dict) -> bool:
    """步数用完且有新进展的任务回到原会话追加步数；开启原会话切模型开关时，能力受限的制作任务原地切换更强模型继续。"""
    escalate = settings.get("session_resume_escalate_model") is True
    resumed = team_recovery.resume_sessions(
        run, limit=int(settings.get("max_session_resumes", 0) or 0),
        llm_cfg=team.services.settings.section("llm") if escalate else None,
        storage=team.services.storage, on_change=team._task_changed, escalate_route=team._escalate_route,
    )
    if not resumed:
        return False
    plain = 0
    for task, esc in resumed:
        if esc is None:
            plain += 1
        else:
            team._emit(run, "log", {"level": "warning", "message":
                f"{esc['reason']}：{task['title']}（{esc['from_model']} → {esc['to_model']}）"})
    if plain:
        team._emit(run, "log", {"level": "warning", "message":
            f"{plain} 个任务达到步数上限且有新进展，在原会话追加步数继续，不重新规划"})
    team._save(run)
    return True


async def replan(team: "Team", run: dict, project: dict, round_no: int) -> bool:
    """The producer reads what happened and submits new tasks for the unfinished part of the plan."""
    active = team._active_tasks(run)
    unfinished = [t for t in active if t["status"] != "completed"]
    done = [t["id"] for t in active if t["status"] == "completed"]
    team._set_status(run, "planning")
    team._emit(run, "log", {"level": "warning",
                            "message": f"{len(unfinished)} 个任务未完成，制作人正在进行第 {round_no} 轮重新规划"})
    role = team._roles(run)["producer"]
    ctx = team._ctx(run, None, role.id, session_id=f"replan:{round_no}")
    ctx.state["recovery"] = {"done": done, "taken": [t["id"] for t in run["tasks"]]}
    focus = "\n".join(f"{task['title']} {(task.get('error') or '')[:PROGRESS_LIMIT]}" for task in unfinished)
    agent = team._producer_agent(run, project, role, ctx, focus=focus)
    result = await agent.run(team._replan_brief(run, project, done))
    team._add_usage(run, result.usage, ctx.session_id, result.model_calls)
    run["recovery"]["replans"] = round_no
    plan = ctx.state.get("plan")
    if not plan:
        if result.status == "failed" or run.get("team_fusion") or run.get("runtime") in CLI_RUNTIMES:
            # 模型本身不可用时，原样重试只会再次失败。
            team._emit(run, "log", {"level": "error", "message": f"重新规划失败：{result.text}"})
            team._set_status(run, "running")
            return False
        team._emit(run, "log", {"level": "warning", "message": "制作人未提交补救计划，按原任务重试未完成部分"})
        plan = team._retry_plan(run, unfinished, round_no)
    tasks = team_recovery.prepare_replan(run, plan, unfinished, round_no,
                                         roles=team._roles(run), engine=project["engine"])
    team._fusion_escalate(run, tasks, [task for task in unfinished
        if task.get("termination_reason") in CAPACITY_FAILURES], "执行模型未完成任务，领导模型接管此项补救")
    run["tasks"].extend(tasks)
    run.setdefault("replans", []).append({"round": round_no, "summary": plan["summary"],
                                          "replaced": [t["id"] for t in unfinished], "tasks": [t["id"] for t in tasks]})
    team._set_status(run, "running")
    team._emit(run, "plan.created", {"summary": f"第 {round_no} 轮补救：{plan['summary']}", "tasks": run["tasks"]})
    return True


def fix_round(team: "Team", run: dict, project: dict, round_no: int, *, max_fixes: int | None = None, request=None) -> bool:
    """Plan focused repairs and regression checks from the latest applicable verdicts."""
    request = request or repair_plan.repair_request(run, team.services.storage, project["engine"], round_no)
    if not request:
        return False
    if request.escalation_reason:
        team._escalate_route(run, request.escalation_reason)
    if max_fixes is None:
        settings = run.get("runtime_settings") or team.services.settings.section("agent")
        max_fixes = team_recovery.fix_limit(run, settings)
    previous = {run.get("tuning_gate_id"), run.get("final_playtest_id"), run.get("final_qa_id")}
    followup, owners = repair_plan.plan_repairs(run, project["engine"], team._roles(run), request,
                                                round_no, max_fixes)
    if request.escalation_reason:
        team._fusion_escalate(run, followup, owners, "验收发现严重问题或修复仍未通过，领导模型接管此项修复")
    if run.get("tuning_review"):
        tuning_integration.begin_repair(run, previous, followup)
    run["tasks"].extend(followup)
    if run.get("tuning_review"):
        schedule_reviews(team, run)
        tuning_integration.insert_gate(run)
    team._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
    return True


def fusion_escalate(team: "Team", run, tasks, sources, reason):
    """At most one maker task per run, inside the existing recovery budgets."""
    fusion = run.get("team_fusion")
    if not fusion or run.get("fusion_escalations") or fusion["lead_model"] == fusion["executor_model"]:
        return
    roles = {source["role"] for source in sources} - {"producer", "qa", "playtester"}
    task = next((task for task in tasks if task["role"] in roles
                 and not task.get("peer_review") and not task.get("model")), None)
    if task:
        task["fusion_escalated"] = True
        run["fusion_escalations"] = [dict(task_id=task["id"], reason=reason, at=now())]
        team._emit(run, "log", {"level": "warning", "message": reason + "：" + task["title"]})
