"""Prepare, review and adopt producer plans and their acceptance criteria."""
import asyncio
import json
from typing import TYPE_CHECKING

from .. import run_staging
from ..events import now
from ..acceptance import contract_hash, fallback_contract, normalize_contract
from ..llm import LLMError
from ..capabilities import BROWSER_ENGINES, engineer_for
from .adapters import CLI_RUNTIMES
from .routing import CAPACITY_FAILURES, plan_route
from .workflows import (default_plan, direct_plan, engine_plan, is_model_asset_request as _is_model_asset_request,
                        is_presentation_request as _is_presentation_request, model_asset_plan as _model_asset_plan,
                        needs_web_planning, requires_reference_model as _requires_reference_model,
                        workflow_plan as _workflow_plan)
from .production_routes import blender_criterion, blender_model_task
from .creation_policy import constrain_plan, role_enabled, validate_runtime_limits
from .peer_review import schedule_reviews
from . import tuning_integration, tuning_review as tuning_plans
from ..tuning_impact import verify_review

if TYPE_CHECKING:
    from .team import Team

MAX_PLAN_REVISIONS = 3


def set_acceptance(team: "Team", run, contract, *, steering_revision=0, preview=False):
    from ..visual import bind_visual_targets
    contract = normalize_contract(contract, team.services.storage.get_project(run["project_id"])["engine"])
    contract = bind_visual_targets(team.services.storage, run["project_id"], contract)
    if run.get("acceptance") and contract_hash(run["acceptance"]) == contract_hash(contract):
        return
    if previous := run.get("acceptance"):
        run.setdefault("acceptance_history", []).append(dict(contract=previous, steering_revision=steering_revision))
    run["acceptance"] = contract
    if not run.get("agent_game_gate") and team.services.storage.get_project(run["project_id"])["engine"] in BROWSER_ENGINES:
        if contract.get("web_coverage") and role_enabled(run, "playtester"):
            run["playtest_version"] = 1
        else:
            run.pop("playtest_version", None)
            run.pop("final_playtest_id", None)
    if preview:
        return
    team._save(run)
    team._emit(run, "acceptance.updated", {"acceptance": contract, "acceptance_history": run.get("acceptance_history", [])})


async def plan(team: "Team", run: dict, project: dict, *, feedback: str = "", round_no: int = 1,
               previous: dict | None = None, complex_retry: bool = False) -> dict:
    role = team._roles(run)["producer"]
    automatic = run.get("requested_mode") == "auto"
    context = run.get("context", {})
    requested = set(context["requested_skill_ids"]) if "requested_skill_ids" in context else (
        set(run.get("skill_ids") or ()) - set(context.get("team", {}).get("skill_ids", ())))
    methods = [skill for skill in context.get("skills", []) if skill["id"] in requested]
    needs_skill_planning = bool(context.get("capability_checks")) or any(
        skill["roles"] and engineer_for(project["engine"]) not in skill["roles"] for skill in methods)
    complex_retry = complex_retry or bool(run.get("routing", {}).get("escalated"))
    if not previous and run.get("workflow") == "direct":
        team._set_route(run, "team" if run.get("production_route") == "blender" else "focused",
                        "快速直出：沿所选技术路线制作，保留实际交互与最终验收")
        return direct_plan(project, run["prompt"], presentation=_is_presentation_request(run["prompt"]),
                           production_route=run.get("production_route", "auto"))
    if not previous and run.get("workflow") == "custom":
        plan = _workflow_plan(project, run["prompt"], run.get("workflow_steps", []), run.get("production_route", "auto"))
        team._set_route(run, "focused", "用户明确选择了制作流程")
        return plan
    if not previous and run.get("production_route") == "engine" and run.get("workflow") == "default":
        team._set_route(run, "focused", "在当前项目引擎内制作，生成能力按用户选择启用")
        return engine_plan(project, run["prompt"])
    plan_complex_web = (automatic and project["engine"] == "web" and run.get("workflow") == "auto"
                        and not run.get("character_stage") and needs_web_planning(run["prompt"])
                        and not _is_presentation_request(run["prompt"]))
    if not previous and not needs_skill_planning and not plan_complex_web and run.get("production_route") in {"html", "blender"}:
        route = run["production_route"]
        presentation = _is_presentation_request(run["prompt"])
        if project["engine"] == "web" and (run.get("workflow") != "default" or presentation):
            team._set_route(run, "focused" if route == "html" else "team", "按用户锁定的制作方式执行")
            return direct_plan(project, run["prompt"], presentation=presentation, production_route=route)
        if _is_model_asset_request(run["prompt"]):
            plan = _workflow_plan(project, run["prompt"], ["model"], route)
        else:
            plan = default_plan(project, run["prompt"], production=run.get("game_production"))
            if project["engine"] == "web":
                plan["acceptance"] = direct_plan(project, run["prompt"], presentation=False, production_route=route)["acceptance"]
            else:
                plan["acceptance"] = dict(goal=run["prompt"][:2000], scope="increment" if project.get("source") == "existing" else "game",
                    criteria=[dict(id="requirements", description="实现原始需求并保留已有行为", method="source_review",
                                   procedure="读取实际实现，对照原始需求逐项核验，并检查相关已有功能。"),
                              dict(id="validate", description="工程校验通过", method="engine_validate", procedure="运行 engine_validate。"),
                              dict(id="run", description="工程运行成功", method="engine_run", procedure="运行 engine_run 并读取错误。")])
            if route == "blender":
                model = blender_model_task(depends_on=["design"])
                if existing := next((t for t in plan["tasks"] if t["role"] == "modeler"), None):
                    model["id"] = existing["id"]
                    plan["tasks"][plan["tasks"].index(existing)] = model
                else:
                    plan["tasks"].insert(1, model)
                    build = next(t for t in plan["tasks"] if t["role"] == engineer_for(project["engine"]))
                    build["depends_on"].append(model["id"])
                if not any(c["id"] == "blender_source" for c in plan["acceptance"]["criteria"]):
                    plan["acceptance"]["criteria"].append(blender_criterion())
        team._set_route(run, "team", "按所选制作方式安排标准步骤")
        return plan
    if not previous and run.get("workflow") == "default":
        plan = default_plan(project, run["prompt"], production=run.get("game_production"))
        if "acceptance" not in plan:
            plan["acceptance"] = {"goal": run["prompt"][:2000], "scope": "game",
                                   "criteria": [{"id": "build_validate", "description": "工程校验成功",
                                                 "method": "engine_validate", "procedure": "运行工程校验并确认无错误。"},
                                                {"id": "build_run", "description": "工程可运行",
                                                 "method": "engine_run", "procedure": "运行工程并确认启动成功。"}]}
        team._set_route(run, "team", "使用默认制作流程")
        return plan
    # Asset-only requests must not depend on a language model recognizing the
    # difference between a viewer and a full game template.
    if (not previous and not needs_skill_planning and not run.get("team_id") and project["engine"] == "web"
            and _is_presentation_request(run["prompt"]) and not _requires_reference_model(run["prompt"])):
        team._set_route(run, "focused", "纯展示需求直接制作网页，可复用模型或采用程序化建模")
        return direct_plan(project, run["prompt"], presentation=True)
    if (automatic and not previous and not needs_skill_planning and _is_model_asset_request(run["prompt"])
            and run.get("production_route") != "engine"):
        plan = _model_asset_plan(project, run["prompt"])
        team._set_route(run, "team", "明确的角色资产/HTML 展示请求，使用窄范围资产流程")
        return plan
    # 实验开关：自动安排的 Web 需求由网页工程师直接制作，省去制作人规划和文档交接，试玩与 QA 照常执行。
    # 指定专家团、角色阶段和要求真实模型的需求仍交给制作人规划；未完成时按原规则升级并重新规划。
    if (automatic and not previous and not needs_skill_planning and not plan_complex_web
            and project["engine"] == "web" and not run.get("team_id")
            and not run.get("character_stage") and not _requires_reference_model(run["prompt"])
            and (run.get("runtime_settings") or {}).get("auto_direct_web")):
        team._set_route(run, "focused", "自动安排：Web 需求由网页工程师直接制作，保留实际试玩与最终验收")
        return direct_plan(project, run["prompt"], presentation=False,
                           modifying=bool(team.services.storage.list_game_files(project["id"])))
    # Every revision is a new session, so restart recovery never replays an older plan.
    session_id = "plan" if round_no == 1 else f"plan:r{round_no}"
    ctx = team._ctx(run, None, role.id, session_id=session_id + (":complex" if complex_retry else ""))
    ctx.state["plan_review"] = bool(run.get("review_plan"))
    if methods:
        ctx.state["requested_skill_ids"] = requested
    agent = team._producer_agent(run, project, role, ctx, focus=feedback,
                                 purpose="routing" if automatic and not complex_retry else "task")
    brief = (f"用户需求：{run['prompt']}\n\n项目：{project['name']}（引擎 {project['engine']}，{project['dimension'].upper()}）\n"
             f"项目描述：{project.get('description') or '无'}\n先 read_project 并阅读相关现有文件，制定计划并调用 submit_plan。"
             "acceptance 必须说明本次目标、已有行为的回归项和具体验证方法。局部修改不要规划为重做整个游戏。"
             "若用户只要求角色/道具/模型资产或 HTML 3D 展示，不得扩展成完整游戏，不得无依据安排音效、动作、特效或试玩；"
             "严格遵循用户锁定的制作方式与生成开关；项目引擎内制作时直接使用当前引擎，允许的生成资产也导入当前工程。"
             "不能用基础体低模冒充高保真角色。")
    if plan_complex_web:
        brief += "\n明确关卡间状态、规则与资产交接，按需要选关卡、数值或美术专家。规则型网页用真实规则模块复验通关、失败与边界，再独立试玩。"
    if methods:
        brief += "\n用户本次指定的技能：" + "、".join(skill["id"] for skill in methods) + "。请为每项专项技能安排适用的专家接手。"
    if run.get("review_plan"):
        if run.get("tuning_review"):
            brief += "\n\n" + tuning_plans.impact_brief(ctx, run)
            brief += ("\n只修改本次预查指定的一个参数，保留其余参数、接口与体验锁。安排一位执行人负责 tuning.json。"
                      "如需其他文件，先在各任务 owned_files 明列路径和分工。未列出的文件不允许更改。")
        brief += ("\n\n本次计划会先交给用户确认再执行。若存在会显著改变方案的关键取舍（如核心玩法、美术风格、操作方式），"
                  "可在 questions 中提出最多 3 个选择题，每题 2–4 个选项并标出 recommended，计划按推荐项制定；"
                  "没有真正需要用户决定的取舍时不要提问。")
    if previous:
        brief += (f"\n\n这是第 {round_no} 版计划。上一版概述：{previous['summary']}\n"
                  f"上一版任务：{'；'.join(t['title'] for t in previous['tasks'])}\n"
                  f"{feedback}\n请据此修订后重新调用 submit_plan，未被提及的部分尽量保持不变。")
    if project["engine"] in BROWSER_ENGINES and not run.get("computer_use"):
        from .world_brief import world_task_brief
        if observations := await asyncio.to_thread(world_task_brief, ctx, role, project, run["prompt"] + "\n" + feedback):
            brief += "\n\n" + observations
    result = await agent.run(brief)
    team._add_usage(run, result.usage, ctx.session_id, result.model_calls)
    plan = ctx.state.get("plan")
    if not plan and run.get("runtime") in CLI_RUNTIMES:
        raise LLMError(result.text or "制作人未提交有效的任务与验收清单", code=result.termination_reason)
    if not plan and (automatic or run.get("team_fusion")):
        primary = team.services.model_name(role.id, "routing") or team.services.settings.get("llm.model")
        stronger = team.services.settings.get("llm.task_models.complex", "").strip()
        if (not run.get("team_fusion") and not complex_retry
                and result.termination_reason in CAPACITY_FAILURES and stronger and stronger != primary):
            team._set_route(run, "team", "初始规划未提交有效计划，使用复杂制作模型重试一次", escalated=True)
            return await team._plan(run, project, feedback=feedback, round_no=round_no,
                                    previous=previous, complex_retry=True)
        # An unavailable router or an invalid contract is not permission to start
        # a guessed production plan. Credentials/quota/policy failures never switch models.
        raise LLMError(result.text or "自动规划未提交有效的任务与验收清单", code=result.termination_reason)
    if not plan and needs_skill_planning:
        raise LLMError(result.text or "制作人未能为所选技能或能力提交有效计划", code=result.termination_reason)
    if not plan:
        team._emit(run, "log", {"level": "warning", "message": "制作人未提交计划，使用默认流程"})
        plan = (await team._plan(run, project) if run.get("production_route") in {"html", "blender"}
                else default_plan(project, run["prompt"], production=run.get("game_production")))
        if profile := run.get("context", {}).get("team"):
            allowed = {member["role"] for member in profile["members"]}
            engineer = engineer_for(project["engine"])
            # Optional roles may be absent. Their work is explicitly assigned to the engineer.
            for task in plan["tasks"]:
                if task["role"] not in allowed:
                    task["role"] = engineer
            plan["summary"] = "按自定义团队分工执行默认流程：策划 → 制作 → 验收"
    if run.get("requested_mode") == "auto":
        strategy, reason = plan_route(plan)
        if run.get("team_id"):
            strategy, reason = "team", "使用指定专家团的协作流程"
        team._set_route(run, strategy, reason)
    return plan


async def lead_fixed_plan(team: "Team", run, project, template):
    """Let the leader refine fixed steps without discarding user constraints or canvas metadata."""
    scope = run
    if profile := run.get("context", {}).get("team"):
        scope = {**run, "expert_roles": [member["role"] for member in profile["members"]]}
    template = constrain_plan(template, scope, team._roles(run), project["engine"])
    role = team._roles(run)["producer"]
    ctx = team._ctx(run, None, role.id, session_id="plan:lead")
    ctx.state["plan_review"] = bool(run.get("review_plan"))
    agent = team._producer_agent(run, project, role, ctx)
    result = await agent.run(
        "本次使用专家团混合模式，你是领导模型。先读取工程和必要源码，再为下列固定流程补充清晰的执行说明、"
        "接口约定、文件归属与自测要求，调用 submit_plan。保留全部任务 id、role 和 depends_on，"
        "不得新增或删除步骤，不放宽原有验收标准、制作方式与生成权限。原任务约束仍然有效。"
        "验收清单非空时原样提交；缺少清单时建立具体可验证的清单。\n"
        f"用户需求：{run['prompt']}\n固定流程：" + json.dumps(template, ensure_ascii=False))
    team._add_usage(run, result.usage, ctx.session_id, result.model_calls)
    proposal = ctx.state.get("plan")
    if not proposal:
        raise LLMError(result.text or "领导模型未提交有效的制作计划", code=result.termination_reason)
    proposed = {task["id"]: task for task in proposal["tasks"]}
    if set(proposed) != {task["id"] for task in template["tasks"]} or any(
            task["role"] != proposed[task["id"]]["role"]
            or set(task.get("depends_on", [])) != set(proposed[task["id"]].get("depends_on", []))
            for task in template["tasks"]):
        raise LLMError("领导模型改变了固定流程的任务或依赖，请重新规划后再执行。", code="invalid_fusion_plan")
    tasks = []
    for task in template["tasks"]:
        refinement = proposed[task["id"]]
        updated = {**task, "instructions": task["instructions"] + "\n\n领导模型补充：\n" + refinement["instructions"],
                   "required_artifacts": list(dict.fromkeys([*task.get("required_artifacts", []),
                                                             *refinement.get("required_artifacts", [])]))}
        if decision_ids := [*task.get("decision_ids", []), *refinement.get("decision_ids", [])]:
            updated["decision_ids"] = list(dict.fromkeys(decision_ids))
        if owned := [*task.get("owned_files", []), *refinement.get("owned_files", [])]:
            updated["owned_files"] = list(dict.fromkeys(owned))
        if not task.get("skill_ids") and refinement.get("skill_ids"):
            updated["skill_ids"] = refinement["skill_ids"]
        tasks.append(updated)
    from ..tools.builtin import PlannedTask, _artifact_clash
    if _artifact_clash(ctx, [PlannedTask.model_validate({**proposed[task["id"]],
            "required_artifacts": task["required_artifacts"], "owned_files": task.get("owned_files", [])})
            for task in tasks]):
        raise LLMError("领导模型补充的产出与原任务存在并发写入冲突，请重新划分文件归属。", code="invalid_fusion_plan")
    return {**template, "summary": proposal["summary"], "tasks": tasks,
            "acceptance": template.get("acceptance") or proposal.get("acceptance"),
            "questions": proposal.get("questions", [])}


def _prepare_plan(team: "Team", run: dict, project: dict, plan: dict, *, preview=False) -> None:
    plan = constrain_plan(plan, run, team._roles(run), project["engine"])
    validate_runtime_limits(run.get("runtime", "native"), run.get("permission_mode", "auto"),
                            (run.get("runtime_settings") or {}).get("max_run_tokens"),
                            stage_limited=any(task.get("max_stage_tokens") for task in plan["tasks"]))
    run["plan_summary"] = plan["summary"]
    if run.get("acceptance_version"):
        team._set_acceptance(run, plan.get("acceptance") or fallback_contract(run["prompt"], project["engine"]),
                             preview=preview)
    tasks = [team._planned_task(t, project, run) for t in plan["tasks"]]
    if run.get("tuning_review"):
        tuning_integration.assign_files(team.services.storage, run["project_id"], team._roles(run), tasks)
    if run.get("production_route") == "blender" and any(t["role"] == "modeler" for t in tasks):
        run["blender_required"] = True
    team._ensure_selected_checks(run, tasks, polish_engine=project["engine"])
    run["tasks"] = tasks
    if run.get("tuning_review"):
        schedule_reviews(team, run)
        tuning_integration.insert_gate(run)


def adopt_plan(team: "Team", run: dict, project: dict, plan: dict) -> None:
    _prepare_plan(team, run, project, plan)
    if run.get("tuning_review"):
        run["tuning_contract"] = run["proposal"]["tuning_contract"]
        tuning_integration.check_contract(run)
    run["phase"] = "tasks"
    run.pop("proposal", None)
    team._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})


async def review_plan(team: "Team", run: dict, project: dict) -> dict:
    """Wait for the user's decision; each revision replans in a fresh producer session."""
    while True:
        proposal = run["proposal"]
        decision = proposal.get("pending")  # A revision saved before a restart but not yet replanned.
        if decision is None:
            if run.get("tuning_review"):
                # Review the same role assignments and dependencies that _adopt_plan will use.
                proposal["plan"] = constrain_plan(proposal["plan"], run, team._roles(run), project["engine"])
                preview = dict(run, acceptance_history=list(run.get("acceptance_history", [])))
                _prepare_plan(team, preview, project, proposal["plan"], preview=True)
                proposal["tuning_contract"] = await tuning_integration.draft(team.services, preview)
                proposal["tuning_acceptance"] = preview["acceptance"]
            decision = await _await_decision(team, run)
            if decision["action"] == "approve":
                if run.get("tuning_review"):
                    verify_review(team.services, run["project_id"], run["tuning_review"])
                    if decision["review_hash"] != tuning_plans.review_hash(run):
                        raise ValueError("批准后的计划已变化，请重新预查。")
                    run["approved_review_hash"] = decision["review_hash"]
                return proposal["plan"]
            proposal["pending"] = decision
            team._save(run)
        team._set_status(run, "planning")
        if run.get("tuning_review"):
            await tuning_plans.refresh_impact(team.services, run)
        plan = await team._plan(run, project, feedback=decision["feedback"],
                                round_no=proposal["round"] + 1, previous=proposal["plan"])
        proposal["history"].append(dict(round=proposal["round"], feedback=decision["feedback"],
                                        summary=proposal["plan"]["summary"]))
        proposal.update(plan=plan, round=proposal["round"] + 1)
        proposal.pop("pending", None)
        team._save(run)


async def _await_decision(team: "Team", run: dict) -> dict:
    if run.get("tuning_review"):
        verify_review(team.services, run["project_id"], run["tuning_review"])
    future = asyncio.get_running_loop().create_future()
    team._decisions[run["id"]] = future
    try:
        team._set_status(run, "awaiting_approval")
        team._emit(run, "plan.proposed", team.proposal_view(run))
        return await future
    finally:
        team._decisions.pop(run["id"], None)


def proposal_view(run: dict) -> dict | None:
    proposal = run.get("proposal")
    if not proposal:
        return None
    plan = proposal["plan"]
    view = dict(round=proposal["round"], max_rounds=MAX_PLAN_REVISIONS + 1, summary=plan["summary"],
                tasks=plan["tasks"], acceptance=plan.get("acceptance"), questions=plan.get("questions") or [],
                history=proposal["history"])
    if run.get("tuning_review"):
        view.update(tuning_impact=run["tuning_impact"], review_hash=tuning_plans.review_hash(run))
        if contract := proposal.get("tuning_contract"):
            view.update(tuning_contract=contract, acceptance=proposal["tuning_acceptance"])
    return view


def decide_plan(team: "Team", rid: str, action: str, feedback: str = "", answers: dict[str, int] | None = None,
                *, review_hash: str | None = None) -> dict:
    run = team.get(rid)
    future = team._decisions.get(rid)
    if run.get("status") != "awaiting_approval" or future is None or future.done():
        raise ValueError("当前没有等待确认的计划，请刷新运行详情。")
    proposal = run["proposal"]
    if run.get("tuning_review"):
        if review_hash != tuning_plans.review_hash(run):
            raise ValueError("影响报告或计划轮次已变化，请刷新运行详情。")
        store = team.services.storage
        pid = run["project_id"]
        # The HTTP handler runs outside the worker's directory override.
        if run.get("staged_candidate"):
            with store.use_game_dir(pid, run_staging.staged_dir(store, pid, rid)):
                verify_review(team.services, pid, run["tuning_review"])
        else:
            verify_review(team.services, pid, run["tuning_review"])
    questions = {q["id"]: q for q in proposal["plan"].get("questions") or []}
    answers = answers or {}
    if set(answers) - set(questions):
        raise ValueError("回答了不存在的问题，请刷新后重试。")
    lines = []
    for qid, choice in answers.items():
        question = questions[qid]
        if not 0 <= choice < len(question["options"]):
            raise ValueError(f"问题「{question['question']}」的选项无效。")
        if choice != question["recommended"]:
            lines.append(f"关于「{question['question']}」，用户选择「{question['options'][choice]}」"
                         f"（而不是推荐的「{question['options'][question['recommended']]}」）。")
    feedback = feedback.strip()
    if feedback:
        lines.append("用户意见：" + feedback)
    if action == "approve" and lines:
        action = "revise"  # A non-recommended choice or a comment changes the plan, so replan first.
    if action == "revise":
        if not lines:
            raise ValueError("请填写修改意见，或选择与推荐不同的选项。")
        if proposal["round"] > MAX_PLAN_REVISIONS:
            raise ValueError(f"计划已修改 {MAX_PLAN_REVISIONS} 次，请批准当前计划，或取消后重新描述需求。")
    elif action != "approve":
        raise ValueError("未知的计划操作。")
    decision = dict(action=action, feedback="\n".join(lines), decided_at=now())
    if run.get("tuning_review"):
        decision["review_hash"] = review_hash
    team._emit(run, "plan.decided", {"action": action, "feedback": decision["feedback"], "round": proposal["round"]})
    future.set_result(decision)
    return decision
