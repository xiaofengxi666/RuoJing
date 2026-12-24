"""Schedule tasks, dispatch workers, and record task results and project map changes."""
from typing import TYPE_CHECKING
import asyncio
import json
from dataclasses import replace
from ..events import now
from ..acceptance import contract_hash
from ..code_view import (extract_notes_from_text, load_project_map_notes, merge_project_map,
                         save_project_map_notes, scan_project_map, take_project_map_notes)
from ..capabilities import BROWSER_ENGINES
from ..playtesting import scenario_key
from ..verification import assert_revision
from .adapters import get_runtime
from .task_worker import TaskSpec, plan_worker
from .computer_use import connect_blender
from .rollout import RecoveryRequired
from .scheduler import check_graph, execute
from .workflows import CAPABILITY_LABELS
from .production_routes import route_task_error
from .creation_policy import role_enabled
from .tools import ToolContext
from .task_approval import require_task_approval, start_task_revision
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .peer_review import REVIEW_TOOLS, review_scope, schedule_reviews
from .handoff_review import review_handoff
from . import tuning_integration
from . import team_execution

if TYPE_CHECKING:
    from .team import Team


# 调用外部生成服务或 Blender 的工具耗时远超普通推理；下游数相同时这类任务先开工，与较短的任务重叠执行。
SLOW_TOOLS = {"generate_3d_model": 2, "rig_and_animate": 2, "render_sprites": 2, "build_parametric_model": 2,
              "generate_image": 1}


async def run_tasks(team: "Team", run: dict) -> None:
    """Only pending tasks start; tasks finished in earlier rounds just satisfy dependencies."""
    if run.get("tuning_review"):
        tuning_integration.check_contract(run)
    elif run.get("mode") != "agent" and run.get("purpose") != "verification" and schedule_reviews(team, run):
        check_graph(run["tasks"])
        team._emit(run, "plan.created", {"summary": "已安排针对性专家交叉复核", "tasks": run["tasks"]})
        team._save(run)
    limit = int(team.services.settings.get("concurrency.tasks", 2))
    wakeup = team._task_wakeups.setdefault(run["id"], asyncio.Event())

    async def dispatch(current, task):
        if current.get("tuning_review"):
            if task["id"] == current["tuning_gate_id"]:
                await tuning_integration.integrate(team.services, current, task)
                team._task_changed(current, task)
                return
            if task["id"] in {current.get("final_playtest_id"), current.get("final_qa_id")}:
                await asyncio.to_thread(tuning_integration.validated, team.services, current, evidence=False)
        await team._work(current, task)

    work = plan_worker(run, team.services.storage, dispatch)
    try:
        await execute(run["tasks"], work, limit=limit,
                      on_change=lambda task: team._task_changed(run, task), preserve_on_cancel=True,
                      duration=lambda task: team._expected_duration(task, run),
                      on_pause=lambda error: team._request_pause(run, error),
                      pending_pause=lambda: team._pausing.get(run["id"]), wakeup=wakeup)
    finally:
        team._pausing.pop(run["id"], None)

    if run.get("project_baselines") and not team._pending_steering(run) and all(
            task["status"] == "completed" for task in team._active_tasks(run)):
        if run.get("tuning_review"):
            await asyncio.to_thread(tuning_integration.validated, team.services, run, evidence=False)
        await team_execution.replay_baselines(team, run)
        if run.get("tuning_review"):
            tuning_integration.flag_conflict(team.services, run)


def expected_duration(team: "Team", task: dict, run: dict | None = None) -> int:
    """Rank by the slowest generation tool the role can use; plain reasoning roles rank 0."""
    role = team._roles(run).get(task["role"])
    return max((SLOW_TOOLS.get(tool, 0) for tool in role.tools), default=0) if role else 0


async def work(team: "Team", run: dict, task: dict) -> None:
    if run.get("purpose") == "verification":
        assert_revision(team.services.storage, run["project_id"], run["verification"]["expected_revision"])
    spec = TaskSpec.from_mapping(task)
    require_task_approval(team.services.storage, run, task, redact=team.services.redact)
    while True:
        if task.get("review_pending"):
            request = require_task_approval(team.services.storage, run, task, after=True, redact=team.services.redact)
            if request is None:
                task.update(status="completed", review_pending=False)
                team._task_changed(run, task)
                return
            start_task_revision(task, request)
            team._task_changed(run, task)  # Persist the round before the new worker can issue a tool call.
        ctx = team._ctx(run, spec.id, spec.role)
        try:
            outcome = await dispatch_hook(ctx, "task_start", status=task["status"], title=task["title"])
            require_hook(outcome)
            remember_notes(ctx, outcome)
            await review_handoff(team, run, task)
            await work_impl(team, run, task, ctx, spec)
        except HookBlocked as error:
            task.update(status="incomplete", termination_reason="hook_blocked", error=str(error), finished_at=now())
            team._task_changed(run, task)
        finally:
            await dispatch_hook(ctx, "task_end", status=task["status"], termination_reason=task.get("termination_reason", ""))
        if not task.get("review_pending"):
            return


async def work_impl(team: "Team", run: dict, task: dict, ctx: ToolContext, spec: TaskSpec | None = None) -> None:
    spec = spec or TaskSpec.from_mapping(task)
    project = team.services.storage.get_project(run["project_id"])
    route = run.get("production_route", "auto")
    if error := route_task_error(route, task):
        task.update(status="incomplete", termination_reason="production_route_conflict", error=error,
                    result=error, finished_at=now())
        team._task_changed(run, task)
        return
    role = team._roles(run)[task["role"]]
    if role.id == "qa" and not role_enabled(run, "playtester") and project["engine"] in BROWSER_ENGINES:
        role = replace(role, tools=[*role.tools, "play_game", "review_playtest"])
    if task.get("peer_review"):
        if "review_scope" not in task:
            task["review_scope"] = review_scope(run, task, team.services.storage)
            team._save(run)
        ctx.state["peer_review_target"] = task["review_scope"]
        if not task["review_scope"]["required_paths"]:
            task.update(status="completed", termination_reason="review_not_applicable",
                result="此任务没有匹配复核范围的源码产出，未调用评审模型。", finished_at=now(),
                peer_review_report=dict(not_applicable=True, reason="no_matching_source_files"))
            team._task_changed(run, task)
            return
        role = replace(role, tools=REVIEW_TOOLS)
    fresh_task = not task.get("started_at")
    task["started_at"] = task.get("started_at") or now()
    options = run.get("generation_options") or {}
    required_caps = task.get("requires_capabilities", [])
    if fresh_task and (scope := ctx.state.get("computer_use_scope")):
        from ..tools.builtin import available_mcps
        live_blender = scope["blender"] and team.services.library.blender_rt()["enabled"]
        named_mcp = run.get("computer_use_app") and scope["mcps"]
        if not live_blender and not available_mcps(ctx) and (named_mcp or ctx.permission_mode != "full"):
            error = "提交时选择的应用连接已停用或更改，请重新选择后发送。"
            task.update(status="incomplete", termination_reason="computer_use_unavailable",
                        error=error, result=error, finished_at=now())
            team._task_changed(run, task)
            return
    if run.get("computer_use") == "blender" and role.id == "modeler":
        if error := await connect_blender(ctx):
            task.update(status="incomplete", termination_reason="blender_connection_failed",
                        error=error, result=error, finished_at=now())
            team._task_changed(run, task)
            return
        # A connected GUI can be used even if executable discovery cannot find its installation.
        required_caps = [name for name in required_caps if name != "blender"]
    disabled = [name for name in required_caps if options.get(name) is False]
    workspace = run.get("context", {}).get("workspace")
    missing = disabled or [
        name for name in required_caps
        if not (team._capability_available(name, workspace=workspace)
                if name.startswith("mcp:") and workspace is not None
                else team._capability_available(name))
    ]
    if missing:
        mcp_meta = run.get("context", {}).get("mcp_capabilities") or {}
        def cap_name(cid: str) -> str:
            if cid in CAPABILITY_LABELS:
                return CAPABILITY_LABELS[cid]
            if cid.startswith("mcp:"):
                server_id = cid[4:].split("/", 1)[0]
                info = mcp_meta.get(f"mcp:{server_id}")
                return f"MCP · {info['name']}" if info else cid
            return cid
        reason = ("用户已关闭生成能力：" if disabled else "未配置必需能力：") + "、".join(cap_name(name) for name in missing)
        can_skip = (task.get("optional") and task["role"] in {"artist", "modeler", "sound_designer", "motion_designer"}
                    and bool(task.get("fallback", "").strip()))
        task.update(status="skipped" if can_skip else "incomplete",
                    termination_reason="generation_disabled" if disabled and not can_skip else "capability_unavailable",
                    error=reason, result=(f"已跳过可选任务：{reason}。下游替代方案：{task['fallback']}" if can_skip else reason),
                    finished_at=now())
        team._task_changed(run, task)
        return
    if role.id == "qa" and run.get("playtest_version"):
        experience = next((t.get("experience") for t in run["tasks"] if t["id"] == run.get("final_playtest_id")), None)
        if not experience or not experience.get("passed") or experience.get("revision") != team.services.storage.game_revision(run["project_id"]):
            issues = (experience or {}).get("issues") or [{"severity": "major", "owner": "web_engineer", "detail": "缺少当前版本通过的实际试玩证据"}]
            task.update(status="completed", termination_reason="experience_gate", result="等待修复体验问题后重新试玩和验收。",
                qa={"passed": False, "summary": "游戏体验验收未通过", "issues": issues, "checks": {}}, finished_at=now())
            team._task_changed(run, task)
            return
    if role.id == "playtester":
        from ..visual import attempted_visual_issues, pending_visual_obligations
        if "visual_obligations" not in task:
            task["visual_obligations"] = pending_visual_obligations(run["tasks"], task["id"])
            team._save(run)
        ctx.state["visual_obligations"] = json.loads(json.dumps(task["visual_obligations"]))
        ctx.state["visual_recheck_attempts"] = attempted_visual_issues(
            run["tasks"], task["visual_obligations"], task["id"])
    if role.id == "playtester" and run.get("acceptance_version"):
        # Freeze the previous attempts for this task. Recovery must not silently
        # change its test suite; user steering is recorded as a new contract.
        if "regression_scenarios" not in task:
            scenarios = []
            for earlier in run["tasks"]:
                if earlier["id"] == task["id"]:
                    break
                if earlier.get("acceptance_hash") != contract_hash(run["acceptance"]):
                    continue
                # Only scenarios actually cited in an experience report become
                # regression cases; exploratory misclicks are not requirements.
                for entry in (earlier.get("experience") or {}).get("evidence", []):
                    scenario = entry.get("scenario")
                    if scenario and scenario_key(scenario) not in {scenario_key(s) for s in scenarios}:
                        scenarios.append(scenario)
            task["regression_scenarios"] = scenarios
            task["acceptance_hash"] = contract_hash(run["acceptance"])
            team._save(run)
        ctx.state["regression_scenarios"] = task["regression_scenarios"]
    system = team._system(role, project, run, task=task, ctx=ctx)
    if ctx.state.get("qa_self_playtest"):
        system += "\n本次未选择独立体验官。由你自行调用 play_game 和 review_playtest 收集当前版本的交互与截图证据，再提交 report_qa；不能把未验证的项目标为通过。"
    if fresh_task and (run.get("runtime_settings") or {}).get("directed_team_notes") is True and run.get("mode") != "agent":
        initial_seen = max((int(item.get("seq", 0) or 0) for item in run.get("notes", [])), default=0)
        ctx.state["initial_note_seen"] = initial_seen
        inbox = team._inbox(run)
        for item in inbox.directed_notes(task["id"], role.id):
            if int(item.get("seq", 0) or 0) <= initial_seen:
                inbox.mark_note_received(int(item["seq"]), ctx.session_id)
    brief = team._brief(run, task)
    if project["engine"] in BROWSER_ENGINES and not run.get("computer_use"):
        from .world_brief import world_task_brief
        query = "\n".join((task["title"], task["instructions"], run.get("prompt", "")))
        if observations := await asyncio.to_thread(world_task_brief, ctx, role, project, query):
            brief += "\n\n" + observations
    if role.id in {"playtester", "qa"}:
        from ..tools.playtest import verification_brief
        if evidence_brief := await verification_brief(ctx):
            brief += "\n\n" + evidence_brief
    reopen = task.get("session_resume")
    if reopen and get_runtime(run.get("runtime", "native")).reopen_with_context:
        reopen = {**reopen, "previous_result": task.get("result", ""),
                  "artifacts": task.get("artifacts", []), "changes": task.get("changes", [])}
    max_steps = run.get("production", {}).get("max_steps", int(run.get("runtime_settings", {}).get("max_steps") or 24))
    if task.get("peer_review"):
        from .tool_receipts import SUBAGENT_CITATION_GUIDANCE
        system += ("\n\n本次职责覆盖普通制作职责：仅独立交叉复核已完成产出，禁止修改工程。"
                   "先读取下列范围的当前源码，按关注点提交 report_peer_review；不另写设计文件、不执行最终 QA。\n"
                   + SUBAGENT_CITATION_GUIDANCE)
        brief += "\n\n# 冻结的互评范围与先前问题\n" + json.dumps(task["review_scope"], ensure_ascii=False)
        max_steps = task["peer_review"]["policy"]["max_steps"]
    stop_tools = (frozenset() if run["mode"] == "agent" else
                  frozenset({"report_qa", "report_experience", "report_peer_review"}))
    if run.get("character_stage"):
        stop_tools = frozenset({"submit_character_stage"})
        system += "\n\n本次是角色制作工作流的单个阶段。以当前阶段要求为准，完成实际产物后调用 submit_character_stage；不得代替人工验收，也不继续下一阶段。"
    if run.get("slot_repair"):
        stop_tools = frozenset({"try_slot_candidate"})
        system += "\n本次只修复指定模型槽位。在候选副本尝试替代模型；工具重放通过即交付。"
    try:
        result = await team._task_worker.execute(spec, role, ctx, system=system, prompt=brief,
                                                 max_steps=max_steps, stop_tools=stop_tools,
                                                 reopen=reopen, **team._session_options(run, ctx, task))
    except RecoveryRequired as error:
        partial = error.task_result
        task.update(status="pending", finished_at=None, steps=partial.steps,
                    artifacts=list(partial.artifacts), diagnostics=partial.diagnostics,
                    changes=partial.changes, visual_reviews=partial.visual_reviews)
        if partial.playtests:
            task["playtests"] = partial.playtests
        team._task_changed(run, task)
        raise
    if result.error:
        task["changes"] = result.changes
        task["visual_reviews"] = result.visual_reviews
        task.update(status="failed", error=result.error, finished_at=now())
        team._task_changed(run, task)
        return
    team._add_usage(run, result.usage, ctx.session_id, result.model_calls)
    task.update(**result.task_fields(), finished_at=now())
    if result.status != "completed":
        task["error"] = {"max_steps": "达到步数上限，任务未完成", "empty_response": "模型未返回任务成果",
                         "missing_stop_tool": "未提交必要的结构化报告"}.get(result.termination_reason,
                                                                            result.result or result.termination_reason)
    if task["status"] == "completed":
        missing = team._missing_artifacts(run, task)
        receipt = result.diagnostics.get("computer_use")
        if receipt and not receipt["succeeded"] and receipt["failed"]:
            task.update(status="incomplete", error="没有成功的应用调用回执，请查看工具记录并核对应用状态。",
                        termination_reason="computer_use_failed")
        elif route == "blender" and role.id == "modeler" and not ctx.state.get("blender_artifacts"):
            task.update(status="incomplete", error="缺少实际 Blender 建模或导出记录，不能仅以文字或脚本宣称完成",
                        termination_reason="missing_blender_evidence")
        elif missing and not run.get("tuning_review"):
            task.update(status="incomplete", error="缺少必要产出：" + ", ".join(missing),
                        termination_reason="missing_artifacts")
        elif role.id == "qa" and "qa" not in task:
            task.update(status="incomplete", error="QA 未提交测试报告", termination_reason="missing_qa_report")
        elif role.id == "playtester" and "experience" not in task:
            task.update(status="incomplete", error="体验官未提交体验报告", termination_reason="missing_experience_report")
        elif task.get("peer_review") and "peer_review_report" not in task:
            task.update(status="incomplete", error="交叉复核未提交来源报告", termination_reason="missing_peer_review_report")
    if task["status"] == "completed" and task.get("review_after"):
        # Keep this slot running through task_end until the gate pauses or completes it.
        task.update(status="running", review_pending=True)
    if (role.id not in {"producer", "qa", "playtester"} and not task.get("peer_review")
            and (task.get("changes") or "project_map" in (task.get("result") or ""))):
        update_project_map(team, run, task)
    team._task_changed(run, task)


def update_project_map(team: "Team", run: dict, task: dict) -> None:
    if not run.get("id"):
        return
    try:
        pid = run["project_id"]
        skeleton = scan_project_map(team.services.storage.game_dir(pid))
        saved = load_project_map_notes(team.services.storage, pid, run["id"])
        merged = merge_project_map(skeleton, saved)
        additions = extract_notes_from_text(task.get("result") or "")
        merged, added = take_project_map_notes(merged, additions)
        if added or merged.get("lost_notes") or saved:
            save_project_map_notes(team.services.storage, pid, run["id"], merged)
    except (OSError, ValueError):
        pass
