"""Project-wide planning from authoring inputs, without launching the game."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel

from .capabilities import BROWSER_ENGINES
from .history_api import storage
from .iteration import STAGES, ensure_idle, feedback_items
from .mind_media import MindAssetGraph, asset_graph
from .operations import OperationError
from .storage import FileConflictError
from .tuning_impact import TuningImpact, TuningImpactRequest, tuning_impact
from .tuning_forecast import ForecastRequest, TuningForecast, forecast_tuning
from .web_artifact import web_build_files
from .world_model import CANVAS_KINDS

router = APIRouter(prefix="/api/projects/{pid}/game-mind", tags=["game-mind"])


def web_experiment_guide():
    """Optional integration points for an explicit expert lookup, never evidence of support."""
    return {
        "scope": "Web 游戏按本轮需求选择接入，先检查源码。以下是可选接口，当前工程是否实现仍需实测。",
        "timeline": "异步加载时设置 window.__ruojingReady=false，准备好后改为 true。"
                    "用 performance.now()、requestAnimationFrame 和 Math.random() 支持同种子重建。",
        "co_play": "新版 bootstrapGame 的 init({rule}) 可用 const safe=rule('safe','落点安全',['未破裂','有体力'])，"
                   "在实际判断处用 safe(!broken,energy>0)。标准编辑预览支持暂停。自定义时钟需自行同步暂停并返回恢复函数，"
                   "用 onPauseForEdit 或旧项目的 window.__ruojingPauseForEdit 接入。",
        "predicates": "只接入原本就要全部满足的布尔条件。window.__ruojingPredicates=()=>[{id,label,conditions:Object.keys(tests)}]，"
                      "游戏在原判定位置使用 window.__ruojingResolveRule?.(id,tests,source) ?? Object.values(tests).every(Boolean)。"
                      "不要覆盖 __ruojingRules。其他判定可用 window.__ruojingTraceRule?.(label,passed,tests,source) 记录。",
        "motion": "window.__ruojingInspect() 同步公开 phase、player.{x,y} 或 camera.{x,y}。"
                  "实时参数与 tuning.json 的范围、单位和步长一致，window.__ruojingSetTuning(id,value) 同步返回实际生效值。",
        "director": "选择轮询状态或每局一次 ruojing:outcome 事件，detail 含 result(won/lost)、level 和 round。"
                    "收到 ruojing:adapt 时按基准值应用允许的倍率，确认生效后调用 detail.accept(key)，关闭时复位。",
        "check": "保留普通试玩的原行为。分别验证成功、失败和重试。副本推演和分身探索需要另行实际复验。",
    }


class MindItem(BaseModel):
    id: str
    label: str


class MindSection(BaseModel):
    kind: Literal["design", "files", "assets", "memory", "history", "notes", "knowledge", "drafts"]
    count: int
    items: list[MindItem]


class MindStep(BaseModel):
    role: str
    task: str


class MindPlan(BaseModel):
    id: Literal["direction", "prototype", "systems", "art", "release", "iteration", "rethink"]
    title: str
    basis: str
    steps: list[MindStep]
    check: str
    feedback_id: str | None = None


class GameMind(BaseModel):
    revision: str
    canvas_revision: str | None
    stage: str
    question: str
    sections: list[MindSection]
    plans: list[MindPlan]
    browser_ready: bool
    browser_note: str
    warnings: list[str]


def _clip(text: str, limit: int = 85) -> str:
    value = " ".join(text.split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


def design_nodes(snapshot: dict | None) -> list[dict]:
    return [node for node in (snapshot or {}).get("nodes", [])
            if node["type"] in CANVAS_KINDS and node["data"].get("enabled", True)]


def _plan(identity: str, title: str, basis: str, check: str, *steps: tuple[str, str], feedback_id: str | None = None) -> MindPlan:
    return MindPlan(id=identity, title=title, basis=basis, check=check, feedback_id=feedback_id,
                    steps=[MindStep(role=role, task=task) for role, task in steps])


def current_feedback(store, pid: str, revision: str, feedback_id: str | None = None) -> dict | None:
    from .experience_goals import feedback_context
    items = feedback_items(store, pid)
    if not items:
        return None
    context = feedback_context(store, pid, revision, items)
    return next((item for item in reversed(items) if (feedback_id is None or item["id"] == feedback_id)
                 and context.current(item)), None)


def development_plans(project, files, assets, nodes, feedback=None) -> list[MindPlan]:
    if feedback and feedback["decision"] == "stop":
        return [_plan("rethink", "重新选择创作方向", "本版最近一次确认的决定是停止原方向。先提案，不继续制作。",
                      "明确新方向和放弃条件，由创作者确认后再实施。",
                      ("制作人", "复盘停止原因，列出仍可复用的内容。"),
                      ("玩法策划", "提出两个不同的核心循环，比较玩家做出的选择。"),
                      ("架构师", "估算各方案需要替换的模块，只给出方案，不改工程。"))]

    brief = project.get("validation_brief") or {}
    code = [path for path in files if path.lower().endswith((".html", ".js", ".mjs", ".ts", ".rj", ".gd", ".tscn",
            ".cs", ".cpp", ".uasset", ".unity", ".kt", ".java", ".rs", ".scene"))]
    design = f"画布中有 {len(nodes)} 个启用的玩法节点" if nodes else "画布尚未记录启用的玩法节点"
    design += "，工程已有 GDD.md。" if "GDD.md" in files else "，未发现根目录 GDD.md。"
    plans = [
        _plan("direction", "确定核心玩法", "项目已有验证卡，先核对范围和取舍。" if brief else "项目还没有验证卡，先明确玩家反复做什么。",
              "用一句话说清玩家目标，列出保留和放弃这个创意的条件。",
              ("制作人", "明确目标玩家和本轮要回答的问题，排除非必要功能。"),
              ("玩法策划", "比较两个核心循环，写清操作、反馈、奖励与重试。"),
              ("关卡策划", "设计一个能体现关键选择的首关，给出通过条件。")),
        _plan("prototype", "规划工程改动" if code else "搭建最小原型",
              f"识别到 {len(code)} 个脚本、场景或入口文件，先确认现有实现和改动边界。" if code else "还没有识别到入口、脚本或场景，优先打通一轮操作。",
              "能从入口完成一次核心操作、看见结果并重新开始；列出实际验证过的平台。",
              ("架构师", "核对引擎入口，标出受影响的模块及需要保留的接口。"),
              ("引擎工程师", "按现有工程结构实现最小增量，复用已有逻辑和资源。"),
              ("质量工程师", "复验入口、状态变化和重开，记录未覆盖的路径。")),
        _plan("systems", "设计玩法与数值", design,
              "列出改动前后的资源收支和边界案例，原有进度与存档仍有验证路径。",
              ("系统策划", "梳理角色、规则和资源流，标出新增的消耗、收益与上限。"),
              ("架构师", "追踪相关数据、存档与界面，说明哪些依赖会受影响。"),
              ("质量工程师", "设计正常、资源耗尽和连续获益三组检查。")),
        _plan("art", "规划美术与资产", f"项目资产库有 {len(assets)} 项，先核对哪些已经在游戏中使用。" if assets else "资产库还没有登记资源，先检查工程内已有素材和程序绘制内容。",
              "交付一份风格基准和按优先级排序的资产清单，标出可复用项。",
              ("美术指导", "从已有画面或项目设定提炼配色、比例和材质规则。"),
              ("界面设计师", "定义信息层级和关键状态，对照目标屏幕检查可读性。"),
              ("引擎工程师", "逐项核对资源引用、尺寸和加载成本，避免重复生成。")),
        _plan("release", "检查交付风险", "当前阶段是准备交付，复核目标平台与未验证项。" if project.get("creation_stage") == "deliver" else "按目标平台预查构建与回归风险，不代表已经通过验收。",
              "给出阻塞项、证据和未验证项；不直接发布。",
              ("制作人", "确认目标平台、交付范围和不可退化的体验。"),
              ("引擎工程师", "检查构建配置、资源引用和导出产物。"),
              ("质量工程师", "核对本版验收证据，按严重程度给出复测顺序。")),
    ]
    if feedback and len(feedback.get("next_change", "")) >= 2:
        plans.insert(0, _plan("iteration", "落实本版反馈", "最近确认的修改：" + _clip(feedback["next_change"], 160),
                     "复验原问题和需要保留的体验，记录前后差异。",
                     ("玩法策划", "区分观察事实和推测，明确本轮唯一改动。"),
                     ("引擎工程师", "先复现，再实施最小修改。"),
                     ("质量工程师", "按相同条件复验，并报告未解决的问题。"), feedback_id=feedback["id"]))
        return plans
    if not code:
        first = "prototype" if brief or nodes or "GDD.md" in files else "direction"
    elif project.get("creation_stage") == "deliver":
        first = "release"
    elif not nodes and "GDD.md" not in files:
        first = "systems"
    elif not assets and project.get("creation_stage") == "refine":
        first = "art"
    else:
        first = "prototype"
    return sorted(plans, key=lambda plan: plan.id != first)


def _browser_note(store, pid, engine, revision, files):
    if engine not in BROWSER_ENGINES:
        return "当前引擎可使用设计与创意工具。浏览器实验仅支持 Web 和导出网页的 DSL。"
    if engine == "web" and "index.html" not in files:
        return "设计工具已可用。浏览器实验还需要工程根目录的 index.html。"
    if engine == "dsl":
        try:
            web_build_files(store, pid, revision)
        except FileConflictError:
            return "创意导演和世界模型可直接使用。自主探索、虚拟玩家需要先导出本版网页。"
    return ""


def project_mind(services, pid: str) -> GameMind:
    from .canvas_api import _read as read_canvas
    from .tools.canvas import EXCLUDED_TYPES

    store = services.storage
    project = store.get_project(pid)
    revision = store.game_revision(pid)
    # The creator can navigate to notes, but they never become executable design nodes
    # or enter the frozen canvas used by a production run.
    canvas, saved_revision = read_canvas(store, pid)
    all_nodes = (canvas or {}).get("nodes", [])
    nodes = design_nodes(canvas)
    notes = [node for node in all_nodes if node["type"] == "note"]
    files = store.revision_files(pid, authoring_only=True)
    assets = store.list_assets(pid)
    warnings = []
    versions, memories = [], []
    try:
        versions = store.history.list(pid)
    except (OSError, ValueError, KeyError):
        warnings.append("版本历史暂时无法核对，请在版本历史中检查。")
    if services.settings.get("memory.enabled", True):
        try:
            items = [item for item in store.memory.context_items(pid) if item["enabled"] and item["state"] == "active"]
            stale, _ = store.memory.version_flags(pid, items)
            memories = [item for item in items if item["id"] not in stale]
        except (OSError, ValueError, KeyError):
            warnings.append("项目记忆暂时无法核对，本次不展示。")
    else:
        warnings.append("项目记忆已关闭。")
    feedback = current_feedback(store, pid, revision)
    priority = {path: index for index, path in enumerate(("GDD.md", "index.html", "main.rj", "project.godot", "tuning.json"))}
    featured = sorted(files, key=lambda path: (priority.get(path, len(priority)), path.count("/"), path))[:3]
    sections = [
        MindSection(kind="design", count=len(nodes), items=[MindItem(id=item["id"], label=_clip(item["name"])) for item in nodes[:3]]),
        MindSection(kind="files", count=len(files), items=[MindItem(id=path, label=path) for path in featured]),
        MindSection(kind="assets", count=len(assets), items=[MindItem(id=item["id"], label=_clip(item["name"])) for item in assets[:3]]),
        MindSection(kind="memory", count=len(memories), items=[MindItem(id=item["id"], label=_clip(item["text"])) for item in reversed(memories[-3:])]),
        MindSection(kind="history", count=len(versions), items=[MindItem(id=item["id"], label=_clip(item["label"])) for item in versions[:3]]),
    ]
    if notes:
        sections.append(MindSection(kind="notes", count=len(notes), items=[
            MindItem(id=item["id"], label=_clip(item["name"])) for item in notes[-3:]]))
    documents = sorted(services.library.project_knowledge(pid), key=lambda item: item["updated_at"], reverse=True)
    for status, kind in (("published", "knowledge"), ("draft", "drafts")):
        entries = [item for item in documents if item["status"] == status]
        if entries:
            sections.append(MindSection(kind=kind, count=len(entries), items=[
                MindItem(id=item["id"], label=_clip(item["title"])) for item in entries[:3]]))
    note = _browser_note(store, pid, project["engine"], revision, files)
    # Locating a note may autosave a new pan/zoom while the overview is loading.
    # Only accept that change if every other part of the document is identical.
    latest_canvas, latest_revision = read_canvas(store, pid)
    changed = latest_revision != saved_revision and (
        {**(canvas or {}), "viewport": None} != {**(latest_canvas or {}), "viewport": None}
    )
    if store.game_revision(pid) != revision or changed:
        raise FileConflictError("读取期间工程或画布已变化，请刷新项目概览。")
    canvas_revision = latest_revision if any(node["type"] not in EXCLUDED_TYPES for node in all_nodes) else None
    return GameMind(revision=revision, canvas_revision=canvas_revision,
                    stage=STAGES.get(project.get("creation_stage"), "未指定阶段"),
                    question=(project.get("validation_brief") or {}).get("question", ""),
                    sections=sections, plans=development_plans(project, files, assets, nodes, feedback),
                    browser_ready=not note, browser_note=note, warnings=warnings)


@router.get("")
def overview(request: Request, pid: str) -> GameMind:
    storage(request, pid)
    try:
        return project_mind(request.app.state.services, pid)
    except (OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from None


@router.get("/assets")
def assets(request: Request, pid: str, expected_revision: str = Query(pattern=r"^[a-f0-9]{64}$"),
           fps: int | None = Query(None, ge=1, le=240)) -> MindAssetGraph:
    store = storage(request, pid)
    try:
        ensure_idle(store, pid)
        result = asset_graph(store, pid, expected_revision, fps)
        ensure_idle(store, pid)
        return result
    except (OSError, ValueError, OperationError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/forecast")
async def preview_forecast(request: Request, pid: str, body: ForecastRequest) -> TuningForecast:
    store = storage(request, pid)
    try:
        ensure_idle(store, pid)
        report = await forecast_tuning(request.app.state.services, pid, body)
        ensure_idle(store, pid)
        return report
    except (OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/impact")
async def preview_tuning_impact(request: Request, pid: str, body: TuningImpactRequest) -> TuningImpact:
    store = storage(request, pid)
    try:
        ensure_idle(store, pid)
        report = await tuning_impact(request.app.state.services, pid, body)
        ensure_idle(store, pid)
        return report
    except (OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from None
