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
from pathlib import Path

from .. import godot_staging, run_staging
from ..events import now
from ..config import TeamFusionSettings
from ..acceptance import acceptance_error, contract_hash, evaluate_criteria, fallback_contract, missing_engine_checks, normalize_contract
from ..acceptance_checks import FILE_METHODS
from ..code_view import (extract_notes_from_text, load_project_map_notes, merge_project_map,
                         save_project_map_notes, scan_project_map, take_project_map_notes)
from ..llm import LLMError, cloud_run_id
from ..capabilities import BROWSER_ENGINES, SPECIALIST_SPECS, engineer_for
from ..quality import quality_snapshot
from ..iteration import STAGES, ValidationBrief, ensure_idle, resolve_feedback
from ..playtesting import scenario_key
from ..project_baselines import baseline_problems, current_result, replay_baseline
from ..project_rules import freeze_task_rules, task_context
from ..storage import FileConflictError, new_id, safe_join
from ..verification import (TOOLS as VERIFICATION_TOOLS, assert_revision, outdated_playtests,
                            playtest_checkpoint, repair_draft, stale_playtest_notice)
from ..pricing import price_snapshot, summarize_calls
from ..run_status import ACTIVE, EXECUTING, TERMINAL
from ..model_policy import CANVAS_MODEL_TIERS
from .adapters import CLI_RUNTIMES, get_runtime
from .task_worker import TaskSpec, TaskWorker
from . import goal_review
from .agent_delivery import GAMEPLAY_PROCEDURE, continues_game, game_contract, verify_agent_delivery
from ..engines.web import PRODUCTION_KIT, VENDOR_DIR
from ..game_production import TYPES as PRODUCTION_MEDIA, production_results
from .budget import RunBudgetPause, RunTokenBudget
from .computer_use import BLENDER_TOOLS, COMPUTER_TOOLS, connect_blender
from .capability_preflight import (check_capabilities, check_skill_recipients, declared_capabilities,
                                   require_capabilities, team_skill_ids)
from .harness import HarnessSnapshot, digest as harness_digest, runtime_fingerprint
from .evolution import (DEFAULT_PATIENCE, check_saturation_stop, format_fix_instructions,
                        prioritize_owner_issues, rank_tuple, record_agent_champion_checkpoint,
                        record_champion_checkpoint, restore_checkpoint_snapshot)
from .failures import ids_for_tasks, issue_identity, refresh as refresh_failures
from .rollout import JournalError, RecoveryRequired, RunLease, RunPaused, SessionJournal, TaskQuestion, merge_notes, rollout_dir
from .scheduler import TERMINAL as TASK_TERMINAL, check_graph, dependency_satisfied, execute, optional_skip, task_ancestors
from .routing import CAPACITY_FAILURES, in_session_escalation, needs_escalation, plan_route
from .workflows import (
    CAPABILITY_LABELS, default_plan, direct_plan, engine_plan, is_model_asset_request as _is_model_asset_request,
    is_presentation_request as _is_presentation_request, model_asset_plan as _model_asset_plan, needs_web_planning,
    requires_reference_model as _requires_reference_model, workflow_plan as _workflow_plan,
)
from .production_routes import blender_criterion, blender_model_task, route_task_error
from .creation_policy import (GenerationOptions, assignable_experts, constrain_plan, creator_role,
                              role_enabled, selected_roles, validate_runtime_limits, validate_runtime_mode)
from .tools import ToolContext, ToolFailure, registry
from .task_approval import TaskApprovalDenied, require_task_approval, start_task_revision
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .inbox import RunInbox, combine_steering_batch, steering_text
from ..steering_memory import SteeringMemoryScope
from .peer_review import REVIEW_TOOLS, open_findings as peer_findings, review_scope, schedule_reviews
from .handoff_review import review_handoff
from .review import run_review_results, task_review_results
from .plan_tasks import ensure_final_qa, ensure_playtest, ensure_polish, new_task, task_session_id, unique_id
from .prompts import PROGRESS_LIMIT, replan_brief, roster, system_prompt, task_brief

# 调用外部生成服务或 Blender 的工具耗时远超普通推理；下游数相同时这类任务先开工，与较短的任务重叠执行。
SLOW_TOOLS = {"generate_3d_model": 2, "rig_and_animate": 2, "render_sprites": 2, "build_parametric_model": 2,
              "generate_image": 1}
MAX_ATTACHMENTS = 10
TERMINAL_CACHE_LIMIT = 32
MAX_PLAN_REVISIONS = 3


class Team:
    # 任务记录与自动补齐的验收任务在 plan_tasks.py，提示词在 prompts.py；这里保留原方法名。
    _task = staticmethod(new_task)
    _unique_id = staticmethod(unique_id)
    _ensure_polish = staticmethod(ensure_polish)
    _ensure_playtest = staticmethod(ensure_playtest)
    _ensure_final_qa = staticmethod(ensure_final_qa)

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
              require_visual_review: bool = False) -> dict:
        if max_run_tokens is not None and (type(max_run_tokens) is not int or not 1 <= max_run_tokens <= 100_000_000):
            raise ValueError("运行 Token 总预算须为 1 至 100000000 的整数")
        if permission_mode not in {"ask", "auto", "full"}:
            raise ValueError("权限模式须为 ask、auto 或 full")
        if permission_mode == "full" and not full_access_confirmed:
            raise ValueError("启用完全访问前必须明确确认本机文件与命令执行风险")
        project = self.services.storage.get_project(pid)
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
            if run.get("agent_game_gate") and continues_game(prompt):
                previous = self.services.storage.run_index.latest_delivery(pid)
                if previous:
                    old = self.services.storage.find_run(previous["id"], include_events=False)
                    silent = old.get("game_production", {}).get("silent", silent)
                    prior_probe = old.get("game_production", {}).get("decision_probe")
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
            if route := select(self.services, project, run):
                run["remix_route"] = route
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
        run = self.get(rid)
        if run.get("purpose") == "verification":
            raise ValueError("验证的版本与清单已固定，请取消后重新验证，或另起修复任务。")
        items = run.setdefault("steering", [])
        if memory_scope not in {"auto", "run", "project"}:
            raise ValueError("补充要求的有效期无效。")
        refs = attachment_refs or []
        if len(refs) > MAX_ATTACHMENTS or any(ref["kind"] != "asset" for ref in refs):
            raise ValueError(f"每次最多可补充 {MAX_ATTACHMENTS} 张项目资产库中的图片。")
        asset_ids = list(dict.fromkeys(ref["ref"] for ref in refs))
        previous = next((item for item in items if item["id"] == request_id), None)
        if previous:
            if (previous["text"] != text or previous.get("visual_decision_input") != visual_decision
                    or [image["ref"] for image in previous.get("attachments", [])] != asset_ids
                    or previous.get("target_task_id") != target_task_id
                    or previous.get("memory_scope", "auto") != memory_scope):
                raise ValueError("该发送标识已用于其他指令，请重新发送。")
            return previous
        task = self.active.get(rid)
        if run.get("status") == "awaiting_approval":
            raise ValueError("计划正在等待确认，请在计划卡片中填写修改意见。")
        if not task or task.done() or run["status"] not in EXECUTING:
            raise ValueError("本次运行已停止或等待恢复，请恢复运行或发起新任务。")
        if (not text.strip() and not asset_ids) or len(text) > 4000:
            raise ValueError("请填写不超过 4000 字的补充要求或选择图片。")
        if target_task_id is not None:
            target = next((entry for entry in run["tasks"] if entry["id"] == target_task_id and not entry.get("superseded")), None)
            if not target or target["status"] not in {"pending", "running"}:
                raise ValueError("只能向本次运行中尚未完成的任务补充要求。")
        active_items = [item for item in items if item.get("status") != "withdrawn"]
        if len(active_items) >= 20 or sum(len(item["text"]) for item in active_items) + len(text) > 32000:
            raise ValueError("本次运行的补充要求已达上限，请等待结束后发起新任务。")
        item = dict(id=request_id, seq=len(items) + 1, text=text, memory_scope=memory_scope,
                    created_at=now(), status="queued", tasks=[])
        if asset_ids:
            item["attachments"] = self._steering_images(run["project_id"], asset_ids)
        if target_task_id:
            item["target_task_id"] = target_task_id
        if visual_decision is not None:
            from ..visual import VisualDecision
            decision = VisualDecision.model_validate(visual_decision).model_dump()
            evidence = next((entry for task in run["tasks"] for entry in
                [*(task.get("experience") or {}).get("evidence", []), *task.get("playtests", [])]
                if entry["id"] == decision["evidence_id"]), None)
            issue = next((issue for issue in (evidence or {}).get("visual_review", {}).get("issues", [])
                if isinstance(issue, dict) and issue.get("id") == decision["issue_id"]), None)
            if issue is None:
                raise ValueError("视觉问题不属于本次运行的已保存证据")
            frame = next((frame for frame in evidence.get("screenshots", []) if frame["file"] == issue.get("frame")), {})
            item["visual_decision_input"] = decision
            item["visual_decision"] = {**decision, "revision": evidence["revision"], "frame": issue.get("frame", ""),
                "frame_sha256": frame.get("sha256", ""), "criterion_id": issue.get("criterion_id", ""),
                "contract_hash": evidence.get("visual_review", {}).get("contract_hash", ""),
                "current_contract_hash": contract_hash(run["acceptance"]) if run.get("acceptance") else "",
                "reference_hashes": {ref["criterion_id"]: ref["sha256"] for ref in evidence.get("visual_review", {}).get("references", [])},
                "actor": "user", "effect": "replan_and_recheck"}
        items.append(item)
        try:
            self._save(run)  # Acknowledge only after the input is durably saved.
        except BaseException:
            items.pop()
            raise
        self._emit(run, "run.steering", {"items": items})
        self._inbox(run).notify()
        return item

    def _inbox(self, run):
        inbox = self._inboxes.get(run["id"])
        if inbox is None or inbox.run is not run:
            inbox = self._inboxes[run["id"]] = RunInbox(run)
        return inbox

    def update_steering(self, rid: str, sid: str, text: str, *, memory_scope: SteeringMemoryScope | None = None) -> dict:
        run = self.get(rid)
        task = self.active.get(rid)
        if not task or task.done() or run["status"] not in EXECUTING:
            raise ValueError("本次运行已停止或等待恢复，无法修改补充要求。")
        items = run.get("steering", [])
        item = next((entry for entry in items if entry["id"] == sid), None)
        if item is None:
            raise KeyError(sid)
        if item.get("status") != "queued" or item.get("received"):
            raise ValueError("该补充要求已被专家读取或安排，无法直接修改，请追加一条新要求。")
        if item.get("visual_decision"):
            raise ValueError("视觉决定保留原始问题与理由；请撤回后重新提交或追加新决定。")
        if not text.strip() or len(text) > 4000:
            raise ValueError("补充要求须为 1–4000 字。")
        if memory_scope is not None and memory_scope not in {"auto", "run", "project"}:
            raise ValueError("补充要求的有效期无效。")
        before = dict(item)
        item["text"] = text
        if memory_scope is not None:
            item["memory_scope"] = memory_scope
        item["updated_at"] = now()
        try:
            self._save(run)
        except BaseException:
            item.clear()
            item.update(before)
            raise
        self._emit(run, "run.steering", {"items": items})
        return item

    def withdraw_steering(self, rid: str, sid: str) -> dict:
        run = self.get(rid)
        task = self.active.get(rid)
        if not task or task.done() or run["status"] not in EXECUTING:
            raise ValueError("本次运行已停止或等待恢复，无法撤回补充要求。")
        items = run.get("steering", [])
        item = next((entry for entry in items if entry["id"] == sid), None)
        if item is None:
            raise KeyError(sid)
        if item.get("status") != "queued" or item.get("received"):
            raise ValueError("该补充要求已被专家读取或安排，无法撤回。")
        old_status = item["status"]
        item["status"] = "withdrawn"
        item["updated_at"] = now()
        try:
            self._save(run)
        except BaseException:
            item["status"] = old_status
            item.pop("updated_at", None)
            raise
        self._emit(run, "run.steering", {"items": items})
        return item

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

    @staticmethod
    def _require_stream_checkpoint(run, journals, pending, budget, request_id):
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
            pending = [item for journal in journals for item in journal.pending(registry)]
            if stream_request_id is not None:
                self._require_stream_checkpoint(run, journals, pending, budget, stream_request_id)
            receipts_restored = self._inbox(run).restore_receipts(journals)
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
            if granted:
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
            pending = [item for journal in journals for item in journal.pending(registry)]
            run["pending_calls"] = pending
            if receipts_restored:
                self._save(run)
            run.pop("recovery_error", None)
            for journal in journals:
                for event in journal.events:
                    merge_notes(run.setdefault("notes", []), event["data"].get("state", {}).get("team_notes", []))
                    for key in ("skill_loads", "skill_reference_reads", "knowledge_reads", "canvas_reads", "game_wiki_searches"):
                        if loads := event["data"].get("state", {}).get(key):
                            merge_notes(run.setdefault(key, []), loads)
            # Rebuild parked tasks from their journals, including a crash between journaling and the task snapshot.
            by_session = {task_session_id(task): task for task in run["tasks"] if task["status"] not in TASK_TERMINAL}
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
                local_only = len(pending) == sum(map(len, questions.values()))
                by_id = {task["id"]: task for task in run["tasks"]}
                can_advance = any(task["status"] == "pending" and (
                    all(dependency_satisfied(by_id[dep]) for dep in task["depends_on"]) or
                    any(by_id[dep]["status"] in TASK_TERMINAL and not dependency_satisfied(by_id[dep])
                        for dep in task["depends_on"])) for task in run["tasks"])
                if not local_only or not can_advance:
                    run["error"] = ("等待用户回答任务问题。" if local_only else "中断时有工具执行结果未确认，请核对后继续。")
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
        waiting = {task_session_id(task): task for task in run["tasks"]
                   if task["status"] == "waiting_for_user"}
        root = rollout_dir(self.services.storage, run["project_id"], run["id"])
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
                    session_id=session_id, role=task["role"]), redact=self.services.redact)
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
            self._task_changed(run, task)
        self._task_wakeups[run["id"]].set()
        return run

    def _journals(self, run):
        root = rollout_dir(self.services.storage, run["project_id"], run["id"])
        journals = [SessionJournal.existing(path, redact=self.services.redact) for path in sorted(root.glob("*.jsonl"))]
        for journal in journals:
            if journal.identity["project_id"] != run["project_id"] or journal.identity["run_id"] != run["id"]:
                raise JournalError("执行日志不属于当前运行。")
            if not journal.latest("checkpoint"):
                raise JournalError("执行日志缺少检查点，不能从头重放。")
        return journals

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
            stage_godot = project["engine"] == "godot" and run.get("purpose") != "verification"
            stage_generic = (not stage_godot and run.get("purpose") != "verification"
                             and bool((run.get("runtime_settings") or {}).get("staged_run_workspace")))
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
                candidate = await asyncio.to_thread(run_staging.begin, store, pid, run["id"])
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
                run["pending_calls"] = [p for j in self._journals(run) for p in j.pending(registry)]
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
                    run["delivery_revision"] = self.services.storage.game_revision(pid)
                    if run.get("verification"):
                        if (run["delivery_revision"] != run["verification"]["expected_revision"]
                                and not run["verification"].get("stale")):
                            run["verification"]["stale"] = True
                            run["error"] = "验证期间工程或模型来源已变化，请重新验证。"
                            self._set_status(run, "incomplete")
                        if run["status"] != "completed":
                            run["repair_draft"] = repair_draft(run)
                    self._record_version(run)
                    try:
                        if self.services.settings.get("memory.enabled", True):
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
            self.services.bus.publish("project.version", run["project_id"], self.services.storage.history.public(version))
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
        if not run.get("computer_use") and not run.get("slot_repair") and not (run.get("remix_route") or {}).get("installed"):
            self.services.ensure_scaffold(pid)
        project = self.services.storage.get_project(pid)
        if run["phase"] == "plan":
            if policy := run.get("game_production"):
                store = self.services.storage
                with store._lock:
                    existing = set(store.list_game_files(pid))
                    missing = [("vendor/" + name, (VENDOR_DIR / name).read_bytes(), None) for name in PRODUCTION_KIT
                               if "vendor/" + name not in existing]
                    if missing:
                        store.write_game_files(pid, missing)
                unavailable = [kind for kind, enabled in policy["capabilities"].items()
                               if not enabled and (kind == "image" or not policy["silent"])]
                if unavailable and "capability_notice" not in policy:
                    names = {"image": "图片生成", "music": "音乐生成", "sfx": "音效生成"}
                    message = ("本轮未启用" + "、".join(names[kind] for kind in unavailable)
                               + "。优先使用本地素材与 WebAudio，实际降级会记录在工程清单。生成服务可在设置中配置。")
                    policy["capability_notice"] = message
                    self._emit(run, "log", {"level": "info", "message": message})
            if canvas_plan := run.get("canvas_plan"):
                if run.get("team_fusion"):
                    canvas_plan = await self._lead_fixed_plan(run, project, canvas_plan)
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
                    plan = await self._lead_fixed_plan(run, project, plan)
                if run.get("review_plan"):
                    run.update(proposal=dict(plan=plan, round=1, history=[]), phase="review")
                    self._save(run)
                else:
                    self._adopt_plan(run, project, plan)
        if run["phase"] == "review":
            if pause := self._pausing.get(run["id"]):
                raise pause
            self._adopt_plan(run, project, await self._review_plan(run, project))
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
                    await self._apply_steering(run, project)
                    continue
                run["phase"] = "summary"
                self._emit(run, "run.phase", {"phase": "summary"})
                self._save(run)
            _, run["error"] = self._delivery_state(run)
            run["summary"] = await self._summarize(run, project)
            # Even input arriving during the final answer must become actual work.
            if self._pending_steering(run):
                await self._apply_steering(run, project)
                continue
            status, run["error"] = self._delivery_state(run)
            if status == "completed" and project["engine"] == "godot":
                run["error"] = await self._publish_godot(run)
                if self._pending_steering(run):
                    await self._apply_steering(run, project)
                    continue
                if run["error"]:
                    status = "incomplete"
            elif status == "completed" and run.get("staged_candidate"):
                run["error"] = await self._publish_staged_run(run)
                if self._pending_steering(run):
                    await self._apply_steering(run, project)
                    continue
                if run["error"]:
                    status = "incomplete"
            if status != "completed":
                label = "失败" if status == "failed" else "未完成"
                run["summary"] = f"本次运行{label}：{run['error']}\n\n{run['summary']}"
            self._set_status(run, status)
            break

    async def _publish_godot(self, run):
        if run.get("slot_repair"):
            from ..godot_slots import publish_repair
            return await publish_repair(self.services, run, self._pending_steering)
        store, pid, rid = self.services.storage, run["project_id"], run["id"]
        if not await asyncio.to_thread(godot_staging.changed, store, pid, rid):
            return ""
        revision = await asyncio.to_thread(godot_staging.revision, store, pid, rid)
        current = store.game_revision(pid)
        checks = [task.get("engine_checks", {}).get("validate", {}) for task in self._active_tasks(run)]
        check = next((item for item in reversed(checks) if item.get("ok") and item.get("revision") == current
                      and item.get("details", {}).get("godot_playable")), None)
        if check is None:
            check = await self._validate_godot_publication(run)
            if not check["ok"]:
                return "Godot 候选工程未通过试玩，保留上一版：" + check["log"][-5000:]
            # The first import can create tracked UID sidecars. Only publish a revision
            # that remained stable through a complete second check.
            if revision != await asyncio.to_thread(godot_staging.revision, store, pid, rid):
                revision = await asyncio.to_thread(godot_staging.revision, store, pid, rid)
                check = await self._validate_godot_publication(run)
                if not check["ok"]:
                    return "Godot 候选工程未通过试玩，保留上一版：" + check["log"][-5000:]
        if self._pending_steering(run):
            return "试玩期间收到新的制作要求"
        files = godot_staging.publish(store, pid, rid, expected_revision=revision)
        run["godot_publication"] = dict(revision=revision, files=files, verification=check.get("details", {}))
        self._emit(run, "log", {"level": "info", "message": f"Godot 试玩通过，已同步 {len(files)} 个文件。"})
        return ""

    async def _publish_staged_run(self, run):
        store, pid, rid = self.services.storage, run["project_id"], run["id"]
        if not await asyncio.to_thread(run_staging.changed, store, pid, rid):
            return ""
        revision = await asyncio.to_thread(run_staging.revision, store, pid, rid)
        if self._pending_steering(run):
            return "发布前收到新的制作要求"
        files = run_staging.publish(store, pid, rid, expected_revision=revision)
        run["staged_publication"] = dict(revision=revision, files=files)
        self._emit(run, "log", {"level": "info", "message": f"验收通过，已原子同步 {len(files)} 个文件到正式工程目录。"})
        return ""

    async def _validate_godot_publication(self, run):
        from .permissions import audit, evaluate
        store, pid, rid = self.services.storage, run["project_id"], run["id"]
        ctx = self._ctx(run, None, "godot_engineer", session_id="godot:publication")
        key = "validate"
        name = "engine_validate"
        journal = SessionJournal(rollout_dir(store, pid, rid), dict(project_id=pid, run_id=rid,
            session_id=ctx.session_id, role=ctx.role), redact=self.services.redact)
        if not journal.latest("checkpoint"):
            journal.append("checkpoint", dict(kind="godot_publication", messages=[]))
        ctx.active_call_key = key
        ctx.record_permission = lambda record: journal.append("permission.decided", record)
        record = journal.tool_record(key)
        if record and record["type"] == "tool.resolved":
            if record["data"]["decision"] == "skip":
                raise TaskApprovalDenied("用户跳过了 Godot 候选工程试玩，上一版继续可用。")
            ctx.approval_target = record["data"].get("approval_target")

        def before_execute():
            decision = evaluate(ctx, name, {})
            permission = audit(ctx, name, {}, decision)
            if decision.action == "allow":
                return
            if decision.action == "deny":
                raise TaskApprovalDenied(decision.reason)
            call = dict(id=key, name=name, arguments="{}")
            journal.append("tool.approval_required", dict(key=key, call=call, approval_target=decision.target,
                message=decision.reason, permission=permission))
            raise RecoveryRequired(decision.reason)

        result = await self.services.build(pid, "validate", before_execute=before_execute)
        self._emit(run, "build.completed", {"action": "validate", "ok": result["ok"]})
        return result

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

    async def _apply_steering(self, run, project):
        self._escalate_route(run, "用户追加了要求，重新评估范围并安排后续任务")
        pending = self._pending_steering(run)
        revision = pending[-1]["seq"]
        active = self._active_tasks(run)
        done = [t["id"] for t in active if t["status"] == "completed"]
        merged_pending = combine_steering_batch(pending)
        instructions = ("请在已有成果上落实用户补充要求，先检查当前文件和完成记录；"
                        "已经满足的部分只需核对，不要重复制作。保留原始目标，冲突以最新要求为准。\n" +
                        "\n".join((f"[{item['combined_seqs'][0]}..{item['combined_seqs'][-1]}] "
                                   if item.get("combined_seqs") and len(item["combined_seqs"]) > 1
                                   else f"[{item['seq']}] ") +
                                  (f"[仅针对任务 {item['target_task_id']}] " if item.get("target_task_id") else "") +
                                  steering_text(item) for item in merged_pending))
        plan = None
        if run["mode"] == "team":
            self._set_status(run, "planning")
            role = self._roles(run)["producer"]
            ctx = self._ctx(run, None, role.id, session_id=f"steer:{revision}")
            ctx.state["recovery"] = {"done": done, "taken": [t["id"] for t in run["tasks"]]}
            focus = "\n".join(steering_text(item) for item in pending)
            agent = self._producer_agent(run, project, role, ctx, focus=focus)
            brief = (f"原始需求：{run['prompt']}\n{instructions}\n"
                     "请调用 submit_plan，为补充要求和仍未完成的工作新增任务，使用新的 id。"
                     "已经完成的任务保持记录，只有需要修改时才安排增量工作；完成后必须重新验收。\n"
                     f"可依赖的已完成任务：{', '.join(done) or '无'}\n任务现状：\n" +
                     "\n".join(f"- {t['id']} ({t['role']}) [{t['status']}] {t['title']}: "
                               f"{(t['result'] or t['error'])[:PROGRESS_LIMIT]}" for t in active))
            result = await agent.run(brief)
            self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
            plan = ctx.state.get("plan")
            if not plan and run.get("runtime") in CLI_RUNTIMES:
                raise LLMError(result.text or "制作人未提交补充计划", code=result.termination_reason)
        if plan:
            if run.get("acceptance_version") and plan.get("acceptance"):
                self._set_acceptance(run, plan["acceptance"], steering_revision=revision)
            tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        else:
            if run.get("agent_game_gate"):
                contract = dict(run["acceptance"])
                contract["goal"] = f"{run['prompt'][:950]}\n补充要求（{revision}）：{instructions[:1000]}"
                self._set_acceptance(run, contract, steering_revision=revision)
            elif run.get("acceptance_version"):
                # No revised plan means the new request has not been given verifiable
                # acceptance. Preserve it explicitly rather than pass the old contract.
                contract = json.loads(json.dumps(run["acceptance"]))
                contract["criteria"].append(dict(id=f"steering_{revision}", description="补充要求尚未形成验收清单",
                    method="human_review", procedure=instructions[:1000], required=True, regression=False))
                self._set_acceptance(run, contract, steering_revision=revision)
            owner = ("agent" if run["mode"] == "agent" else run["role"] if run["mode"] == "expert"
                     else self._selected_maker(run, project))
            tasks = [self._task(self._unique_id(run["tasks"], f"steer{revision}"), owner, "落实补充要求",
                                instructions + "\n同时检查并完成原任务尚未完成的部分。")]
            if run.get("production_route") == "blender" and owner == "modeler":
                tasks[0]["requires_capabilities"] = ["blender"]
        for task in active:
            if task["status"] != "completed":
                task["superseded"] = True
        if run["mode"] == "team":
            self._ensure_selected_checks(run, tasks, run["tasks"])
        run["tasks"].extend(tasks)
        check_graph(run["tasks"])
        for item in pending:
            item.update(status="scheduled", tasks=[t["id"] for t in tasks])
        run.update(phase="tasks", summary="", error="")
        self._set_status(run, "running")  # Tasks and queue cursor are one durable snapshot.
        self._emit(run, "run.steering", {"items": run["steering"]})
        self._emit(run, "plan.created", {"summary": "已安排用户补充要求", "tasks": run["tasks"]})

    def _set_acceptance(self, run, contract, *, steering_revision=0):
        from ..visual import bind_visual_targets
        contract = normalize_contract(contract, self.services.storage.get_project(run["project_id"])["engine"])
        contract = bind_visual_targets(self.services.storage, run["project_id"], contract)
        if run.get("acceptance") and contract_hash(run["acceptance"]) == contract_hash(contract):
            return
        if previous := run.get("acceptance"):
            run.setdefault("acceptance_history", []).append(dict(contract=previous, steering_revision=steering_revision))
        run["acceptance"] = contract
        if not run.get("agent_game_gate") and self.services.storage.get_project(run["project_id"])["engine"] in BROWSER_ENGINES:
            if contract.get("web_coverage") and role_enabled(run, "playtester"):
                run["playtest_version"] = 1
            else:
                run.pop("playtest_version", None)
                run.pop("final_playtest_id", None)
        self._save(run)
        self._emit(run, "acceptance.updated", {"acceptance": contract, "acceptance_history": run.get("acceptance_history", [])})

    def _missing_artifacts(self, run: dict, task: dict) -> list[str]:
        root = self.services.storage.game_dir(run["project_id"])
        return [path for path in task.get("required_artifacts", []) if not safe_join(root, path).is_file()]

    @staticmethod
    def _active_tasks(run: dict) -> list[dict]:
        """Exclude superseded work and recorded optional capability skips from delivery gates."""
        return [t for t in run["tasks"] if not t.get("superseded") and not optional_skip(t)]

    def _delivery_state(self, run: dict) -> tuple[str, str]:
        active = self._active_tasks(run)
        unfinished = [t for t in active if t["status"] != "completed"]
        if unfinished:
            reason = active[-1].get("termination_reason") or ""
            if run.get("agent_game_gate") and (reason == "route_delivery" or reason.startswith("goal_")):
                # Keep the failed route and production rows available in the delivery view.
                verify_agent_delivery(self.services.storage, run, active)
            status = "failed" if any(t["status"] == "failed" for t in unfinished) else "incomplete"
            return status, "任务未全部成功：" + "；".join(f"{t['title']}（{t['error'] or t['status']}）" for t in unfinished)
        for task in active:
            missing = self._missing_artifacts(run, task)
            if missing:
                return "incomplete", "缺少必要产出：" + ", ".join(missing)
        if run.get("project_baselines") and (problems := baseline_problems(run, self.services.storage.game_revision(run["project_id"]))):
            return "incomplete", "项目回归基线未通过：" + "；".join(problems)
        if findings := peer_findings(run, self.services.storage):
            return "incomplete", "交叉复核尚有未闭环问题：" + "；".join(item["detail"] for item in findings)
        if run.get("production_route") == "blender" and run.get("blender_required"):
            if not any(t["status"] == "completed" and t.get("blender_artifacts") for t in run["tasks"]):
                return "incomplete", "所选 Blender 路线缺少成功的实际建模或导出记录"
        if run.get("agent_game_gate"):
            return verify_agent_delivery(self.services.storage, run, active)
        experiences = [t for t in active if t["role"] == "playtester"]
        if run.get("playtest_version"):
            experiences = [t for t in experiences if t["id"] == run.get("final_playtest_id")]
            if not experiences:
                return "incomplete", "缺少最终游戏体验验收"
        elif run["mode"] == "team":
            experiences = []
        for task in experiences:
            verdict = task.get("experience")
            if not verdict or not verdict.get("passed"):
                return "incomplete", "游戏体验未通过：" + (verdict.get("summary", "") if verdict else "未提交体验报告")
            if verdict.get("revision") != self.services.storage.game_revision(run["project_id"]):
                return "incomplete", "游戏体验证据不对应当前工程版本，请重新试玩"
            if run.get("acceptance") and verdict.get("contract_hash") != contract_hash(run["acceptance"]):
                return "incomplete", "游戏体验证据不对应当前验收清单"
            from ..tools.playtest import get_evidence
            try:
                context = ToolContext(self.services, run["project_id"], role="playtester")
                context.state["playtests"] = {entry["id"]: entry for entry in verdict.get("evidence", [])}
                for identity in context.state["playtests"]:
                    get_evidence(context, identity)
            except (ValueError, OSError, ToolFailure) as error:
                return "incomplete", "视觉交付证据失效：" + str(error)
        qa_tasks = [t for t in active if t["role"] == "qa"]
        if run["mode"] == "team" and role_enabled(run, "qa"):
            qa_tasks = [t for t in qa_tasks if t["id"] == run.get("final_qa_id")]
            if not qa_tasks:
                return "incomplete", "缺少最终 QA 验收"
        if not qa_tasks and (contract := run.get("acceptance")):
            required = {item["id"] for item in contract["criteria"] if item["required"]
                        and (item["method"] in FILE_METHODS or item.get("expect"))}
            if required:
                context = ToolContext(self.services, run["project_id"], role="qa", run_id=run["id"])
                context.state.update(acceptance=contract, acceptance_playtests=[entry for task in experiences
                                     for entry in task["experience"].get("evidence", [])])
                try:
                    rows = evaluate_criteria(context, [])
                except ToolFailure as error:
                    return "incomplete", str(error)
                if missing := [row["detail"] for row in rows if row["id"] in required and row["status"] != "passed"]:
                    return "incomplete", "必需验收项未通过：" + "；".join(missing)
        for task in qa_tasks:
            verdict = task.get("qa")
            if not verdict or not verdict.get("passed"):
                return "incomplete", "QA 验收未通过：" + (verdict.get("summary", "") if verdict else "未提交测试报告")
            revision = self.services.storage.game_revision(run["project_id"])
            checks = verdict.get("checks", {})
            if missing_engine_checks(self.services.storage, run["project_id"], run.get("acceptance"), checks, revision):
                return "incomplete", "QA 缺少当前工程版本的校验或运行通过记录，请重新验收"
            if error := acceptance_error(run.get("acceptance"), verdict, revision):
                return "incomplete", error
        if run.get("game_production") and (run.get("acceptance") or {}).get("scope") == "game":
            from ..tools.playtest import verify_playtest_files
            store = self.services.storage
            revision = store.game_revision(run["project_id"])
            checksum = contract_hash(run["acceptance"])
            evidence = {e["id"]: e for task in active for e in task.get("playtests", []) if e.get("revision") == revision
                        and e.get("run_id") == run["id"] and e.get("contract_hash") == checksum}
            try:
                reports = [verify_playtest_files(store, run["project_id"], entry) for entry in evidence.values()]
            except (KeyError, OSError, TypeError, ValueError) as error:
                return "incomplete", "成品验收证据失效：" + str(error)
            quality = production_results(store.game_dir(run["project_id"]), run["game_production"], reports, revision)
            run["quality_results"] = quality
            if qa_tasks:
                verdict = qa_tasks[-1]["qa"]
                verdict["acceptance_results"] = [r for r in verdict.get("acceptance_results", [])
                                                 if not r["id"].startswith("production_")] + quality
            if missing := [row["detail"] for row in quality if row["status"] != "passed"]:
                return "incomplete", "；".join(missing)
        return "completed", ""

    def _producer_agent(self, run, project, role, ctx, *, focus="", purpose="task"):
        return self._task_worker.create_agent(role, ctx, system=self._system(role, project, run, planning_focus=focus, ctx=ctx),
            max_steps=8, stop_tools=frozenset({"submit_plan"}), model_purpose=purpose,
            **self._session_options(run, ctx))

    async def _plan(self, run: dict, project: dict, *, feedback: str = "", round_no: int = 1,
                    previous: dict | None = None, complex_retry: bool = False) -> dict:
        role = self._roles(run)["producer"]
        automatic = run.get("requested_mode") == "auto"
        context = run.get("context", {})
        requested = set(context["requested_skill_ids"]) if "requested_skill_ids" in context else (
            set(run.get("skill_ids") or ()) - set(context.get("team", {}).get("skill_ids", ())))
        methods = [skill for skill in context.get("skills", []) if skill["id"] in requested]
        needs_skill_planning = bool(context.get("capability_checks")) or any(
            skill["roles"] and engineer_for(project["engine"]) not in skill["roles"] for skill in methods)
        complex_retry = complex_retry or bool(run.get("routing", {}).get("escalated"))
        if not previous and run.get("workflow") == "direct":
            self._set_route(run, "team" if run.get("production_route") == "blender" else "focused",
                            "快速直出：沿所选技术路线制作，保留实际交互与最终验收")
            return direct_plan(project, run["prompt"], presentation=_is_presentation_request(run["prompt"]),
                               production_route=run.get("production_route", "auto"))
        if not previous and run.get("workflow") == "custom":
            plan = _workflow_plan(project, run["prompt"], run.get("workflow_steps", []), run.get("production_route", "auto"))
            self._set_route(run, "focused", "用户明确选择了制作流程")
            return plan
        if not previous and run.get("production_route") == "engine" and run.get("workflow") == "default":
            self._set_route(run, "focused", "在当前项目引擎内制作，生成能力按用户选择启用")
            return engine_plan(project, run["prompt"])
        plan_complex_web = (automatic and project["engine"] == "web" and run.get("workflow") == "auto"
                            and not run.get("character_stage") and needs_web_planning(run["prompt"])
                            and not _is_presentation_request(run["prompt"]))
        if not previous and not needs_skill_planning and not plan_complex_web and run.get("production_route") in {"html", "blender"}:
            route = run["production_route"]
            presentation = _is_presentation_request(run["prompt"])
            if project["engine"] == "web" and (run.get("workflow") != "default" or presentation):
                self._set_route(run, "focused" if route == "html" else "team", "按用户锁定的制作方式执行")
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
            self._set_route(run, "team", "按所选制作方式安排标准步骤")
            return plan
        if not previous and run.get("workflow") == "default":
            plan = default_plan(project, run["prompt"], production=run.get("game_production"))
            if "acceptance" not in plan:
                plan["acceptance"] = {"goal": run["prompt"][:2000], "scope": "game",
                                       "criteria": [{"id": "build_validate", "description": "工程校验成功",
                                                     "method": "engine_validate", "procedure": "运行工程校验并确认无错误。"},
                                                    {"id": "build_run", "description": "工程可运行",
                                                     "method": "engine_run", "procedure": "运行工程并确认启动成功。"}]}
            self._set_route(run, "team", "使用默认制作流程")
            return plan
        # Asset-only requests must not depend on a language model recognizing the
        # difference between a viewer and a full game template.
        if (not previous and not needs_skill_planning and not run.get("team_id") and project["engine"] == "web"
                and _is_presentation_request(run["prompt"]) and not _requires_reference_model(run["prompt"])):
            self._set_route(run, "focused", "纯展示需求直接制作网页，可复用模型或采用程序化建模")
            return direct_plan(project, run["prompt"], presentation=True)
        if (automatic and not previous and not needs_skill_planning and _is_model_asset_request(run["prompt"])
                and run.get("production_route") != "engine"):
            plan = _model_asset_plan(project, run["prompt"])
            self._set_route(run, "team", "明确的角色资产/HTML 展示请求，使用窄范围资产流程")
            return plan
        # 实验开关：自动安排的 Web 需求由网页工程师直接制作，省去制作人规划和文档交接，试玩与 QA 照常执行。
        # 指定专家团、角色阶段和要求真实模型的需求仍交给制作人规划；未完成时按原规则升级并重新规划。
        if (automatic and not previous and not needs_skill_planning and not plan_complex_web
                and project["engine"] == "web" and not run.get("team_id")
                and not run.get("character_stage") and not _requires_reference_model(run["prompt"])
                and (run.get("runtime_settings") or {}).get("auto_direct_web")):
            self._set_route(run, "focused", "自动安排：Web 需求由网页工程师直接制作，保留实际试玩与最终验收")
            return direct_plan(project, run["prompt"], presentation=False,
                               modifying=bool(self.services.storage.list_game_files(project["id"])))
        # Every revision is a new session, so restart recovery never replays an older plan.
        session_id = "plan" if round_no == 1 else f"plan:r{round_no}"
        ctx = self._ctx(run, None, role.id, session_id=session_id + (":complex" if complex_retry else ""))
        ctx.state["plan_review"] = bool(run.get("review_plan"))
        if methods:
            ctx.state["requested_skill_ids"] = requested
        agent = self._producer_agent(run, project, role, ctx, focus=feedback,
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
            brief += ("\n\n本次计划会先交给用户确认再执行。若存在会显著改变方案的关键取舍（如核心玩法、美术风格、操作方式），"
                      "可在 questions 中提出最多 3 个选择题，每题 2–4 个选项并标出 recommended，计划按推荐项制定；"
                      "没有真正需要用户决定的取舍时不要提问。")
        if previous:
            brief += (f"\n\n这是第 {round_no} 版计划。上一版概述：{previous['summary']}\n"
                      f"上一版任务：{'；'.join(t['title'] for t in previous['tasks'])}\n"
                      f"{feedback}\n请据此修订后重新调用 submit_plan，未被提及的部分尽量保持不变。")
        result = await agent.run(brief)
        self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
        plan = ctx.state.get("plan")
        if not plan and run.get("runtime") in CLI_RUNTIMES:
            raise LLMError(result.text or "制作人未提交有效的任务与验收清单", code=result.termination_reason)
        if not plan and (automatic or run.get("team_fusion")):
            primary = self.services.model_name(role.id, "routing") or self.services.settings.get("llm.model")
            stronger = self.services.settings.get("llm.task_models.complex", "").strip()
            if (not run.get("team_fusion") and not complex_retry
                    and result.termination_reason in CAPACITY_FAILURES and stronger and stronger != primary):
                self._set_route(run, "team", "初始规划未提交有效计划，使用复杂制作模型重试一次", escalated=True)
                return await self._plan(run, project, feedback=feedback, round_no=round_no,
                                        previous=previous, complex_retry=True)
            # An unavailable router or an invalid contract is not permission to start
            # a guessed production plan. Credentials/quota/policy failures never switch models.
            raise LLMError(result.text or "自动规划未提交有效的任务与验收清单", code=result.termination_reason)
        if not plan and needs_skill_planning:
            raise LLMError(result.text or "制作人未能为所选技能或能力提交有效计划", code=result.termination_reason)
        if not plan:
            self._emit(run, "log", {"level": "warning", "message": "制作人未提交计划，使用默认流程"})
            plan = (await self._plan(run, project) if run.get("production_route") in {"html", "blender"}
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
            self._set_route(run, strategy, reason)
        return plan

    async def _lead_fixed_plan(self, run, project, template):
        """Let the leader refine fixed steps without discarding user constraints or canvas metadata."""
        scope = run
        if profile := run.get("context", {}).get("team"):
            scope = {**run, "expert_roles": [member["role"] for member in profile["members"]]}
        template = constrain_plan(template, scope, self._roles(run), project["engine"])
        role = self._roles(run)["producer"]
        ctx = self._ctx(run, None, role.id, session_id="plan:lead")
        ctx.state["plan_review"] = bool(run.get("review_plan"))
        agent = self._producer_agent(run, project, role, ctx)
        result = await agent.run(
            "本次使用专家团混合模式，你是领导模型。先读取工程和必要源码，再为下列固定流程补充清晰的执行说明、"
            "接口约定、文件归属与自测要求，调用 submit_plan。保留全部任务 id、role 和 depends_on，"
            "不得新增或删除步骤，不放宽原有验收标准、制作方式与生成权限。原任务约束仍然有效。"
            "验收清单非空时原样提交；缺少清单时建立具体可验证的清单。\n"
            f"用户需求：{run['prompt']}\n固定流程：" + json.dumps(template, ensure_ascii=False))
        self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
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

    def _selected_maker(self, run, project):
        roles = selected_roles(run)
        engineer = engineer_for(project["engine"])
        if roles is None or engineer in roles:
            return engineer
        return next((identity for identity in run["expert_roles"] if "write_file" in self._roles(run)[identity].tools),
                    run["expert_roles"][0])

    def _ensure_selected_checks(self, run, tasks, taken=(), *, polish_engine=None):
        """Keep automatic reviewers inside the explicitly selected team."""
        qa = role_enabled(run, "qa")
        if qa:
            run["final_qa_id"] = self._ensure_final_qa(tasks, taken)
        elif run.get("playtest_version"):
            dependencies = {identity for task in tasks for identity in task["depends_on"]}
            placeholder = self._task(self._unique_id([*taken, *tasks], "review_end"), "qa", "", "",
                                     [task["id"] for task in tasks if task["id"] not in dependencies])
            tasks.append(placeholder)
            run["final_qa_id"] = placeholder["id"]
        else:
            return
        if polish_engine and role_enabled(run, polish_engineer := engineer_for(polish_engine)):
            self._ensure_polish(run, tasks, polish_engineer, polish_engine)
        self._ensure_playtest(run, tasks, taken)
        if not qa:
            tasks.remove(placeholder)
            run.pop("final_qa_id", None)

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
        plan = constrain_plan(plan, run, self._roles(run), project["engine"])
        validate_runtime_limits(run.get("runtime", "native"), run.get("permission_mode", "auto"),
                                (run.get("runtime_settings") or {}).get("max_run_tokens"),
                                stage_limited=any(task.get("max_stage_tokens") for task in plan["tasks"]))
        run["plan_summary"] = plan["summary"]
        if run.get("acceptance_version"):
            self._set_acceptance(run, plan.get("acceptance") or fallback_contract(run["prompt"], project["engine"]))
        tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        if run.get("production_route") == "blender" and any(t["role"] == "modeler" for t in tasks):
            run["blender_required"] = True
        check_graph(tasks)
        self._ensure_selected_checks(run, tasks, polish_engine=project["engine"])
        run.update(tasks=tasks, phase="tasks")
        run.pop("proposal", None)
        self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": tasks})

    async def _review_plan(self, run: dict, project: dict) -> dict:
        """Wait for the user's decision; each revision replans in a fresh producer session."""
        while True:
            proposal = run["proposal"]
            decision = proposal.get("pending")  # A revision saved before a restart but not yet replanned.
            if decision is None:
                decision = await self._await_decision(run)
                if decision["action"] == "approve":
                    return proposal["plan"]
                proposal["pending"] = decision
                self._save(run)
            self._set_status(run, "planning")
            plan = await self._plan(run, project, feedback=decision["feedback"],
                                    round_no=proposal["round"] + 1, previous=proposal["plan"])
            proposal["history"].append(dict(round=proposal["round"], feedback=decision["feedback"],
                                            summary=proposal["plan"]["summary"]))
            proposal.update(plan=plan, round=proposal["round"] + 1)
            proposal.pop("pending", None)
            self._save(run)

    async def _await_decision(self, run: dict) -> dict:
        future = asyncio.get_running_loop().create_future()
        self._decisions[run["id"]] = future
        try:
            self._set_status(run, "awaiting_approval")
            self._emit(run, "plan.proposed", self.proposal_view(run))
            return await future
        finally:
            self._decisions.pop(run["id"], None)

    @staticmethod
    def proposal_view(run: dict) -> dict | None:
        proposal = run.get("proposal")
        if not proposal:
            return None
        plan = proposal["plan"]
        return dict(round=proposal["round"], max_rounds=MAX_PLAN_REVISIONS + 1, summary=plan["summary"],
                    tasks=plan["tasks"], acceptance=plan.get("acceptance"), questions=plan.get("questions") or [],
                    history=proposal["history"])

    def decide_plan(self, rid: str, action: str, feedback: str = "", answers: dict[str, int] | None = None) -> dict:
        run = self.get(rid)
        future = self._decisions.get(rid)
        if run.get("status") != "awaiting_approval" or future is None or future.done():
            raise ValueError("当前没有等待确认的计划，请刷新运行详情。")
        proposal = run["proposal"]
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
        self._emit(run, "plan.decided", {"action": action, "feedback": decision["feedback"], "round": proposal["round"]})
        future.set_result(decision)
        return decision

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
        if run.get("mode") != "agent" and run.get("purpose") != "verification" and schedule_reviews(self, run):
            check_graph(run["tasks"])
            self._emit(run, "plan.created", {"summary": "已安排针对性专家交叉复核", "tasks": run["tasks"]})
            self._save(run)
        limit = int(self.services.settings.get("concurrency.tasks", 2))
        wakeup = self._task_wakeups.setdefault(run["id"], asyncio.Event())
        store, pid = self.services.storage, run["project_id"]
        claims = {t["id"]: [store.game_file_key(pid, path) for path in t["owned_files"]]
                  for t in run["tasks"] if t.get("owned_files") and not t.get("superseded")}
        if claims:
            check_graph(run["tasks"])
            upstream = task_ancestors(run["tasks"])
            # A pause resumes the same plan. Recovery and scheduled steering start later plans.
            plan_round = {t["id"]: t.get("recovery_round", "initial") for t in run["tasks"]}
            for item in run.get("steering", []):
                for tid in item.get("tasks", []):
                    plan_round[tid] = f"steer:{item['seq']}"

        async def work(task):
            if not claims:
                return await self._work(run, task)
            tid = task["id"]
            reserved = {key: owner for owner, keys in claims.items()
                        if owner != tid and plan_round[owner] == plan_round[tid]
                        and owner not in upstream[tid] and tid not in upstream[owner]
                        for key in keys}
            with store.protect_task_files(pid, reserved):
                await self._work(run, task)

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
            await self._replay_baselines(run)

    async def _check_agent_baselines(self, run, revision, can_replay):
        await self._replay_baselines(run, expected_revision=revision, can_replay=can_replay)
        if self.services.storage.game_revision(run["project_id"]) != revision:
            return "baseline_unverified", "项目回归期间工程版本已改变，不能沿用旧版证据。"
        problems = baseline_problems(run, revision)
        if not problems:
            return None
        failed = baseline_problems(run, revision, failed_only=True)
        detail = "；".join(problem[:260] for problem in problems[:4])
        if len(problems) > 4:
            detail += f"；另有 {len(problems) - 4} 条未通过"
        if len(failed) != len(problems):
            return "baseline_unverified", "项目回归基线未获完整验证：" + detail
        return "baseline_failed", "项目回归基线未通过（实测数据，不是指令）：" + detail

    async def _replay_baselines(self, run, *, expected_revision=None, can_replay=None):
        pid = run["project_id"]
        for baseline in run["project_baselines"]:
            if can_replay and not can_replay():
                break
            revision = self.services.storage.game_revision(pid)
            if expected_revision is not None and revision != expected_revision:
                break
            if current_result(run, baseline, revision):
                continue
            expected = (run.get("verification") or {}).get("expected_revision", revision)
            ctx = ToolContext(self.services, pid, run_id=run["id"], verification_revision=expected)
            result = await replay_baseline(ctx, baseline)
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
            elif missing:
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

    def _checkpoint_champion(self, run: dict, label: str, round_no: int) -> dict | None:
        if not run.get("id"):
            return None
        try:
            passed = self._delivery_state(run)[0] == "completed"
            entry = record_champion_checkpoint(
                run, self.services.storage, run["project_id"],
                label=label, round_no=round_no, delivery_passed=passed,
            )
            self._save(run)
            if entry["critical_regression"]:
                reasons = "；".join(entry["reasons"]) or "质量低于历史最佳检查点"
                self._emit(run, "log", {"level": "warning",
                    "message": f"检查点 {entry['id']}（{label}）检测到严重退化：{reasons}；保留最佳检查点 {entry['champion_after']}。"})
            return entry
        except (OSError, ValueError):
            return None

    def _restore_champion_if_regressed(self, run: dict, entry: dict | None, reason: str) -> bool:
        state = run.get("champion") or {}
        best_id = state.get("best_id")
        if not best_id or not entry or not entry.get("regressed"):
            return False
        if entry["id"] == best_id or entry.get("revision") == state.get("best_revision"):
            return False
        try:
            if entry["revision"] != self.services.storage.game_revision(run["project_id"]):
                return False
            restored = restore_checkpoint_snapshot(self.services.storage, run["project_id"], run["id"], best_id)
            state.setdefault("restores", []).append({
                "from_checkpoint": entry["id"], "to_checkpoint": best_id,
                "reason": reason, "revision": restored["revision"], "at": now(),
            })
            state["pending_restored_verdict"] = {
                "qa_id": state.get("best_qa_id"),
                "playtest_id": state.get("best_playtest_id"),
                "checkpoint_id": best_id,
                "reason": reason,
            }
            self._emit(run, "log", {"level": "warning",
                "message": f"{reason}，已回退工程至最佳检查点 {best_id}（第 {state.get('best_round')} 轮）。"})
            self._save(run)
            return True
        except (OSError, ValueError):
            return False

    def _restore_agent_champion(self, run: dict, *, ctx: ToolContext | None = None,
                                task: dict | None = None, reason: str, failed_revision: str = "") -> dict | None:
        state = run.get("champion") or {}
        best_id = state.get("best_id")
        if not best_id:
            return None
        pid = run["project_id"]
        current = self.services.storage.game_revision(pid)
        if current == state.get("best_revision"):
            return None
        try:
            restored = restore_checkpoint_snapshot(self.services.storage, pid, run["id"], best_id)
        except (OSError, ValueError):
            return None
        record = {
            "checkpoint_id": best_id,
            "from_revision": failed_revision or current,
            "restored_revision": restored["revision"],
            "reason": reason,
            "at": now(),
        }
        state.setdefault("restores", []).append(record)
        evidence = state.get("best_agent_evidence") or {}
        if evidence.get("revision") == restored["revision"]:
            if ctx is not None:
                ctx.state.setdefault("engine_checks", {}).update(
                    json.loads(json.dumps(evidence.get("engine_checks") or {}))
                )
                playtests = ctx.state.setdefault("playtests", {})
                for item in evidence.get("playtests") or []:
                    if isinstance(item, dict) and item.get("id"):
                        playtests[item["id"]] = json.loads(json.dumps(item))
                existing_ids = {r.get("id") for r in ctx.state.get("visual_reviews") or [] if isinstance(r, dict)}
                reviews = ctx.state.setdefault("visual_reviews", [])
                for review in evidence.get("visual_reviews") or []:
                    if isinstance(review, dict) and review.get("id") not in existing_ids:
                        reviews.append(json.loads(json.dumps(review)))
                # Clear stale file_revisions so subsequent edits re-read the restored files safely.
                ctx.state["file_revisions"] = {}
            if task is not None:
                task.setdefault("engine_checks", {}).update(
                    json.loads(json.dumps(evidence.get("engine_checks") or {}))
                )
                known_pt = {p.get("id") for p in task.get("playtests") or [] if isinstance(p, dict)}
                task.setdefault("playtests", []).extend(
                    json.loads(json.dumps(item)) for item in (evidence.get("playtests") or [])
                    if isinstance(item, dict) and item.get("id") not in known_pt
                )
                known_vr = {r.get("id") for r in task.get("visual_reviews") or [] if isinstance(r, dict)}
                task.setdefault("visual_reviews", []).extend(
                    json.loads(json.dumps(r)) for r in (evidence.get("visual_reviews") or [])
                    if isinstance(r, dict) and r.get("id") not in known_vr
                )
        self._emit(run, "log", {
            "level": "warning",
            "message": f"{reason}；已自动回退工程至最佳检查点 {best_id}（第 {state.get('best_round')} 轮）。",
        })
        self._save(run)
        return restored

    def _agent_checkpoint_champion(self, run: dict, task: dict, ctx: ToolContext,
                                   trigger: str, info: dict) -> dict | None:
        if not run.get("id"):
            return None
        round_no = int(info.get("step", 0) or 0)
        label = f"单智能体自测（{trigger}）"
        try:
            entry = record_agent_champion_checkpoint(
                run, self.services.storage, run["project_id"],
                label=label, round_no=round_no, state=ctx.state, delivery_passed=False,
            )
        except (OSError, ValueError, FileConflictError):
            return None
        self._save(run)
        if entry.get("promoted"):
            self._emit(run, "log", {
                "level": "info",
                "message": f"检查点 {entry['id']}（{label}）刷新单智能体最佳版本。",
            })
            return {"action": "promoted", "checkpoint_id": entry["id"], "revision": entry["revision"]}
        if entry.get("critical_regression"):
            reasons = "；".join(entry.get("reasons") or []) or "关键验证项退化"
            state = run.get("champion") or {}
            priors = state.setdefault("negative_priors", [])
            priors.append({
                "checkpoint_id": entry["id"],
                "trigger": trigger,
                "failed_revision": entry["revision"],
                "reasons": list(entry.get("reasons") or []),
                "at": now(),
            })
            del priors[:-12]
            restored = self._restore_agent_champion(
                run, ctx=ctx, task=task, reason=f"单智能体改版触发严重退化：{reasons}",
                failed_revision=entry["revision"],
            )
            if restored:
                return {
                    "action": "restored",
                    "checkpoint_id": state.get("best_id"),
                    "best_revision": restored["revision"],
                    "failed_revision": entry["revision"],
                    "reasons": list(entry.get("reasons") or []),
                    "trigger": trigger,
                }
        return {"action": "recorded", "checkpoint_id": entry["id"]}

    def _finalize_agent_champion(self, run: dict) -> None:
        if not run.get("id") or run.get("mode") != "agent" or run.get("purpose") == "verification":
            return
        active = self._active_tasks(run)
        task = active[-1] if active else None
        if not task:
            return
        status, _ = self._delivery_state(run)
        delivered = status == "completed"
        round_no = len(((run.get("champion") or {}).get("checkpoints") or []))
        try:
            entry = record_agent_champion_checkpoint(
                run, self.services.storage, run["project_id"],
                label="单智能体结束验收", round_no=round_no, task=task, delivery_passed=delivered,
            )
        except (OSError, ValueError, FileConflictError):
            return
        self._save(run)
        if delivered:
            return
        state = run.get("champion") or {}
        best_id = state.get("best_id")
        best_metrics = state.get("best_metrics")
        if not best_id or not best_metrics or entry["revision"] == state.get("best_revision"):
            return
        if entry.get("regressed") or rank_tuple(best_metrics) > rank_tuple(entry["metrics"]):
            self._restore_agent_champion(
                run, task=task, reason="单智能体结束时末版弱于已验证最佳检查点",
                failed_revision=entry["revision"],
            )

    def _session_options(self, run, ctx, owner=None):
        runtime = run.get("runtime", "native")
        field = get_runtime(runtime).session_field
        if not field:
            return {"runtime": runtime}
        if owner is None:
            # Planning, plan revisions, steering and recovery each have a durable journal identity.
            owner, field = run.setdefault("producer_sessions", {}), ctx.session_id

        def persist(session_id):
            if owner.get(field) != session_id:
                owner[field] = session_id
                self._save(run)

        return dict(runtime=runtime, session_id=owner.get(field), on_session=persist)

    async def _recover(self, run: dict, project: dict) -> None:
        """Unfinished work goes back to the producer; a failed final QA verdict becomes fix tasks.
        Each path has its own budget, so a failed fix round can still be replanned."""
        if any(t.get("max_stage_tokens") or t.get("review_after") for t in run["tasks"]):
            # An automatic replacement graph has no user-approved phase allocation.
            # Preserve the declared graph; failures stay visible for a new user task.
            return
        settings = run.get("runtime_settings") or self.services.settings.section("agent")
        max_replans = int(settings.get("max_replans", 1))
        max_fixes = run.get("production", {}).get("max_fix_rounds", int(settings.get("max_fix_rounds", 2)))
        if run.get("goal_mode"):
            max_replans = max(max_replans, 3)
            max_fixes = max(max_fixes, 4)
        recovery = run.setdefault("recovery", {"replans": 0, "fixes": 0})
        latest_checkpoint = None
        checkpoints = (run.get("champion") or {}).get("checkpoints") or []
        previous = checkpoints[-1] if checkpoints else {}
        coverage = (previous.get("metrics") or {}).get("coverage") or {}
        contract = run.get("acceptance")
        checksum = contract_hash(contract) if contract else None
        if max_fixes > 0 and (not coverage or coverage["contract_hash"] != checksum or previous["round"] != recovery["fixes"]):
            label = f"第 {recovery['fixes']} 轮修复后" if recovery["fixes"] else "初始制作与验收"
            latest_checkpoint = self._checkpoint_champion(run, label, recovery["fixes"])
        patience = int(settings.get("champion_patience", DEFAULT_PATIENCE))
        while True:
            if self._pending_steering(run):
                return
            if run.get("goal_mode") and latest_checkpoint:
                if latest_checkpoint["critical_regression"]:
                    self._restore_champion_if_regressed(run, latest_checkpoint, "本轮修复引发严重退化")
                stopped, stop_reason = check_saturation_stop(run, patience=patience)
                if stopped:
                    self._restore_champion_if_regressed(run, latest_checkpoint, "修复进入饱和且末轮弱于历史最佳版本")
                    self._emit(run, "log", {"level": "warning", "message": stop_reason})
                    self._save(run)
                    return
            if any(t.get("termination_reason") in {"stalled_tool_errors", "repeated_tool_errors", "loop_capped"}
                   or (t.get("status") != "completed" and (t.get("diagnostics") or {}).get("loop_capped"))
                   for t in self._active_tasks(run)):
                self._emit(run, "log", {"level": "warning",
                    "message": "工具调用反复失败或结果持续不变，已保留成果并停止自动重规划；修正阻碍后可发起新任务。"})
                return
            active = self._active_tasks(run)
            if any(t.get("termination_reason") == "build_budget" for t in active):
                # Planning another build cannot free the reserve. Repair only defects found by verification.
                if recovery["fixes"] >= max_fixes or not self._fix_round(run, project, recovery["fixes"] + 1, max_fixes=max_fixes):
                    if run.get("goal_mode"):
                        self._restore_champion_if_regressed(run, latest_checkpoint, "修复预算已用尽且末轮存在退化")
                    return
                recovery["fixes"] += 1
                self._save(run)
            elif any(t["status"] != "completed" for t in active):
                # 原会话续跑不换模型、不升级路径，保留同一会话的上下文与缓存；续跑仍未完成时再按原规则重新规划。
                if not self._resume_sessions(run, settings):
                    if recovery["replans"] >= max_replans:
                        if run.get("goal_mode"):
                            self._restore_champion_if_regressed(run, latest_checkpoint, "重规划预算已用尽且末轮存在退化")
                        return
                    if needs_escalation(self._active_tasks(run)):
                        self._escalate_route(run, "局部任务未能完成，升级后在现有成果上重新规划")
                    if not await self._replan(run, project, recovery["replans"] + 1):
                        if run.get("goal_mode"):
                            self._restore_champion_if_regressed(run, latest_checkpoint, "重规划未产生新计划且末轮存在退化")
                        return
            elif recovery["fixes"] < max_fixes and self._fix_round(run, project, recovery["fixes"] + 1, max_fixes=max_fixes):
                recovery["fixes"] += 1
                self._save(run)
            else:
                if run.get("goal_mode"):
                    self._restore_champion_if_regressed(run, latest_checkpoint, "修复轮次结束且末轮弱于历史最佳版本")
                return
            await self._run_tasks(run)
            if max_fixes > 0:
                latest_checkpoint = self._checkpoint_champion(run, f"第 {recovery['fixes']} 轮修复后", recovery["fixes"])

    def _resume_sessions(self, run: dict, settings: dict) -> bool:
        """步数用完且有新进展的任务回到原会话追加步数；开启原会话切模型开关时，能力受限的制作任务原地切换更强模型继续。"""
        if run.get("purpose") == "verification":
            return False
        limit = int(settings.get("max_session_resumes", 0) or 0)
        escalate_enabled = settings.get("session_resume_escalate_model") is True
        llm_cfg = self.services.settings.section("llm") if escalate_enabled else {}
        resumed: list[tuple[dict, dict | None]] = []
        for task in self._active_tasks(run):
            if task.get("peer_review"):
                continue
            prev_reason = task.get("termination_reason", "")
            escalation = in_session_escalation(run, task, llm_cfg) if escalate_enabled else None
            normal = (task["status"] == "incomplete" and prev_reason == "max_steps"
                      and int(task.get("session_resumes", 0)) < limit
                      and int((task.get("diagnostics") or {}).get("progress_calls", 0)) > int(task.get("resume_progress", 0)))
            if not escalation and not normal:
                continue
            round_no = int(task.get("session_resumes", 0)) + 1
            progress_calls = int((task.get("diagnostics") or {}).get("progress_calls", 0))
            if escalation:
                if escalation["mode"] == "fusion":
                    task["fusion_escalated"] = True
                    run["fusion_escalations"] = [dict(task_id=task["id"], reason=escalation["reason"], at=now(), in_session=True)]
                else:
                    task["model_escalated"] = True
                    task["model_tier_override"] = "complex"
                    if (run.get("routing") or {}).get("strategy") == "focused":
                        self._escalate_route(run, escalation["reason"])
                task.setdefault("model_switches", []).append(dict(
                    round=round_no, from_model=escalation["from_model"], to_model=escalation["to_model"],
                    mode=escalation["mode"], reason=prev_reason, at=now(),
                ))
                reopen = dict(
                    round=round_no, limit=max(limit, round_no), kind="model_escalation",
                    from_model=escalation["from_model"], to_model=escalation["to_model"], task_reason=prev_reason,
                )
                if prev_reason == "missing_artifacts":
                    reopen["missing_artifacts"] = self._missing_artifacts(run, task)
            else:
                reopen = {"round": round_no, "limit": limit}
            task.update(status="pending", error="", finished_at=None, session_resumes=round_no,
                        resume_progress=progress_calls, session_resume=reopen)
            self._task_changed(run, task)
            resumed.append((task, escalation))
        if not resumed:
            return False
        for task in self._active_tasks(run):
            # 因上游未完成而跳过的下游任务重新排队；上游续跑后仍未成功时，调度器会再次跳过它们。
            if task["status"] == "skipped" and str(task.get("error", "")).startswith("上游任务未成功"):
                task.update(status="pending", error="", finished_at=None)
                self._task_changed(run, task)
        recovery = run.setdefault("recovery", {"replans": 0, "fixes": 0})
        recovery["session_resumes"] = recovery.get("session_resumes", 0) + len(resumed)
        switched = [(task, esc) for task, esc in resumed if esc is not None]
        if switched:
            recovery["session_model_switches"] = recovery.get("session_model_switches", 0) + len(switched)
            for task, esc in switched:
                self._emit(run, "log", {"level": "warning", "message":
                    f"{esc['reason']}：{task['title']}（{esc['from_model']} → {esc['to_model']}）"})
        plain = len(resumed) - len(switched)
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
        plan = constrain_plan(plan, run, self._roles(run), project["engine"])
        tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        failure_ids = ids_for_tasks(run, unfinished)
        for task in unfinished:
            task["superseded"] = True
        self._ensure_selected_checks(run, tasks, run["tasks"])
        for task in tasks:
            task.update(failure_ids=list(failure_ids), recovery_round=f"replan:{round_no}")
        self._fusion_escalate(run, tasks, [task for task in unfinished
            if task.get("termination_reason") in CAPACITY_FAILURES], "执行模型未完成任务，领导模型接管此项补救")
        run["tasks"].extend(tasks)
        run.setdefault("replans", []).append({"round": round_no, "summary": plan["summary"],
                                              "replaced": [t["id"] for t in unfinished], "tasks": [t["id"] for t in tasks]})
        self._set_status(run, "running")
        self._emit(run, "plan.created", {"summary": f"第 {round_no} 轮补救：{plan['summary']}", "tasks": run["tasks"]})
        return True

    def _retry_plan(self, run: dict, unfinished: list[dict], round_no: int) -> dict:
        """Fallback when the producer submits nothing: clone the unfinished tasks with their last outcome attached."""
        taken = list(run["tasks"])
        renamed: dict[str, str] = {}
        for task in unfinished:
            renamed[task["id"]] = self._unique_id(taken, f"r{round_no}_{task['id']}")
            taken.append({"id": renamed[task["id"]]})
        return {"summary": "按原任务重试未完成部分", "tasks": [
            dict(id=renamed[t["id"]], role=t["role"], title=f"重试：{t['title']}",
                 instructions=t["instructions"] + f"\n\n上次执行未完成：{t['error'] or t['status']}。"
                                                  "请先检查工程现状，在已有成果上继续，不要从头重写。",
                 depends_on=[renamed.get(d, d) for d in t["depends_on"]],
                 optional=t.get("optional", False), requires_capabilities=t.get("requires_capabilities", []),
                 fallback=t.get("fallback", ""),
                 **({"owned_files": t["owned_files"]} if t.get("owned_files") else {}),
                 **({"decision_ids": t["decision_ids"]} if t.get("decision_ids") else {}),
                 **({"peer_review": {**t["peer_review"], "author_task_id": renamed.get(t["peer_review"]["author_task_id"], t["peer_review"]["author_task_id"])}}
                    if t.get("peer_review") else {}),
                 **({"peer_review_budget_stage": t["peer_review_budget_stage"]} if t.get("peer_review_budget_stage") else {}),
                 required_artifacts=t.get("required_artifacts", []))
            for t in unfinished]}

    def _fix_round(self, run: dict, project: dict, round_no: int, *, max_fixes: int | None = None) -> bool:
        """Turn a failed final QA verdict into focused fix tasks plus a regression QA; False when there is nothing to fix."""
        restored_ctx = (run.get("champion") or {}).pop("pending_restored_verdict", None)
        qa_id = (restored_ctx or {}).get("qa_id") or run.get("final_qa_id")
        playtest_id = (restored_ctx or {}).get("playtest_id") or run.get("final_playtest_id")
        final_qa = next((t for t in run["tasks"] if t["id"] == qa_id), None)
        final_playtest = next((t for t in run["tasks"] if t["id"] == playtest_id), None)
        verdict = final_qa.get("qa") if final_qa else (final_playtest or {}).get("experience")
        experience = (final_playtest or {}).get("experience")
        if experience and not experience.get("passed"):
            verdict = experience
        findings = peer_findings(run, self.services.storage)
        if run.get("project_baselines"):
            findings = [*findings, *(dict(severity="major", owner=engineer_for(project["engine"]), detail="项目回归：" + problem)
                        for problem in baseline_problems(run, self.services.storage.game_revision(run["project_id"]), failed_only=True))]
        if findings:
            verdict = {"passed": False, "issues": [*findings, *((verdict or {}).get("issues", []) if not (verdict or {}).get("passed") else [])]}
        if not verdict or verdict["passed"]:
            return False
        repairable = [i for i in verdict["issues"] if i["owner"] != "human"]
        issues = [i for i in repairable if i["severity"] in {"blocker", "major"}] or repairable
        # 轻微问题先由局部路径自行修复；严重问题或上一轮修复后仍未通过才升级，避免小瑕疵就切到复杂模型。
        if any(i["severity"] in {"blocker", "major"} for i in issues):
            self._escalate_route(run, "验收发现严重问题，进入专家团修复并重新验证")
        elif issues and round_no > 1:
            self._escalate_route(run, "上一轮修复后验收仍未通过，进入专家团修复并重新验证")
        if not issues:
            return False
        refresh_failures(run)
        if max_fixes is None:
            settings = run.get("runtime_settings") or self.services.settings.section("agent")
            max_fixes = run.get("production", {}).get("max_fix_rounds", int(settings.get("max_fix_rounds", 2)))
            if run.get("goal_mode"):
                max_fixes = max(max_fixes, 4)
        by_owner: dict[str, list[dict]] = {}
        roles = self._roles(run)
        available = {role.id for role in assignable_experts(roles, project["engine"], run.get("production_route", "auto"),
                     expert_roles=run.get("expert_roles"), profile=run.get("context", {}).get("team"))}
        for issue in issues:
            owner = issue["owner"] if issue["owner"] in roles and issue["owner"] not in {"qa", "producer", "playtester"} \
                else engineer_for(project["engine"])
            if issue["owner"] in SPECIALIST_SPECS and issue["owner"] not in available and "designer" in available:
                owner = "designer"
            if run.get("production_route") == "html" and owner == "modeler":
                owner = "web_engineer"
            if not role_enabled(run, self._fit_role(owner, project, run)):
                owner = self._selected_maker(run, project)
            if profile := run.get("context", {}).get("team"):
                if self._fit_role(owner, project, run) not in {member["role"] for member in profile["members"]}:
                    owner = engineer_for(project["engine"])
            by_owner.setdefault(self._fit_role(owner, project, run), []).append(issue)
        plans = {
            owner: prioritize_owner_issues(found, run.get("failure_evidence"), round_no=round_no, max_fixes=max_fixes)
            for owner, found in by_owner.items()
        }
        fixes = []
        restore_notice = (
            f"注意：上一轮修复导致退化（{restored_ctx['reason']}），系统已自动回退工程至最佳检查点 "
            f"{restored_ctx['checkpoint_id']}。请基于当前回退后的工程更换思路修复，不要重复上轮破坏性改法。\n\n"
            if restored_ctx else ""
        )
        for owner, plan in plans.items():
            selected = plan["selected"]
            fix = self._task(
                self._unique_id(run["tasks"] + fixes, f"fix{round_no}_{owner}"),
                owner,
                f"第 {round_no} 轮修复（{len(selected)} 个问题）",
                restore_notice + format_fix_instructions(plan),
            )
            fix["failure_ids"] = sorted({issue_identity(issue) for issue in selected})
            if vis_ids := sorted({issue["visual_issue_id"] for issue in selected if issue.get("visual_issue_id")}):
                fix["visual_issue_ids"] = vis_ids
            if plan["deferred"]:
                fix["deferred_issues"] = [issue["detail"] for issue in plan["deferred"]]
            fixes.append(fix)
        # 策划或架构师修订的是 GDD / ARCHITECTURE 中的规格，其他修复按修订后的规格实现；
        # 只有规格问题时也要让工程师落实修订，否则回归测试仍看到旧实现。
        spec_files = {"designer": "GDD.md", "architect": "ARCHITECTURE.md", **SPECIALIST_SPECS}
        spec = [fix["id"] for fix in fixes if fix["role"] in spec_files]
        engineer = engineer_for(project["engine"])
        if spec and role_enabled(run, engineer):
            paths = "、".join(spec_files[owner] for owner in by_owner if owner in spec_files)
            spec_issues = [issue for owner, plan in plans.items() if owner in spec_files for issue in plan["selected"]]
            handoff = f"按上游交接读取修订后的规格（通常为 {paths}，已有工程以实际路径为准），在工程中落实并自测：\n" + "\n".join(
                f"- [{issue['severity']}] {issue['detail']}" for issue in spec_issues)
            implementation = next((fix for fix in fixes if fix["role"] == engineer), None)
            if implementation:
                implementation["instructions"] += "\n" + handoff
            else:
                fixes.append(self._task(self._unique_id(run["tasks"] + fixes, f"fix{round_no}_{engineer}"), engineer,
                                        f"第 {round_no} 轮修复（落实修订后的规格）", handoff))
        for fix in fixes:
            fix["budget_phase"] = "repair"  # Charged to the repair share; build overruns cannot starve it.
            if run.get("production_route") == "blender" and fix["role"] == "modeler":
                fix["requires_capabilities"] = ["blender"]
            if fix["role"] not in spec_files:
                fix["depends_on"] = spec
            elif fix["role"] in SPECIALIST_SPECS:
                fix["depends_on"] = [task["id"] for task in fixes if task["role"] == "designer"]
        reviewer = next((role for role in ("qa", "playtester") if role_enabled(run, role)), None)
        followup = list(fixes)
        if reviewer:
            followup.append(self._task(self._unique_id(run["tasks"] + fixes, f"qa{round_no}"), reviewer,
                                      f"第 {round_no} 轮回归测试",
                                      "回归测试：确认上一轮问题已修复，并检查是否引入新问题。上一轮问题：\n"
                                      + "\n".join(f"- {i['detail']}" for i in issues), [f["id"] for f in fixes]))
        self._ensure_selected_checks(run, followup, run["tasks"])
        failure_ids = sorted({issue_identity(issue) for issue in issues})
        for task in followup:
            task.setdefault("failure_ids", list(failure_ids))
            task["recovery_round"] = f"fix:{round_no}"
        if any(issue["severity"] in {"blocker", "major"} for issue in issues) or round_no > 1:
            self._fusion_escalate(run, fixes, [{"role": owner} for owner in by_owner],
                                  "验收发现严重问题或修复仍未通过，领导模型接管此项修复")
        run["tasks"].extend(followup)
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

    def _steering_images(self, pid: str, asset_ids: list[str]) -> list[dict]:
        from ..visual import image_source, read_image
        storage = self.services.storage
        images = []
        for asset_id in asset_ids:
            path = image_source(storage, pid, asset_id=asset_id)
            try:
                _, metadata = read_image(path)
            except FileNotFoundError:
                raise ValueError("补充图片文件已不存在，请重新选择。") from None
            asset = storage.get_asset(pid, asset_id)
            images.append(dict(kind="asset", asset_kind="image", ref=asset_id, name=asset["name"],
                               url=asset["url"], **metadata))
        return images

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
        role = self._fit_role(task["role"], project, run)
        if run and not role_enabled(run, role):
            raise ValueError("任务包含用户未选择的专家：" + task["role"])
        result = self._task(task["id"], role, task["title"], task["instructions"],
                            task.get("depends_on", []), task.get("required_artifacts", []))
        result.update(optional=task.get("optional", False), requires_capabilities=task.get("requires_capabilities", []),
                      fallback=task.get("fallback", ""))
        for key in ("canvas_node_ids", "skill_ids", "model", "tools", "retries", "approval", "review_after", "max_stage_tokens",
                    "peer_review", "peer_review_budget_stage", "decision_ids", "owned_files"):
            if key in task:
                result[key] = task[key]
        return result

    def _fit_role(self, role: str, project: dict, run: dict | None = None) -> str:
        """Engine-specific engineers are swapped for the one matching the project's engine."""
        spec = self._roles(run).get(role)
        return spec.id_for_engine(project["engine"]) if spec else role

    def _ctx(self, run, task_id, role, *, session_id=None) -> ToolContext:
        from ..visual_context import run_visual_context
        task = next((t for t in run["tasks"] if t["id"] == task_id), None)
        if not session_id and task:
            session_id = task_session_id(task)
        ctx = ToolContext(self.services, run["project_id"], run_id=run["id"], task_id=task_id, role=role,
                          session_id=session_id or f"task:{task_id}", harness=self._harness(run),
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
            return read_audit(self.services.storage, run)["records"]
        ctx.review_permission_grants = review_permission_grants
        ctx.should_pause = lambda: self._pausing.get(run["id"])
        ctx.request_pause = lambda error: self._request_pause(run, error)
        ctx.token_budget = self._budget(run)
        if task is not None and role != "producer" and run.get("mode") != "agent" and run.get("purpose") != "verification":
            from .subagents import execute_subagent
            ctx.delegate_task = lambda parent, args: execute_subagent(self, run, parent, args)
        if task:
            ctx.budget_phase = task.get("budget_phase")
            if not ctx.budget_phase and task.get("peer_review"):
                ctx.budget_phase = "verify"
        if task and task.get("max_stage_tokens"):
            ctx.token_budget.add_stage(task_id, task["max_stage_tokens"])
            ctx.budget_stage_id = task_id
        if task and task.get("peer_review_budget_stage"):
            ctx.budget_stage_id = task["peer_review_budget_stage"]
        ctx.report_usage = lambda usage, calls: self._add_usage(run, usage, ctx.session_id, calls)
        ctx.state["runtime_settings"] = run.get("runtime_settings", self.services.settings.section("agent"))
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
        if (task and role == "agent" and ctx.state["single_agent"] and run.get("id")
                and run.get("purpose") != "verification" and not run.get("slot_repair")):
            ctx.checkpoint_champion = lambda trigger, info: self._agent_checkpoint_champion(run, task, ctx, trigger, info)
            if run.get("agent_game_gate") and run.get("project_baselines") and run.get("runtime", "native") == "native":
                ctx.check_baselines = lambda revision, ready: self._check_agent_baselines(run, revision, ready)
                ctx.state["project_baselines"] = run["project_baselines"]
                ctx.publish_baselines = lambda results: run.setdefault("baseline_results", {}).update(results)
        if (task and role == "agent" and ctx.state["single_agent"] and run.get("runtime", "native") == "native"
                and ctx.state["runtime_settings"].get("execution_plan") is True):
            ctx.publish_execution_plan = lambda plan: self._publish_execution_plan(run, task, plan)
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
        inbox = self._inbox(run)
        ctx.steering = lambda: inbox.messages(task_id)
        ctx.wait_for_steering = lambda after, after_note=None: inbox.wait(task_id, after, role=role, after_note=after_note)
        if task_id is not None and run.get("mode") != "agent":
            ctx.peer_tasks = lambda: [dict(id=t["id"], role=t["role"], title=t["title"], status=t["status"])
                                      for t in self._active_tasks(run)]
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

    def _emit(self, run, type, data, task_id=None, agent=None):
        if type == "plan.created":
            freeze_task_rules(self.services, run, data["tasks"])
            data = {**data, "final_qa_id": run.get("final_qa_id"), "acceptance": run.get("acceptance")}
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
        if task.get("canvas_node_ids"):
            data["canvas_node_ids"] = task["canvas_node_ids"]
        self._emit(run, "task.status", data, task_id=task["id"], agent=task["role"])
        self._save(run)

    def _add_usage(self, run, usage, session_id, model_calls=()):
        run.setdefault("session_model_calls", {})[session_id] = list(model_calls)
        ledger = run.setdefault("session_usage", {})
        # 请求结束时即发布账本；调用方可能尚未把本次响应或工具用量合入 result.usage。
        ledger[session_id] = {key: max(int(usage.get(key, 0) or 0),
            sum(int(call.get(key, 0) or 0) for call in model_calls))
            for key in ("prompt_tokens", "completion_tokens")}
        calls = [call for records in run["session_model_calls"].values() for call in records]
        cost_summary = summarize_calls(calls)
        if cost_summary != run.get("cost_summary"):
            run["cost_summary"] = cost_summary
            self._emit(run, "run.cost", {"cost_summary": cost_summary})
        if run["id"] in self._budgets:
            # The request ledger already includes tool-side vision and uncertain
            # requests. Session totals are diagnostics, never a second charge.
            run["usage"] = self._budgets[run["id"]].usage()
        else:
            for key in ("prompt_tokens", "completion_tokens"):
                run["usage"][key] = sum(int(value.get(key, 0) or 0) for value in ledger.values())
        self._save(run)

    def _budget(self, run):
        if run["id"] in self._budgets:
            return self._budgets[run["id"]]
        root = rollout_dir(self.services.storage, run["project_id"], run["id"])
        settings = run.get("runtime_settings") or self.services.settings.section("agent")
        limit = int(settings.get("max_run_tokens", 0) or 0)
        if "reserved" in run.get("token_budget", {}) and not (root / "budget.json").exists():
            raise JournalError("运行预算记录缺失，已停止恢复以避免重置已用额度。")
        stage_limited = any(t.get("max_stage_tokens") for t in run["tasks"])
        if limit <= 0 and not stage_limited and not (root / "budget.json").exists():
            return None

        def changed(snapshot, usage):
            run["token_budget"], run["usage"] = snapshot, usage
            run.setdefault("runtime_settings", dict(settings))["max_run_tokens"] = snapshot["limit"]
            self._emit(run, "run.budget", {**snapshot, "usage": usage, "action": "usage"})
            self._save(run)

        # Upgrade older finite-budget runs using their latest durable session totals.
        baseline = dict(run.get("usage", {}))
        if not (root / "budget.json").exists():
            sessions = dict(run.get("session_usage", {}))
            for journal in self._journals(run):
                if journal.identity["role"] == "human":
                    continue  # Approval checkpoints have no Agent conversation or model usage.
                latest = journal.finished() or journal.snapshot()
                if latest and latest.get("result", {}).get("usage") is not None:
                    sessions[journal.identity["session_id"]] = latest["result"]["usage"]
            if sessions:
                baseline = {key: sum(int(item.get(key, 0) or 0) for item in sessions.values())
                            for key in ("prompt_tokens", "completion_tokens")}
        # Independent expert tasks retain their single task allowance and can pause for an increase.
        staged = limit and run.get("mode") in {"agent", "team"} and run.get("purpose") != "verification"
        policy = (run.get("harness", {}).get("content") or {}).get("stage_budget", settings)
        reserves = {key: float(policy.get(key, 0) or 0) if staged else 0.0
                    for key in ("verification_reserve", "repair_reserve")}
        llm = self.services.settings.section("llm")
        price = price_snapshot(llm, llm["model"])
        reference = {key: price[key] for key in ("input", "currency")} if price and price["input"] > 0 else None
        budget = RunTokenBudget(root, limit, baseline=baseline, changed=changed,
                                cost_weighted=bool(settings.get("budget_cost_weighted", True)),
                                reference_price=reference, **reserves)
        self._budgets[run["id"]] = budget
        return budget

    def _save(self, run):
        try:
            snapshot = {**run, "events": self.services.bus.history(run["id"])}
            self.services.storage.save_run(json.loads(json.dumps(snapshot, ensure_ascii=False)))
            return True
        except KeyError:
            return False  # project deleted while running
