"""The expert team: the producer plans a task graph, the scheduler runs ready tasks concurrently, failed work
goes back to the producer for a recovery plan, QA findings flow back as fix tasks, both for a bounded number of
rounds, and the producer writes the hand-off. Experts share run-scoped team notes while they work."""
import asyncio
import json
import traceback
from collections import OrderedDict
from dataclasses import replace

from ..events import now
from ..acceptance import acceptance_error, contract_hash, contract_prompt, engine_actions, fallback_contract, normalize_contract
from ..llm import LLMError, SYSTEM_CACHE_SPLIT
from ..library import context_prompt
from ..capabilities import engineer_for
from ..quality import quality_prompt, quality_snapshot
from ..iteration import STAGES, ValidationBrief, ensure_idle, iteration_prompt, resolve_feedback
from ..project_memory import memory_prompt
from ..conversations import conversation_prompt
from ..playtesting import scenario_key
from ..storage import new_id, safe_join
from ..pricing import summarize_calls
from ..tools.builtin import format_notes
from .agent import Agent
from .task_worker import TaskSpec, TaskWorker
from .budget import RunBudgetPause, RunTokenBudget
from .roles import shared_prompt
from .harness import ENGINE_ROLES, HarnessSnapshot, digest as harness_digest, runtime_fingerprint
from .failures import brief as failure_brief, ids_for_tasks, issue_identity, refresh as refresh_failures
from .rollout import JournalError, RecoveryRequired, RunLease, SessionJournal, merge_notes, rollout_dir
from .scheduler import check_graph, execute, optional_skip
from .routing import AUTO_PLANNING, CAPACITY_FAILURES, needs_escalation, plan_route
from .workflows import CAPABILITY_LABELS, direct_plan
from .production_routes import blender_criterion, blender_model_task, route_allows_tool, route_prompt, route_task_error
from .tools import ToolContext, ToolFailure, ToolRegistry, registry
from .task_approval import TaskApprovalDenied, require_task_approval
from .hooks import HookBlocked, dispatch as dispatch_hook, remember_notes, require as require_hook
from .peer_review import REVIEW_TOOLS, open_findings as peer_findings, review_scope, schedule_reviews
from .review import run_review_results, task_review_results
from .handoff import task_handoff

# 调用外部生成服务或 Blender 的工具耗时远超普通推理；下游数相同时这类任务先开工，与较短的任务重叠执行。
SLOW_TOOLS = {"generate_3d_model": 2, "rig_and_animate": 2, "render_sprites": 2, "build_parametric_model": 2,
              "generate_image": 1}
MAX_ATTACHMENTS = 10
ASSET_KIND_LABEL = {"image": "图片", "model": "3D 模型", "audio": "音频", "file": "资料"}
PROGRESS_LIMIT = 400  # 非直接上游的已完成任务只给摘要
NOTES_IN_BRIEF = 20
TERMINAL_CACHE_LIMIT = 32


def default_plan(project: dict, prompt: str) -> dict:
    engineer = engineer_for(project["engine"])
    if _is_model_asset_request(prompt):
        return _model_asset_plan(project, prompt)
    if project["engine"] in {"wechat", "android"}:
        return {"summary": "平台应用：需求与交互 → 平台工程实现 → 构建与设备验收", "tasks": [
            {"id": "design", "role": "designer", "title": "需求与页面交互", "depends_on": [],
             "instructions": f"按用户目标在 GDD.md 记录应用页面、功能、导航、输入反馈与验收步骤；需要游戏时再规划玩法。需求：{prompt}",
             "required_artifacts": ["GDD.md"]},
            {"id": "build", "role": engineer, "title": "实现平台工程", "depends_on": ["design"],
             "instructions": "阅读 GDD 和平台指南，用 engine_detect 检测工具链，按需求修改平台源码并执行校验。"
                             "按需调用素材能力；环境缺失时写明具体缺失项，可先导出源码供用户打开。"},
            {"id": "qa", "role": "qa", "title": "构建与设备验收", "depends_on": ["build"],
             "instructions": "对照需求执行平台校验与运行，检查日志和截图并提交 report_qa；区分源码检查、编译、打开工具和运行。"
                             "无设备或未登录时明确标记尚未验证，完整交互仍需逐项复核。"}]}
    if project["engine"] == "web":
        return {"summary": "网页游戏：玩法与视觉设计 → 音效制作 → 完整实现 → 按所选质量打磨与验收", "tasks": [
            {"id": "design", "role": "designer", "title": "玩法与视觉设计", "depends_on": [],
             "instructions": f"根据需求与本次质量标准编写 GDD.md，包含核心循环、操作、胜负、视觉规范、难度与验收清单：{prompt}",
             "required_artifacts": ["GDD.md"]},
            {"id": "audio", "role": "sound_designer", "title": "音效设计与制作", "depends_on": ["design"],
             "instructions": "先读 GDD 和现有音频模块，在 src/audio.js 中制作与玩法匹配的 WebAudio 合成音效，"
                             "在 AUDIO.md 说明事件接口、音量/静音、用户交互解锁、失败降级与暂停/重开处理。"
                             "只负责音频模块，交由工程师接入玩法；用户要求静音时保留无声接口并说明。",
             "required_artifacts": ["src/audio.js", "AUDIO.md"]},
            {"id": "build", "role": engineer, "title": "实现完整网页游戏", "depends_on": ["design", "audio"],
             "instructions": "先读 GDD 和现有代码，实现需求中的玩法。复用已导入资产，缺少资源时用程序化美术；"
                             "无需依赖未配置的图像或建模服务。按 AUDIO.md 接入音效模块与静音控制。"
                             "完成键盘/触控、开始/结算/重开、暂停与适配，自测并修复。",
             "required_artifacts": ["index.html", "src/main.js", "style.css"]},
            {"id": "qa", "role": "qa", "title": "质量与可玩性验收", "depends_on": ["build"],
             "instructions": "对照本次质量标准、用户需求与 GDD 检查工程，执行校验和运行，读取错误并提交 report_qa。"}]}
    art = "modeler" if project["dimension"] == "3d" else "artist"
    return {"summary": "默认流程：策划 → 美术与音效 → 程序接入 → 测试", "tasks": [
        {"id": "design", "role": "designer", "title": "游戏设计文档", "depends_on": [],
         "instructions": f"根据需求编写 GDD.md：{prompt}", "required_artifacts": ["GDD.md"]},
        {"id": "art", "role": art, "title": "美术资产", "depends_on": ["design"],
         "instructions": "按 GDD 资产清单制作资产并导入工程。"},
        {"id": "audio", "role": "sound_designer", "title": "音效设计与制作", "depends_on": ["design"],
         "instructions": "按 GDD 和当前引擎制作独立音频模块，复用真实本地音频资产或引擎支持的程序化合成。"
                         "在 AUDIO.md 记录实际产出、事件接口、音量/静音、暂停与重开处理，交给工程师接入；"
                         "用户要求静音时说明无声方案。", "required_artifacts": ["AUDIO.md"]},
        {"id": "build", "role": engineer, "title": "实现游戏", "depends_on": ["design", "art", "audio"],
         "instructions": "按 GDD 实现完整可玩的游戏，按 AUDIO.md 接入音效与静音控制，并通过引擎校验。"},
        {"id": "qa", "role": "qa", "title": "测试验收", "depends_on": ["build"],
         "instructions": "运行并对照 GDD 测试，提交测试结论。"}]}


MAX_PLAN_REVISIONS = 3


def _is_model_asset_request(prompt: str) -> bool:
    """Detect an asset/viewer request before applying the full game template.

    This is deliberately conservative: only explicit model/character terms trigger it,
    and game/玩法 terms keep the normal production workflow.
    """
    text = prompt.casefold()
    asset_terms = ("3d模型", "3d 模型", "3d 建模", "3d建模", "角色模型", "人物模型", "角色建模",
                   "人物建模", "模型资产", "建模资产", "参考图", "glb", "gltf")
    game_terms = ("小游戏", "完整游戏", "玩法", "关卡", "战斗", "敌人", "通关", "得分")
    return any(term in text for term in asset_terms) and not any(_positive_term(text, term) for term in game_terms)


def _positive_term(text: str, term: str) -> bool:
    """Match a term unless it is explicitly negated in the nearby Chinese text."""
    negative = ("不需要", "无需", "不要", "不含", "没有", "无")
    start = 0
    while (index := text.find(term, start)) != -1:
        prefix = text[max(0, index - 6):index]
        if not any(marker in prefix for marker in negative):
            return True
        start = index + len(term)
    return False


def _requires_reference_model(prompt: str) -> bool:
    text = prompt.casefold()
    return any(_positive_term(text, term) for term in
               ("高保真", "高精度", "真实glb", "真实 glb", "图生3d", "图生 3d", "image-to-3d", "生成式 3d", "生成式3d"))


def _is_html_viewer_request(prompt: str) -> bool:
    text = prompt.casefold()
    return any(term in text for term in ("html", "web", "网页", "three.js", "threejs", "浏览器"))


def _is_presentation_request(prompt: str) -> bool:
    text = prompt.casefold()
    game_terms = ("小游戏", "完整游戏", "网页游戏", "html游戏", "html 游戏", "玩法", "关卡", "战斗", "敌人", "通关", "得分")
    return (any(term in text for term in ("展示", "展厅", "查看器", "viewer", "落地页", "网站", "官网", "页面", "网页", "html"))
            and not any(_positive_term(text, term) for term in game_terms))


def _model_asset_plan(project: dict, prompt: str) -> dict:
    """Small, explicit plan for a model and an optional HTML viewer."""
    html_requested = project["engine"] == "web" and _is_html_viewer_request(prompt)
    tasks = [{
        "id": "model",
        "role": "modeler",
        "title": "参考图角色模型",
        "depends_on": [],
        "requires_capabilities": ["model3d"],
        "instructions": (
            "只制作用户要求的角色 3D 资产，不创建游戏、音效或 Blender 参数化低模。先 list_assets 找到用户参考图，"
            "优先调用 generate_3d_model 的 image_asset_id 生成带贴图的人形 GLB，完成后 review_model 并 import_asset。"
            "若 Tripo/Meshy/混元 3D 均未配置，必须明确报告阻塞并停止，不得用 box/cylinder 等基础体冒充参考图角色。"
        ),
    }]
    if html_requested:
        tasks.append({
            "id": "viewer",
            "role": "web_engineer",
            "title": "HTML 3D 展示",
            "depends_on": ["model"],
            "instructions": (
                "只实现 HTML/Three.js 的角色展示页：加载上游导入的 GLB，提供旋转、缩放、响应式相机与灯光。"
                "不得安排音频、完整游戏玩法或 Blender；若上游模型未交付，保留清晰错误状态并报告，不用方块占位物冒充成品。"
            ),
            "required_artifacts": ["index.html"],
        })
    return {
        "summary": "角色 3D 资产与网页展示（不含音效和完整游戏流程）",
        "tasks": tasks,
        "acceptance": {
            "goal": prompt[:2000],
            "scope": "presentation" if html_requested else "asset",
            "criteria": [
                {"id": "asset_source", "description": "模型使用参考图生成或导入真实角色 GLB",
                 "method": "source_review", "procedure": "检查模型任务实际读取参考图并调用生成式 3D 或导入真实 GLB；不得用基础体拼块代替。"},
                *([{"id": "html_viewer", "description": "HTML 页面加载真实角色模型并可交互查看",
                    "method": "source_review", "procedure": "检查 index.html 与 Three.js 入口加载上游 GLB，并提供旋转和缩放交互。"}]
                  if html_requested else []),
                {"id": "visual_quality", "description": "角色外观与用户参考图的相似度由人工确认",
                 "method": "human_review", "procedure": "人工对照参考图检查猫耳、发型、服装、斗篷、配色和面部细节。"},
            ],
        },
    }


def _workflow_plan(project: dict, prompt: str, steps: list[str], production_route: str = "auto") -> dict:
    """Build a small deterministic plan from explicit user-selected steps."""
    selected = set(steps)
    if production_route == "blender" and "viewer" in selected:
        selected.add("model")
    tasks = []
    if "design" in selected:
        tasks.append({"id": "design", "role": "designer", "title": "设计规格",
                      "depends_on": [], "instructions": f"根据需求写清展示或游戏规格、资产路径和验收项：{prompt}",
                      "required_artifacts": ["GDD.md"]})
    if "model" in selected:
        if production_route == "html":
            tasks.append(dict(id="model", role="web_engineer", title="HTML 程序化建模",
                              depends_on=["design"] if "design" in selected else [],
                              instructions="对照参考图用本地 Three.js 编写 src/model.js，导出 createModel() 返回可渲染的 Object3D。"
                                           "细化几何、曲面和材质，交接接口、尺寸与朝向；不调用外部建模服务。",
                              required_artifacts=["src/model.js"]))
        elif production_route == "blender":
            tasks.append(blender_model_task(depends_on=["design"] if "design" in selected else []))
        else:
            tasks.append({"id": "model", "role": "modeler", "title": "3D 模型资产",
                          "depends_on": ["design"] if "design" in selected else [],
                          "requires_capabilities": ["model3d"],
                          "instructions": "读取用户参考图并调用生成式 3D 服务生成真实 GLB；服务未配置时报告阻塞，不得用基础体冒充角色。"})
    if "viewer" in selected:
        viewer_deps = ["model"] if "model" in selected else (["design"] if "design" in selected else [])
        tasks.append({"id": "viewer", "role": "web_engineer", "title": "HTML 3D 展示",
                      "depends_on": viewer_deps,
                      "instructions": ("交付 HTML/Three.js 展示页，按需求提供旋转、缩放、光照与触控。"
                                       + ("复用 src/model.js 的 createModel()；若未安排建模步骤则自行编写程序化模型，不依赖 GLB。"
                                          if production_route == "html" else
                                          "加载 Blender 专家导入的 assets/models/scene.glb。" if production_route == "blender" else
                                          "复用已有 GLB；没有资产时用程序化模型并如实说明质量差距，不能仅交付缺失提示。")),
                      "required_artifacts": ["index.html"]})
    if "audio" in selected:
        tasks.append({"id": "audio", "role": "sound_designer", "title": "音频模块",
                      "depends_on": ["design"] if "design" in selected else [],
                      "instructions": "按需求制作可选音频模块；用户未要求声音时不应选择此项。",
                      "required_artifacts": ["AUDIO.md"]})
    scope = "presentation" if "viewer" in selected else "asset"
    criteria = []
    for task in tasks:
        if task["id"] == "design":
            criteria.append({"id": "design_artifact", "description": "设计规格已写入工程", "method": "source_review",
                             "procedure": "读取 GDD.md，确认包含本次需求的范围、资产和验收说明。"})
        elif task["id"] == "model":
            criteria.append(blender_criterion() if production_route == "blender" else
                            {"id": "model_artifact", "description": "模型已按所选方式实际交付", "method": "source_review",
                             "procedure": ("读取 src/model.js，核验真实几何与材质构造、createModel() 接口及参考图细节。"
                                           if production_route == "html" else
                                           "检查真实参考图与生成的 GLB；仅报告服务缺失不算交付。")})
        elif task["id"] == "viewer":
            criteria.append({"id": "viewer_artifact", "description": "HTML 展示页已交付", "method": "source_review",
                             "procedure": "读取 index.html 及其入口文件，确认页面包含模型加载、旋转、缩放和灯光控制。"})
        elif task["id"] == "audio":
            criteria.append({"id": "audio_artifact", "description": "音频模块已交付", "method": "source_review",
                             "procedure": "读取 AUDIO.md 和音频入口，确认事件接口与静音降级说明。"})
    acceptance = {"goal": prompt[:2000], "scope": scope, "criteria": criteria}
    if "viewer" in selected and project["engine"] == "web":
        checks = direct_plan(project, prompt, presentation=True, production_route=production_route)["acceptance"]
        known = {c["id"] for c in criteria}
        criteria.extend(c for c in checks["criteria"] if c["id"] not in known)
        acceptance["web_coverage"] = checks["web_coverage"]
    return {"summary": "按用户选择的制作流程执行：" + "、".join(t["title"] for t in tasks),
            "tasks": tasks, "acceptance": acceptance}


class Team:
    def __init__(self, services):
        self._inboxes = {}
        self.services = services
        self.active: dict[str, asyncio.Task] = {}
        self.runs: dict[str, dict] = {}
        self._terminal_runs: OrderedDict[str, None] = OrderedDict()
        self._project_locks: dict[str, asyncio.Lock] = {}
        self._leases: dict[str, RunLease] = {}
        self._budgets: dict[str, RunTokenBudget] = {}
        self._task_worker = TaskWorker(services.model, registry)
        self._stopping = False
        self._decisions: dict[str, asyncio.Future] = {}
        self.services.storage.recover_interrupted_runs()
        from ..submissions import TaskGateway
        self.gateway = TaskGateway(services, self)

    # ---- lifecycle ------------------------------------------------------------------------------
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
              development_team: dict | None = None, conversation_id: str | None = None) -> dict:
        if permission_mode not in {"ask", "auto", "full"}:
            raise ValueError("权限模式须为 ask、auto 或 full")
        if permission_mode == "full" and not full_access_confirmed:
            raise ValueError("启用完全访问前必须明确确认本机文件与命令执行风险")
        project = self.services.storage.get_project(pid)
        creation_stage = creation_stage if creation_stage is not None else (None if character_stage else project.get("creation_stage"))
        if creation_stage is not None and creation_stage not in STAGES:
            raise ValueError("请选择有效的创作阶段")
        brief = ValidationBrief.model_validate(validation_brief).model_dump() if validation_brief is not None else None
        feedback = None
        if feedback_id:
            ensure_idle(self.services.storage, pid)
            feedback = resolve_feedback(self.services.storage, pid, feedback_id)
        production_route = production_route or project.get("production_route", "auto")
        if production_route not in {"auto", "html", "blender"}:
            raise ValueError("制作方式须为 auto、html 或 blender")
        if production_route == "html" and project["engine"] != "web":
            raise ValueError("HTML 程序化制作仅支持 Web 项目")
        if mode == "expert" and ((production_route == "html" and role == "modeler") or
                                 (production_route == "blender" and role != "modeler")):
            raise ValueError("指定专家与制作方式不兼容：HTML 请选网页工程师，Blender 请选 3D 建模师或自动安排")
        if mode not in {"auto", "team", "expert"}:
            raise ValueError("制作模式须为 auto、team 或 expert")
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
        production = quality_snapshot(selected_quality, self.services.settings, stage=creation_stage)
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
        if profile and production_route != "auto":
            required = "web_engineer" if production_route == "html" else "modeler"
            if required not in {member["role"] for member in profile["members"]}:
                raise ValueError(f"所选制作方式需要专家团包含 {required}")
        if profile and project["engine"] == "web" and not any(m["role"] == "playtester" for m in profile["members"]):
            profile = {**profile, "members": [*profile["members"], {"role": "playtester", "instructions": ""}]}
        if profile and profile["skill_ids"]:
            skill_ids = list(dict.fromkeys([*profile["skill_ids"], *(skill_ids or [])]))
        harness = harness_snapshot if harness_snapshot is not None else self.services.load_harness(harness_id)
        if harness.id != harness_id:
            raise ValueError("指定的 harness id 与冻结快照不一致")
        role_scope = {"harness": harness.to_dict()}
        if mode == "expert":
            if role not in harness.roles:
                raise ValueError(f"未知的专家：{role}")
            role = self._fit_role(role, project, role_scope)
        context = self.services.context_snapshot(project, prompt, skill_ids,
                                                 role=role if mode == "expert" else None, knowledge_enabled=knowledge_enabled)
        if profile:
            context["team"] = profile
        run = dict(id=identity or new_id("run"), project_id=pid, prompt=prompt, mode=mode, role=role, status="queued",
                   skill_ids=list(dict.fromkeys(skill_ids)) if skill_ids is not None else None,
                   team_id=team_id, quality=selected_quality, goal_mode=bool(goal_mode), attachments=attached,
                   knowledge_enabled=knowledge_enabled, workflow=workflow, permission_mode=permission_mode,
                   production_route=production_route,
                   workflow_steps=list(workflow_steps or []),
                   plan_summary="", tasks=[], notes=[], replans=[], summary="", error="", created_at=now(), finished_at=None,
                   usage={"prompt_tokens": 0, "completion_tokens": 0})
        run["context"] = context
        if permission_mode == "full":
            # The high-risk grant is a run-level fact, separate from tool-call approvals.
            # Keep its origin visible in the permission audit without storing prompts or secrets.
            run["full_access_confirmation"] = dict(confirmed=True, at=now(),
                                                    channel=(submission or {}).get("channel") or "direct",
                                                    request_id=(submission or {}).get("request_id"))
        if character_stage:
            run["character_stage"] = dict(character_stage)
        if creation_stage is not None or brief is not None or feedback is not None:
            run.update(creation_stage=creation_stage, validation_brief=brief,
                       feedback_id=feedback_id, iteration_feedback=feedback)
        run.update(harness=harness.to_dict(), harness_id=harness.id, harness_sha=harness.sha256,
                   runtime_sha=runtime_fingerprint(), tool_schema_sha=harness_digest(registry.specs(registry.names())))
        if canvas_plan:
            run["canvas_plan"] = canvas_plan
            run["plan_summary"] = str(canvas_plan.get("summary") or "")
        if canvas:
            run["canvas"] = canvas
        self.services.storage.conversations.bind(run, conversation_id)
        project_updates = dict(production_route=production_route)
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
        run["runtime_settings"] = self.services.settings.section("agent")
        if brief and brief.get("max_tokens"):
            configured = int(run["runtime_settings"].get("max_run_tokens", 0) or 0)
            run["runtime_settings"]["max_run_tokens"] = min(configured, brief["max_tokens"]) if configured else brief["max_tokens"]
        run["steering"] = []
        run.update(runtime_version=1, phase="plan", resume_count=0, session_usage={}, recovery={"replans": 0, "fixes": 0})
        if project["engine"] == "web":
            run["production"] = production
            if mode == "team":
                run["playtest_version"] = 1
        self._leases[run["id"]] = RunLease(rollout_dir(self.services.storage, pid, run["id"]))
        self.runs[run["id"]] = run
        try:
            self._set_status(run, "queued")
            self.active[run["id"]] = asyncio.create_task(self._execute(run), name=run["id"])
        except BaseException:
            self._leases.pop(run["id"]).close()
            self.runs.pop(run["id"], None)
            raise
        return run

    def get(self, rid: str) -> dict:
        if rid in self._terminal_runs:
            self._terminal_runs.move_to_end(rid)
        return self.runs.get(rid) or self.services.storage.find_run(rid)

    def _cache_terminal(self, run: dict) -> None:
        """Called only after the final snapshot committed and ownership was released."""
        if run["status"] not in {"completed", "incomplete", "failed", "cancelled"}:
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

    def steer(self, rid: str, text: str, request_id: str, *, visual_decision=None, target_task_id=None) -> dict:
        run = self.get(rid)
        items = run.setdefault("steering", [])
        previous = next((item for item in items if item["id"] == request_id), None)
        if previous:
            if (previous["text"] != text or previous.get("visual_decision_input") != visual_decision
                    or previous.get("target_task_id") != target_task_id):
                raise ValueError("该发送标识已用于其他指令，请重新发送。")
            return previous
        task = self.active.get(rid)
        if run.get("status") == "awaiting_approval":
            raise ValueError("计划正在等待确认，请在计划卡片中填写修改意见。")
        if not task or task.done() or run["status"] not in {"queued", "planning", "running"}:
            raise ValueError("本次运行已停止或等待恢复，请恢复运行或发起新任务。")
        if not text.strip() or len(text) > 4000:
            raise ValueError("补充要求须为 1–4000 字。")
        if target_task_id is not None:
            target = next((entry for entry in run["tasks"] if entry["id"] == target_task_id and not entry.get("superseded")), None)
            if not target or target["status"] not in {"pending", "running"}:
                raise ValueError("只能向本次运行中尚未完成的任务补充要求。")
        active_items = [item for item in items if item.get("status") != "withdrawn"]
        if len(active_items) >= 20 or sum(len(item["text"]) for item in active_items) + len(text) > 32000:
            raise ValueError("本次运行的补充要求已达上限，请等待结束后发起新任务。")
        item = dict(id=request_id, seq=len(items) + 1, text=text, created_at=now(), status="queued", tasks=[])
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
        from .inbox import RunInbox
        inbox = self._inboxes.get(run["id"])
        if inbox is None or inbox.run is not run:
            inbox = self._inboxes[run["id"]] = RunInbox(run)
        return inbox

    def update_steering(self, rid: str, sid: str, text: str) -> dict:
        run = self.get(rid)
        task = self.active.get(rid)
        if not task or task.done() or run["status"] not in {"queued", "planning", "running"}:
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
        old_text = item["text"]
        item["text"] = text
        item["updated_at"] = now()
        try:
            self._save(run)
        except BaseException:
            item["text"] = old_text
            item.pop("updated_at", None)
            raise
        self._emit(run, "run.steering", {"items": items})
        return item

    def withdraw_steering(self, rid: str, sid: str) -> dict:
        run = self.get(rid)
        task = self.active.get(rid)
        if not task or task.done() or run["status"] not in {"queued", "planning", "running"}:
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
            if run.get("runtime_version") is not None and run["status"] in {"queued", "planning", "running", "awaiting_approval", "interrupted"}:
                try:
                    self.resume(run["id"])
                except RecoveryRequired:
                    pass  # Another live process owns the run; do not change its snapshot.

    def resume(self, rid: str, resolutions: list[dict] = (), *, max_run_tokens: int | None = None,
               stage_tokens: dict[str, int] | None = None) -> dict:
        stage_tokens = stage_tokens or {}
        if rid in self.active:
            raise RecoveryRequired("本次运行正在执行。")
        initial = self.services.storage.find_run(rid, include_events=False)
        lease = RunLease(rollout_dir(self.services.storage, initial["project_id"], rid))
        try:
            run = self.services.storage.find_run(rid)
            if run["status"] not in {"queued", "planning", "running", "awaiting_approval", "interrupted"}:
                raise RecoveryRequired("只能恢复被中断的运行。")
            self.services.bus.restore(rid, run.get("events", []))
            self.runs[rid] = run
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
            receipts_restored = self._inbox(run).restore_receipts(journals)
            pending = [item for journal in journals for item in journal.pending(registry)]
            known = {(item["session_id"], item["key"]) for item in pending}
            by_pending = {(item["session_id"], item["key"]): item for item in pending}
            supplied = [(item["session_id"], item["key"]) for item in resolutions]
            if len(set(supplied)) != len(supplied) or any(key not in known for key in supplied) or any(
                    item["decision"] not in {"retry", "skip", "answer", "reconnect"} for item in resolutions):
                raise RecoveryRequired("待核对调用已改变，请刷新运行详情后重试。")
            for item in resolutions:
                value = str(item.get("value") or "").strip()
                if item["decision"] == "reconnect" and not by_pending[(item["session_id"], item["key"])].get("resumable"):
                    raise RecoveryRequired("此调用没有完整且受支持的远程回执，不能自动接回。")
                if item["decision"] == "answer":
                    if by_pending[(item["session_id"], item["key"])]["tool"] != "ask_user" or not value:
                        raise RecoveryRequired("只有待回答的问题可以提交回答，且回答不能为空。")
                elif value:
                    raise RecoveryRequired("接回、重试或跳过不需要回答内容。")
            by_session = {j.identity["session_id"]: j for j in journals}
            # Explicit skip/retry choices win; otherwise reconnect known paid work on resume/startup.
            resolutions = [*resolutions, *(dict(session_id=item["session_id"], key=item["key"], decision="reconnect")
                for item in pending if item.get("resumable") and (item["session_id"], item["key"]) not in supplied)]
            for item in resolutions:
                by_session[item["session_id"]].resolve(item["key"], item["decision"], item.get("value", ""))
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
                    for key in ("skill_loads", "skill_reference_reads", "knowledge_reads"):
                        if loads := event["data"].get("state", {}).get(key):
                            merge_notes(run.setdefault(key, []), loads)
            if pending:
                run["error"] = "中断时有工具执行结果未确认，请核对后继续。"
                self._set_status(run, "interrupted")
                return run
            for task in run["tasks"]:
                if task["status"] == "running":
                    task.update(status="pending", finished_at=None)
            run.update(error="", finished_at=None, resume_count=run.get("resume_count", 0) + 1)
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

    def _journals(self, run):
        root = rollout_dir(self.services.storage, run["project_id"], run["id"])
        journals = [SessionJournal.existing(path) for path in sorted(root.glob("*.jsonl"))]
        for journal in journals:
            if journal.identity["project_id"] != run["project_id"] or journal.identity["run_id"] != run["id"]:
                raise JournalError("执行日志不属于当前运行。")
            if not journal.latest("checkpoint"):
                raise JournalError("执行日志缺少检查点，不能从头重放。")
        return journals

    @staticmethod
    def _cancel_tasks(run):
        for task in run["tasks"]:
            if task["status"] in {"pending", "running"}:
                task.update(status="cancelled", finished_at=now())
            for child in task.get("subagents", []):
                if child["status"] in {"pending", "running"}:
                    child.update(status="cancelled", termination_reason="cancelled", finished_at=now())

    # ---- execution ------------------------------------------------------------------------------
    async def _execute(self, run: dict) -> None:
        pid = run["project_id"]
        project_lock = self._project_locks.setdefault(pid, asyncio.Lock())
        acquired = False
        project_lease = None
        persisted = False
        try:
            # Runs share one game directory; only tasks within the same run may overlap.
            await project_lock.acquire()
            acquired = True
            project_lease = RunLease(self.services.storage.project_dir(pid) / "runtime" / "project")
            self.services.storage.history.recover_restore(pid)
            if run.get("iteration_feedback") and not run.get("base_version_id"):
                # A queued task must not apply feedback to a version changed before execution.
                resolve_feedback(self.services.storage, pid, run["iteration_feedback"]["id"])
            if not run.get("base_version_id"):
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
                run.setdefault("context", {})["project_memories"] = (
                    self.services.storage.memory.retrieve(pid, run["prompt"])
                    if self.services.settings.get("memory.enabled", True) else [])
                self._save(run)
            self._budget(run)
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
        except (RecoveryRequired, JournalError) as error:
            run["error"] = str(error)
            if isinstance(error, RunBudgetPause):
                run["pause_reason"] = "run_token_budget"
                self._emit(run, "run.budget", {**self._budgets[run["id"]].snapshot(), "action": "paused",
                                               "message": str(error)})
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
                    self._record_version(run)
                    try:
                        if self.services.settings.get("memory.enabled", True):
                            self.services.storage.memory.collect(run)
                            self.services.bus.publish("project.memory", pid, {})
                    except (OSError, ValueError, KeyError) as error:
                        run["memory_error"] = str(error)
                        self._emit(run, "log", {"level": "error", "message": "项目记忆保存失败：" + str(error)})
                persisted = self._save(run)
            finally:
                if project_lease:
                    project_lease.close()
                if acquired:
                    project_lock.release()
                self.active.pop(run["id"], None)
                self._inboxes.pop(run["id"], None)
                self._budgets.pop(run["id"], None)
                if lease := self._leases.pop(run["id"], None):
                    lease.close()
                if persisted:
                    self._cache_terminal(run)
            self.services.refresh_preview(pid)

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
        self.services.ensure_scaffold(pid)
        project = self.services.storage.get_project(pid)
        if run["phase"] == "plan":
            if canvas_plan := run.get("canvas_plan"):
                run["plan_summary"] = str(canvas_plan.get("summary") or "")
                if run.get("review_plan"):
                    run.update(proposal=dict(plan=canvas_plan, round=1, history=[]), phase="review")
                    self._save(run)
                else:
                    self._adopt_plan(run, project, canvas_plan)
            elif run["mode"] == "expert":
                run.update(tasks=[self._task("task", run["role"], run["prompt"][:60], run["prompt"])], phase="tasks")
                if run.get("production_route") == "blender" and run["role"] == "modeler":
                    run["tasks"][0]["requires_capabilities"] = ["blender"]
                self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
            else:
                self._set_status(run, "planning")
                plan = await self._plan(run, project)
                if run.get("review_plan"):
                    run.update(proposal=dict(plan=plan, round=1, history=[]), phase="review")
                    self._save(run)
                else:
                    self._adopt_plan(run, project, plan)
        if run["phase"] == "review":
            self._adopt_plan(run, project, await self._review_plan(run, project))
        self._set_status(run, "running")
        while True:
            if run["phase"] == "tasks":
                await self._run_tasks(run)
                if run["mode"] == "team" and not self._pending_steering(run):
                    await self._recover(run, project)
                if self._pending_steering(run):
                    await self._apply_steering(run, project)
                    continue
                run["phase"] = "summary"
                self._save(run)
            _, run["error"] = self._delivery_state(run)
            run["summary"] = await self._summarize(run, project)
            # Even input arriving during the final answer must become actual work.
            if self._pending_steering(run):
                await self._apply_steering(run, project)
                continue
            status, run["error"] = self._delivery_state(run)
            if status != "completed":
                label = "失败" if status == "failed" else "未完成"
                run["summary"] = f"本次运行{label}：{run['error']}\n\n{run['summary']}"
            self._set_status(run, status)
            break

    async def _apply_steering(self, run, project):
        self._escalate_route(run, "用户追加了要求，重新评估范围并安排后续任务")
        pending = self._pending_steering(run)
        revision = pending[-1]["seq"]
        active = self._active_tasks(run)
        done = [t["id"] for t in active if t["status"] == "completed"]
        instructions = ("请在已有成果上落实用户补充要求，先检查当前文件和完成记录；"
                        "已经满足的部分只需核对，不要重复制作。保留原始目标，冲突以最新要求为准。\n" +
                        "\n".join(f"[{item['seq']}] " +
                                  (f"[仅针对任务 {item['target_task_id']}] " if item.get("target_task_id") else "") +
                                  item["text"] for item in pending))
        plan = None
        if run["mode"] == "team":
            self._set_status(run, "planning")
            role = self._roles(run)["producer"]
            ctx = self._ctx(run, None, role.id, session_id=f"steer:{revision}")
            ctx.state["recovery"] = {"done": done, "taken": [t["id"] for t in run["tasks"]]}
            agent = Agent(role, self.services.model, registry, ctx, system=self._system(role, project, run),
                          max_steps=8, stop_tools=frozenset({"submit_plan"}))
            brief = (f"原始需求：{run['prompt']}\n{instructions}\n"
                     "请调用 submit_plan，为补充要求和仍未完成的工作新增任务，使用新的 id。"
                     "已经完成的任务保持记录，只有需要修改时才安排增量工作；完成后必须重新验收。\n"
                     f"可依赖的已完成任务：{', '.join(done) or '无'}\n任务现状：\n" +
                     "\n".join(f"- {t['id']} ({t['role']}) [{t['status']}] {t['title']}: "
                               f"{(t['result'] or t['error'])[:PROGRESS_LIMIT]}" for t in active))
            result = await agent.run(brief)
            self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
            plan = ctx.state.get("plan")
        if plan:
            if run.get("acceptance_version") and plan.get("acceptance"):
                self._set_acceptance(run, plan["acceptance"], steering_revision=revision)
            tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        else:
            if run.get("acceptance_version"):
                # No revised plan means the new request has not been given verifiable
                # acceptance. Preserve it explicitly rather than pass the old contract.
                contract = json.loads(json.dumps(run["acceptance"]))
                contract["criteria"].append(dict(id=f"steering_{revision}", description="补充要求尚未形成验收清单",
                    method="human_review", procedure=instructions[:1000], required=True, regression=False))
                self._set_acceptance(run, contract, steering_revision=revision)
            owner = run["role"] if run["mode"] == "expert" else engineer_for(project["engine"])
            tasks = [self._task(self._unique_id(run["tasks"], f"steer{revision}"), owner, "落实补充要求",
                                instructions + "\n同时检查并完成原任务尚未完成的部分。")]
            if run.get("production_route") == "blender" and owner == "modeler":
                tasks[0]["requires_capabilities"] = ["blender"]
        for task in active:
            if task["status"] != "completed":
                task["superseded"] = True
        if run["mode"] == "team":
            run["final_qa_id"] = self._ensure_final_qa(tasks, run["tasks"])
            self._ensure_playtest(run, tasks, run["tasks"])
        run["tasks"].extend(tasks)
        check_graph(run["tasks"])
        for item in pending:
            item.update(status="scheduled", tasks=[t["id"] for t in tasks])
        run.update(phase="tasks", summary="", error="")
        self._set_status(run, "running")  # Tasks and queue cursor are one durable snapshot.
        self._emit(run, "run.steering", {"items": run["steering"]})
        self._emit(run, "plan.created", {"summary": "已安排用户补充要求", "tasks": run["tasks"]})

    def _ensure_web_polish(self, run: dict, tasks: list[dict]) -> None:
        """Serialize a dedicated polish pass before final QA, including custom team plans."""
        if run.get("routing", {}).get("strategy") == "focused":
            return  # The single maker owns the requested polish; verification remains mandatory.
        if not run.get("production", {}).get("polish") or not any(t["role"] == "web_engineer" for t in tasks):
            return
        if run.get("acceptance", {}).get("scope") in {"asset", "presentation"}:
            return
        final = next(t for t in tasks if t["id"] == run["final_qa_id"])
        polish = self._task(self._unique_id(tasks, "web_polish"), "web_engineer", "高质量体验打磨",
                            "按本次固定验收清单的范围在已有游戏上进行独立打磨，先读 GDD 和实现。"
                            "增量任务聚焦所修改的体验及相关回归，不扩大为整款游戏改造。按范围检查玩法与数值节奏、统一视觉层级、操作/命中/结算反馈、音效开关、"
                            "手机触控与安全区、暂停恢复、重复重开及性能。修复缺项，避免只改标题或文字。"
                            "完成后实际调用 engine_validate、engine_run 并读取错误，向 QA 交接已检查与未实测事项。",
                            final["depends_on"])
        tasks.insert(tasks.index(final), polish)
        final["depends_on"] = [polish["id"]]
        check_graph(tasks)

    def _ensure_playtest(self, run: dict, tasks: list[dict], taken: list[dict] = ()) -> None:
        if not run.get("playtest_version"):
            return
        final = next(task for task in tasks if task["id"] == run["final_qa_id"])
        by_id = {task["id"]: task for task in tasks}
        if len(final["depends_on"]) == 1:
            existing = by_id.get(final["depends_on"][0])
            if existing and existing["role"] == "playtester":
                ancestors, pending = set(), list(existing["depends_on"])
                while pending:
                    dependency = pending.pop()
                    if dependency not in ancestors:
                        ancestors.add(dependency)
                        pending.extend(by_id[dependency]["depends_on"] if dependency in by_id else [])
                if set(by_id) - {final["id"], existing["id"]} <= ancestors:
                    run["final_playtest_id"] = existing["id"]
                    return
        title = "页面交互与显示检查" if run.get("acceptance", {}).get("scope") == "presentation" else "玩家体验与实际试玩"
        task = self._task(self._unique_id([*taken, *tasks], "playtest"), "playtester", title,
            "阅读用户需求、固定验收清单与相关源码，用 play_game 实际操作清单要求的设备和流程；"
            "没有清单的旧任务检查桌面/手机开始、控制、进展、结算与重开。每项 playtest 断言填写对应 criterion_id。"
            "用 review_playtest 检查实际截图，最后提交 report_experience。已有体验问题时按原复现步骤回归。"
            "未实际操作、没有状态证据或存在必需功能问题时不得通过；主观建议与未验证项分别记录。",
            final["depends_on"])
        tasks.insert(tasks.index(final), task)
        final["depends_on"] = [task["id"]]
        run["final_playtest_id"] = task["id"]

    def _ensure_final_qa(self, tasks: list[dict], taken: list[dict] = ()) -> str:
        """Reuse a QA task only when it transitively follows every other task. Dependencies outside `tasks`
        (completed work referenced by a recovery plan) are already satisfied."""
        by_id = {t["id"]: t for t in tasks}

        def ancestors(task_id: str) -> set[str]:
            found: set[str] = set()
            pending = list(by_id[task_id]["depends_on"])
            while pending:
                dependency = pending.pop()
                if dependency not in found:
                    found.add(dependency)
                    pending.extend(by_id[dependency]["depends_on"] if dependency in by_id else [])
            return found

        for task in reversed(tasks):
            if task["role"] == "qa" and set(by_id) - {task["id"]} <= ancestors(task["id"]):
                return task["id"]
        task_id = self._unique_id([*taken, *tasks], "final_qa")
        tasks.append(self._task(task_id, "qa", "最终交付验收",
                                "按固定验收清单逐项验收本次制作成果；游戏/增量实际调用 engine_validate 和 engine_run，"
                                "独立资产/演出执行清单所需检查。对照用户需求与相关设计文件，"
                                "最后调用 report_qa。未能运行、存在错误或需求未实现时不得标记通过。", list(by_id)))
        return task_id

    def _set_acceptance(self, run, contract, *, steering_revision=0):
        from ..visual import bind_visual_targets
        contract = normalize_contract(contract, self.services.storage.get_project(run["project_id"])["engine"])
        contract = bind_visual_targets(self.services.storage, run["project_id"], contract)
        if run.get("acceptance") == contract:
            return
        if previous := run.get("acceptance"):
            run.setdefault("acceptance_history", []).append(dict(contract=previous, steering_revision=steering_revision))
        run["acceptance"] = contract
        if self.services.storage.get_project(run["project_id"])["engine"] == "web":
            if contract.get("web_coverage"):
                run["playtest_version"] = 1
            else:
                run.pop("playtest_version", None)
                run.pop("final_playtest_id", None)
        self._save(run)
        self._emit(run, "acceptance.updated", {"acceptance": contract, "acceptance_history": run.get("acceptance_history", [])})

    @staticmethod
    def _unique_id(tasks: list[dict], base: str) -> str:
        known = {t["id"] for t in tasks}
        candidate, suffix = base, 1
        while candidate in known:
            candidate = f"{base}_{suffix}"
            suffix += 1
        return candidate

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
            status = "failed" if any(t["status"] == "failed" for t in unfinished) else "incomplete"
            return status, "任务未全部成功：" + "；".join(f"{t['title']}（{t['error'] or t['status']}）" for t in unfinished)
        for task in active:
            missing = self._missing_artifacts(run, task)
            if missing:
                return "incomplete", "缺少必要产出：" + ", ".join(missing)
        if findings := peer_findings(run, self.services.storage):
            return "incomplete", "交叉复核尚有未闭环问题：" + "；".join(item["detail"] for item in findings)
        if run.get("production_route") == "blender" and run.get("blender_required"):
            if not any(t["status"] == "completed" and t.get("blender_artifacts") for t in run["tasks"]):
                return "incomplete", "所选 Blender 路线缺少成功的实际建模或导出记录"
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
        if run["mode"] == "team":
            qa_tasks = [t for t in qa_tasks if t["id"] == run.get("final_qa_id")]
            if not qa_tasks:
                return "incomplete", "缺少最终 QA 验收"
        for task in qa_tasks:
            verdict = task.get("qa")
            if not verdict or not verdict.get("passed"):
                return "incomplete", "QA 验收未通过：" + (verdict.get("summary", "") if verdict else "未提交测试报告")
            revision = self.services.storage.game_revision(run["project_id"])
            checks = verdict.get("checks", {})
            if any(not checks.get(action, {}).get("ok") or checks[action].get("revision") != revision
                   for action in engine_actions(run.get("acceptance"))):
                return "incomplete", "QA 缺少当前工程版本的校验或运行通过记录，请重新验收"
            if error := acceptance_error(run.get("acceptance"), verdict, revision):
                return "incomplete", error
        return "completed", ""

    async def _plan(self, run: dict, project: dict, *, feedback: str = "", round_no: int = 1,
                    previous: dict | None = None, complex_retry: bool = False) -> dict:
        role = self._roles(run)["producer"]
        automatic = run.get("requested_mode") == "auto"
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
        if not previous and run.get("production_route", "auto") != "auto":
            route = run["production_route"]
            presentation = _is_presentation_request(run["prompt"])
            if project["engine"] == "web" and (run.get("workflow") != "default" or presentation):
                self._set_route(run, "focused" if route == "html" else "team", "按用户锁定的制作方式执行")
                return direct_plan(project, run["prompt"], presentation=presentation, production_route=route)
            if _is_model_asset_request(run["prompt"]):
                plan = _workflow_plan(project, run["prompt"], ["model"], route)
            else:
                plan = default_plan(project, run["prompt"])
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
            plan = default_plan(project, run["prompt"])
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
        if (not previous and not run.get("team_id") and project["engine"] == "web"
                and _is_presentation_request(run["prompt"]) and not _requires_reference_model(run["prompt"])):
            self._set_route(run, "focused", "纯展示需求直接制作网页，可复用模型或采用程序化建模")
            return direct_plan(project, run["prompt"], presentation=True)
        if automatic and not previous and _is_model_asset_request(run["prompt"]):
            plan = _model_asset_plan(project, run["prompt"])
            self._set_route(run, "team", "明确的角色资产/HTML 展示请求，使用窄范围资产流程")
            return plan
        # Every revision is a new session, so restart recovery never replays an older plan.
        session_id = "plan" if round_no == 1 else f"plan:r{round_no}"
        ctx = self._ctx(run, None, role.id, session_id=session_id + (":complex" if complex_retry else ""))
        ctx.state["plan_review"] = bool(run.get("review_plan"))
        agent = Agent(role, self.services.model, registry, ctx, system=self._system(role, project, run),
                      max_steps=8, stop_tools=frozenset({"submit_plan"}),
                      model_purpose="routing" if automatic and not complex_retry else "task")
        brief = (f"用户需求：{run['prompt']}\n\n项目：{project['name']}（引擎 {project['engine']}，{project['dimension'].upper()}）\n"
                 f"项目描述：{project.get('description') or '无'}\n先 read_project 并阅读相关现有文件，制定计划并调用 submit_plan。"
                 "acceptance 必须说明本次目标、已有行为的回归项和具体验证方法。局部修改不要规划为重做整个游戏。"
                 "若用户只要求角色/道具/模型资产或 HTML 3D 展示，不得扩展成完整游戏，不得无依据安排音效、动作、特效或试玩；"
                 "严格遵循用户锁定的制作方式；自动方式下才可按能力选择生成式 3D。不能用基础体低模冒充高保真角色。")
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
        if not plan and automatic:
            primary = self.services.model_name(role.id, "routing") or self.services.settings.get("llm.model")
            stronger = self.services.settings.get("llm.task_models.complex", "").strip()
            if not complex_retry and result.termination_reason in CAPACITY_FAILURES and stronger and stronger != primary:
                self._set_route(run, "team", "初始规划未提交有效计划，使用复杂制作模型重试一次", escalated=True)
                return await self._plan(run, project, feedback=feedback, round_no=round_no,
                                        previous=previous, complex_retry=True)
            # An unavailable router or an invalid contract is not permission to start
            # a guessed production plan. Credentials/quota/policy failures never switch models.
            raise LLMError(result.text or "自动规划未提交有效的任务与验收清单", code=result.termination_reason)
        if not plan:
            self._emit(run, "log", {"level": "warning", "message": "制作人未提交计划，使用默认流程"})
            plan = (await self._plan(run, project) if run.get("production_route", "auto") != "auto"
                    else default_plan(project, run["prompt"]))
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

    def _has_configured_model3d(self) -> bool:
        """Return whether a real generative model backend is configured for this run."""
        from ..providers import model3d as model3d_providers

        # The local Hunyuan provider has a default URL, but that does not mean
        # its server is running. Treat it as available only when explicitly selected.
        default = self.services.settings.get("model3d.default")
        if default == "hunyuan3d_local":
            provider = model3d_providers.PROVIDERS[default]
            return provider(self.services.settings.get(f"model3d.{default}", {})).configured()
        for provider_id in ("tripo", "meshy"):
            provider = model3d_providers.PROVIDERS[provider_id]
            if provider(self.services.settings.get(f"model3d.{provider_id}", {})).configured():
                return True
        return False

    def _escalate_route(self, run, reason):
        if run.get("routing", {}).get("strategy") == "focused":
            self._set_route(run, "team", reason, escalated=True)

    def _adopt_plan(self, run: dict, project: dict, plan: dict) -> None:
        run["plan_summary"] = plan["summary"]
        if run.get("acceptance_version"):
            self._set_acceptance(run, plan.get("acceptance") or fallback_contract(run["prompt"], project["engine"]))
        tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        if run.get("production_route") == "blender" and any(t["role"] == "modeler" for t in tasks):
            run["blender_required"] = True
        check_graph(tasks)
        run["final_qa_id"] = self._ensure_final_qa(tasks)
        self._ensure_web_polish(run, tasks)
        self._ensure_playtest(run, tasks)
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

    async def _run_tasks(self, run: dict) -> None:
        """Only pending tasks start; tasks finished in earlier rounds just satisfy dependencies."""
        if schedule_reviews(self, run):
            check_graph(run["tasks"])
            self._emit(run, "plan.created", {"summary": "已安排针对性专家交叉复核", "tasks": run["tasks"]})
            self._save(run)
        limit = int(self.services.settings.get("concurrency.tasks", 2))
        await execute(run["tasks"], lambda task: self._work(run, task), limit=limit,
                      on_change=lambda task: self._task_changed(run, task), preserve_on_cancel=True,
                       duration=lambda task: self._expected_duration(task, run))

    def _expected_duration(self, task: dict, run: dict | None = None) -> int:
        """Rank by the slowest generation tool the role can use; plain reasoning roles rank 0."""
        role = self._roles(run).get(task["role"])
        return max((SLOW_TOOLS.get(tool, 0) for tool in role.tools), default=0) if role else 0

    async def _work(self, run: dict, task: dict) -> None:
        spec = TaskSpec.from_mapping(task)
        require_task_approval(self.services.storage, run, task)
        ctx = self._ctx(run, spec.id, spec.role)
        try:
            outcome = await dispatch_hook(ctx, "task_start", status=task["status"], title=task["title"])
            require_hook(outcome)
            remember_notes(ctx, outcome)
            await self._work_impl(run, task, ctx, spec)
        except HookBlocked as error:
            task.update(status="incomplete", termination_reason="hook_blocked", error=str(error), finished_at=now())
            self._task_changed(run, task)
        finally:
            await dispatch_hook(ctx, "task_end", status=task["status"], termination_reason=task.get("termination_reason", ""))

    async def _work_impl(self, run: dict, task: dict, ctx: ToolContext, spec: TaskSpec | None = None) -> None:
        spec = spec or TaskSpec.from_mapping(task)
        if task.get("review_pending"):
            require_task_approval(self.services.storage, run, task, after=True)
            task.update(status="completed", review_pending=False)
            self._task_changed(run, task)
            return
        project = self.services.storage.get_project(run["project_id"])
        route = run.get("production_route", "auto")
        if error := route_task_error(route, task):
            task.update(status="incomplete", termination_reason="production_route_conflict", error=error,
                        result=error, finished_at=now())
            self._task_changed(run, task)
            return
        role = self._roles(run)[task["role"]]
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
        task["started_at"] = task.get("started_at") or now()
        missing = [name for name in task.get("requires_capabilities", []) if not self._capability_available(name)]
        if missing:
            reason = "未配置必需能力：" + "、".join(CAPABILITY_LABELS.get(name, name) for name in missing)
            can_skip = (task.get("optional") and task["role"] in {"artist", "modeler", "sound_designer"}
                        and bool(task.get("fallback", "").strip()))
            task.update(status="skipped" if can_skip else "incomplete", termination_reason="capability_unavailable",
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
            from ..visual import pending_visual_obligations
            if "visual_obligations" not in task:
                task["visual_obligations"] = pending_visual_obligations(run["tasks"], task["id"])
                self._save(run)
            ctx.state["visual_obligations"] = json.loads(json.dumps(task["visual_obligations"]))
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
        system = self._system(role, project, run, task=task)
        brief = self._brief(run, task)
        max_steps = run.get("production", {}).get("max_steps", int(run.get("runtime_settings", {}).get("max_steps", 24)))
        if task.get("peer_review"):
            system += "\n\n本次职责覆盖普通制作职责：仅独立交叉复核已完成产出，禁止修改工程。先读取下列范围的当前源码，按关注点提交 report_peer_review；不另写设计文件、不执行最终 QA。"
            brief += "\n\n# 冻结的互评范围与先前问题\n" + json.dumps(task["review_scope"], ensure_ascii=False)
            max_steps = task["peer_review"]["policy"]["max_steps"]
        stop_tools = frozenset({"report_qa", "report_experience", "report_peer_review"})
        if run.get("character_stage"):
            stop_tools = frozenset({"submit_character_stage"})
            system += "\n\n本次是角色制作工作流的单个阶段。以当前阶段要求为准，完成实际产物后调用 submit_character_stage；不得代替人工验收，也不继续下一阶段。"
        try:
            result = await self._task_worker.execute(spec, role, ctx, system=system, prompt=brief,
                                                     max_steps=max_steps, stop_tools=stop_tools)
        except RunBudgetPause as error:
            partial = error.task_result
            task.update(status="pending", finished_at=None, steps=partial.steps,
                        artifacts=list(partial.artifacts), diagnostics=partial.diagnostics,
                        changes=partial.changes, visual_reviews=partial.visual_reviews)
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
            if route == "blender" and role.id == "modeler" and not ctx.state.get("blender_artifacts"):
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
            task.update(status="pending", review_pending=True)
            self._task_changed(run, task)
            require_task_approval(self.services.storage, run, task, after=True)
            task.update(status="completed", review_pending=False)
        self._task_changed(run, task)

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
        while True:
            if self._pending_steering(run):
                return
            if any(t.get("termination_reason") in {"stalled_tool_errors", "repeated_tool_errors"}
                   for t in self._active_tasks(run)):
                self._emit(run, "log", {"level": "warning",
                    "message": "同类工具错误在纠正后仍反复出现，已保留成果并停止自动重规划；修正阻碍后可发起新任务。"})
                return
            if any(t["status"] != "completed" for t in self._active_tasks(run)):
                if recovery["replans"] >= max_replans:
                    return
                if needs_escalation(self._active_tasks(run)):
                    self._escalate_route(run, "局部任务未能完成，升级后在现有成果上重新规划")
                if not await self._replan(run, project, recovery["replans"] + 1):
                    return
            elif recovery["fixes"] < max_fixes and self._fix_round(run, project, recovery["fixes"] + 1):
                recovery["fixes"] += 1
                self._save(run)
            else:
                return
            await self._run_tasks(run)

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
        agent = Agent(role, self.services.model, registry, ctx, system=self._system(role, project, run),
                      max_steps=8, stop_tools=frozenset({"submit_plan"}))
        result = await agent.run(self._replan_brief(run, project, done))
        self._add_usage(run, result.usage, ctx.session_id, result.model_calls)
        run["recovery"]["replans"] = round_no
        plan = ctx.state.get("plan")
        if not plan:
            if result.status == "failed":
                # 模型本身不可用时，原样重试只会再次失败。
                self._emit(run, "log", {"level": "error", "message": f"重新规划失败：{result.text}"})
                self._set_status(run, "running")
                return False
            self._emit(run, "log", {"level": "warning", "message": "制作人未提交补救计划，按原任务重试未完成部分"})
            plan = self._retry_plan(run, unfinished, round_no)
        tasks = [self._planned_task(t, project, run) for t in plan["tasks"]]
        failure_ids = ids_for_tasks(run, unfinished)
        for task in unfinished:
            task["superseded"] = True
        run["final_qa_id"] = self._ensure_final_qa(tasks, run["tasks"])
        self._ensure_playtest(run, tasks, run["tasks"])
        for task in tasks:
            task.update(failure_ids=list(failure_ids), recovery_round=f"replan:{round_no}")
        run["tasks"].extend(tasks)
        run.setdefault("replans", []).append({"round": round_no, "summary": plan["summary"],
                                              "replaced": [t["id"] for t in unfinished], "tasks": [t["id"] for t in tasks]})
        self._set_status(run, "running")
        self._emit(run, "plan.created", {"summary": f"第 {round_no} 轮补救：{plan['summary']}", "tasks": run["tasks"]})
        return True

    def _replan_brief(self, run: dict, project: dict, done: list[str]) -> str:
        refresh_failures(run)
        lines = []
        for t in self._active_tasks(run):
            line = f"- [{t['status']}] {t['id']}（{t['role']}）{t['title']}"
            if t["status"] == "completed":
                line += f"：{t['result'][:PROGRESS_LIMIT]}"
            else:
                line += f"\n  未完成原因：{t['error'] or t['termination_reason'] or t['status']}"
                if t["result"]:
                    line += f"\n  已有进展：{t['result'][:PROGRESS_LIMIT]}"
            if t["artifacts"]:
                line += f"\n  产出：{', '.join(t['artifacts'][:20])}"
            if verdict := t.get("qa"):
                line += f"\n  测试结论：{'通过' if verdict['passed'] else '未通过'}；{verdict['summary']}"
            lines.append(line)
        text = [f"用户需求：{run['prompt']}",
                f"项目：{project['name']}（引擎 {project['engine']}，{project['dimension'].upper()}）",
                f"原制作方案：{run['plan_summary']}", "# 本次运行的任务现状\n" + "\n".join(lines)]
        if run.get("notes"):
            text.append("# 团队笔记\n" + format_notes(run["notes"][-NOTES_IN_BRIEF:], self._roles(run)))
        if evidence := failure_brief(run):
            text.append(evidence)
        text.append("# 请重新规划\n部分任务没有完成。请分析原因后调用 submit_plan 提交补救计划：\n"
                    "- 只为未完成的部分新增任务，使用新的任务 id，不要重做已完成的工作；工程文件和资产都会保留。\n"
                    f"- 可以依赖已完成的任务：{', '.join(done) or '无'}；不能依赖未成功的任务，需要时新建替代任务。\n"
                    "- 因步数耗尽或缺少产出而未完成的任务，拆成更小的任务，并要求先检查现有文件、在其基础上继续。\n"
                    "- 因模型或服务故障失败的任务可以按原要求重试；被跳过的下游任务需要重新安排。\n"
                    "- 系统会自动补上覆盖全部新任务的最终 QA。")
        return "\n\n".join(text)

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
                 **({"peer_review": {**t["peer_review"], "author_task_id": renamed.get(t["peer_review"]["author_task_id"], t["peer_review"]["author_task_id"])}}
                    if t.get("peer_review") else {}),
                 **({"peer_review_budget_stage": t["peer_review_budget_stage"]} if t.get("peer_review_budget_stage") else {}),
                 required_artifacts=t.get("required_artifacts", []))
            for t in unfinished]}

    def _fix_round(self, run: dict, project: dict, round_no: int) -> bool:
        """Turn a failed final QA verdict into fix tasks plus a regression QA; False when there is nothing to fix."""
        final_qa = next((t for t in run["tasks"] if t["id"] == run.get("final_qa_id")), None)
        verdict = final_qa.get("qa") if final_qa else None
        experience = next((t.get("experience") for t in run["tasks"] if t["id"] == run.get("final_playtest_id")), None)
        if experience and not experience.get("passed"):
            verdict = experience
        if findings := peer_findings(run, self.services.storage):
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
        by_owner: dict[str, list[dict]] = {}
        for issue in issues:
            owner = issue["owner"] if issue["owner"] in self._roles(run) and issue["owner"] not in {"qa", "producer", "playtester"} \
                else engineer_for(project["engine"])
            if run.get("production_route") == "html" and owner == "modeler":
                owner = "web_engineer"
            if profile := run.get("context", {}).get("team"):
                if self._fit_role(owner, project, run) not in {member["role"] for member in profile["members"]}:
                    owner = engineer_for(project["engine"])
            by_owner.setdefault(self._fit_role(owner, project, run), []).append(issue)
        fixes = [self._task(self._unique_id(run["tasks"], f"fix{round_no}_{owner}"), owner, f"第 {round_no} 轮修复（{len(found)} 个问题）",
                            "测试发现以下问题，请逐一修复并自测：\n" + "\n".join(
                                f"- [{i['severity']}] {i['detail']}" for i in found))
                 for owner, found in by_owner.items()]
        for fix, found in zip(fixes, by_owner.values()):
            fix["failure_ids"] = sorted({issue_identity(issue) for issue in found})
        # 策划或架构师修订的是 GDD / ARCHITECTURE 中的规格，其他修复按修订后的规格实现；
        # 只有规格问题时也要让工程师落实修订，否则回归测试仍看到旧实现。
        spec = [fix["id"] for fix in fixes if fix["role"] in {"designer", "architect"}]
        engineer = engineer_for(project["engine"])
        if spec and engineer not in by_owner:
            spec_issues = [*(by_owner.get("designer") or []), *(by_owner.get("architect") or [])]
            fixes.append(self._task(self._unique_id(run["tasks"] + fixes, f"fix{round_no}_{engineer}"), engineer,
                                    f"第 {round_no} 轮修复（落实修订后的 GDD）",
                                    "策划正在按以下问题修订 GDD，请读取修订后的 GDD.md 并在工程中落实相应规格，自测后提交：\n"
                                    + "\n".join(f"- [{i['severity']}] {i['detail']}" for i in spec_issues)))
        for fix in fixes:
            if run.get("production_route") == "blender" and fix["role"] == "modeler":
                fix["requires_capabilities"] = ["blender"]
            if fix["role"] not in {"designer", "architect"}:
                fix["depends_on"] = spec
        recheck =self._task(self._unique_id(run["tasks"] + fixes, f"qa{round_no}"), "qa", f"第 {round_no} 轮回归测试",
                             "回归测试：确认上一轮问题已修复，并检查是否引入新问题。上一轮问题：\n"
                             + "\n".join(f"- {i['detail']}" for i in issues), [f["id"] for f in fixes])
        run["final_qa_id"] = recheck["id"]
        followup = fixes + [recheck]
        self._ensure_playtest(run, followup, run["tasks"])
        failure_ids = sorted({issue_identity(issue) for issue in issues})
        for task in followup:
            task.setdefault("failure_ids", list(failure_ids))
            task["recovery_round"] = f"fix:{round_no}"
        run["tasks"].extend(followup)
        self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
        return True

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
        if run["mode"] == "expert":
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
            if item["kind"] == "asset":
                try:
                    asset = storage.get_asset(pid, item["ref"])
                except KeyError:
                    raise ValueError(f"附件资产不存在：{item['ref']}") from None
                entry = dict(kind="asset", ref=asset["id"], name=asset["name"], asset_kind=asset["kind"], source=asset["source"])
            else:
                root = storage.game_dir(pid).resolve()
                path = safe_join(root, item["ref"])
                if not path.is_file():
                    raise ValueError(f"附件文件不存在：{item['ref']}")
                entry = dict(kind="file", ref=path.relative_to(root).as_posix(), name=path.name)
            if (entry["kind"], entry["ref"]) not in seen:
                seen.add((entry["kind"], entry["ref"]))
                resolved.append(entry)
        return resolved

    # ---- prompts --------------------------------------------------------------------------------
    def _system(self, role, project: dict, run: dict | None = None, *, task: dict | None = None) -> str:
        # 稳定前缀：通用规范、角色定义与引擎指南放最前，便于跨任务/跨步命中 Prompt Cache。
        harness = self._harness(run)
        if harness is not None:
            role = harness.roles[role.id]
        stable = [harness.shared_md if harness is not None else shared_prompt(), f"# 你的角色：{role.title}\n{role.prompt}"]
        if role.id in ENGINE_ROLES:
            stable.append(harness.guide(project["engine"], project["dimension"]) if harness is not None
                          else self.services.engine_for(project).guide(project["dimension"]))
        dynamic = [f"# 当前项目\n名称：{project['name']}\n引擎：{project['engine']}\n维度：{project['dimension'].upper()}\n"
                   f"描述：{project.get('description') or '无'}"]
        if role.id == "producer":
            dynamic.append(self._roster(project, run))
            dynamic.append("# 外部能力配置（不代表服务健康）\n" + "\n".join(
                f"- {name}（{label}）：{'已配置' if self._capability_available(name) else '未配置'}"
                for name, label in CAPABILITY_LABELS.items()) +
                "\n只为确实需要外部服务的任务填写 requires_capabilities。非必需资产可设 optional=true，"
                "必须写明 fallback 让下游继续；必需成果、实现和验收不能标可选。程序化绘图、Three.js 建模与 WebAudio 不依赖生成服务。")
            from ..capability_status import planning_status
            dynamic.append(planning_status(self.services))
        if run:
            dynamic.append(route_prompt(run.get("production_route", "auto")))
            if run.get("requested_mode") == "auto" and role.id == "producer":
                dynamic.append(AUTO_PLANNING)
            if run.get("goal_mode"):
                dynamic.append("# 目标模式（Goal Mode）\n本次运行以最终目标为导向持续推进。请严格对照目标与验收标准自检、修复，直到所有目标条件全部达成。")
            dynamic.append(attachments_prompt(run.get("attachments") or []))
            dynamic.append(contract_prompt(run.get("acceptance")))
            if (production := run.get("production")) and not run.get("character_stage"):
                dynamic.append(quality_prompt(production))
            if not run.get("character_stage"):
                dynamic.append(iteration_prompt(run))
            query = f"{task['title']}\n{task['instructions']}" if task else run.get("prompt", "")
            dynamic.append(context_prompt(run.get("context", {}), role.id, query=query,
                                          skill_ids=(task or {}).get("skill_ids") or None))
            dynamic.append(memory_prompt(run.get("context", {}).get("project_memories", [])))
            dynamic.append(conversation_prompt(run.get("context", {}).get("conversation")))
            if profile := run.get("context", {}).get("team"):
                dynamic.append(f"# 自定义专家团：{profile['name']}\n{profile['description']}\n"
                               f"协作要求：{profile['instructions']}\n"
                               "只向以下成员分配任务：" + ", ".join(member["role"] for member in profile["members"]))
                member = next((member for member in profile["members"] if member["role"] == role.id), None)
                if member and member["instructions"]:
                    dynamic.append("# 本团队对你的补充要求\n" + member["instructions"])
        head = "\n\n".join(p for p in stable if p)
        tail = "\n\n".join(p for p in dynamic if p)
        return f"{head}{SYSTEM_CACHE_SPLIT}{tail}" if head and tail else (head or tail)

    def _roster(self, project: dict, run: dict | None) -> str:
        """The producer's assignable experts, generated from the loaded roles, the engine and the custom team."""
        profile = (run or {}).get("context", {}).get("team")
        members = {member["role"] for member in profile["members"]} if profile else None
        route = (run or {}).get("production_route", "auto")
        lines = [f"- {r.id}（{r.name}·{r.title}）：{r.description}\n  可用工具：{', '.join(t for t in r.tools if route_allows_tool(route, t))}" for r in self._roles(run).values()
                 if r.id != "producer" and (not r.engines or project["engine"] in r.engines)
                 and not (route == "html" and r.id == "modeler")
                 and (members is None or r.id in members)]
        roster = (f"# 可用专家（role id）\n本项目引擎为 {project['engine']}，只能把任务分配给以下专家：\n"
                  + "\n".join(lines))
        if any(line.startswith("- modeler（") for line in lines):
            roster += "\n\n" + self.services.animation_pipeline_status()
        return roster

    def _brief(self, run: dict, task: dict) -> str:
        by_id = {t["id"]: t for t in run["tasks"]}
        upstream = [by_id[d] for d in task["depends_on"] if d in by_id]
        text = [f"# 任务：{task['title']}\n{task['instructions']}", f"# 用户原始需求\n{run['prompt']}"]
        if task.get("failure_ids") and (evidence := failure_brief(run, task)):
            text.append(evidence)
        if task.get("required_artifacts"):
            text.append("# 必须存在的产出文件\n" + "\n".join(task["required_artifacts"]))
        if task.get("regression_scenarios"):
            text.append("# 自动回归\n提交通过前，系统会按原步骤重新运行以下历史试玩；仍计入每任务 12 次试玩预算。"
                        "可直接重跑同一场景并评审截图，系统复用本任务当前版本结果。\n" +
                        "\n".join(f"- {s['device']}：{s['name']}" for s in task["regression_scenarios"]))
        if task.get("visual_obligations"):
            text.append("# 视觉问题逐项复验\n历史问题不会因新报告未提及而消失。重跑下列原场景，"
                        "review_playtest 会按相同设备、场景和截图标签逐项确认修复；修改验收清单也不会自动清除问题。\n"
                        + json.dumps(task["visual_obligations"], ensure_ascii=False))
        if run["plan_summary"]:
            text.append(f"# 制作方案\n{run['plan_summary']}")
        if upstream:
            root = self.services.storage.game_dir(run["project_id"])
            has_evidence = any(t.get(key) for t in upstream for key in ("engine_checks", "qa", "experience", "peer_review_report"))
            revision = self.services.storage.game_revision(run["project_id"]) if has_evidence else ""
            acceptance_hash = contract_hash(run["acceptance"]) if run.get("acceptance") else None
            text.append("# 上游任务成果\n" + "\n\n".join(
                task_handoff(t, self._roles(run)[t['role']].name, root, revision, acceptance_hash)
                for t in upstream))
        skipped = [t for t in run["tasks"] if optional_skip(t) and not t.get("superseded")]
        if skipped:
            text.append("# 已跳过的可选能力\n" + "\n".join(f"- {t['title']}：{t['result']}" for t in skipped))
        if run["mode"] == "team":
            # 非直接上游的已完成任务也给摘要，避免只看到依赖链上的一小部分。
            others = [t for t in self._active_tasks(run)
                      if t["status"] == "completed" and t["id"] not in task["depends_on"]]
            if others:
                text.append("# 团队其他已完成工作\n" + "\n".join(
                    f"- {self._roles(run)[t['role']].name}·{t['title']}：{t['result'][:PROGRESS_LIMIT]}"
                    + (f"（产出：{', '.join(t['artifacts'][:10])}）" if t["artifacts"] else "") for t in others))
            notes = run.get("notes", [])[-NOTES_IN_BRIEF:]
            text.append("# 团队笔记\n" + (format_notes(notes, self._roles(run)) if notes else "暂无。")
                        + "\n工作中用 read_notes 查看并行同伴的最新笔记。确定了其他专家需要遵守的文件归属、接口、"
                          "数值或风格，或遇到会影响他人的问题时，用 post_note 记录。")
        return "\n\n".join(text)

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
        return harness.roles if harness is not None else self.services.roles

    def _capability_available(self, name: str) -> bool:
        if name == "model3d":
            return self._has_configured_model3d()
        if name == "blender":
            return bool(self.services.blender.executable())
        if name == "image":
            from ..providers import image
            provider = self.services.settings.get("image.default")
            return provider in image.PROVIDERS and image.create(provider, self.services.settings).configured()
        return False

    def _planned_task(self, task: dict, project: dict, run: dict | None = None) -> dict:
        result = self._task(task["id"], self._fit_role(task["role"], project, run), task["title"], task["instructions"],
                            task.get("depends_on", []), task.get("required_artifacts", []))
        result.update(optional=task.get("optional", False), requires_capabilities=task.get("requires_capabilities", []),
                      fallback=task.get("fallback", ""))
        for key in ("canvas_node_ids", "skill_ids", "model", "tools", "retries", "approval", "review_after", "max_stage_tokens",
                    "peer_review", "peer_review_budget_stage"):
            if key in task:
                result[key] = task[key]
        return result

    def _fit_role(self, role: str, project: dict, run: dict | None = None) -> str:
        """Engine-specific engineers are swapped for the one matching the project's engine."""
        spec = self._roles(run).get(role)
        if spec and spec.engines and project["engine"] not in spec.engines:
            if role not in {"godot_engineer", "web_engineer", "engine_engineer"}:
                raise ValueError(f"{spec.name} 暂不支持当前项目引擎")
            return engineer_for(project["engine"])
        return role

    @staticmethod
    def _task(task_id, role, title, instructions, depends_on=(), required_artifacts=()) -> dict:
        return dict(id=task_id, role=role, title=title, instructions=instructions, depends_on=list(depends_on),
                    required_artifacts=list(required_artifacts), termination_reason="", status="pending", result="",
                    error="", artifacts=[], started_at=None, finished_at=None)

    def _ctx(self, run, task_id, role, *, session_id=None) -> ToolContext:
        from ..visual_context import run_visual_context
        ctx = ToolContext(self.services, run["project_id"], run_id=run["id"], task_id=task_id, role=role,
                          session_id=session_id or f"task:{task_id}", harness=self._harness(run),
                          permission_mode=run.get("permission_mode", "auto"))
        ctx.visual_context = lambda: run_visual_context(run, task_id)
        ctx.token_budget = self._budget(run)
        task = next((t for t in run["tasks"] if t["id"] == task_id), None)
        if task is not None and role != "producer":
            from .subagents import execute_subagent
            ctx.delegate_task = lambda parent, args: execute_subagent(self, run, parent, args)
        if task and task.get("max_stage_tokens"):
            ctx.token_budget.add_stage(task_id, task["max_stage_tokens"])
            ctx.budget_stage_id = task_id
        if task and task.get("peer_review_budget_stage"):
            ctx.budget_stage_id = task["peer_review_budget_stage"]
        ctx.report_usage = lambda usage, calls: self._add_usage(run, usage, ctx.session_id, calls)
        ctx.state["runtime_settings"] = run.get("runtime_settings", self.services.settings.section("agent"))
        ctx.state["production_route"] = run.get("production_route", "auto")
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
        inbox = self._inbox(run)
        ctx.steering = lambda: inbox.messages(task_id)
        ctx.wait_for_steering = lambda after: inbox.wait(task_id, after)
        if run.get("acceptance_version"):
            ctx.state["acceptance_required"] = role == "producer" and (
                session_id == "plan" or (session_id or "").startswith(("plan:", "steer:")))
            ctx.state["can_revise_acceptance"] = (session_id or "").startswith("steer:")
        if contract := run.get("acceptance"):
            ctx.state["acceptance"] = json.loads(json.dumps(contract))
        if role == "qa":
            experience = next((t.get("experience") for t in run["tasks"] if t["id"] == run.get("final_playtest_id")), None)
            ctx.state["acceptance_playtests"] = (experience or {}).get("evidence", [])
        if role == "playtester":
            baselines = []
            for earlier in run["tasks"]:
                if earlier["id"] == task_id:
                    break
                baselines.extend((earlier.get("experience") or {}).get("evidence", []))
            ctx.state["visual_baselines"] = baselines
        if production := run.get("production"):
            ctx.state["production"] = production
        if profile := run.get("context", {}).get("team"):
            ctx.state["allowed_roles"] = [member["role"] for member in profile["members"]]
        pinned = run.get("context", {}).get("skills", [])
        if pinned:
            ctx.state["skills"] = pinned
        if catalog := run.get("context", {}).get("skill_catalog"):
            ctx.state["skill_catalog"] = catalog
            # 与团队笔记一样共享列表：并行专家的加载记录都写入同一运行。
            ctx.state["skill_loads"] = run.setdefault("skill_loads", [])
        if catalog or any(item.get("references") for item in pinned):
            ctx.state["skill_reference_reads"] = run.setdefault("skill_reference_reads", [])
        if run.get("context", {}).get("knowledge_catalog") or run.get("context", {}).get("knowledge_index"):
            ctx.state["knowledge_catalog"] = run["context"].get("knowledge_catalog", [])
            ctx.state["knowledge_index"] = run["context"].get("knowledge_index", [])
            ctx.state["knowledge"] = run["context"].get("knowledge", [])  # 已整段注入的本项目知识，无需再读
            ctx.state["knowledge_reads"] = run.setdefault("knowledge_reads", [])
        if task_id is not None:
            # 共享同一个列表对象：并行任务写入的笔记彼此立即可见。
            ctx.state["team_notes"] = run.setdefault("notes", [])
            task = next((item for item in run.get("tasks", []) if item["id"] == task_id), None)
            if task:
                # 节点级模型：支持任务模型档（fast/balanced/quality）或显式模型名。
                model = str(task.get("model") or "").strip()
                if model:
                    tier = {"fast": "routing", "balanced": "focused", "quality": "complex"}.get(model)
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
            data = {**data, "final_qa_id": run.get("final_qa_id"), "acceptance": run.get("acceptance")}
        self.services.bus.publish(type, run["project_id"], data, run_id=run["id"], task_id=task_id, agent=agent)

    def _set_status(self, run, status):
        run["status"] = status
        if status in {"completed", "incomplete", "failed", "cancelled"}:
            run["finished_at"] = now()
        self._emit(run, "run.status", {"status": status, "error": run.get("error", ""),
                                       "pause_reason": run.get("pause_reason")})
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
                                     "engine_checks", "qa", "experience", "playtests", "steps", "diagnostics",
                                     "changes", "failure_ids", "recovery_round", "peer_review_report",
                                     "review_results") if k in task}
        if run.get("cost_summary"):
            data["cost_summary"] = run["cost_summary"]
        if task.get("canvas_node_ids"):
            data["canvas_node_ids"] = task["canvas_node_ids"]
        self._emit(run, "task.status", data, task_id=task["id"], agent=task["role"])
        self._save(run)

    def _add_usage(self, run, usage, session_id, model_calls=()):
        run.setdefault("session_model_calls", {})[session_id] = list(model_calls)
        ledger = run.setdefault("session_usage", {})
        ledger[session_id] = usage.copy()
        calls = [call for records in run["session_model_calls"].values() for call in records]
        cost_summary = summarize_calls(calls)
        if cost_summary != run.get("cost_summary"):
            run["cost_summary"] = cost_summary
            self._emit(run, "run.cost", {"cost_summary": cost_summary})
        if run["id"] in self._budgets:
            # The request ledger already includes tool-side vision and uncertain
            # requests. Session totals are diagnostics, never a second charge.
            run["usage"] = self._budgets[run["id"]].usage()
            return
        for key in ("prompt_tokens", "completion_tokens"):
            run["usage"][key] = sum(int(value.get(key, 0) or 0) for value in ledger.values())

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
                latest = journal.latest("finished") or journal.snapshot()
                if latest and latest.get("result", {}).get("usage") is not None:
                    sessions[journal.identity["session_id"]] = latest["result"]["usage"]
            if sessions:
                baseline = {key: sum(int(item.get(key, 0) or 0) for item in sessions.values())
                            for key in ("prompt_tokens", "completion_tokens")}
        budget = RunTokenBudget(root, limit, baseline=baseline, changed=changed)
        self._budgets[run["id"]] = budget
        return budget

    def _save(self, run):
        try:
            snapshot = {**run, "events": self.services.bus.history(run["id"])}
            self.services.storage.save_run(json.loads(json.dumps(snapshot, ensure_ascii=False)))
            return True
        except KeyError:
            return False  # project deleted while running


def attachments_prompt(items: list[dict]) -> str:
    if not items:
        return ""
    lines = ["# 用户附件", "用户随需求附上了以下资料，请结合需求使用，不要忽略："]
    for item in items:
        if item["kind"] == "asset":
            origin = "用户上传" if item.get("source") == "upload" else "项目已有产物"
            lines.append(f"- 资产 {item['ref']}「{item['name']}」（{ASSET_KIND_LABEL.get(item.get('asset_kind'), '资料')}，{origin}）")
        else:
            lines.append(f"- 工程文件 {item['ref']}")
    lines.append("资产用 list_assets 查看详情、import_asset 导入工程，图片可作为 generate_3d_model 的 image_asset_id；工程文件用 read_file 查看。")
    return "\n".join(lines)
