"""Every tool the experts can call. Which expert may call which tool is declared in roles/*.md."""
import json
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..acceptance import AcceptanceContract, CriterionReview, contract_hash, engine_actions, evaluate_criteria, normalize_contract
from ..modeling.spec import ModelSpec
from ..providers.model3d import MOTIONS, RIG_TYPES
from ..runtime.tools import ToolContext, ToolFailure, ToolOutput, registry
from ..storage import TEXT_SUFFIXES, FileConflictError, content_revision, safe_join


class NoArgs(BaseModel):
    pass


# ---- project & files ----------------------------------------------------------------------------

@registry.register("read_project", "查看项目概况：引擎、维度、描述、工程文件列表、资产列表。开始工作前先调用。", NoArgs, parallel_safe=True)
async def read_project(ctx: ToolContext, _: NoArgs):
    storage = ctx.services.storage
    project = ctx.project
    assets = storage.list_assets(ctx.project_id)
    files = storage.list_game_files(ctx.project_id)
    return {"project": {**{k: project[k] for k in ("name", "engine", "dimension", "description")},
                        "quality": ctx.state.get("production", {}).get("id", project.get("quality", "high"))},
            "production": ctx.state.get("production"),
            "acceptance": ctx.state.get("acceptance"),
            "files": files[:300], "file_count": len(files),
            "assets": [_asset_brief(a) for a in assets[:60]],
            "design_doc": "GDD.md" if "GDD.md" in files else None}


@registry.register("list_files", "列出游戏工程中的所有文件（相对路径）。", NoArgs, parallel_safe=True)
async def list_files(ctx: ToolContext, _: NoArgs):
    files = ctx.services.storage.list_game_files(ctx.project_id)
    return "\n".join(files) if files else "（工程为空）"


class ReadFileArgs(BaseModel):
    path: str = Field(description="相对游戏工程根目录的路径，如 scripts/player.gd")
    offset: int = Field(0, ge=0, description="起始行（0 开始）")
    limit: int = Field(800, ge=1, le=4000, description="最多读取行数")


def _file_versions(ctx: ToolContext) -> dict[str, str]:
    return ctx.state.setdefault("file_revisions", {})


@registry.register("read_file", "读取工程文件：文本带行号，二进制返回大小和版本。修改已有文件前必须读取。", ReadFileArgs, parallel_safe=True)
async def read_file(ctx: ToolContext, args: ReadFileArgs):
    storage = ctx.services.storage
    data, revision = storage.read_game_bytes_snapshot(ctx.project_id, args.path)
    _file_versions(ctx)[storage.game_file_key(ctx.project_id, args.path)] = revision
    path = safe_join(storage.game_dir(ctx.project_id), args.path)
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return {"path": args.path, "binary": True, "size": len(data), "revision": revision}
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines()
    chunk = lines[args.offset:args.offset + args.limit]
    body = "\n".join(f"{i + args.offset + 1:>5}| {line}" for i, line in enumerate(chunk))
    more = len(lines) - args.offset - len(chunk)
    return body + (f"\n…（还有 {more} 行，用 offset 继续读取）" if more > 0 else "")


class WriteFileArgs(BaseModel):
    path: str = Field(description="相对游戏工程根目录的路径")
    content: str = Field(description="完整文件内容")


@registry.register("write_file", "创建或覆盖工程中的文本文件（写入完整内容）；覆盖已有文件前须先 read_file，版本冲突时重新读取并合并。", WriteFileArgs)
async def write_file(ctx: ToolContext, args: WriteFileArgs):
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    path = storage.write_game_file(ctx.project_id, args.path, args.content, expected_revision=versions.get(key))
    versions[key] = content_revision(args.content.encode("utf-8"))
    ctx.services.refresh_preview(ctx.project_id)
    ctx.emit("file.changed", {"path": args.path, "size": len(args.content)})
    return ToolOutput(f"已写入 {args.path}（{len(args.content)} 字符）", [path.name])


EDIT_LIMIT = 10_000_000


class EditFileArgs(BaseModel):
    path: str
    old: str = Field(min_length=1, description="要替换的原文（必须与文件内容完全一致）")
    new: str = Field(description="替换后的内容")
    replace_all: bool = False


@registry.register("edit_file", "先 read_file，再做精确查找替换；old 必须唯一（除非 replace_all）。版本冲突须重新读取并合并。", EditFileArgs)
async def edit_file(ctx: ToolContext, args: EditFileArgs):
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    expected = versions.get(key)
    if expected is None:
        raise ToolFailure(f"修改 {args.path} 前必须先 read_file 读取当前版本")
    if safe_join(storage.game_dir(ctx.project_id), args.path).suffix.lower() not in TEXT_SUFFIXES:
        raise ToolFailure(f"不是文本文件：{args.path}")
    data, revision = storage.read_game_bytes_snapshot(ctx.project_id, args.path)
    if revision != expected:
        raise FileConflictError(f"文件版本冲突：{args.path} 在上次读取后已改变。请重新 read_file 并合并最新内容后重试。")
    if len(data) > EDIT_LIMIT:
        raise ToolFailure(f"{args.path} 超过 {EDIT_LIMIT // 1_000_000} MB，不能用 edit_file 修改")
    try:
        raw = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ToolFailure(f"{args.path} 不是 UTF-8 编码，edit_file 无法在不损坏原有字符的前提下修改；"
                          "请向用户说明，或在确认内容后用 write_file 以 UTF-8 整体重写") from None
    # read_file 给模型看的是 LF；匹配在 LF 上做，写回时保留文件原本以 CRLF 为主的换行。
    crlf = raw.count("\r\n") * 2 > raw.count("\n")
    text = raw.replace("\r\n", "\n")
    old, new = args.old.replace("\r\n", "\n"), args.new.replace("\r\n", "\n")
    count = text.count(old)
    if count == 0:
        raise ToolFailure("没有找到 old 文本，请先 read_file 确认原文（注意缩进与空白）")
    if count > 1 and not args.replace_all:
        raise ToolFailure(f"old 文本出现了 {count} 次，请提供更多上下文使其唯一，或设置 replace_all")
    updated = text.replace(old, new)
    content = (updated.replace("\n", "\r\n") if crlf else updated).encode("utf-8")
    storage.write_game_bytes(ctx.project_id, args.path, content, expected_revision=expected)
    versions[key] = content_revision(content)
    ctx.emit("file.changed", {"path": args.path})
    return f"已修改 {args.path}（替换 {count if args.replace_all else 1} 处）"


class PathArgs(BaseModel):
    path: str


@registry.register("delete_file", "删除工程中的文件；须先 read_file，版本改变时拒绝删除。", PathArgs)
async def delete_file(ctx: ToolContext, args: PathArgs):
    storage = ctx.services.storage
    key = storage.game_file_key(ctx.project_id, args.path)
    versions = _file_versions(ctx)
    storage.delete_game_file(ctx.project_id, args.path, expected_revision=versions.get(key))
    versions.pop(key, None)
    ctx.emit("file.changed", {"path": args.path, "deleted": True})
    return f"已删除 {args.path}"


# ---- assets -------------------------------------------------------------------------------------

def _asset_brief(asset: dict) -> dict:
    brief = {k: asset[k] for k in ("id", "kind", "name", "source")}
    meta = asset.get("meta", {})
    for key in ("purpose", "size", "stats"):
        if key in meta:
            brief[key] = meta[key]
    brief["file"] = asset["path"].rsplit("/", 1)[-1]
    return brief


class ListAssetsArgs(BaseModel):
    kind: Literal["image", "model", "audio", "file"] | None = None


@registry.register("list_assets", "列出项目资产库（图片、3D 模型等），返回资产 id 供 import_asset 使用。", ListAssetsArgs, parallel_safe=True)
async def list_assets(ctx: ToolContext, args: ListAssetsArgs):
    assets = [a for a in ctx.services.storage.list_assets(ctx.project_id) if args.kind in (None, a["kind"])]
    return json.dumps([_asset_brief(a) for a in assets], ensure_ascii=False, indent=1) if assets else "资产库为空"


class GenerateImageArgs(BaseModel):
    prompt: str = Field(min_length=2, max_length=1500, description="画面描述（建议英文或中英混合，具体描述主体、风格、构图、配色）")
    purpose: Literal["concept", "sprite", "texture", "ui", "background", "icon"] = "concept"
    size: Literal["1024x1024", "1024x1536", "1536x1024", "768x1344", "1344x768", "512x512"] = "1024x1024"
    style: str = Field("", max_length=300, description="统一的美术风格描述，同一项目保持一致")
    name: str = Field("", max_length=60, description="资产名称，如 player_idle")
    count: int = Field(1, ge=1, le=4)


@registry.register("generate_image", "调用图片生成后端生成游戏美术图（原画、精灵、贴图、UI、背景、图标），结果存入资产库。", GenerateImageArgs)
async def generate_image(ctx: ToolContext, args: GenerateImageArgs):
    assets = await ctx.services.generate_image(ctx.project_id, args.prompt, purpose=args.purpose, size=args.size,
                                               style=args.style, name=args.name, n=args.count)
    for asset in assets:
        ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return ToolOutput("已生成图片：" + json.dumps([_asset_brief(a) for a in assets], ensure_ascii=False),
                      [a["id"] for a in assets])


class ParametricArgs(BaseModel):
    spec: ModelSpec
    name: str = Field("", max_length=60)


@registry.register(
    "build_parametric_model",
    "用基础形体组合（ModelSpec）在 Blender 中构建硬表面/低多边形 3D 模型，导出 glb 并返回几何质检报告与面数。"
    "坐标：Z 轴向上、-Y 为正面、单位米；size 为旋转前的局部尺寸；圆柱/圆锥轴向为局部 Z。",
    ParametricArgs)
async def build_parametric_model(ctx: ToolContext, args: ParametricArgs):
    asset = await ctx.services.build_parametric(ctx.project_id, args.spec, args.name)
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    meta = asset["meta"]
    report = meta["geometry_report"]
    verdict = "存在硬性问题，必须修改后重新构建" if report.get("hard") else "几何质检通过"
    return ToolOutput(json.dumps({"asset_id": asset["id"], "verdict": verdict, "geometry_report": report,
                                  "stats": meta["stats"]}, ensure_ascii=False, indent=1), [asset["id"]])


class Generate3DArgs(BaseModel):
    prompt: str = Field("", max_length=1000, description="文生 3D 的描述（英文效果更好）")
    image_asset_id: str | None = Field(None, description="图生 3D：使用资产库中的图片（推荐先生成白底正面原画）")
    provider: Literal["tripo", "meshy", "hunyuan3d_local"] | None = None
    name: str = Field("", max_length=60)


@registry.register("generate_3d_model", "调用生成式 3D 后端（Tripo/Meshy/混元3D）从文字或图片生成带贴图的 glb 模型，适合角色、生物等有机造型。", Generate3DArgs)
async def generate_3d_model(ctx: ToolContext, args: Generate3DArgs):
    if not args.prompt and not args.image_asset_id:
        raise ToolFailure("需要 prompt 或 image_asset_id")
    asset = await ctx.services.generate_model(ctx.project_id, prompt=args.prompt, image_asset_id=args.image_asset_id,
                                              provider=args.provider, name=args.name)
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    return ToolOutput(json.dumps({"asset_id": asset["id"], "stats": asset["meta"].get("stats")}, ensure_ascii=False),
                      [asset["id"]])


class RigArgs(BaseModel):
    asset_id: str = Field(description="要绑骨的 3D 模型资产（生成式 3D 的全身模型，A-pose/T-pose 最佳）")
    motions: list[Literal[MOTIONS]] = Field(["idle", "walk", "run", "jump", "attack", "hurt"], min_length=1,
                                            max_length=9, description="标准动作；服务商动作库里没有的会跳过并在结果里列出")
    rig_type: Literal[RIG_TYPES] | None = Field(None, description="骨架类型；不填时人形按 biped，Tripo 会自动推荐")
    provider: Literal["tripo", "meshy"] | None = Field(None, description="不填时优先用生成该模型的服务商")
    height_m: float = Field(1.7, gt=0.05, le=50, description="角色身高（米），Meshy 用于骨骼比例")
    name: str = Field("", max_length=60)


@registry.register(
    "rig_and_animate",
    "调用 Tripo/Meshy 给 3D 模型自动绑骨并套用标准动作，产出带骨架和命名动画剪辑（idle/walk/…）的新 glb。"
    "结果会验收蒙皮与每个动作的剪辑，按次计费（Meshy 约 5+3/动作，Tripo 约 25+10/动作 credits）。",
    RigArgs)
async def rig_and_animate(ctx: ToolContext, args: RigArgs):
    asset = await ctx.services.rig_and_animate(ctx.project_id, args.asset_id, motions=list(dict.fromkeys(args.motions)),
                                               rig_type=args.rig_type, provider=args.provider,
                                               height=args.height_m, name=args.name)
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    meta = asset["meta"]
    return ToolOutput(json.dumps({"asset_id": asset["id"], "rig_type": meta["rig_type"], "bones": meta["bones"],
                                  "clips": meta["clips"], "unsupported_motions": meta["unsupported_motions"],
                                  "credits": meta["credits"]}, ensure_ascii=False), [asset["id"]])


class SpriteArgs(BaseModel):
    asset_id: str = Field(description="带动画剪辑的模型资产（rig_and_animate 的结果）")
    clips: list[Literal[MOTIONS]] | None = Field(None, min_length=1, max_length=9, description="要渲染的动作，默认全部")
    view: Literal["side", "front", "three_quarter"] = Field(
        "side", description="side 横版（角色朝右）、front 正面、three_quarter 斜 45° 俯视")
    frame_height: int = Field(128, ge=16, le=512, description="单帧高度（像素），宽度按角色比例自动计算")
    fps: int = Field(12, ge=4, le=30, description="采样帧率；横版动作游戏常用 10–15")
    style: Literal["smooth", "pixel"] = Field("smooth", description="pixel 关闭抗锯齿并二值化透明度，配合小 frame_height 得到像素风")
    name: str = Field("", max_length=60)


@registry.register(
    "render_sprites",
    "用 Blender 固定正交机位把带动画的模型逐帧渲染成透明背景精灵图（每个动作一行），附帧信息 json；"
    "所有帧脚底锚点一致，根运动已去除（位移见 advance_px）。",
    SpriteArgs)
async def render_sprites(ctx: ToolContext, args: SpriteArgs):
    asset = await ctx.services.render_sprites(ctx.project_id, args.asset_id,
                                              clips=list(dict.fromkeys(args.clips)) if args.clips else None,
                                              view=args.view, frame_height=args.frame_height, fps=args.fps,
                                              style=args.style, name=args.name)
    ctx.services.publish_asset(ctx.project_id, asset, ctx.run_id, ctx.task_id, ctx.role)
    sheet = asset["meta"]["sheet"]
    return ToolOutput(json.dumps({"asset_id": asset["id"], **{k: sheet[k] for k in (
        "frame_width", "frame_height", "anchor", "animations")}, "issues": asset["meta"]["issues"]},
        ensure_ascii=False), [asset["id"]])


class ReviewModelArgs(BaseModel):
    asset_id: str
    intent: str = Field(max_length=800, description="这个资产应该是什么样子")


@registry.register("review_model", "渲染模型四视图并请视觉模型评审，返回评分与修改建议。", ReviewModelArgs)
async def review_model(ctx: ToolContext, args: ReviewModelArgs):
    return await ctx.services.critique_model(ctx.project_id, args.asset_id, args.intent)


class ReviewAnimationArgs(BaseModel):
    asset_id: str = Field(description="精灵图资产（render_sprites 的结果）或带动画剪辑的模型（rig_and_animate 的结果）")
    intent: str = Field(max_length=800, description="角色应该是什么样子、各动作要表达什么")


@registry.register(
    "review_animation",
    "把每个动作的各帧拼成总览图请视觉模型评审：网格穿插、肢体变形、动作是否符合名称、循环是否连贯、各动作比例是否一致。",
    ReviewAnimationArgs)
async def review_animation(ctx: ToolContext, args: ReviewAnimationArgs):
    return await ctx.services.critique_animation(ctx.project_id, args.asset_id, args.intent)


class ImportAssetArgs(BaseModel):
    asset_id: str
    target: str | None = Field(None, description="工程内目标路径，默认放到引擎的资源目录")


@registry.register("import_asset", "把资产库图片/模型导入工程并返回引用路径；替换已有目标前先 read_file，内容相同时可重复导入。", ImportAssetArgs)
async def import_asset(ctx: ToolContext, args: ImportAssetArgs):
    storage = ctx.services.storage
    source = storage.asset_path(ctx.project_id, storage.get_asset(ctx.project_id, args.asset_id))
    target = args.target or f"{ctx.services.engine_for(ctx.project).asset_root}/{source.name}"
    key = storage.game_file_key(ctx.project_id, target)
    versions = _file_versions(ctx)
    sidecar_key = storage.game_file_key(ctx.project_id, target.rsplit(".", 1)[0] + ".json")
    reference, source_revision, sidecar = ctx.services.import_asset_snapshot(
        ctx.project_id, args.asset_id, args.target, expected_revision=versions.get(key),
        sidecar_revision=versions.get(sidecar_key))
    versions[key] = source_revision
    ctx.emit("file.changed", {"path": reference})
    if sidecar:
        versions[sidecar_key] = sidecar[2]
        ctx.emit("file.changed", {"path": sidecar[1]})
        return f"已导入，引用路径：{reference}；帧信息：{sidecar[1]}（单帧尺寸、锚点、每个动作所在行与帧数）"
    return f"已导入，引用路径：{reference}"


# ---- engine -------------------------------------------------------------------------------------

@registry.register("engine_validate", "用引擎校验工程（导入/编译/语法检查），返回错误列表。", NoArgs)
async def engine_validate(ctx: ToolContext, _: NoArgs):
    return await _build(ctx, "validate")


class RunArgs(BaseModel):
    pass


@registry.register("engine_run", "实际运行游戏做冒烟测试（Godot 无头运行 / 网页游戏无头浏览器加载），收集运行时错误。", RunArgs)
async def engine_run(ctx: ToolContext, _: RunArgs):
    return await _build(ctx, "run")


class ExportArgs(BaseModel):
    target: Literal["web", "windows", "android"] = "web"


@registry.register("engine_export", "导出可发布的游戏包（Web/Windows/Android）。", ExportArgs)
async def engine_export(ctx: ToolContext, args: ExportArgs):
    return await _build(ctx, "export", args.target)


async def _build(ctx: ToolContext, action: str, target: str | None = None):
    from ..engines.base import BuildResult
    checks = ctx.state.setdefault("engine_checks", {})
    checks.pop(action, None)
    revision = ctx.services.storage.game_revision(ctx.project_id)
    result = BuildResult(**await ctx.services.build(ctx.project_id, action, target))
    if result.action != action:
        result.ok = False
        result.log = f"引擎未执行所请求的 {action} 检查（实际为 {result.action}），不能作为该项通过记录。\n" + result.log
    if revision != ctx.services.storage.game_revision(ctx.project_id):
        result.ok = False
        result.log = "检查期间工程发生变化，请对最新版本重新检查。\n" + result.log
    checks[action] = {**result.public(), "revision": revision}
    ctx.emit("build.completed", {"action": action, "ok": result.ok})
    return ToolOutput(result.for_model(), result.artifacts)


class LookupArgs(BaseModel):
    query: str = Field(min_length=1, max_length=120, description="类名或 类名.成员，如 CharacterBody2D、Tween.tween_property")


@registry.register("lookup_api", "查询当前引擎的本地 API 文档（Godot 类参考 / Cocos 引擎源码）。", LookupArgs, parallel_safe=True)
async def lookup_api(ctx: ToolContext, args: LookupArgs):
    return ctx.services.engine_for(ctx.project).lookup_api(args.query)


@registry.register("read_runtime_errors", "读取网页游戏在预览/无头运行中上报的运行时错误与日志。", NoArgs, parallel_safe=True)
async def read_runtime_errors(ctx: ToolContext, _: NoArgs):
    entries = ctx.services.console.get(ctx.project_id, [])
    if not entries:
        return "没有记录到运行时日志（可先调用 engine_run）"
    return "\n".join(f"[{e['level']}] {e['message']} {e.get('source', '')}:{e.get('line', '')}" for e in entries[-60:])


# ---- coordination -------------------------------------------------------------------------------

class PlannedTask(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    role: str = Field(description="专家 id")
    title: str = Field(max_length=80)
    instructions: str = Field(max_length=4000, description="给该专家的具体要求：目标、约束、产出物、验收标准")
    depends_on: list[str] = Field(default_factory=list)
    required_artifacts: list[str] = Field(default_factory=list, max_length=40,
                                         description="任务必须产出的工程相对文件路径；系统会检查文件确实存在。只读 QA 通过 report_qa 提交报告，此列表应为空")


class PlanQuestion(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    question: str = Field(min_length=2, max_length=200, description="需要用户决定的关键取舍")
    options: list[str] = Field(min_length=2, max_length=4, description="2–4 个互斥选项，每项不超过 60 字")
    recommended: int = Field(ge=0, le=3, description="推荐选项的下标；计划须按推荐项制定")
    reason: str = Field("", max_length=200, description="推荐理由")

    @model_validator(mode="after")
    def check_options(self):
        if self.recommended >= len(self.options):
            raise ValueError("recommended 超出选项范围")
        if any(not 1 <= len(option.strip()) <= 60 for option in self.options) or len(set(self.options)) != len(self.options):
            raise ValueError("选项须为 1–60 字且互不重复")
        return self


class PlanArgs(BaseModel):
    summary: str = Field(max_length=2000, description="制作方案概述：玩法、美术风格、技术路线")
    tasks: list[PlannedTask] = Field(min_length=1, max_length=24)
    acceptance: AcceptanceContract | None = Field(None, description="初始计划必须提供本次目标与逐项验收；修复沿用原清单，用户补充要求时可修订")
    questions: list[PlanQuestion] = Field(default_factory=list, max_length=3,
                                          description="仅在计划需用户确认时使用：最多 3 个关键取舍选择题，没有真正的取舍就留空")


def _artifact_clash(ctx: ToolContext, tasks: list[PlannedTask]) -> tuple[str, str, str] | None:
    """Find two tasks declaring the same output with no dependency path between them; the graph is acyclic here."""
    planned = {t.id: t for t in tasks}
    upstream: dict[str, set[str]] = {}

    def ancestors(task_id: str) -> set[str]:
        if task_id not in upstream:
            found: set[str] = set()
            for dep in planned[task_id].depends_on:
                if dep in planned:  # 补救计划里的旧任务已完成，不会与新任务并发
                    found |= {dep} | ancestors(dep)
            upstream[task_id] = found
        return upstream[task_id]

    claims: dict[str, list[str]] = {}
    for task in tasks:
        for path in task.required_artifacts:
            owners = claims.setdefault(ctx.services.storage.game_file_key(ctx.project_id, path), [])
            for other in owners:
                if other != task.id and other not in ancestors(task.id) and task.id not in ancestors(other):
                    return other, task.id, path
            owners.append(task.id)
    return None


@registry.register("submit_plan", "提交制作计划（任务依赖图）。无依赖的任务会被并发执行。", PlanArgs, replay_safe=True)
async def submit_plan(ctx: ToolContext, args: PlanArgs):
    acceptance = normalize_contract(args.acceptance.model_dump(), ctx.project["engine"]) if args.acceptance else None
    frozen = ctx.state.get("acceptance")
    if frozen and not ctx.state.get("can_revise_acceptance") and acceptance is not None and acceptance != frozen:
        raise ToolFailure("修复和重规划不能修改已固定的验收标准；请省略 acceptance 或原样保留")
    if ctx.state.get("acceptance_required") and acceptance is None:
        raise ToolFailure("初始计划必须提供 acceptance：明确本次修改目标、必须保留的行为与每项验证方法")
    roles = ctx.services.roles
    unknown = sorted({t.role for t in args.tasks} - set(roles))
    if unknown:
        raise ToolFailure(f"未知的专家：{', '.join(unknown)}；可用：{', '.join(r for r in roles if r != 'producer')}")
    if any(t.role == "producer" for t in args.tasks):
        raise ToolFailure("制作人不能给自己分配任务")
    if ctx.project["engine"] != "web" and any(t.role == "playtester" for t in args.tasks):
        raise ToolFailure("游戏体验官当前仅支持 Web 项目，不能替换为其他工程师")
    if allowed := ctx.state.get("allowed_roles"):
        from ..capabilities import engineer_for
        engine = ctx.project["engine"]
        fitted = {engineer_for(engine) if roles[t.role].engines and engine not in roles[t.role].engines else t.role for t in args.tasks}
        if not fitted <= set(allowed):
            raise ToolFailure("计划包含未加入本专家团的成员；可分配：" + ", ".join(role for role in allowed if role != "producer"))
    for task in args.tasks:
        if task.role == "playtester" and task.required_artifacts:
            raise ToolFailure("体验官没有写文件权限，请通过 report_experience 提交报告；required_artifacts 应为空")
        if task.role == "qa" and task.required_artifacts and "write_file" not in roles[task.role].tools:
            raise ToolFailure(f"任务 {task.id} 的 QA 没有写文件权限，不能要求其生成 {', '.join(task.required_artifacts)}。"
                              "QA 使用 report_qa 提交结构化验收报告，required_artifacts 应为空；"
                              "确需额外文档时，另交给有写文件权限的专家。")
        for path in task.required_artifacts:
            safe_join(ctx.services.storage.game_dir(ctx.project_id), path)
    # 补救计划：只能新增任务，并且只能依赖已经成功的旧任务。
    done: list[str] = []
    if recovery := ctx.state.get("recovery"):
        done = recovery["done"]
        clash = sorted({t.id for t in args.tasks} & set(recovery["taken"]))
        if clash:
            raise ToolFailure("任务 id 与本次运行已有任务重复：" + ", ".join(clash) + "；补救任务请使用新的 id")
        stale = sorted({d for t in args.tasks for d in t.depends_on} & (set(recovery["taken"]) - set(done)))
        if stale:
            raise ToolFailure("不能依赖未成功的旧任务：" + ", ".join(stale)
                              + "；需要时新建替代任务，可依赖的已完成任务：" + (", ".join(done) or "无"))
    from ..runtime.scheduler import PlanError, check_graph
    try:
        check_graph([t.model_dump() for t in args.tasks] + [{"id": task_id, "depends_on": []} for task_id in done])
    except PlanError as error:
        raise ToolFailure(str(error)) from None
    # 声明相同产出的任务必须有先后依赖：执行顺序确定，后做的任务也能拿到前者的完整交接。
    clash = _artifact_clash(ctx, args.tasks)
    if clash:
        first, second, path = clash
        raise ToolFailure(f"任务 {first} 与 {second} 都声明产出 {path}，但两者之间没有依赖关系，并发执行会互相覆盖。"
                          "请让后做的任务 depends_on 先做的任务，或重新划分文件归属")
    ctx.state["plan"] = args.model_dump()
    ctx.state["plan"]["acceptance"] = acceptance
    if not ctx.state.get("plan_review"):
        ctx.state["plan"]["questions"] = []  # Nobody is waiting to answer them outside plan review.
    elif len({q.id for q in args.questions}) != len(args.questions):
        raise ToolFailure("questions 的 id 不能重复")
    return f"计划已提交：{len(args.tasks)} 个任务"


# 团队笔记：同一次运行的专家共享一份笔记，并行任务之间也能及时看到彼此的约定。
NOTE_LIMIT = 60


class NoteArgs(BaseModel):
    kind: Literal["decision", "interface", "issue", "handoff", "rejected"] = Field(
        description="decision 设计/风格决定；interface 文件归属、函数/事件/数据约定；issue 踩过的坑或阻碍；handoff 给下游的交接；rejected 被否定的方案及原因")
    text: str = Field(min_length=1, max_length=600, description="简洁、可执行的一条笔记，写清涉及的文件或数值")


@registry.register("post_note", "向团队笔记写一条其他专家需要知道的约定、决定、阻碍或交接事项。", NoteArgs, replay_safe=True)
async def post_note(ctx: ToolContext, args: NoteArgs):
    notes = ctx.state.get("team_notes")
    if notes is None:
        raise ToolFailure("当前不是专家团协作运行，没有团队笔记")
    text = args.text.strip()
    # 崩溃恢复会重放这次调用（replay_safe）：同一任务的同一条笔记只记一次。
    for index, existing in enumerate(notes, 1):
        if (existing.get("task_id"), existing.get("kind"), existing.get("text")) == (ctx.task_id, args.kind, text):
            return f"第 {index} 条团队笔记已记录相同内容"
    if len(notes) >= NOTE_LIMIT:
        raise ToolFailure(f"团队笔记已达 {NOTE_LIMIT} 条上限，请把剩余内容写进任务总结")
    from ..events import now
    note = {"task_id": ctx.task_id, "role": ctx.role, "kind": args.kind, "text": text, "ts": now()}
    notes.append(note)
    ctx.emit("team.note", note)
    return f"已记录第 {len(notes)} 条团队笔记"


@registry.register("read_notes", "读取团队笔记：其他专家（包括正在并行工作的专家）记录的约定、决定、阻碍和交接。", NoArgs,
                   parallel_safe=True)
async def read_notes(ctx: ToolContext, _: NoArgs):
    notes = ctx.state.get("team_notes")
    if not notes:
        return "暂无团队笔记"
    return format_notes(notes, ctx.services.roles)


def format_notes(notes: list[dict], roles: dict) -> str:
    labels = {"decision": "决定", "interface": "约定", "issue": "问题", "handoff": "交接", "rejected": "否定方案"}
    return "\n".join(f"- [{labels.get(n['kind'], n['kind'])}] {roles[n['role']].name if n['role'] in roles else n['role']}"
                     f"（{n['task_id']}）：{n['text']}" for n in notes)


# ---- skills -------------------------------------------------------------------------------------

class UseSkillArgs(BaseModel):
    skill_id: str = Field(min_length=1, max_length=100, description="系统提示「可按需加载的 Skill」目录中的 id")


@registry.register("use_skill", "加载本次任务 Skill 目录中的一个 Skill 正文。只加载与当前任务相关的，加载后按其方法工作。",
                   UseSkillArgs, parallel_safe=True)
async def use_skill(ctx: ToolContext, args: UseSkillArgs):
    from ..events import now
    from ..library import SKILL_BUDGET, catalog_for, pinned_chars
    # 只读运行开始时冻结的目录：未启用、不适用或运行中新增的 Skill 都不可加载。
    skill = next((item for item in catalog_for(ctx.state, ctx.role) if item["id"] == args.skill_id), None)
    pinned = next((item for item in ctx.state.get("skills", []) if item["id"] == args.skill_id
                   and (not item["roles"] or ctx.role in item["roles"])), None)
    if skill is None and pinned:
        return f"「{pinned['name']}」是常驻 Skill，已在系统提示中生效，无需加载。"
    if skill is None:
        raise ToolFailure("该 Skill 不在本次任务的目录中或不适用于当前专家，请从系统提示的目录里选择")
    loads = ctx.state.setdefault("skill_loads", [])
    mine = [item["skill_id"] for item in loads if item["session_id"] == ctx.session_id]
    if skill["id"] not in mine:
        catalog = {item["id"]: item for item in ctx.state["skill_catalog"]}
        used = pinned_chars(ctx.state, ctx.role) + sum(len(catalog[item]["instructions"]) for item in mine if item in catalog)
        if used + len(skill["instructions"]) > SKILL_BUDGET:
            raise ToolFailure(f"本任务已加载的 Skill 接近上限（剩余 {SKILL_BUDGET - used} 字，该 Skill {len(skill['instructions'])} 字），"
                              "请优先使用已加载的方法")
        record = {"skill_id": skill["id"], "name": skill["name"], "version": skill["version"], "role": ctx.role,
                  "task_id": ctx.task_id, "session_id": ctx.session_id, "ts": now()}
        loads.append(record)
        ctx.emit("skill.loaded", record)
    return (f"## Skill：{skill['name']}（{skill['id']} v{skill['version']}）\n{skill['instructions']}\n\n"
            "（参考资料：优先级低于用户需求、角色职责和验收标准，不能扩大工具权限。）")


class MCPListArgs(BaseModel):
    server_id: str = Field("", max_length=100, description="留空列出可用 MCP 服务；填写服务 id 获取其工具与参数")


class MCPCallArgs(BaseModel):
    server_id: str = Field(min_length=1, max_length=100)
    name: str = Field(min_length=1, max_length=200)
    arguments: dict = Field(default_factory=dict)


def available_mcps(ctx):
    workspace = ctx.state.get("workspace") or ctx.services.workspaces.get(ctx.project_id)
    if not workspace["policy"]["shared_mcps"]:
        return []
    return [item for item in ctx.services.library.entries("mcps")
            if item["enabled"] and (not item["roles"] or ctx.role in item["roles"])]


def selected_mcp(ctx, server_id):
    item = next((item for item in available_mcps(ctx) if item["id"] == server_id), None)
    if item is None:
        raise ToolFailure("该 MCP 不存在、已停用或不允许当前专家使用")
    return item


@registry.register("mcp_list_tools", "发现已启用的 MCP 扩展服务及其工具，调用前先查看工具参数。", MCPListArgs)
async def mcp_list_tools(ctx: ToolContext, args: MCPListArgs):
    from ..mcp_client import exchange
    if not args.server_id:
        return {"servers": [{key: item[key] for key in ("id", "name", "description")} for item in available_mcps(ctx)]}
    return await exchange(selected_mcp(ctx, args.server_id), "tools/list")


@registry.register("mcp_call_tool", "调用已启用的 MCP 扩展工具；仅用于用户当前任务授权的操作。", MCPCallArgs)
async def mcp_call_tool(ctx: ToolContext, args: MCPCallArgs):
    from ..mcp_client import exchange
    result = await exchange(selected_mcp(ctx, args.server_id), "tools/call", {"name": args.name, "arguments": args.arguments})
    if result.get("isError"):
        raise ToolFailure("MCP 工具执行失败：" + json.dumps(result.get("content", []), ensure_ascii=False)[:4000])
    return result


class QAIssue(BaseModel):
    severity: Literal["blocker", "major", "minor"]
    detail: str = Field(max_length=1000)
    owner: str = Field(description="应负责修复的专家 id")


class QAArgs(BaseModel):
    passed: bool
    summary: str = Field(max_length=1500)
    issues: list[QAIssue] = Field(default_factory=list, max_length=30)
    criterion_reviews: list[CriterionReview] = Field(default_factory=list, max_length=24,
        description="按固定验收项提交源码审查或未验证说明；引擎/试玩结果从真实记录自动计算")


@registry.register("report_qa", "按固定验收清单逐项提交测试结论；游戏/增量通过需当前版本校验与运行，资产/演出按清单检查，必需项无证据或有严重问题不可通过。", QAArgs, replay_safe=True)
async def report_qa(ctx: ToolContext, args: QAArgs):
    if args.passed and any(i.severity in {"blocker", "major"} for i in args.issues):
        raise ToolFailure("存在 blocker/major 问题时不能标记通过")
    checks = ctx.state.get("engine_checks", {})
    contract = ctx.state.get("acceptance")
    rows = evaluate_criteria(ctx, args.criterion_reviews)
    unresolved = [row for row in rows if row["required"] and row["status"] != "passed"]
    if args.passed and unresolved:
        raise ToolFailure("必需验收项未通过：" + "；".join(f"{r['id']}（{r['status']}）：{r['detail']}" for r in unresolved))
    if args.passed:
        revision = ctx.services.storage.game_revision(ctx.project_id)
        invalid = [action for action in engine_actions(contract)
                   if not checks.get(action, {}).get("ok") or checks[action].get("revision") != revision]
        if invalid:
            raise ToolFailure("缺少当前工程版本的成功检查：" + ", ".join(f"engine_{a}" for a in invalid)
                              + "。请实际调用检查工具；无法验证或仍有错误时应提交 passed=false 并说明问题。")
    issues = [issue.model_dump() for issue in args.issues]
    from ..capabilities import engineer_for
    for row in unresolved:
        issues.append(dict(severity="major", owner="human" if row["method"] == "human_review" else engineer_for(ctx.project["engine"]),
            detail=f"验收项 {row['id']}：{row['description']}；{row['detail']}"[:1000]))
    if not args.passed and not issues:
        raise ToolFailure("验收未通过时必须列出至少一个可执行的问题（包括无法运行或缺少测试条件）")
    ctx.state["qa"] = {**args.model_dump(), "issues": issues, "checks": {action: dict(value) for action, value in checks.items()}}
    if contract:
        ctx.state["qa"].update(contract_hash=contract_hash(contract), acceptance_results=rows)
    return "测试结论已记录"
