"""The expert team: the producer plans a task graph, the scheduler runs ready tasks concurrently, failed work
goes back to the producer for a recovery plan, QA findings flow back as fix tasks, both for a bounded number of
rounds, and the producer writes the hand-off. Experts share run-scoped team notes while they work."""
import asyncio
import json
import re
import traceback
from collections import OrderedDict
from contextlib import nullcontext
from dataclasses import replace

from .. import godot_staging, run_staging
from ..events import now
from ..config import TeamFusionSettings
from ..acceptance import contract_hash, fallback_contract, normalize_contract
from ..code_view import (extract_notes_from_text, load_project_map_notes, merge_project_map,
                         save_project_map_notes, scan_project_map, take_project_map_notes)
from ..llm import cloud_run_id
from ..capabilities import BROWSER_ENGINES
from ..quality import quality_snapshot
from ..iteration import STAGES, ValidationBrief, ensure_idle, resolve_feedback
from ..playtesting import scenario_key
from ..project_baselines import baseline_problems, current_result, replay_baseline, retry_measurement
from ..project_rules import freeze_task_rules
from ..storage import FileConflictError, new_id, safe_join
from ..verification import (assert_revision, outdated_playtests, playtest_checkpoint, repair_draft,
                            stale_playtest_notice)
from ..run_status import ACTIVE, EXECUTING, TERMINAL
from .adapters import CLI_RUNTIMES, get_runtime
from .task_worker import TaskSpec, TaskWorker, plan_worker
from . import repair_plan, run_recovery, team_delivery, team_recovery
from .agent_delivery import GAMEPLAY_PROCEDURE, continues_game, game_contract
from ..engines.web import missing_production_modules
from ..game_production import TYPES as PRODUCTION_MEDIA
from .budget import RunBudgetPause, RunTokenBudget
from .computer_use import connect_blender
from .capability_preflight import (check_capabilities, check_skill_recipients, declared_capabilities,
                                   require_capabilities, team_skill_ids)
from .harness import HarnessSnapshot, digest as harness_digest, runtime_fingerprint
from .evolution import DEFAULT_PATIENCE, check_saturation_stop
from .failures import refresh as refresh_failures
from .rollout import JournalError, RecoveryRequired, RunLease, RunPaused, TaskQuestion, rollout_dir
from .scheduler import check_graph, execute
from .routing import CAPACITY_FAILURES, needs_escalation
from .workflows import (CAPABILITY_LABELS, default_plan, direct_plan, engine_plan,
                        is_model_asset_request as _is_model_asset_request,
                        is_presentation_request as _is_presentation_request, workflow_plan as _workflow_plan)
from .production_routes import route_task_error
from .creation_policy import (GenerationOptions, assignable_experts, constrain_plan, creator_role,
                              role_enabled, validate_runtime_limits, validate_runtime_mode)
from .tools import ToolContext, registry
from .task_approval import TaskApprovalDenied, require_task_approval, start_task_revision
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .inbox import RunInbox
from ..steering_memory import SteeringMemoryScope
from .peer_review import REVIEW_TOOLS, review_scope, schedule_reviews
from .handoff_review import review_handoff
from .review import run_review_results, task_review_results
from .plan_tasks import (active_tasks, ensure_final_qa, ensure_playtest, ensure_polish, ensure_selected_checks,
                         fit_role, new_task, planned_task, retry_plan, selected_maker, task_session_id, unique_id)
from .prompts import PROGRESS_LIMIT, replan_brief, roster, system_prompt, task_brief
from . import tuning_integration, tuning_review as tuning_plans
from ..tuning_impact import verify_review
from .web_creation import focus_web_creation
from .maker_scope import increment_contract, select_plan
from . import team_champions, team_context, team_planning, team_publication, team_steering, team_usage
from .team_planning import MAX_PLAN_REVISIONS
from .team_steering import MAX_ATTACHMENTS

# 调用外部生成服务或 Blender 的工具耗时远超普通推理；下游数相同时这类任务先开工，与较短的任务重叠执行。
SLOW_TOOLS = {"generate_3d_model": 2, "rig_and_animate": 2, "render_sprites": 2, "build_parametric_model": 2,
              "generate_image": 1}
TERMINAL_CACHE_LIMIT = 32


class Team:
    # 任务记录与自动补齐的验收任务在 plan_tasks.py，提示词在 prompts.py；这里保留原方法名。
    _task = staticmethod(new_task)
    _unique_id = staticmethod(unique_id)
    _ensure_polish = staticmethod(ensure_polish)
    _ensure_playtest = staticmethod(ensure_playtest)
    _ensure_final_qa = staticmethod(ensure_final_qa)
    _active_tasks = staticmethod(active_tasks)
    _ensure_selected_checks = staticmethod(ensure_selected_checks)
    _retry_plan = staticmethod(retry_plan)
    proposal_view = staticmethod(team_planning.proposal_view)

    def __init__(self, services):
        self._inboxes = {}
        self.services = services
        self.active: dict[str, asyncio.Task] = {}
        self.runs: dict[str, dict] = {}
        self._terminal_runs: OrderedDict[str, None] = OrderedDict()
        self._project_locks: dict[str, asyncio.Lock] = {}
        self._queue_changes: dict[str, asyncio.Event] = {}
        self._task_wakeups: dict[str, asyncio.Event] = {}
        self._leases: dict[str, RunLease] = {}
        self._budgets: dict[str, RunTokenBudget] = {}
        self._pausing: dict[str, RecoveryRequired] = {}
        self._pending_handoff_reviews: dict[tuple[str, str], asyncio.Event] = {}
        self._task_worker = TaskWorker(services.model, registry)
        self._stopping = False
        self._decisions: dict[str, asyncio.Future] = {}
        self.services.storage.recover_interrupted_runs()
        from ..submissions import TaskGateway
        self.gateway = TaskGateway(services, self)

    # ---- lifecycle ------------------------------------------------------------------------------
    def preview_capabilities(self, body):
        from ..workspaces import initial_workspace

        project = (self.services.storage.get_project(body.project_id) if body.project_id else
                   {"engine": body.engine, "source": "created"})
        engine = project["engine"]
        if engine not in self.services.engines:
            raise ValueError("请选择有效的项目引擎。")
        workspace = self.services.workspaces.get(body.project_id) if body.project_id else initial_workspace()
        harness = self.services.load_harness()
        harness_route = harness.content.get("web_route") if engine == "web" else None
        scope = body.model_dump()
        scope["production_route"] = (body.production_route or harness_route or project.get("production_route") or
                                     ("engine" if body.mode == "agent" else "auto"))
        if body.generation_options is None:
            scope["generation_options"] = project.get("generation_options")
        profile = self.services.library.team_snapshot(body.team_id, engine) if body.team_id else None
        if body.mode in {"team", "auto"} and not profile and body.expert_roles is None:
            scope["expert_roles"] = project.get("expert_roles")
        if body.mode == "expert" and body.role:
            scope["role"] = self._fit_role(body.role, project, {"harness": harness.to_dict()})
        skill_ids = team_skill_ids(profile, body.skill_ids)
        skills = self.services.library.select_skills(engine, skill_ids or [], workspace=workspace,
                                                     team_presets=(profile or {}).get("skill_presets", ()),
                                                     role=scope["role"] if body.mode == "expert" else None)
        return self._check_run_capabilities(project, scope, harness, profile, workspace, skills)

    def _check_run_capabilities(self, project, scope, harness, profile, workspace, skills):
        entries = declared_capabilities(skills, profile)
        if not entries and not skills:
            return []
        engine, mode, route = project["engine"], scope["mode"], scope["production_route"]
        if mode == "agent":
            roles = [creator_role(harness.roles, engine)]
        elif mode == "expert":
            role = harness.roles.get(scope["role"])
            roles = [role] if role else []
        else:
            roles = assignable_experts(harness.roles, engine, route, expert_roles=scope.get("expert_roles"), profile=profile)
            workflow = scope["workflow"]
            plan = None
            if scope.get("canvas_plan"):
                plan = scope["canvas_plan"]
            elif workflow == "custom" and scope["workflow_steps"]:
                plan = _workflow_plan(project, "能力检查", scope["workflow_steps"], route)
            elif workflow == "default" and route == "engine":
                plan = engine_plan(project, "能力检查")
            elif engine == "web" and workflow == "direct":
                plan = direct_plan(project, "能力检查", presentation=False, production_route=route)
            if plan:
                # Explicit workflows can hand a task to a different selected maker.
                plan = constrain_plan(plan, scope, harness.roles, engine)
                participants = {harness.roles[task["role"]].id_for_engine(engine) for task in plan["tasks"]
                                if task["role"] in harness.roles}
                participants.add("qa")
                if (plan.get("acceptance") or fallback_contract("能力检查", engine)).get("web_coverage"):
                    participants.add("playtester")
                roles = [role for role in roles if role.id in participants]
            elif "producer" in harness.roles:
                roles.insert(0, harness.roles["producer"])
        checks = check_capabilities(self.services, entries, roles, options=scope.get("generation_options"),
                                     route=route, runtime=scope.get("runtime", "native"), workspace=workspace)
        if not any(check.status == "blocked" for check in checks):
            check_skill_recipients(skills, roles)
        return checks

    def start(self, pid: str, prompt: str, mode: str = "team", role: str | None = None,
              skill_ids: list[str] | None = None, team_id: str | None = None, quality: str | None = None,
              review_plan: bool = False, goal_mode: bool = False, attachments: list[dict] | None = None,
              knowledge_enabled: bool = True, workflow: str = "auto", workflow_steps: list[str] | None = None,
              production_route: str | None = None, canvas_plan: dict | None = None, canvas: dict | None = None,
              submission: dict | None = None, identity: str | None = None, harness_id: str = "default",
              harness_snapshot: HarnessSnapshot | None = None, creation_stage: str | None = None,
              validation_brief: dict | None = None, feedback_id: str | None = None,
              permission_mode: str = "auto", character_stage: dict | None = None,
              persist_project_settings: bool = True, full_access_confirmed: bool = False,
              development_team: dict | None = None, conversation_id: str | None = None, queue_after_run_id: str | None = None,
              expert_roles: list[str] | None = None, generation_options: dict | None = None,
              max_run_tokens: int | None = None, verification: dict | None = None, tool_profile: str | None = None,
              skill_inputs: list[dict] | None = None, game_wiki_enabled: bool | None = None,
              game_wiki_revision: str | None = None, runtime: str = "native", slot_repair: dict | None = None,
              live_blender: bool = False, live_computer_use: bool = False,
              computer_use_app: str = "", computer_use_scope: dict | None = None,
              require_visual_review: bool = False, tuning_review: dict | None = None) -> dict:
        if max_run_tokens is not None and (type(max_run_tokens) is not int or not 1 <= max_run_tokens <= 100_000_000):
            raise ValueError("运行 Token 总预算须为 1 至 100000000 的整数")
        if permission_mode not in {"ask", "auto", "full"}:
            raise ValueError("权限模式须为 ask、auto 或 full")
        if permission_mode == "full" and not full_access_confirmed:
            raise ValueError("启用完全访问前必须明确确认本机文件与命令执行风险")
        project = self.services.storage.get_project(pid)
        if tuning_review is not None:
            if (mode != "team" or not review_plan or goal_mode or queue_after_run_id or verification
                    or canvas_plan or feedback_id or project["engine"] != "web"):
                raise ValueError("关联调参预查时，请单独使用 Web 专家团计划模式。")
            ensure_idle(self.services.storage, pid)
            tuning_review = verify_review(self.services, pid, tuning_review).model_dump()
        from ..quality_routes import choice_instructions, requested_routes
        routes = requested_routes(prompt) if mode == "agent" and not live_computer_use and project["engine"] == "web" else None
        if queue_after_run_id is not None:
            try:
                previous = self.services.storage.find_run(queue_after_run_id, include_events=False)
            except KeyError:
                previous = {}
            if not conversation_id or previous.get("project_id") != pid or previous.get("conversation_id") != conversation_id:
                raise ValueError("下一轮必须排在同一项目和聊天的运行之后")
        if tool_profile is not None and (tool_profile != "dsl_repair" or project["engine"] != "dsl"
                                         or mode != "expert" or role != "dsl_engineer"):
            raise ValueError("dsl_repair 工具集适用于 DSL 工程的 dsl_engineer 单专家修复任务")
        if verification:
            if project["engine"] not in BROWSER_ENGINES or mode != "team" or persist_project_settings:
                raise ValueError("版本验证须使用 Web 检查流程且不得覆盖创作设置")
            assert_revision(self.services.storage, pid, verification["expected_revision"])
        creation_stage = creation_stage if creation_stage is not None else (None if character_stage else project.get("creation_stage"))
        if creation_stage is not None and creation_stage not in STAGES:
            raise ValueError("请选择有效的创作阶段")
        brief = ValidationBrief.model_validate(validation_brief).model_dump() if validation_brief is not None else None
        feedback = None
        if feedback_id:
            ensure_idle(self.services.storage, pid)
            feedback = resolve_feedback(self.services.storage, pid, feedback_id)
        harness = harness_snapshot if harness_snapshot is not None else self.services.load_harness(harness_id)
        if harness.id != harness_id:
            raise ValueError("指定的 harness id 与冻结快照不一致")
        route = harness.content.get("web_route") if project["engine"] == "web" else None
        production_route = production_route or route or project.get("production_route") or (
            "engine" if mode == "agent" else "auto")
        if production_route not in {"auto", "engine", "html", "blender"}:
            raise ValueError("制作方式须为 auto、engine、html 或 blender")
        if production_route == "html" and project["engine"] != "web":
            raise ValueError("HTML 程序化制作仅支持 Web 项目")
        if mode == "expert" and ((production_route == "html" and role == "modeler") or
                                 (production_route == "blender" and role != "modeler")):
            raise ValueError("指定专家与制作方式不兼容：HTML 请选网页工程师，Blender 请选 3D 建模师或自动安排")
        if mode not in {"agent", "auto", "team", "expert"}:
            raise ValueError("制作模式须为 agent、auto、team 或 expert")
        validate_runtime_mode(runtime, mode)
        runtime_settings = self.services.settings.section("agent")
        runtime_settings.pop("deepseek_harness_api_key", None)
        if max_run_tokens is not None:
            runtime_settings["max_run_tokens"] = max_run_tokens
        if brief and brief.get("max_tokens"):
            configured = int(runtime_settings.get("max_run_tokens", 0) or 0)
            runtime_settings["max_run_tokens"] = min(configured, brief["max_tokens"]) if configured else brief["max_tokens"]
        validate_runtime_limits(runtime, permission_mode, runtime_settings.get("max_run_tokens"),
            stage_limited=any(t.get("max_stage_tokens") for t in (canvas_plan or {}).get("tasks", [])))
        if mode == "agent" and (role or team_id or expert_roles is not None):
            raise ValueError("单智能体模式不指定专家或专家团")
        if expert_roles is None and mode in {"auto", "team"} and not team_id and development_team is None:
            expert_roles = project.get("expert_roles")
        if expert_roles is not None and (mode not in {"auto", "team"} or team_id):
            raise ValueError("勾选专家仅用于默认专家团")
        if generation_options is None:
            generation_options = project.get("generation_options")
        if generation_options is not None:
            generation_options = GenerationOptions.model_validate(generation_options).model_dump(exclude_none=True)
        if canvas_plan and mode != "team":
            raise ValueError("画布工作流只能使用专家团协作模式")
        if workflow not in {"auto", "direct", "default", "custom"}:
            raise ValueError("制作流程须为 auto、direct、default 或 custom")
        if workflow == "direct" and (project["engine"] != "web" or mode == "expert" or role or team_id):
            raise ValueError("快速直出仅支持 Web 项目，请取消指定专家或自定义专家团")
        if workflow == "custom" and not workflow_steps:
            raise ValueError("自定义制作流程至少选择一项")
        requested_mode = mode
        if mode == "auto":
            if role:
                raise ValueError("指定专家时请使用单专家模式")
            mode = "team"  # Automatic production shares every team acceptance/recovery gate.
        attached = self._attachments(pid, attachments or [])
        selected_quality = quality if quality is not None else project.get("quality", "high")
        production = quality_snapshot(selected_quality, self.services.settings, stage=creation_stage,
                                      dimension=project["dimension"], engine=project["engine"])
        if require_visual_review:
            if project["engine"] != "web" or mode != "agent" or runtime != "native" or creation_stage != "deliver":
                raise ValueError("实机视觉验收要求原生 Web 单 Agent 交付任务")
            if "visual" not in production["gates"]:
                production["gates"].append("visual")
        if project["engine"] in BROWSER_ENGINES and not (character_stage or verification):
            if reference := self.services.templates.quality_reference(project["dimension"], selected_quality):
                production["reference"] = reference
        if team_id and mode != "team":
            raise ValueError("自定义专家团只能用于专家团协作模式")
        if development_team is not None:
            # A development trial freezes a validated preset without installing it globally.
            # Recovery continues to use context.team, just like an installed team's snapshot.
            from ..capabilities import TeamInput
            if team_id or mode != "team" or workflow == "direct":
                raise ValueError("开发预设试运行须使用独立的专家团流程")
            definition = TeamInput.model_validate({key: value for key, value in development_team.items()
                                                   if key in TeamInput.model_fields})
            if definition.engine != project["engine"] or not definition.enabled:
                raise ValueError("试运行专家预设未启用或与项目引擎不匹配")
            profile = dict(definition.model_dump(exclude={"expected_version"}), id=development_team["id"],
                           version=development_team["version"], updated_at=development_team["updated_at"])
            team_id = profile["id"]
        else:
            profile = self.services.library.team_snapshot(team_id, project["engine"]) if team_id else None
        if profile and production_route in {"html", "blender"}:
            required = "web_engineer" if production_route == "html" else "modeler"
            if required not in {member["role"] for member in profile["members"]}:
                raise ValueError(f"所选制作方式需要专家团包含 {required}")
        if profile and project["engine"] in BROWSER_ENGINES and not any(m["role"] == "playtester" for m in profile["members"]):
            profile = {**profile, "members": [*profile["members"], {"role": "playtester", "instructions": ""}]}
        selected_skill_ids = set(skill_ids or [])
        skill_ids = team_skill_ids(profile, skill_ids)
        role_scope = {"harness": harness.to_dict()}
        if profile and (missing := {member["role"] for member in profile["members"]} - harness.roles.keys()):
            raise ValueError("当前 harness 未包含专家团成员：" + ", ".join(sorted(missing)))
        if expert_roles is not None:
            allowed = {spec.id for spec in assignable_experts(harness.roles, project["engine"])}
            if not expert_roles or len(expert_roles) != len(set(expert_roles)) or not set(expert_roles) <= allowed:
                raise ValueError("请选择不重复且适用于当前引擎的专家")
            if production_route == "blender" and "modeler" not in expert_roles:
                raise ValueError("Blender 制作方式需要勾选 3D 建模师")
        if mode == "expert":
            if role not in harness.roles:
                raise ValueError(f"未知的专家：{role}")
            role = self._fit_role(role, project, role_scope)
        fusion = TeamFusionSettings.model_validate(self.services.settings.get("llm.team_fusion", {}))
        fusion_enabled = fusion.enabled and mode == "team" and get_runtime(runtime).supports_fusion and not verification
        if fusion_enabled:
            if not fusion.lead_model or not fusion.executor_model:
                raise ValueError("启用专家团混合模式前，请填写领导模型和执行模型")
            if ((expert_roles is not None and "qa" not in expert_roles)
                    or (profile and not any(member["role"] == "qa" for member in profile["members"]))):
                raise ValueError("专家团混合模式需要 QA 负责领导模型验收，请勾选 QA 或关闭混合模式")
        team_roles = None
        if mode == "team":
            experts = assignable_experts(harness.roles, project["engine"], production_route, expert_roles=expert_roles, profile=profile)
            team_roles = ["producer", *(expert.id for expert in experts)]
        team_skills = profile.pop("market_skills", []) if profile else []
        team_presets = (profile or {}).get("skill_presets", ())
        context = self.services.context_snapshot(project, prompt, skill_ids, team_roles=team_roles,
                                                 role=role if mode == "expert" else None, knowledge_enabled=knowledge_enabled,
                                                 team_skills=team_skills, team_presets=team_presets)
        if knowledge_enabled:
            context["task_rules"] = {}
        from ..tools.canvas import freeze_canvas_snapshot
        if canvas_graph := freeze_canvas_snapshot(self.services.storage, pid):
            context["canvas_graph"] = canvas_graph
        context["game_wiki_enabled"] = knowledge_enabled if game_wiki_enabled is None else game_wiki_enabled
        if game_wiki_revision is not None:
            from ..knowledge_remote import _sha
            if not context["game_wiki_enabled"]:
                raise ValueError("指定云端 Wiki 版本时需要启用云端 Wiki")
            context["game_wiki_revision"] = _sha(game_wiki_revision).lower()
        elif not context["game_wiki_enabled"]:
            context["game_wiki_revision"] = None
        if skill_inputs:
            from ..skill_parameters import bind_skill_inputs
            bind_skill_inputs(context, selected_skill_ids, skill_inputs)
        if mode == "agent":
            for key in ("skills", "skill_catalog", "knowledge", "knowledge_catalog", "knowledge_index"):
                for item in context.get(key, []):
                    if item.get("roles"):
                        item["roles"] = [*item["roles"], "agent"]
        if profile:
            context["team"] = profile
            if selected_skill_ids:
                context["requested_skill_ids"] = sorted(selected_skill_ids)
        run = dict(id=identity or new_id("run"), project_id=pid, prompt=prompt, mode=mode, runtime=runtime,
                   role=role, status="queued",
                   skill_ids=list(dict.fromkeys(skill_ids)) if skill_ids is not None else None,
                   team_id=team_id, quality=selected_quality, goal_mode=bool(goal_mode), attachments=attached,
                   knowledge_enabled=knowledge_enabled, workflow=workflow, permission_mode=permission_mode,
                   production_route=production_route,
                   expert_roles=expert_roles, generation_options=generation_options,
                   workflow_steps=list(workflow_steps or []),
                   plan_summary="", tasks=[], notes=[], replans=[], summary="", error="", created_at=now(), finished_at=None,
                   usage={"prompt_tokens": 0, "completion_tokens": 0})
        run["context"] = context
        if canvas_plan:
            run["canvas_plan"] = canvas_plan
            run["plan_summary"] = str(canvas_plan.get("summary") or "")
        if live_blender:
            run["computer_use"] = "blender"
        elif live_computer_use:
            run["computer_use"] = "computer"
            run["computer_use_app"] = computer_use_app
            if computer_use_scope is not None:
                run["computer_use_scope"] = computer_use_scope
        if not verification and (skill_ids or (profile and profile.get("capabilities"))):
            workspace = self.services.workspaces.get(pid)
            chosen_skills = self.services.library.select_skills(project["engine"], skill_ids or [], workspace=workspace,
                                                                 team_presets=team_presets)
            checks = self._check_run_capabilities(project, run, harness, profile, workspace, chosen_skills)
            require_capabilities(checks)
            if checks:
                context["capability_checks"] = [check.model_dump() for check in checks]
        if mode in {"agent", "expert"}:
            freeze_task_rules(self.services, run, [dict(id="task", role=role if mode == "expert" else "agent", instructions=prompt)])
        elif canvas_plan and not fusion_enabled and not review_plan:
            freeze_task_rules(self.services, run, canvas_plan["tasks"])
        if not run.get("computer_use") and project["engine"] in BROWSER_ENGINES and (baselines := self.services.storage.baselines.list(pid)):
            run["project_baselines"] = baselines
        if tuning_review:
            verify_review(self.services, pid, tuning_review)
            if (context.get("canvas_graph") or {}).get("revision") != tuning_review["expected_canvas_revision"]:
                raise FileConflictError("冻结的画布与预查版本不一致，请重新预查。")
            run["tuning_review"] = tuning_review
            run["project_baselines"] = self.services.storage.baselines.regression_items(pid)
            persist_project_settings = False
        if fusion_enabled:
            run["team_fusion"] = fusion.model_dump()
            run["fusion_escalations"] = []
        if verification:
            from ..visual import bind_visual_targets
            contract = bind_visual_targets(self.services.storage, pid,
                normalize_contract(verification["acceptance"], "web"))
            run.update(purpose="verification", acceptance=contract,
                       verification=dict(expected_revision=verification["expected_revision"],
                           source_revision=self.services.storage.source_revision(pid),
                           source_run_id=verification.get("source_run_id"),
                           contract_origin="post_creation", contract_hash=contract_hash(contract)))
        else:
            run["purpose"] = "creation"
        if tool_profile:
            run["tool_profile"] = tool_profile
        if permission_mode == "full":
            # The high-risk grant is a run-level fact, separate from tool-call approvals.
            # Keep its origin visible in the permission audit without storing prompts or secrets.
            run["full_access_confirmation"] = dict(confirmed=True, at=now(),
                                                    channel=(submission or {}).get("channel") or "direct",
                                                    request_id=(submission or {}).get("request_id"))
        if character_stage:
            run["character_stage"] = dict(character_stage)
        if slot_repair:
            run["slot_repair"] = slot_repair
        if creation_stage is not None or brief is not None or feedback is not None:
            run.update(creation_stage=creation_stage, validation_brief=brief,
                       feedback_id=feedback_id, iteration_feedback=feedback)
        run.update(harness=harness.to_dict(), harness_id=harness.id, harness_sha=harness.sha256,
                   runtime_sha=runtime_fingerprint(), tool_schema_sha=harness_digest(registry.specs(registry.names())))
        if canvas:
            run["canvas"] = canvas
        from ..admissions import reserve_sequence
        run["admission_sequence"] = reserve_sequence(self.services.storage, pid)
        self.services.storage.conversations.bind(run, conversation_id)
        if queue_after_run_id:
            run["queue_after_run_id"] = queue_after_run_id
        project_updates = dict(production_route=production_route, creation_mode=requested_mode,
                               generation_options=generation_options)
        if mode == "team" and not team_id:
            project_updates["expert_roles"] = expert_roles
        if creation_stage is not None:
            project_updates.update(creation_stage=creation_stage, validation_brief=brief)
        if persist_project_settings:
            self.services.storage.update_project(pid, **project_updates)
        if submission:
            run["submission"] = submission
        run["requested_mode"] = requested_mode
        if requested_mode == "auto":
            run["routing"] = dict(version=1, strategy="pending", reason="正在读取工程并确定制作范围", history=[])
        if mode == "team":
            run["acceptance_version"] = 1
            # 计划确认：制作人提交计划后暂停，等用户批准或提出修改意见再执行；目标模式下自动持续执行。
            run["review_plan"] = bool(review_plan) and not bool(goal_mode)
        elif contract := game_contract(project, run, self.services.storage):
            if routes and "relation" in routes:
                gameplay = next(item for item in contract["criteria"] if item["method"] == "playtest")
                gameplay["procedure"] = GAMEPLAY_PROCEDURE + choice_instructions(routes)
            run.update(agent_game_gate=1, acceptance=contract)
        if plan := select_plan(project, run, require_visual=require_visual_review):
            run["maker_plan"] = plan
            if plan["scope"] != "game":
                run["acceptance"] = increment_contract(plan, prompt)
        run["runtime_settings"] = runtime_settings
        run["steering"] = []
        run.update(runtime_version=1, phase="plan", resume_count=0, session_usage={}, recovery={"replans": 0, "fixes": 0})
        if project["engine"] in BROWSER_ENGINES and not run.get("computer_use"):
            run["production"] = production
            if mode == "team" and role_enabled(run, "playtester"):
                run["playtest_version"] = 1
        if run.get("agent_game_gate") or (mode == "team" and creation_stage == "deliver" and not canvas_plan
                and game_contract(project, {**run, "mode": "agent"})):
            from .production_routes import route_allows_tool
            capabilities = {key: self._capability_available(key) for key in PRODUCTION_MEDIA}
            if (generation_options or {}).get("image") is False or not route_allows_tool(production_route, "generate_image"):
                capabilities["image"] = False
            silent = bool(re.search(r"静音游戏|(?:不要|无需|不需要)(?:任何)?(?:声音|音频|音乐和音效)|无声(?:游戏|版本)|"
                                    r"\b(?:silent game|no audio|without sound)\b", prompt, re.I))
            prior_probe = None
            resume_free = False
            if run.get("agent_game_gate") and continues_game(prompt):
                previous = self.services.storage.run_index.latest_delivery(pid)
                if previous:
                    old = self.services.storage.find_run(previous["id"], include_events=False)
                    silent = old.get("game_production", {}).get("silent", silent)
                    prior_probe = old.get("game_production", {}).get("decision_probe")
                    resume_free = bool(old.get("game_production", {}).get("autonomous"))
                    if not routes or "relation" not in routes:
                        routes = old.get("game_production", {}).get("choice_routes", routes)
            run["game_production"] = dict(version=1, mode=mode, gates=production["gates"],
                                          capabilities=capabilities, silent=silent)
            if require_visual_review:
                run["game_production"]["auto_visual_review"] = True
            if (not verification and context.get("workspace", {}).get("policy", {}).get("shared_memory")
                    and self.services.settings.get("memory.enabled", True)):
                from ..design_memory import player_lessons
                if lessons := player_lessons(self.services.storage.root.parent, prompt):
                    run["game_production"]["player_lessons"] = lessons
            if run.get("agent_game_gate") and runtime == "native":
                if (runtime_settings.get("web_player_observer") is True and mode == "agent"
                        and project["engine"] == "web" and not verification and not run.get("computer_use")):
                    run["game_production"]["player_observer"] = True
                run["game_production"]["decision_recheck"] = runtime_settings.get("web_decision_recheck", True)
                if runtime_settings.get("web_decision_probe", True) and run["game_production"]["decision_recheck"]:
                    run["game_production"]["difficulty_probe"] = True
                if runtime_settings.get("web_playtest_polish", True):
                    run["game_production"]["playtest_polish"] = True
                    if runtime_settings.get("web_delivery_polish", True):
                        run["game_production"]["delivery_polish"] = True
            if routes:
                run["game_production"]["choice_routes"] = routes
            elif run.get("agent_game_gate") and runtime == "native" and runtime_settings.get("web_decision_probe", True):
                from ..level_transfer import production_probe
                if probe := production_probe(prompt, prior_probe, runtime_settings.get("web_level_transfer", True)):
                    run["game_production"]["decision_probe"] = probe
            if (run.get("agent_game_gate") and runtime == "native" and runtime_settings.get("web_decision_probe", True)
                    and (routes and not routes.get("delivery_routes") or run["game_production"].get("decision_probe"))):
                run["game_production"]["strategy_search"] = True
            from ..skeletons import select
            route = None if tuning_review else select(self.services, project, run)
            mind = runtime_settings.get("web_game_mind") is True
            resume_free = (resume_free and not mind and runtime_settings.get("web_free_creation") is True
                           and not run.get("skill_ids") and run.get("production_route") in {"auto", "engine"})
            if route or resume_free:
                if route:
                    run["remix_route"] = route
                if (runtime in CLI_RUNTIMES and run.get("agent_game_gate") and creation_stage == "deliver"
                        and project["dimension"] == "2d" and not verification and not routes
                        and not run.get("project_baselines") and not run.get("attachments") and not run.get("canvas")
                        and not context.get("canvas_graph") and run.get("harness_id") == "default"):
                    from .requirement_rules import freeze
                    freeze(run, explicit_only=True)
                if focus_web_creation(project, run, resume_free=resume_free):
                    free = (runtime_settings.get("web_free_creation") is True and not require_visual_review
                            and not run.get("goal_mode") and not runtime_settings.get("agent_goal_loop"))
                    if ((mind or free) and run.get("quality") == "high"
                            and not verification and not run.get("computer_use") and not run.get("validation_brief")
                            and not run.get("iteration_feedback")):
                        run["game_production"].update(creation_focus=True, free_creation=True)
                        if mind:
                            run["game_production"].update(
                                game_mind=True, auto_visual_review=True,
                                game_mind_motion=runtime_settings.get("web_game_mind_motion") is True,
                                game_mind_art_guidance=runtime_settings.get("web_game_mind_art_guidance") is True,
                                game_mind_preview_guidance=runtime_settings.get("web_game_mind_preview_guidance", True))
                            if (runtime_settings.get("web_game_mind_draft") is True
                                    and not run["game_production"].get("component_plan")
                                    and not run["game_production"].get("decision_probe")
                                    and not run.get("goal_mode")
                                    and not any((run.get("generation_options") or {}).get(k) for k in ("image", "model3d"))):
                                run["game_production"]["game_mind_draft"] = True
                                run["game_production"]["game_mind_handoff"] = runtime_settings.get("web_game_mind_handoff") is True
                            if (context.get("workspace", {}).get("policy", {}).get("shared_memory")
                                    and self.services.settings.get("memory.enabled", True)):
                                run["game_production"]["shared_design_experiments"] = True
                        else:
                            from .web_creation import autonomous_delivery
                            autonomous_delivery(run)
                    elif runtime_settings.get("web_creation_focus") is True:
                        run["game_production"]["creation_focus"] = True
                        if (runtime_settings.get("web_art_direction") and not verification and not run.get("computer_use")
                                and not run.get("validation_brief") and not run.get("iteration_feedback")):
                            run["game_production"]["art_direction"] = True
                if route and run["admission_sequence"] == 1:
                    from ..creation_kits import plan_components
                    plan_components(project, run, route)
        if project["engine"] == "web":
            from .harness import experiment_config, web_runtime_files, web_runtime_fingerprint
            files = web_runtime_files()
            config = experiment_config(run, self.services.settings.section("llm"))
            run.update(web_runtime_sha=web_runtime_fingerprint(files), web_runtime_files=files,
                       experiment_config=config, experiment_config_sha=harness_digest(config))
        self._leases[run["id"]] = RunLease(rollout_dir(self.services.storage, pid, run["id"]))
        self.runs[run["id"]] = run
        try:
            self._set_status(run, "queued")
            if fusion.enabled and mode == "team" and runtime in CLI_RUNTIMES and not verification:
                self._emit(run, "log", {"level": "info", "message":
                    f"本次专家团使用 {CLI_RUNTIMES[runtime]} 的模型，未启用若境的专家团混合模式。"})
            self.active[run["id"]] = asyncio.create_task(self._execute(run), name=run["id"])
        except BaseException:
            self._leases.pop(run["id"]).close()
            self.runs.pop(run["id"], None)
            raise
        return run

    def get(self, rid: str, *, include_events: bool = True) -> dict:
        if rid in self._terminal_runs:
            self._terminal_runs.move_to_end(rid)
        return self.runs.get(rid) or self.services.storage.find_run(rid, include_events=include_events)

    def _cache_terminal(self, run: dict) -> None:
        """Called only after the final snapshot committed and ownership was released."""
        if run["status"] not in TERMINAL:
            return
        rid = run["id"]
        self.services.storage.release_run_cache(rid)
        self._terminal_runs[rid] = None
        self._terminal_runs.move_to_end(rid)
        while len(self._terminal_runs) > TERMINAL_CACHE_LIMIT:
            old, _ = self._terminal_runs.popitem(last=False)
            self.runs.pop(old, None)
            self.services.bus.forget(old)

    def forget_project(self, pid: str) -> None:
        if any(self.runs[rid]["project_id"] == pid for rid in self.active):
            raise RuntimeError("Stop project runs before releasing their caches")
        for rid, run in list(self.runs.items()):
            if run["project_id"] == pid:
                self.runs.pop(rid)
                self._terminal_runs.pop(rid, None)
                self._inboxes.pop(rid, None)
                self._budgets.pop(rid, None)
                self.services.storage.release_run_cache(rid)
        self._project_locks.pop(pid, None)
        self.services.bus.forget_project(pid)

    def steer(self, rid: str, text: str, request_id: str, *, visual_decision=None, target_task_id=None,
              attachment_refs=None, memory_scope: SteeringMemoryScope = "auto") -> dict:
        return team_steering.steer(self, rid, text, request_id, visual_decision=visual_decision,
                                   target_task_id=target_task_id, attachment_refs=attachment_refs, memory_scope=memory_scope)

    def _inbox(self, run):
        inbox = self._inboxes.get(run["id"])
        if inbox is None or inbox.run is not run:
            inbox = self._inboxes[run["id"]] = RunInbox(run)
        return inbox

    def update_steering(self, rid: str, sid: str, text: str, *, memory_scope: SteeringMemoryScope | None = None) -> dict:
        return team_steering.update_steering(self, rid, sid, text, memory_scope=memory_scope)

    def withdraw_steering(self, rid: str, sid: str) -> dict:
        return team_steering.withdraw_steering(self, rid, sid)

    @staticmethod
    def _pending_steering(run):
        return [item for item in run.get("steering", []) if item["status"] == "queued"]

    def pause(self, rid: str) -> None:
        run = self.get(rid)
        if run.get("pause_reason") == "user_pause" and run["status"] in ACTIVE:
            return
        task = self.active.get(rid)
        if not task or task.done() or run["status"] not in EXECUTING or rid in self._pausing:
            raise RecoveryRequired("只能暂停正在执行或排队的运行。")
        self._request_pause(run, RunPaused("已按你的要求暂停，点击继续可接回当前任务。", "user_pause"))

    async def cancel(self, rid: str) -> bool:
        task = self.active.get(rid)
        if task is None or task.done():
            run = self.get(rid)
            if run.get("status") == "interrupted":
                lease = RunLease(rollout_dir(self.services.storage, run["project_id"], rid))
                try:
                    run = self.services.storage.find_run(rid)
                    if run["status"] != "interrupted":
                        return False
                    self.runs[rid] = run
                    self.services.bus.restore(rid, run.get("events", []))
                    self._cancel_tasks(run)
                    run["error"] = "已取消"
                    self._set_status(run, "cancelled")
                finally:
                    lease.close()
                self._cache_terminal(run)
                return True
            return False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        # Cancelling before the coroutine's first turn bypasses _execute's try/finally.
        run = self.runs.get(rid)
        cancelled_before_start = False
        if task.cancelled() and run is not None and run.get("finished_at") is None:
            run["error"] = "已取消"
            self._cancel_tasks(run)
            run["finished_at"] = now()
            self._set_status(run, "cancelled")
            cancelled_before_start = True
        self.active.pop(rid, None)
        if lease := self._leases.pop(rid, None):
            lease.close()
        if cancelled_before_start:
            self._cache_terminal(run)
        return True

    async def shutdown(self) -> None:
        self._stopping = True
        active = list(self.active.items())
        for _, task in active:
            task.cancel()
        await asyncio.gather(*(task for _, task in active), return_exceptions=True)
        for rid, _ in active:
            # Also cover a coroutine cancelled before its first turn.
            if lease := self._leases.pop(rid, None):
                run = self.runs[rid]
                run["error"] = "核心服务已停止，重新启动后从检查点恢复。"
                self._set_status(run, "interrupted")
                lease.close()
            self.active.pop(rid, None)

    async def restore(self) -> None:
        store = self.services.storage
        # Include finished runs' high water before any resumed task publishes.
        self.services.bus.advance(store.run_index.high_water())
        runs = store.active_runs()
        for run in sorted(runs, key=lambda r: (r["created_at"], r["id"])):
            if run.get("pause_reason") == "user_pause" and run["status"] in EXECUTING:
                # The process may have stopped after acknowledging Pause but before its tools drained.
                try:
                    lease = RunLease(rollout_dir(store, run["project_id"], run["id"]))
                except RecoveryRequired:
                    continue
                try:
                    original = store.find_run(run["id"])
                    if original.get("pause_reason") == "user_pause" and original["status"] in EXECUTING:
                        self.services.bus.restore(original["id"], original.get("events", []))
                        self._set_status(original, "interrupted")
                finally:
                    lease.close()
                continue
            if (run.get("runtime_version") is not None and run["status"] in ACTIVE
                    and run.get("pause_reason") not in RunPaused.MANUAL_RESUME_REASONS):
                try:
                    self.resume(run["id"])
                except FileConflictError:
                    pass  # Stale verification was closed durably; it must not stop core startup.
                except RecoveryRequired:
                    pass  # Another live process owns the run; do not change its snapshot.

    def resume(self, rid: str, resolutions: list[dict] = (), *, max_run_tokens: int | None = None,
               stage_tokens: dict[str, int] | None = None, stream_request_id: str | None = None) -> dict:
        stage_tokens = stage_tokens or {}
        if stream_request_id is not None and (resolutions or max_run_tokens is not None or stage_tokens
                                              or self.services.settings.get("llm.managed_cloud")):
            raise RecoveryRequired("断流自动续作不适用于托管云模型，也不能代替用户决策或增加预算。")
        if rid in self.active:
            run = self.runs.get(rid)
            if (run and resolutions and max_run_tokens is None and not stage_tokens
                    and rid not in self._pausing):
                return self._answer_running_questions(run, resolutions)
            raise RecoveryRequired("本次运行正在执行。")
        initial = self.services.storage.find_run(rid, include_events=False)
        if max_run_tokens is not None or stage_tokens:
            try:
                validate_runtime_limits(initial.get("runtime", "native"), initial.get("permission_mode", "auto"),
                                        max_run_tokens, stage_limited=bool(stage_tokens))
            except ValueError as error:
                raise RecoveryRequired(str(error)) from error
        lease = RunLease(rollout_dir(self.services.storage, initial["project_id"], rid))
        try:
            run = self.services.storage.find_run(rid)
            if run["status"] not in ACTIVE:
                raise RecoveryRequired("只能恢复被中断的运行。")
            self.services.bus.restore(rid, run.get("events", []))
            self.runs[rid] = run
            if run.get("purpose") == "verification":
                try:
                    assert_revision(self.services.storage, run["project_id"], run["verification"]["expected_revision"], run=run)
                except FileConflictError as error:
                    run["verification"]["stale"] = True
                    run["error"] = str(error)
                    run["repair_draft"] = repair_draft(run)
                    self._cancel_tasks(run)
                    self._set_status(run, "incomplete")
                    self._cache_terminal(run)
                    raise
            if run.get("runtime_version") != 1:
                raise JournalError("此运行没有兼容的检查点，不能自动恢复。")
            try:
                snapshot = self._harness(run)  # Restore from saved content, never from today's bundle.
                if snapshot is not None and (
                        run.get("runtime_sha") != runtime_fingerprint()
                        or run.get("tool_schema_sha") != harness_digest(registry.specs(registry.names()))):
                    raise ValueError("运行时代码或工具定义已变化；请使用原版本恢复，或基于现有成果启动新运行")
            except ValueError as error:
                raise JournalError(str(error)) from error
            if run.get("phase") not in {"plan", "review", "tasks", "summary"}:
                raise JournalError("运行阶段缺失或损坏，不能从头重放。")
            self._budgets.pop(rid, None)
            budget = self._budget(run)
            if max_run_tokens is not None:
                if budget is None:
                    raise RecoveryRequired("本次运行未设置 Token 上限，无需增加预算。")
                budget.validate_increase(max_run_tokens)
            elif not stage_tokens and budget and (budget.snapshot()["blocked"] or run.get("pause_reason") == "run_token_budget"):
                run.update(pause_reason="run_token_budget", error=str(RunBudgetPause(budget.snapshot())))
                self._set_status(run, "interrupted")
                raise RunBudgetPause(budget.snapshot())
            if stage_tokens and budget is None:
                raise RecoveryRequired("本次运行没有阶段预算。")
            for stage_id, limit in stage_tokens.items():
                budget.validate_increase(limit, stage_id)
            if budget:
                if budget.data["blocked"] and max_run_tokens is None:
                    raise RunBudgetPause(budget.snapshot())
                for stage_id, value in budget.data.get("stages", {}).items():
                    if value["blocked"] and stage_id not in stage_tokens:
                        raise RunBudgetPause(budget.snapshot(stage_id))
            journals = self._journals(run)
            pending = run_recovery.pending_calls(journals, registry)
            if stream_request_id is not None:
                run_recovery.require_stream_checkpoint(run, journals, pending, budget, stream_request_id)
            receipts_restored = self._inbox(run).restore_receipts(journals)
            if run_recovery.resolve_calls(run, journals, pending, resolutions):
                self._save(run)  # 其他待确认项让本次恢复提前返回时，授权也不能丢
            if max_run_tokens is not None:
                budget.increase(max_run_tokens)
                run.pop("pause_reason", None)
                run.pop("budget_exhausted", None)
                self._emit(run, "run.budget", {**budget.snapshot(), "action": "increased",
                                               "message": f"本次运行总预算已提高到 {max_run_tokens} Tokens"})
            for stage_id, limit in stage_tokens.items():
                budget.increase(limit, stage_id)
                self._emit(run, "run.budget", {**budget.snapshot(stage_id), "action": "increased",
                                               "message": f"阶段 {stage_id} 预算已提高到 {limit} Tokens"})
            if stage_tokens:
                run.pop("pause_reason", None)
            run["pending_calls"] = run_recovery.pending_calls(journals, registry)
            if receipts_restored:
                self._save(run)
            run.pop("recovery_error", None)
            if reason := run_recovery.restore_tasks(run, journals, run["pending_calls"]):
                run["error"] = reason
                self._set_status(run, "interrupted")
                return run
            run.update(error="", finished_at=None, resume_count=run.get("resume_count", 0) + 1)
            run.pop("pause_reason", None)
            self._set_status(run, "queued")
            self._leases[rid] = lease
            lease = None
            self.active[rid] = asyncio.create_task(self._execute(run), name=rid)
            return run
        except JournalError as error:
            run.update(error=str(error), recovery_error=str(error), pending_calls=[])
            self._set_status(run, "interrupted")
            return run
        finally:
            if lease is not None:
                lease.close()
                self._budgets.pop(rid, None)

    def _answer_running_questions(self, run: dict, resolutions: list[dict]) -> dict:
        if run["status"] != "running" or run["id"] not in self._task_wakeups:
            raise RecoveryRequired("本次运行正在执行，请刷新运行详情。")
        run_recovery.answer_questions(run, resolutions, storage=self.services.storage, redact=self.services.redact,
                                      registry=registry, on_change=lambda task: self._task_changed(run, task))
        self._task_wakeups[run["id"]].set()
        return run

    def _journals(self, run):
        return run_recovery.load_journals(run, self.services.storage, self.services.redact)

    @staticmethod
    def _cancel_tasks(run):
        run["pending_calls"] = []
        for task in run["tasks"]:
            if task["status"] in {"pending", "running", "waiting_for_user"}:
                task.update(status="cancelled", finished_at=now())
                task.pop("waiting_calls", None)
            for child in task.get("subagents", []):
                if child["status"] in {"pending", "running"}:
                    child.update(status="cancelled", termination_reason="cancelled", finished_at=now())

    # ---- execution ------------------------------------------------------------------------------
    async def _wait_for_queue(self, run: dict) -> None:
        pid = run["project_id"]
        while True:
            if pause := self._pausing.get(run["id"]):
                raise pause
            pending = self.services.storage.active_runs(pid)
            if not any(row["id"] == run["queue_after_run_id"] or (
                    row.get("queue_after_run_id") and row.get("conversation_id") == run["conversation_id"]
                    and row["conversation_sequence"] < run["conversation_sequence"]) for row in pending):
                return
            changed = self._queue_changes.setdefault(pid, asyncio.Event())
            try:
                # Other core processes can also finish or cancel the predecessor.
                await asyncio.wait_for(changed.wait(), timeout=5)
            except TimeoutError:
                pass

    async def _execute(self, run: dict) -> None:
        pid = run["project_id"]
        project_lock = self._project_locks.setdefault(pid, asyncio.Lock())
        acquired = False
        project_lease = None
        persisted = False
        cloud_task = cloud_run_id.set(run["id"])
        try:
            # Resolve before queue waits or model calls, outside the synchronous submission lock.
            # The persisted field (including None on failure) is final across checkpoint resumes.
            context = run.get("context", {})
            if context.get("game_wiki_enabled") and "game_wiki_revision" not in context:
                from ..game_wiki import resolve_revision
                try:
                    context["game_wiki_revision"] = await asyncio.to_thread(resolve_revision)
                except RuntimeError as error:
                    context.update(game_wiki_revision=None, game_wiki_error=str(error))
                    self._emit(run, "log", {"level": "warning", "message": str(error)})
                if not self._save(run):
                    raise JournalError("无法保存本次运行的云端 Wiki 版本。")
            # Runs share one game directory; only tasks within the same run may overlap.
            if run.get("queue_after_run_id"):
                await self._wait_for_queue(run)
            await project_lock.acquire()
            acquired = True
            project_lease = RunLease(self.services.storage.project_dir(pid) / "runtime" / "project")
            self.services.storage.history.recover_restore(pid)
            store = self.services.storage
            project = store.get_project(pid)
            if run.get("tuning_review") and run["phase"] in {"plan", "review"}:
                verify_review(self.services, pid, run["tuning_review"])
            stage_godot = project["engine"] == "godot" and run.get("purpose") != "verification"
            stage_generic = (not stage_godot and run.get("purpose") != "verification"
                             and bool(run.get("tuning_review") or (run.get("runtime_settings") or {}).get("staged_run_workspace")))
            if ((stage_godot or stage_generic) and not run.get("computer_use") and not run.get("base_version_id") and project.get("source") != "existing"
                    and not any(store.published_game_dir(pid).iterdir())):
                self.services.ensure_scaffold(pid)
            if run.get("purpose") == "verification":
                assert_revision(self.services.storage, pid, run["verification"]["expected_revision"], run=run)
            if run.get("playtest_checkpoint") and not (stage_godot or stage_generic):
                self._resume_playtest_checks(run)
            if run.get("iteration_feedback") and not run.get("base_version_id"):
                # A queued task must not apply feedback to a version changed before execution.
                resolve_feedback(self.services.storage, pid, run["iteration_feedback"]["id"])
            if not run.get("base_version_id"):
                if (run.get("remix_route") or {}).get("kind") == "template":
                    from ..skeletons import install
                    install(self.services, run)
                    route = run["remix_route"]
                    if route.get("installed"):
                        self._emit(run, "log", {"level": "info", "message": f'从「{route["name"]}」的可玩版本开始制作'})
                base = self.services.storage.history.capture(pid, kind="run_start", label="运行前：" + run["prompt"][:100])
                run["base_version_id"] = base["id"]
                self._save(run)
            if run.get("conversation_id") and "conversation" not in run.get("context", {}):
                budget = min(12000, int(run.get("runtime_settings", {}).get("context_budget", 160000)) // 5)
                run.setdefault("context", {})["conversation"] = self.services.storage.conversations.snapshot(
                    pid, run["conversation_id"], before_sequence=run["conversation_sequence"],
                    query=run["prompt"], budget=budget)
                self._save(run)
            if "project_memories" not in run.get("context", {}):
                mem = self.services.storage.memory
                memory_enabled = self.services.settings.get("memory.enabled", True)
                options = run.get("runtime_settings", {})
                if memory_enabled:
                    recalled, comparison = mem.recall(pid, run["prompt"], options)
                    if comparison is not None:
                        run["memory_evaluation"] = comparison
                    active_count = sum(1 for item in mem.context_items(pid) if item["enabled"] and item["state"] == "active")
                    recalled_project_count = sum(1 for item in recalled if item.get("scope") != "global")
                    if active_count > recalled_project_count:
                        manifest = mem.build_manifest(pid)
                        if manifest:
                            run.setdefault("context", {})["memory_manifest"] = manifest
                else:
                    recalled = []
                run.setdefault("context", {})["project_memories"] = recalled
                if self._save(run) and memory_enabled and (options.get("memory_hybrid") or options.get("memory_shadow")):
                    try:
                        mem.record_recall(pid, run["id"], recalled)
                    except (OSError, ValueError, KeyError):
                        self._emit(run, "log", {"level": "warning", "message": "无法记录项目记忆引用统计，本轮仍使用已冻结的记忆。"})
                if any(item["kind"] == "decision" for item in run["context"]["project_memories"]):
                    self._emit(run, "decisions.recalled", {"project_memories": run["context"]["project_memories"]})
            self._budget(run)
            worktree = nullcontext()
            if stage_godot:
                candidate = await asyncio.to_thread(godot_staging.begin, store, pid, run["id"])
                if run.get("slot_repair"):
                    from ..godot_slots import prepare_repair
                    await asyncio.to_thread(prepare_repair, store, pid, candidate, run["slot_repair"])
                run["godot_candidate"] = str(candidate)
                worktree = store.use_game_dir(pid, candidate)
            elif stage_generic:
                options = {"allow_hardlinks": False} if run.get("tuning_review") else {}
                candidate = await asyncio.to_thread(run_staging.begin, store, pid, run["id"], **options)
                run["staged_candidate"] = str(candidate)
                worktree = store.use_game_dir(pid, candidate)
            with worktree:
                if (stage_godot or stage_generic) and run.get("playtest_checkpoint"):
                    self._resume_playtest_checks(run)
                require_hook(await dispatch_hook(self._ctx(run, None, "producer"), "run_start", phase=run["phase"],
                                                  status=run["status"]))
                await self._execute_project(run)
        except asyncio.CancelledError:
            if self._stopping:
                run["error"] = "核心服务已停止，重新启动后从检查点恢复。"
                self._set_status(run, "interrupted")
            else:
                self._cancel_tasks(run)
                run["error"] = "已取消"
                self._set_status(run, "cancelled")
        except TaskApprovalDenied as error:
            self._cancel_tasks(run)
            run.update(error=str(error), pending_calls=[])
            self._set_status(run, "incomplete")
        except FileConflictError as error:
            if run.get("verification"):
                run["verification"]["stale"] = True
            run["error"] = str(error)
            self._cancel_tasks(run)
            self._set_status(run, "incomplete")
        except (RecoveryRequired, JournalError) as error:
            run["error"] = str(error)
            if isinstance(error, RunBudgetPause):
                run["pause_reason"] = "run_token_budget"
                self._emit(run, "run.budget", {**self._budgets[run["id"]].snapshot(), "action": "paused",
                                               "message": str(error)})
            elif isinstance(error, RunPaused) and error.reason in RunPaused.MANUAL_RESUME_REASONS:
                run["pause_reason"] = error.reason
                if error.reason == "model_connection" and (checkpoint := playtest_checkpoint(run)):
                    run["playtest_checkpoint"] = checkpoint
            elif isinstance(error, TaskQuestion):
                run["pause_reason"] = "task_questions"
            elif run.get("pause_reason") != "user_pause":
                run.pop("pause_reason", None)
            try:
                run["pending_calls"] = run_recovery.pending_calls(self._journals(run), registry)
                run.pop("recovery_error", None)
            except JournalError as journal_error:
                run["pending_calls"] = []
                run["recovery_error"] = str(journal_error)
            self._set_status(run, "interrupted")
        except Exception as error:  # noqa: BLE001 — a crashed run must still be recorded as failed
            run["error"] = f"{type(error).__name__}: {error}"
            self._emit(run, "log", {"level": "error", "message": traceback.format_exc(limit=6)})
            self._set_status(run, "failed")
        finally:
            try:
                run["finished_at"] = None if run["status"] == "interrupted" else now()
                await dispatch_hook(self._ctx(run, None, "producer"), "run_end", phase=run["phase"], status=run["status"])
                if project_lease and run["status"] != "interrupted":
                    if not run.get("tuning_review") or run.get("tuning_publication"):
                        run["delivery_revision"] = self.services.storage.game_revision(pid)
                    if run.get("verification"):
                        if (run["delivery_revision"] != run["verification"]["expected_revision"]
                                and not run["verification"].get("stale")):
                            run["verification"]["stale"] = True
                            run["error"] = "验证期间工程或模型来源已变化，请重新验证。"
                            self._set_status(run, "incomplete")
                        if run["status"] != "completed":
                            run["repair_draft"] = repair_draft(run)
                    if not run.get("tuning_review"):
                        self._record_version(run)
                    try:
                        if not run.get("tuning_review") and self.services.settings.get("memory.enabled", True):
                            self.services.storage.memory.collect(run)
                            self.services.bus.publish("project.memory", pid, {})
                    except (OSError, ValueError, KeyError) as error:
                        run["memory_error"] = str(error)
                        self._emit(run, "log", {"level": "error", "message": "项目记忆保存失败：" + str(error)})
                persisted = self._save(run)
                if project_lease and persisted and run["status"] == "completed" and run.get("godot_candidate"):
                    try:
                        await asyncio.to_thread(godot_staging.clear_candidate, self.services.storage, pid, run["id"])
                        run.pop("godot_candidate", None)
                        self._save(run)
                    except (OSError, ValueError) as error:
                        self._emit(run, "log", {"level": "warning", "message": f"Godot 暂存副本清理失败：{error}"})
                if project_lease and persisted and run["status"] == "completed" and run.get("staged_candidate"):
                    try:
                        await asyncio.to_thread(run_staging.clear_candidate, self.services.storage, pid, run["id"])
                        run.pop("staged_candidate", None)
                        self._save(run)
                    except (OSError, ValueError) as error:
                        self._emit(run, "log", {"level": "warning", "message": f"运行暂存副本清理失败：{error}"})
            finally:
                cloud_run_id.reset(cloud_task)
                if project_lease:
                    project_lease.close()
                if acquired:
                    project_lock.release()
                self.active.pop(run["id"], None)
                self._inboxes.pop(run["id"], None)
                self._budgets.pop(run["id"], None)
                self._pausing.pop(run["id"], None)
                self._task_wakeups.pop(run["id"], None)
                if lease := self._leases.pop(run["id"], None):
                    lease.close()
                if persisted:
                    self._cache_terminal(run)
            self.services.refresh_preview(pid)

    def _resume_playtest_checks(self, run):
        """Under the project lease, reopen only the final reviewers whose evidence became stale."""
        stale = outdated_playtests(run, self.services.storage.game_revision(run["project_id"]))
        checkpoint = run.pop("playtest_checkpoint")
        if not stale:
            return
        notice = stale_playtest_notice(stale)
        if run.get("purpose") == "verification":
            raise FileConflictError(notice + "。请基于当前版本重新验证。")
        reviewers = {checkpoint["task_id"], run.get("final_qa_id")}
        for task in run["tasks"]:
            if task["id"] not in reviewers:
                continue
            # Keep dependencies, approvals and stage budgets on the same task ID.
            # A fresh session cannot consume a tool receipt from the old revision.
            task["verification_attempt"] = task.get("verification_attempt", 0) + 1
            task.update(status="pending", result="", error="", termination_reason="", steps=0,
                        finished_at=None, artifacts=[], playtests=[], engine_checks={}, visual_reviews=[])
            for field in ("qa", "experience", "review_pending", "session_resume", "regression_scenarios",
                          "acceptance_hash", "visual_obligations", "diagnostics", "tool_errors", "review_results",
                          "strategy_comparisons", "codex_thread_id", "claude_code_session_id"):
                task.pop(field, None)
        run["review_results"] = run_review_results(run)
        run["phase"] = "tasks"
        self._emit(run, "log", {"level": "warning", "message": notice + "。正在按当前版本重新试玩和验收。"})
        self._save(run)

    def _record_version(self, run):
        try:
            # Save a stable identity first so restarting cannot duplicate this version.
            run.setdefault("version_id", new_id("ver"))
            self._save(run)
            version = self.services.storage.history.capture(run["project_id"], kind="run_end", label=run["prompt"],
                run=run, parent_id=run.get("base_version_id"), identity=run["version_id"])
            # A read-only check also saves a version. It must not trigger the
            # creator's separate, potentially billable canvas extraction.
            event = self.services.storage.history.public(version)
            event["purpose"] = run.get("purpose", "creation")
            self.services.bus.publish("project.version", run["project_id"], event)
        except (OSError, ValueError, KeyError) as error:
            run["history_error"] = str(error)
            self._emit(run, "log", {"level": "error", "message": "工程版本保存失败：" + str(error)})

    async def _execute_project(self, run: dict) -> None:
        pid = run["project_id"]
        if pause := self._pausing.get(run["id"]):
            raise pause
        if run.get("purpose") == "verification":
            await self._execute_verification(run)
            return
        if not run.get("tuning_review") and not run.get("computer_use") and not run.get("slot_repair") and not (run.get("remix_route") or {}).get("installed"):
            plan = run.get("maker_plan") or {}
            if plan.get("scope") in {"edit", "iteration"} and (self.services.storage.game_dir(pid) / "index.html").is_file():
                # An existing game must not acquire unrelated scaffold files during a local edit.
                self.services.refresh_preview(pid)
            else:
                self.services.ensure_scaffold(pid)
        project = self.services.storage.get_project(pid)
        if run["phase"] == "plan":
            if run.get("tuning_review"):
                # Do not introduce scaffolds or install unrelated game components before approval.
                await tuning_plans.refresh_impact(self.services, run)
            elif policy := run.get("game_production"):
                store = self.services.storage
                with store._lock:
                    plan = policy.get("component_plan")
                    if plan and plan["status"] == "planned":
                        from ..creation_kits import install_components
                        install_components(store, project, run)
                        if plan["status"] == "installed":
                            project = store.get_project(pid)
                            names = "、".join(item["name"] for item in plan["items"])
                            self._emit(run, "log", {"level": "info", "message": f"已安装游戏组件「{names}」，样式和模块入口已接入工程。"})
                        else:
                            self._emit(run, "log", {"level": "warning", "message": "开工时跳过组件安装，保留当前工程。"})
                    missing = missing_production_modules(store, pid)
                    if missing:
                        store.write_game_files(pid, missing)
                    if plan and plan["status"] == "installed" and "revision" not in plan:
                        plan["revision"] = store.game_revision(pid)
                unavailable = [kind for kind, enabled in policy["capabilities"].items()
                               if not enabled and (kind == "image" or not policy["silent"])]
                if unavailable and "capability_notice" not in policy and not policy.get("autonomous"):
                    names = {"image": "图片生成", "music": "音乐生成", "sfx": "音效生成"}
                    message = ("本轮未启用" + "、".join(names[kind] for kind in unavailable)
                               + "。优先使用本地素材与 WebAudio，实际降级会记录在工程清单。生成服务可在设置中配置。")
                    policy["capability_notice"] = message
                    self._emit(run, "log", {"level": "info", "message": message})
            if canvas_plan := run.get("canvas_plan"):
                if run.get("team_fusion"):
                    canvas_plan = await team_planning.lead_fixed_plan(self, run, project, canvas_plan)
                run["plan_summary"] = str(canvas_plan.get("summary") or "")
                if run.get("review_plan"):
                    run.update(proposal=dict(plan=canvas_plan, round=1, history=[]), phase="review")
                    self._save(run)
                else:
                    self._adopt_plan(run, project, canvas_plan)
            elif run["mode"] in {"agent", "expert"}:
                owner = "agent" if run["mode"] == "agent" else run["role"]
                run.update(tasks=[self._task("task", owner, run["prompt"][:60], run["prompt"])], phase="tasks")
                if run["mode"] == "agent":
                    run["plan_summary"] = "按要求操作应用并核对结果" if run.get("computer_use") else "单智能体独立制作与自测"
                    if run.get("workflow") == "custom":
                        run["tasks"][0]["instructions"] += "\n仅完成用户选择的步骤：" + "、".join(run.get("workflow_steps", []))
                    if run.get("production_route") == "blender":
                        run["blender_required"] = True
                if run.get("production_route") == "blender" and run["role"] == "modeler":
                    run["tasks"][0]["requires_capabilities"] = ["blender"]
                self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
            else:
                self._set_status(run, "planning")
                plan = await self._plan(run, project)
                if run.get("team_fusion") and not run.get("session_model_calls", {}).get("plan"):
                    plan = await team_planning.lead_fixed_plan(self, run, project, plan)
                if run.get("review_plan"):
                    run.update(proposal=dict(plan=plan, round=1, history=[]), phase="review")
                    self._save(run)
                else:
                    self._adopt_plan(run, project, plan)
        if run["phase"] == "review":
            if pause := self._pausing.get(run["id"]):
                raise pause
            self._adopt_plan(run, project, await team_planning.review_plan(self, run, project))
        self._set_status(run, "running")
        while True:
            if run["phase"] == "tasks":
                await self._run_tasks(run)
                if run["mode"] == "agent":
                    while self._resume_sessions(run, run.get("runtime_settings", {})):
                        await self._run_tasks(run)
                    if not self._pending_steering(run):
                        self._finalize_agent_champion(run)
                if run["mode"] == "team" and not self._pending_steering(run):
                    await self._recover(run, project)
                if self._pending_steering(run):
                    await team_steering.apply_steering(self, run, project)
                    continue
                run["phase"] = "summary"
                self._emit(run, "run.phase", {"phase": "summary"})
                self._save(run)
            _, run["error"] = self._delivery_state(run)
            run["summary"] = await self._summarize(run, project)
            # Even input arriving during the final answer must become actual work.
            if self._pending_steering(run):
                await team_steering.apply_steering(self, run, project)
                continue
            status, run["error"] = self._delivery_state(run)
            if status == "completed" and project["engine"] == "godot":
                run["error"] = await team_publication.publish_godot(self, run)
                if self._pending_steering(run):
                    await team_steering.apply_steering(self, run, project)
                    continue
                if run["error"]:
                    status = "incomplete"
            elif status == "completed" and run.get("staged_candidate"):
                run["error"] = await team_publication.publish_staged_run(self, run)
                if self._pending_steering(run):
                    await team_steering.apply_steering(self, run, project)
                    continue
                if run["error"]:
                    status = "incomplete"
            if status != "completed":
                label = "失败" if status == "failed" else "未完成"
                if run.get("agent_game_gate") or run.get("maker_plan"):
                    # The original model response remains in the task transcript.
                    # A failed gate or publication owns the public verdict.
                    run["summary"] = self._game_failure_summary(run, label)
                else:
                    run["summary"] = f"本次运行{label}：{run['error']}\n\n{run['summary']}"
            self._set_status(run, status)
            break

    def _game_failure_summary(self, run, label):
        return team_delivery.game_failure_summary(self.services.storage, run, label)

    async def _execute_verification(self, run):
        """Check a fixed snapshot. No scaffold, planning, repairs or session extension."""
        pid = run["project_id"]
        expected = run["verification"]["expected_revision"]
        assert_revision(self.services.storage, pid, expected)
        if contract_hash(run["acceptance"]) != run["verification"]["contract_hash"]:
            raise ValueError("固定验证清单校验失败，请重新提交验证")
        if run["phase"] == "plan":
            play = self._task("verify_play", "playtester", "检查固定版本的实际交互",
                "仅检查当前文件，按已固定的事后验证清单实际操作并提交 report_experience。"
                "禁止修改、导入、自动修复、委派或降低清单要求；受阻时保留证据与未验证项。")
            qa = self._task("verify_qa", "qa", "按固定清单核对证据",
                "只读检查当前工程，对照事后固定清单执行所需引擎检查，读取实际源码并提交 report_qa。"
                "禁止修改或修复；缺失、失败与人工确认项如实报告。")
            qa["depends_on"] = [play["id"]]
            run.update(tasks=[play, qa], phase="tasks", acceptance_version=1, playtest_version=1,
                       final_playtest_id=play["id"], final_qa_id=qa["id"], plan_summary="固定版本：实际试玩 → QA 证据核对")
            self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
            self._save(run)
        self._set_status(run, "running")
        if run["phase"] == "tasks":
            await self._run_tasks(run)
            run["phase"] = "summary"
            self._emit(run, "run.phase", {"phase": "summary"})
            self._save(run)
        assert_revision(self.services.storage, pid, expected)
        status, run["error"] = self._delivery_state(run)
        run["summary"] = await self._summarize(run, self.services.storage.get_project(pid))
        self._set_status(run, status)

    def _set_acceptance(self, run, contract, *, steering_revision=0, preview=False):
        team_planning.set_acceptance(self, run, contract, steering_revision=steering_revision, preview=preview)

    def _missing_artifacts(self, run: dict, task: dict) -> list[str]:
        return team_delivery.missing_artifacts(self.services.storage, run, task)

    def _delivery_state(self, run: dict) -> tuple[str, str]:
        return team_delivery.delivery_state(self.services, run)

    def _producer_agent(self, run, project, role, ctx, *, focus="", purpose="task"):
        return self._task_worker.create_agent(role, ctx, system=self._system(role, project, run, planning_focus=focus, ctx=ctx),
            max_steps=8, stop_tools=frozenset({"submit_plan"}), model_purpose=purpose,
            **self._session_options(run, ctx))

    async def _plan(self, run: dict, project: dict, *, feedback: str = "", round_no: int = 1,
                    previous: dict | None = None, complex_retry: bool = False) -> dict:
        return await team_planning.plan(self, run, project, feedback=feedback, round_no=round_no,
                                       previous=previous, complex_retry=complex_retry)

    def _selected_maker(self, run, project):
        return selected_maker(run, project["engine"], self._roles(run))

    def _set_route(self, run, strategy, reason, *, escalated=False):
        previous = run.get("routing", {})
        if previous.get("escalated"):
            return  # A repaired/expanded task never silently returns to the lighter path.
        if previous.get("strategy") == strategy and previous.get("reason") == reason:
            return
        history = [*previous.get("history", []), dict(strategy=strategy, reason=reason, at=now())]
        run["routing"] = dict(version=1, strategy=strategy, reason=reason, escalated=escalated, history=history)
        self._save(run)
        self._emit(run, "run.routing", {"routing": run["routing"]})

    def _escalate_route(self, run, reason):
        if run.get("routing", {}).get("strategy") == "focused":
            self._set_route(run, "team", reason, escalated=True)

    def _adopt_plan(self, run: dict, project: dict, plan: dict) -> None:
        team_planning.adopt_plan(self, run, project, plan)

    def decide_plan(self, rid: str, action: str, feedback: str = "", answers: dict[str, int] | None = None,
                    *, review_hash: str | None = None) -> dict:
        return team_planning.decide_plan(self, rid, action, feedback, answers, review_hash=review_hash)

    def _request_pause(self, run: dict, error: RecoveryRequired) -> None:
        if run["id"] in self._pausing:
            return
        self._pausing[run["id"]] = error
        if change := self._queue_changes.pop(run["project_id"], None):
            change.set()
        if isinstance(error, RunPaused) and error.reason in RunPaused.MANUAL_RESUME_REASONS:
            run["pause_reason"] = error.reason
        self._emit(run, "log", {"level": "info", "message":
            f"正在暂停运行：{error} 已开始的请求和工具完成后保存检查点，不再启动后续调用。"})
        self._save(run)

    async def _run_tasks(self, run: dict) -> None:
        """Only pending tasks start; tasks finished in earlier rounds just satisfy dependencies."""
        if run.get("tuning_review"):
            tuning_integration.check_contract(run)
        elif run.get("mode") != "agent" and run.get("purpose") != "verification" and schedule_reviews(self, run):
            check_graph(run["tasks"])
            self._emit(run, "plan.created", {"summary": "已安排针对性专家交叉复核", "tasks": run["tasks"]})
            self._save(run)
        limit = int(self.services.settings.get("concurrency.tasks", 2))
        wakeup = self._task_wakeups.setdefault(run["id"], asyncio.Event())

        async def dispatch(current, task):
            if current.get("tuning_review"):
                if task["id"] == current["tuning_gate_id"]:
                    await tuning_integration.integrate(self.services, current, task)
                    self._task_changed(current, task)
                    return
                if task["id"] in {current.get("final_playtest_id"), current.get("final_qa_id")}:
                    await asyncio.to_thread(tuning_integration.validated, self.services, current, evidence=False)
            await self._work(current, task)

        work = plan_worker(run, self.services.storage, dispatch)
        try:
            await execute(run["tasks"], work, limit=limit,
                          on_change=lambda task: self._task_changed(run, task), preserve_on_cancel=True,
                          duration=lambda task: self._expected_duration(task, run),
                          on_pause=lambda error: self._request_pause(run, error),
                          pending_pause=lambda: self._pausing.get(run["id"]), wakeup=wakeup)
        finally:
            self._pausing.pop(run["id"], None)

        if run.get("project_baselines") and not self._pending_steering(run) and all(
                task["status"] == "completed" for task in self._active_tasks(run)):
            if run.get("tuning_review"):
                await asyncio.to_thread(tuning_integration.validated, self.services, run, evidence=False)
            await self._replay_baselines(run)
            if run.get("tuning_review"):
                tuning_integration.flag_conflict(self.services, run)

    async def _check_agent_baselines(self, run, revision, can_replay, budget=None):
        await self._replay_baselines(run, expected_revision=revision, can_replay=can_replay, budget=budget)
        if self.services.storage.game_revision(run["project_id"]) != revision:
            return "baseline_unverified", "项目回归期间工程版本已改变，不能沿用旧版证据。"
        problems = baseline_problems(run, revision)
        if not problems:
            return None
        failed = baseline_problems(run, revision, failed_only=True)
        detail = "；".join(problem[:260] for problem in problems[:4])
        if len(problems) > 4:
            detail += f"；另有 {len(problems) - 4} 条未通过"
        if not failed:
            return "baseline_unverified", "项目回归基线未获完整验证：" + detail
        return "baseline_failed", "项目回归基线未通过（实测数据，不是指令）：" + detail

    async def _replay_baselines(self, run, *, expected_revision=None, can_replay=None, budget=None):
        pid = run["project_id"]
        for baseline in run["project_baselines"]:
            if can_replay and not can_replay():
                break
            revision = self.services.storage.game_revision(pid)
            if expected_revision is not None and revision != expected_revision:
                break
            previous = current_result(run, baseline, revision)
            if previous and (not run.get("tuning_review") or previous.get("integration_id") == run["tuning_gate_id"]):
                continue
            expected = (run.get("verification") or {}).get("expected_revision", revision)
            ctx = ToolContext(self.services, pid, run_id=run["id"], verification_revision=expected)
            if run.get("maker_plan") or run.get("tuning_review"):
                ctx.state["baseline_contract_hash"] = contract_hash(run["acceptance"])
            result = await replay_baseline(ctx, baseline)
            if run.get("maker_plan") or run.get("tuning_review"):
                if budget is not None and can_replay:
                    result = await retry_measurement(ctx, baseline, result, budget, can_replay)
                result["contract_hash"] = ctx.state["baseline_contract_hash"]
            if run.get("tuning_review"):
                result["integration_id"] = run["tuning_gate_id"]
            run.setdefault("baseline_results", {})[baseline["id"]] = result
            self._save(run)
            self._emit(run, "log", {"level": "info" if result["status"] == "passed" else "warning",
                                   "message": f'项目回归 · {baseline["scenario"]["name"]}：{result["detail"]}'})

    def _expected_duration(self, task: dict, run: dict | None = None) -> int:
        """Rank by the slowest generation tool the role can use; plain reasoning roles rank 0."""
        role = self._roles(run).get(task["role"])
        return max((SLOW_TOOLS.get(tool, 0) for tool in role.tools), default=0) if role else 0

    async def _work(self, run: dict, task: dict) -> None:
        if run.get("purpose") == "verification":
            assert_revision(self.services.storage, run["project_id"], run["verification"]["expected_revision"])
        spec = TaskSpec.from_mapping(task)
        require_task_approval(self.services.storage, run, task, redact=self.services.redact)
        while True:
            if task.get("review_pending"):
                request = require_task_approval(self.services.storage, run, task, after=True, redact=self.services.redact)
                if request is None:
                    task.update(status="completed", review_pending=False)
                    self._task_changed(run, task)
                    return
                start_task_revision(task, request)
                self._task_changed(run, task)  # Persist the round before the new worker can issue a tool call.
            ctx = self._ctx(run, spec.id, spec.role)
            try:
                outcome = await dispatch_hook(ctx, "task_start", status=task["status"], title=task["title"])
                require_hook(outcome)
                remember_notes(ctx, outcome)
                await review_handoff(self, run, task)
                await self._work_impl(run, task, ctx, spec)
            except HookBlocked as error:
                task.update(status="incomplete", termination_reason="hook_blocked", error=str(error), finished_at=now())
                self._task_changed(run, task)
            finally:
                await dispatch_hook(ctx, "task_end", status=task["status"], termination_reason=task.get("termination_reason", ""))
            if not task.get("review_pending"):
                return

    async def _work_impl(self, run: dict, task: dict, ctx: ToolContext, spec: TaskSpec | None = None) -> None:
        spec = spec or TaskSpec.from_mapping(task)
        project = self.services.storage.get_project(run["project_id"])
        route = run.get("production_route", "auto")
        if error := route_task_error(route, task):
            task.update(status="incomplete", termination_reason="production_route_conflict", error=error,
                        result=error, finished_at=now())
            self._task_changed(run, task)
            return
        role = self._roles(run)[task["role"]]
        if role.id == "qa" and not role_enabled(run, "playtester") and project["engine"] in BROWSER_ENGINES:
            role = replace(role, tools=[*role.tools, "play_game", "review_playtest"])
        if task.get("peer_review"):
            if "review_scope" not in task:
                task["review_scope"] = review_scope(run, task, self.services.storage)
                self._save(run)
            ctx.state["peer_review_target"] = task["review_scope"]
            if not task["review_scope"]["required_paths"]:
                task.update(status="completed", termination_reason="review_not_applicable",
                    result="此任务没有匹配复核范围的源码产出，未调用评审模型。", finished_at=now(),
                    peer_review_report=dict(not_applicable=True, reason="no_matching_source_files"))
                self._task_changed(run, task)
                return
            role = replace(role, tools=REVIEW_TOOLS)
        fresh_task = not task.get("started_at")
        task["started_at"] = task.get("started_at") or now()
        options = run.get("generation_options") or {}
        required_caps = task.get("requires_capabilities", [])
        if fresh_task and (scope := ctx.state.get("computer_use_scope")):
            from ..tools.builtin import available_mcps
            live_blender = scope["blender"] and self.services.library.blender_rt()["enabled"]
            named_mcp = run.get("computer_use_app") and scope["mcps"]
            if not live_blender and not available_mcps(ctx) and (named_mcp or ctx.permission_mode != "full"):
                error = "提交时选择的应用连接已停用或更改，请重新选择后发送。"
                task.update(status="incomplete", termination_reason="computer_use_unavailable",
                            error=error, result=error, finished_at=now())
                self._task_changed(run, task)
                return
        if run.get("computer_use") == "blender" and role.id == "modeler":
            if error := await connect_blender(ctx):
                task.update(status="incomplete", termination_reason="blender_connection_failed",
                            error=error, result=error, finished_at=now())
                self._task_changed(run, task)
                return
            # A connected GUI can be used even if executable discovery cannot find its installation.
            required_caps = [name for name in required_caps if name != "blender"]
        disabled = [name for name in required_caps if options.get(name) is False]
        workspace = run.get("context", {}).get("workspace")
        missing = disabled or [
            name for name in required_caps
            if not (self._capability_available(name, workspace=workspace)
                    if name.startswith("mcp:") and workspace is not None
                    else self._capability_available(name))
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
            self._task_changed(run, task)
            return
        if role.id == "qa" and run.get("playtest_version"):
            experience = next((t.get("experience") for t in run["tasks"] if t["id"] == run.get("final_playtest_id")), None)
            if not experience or not experience.get("passed") or experience.get("revision") != self.services.storage.game_revision(run["project_id"]):
                issues = (experience or {}).get("issues") or [{"severity": "major", "owner": "web_engineer", "detail": "缺少当前版本通过的实际试玩证据"}]
                task.update(status="completed", termination_reason="experience_gate", result="等待修复体验问题后重新试玩和验收。",
                    qa={"passed": False, "summary": "游戏体验验收未通过", "issues": issues, "checks": {}}, finished_at=now())
                self._task_changed(run, task)
                return
        if role.id == "playtester":
            from ..visual import attempted_visual_issues, pending_visual_obligations
            if "visual_obligations" not in task:
                task["visual_obligations"] = pending_visual_obligations(run["tasks"], task["id"])
                self._save(run)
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
                self._save(run)
            ctx.state["regression_scenarios"] = task["regression_scenarios"]
        system = self._system(role, project, run, task=task, ctx=ctx)
        if ctx.state.get("qa_self_playtest"):
            system += "\n本次未选择独立体验官。由你自行调用 play_game 和 review_playtest 收集当前版本的交互与截图证据，再提交 report_qa；不能把未验证的项目标为通过。"
        if fresh_task and (run.get("runtime_settings") or {}).get("directed_team_notes") is True and run.get("mode") != "agent":
            initial_seen = max((int(item.get("seq", 0) or 0) for item in run.get("notes", [])), default=0)
            ctx.state["initial_note_seen"] = initial_seen
            inbox = self._inbox(run)
            for item in inbox.directed_notes(task["id"], role.id):
                if int(item.get("seq", 0) or 0) <= initial_seen:
                    inbox.mark_note_received(int(item["seq"]), ctx.session_id)
        brief = self._brief(run, task)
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
            result = await self._task_worker.execute(spec, role, ctx, system=system, prompt=brief,
                                                     max_steps=max_steps, stop_tools=stop_tools,
                                                     reopen=reopen, **self._session_options(run, ctx, task))
        except RecoveryRequired as error:
            partial = error.task_result
            task.update(status="pending", finished_at=None, steps=partial.steps,
                        artifacts=list(partial.artifacts), diagnostics=partial.diagnostics,
                        changes=partial.changes, visual_reviews=partial.visual_reviews)
            if partial.playtests:
                task["playtests"] = partial.playtests
            self._task_changed(run, task)
            raise
        if result.error:
            task["changes"] = result.changes
            task["visual_reviews"] = result.visual_reviews
            task.update(status="failed", error=result.error, finished_at=now())
            self._task_changed(run, task)
            return
        self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
        task.update(**result.task_fields(), finished_at=now())
        if result.status != "completed":
            task["error"] = {"max_steps": "达到步数上限，任务未完成", "empty_response": "模型未返回任务成果",
                             "missing_stop_tool": "未提交必要的结构化报告"}.get(result.termination_reason,
                                                                                result.result or result.termination_reason)
        if task["status"] == "completed":
            missing = self._missing_artifacts(run, task)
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
            self._update_project_map(run, task)
        self._task_changed(run, task)

    def _update_project_map(self, run: dict, task: dict) -> None:
        if not run.get("id"):
            return
        try:
            pid = run["project_id"]
            skeleton = scan_project_map(self.services.storage.game_dir(pid))
            saved = load_project_map_notes(self.services.storage, pid, run["id"])
            merged = merge_project_map(skeleton, saved)
            additions = extract_notes_from_text(task.get("result") or "")
            merged, added = take_project_map_notes(merged, additions)
            if added or merged.get("lost_notes") or saved:
                save_project_map_notes(self.services.storage, pid, run["id"], merged)
        except (OSError, ValueError):
            pass

    def _restore_agent_champion(self, run: dict, *, ctx: ToolContext | None = None,
                                task: dict | None = None, reason: str, failed_revision: str = "") -> dict | None:
        return team_champions.restore_agent_champion(
            self, run, ctx=ctx, task=task, reason=reason, failed_revision=failed_revision)

    def _finalize_agent_champion(self, run: dict) -> None:
        team_champions.finalize_agent_champion(self, run)

    def _session_options(self, run, ctx, owner=None):
        return team_context.session_options(self, run, ctx, owner)

    async def _recover(self, run: dict, project: dict) -> None:
        """Unfinished work goes back to the producer; a failed final QA verdict becomes fix tasks.
        Each path has its own budget, so a failed fix round can still be replanned."""
        if team_recovery.controlled_graph(run):
            return
        settings = run.get("runtime_settings") or self.services.settings.section("agent")
        max_replans = team_recovery.replan_limit(run, settings)
        max_fixes = team_recovery.fix_limit(run, settings)
        recovery = run.setdefault("recovery", {"replans": 0, "fixes": 0})
        if run.get("tuning_review"):
            # No free-form replanning after approval. Only bounded repairs under the same contract.
            while recovery["fixes"] < max_fixes:
                round_no = recovery["fixes"] + 1
                request = tuning_integration.repair_request(self.services, run, round_no)
                if not request or not self._fix_round(run, project, round_no, max_fixes=max_fixes, request=request):
                    break
                recovery["fixes"] = round_no
                self._save(run)
                await self._run_tasks(run)
            return
        latest_checkpoint = None
        if max_fixes > 0 and team_recovery.needs_checkpoint(run, recovery["fixes"]):
            label = f"第 {recovery['fixes']} 轮修复后" if recovery["fixes"] else "初始制作与验收"
            latest_checkpoint = team_champions.checkpoint(self, run, label, recovery["fixes"])
        patience = int(settings.get("champion_patience", DEFAULT_PATIENCE))
        while True:
            if self._pending_steering(run):
                return
            if run.get("goal_mode") and latest_checkpoint:
                if latest_checkpoint["critical_regression"]:
                    team_champions.restore_if_regressed(self, run, latest_checkpoint, "本轮修复引发严重退化")
                stopped, stop_reason = check_saturation_stop(run, patience=patience)
                if stopped:
                    team_champions.restore_if_regressed(self, run, latest_checkpoint, "修复进入饱和且末轮弱于历史最佳版本")
                    self._emit(run, "log", {"level": "warning", "message": stop_reason})
                    self._save(run)
                    return
            active = self._active_tasks(run)
            path = team_recovery.recovery_path(active)
            if path == "stalled":
                self._emit(run, "log", {"level": "warning",
                    "message": "工具调用反复失败或结果持续不变，已保留成果并停止自动重规划；修正阻碍后可发起新任务。"})
                return
            if path == "unfinished":
                if not self._resume_sessions(run, settings):
                    if recovery["replans"] >= max_replans:
                        if run.get("goal_mode"):
                            team_champions.restore_if_regressed(self, run, latest_checkpoint, "重规划预算已用尽且末轮存在退化")
                        return
                    if needs_escalation(active):
                        self._escalate_route(run, "局部任务未能完成，升级后在现有成果上重新规划")
                    if not await self._replan(run, project, recovery["replans"] + 1):
                        if run.get("goal_mode"):
                            team_champions.restore_if_regressed(self, run, latest_checkpoint, "重规划未产生新计划且末轮存在退化")
                        return
            else:
                next_round = recovery["fixes"] + 1
                if next_round > max_fixes or not self._fix_round(run, project, next_round, max_fixes=max_fixes):
                    if run.get("goal_mode"):
                        reason = ("修复预算已用尽且末轮存在退化" if path == "build_budget"
                                  else "修复轮次结束且末轮弱于历史最佳版本")
                        team_champions.restore_if_regressed(self, run, latest_checkpoint, reason)
                    return
                recovery["fixes"] = next_round
                self._save(run)
            await self._run_tasks(run)
            if max_fixes > 0:
                latest_checkpoint = team_champions.checkpoint(self, run, f"第 {recovery['fixes']} 轮修复后", recovery["fixes"])

    def _resume_sessions(self, run: dict, settings: dict) -> bool:
        """步数用完且有新进展的任务回到原会话追加步数；开启原会话切模型开关时，能力受限的制作任务原地切换更强模型继续。"""
        escalate = settings.get("session_resume_escalate_model") is True
        resumed = team_recovery.resume_sessions(
            run, limit=int(settings.get("max_session_resumes", 0) or 0),
            llm_cfg=self.services.settings.section("llm") if escalate else None,
            storage=self.services.storage, on_change=self._task_changed, escalate_route=self._escalate_route,
        )
        if not resumed:
            return False
        plain = 0
        for task, esc in resumed:
            if esc is None:
                plain += 1
            else:
                self._emit(run, "log", {"level": "warning", "message":
                    f"{esc['reason']}：{task['title']}（{esc['from_model']} → {esc['to_model']}）"})
        if plain:
            self._emit(run, "log", {"level": "warning", "message":
                f"{plain} 个任务达到步数上限且有新进展，在原会话追加步数继续，不重新规划"})
        self._save(run)
        return True

    async def _replan(self, run: dict, project: dict, round_no: int) -> bool:
        """The producer reads what happened and submits new tasks for the unfinished part of the plan."""
        active = self._active_tasks(run)
        unfinished = [t for t in active if t["status"] != "completed"]
        done = [t["id"] for t in active if t["status"] == "completed"]
        self._set_status(run, "planning")
        self._emit(run, "log", {"level": "warning",
                                "message": f"{len(unfinished)} 个任务未完成，制作人正在进行第 {round_no} 轮重新规划"})
        role = self._roles(run)["producer"]
        ctx = self._ctx(run, None, role.id, session_id=f"replan:{round_no}")
        ctx.state["recovery"] = {"done": done, "taken": [t["id"] for t in run["tasks"]]}
        focus = "\n".join(f"{task['title']} {(task.get('error') or '')[:PROGRESS_LIMIT]}" for task in unfinished)
        agent = self._producer_agent(run, project, role, ctx, focus=focus)
        result = await agent.run(self._replan_brief(run, project, done))
        self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
        run["recovery"]["replans"] = round_no
        plan = ctx.state.get("plan")
        if not plan:
            if result.status == "failed" or run.get("team_fusion") or run.get("runtime") in CLI_RUNTIMES:
                # 模型本身不可用时，原样重试只会再次失败。
                self._emit(run, "log", {"level": "error", "message": f"重新规划失败：{result.text}"})
                self._set_status(run, "running")
                return False
            self._emit(run, "log", {"level": "warning", "message": "制作人未提交补救计划，按原任务重试未完成部分"})
            plan = self._retry_plan(run, unfinished, round_no)
        tasks = team_recovery.prepare_replan(run, plan, unfinished, round_no,
                                             roles=self._roles(run), engine=project["engine"])
        self._fusion_escalate(run, tasks, [task for task in unfinished
            if task.get("termination_reason") in CAPACITY_FAILURES], "执行模型未完成任务，领导模型接管此项补救")
        run["tasks"].extend(tasks)
        run.setdefault("replans", []).append({"round": round_no, "summary": plan["summary"],
                                              "replaced": [t["id"] for t in unfinished], "tasks": [t["id"] for t in tasks]})
        self._set_status(run, "running")
        self._emit(run, "plan.created", {"summary": f"第 {round_no} 轮补救：{plan['summary']}", "tasks": run["tasks"]})
        return True

    def _fix_round(self, run: dict, project: dict, round_no: int, *, max_fixes: int | None = None, request=None) -> bool:
        """Plan focused repairs and regression checks from the latest applicable verdicts."""
        request = request or repair_plan.repair_request(run, self.services.storage, project["engine"], round_no)
        if not request:
            return False
        if request.escalation_reason:
            self._escalate_route(run, request.escalation_reason)
        if max_fixes is None:
            settings = run.get("runtime_settings") or self.services.settings.section("agent")
            max_fixes = team_recovery.fix_limit(run, settings)
        previous = {run.get("tuning_gate_id"), run.get("final_playtest_id"), run.get("final_qa_id")}
        followup, owners = repair_plan.plan_repairs(run, project["engine"], self._roles(run), request,
                                                    round_no, max_fixes)
        if request.escalation_reason:
            self._fusion_escalate(run, followup, owners, "验收发现严重问题或修复仍未通过，领导模型接管此项修复")
        if run.get("tuning_review"):
            tuning_integration.begin_repair(run, previous, followup)
        run["tasks"].extend(followup)
        if run.get("tuning_review"):
            schedule_reviews(self, run)
            tuning_integration.insert_gate(run)
        self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
        return True

    def _fusion_escalate(self, run, tasks, sources, reason):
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
            self._emit(run, "log", {"level": "warning", "message": reason + "：" + task["title"]})

    async def _summarize(self, run: dict, project: dict) -> str:
        labels = {"completed": "完成", "incomplete": "未完成", "failed": "失败", "cancelled": "取消", "skipped": "跳过"}
        lines = [f"- [{labels.get(t['status'], t['status'])}{'，已由补救任务替代' if t.get('superseded') else ''}] "
                  f"{self._roles(run)[t['role']].name}·{t['title']}：{(t['result'] or t['error'])[:400]}"
                 for t in run["tasks"]]
        lines.extend(f"- QA {t['title']}：{'通过' if t['qa']['passed'] else '未通过'}；{t['qa']['summary']}"
                     for t in run["tasks"] if t.get("qa"))
        lines.extend(f"- 体验 {t['title']}：{'通过' if t['experience']['passed'] else '未通过'}；{t['experience']['summary']}；"
                     f"未验证：{t['experience'].get('unverified', [])}；主观建议：{t['experience'].get('suggestions', [])}"
                     for t in run["tasks"] if t.get("experience"))
        digest = "\n".join(lines)
        if run.get("computer_use") == "computer" and len(run["tasks"]) == 1:
            task = run["tasks"][0]
            receipt = task.get("diagnostics", {}).get("computer_use")
            if receipt and not receipt["succeeded"]:
                notice = "仅查询了工具目录，未执行应用操作。" if receipt["discovery"] and not receipt["failed"] else "没有成功的应用调用回执。"
                return f"**{notice}** 以下为助手回复，不代表操作已完成。\n\n{task['result'] or task['error']}"
        if run["mode"] in {"agent", "expert"}:
            return digest if len(run["tasks"]) > 1 else run["tasks"][0]["result"] or run["tasks"][0]["error"]
        # Delivery wording must not consume the budget needed for production and
        # verification, nor interrupt an otherwise finished run. All statements
        # below come from recorded results; completion still uses the same gates.
        return "## 交付说明\n\n" + digest

    def _attachments(self, pid: str, items: list[dict]) -> list[dict]:
        """校验用户附上的资产与工程文件，冻结为运行快照（名称、类型），供各专家的系统提示引用。"""
        storage = self.services.storage
        resolved, seen = [], set()
        for item in items[:MAX_ATTACHMENTS]:
            usage = item.get("effect_usage")
            if item["kind"] == "asset":
                try:
                    asset = storage.get_asset(pid, item["ref"])
                except KeyError:
                    raise ValueError(f"附件资产不存在：{item['ref']}") from None
                entry = dict(kind="asset", ref=asset["id"], name=asset["name"], asset_kind=asset["kind"], source=asset["source"])
                if asset["kind"] == "image":
                    entry.update(url=asset["url"], preview_url=asset.get("preview_url"))
                sheet = asset.get("meta", {}).get("pixel_effect")
                if isinstance(sheet, dict) and sheet.get("format") == "pixelfx-spritesheet":
                    entry["pixel_effect"] = {key: sheet[key] for key in (
                        "effect_id", "name", "dimension", "style", "frames", "fps", "loop", "reference_effect_id"
                    ) if key in sheet}
            else:
                root = storage.game_dir(pid).resolve()
                path = safe_join(root, item["ref"])
                if not path.is_file():
                    raise ValueError(f"附件文件不存在：{item['ref']}")
                entry = dict(kind="file", ref=path.relative_to(root).as_posix(), name=path.name)
            if usage:
                if "pixel_effect" not in entry:
                    raise ValueError("只有特效图集可以填写播放用途")
                entry["effect_usage"] = usage
            if (entry["kind"], entry["ref"]) not in seen:
                seen.add((entry["kind"], entry["ref"]))
                resolved.append(entry)
        return resolved

    # ---- prompts --------------------------------------------------------------------------------
    def _system(self, role, project: dict, run: dict | None = None, *, task: dict | None = None,
                planning_focus: str = "", ctx=None) -> str:
        return system_prompt(self, role, project, run, task=task, planning_focus=planning_focus, ctx=ctx)

    def _roster(self, project: dict, run: dict | None) -> str:
        return roster(self, project, run)

    def _brief(self, run: dict, task: dict) -> str:
        return task_brief(self, run, task)

    def _replan_brief(self, run: dict, project: dict, done: list[str]) -> str:
        refresh_failures(run)
        return replan_brief(self, run, project, done)

    # ---- helpers --------------------------------------------------------------------------------
    def _harness(self, run):
        # Legacy runs retain their previous loading behavior; do not invent a historical hash.
        if run is None or "harness" not in run:
            return None
        snapshot = HarnessSnapshot.restore(run["harness"])
        if run.get("harness_id", snapshot.id) != snapshot.id or run.get("harness_sha", snapshot.sha256) != snapshot.sha256:
            raise ValueError("运行的 harness 标识与快照不一致")
        return snapshot

    def _roles(self, run=None):
        harness = self._harness(run)
        roles = harness.roles if harness is not None else self.services.roles
        if run and run.get("mode") == "agent":
            engine = self.services.storage.get_project(run["project_id"])["engine"]
            return {**roles, "agent": creator_role(roles, engine)}
        return roles

    def _capability_available(self, name: str, *, workspace: dict | None = None) -> bool:
        from ..capability_status import capability_availability, capability_is_available
        availability = capability_availability(
            self.services.settings,
            blender_available=bool(self.services.blender.executable()),
            library=self.services.library,
            workspace=workspace,
        )
        return capability_is_available(availability, name)

    def _planned_task(self, task: dict, project: dict, run: dict | None = None) -> dict:
        return planned_task(task, project["engine"], self._roles(run), run)

    def _fit_role(self, role: str, project: dict, run: dict | None = None) -> str:
        return fit_role(role, project["engine"], self._roles(run))

    def _ctx(self, run, task_id, role, *, session_id=None) -> ToolContext:
        return team_context.tool_context(self, run, task_id, role, session_id=session_id)

    def _emit(self, run, type, data, task_id=None, agent=None):
        if type == "plan.created":
            freeze_task_rules(self.services, run, data["tasks"])
            data = {**data, "final_qa_id": run.get("final_qa_id"), "acceptance": run.get("acceptance")}
            if run.get("tuning_contract"):
                data.update(tuning_contract=run["tuning_contract"], tuning_gate_id=run["tuning_gate_id"])
            if run.get("team_fusion"):
                data = {**data, "team_fusion": run["team_fusion"],
                        "fusion_escalations": run.get("fusion_escalations", [])}
        self.services.bus.publish(type, run["project_id"], data, run_id=run["id"], task_id=task_id, agent=agent)

    def _set_status(self, run, status):
        run["status"] = status
        if status in TERMINAL:
            run["finished_at"] = now()
        self._emit(run, "run.status", {"status": status, "phase": run.get("phase"), "error": run.get("error", ""),
                                       "pause_reason": run.get("pause_reason")})
        self._save(run)
        if change := self._queue_changes.pop(run["project_id"], None):
            change.set()

    def execution_plan_revision(self, run: dict, *, plan: dict | None = None) -> str | None:
        plans = (plan,) if plan is not None else (task.get("execution_plan") for task in run.get("tasks", ()))
        if not any(step.get("evidence") for item in plans if item for step in item["steps"]):
            return None
        store, pid = self.services.storage, run["project_id"]
        if run["status"] != "completed":
            candidate = (godot_staging.staged_dir(store, pid, run["id"]) if run.get("godot_candidate") else
                         run_staging.staged_dir(store, pid, run["id"]) if run.get("staged_candidate") else None)
            if candidate is not None and candidate.is_dir():
                with store.use_game_dir(pid, candidate):
                    return store.game_revision(pid)
        return store.game_revision(pid)

    def _publish_execution_plan(self, run: dict, task: dict, plan: dict) -> None:
        if plan["version"] <= (task.get("execution_plan") or {}).get("version", 0):
            return
        # The run log can commit before its snapshot. Restore the projection without duplicating that event.
        published = any(event["type"] == "task.execution_plan" and event["task_id"] == task["id"]
                        and event["data"]["plan"]["version"] == plan["version"]
                        for event in self.services.bus.history(run["id"]))
        if not published:
            self._emit(run, "task.execution_plan", {"plan": plan, "project_revision": self.execution_plan_revision(run, plan=plan)},
                       task_id=task["id"], agent=task["role"])
        task["execution_plan"] = plan
        self._save(run)

    def _task_changed(self, run, task):
        if task["status"] in {"completed", "incomplete", "failed", "cancelled", "skipped"} and not task["finished_at"]:
            task["finished_at"] = now()
        reviews = task_review_results(run, task)
        if reviews:
            task["review_results"] = reviews
        else:
            task.pop("review_results", None)
        run["review_results"] = run_review_results(run)
        if task["status"] in {"completed", "incomplete", "failed", "cancelled", "skipped"}:
            refresh_failures(run)
        data = {k: task[k] for k in ("status", "result", "error", "artifacts", "termination_reason",
                                     "engine_checks", "qa", "experience", "playtests", "strategy_comparisons", "steps", "diagnostics",
                                     "changes", "failure_ids", "recovery_round", "peer_review_report",
                                     "review_results", "waiting_calls", "model_switches") if k in task}
        session = task_session_id(task)
        pending = run.get("pending_calls", [])
        if "waiting_calls" in task or any(p.get("scope") == "task" and p["session_id"] == session for p in pending):
            calls = task.get("waiting_calls", [])
            run["pending_calls"] = [p for p in pending if p.get("scope") != "task" or p["session_id"] != session] + calls
            data.update(waiting_calls=calls, pending_calls=run["pending_calls"])
        if run.get("cost_summary"):
            data["cost_summary"] = run["cost_summary"]
        if task.get("tuning_gate") and run.get("tuning_checks"):
            data["tuning_checks"] = run["tuning_checks"]
        if task.get("canvas_node_ids"):
            data["canvas_node_ids"] = task["canvas_node_ids"]
        self._emit(run, "task.status", data, task_id=task["id"], agent=task["role"])
        self._save(run)

    def _add_usage(self, run, usage, session_id, model_calls=()):
        team_usage.add_usage(self, run, usage, session_id, model_calls)

    def _budget(self, run):
        return team_usage.budget(self, run)

    def _save(self, run):
        try:
            snapshot = {**run, "events": self.services.bus.history(run["id"])}
            self.services.storage.save_run(json.loads(json.dumps(snapshot, ensure_ascii=False)))
            return True
        except KeyError:
            return False  # project deleted while running
