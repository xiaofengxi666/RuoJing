"""Build tool contexts and session options bound to the current run."""
import json
from typing import TYPE_CHECKING

from ..project_rules import task_context
from ..verification import TOOLS as VERIFICATION_TOOLS
from ..model_policy import CANVAS_MODEL_TIERS
from .adapters import CLI_RUNTIMES, get_runtime
from . import goal_review
from .computer_use import BLENDER_TOOLS, COMPUTER_TOOLS
from .workflows import requires_reference_model as _requires_reference_model
from .creation_policy import role_enabled
from .tools import ToolContext
from .plan_tasks import task_session_id
from .maker_scope import revised_acceptance
from . import team_champions

if TYPE_CHECKING:
    from .team import Team


def session_options(team: "Team", run, ctx, owner=None):
    runtime = run.get("runtime", "native")
    field = get_runtime(runtime).session_field
    if not field:
        return {"runtime": runtime}
    if owner is None:
        # Planning, plan revisions, steering and recovery each have a durable journal identity.
        owner, field = run.setdefault("producer_sessions", {}), ctx.session_id
    if runtime == "deepseek_harness" and owner.get(field):
        # SDK callbacks cover only the new turn. _add_usage replaces each
        # task ledger, so carry forward its already settled requests.
        ctx.state["deepseek_previous_calls"] = run.get("session_model_calls", {}).get(ctx.session_id, ())

    def persist(session_id):
        if owner.get(field) != session_id:
            owner[field] = session_id
            team._save(run)

    return dict(runtime=runtime, session_id=owner.get(field), on_session=persist)


def tool_context(team: "Team", run, task_id, role, *, session_id=None) -> ToolContext:
    from ..visual_context import run_visual_context
    task = next((t for t in run["tasks"] if t["id"] == task_id), None)
    if not session_id and task:
        session_id = task_session_id(task)
    ctx = ToolContext(team.services, run["project_id"], run_id=run["id"], task_id=task_id, role=role,
                      session_id=session_id or f"task:{task_id}", harness=team._harness(run),
                      permission_mode=run.get("permission_mode", "auto"))
    if run.get("mode") != "agent" and run.get("runtime") in CLI_RUNTIMES:
        ctx.review_runtime = run["runtime"]
    ctx.visual_context = lambda: run_visual_context(run, task_id)
    ctx.run_grants = lambda: run.get("permission_grants", ())
    ctx.review_user_turns = lambda: [
        str(run.get("prompt") or ""),
        *(str(item.get("text") or "") for item in run.get("steering", [])
          if item.get("status") != "withdrawn" and not item.get("synthetic")
          and (not item.get("target_task_id") or item["target_task_id"] == task_id)),
    ]

    def review_permission_grants():
        from .permissions import read_audit
        return read_audit(team.services.storage, run)["records"]
    ctx.review_permission_grants = review_permission_grants
    ctx.should_pause = lambda: team._pausing.get(run["id"])
    ctx.request_pause = lambda error: team._request_pause(run, error)
    ctx.token_budget = team._budget(run)
    if task is not None and role != "producer" and run.get("mode") != "agent" and run.get("purpose") != "verification":
        from .subagents import execute_subagent
        ctx.delegate_task = lambda parent, args: execute_subagent(team, run, parent, args)
    if task:
        ctx.budget_phase = task.get("budget_phase")
        if not ctx.budget_phase and task.get("peer_review"):
            ctx.budget_phase = "verify"
    if task and task.get("max_stage_tokens"):
        ctx.token_budget.add_stage(task_id, task["max_stage_tokens"])
        ctx.budget_stage_id = task_id
    if task and task.get("peer_review_budget_stage"):
        ctx.budget_stage_id = task["peer_review_budget_stage"]
    ctx.report_usage = lambda usage, calls: team._add_usage(run, usage, ctx.session_id, calls)
    ctx.state["runtime_settings"] = run.get("runtime_settings", team.services.settings.section("agent"))
    ctx.state["production_route"] = run.get("production_route", "auto")
    if run.get("computer_use") == "blender" and role == "modeler":
        ctx.state["computer_use"] = "blender"
        ctx.tool_ceiling = BLENDER_TOOLS
    elif run.get("computer_use") == "computer" and role == "agent":
        ctx.state["computer_use"] = "computer"
        ctx.state["computer_use_app"] = run.get("computer_use_app", "")
        ctx.state["computer_use_scope"] = run.get("computer_use_scope")
        ctx.tool_ceiling = COMPUTER_TOOLS
    if run.get("slot_repair"):
        ctx.state["slot_repair"] = run["slot_repair"]
        ctx.tool_ceiling = frozenset({"try_slot_candidate", "read_file", "list_assets"})
    if run.get("tool_profile"):
        ctx.state["tool_profile"] = run["tool_profile"]
    ctx.state["generation_options"] = run.get("generation_options")
    ctx.state["single_agent"] = run.get("mode") == "agent"
    # Only a scheduled maker task owns candidate submission. Read-only
    # helper sessions can share the run without being a delivery attempt.
    if task and role == "agent" and run.get("maker_plan"):
        ctx.state["maker_plan"] = run["maker_plan"]
        ctx.state["maker_base_version"] = run.get("base_version_id")
        ctx.state["retired_playtests"] = run.get("retired_playtests", [])
        if not run.get("agent_game_gate") or (run.get("game_production") or {}).get("autonomous"):
            def revise_maker(items):
                fresh = [i for i in items if i.get("status") == "queued" and not i.get("synthetic")]
                if not fresh:
                    return
                revision = fresh[-1]["seq"]
                contract = revised_acceptance(run, revision)
                for item in fresh:
                    item.update(status="scheduled", tasks=[task_id])
                team._set_acceptance(run, contract, steering_revision=revision)
                ctx.state.update(maker_plan=run["maker_plan"], acceptance=run["acceptance"])
                team._emit(run, "run.steering", {"items": run["steering"]})
            ctx.revise_maker = revise_maker
    if (task and role == "agent" and ctx.state["single_agent"] and run.get("id")
            and run.get("purpose") != "verification" and not run.get("slot_repair")):
        ctx.checkpoint_champion = lambda trigger, info: team_champions.checkpoint_agent(team, run, task, ctx, trigger, info)
        if ((run.get("agent_game_gate") or ctx.state.get("maker_plan"))
                and run.get("project_baselines") and run.get("runtime", "native") == "native"):
            async def check_baselines(revision, ready):
                issue = await team._check_agent_baselines(run, revision, ready, ctx.state)
                ctx.state["baseline_results"] = dict(run.get("baseline_results", {}))
                return issue

            ctx.check_baselines = check_baselines
            ctx.state["project_baselines"] = run["project_baselines"]
            ctx.publish_baselines = lambda results: run.setdefault("baseline_results", {}).update(results)
    if (task and role == "agent" and ctx.state["single_agent"] and run.get("runtime", "native") == "native"
            and ctx.state["runtime_settings"].get("execution_plan") is True):
        ctx.publish_execution_plan = lambda plan: team._publish_execution_plan(run, task, plan)
    if fusion := run.get("team_fusion"):
        ctx.state["team_fusion"] = dict(fusion)
        ctx.state["fusion_supervision"] = bool(task and (task.get("peer_review") or task.get("fusion_escalated")))
    if run.get("purpose") == "verification":
        ctx.tool_ceiling = VERIFICATION_TOOLS
        ctx.verification_revision = run["verification"]["expected_revision"]
    if run.get("character_stage"):
        ctx.state["character_stage"] = dict(run["character_stage"])
    if "creation_stage" in run or "validation_brief" in run:
        ctx.state["iteration"] = json.loads(json.dumps({key: run.get(key) for key in
            ("creation_stage", "validation_brief", "feedback_id")}))
    ctx.state["has_blender_artifacts"] = any(t["status"] == "completed" and t.get("blender_artifacts")
                                           for t in run["tasks"])
    if role == "modeler" and (run.get("character_stage") or _requires_reference_model(run["prompt"])):
        # The modeler tool layer uses this to prevent a failed generative
        # backend from silently degrading a character into primitives.
        ctx.state["reference_model_required"] = True
    if workspace := run.get("context", {}).get("workspace"):
        ctx.state["workspace"] = workspace
    if route := run.get("routing"):
        ctx.state["model_tier"] = "focused" if route["strategy"] == "focused" else "complex"
    if task and task.get("model_tier_override"):
        ctx.state["model_tier"] = task["model_tier_override"]
    inbox = team._inbox(run)
    ctx.steering = lambda: inbox.messages(task_id)
    ctx.wait_for_steering = lambda after, after_note=None: inbox.wait(task_id, after, role=role, after_note=after_note)
    if task_id is not None and run.get("mode") != "agent":
        ctx.peer_tasks = lambda: [dict(id=t["id"], role=t["role"], title=t["title"], status=t["status"])
                                  for t in team._active_tasks(run)]
        if (run.get("runtime_settings") or {}).get("directed_team_notes") is True:
            ctx.directed_notes = lambda: inbox.directed_notes(task_id, role)
            ctx.notify_note = inbox.notify
            ctx.mark_note_received = inbox.mark_note_received
    if run.get("acceptance_version"):
        ctx.state["acceptance_required"] = role == "producer" and (
            session_id == "plan" or (session_id or "").startswith(("plan:", "steer:")))
        ctx.state["can_revise_acceptance"] = (session_id or "").startswith("steer:")
    if contract := run.get("acceptance"):
        ctx.state["acceptance"] = json.loads(json.dumps(contract))
    if run.get("agent_game_gate"):
        ctx.state["agent_game_gate"] = True
        if task and role == "agent" and goal_review.enabled(run):
            ctx.state["agent_goal_loop"] = True
    if role == "qa":
        experience = next((t.get("experience") for t in run["tasks"] if t["id"] == run.get("final_playtest_id")), None)
        ctx.state["acceptance_playtests"] = (experience or {}).get("evidence", [])
        if not role_enabled(run, "playtester"):
            ctx.state["qa_self_playtest"] = True
    if role == "playtester":
        baselines = []
        for earlier in run["tasks"]:
            if earlier["id"] == task_id:
                break
            baselines.extend((earlier.get("experience") or {}).get("evidence", []))
        ctx.state["visual_baselines"] = baselines
    if production := run.get("production"):
        ctx.state["production"] = production
    if policy := run.get("game_production"):
        if (run.get("acceptance") or {}).get("scope", "game") == "game":
            ctx.state["game_production"] = policy
    if profile := run.get("context", {}).get("team"):
        ctx.state["allowed_roles"] = [member["role"] for member in profile["members"]]
    if run.get("expert_roles") is not None:
        ctx.state["allowed_roles"] = list(run["expert_roles"])
    pinned = run.get("context", {}).get("skills", [])
    if pinned:
        ctx.state["skills"] = pinned
    if cap_state := run.get("context", {}).get("capabilities"):
        ctx.state["capabilities"] = cap_state
    if mcp_caps := run.get("context", {}).get("mcp_capabilities"):
        ctx.state["mcp_capabilities"] = mcp_caps
    if catalog := run.get("context", {}).get("skill_catalog"):
        ctx.state["skill_catalog"] = catalog
        # 与团队笔记一样共享列表：并行专家的加载记录都写入同一运行。
        ctx.state["skill_loads"] = run.setdefault("skill_loads", [])
    if catalog or any(item.get("references") for item in pinned):
        ctx.state["skill_reference_reads"] = run.setdefault("skill_reference_reads", [])
    context = task_context(run, task_id)
    ctx.state["decision_revisions"] = {item["id"]: item.get("revision", 1)
        for item in context.get("project_memories", []) if item["kind"] == "decision"}
    ctx.state["knowledge_enabled"] = context.get("knowledge_enabled", run.get("knowledge_enabled", False))
    ctx.state["game_wiki_enabled"] = context.get("game_wiki_enabled", False)
    ctx.state["game_wiki_revision"] = context.get("game_wiki_revision")
    if ctx.state["game_wiki_enabled"]:
        ctx.state["game_wiki_searches"] = run.setdefault("game_wiki_searches", [])
    if context.get("knowledge_catalog") or context.get("knowledge_index"):
        ctx.state["knowledge_catalog"] = context.get("knowledge_catalog", [])
        ctx.state["knowledge_index"] = context.get("knowledge_index", [])
        ctx.state["knowledge"] = context.get("knowledge", [])
        ctx.state["knowledge_reads"] = run.setdefault("knowledge_reads", [])
    if canvas_graph := context.get("canvas_graph"):
        ctx.state["canvas_graph"] = canvas_graph
        ctx.state["canvas_reads"] = run.setdefault("canvas_reads", [])
    if task_id is not None:
        # 共享同一个列表对象：并行任务写入的笔记彼此立即可见。
        if run.get("mode") != "agent":
            ctx.state["team_notes"] = run.setdefault("notes", [])
        task = next((item for item in run.get("tasks", []) if item["id"] == task_id), None)
        if task:
            # 节点级模型：支持任务模型档（fast/balanced/quality）或显式模型名。
            model = str(task.get("model") or "").strip()
            if model:
                tier = CANVAS_MODEL_TIERS.get(model)
                if tier:
                    ctx.state["model_tier"] = tier
                else:
                    ctx.state["model_override"] = model
            # 节点显式选择的 Skill 只允许本任务按需加载；未选择则沿用运行目录。
            if task.get("skill_ids"):
                allowed = set(task["skill_ids"])
                ctx.state["task_skill_ids"] = allowed
                if catalog := ctx.state.get("skill_catalog"):
                    ctx.state["skill_catalog"] = [item for item in catalog if item["id"] in allowed]
            # 节点工具白名单：空列表表示不授权 MCP；mcp:服务/工具 进一步限制到具体工具。
            if "tools" in task:
                ctx.state["task_tools"] = list(task.get("tools") or [])
    return ctx
