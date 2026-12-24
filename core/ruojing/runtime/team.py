"""The expert team: the producer plans a task graph, the scheduler runs ready tasks concurrently, failed work
goes back to the producer for a recovery plan, QA findings flow back as fix tasks, both for a bounded number of
rounds, and the producer writes the hand-off. Experts share run-scoped team notes while they work."""
import asyncio
import json
import traceback
from collections import OrderedDict
from contextlib import nullcontext

from .. import godot_staging, run_staging
from ..events import now
from ..config import TeamFusionSettings
from ..acceptance import contract_hash, normalize_contract
from ..llm import cloud_run_id
from ..capabilities import BROWSER_ENGINES
from ..quality import quality_snapshot
from ..iteration import STAGES, ValidationBrief, ensure_idle, resolve_feedback
from ..project_rules import freeze_task_rules
from ..storage import FileConflictError, new_id
from ..verification import assert_revision, playtest_checkpoint, repair_draft
from ..run_status import ACTIVE, EXECUTING, TERMINAL
from .adapters import CLI_RUNTIMES, get_runtime
from .task_worker import TaskWorker
from . import run_recovery, team_delivery
from .budget import RunBudgetPause, RunTokenBudget
from .capability_preflight import require_capabilities, team_skill_ids
from .harness import HarnessSnapshot, digest as harness_digest, runtime_fingerprint
from .failures import refresh as refresh_failures
from .rollout import JournalError, RecoveryRequired, RunLease, RunPaused, TaskQuestion, rollout_dir
from .workflows import (default_plan, is_model_asset_request as _is_model_asset_request,
                        is_presentation_request as _is_presentation_request, workflow_plan as _workflow_plan)
from .creation_policy import (GenerationOptions, assignable_experts, creator_role, validate_runtime_limits,
                              validate_runtime_mode)
from .tools import ToolContext, registry
from .task_approval import TaskApprovalDenied
from .hooks import dispatch as dispatch_hook, require as require_hook
from .inbox import RunInbox
from ..steering_memory import SteeringMemoryScope
from .review import run_review_results, task_review_results
from .plan_tasks import (active_tasks, ensure_final_qa, ensure_playtest, ensure_polish, ensure_selected_checks,
                         fit_role, new_task, planned_task, retry_plan, selected_maker, task_session_id,
                         unique_id)
from .prompts import replan_brief, roster, system_prompt, task_brief
from ..tuning_impact import verify_review
from . import team_champions, team_context, team_planning, team_steering, team_usage
from .team_planning import MAX_PLAN_REVISIONS
from . import team_admission, team_execution, team_production, team_repairs, team_tasks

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
        return team_admission.check_run_capabilities(self, project, scope, harness, profile, workspace, skills)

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
        from ..quality_routes import requested_routes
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
        attached = team_admission.attachments(self, pid, attachments or [])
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
        profile, team_id = team_admission.team_profile(
            self, project, team_id, mode=mode, workflow=workflow, development_team=development_team,
            production_route=production_route)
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
        context = team_admission.run_context(
            self, project, prompt, mode=mode, role=role, harness=harness, production_route=production_route,
            profile=profile, expert_roles=expert_roles, skill_ids=skill_ids, selected_skill_ids=selected_skill_ids,
            skill_inputs=skill_inputs, knowledge_enabled=knowledge_enabled, game_wiki_enabled=game_wiki_enabled,
            game_wiki_revision=game_wiki_revision)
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
                                                                 team_presets=(profile or {}).get("skill_presets", ()))
            checks = team_admission.check_run_capabilities(self, project, run, harness, profile, workspace, chosen_skills)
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
        team_production.configure_production(
            self, project, run, production=production, runtime_settings=runtime_settings, routes=routes,
            review_plan=review_plan, require_visual_review=require_visual_review,
            tuning_review=tuning_review, verification=verification)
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
        return team_execution.resume_playtest_checks(self, run)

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
        return await team_execution.execute_project(self, run)

    def _game_failure_summary(self, run, label):
        return team_delivery.game_failure_summary(self.services.storage, run, label)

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
        return await team_tasks.run_tasks(self, run)

    async def _check_agent_baselines(self, run, revision, can_replay, budget=None):
        return await team_execution.check_agent_baselines(self, run, revision, can_replay, budget)

    def _expected_duration(self, task: dict, run: dict | None = None) -> int:
        return team_tasks.expected_duration(self, task, run)

    async def _work(self, run: dict, task: dict) -> None:
        return await team_tasks.work(self, run, task)

    def _restore_agent_champion(self, run: dict, *, ctx: ToolContext | None = None,
                                task: dict | None = None, reason: str, failed_revision: str = "") -> dict | None:
        return team_champions.restore_agent_champion(
            self, run, ctx=ctx, task=task, reason=reason, failed_revision=failed_revision)

    def _finalize_agent_champion(self, run: dict) -> None:
        team_champions.finalize_agent_champion(self, run)

    def _session_options(self, run, ctx, owner=None):
        return team_context.session_options(self, run, ctx, owner)

    async def _recover(self, run: dict, project: dict) -> None:
        return await team_repairs.recover(self, run, project)

    def _resume_sessions(self, run: dict, settings: dict) -> bool:
        return team_repairs.resume_sessions(self, run, settings)

    def _fix_round(self, run: dict, project: dict, round_no: int, *, max_fixes: int | None = None, request=None) -> bool:
        return team_repairs.fix_round(self, run, project, round_no, max_fixes=max_fixes, request=request)

    def _fusion_escalate(self, run, tasks, sources, reason):
        return team_repairs.fusion_escalate(self, run, tasks, sources, reason)

    async def _summarize(self, run: dict, project: dict) -> str:
        return await team_execution.summarize(self, run, project)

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
