"""HTTP + WebSocket surface of the core (see docs/api.md)."""
import asyncio
import base64
import binascii
import os
import struct
import tempfile
import uuid
from contextlib import asynccontextmanager, closing
from pathlib import Path
from typing import Literal
from urllib.parse import unquote, urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.background import BackgroundTask
from typing_extensions import TypedDict

from . import __version__
from .config import home
from .creation_requests import ProjectDetails, ProjectIn, ProjectRecord
from .creation_discussion import router as creation_discussion_router
from .events import Ping, Pong
from . import tools as _tools  # noqa: F401 — registers the built-in tools
from .modeling.spec import ModelSpec
from .library import LibraryConflict
from .pixel_effects import PixelEffectSheet
from .library_api import router as library_router
from .cloud_model.local_api import router as cloud_model_router
from .skill_market_api import router as skill_market_router
from .project_hub import router as project_hub_router
from .development_api import router as development_router
from .capability_api import router as capability_router
from .game_components_api import router as game_components_router
from .model_api import router as model_router
from .storage_api import router as storage_router
from .commerce_api import router as commerce_router
from .publishing_api import router as publishing_router
from .gallery_api import router as gallery_router
from .promo_api import router as promo_router
from .history_api import router as history_router
from .examples_api import router as examples_router
from .example_tuning import router as example_tuning_router
from .game_tuning import router as game_tuning_router
from .co_play import router as co_play_router
from .evolution import router as evolution_router
from .play_exploration_api import router as play_exploration_router
from .director_api import router as director_router
from .mechanics_api import router as mechanics_router
from .design_experiments import router as design_experiments_router
from .documentary import router as documentary_router
from .adaptive_director import router as adaptive_router
from .player_cohort import router as cohort_router
from .player_twins import router as twin_router
from .game_mind import router as game_mind_router
from .templates_api import router as templates_router
from .godot_slots import router as godot_slots_router
from .godot_feedback import router as godot_feedback_router
from .community_api import public_router as community_public_router, router as community_router
from .community_commerce_api import public_router as community_shop_router, router as community_sales_router
from .player_api import router as player_router
from .canvas_api import require_canvas_revision, router as canvas_router
from .effects_api import router as effects_router
from .canvas_generation import CanvasGenerationJobs, router as canvas_generation_router
from .canvas_playtest import router as canvas_playtest_router
from .canvas_workflows import CanvasWorkflows, router as canvas_workflow_router
from .character_workflow import router as character_workflow_router
from .blockout_api import router as blockout_router
from .page_layout import router as page_layout_router
from .avatar_animations import router as avatar_animations_router
from .avatar_motion_bakes import router as avatar_motion_bakes_router, close as close_motion_bakes
from .workspace_api import router as workspace_router
from .replay_api import router as replay_router
from .task_changes_api import router as task_changes_router
from .mcp_apps import list_apps, router as mcp_apps_router
from .iteration_api import router as iteration_router
from .experience_goal_api import router as experience_goal_router
from .runtime_api import router as runtime_router
from .conversation_api import router as conversation_router
from .verification_api import router as verification_router
from . import wechat_review
from .project_transfer import recover_project_imports, router as project_transfer_router
from .submissions import AttachmentIn, PlanDecisionIn, ResumeIn, Submission as RunIn
from .always_on import AlwaysOn
from .providers import image as image_providers
from .providers import model3d as model3d_providers
from .providers import game_audio, tts, video
from .runtime.team import Team
from .steering_memory import SteeringMemoryScope
from .runtime.rollout import RecoveryRequired, RunLease
from .quality import Quality
from .iteration import CreationStage
from .services import Services
from .onboarding import OnboardingState
from .visual import VisualDecision
from .security import Access, CreatorBoundary, RESOURCE_API
from .preview import ordinary_file
from .project_assets import MediaKind, ReuseProjectAsset, copy_project_asset, search_project_assets
from .storage import FileConflictError, PathError, TEXT_SUFFIXES, _atomic_write, safe_join, write_archive
from .tools import builtin as _builtin  # noqa: F401

@asynccontextmanager
async def lifespan(app: FastAPI):
    profile = home().resolve()
    try:
        lease = RunLease(profile)
    except RecoveryRequired as error:
        raise RuntimeError(f"数据目录已由另一个若境 Core 使用：{profile}。请关闭原服务或设置单独的 RUOJING_HOME。") from error
    with closing(lease):
        async with core_services(app):
            yield


@asynccontextmanager
async def core_services(app: FastAPI):
    app.state.access = Access()
    services = Services.create()
    recover_project_imports(services)
    app.state.services = services
    app.state.onboarding = OnboardingState(services.settings)
    app.state.canvas_generations = CanvasGenerationJobs(services)
    app.state.canvas_workflows = CanvasWorkflows(services, app.state.canvas_generations)
    app.state.team = Team(services)
    app.state.gateway = app.state.team.gateway
    app.state.always_on = AlwaysOn(services, app.state.gateway)
    await app.state.team.restore()
    app.state.always_on.start()
    services.library.sources.start()
    services.scene_observer.start()
    try:
        yield
    finally:
        await close_motion_bakes(services)
        await app.state.canvas_workflows.close()
        await app.state.canvas_generations.close()
        services.market_login.close()
        await app.state.always_on.close()
        await services.close_runtime(app.state.team)


app = FastAPI(title="若境 Core", version=__version__, lifespan=lifespan)
app.include_router(verification_router)
app.include_router(project_transfer_router)
app.include_router(mcp_apps_router)
app.include_router(replay_router)
app.include_router(task_changes_router)
app.include_router(iteration_router)
app.include_router(experience_goal_router)
app.include_router(runtime_router)
app.include_router(conversation_router)
app.include_router(library_router)
app.include_router(skill_market_router)
app.include_router(project_hub_router)
app.include_router(development_router)
app.include_router(capability_router)
app.include_router(game_components_router)
app.include_router(model_router)
app.include_router(cloud_model_router)
app.include_router(storage_router)
app.include_router(commerce_router)
app.include_router(publishing_router)
app.include_router(gallery_router)
app.include_router(promo_router)
app.include_router(history_router)
app.include_router(examples_router)
app.include_router(example_tuning_router)
app.include_router(game_tuning_router)
app.include_router(co_play_router)
app.include_router(evolution_router)
app.include_router(play_exploration_router)
app.include_router(director_router)
app.include_router(mechanics_router)
app.include_router(documentary_router)
app.include_router(design_experiments_router)
app.include_router(adaptive_router)
app.include_router(twin_router)
app.include_router(cohort_router)
app.include_router(game_mind_router)
app.include_router(creation_discussion_router)
app.include_router(templates_router)
app.include_router(godot_slots_router)
app.include_router(godot_feedback_router)
app.include_router(community_router)
app.include_router(community_sales_router)
app.include_router(player_router)
app.include_router(community_shop_router)
app.include_router(community_public_router)
app.include_router(blockout_router)
app.include_router(page_layout_router)
app.include_router(canvas_router)
app.include_router(effects_router)
app.include_router(canvas_generation_router)
app.include_router(canvas_playtest_router)
app.include_router(canvas_workflow_router)
app.include_router(character_workflow_router)
app.include_router(avatar_animations_router)
app.include_router(avatar_motion_bakes_router)
app.include_router(workspace_router)
app.add_middleware(CreatorBoundary)


def services(request: Request) -> Services:
    svc = request.app.state.services
    if not svc.base_url:
        # Remember where this service actually listens (random port in the desktop app).
        svc.base_url = str(request.base_url).rstrip("/")
    return svc


def _project(request: Request, pid: str) -> dict:
    try:
        return services(request).storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None


@app.exception_handler(PathError)
async def path_error(_, error: PathError):
    return JSONResponse({"detail": str(error)}, status_code=400)


# ---- basics -------------------------------------------------------------------------------------

class HealthStatus(TypedDict):
    ok: bool
    version: str


class OnboardingStatus(TypedDict):
    required: bool
    completed: bool


class ResourceGrant(TypedDict):
    url: str
    expires_in: int


@app.get("/api/health")
async def health() -> HealthStatus:
    return {"ok": True, "version": __version__}


class PairIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)


@app.post("/api/access/pair")
async def pair(request: Request, body: PairIn):
    token = request.app.state.access.pair(body.code.strip())
    if token is None:
        raise HTTPException(401, "配对码无效或已使用，请使用本次后端启动时显示的配对码")
    return {"token": token}


class ResourceIn(BaseModel):
    path: str = Field(min_length=1, max_length=2000)


@app.post("/api/access/url")
async def resource_url(request: Request, body: ResourceIn) -> ResourceGrant:
    try:
        parsed = urlsplit(body.path)
    except ValueError:
        raise HTTPException(400, "无效资源地址") from None
    path = unquote(parsed.path)
    if parsed.scheme or parsed.netloc or parsed.fragment or not path.startswith("/") or "\\" in path or "__ticket" in parsed.query:
        raise HTTPException(400, "资源地址必须为应用内相对地址")
    if path.startswith("/play/"):
        parts = path.split("/", 3)
        if len(parts) != 4:
            raise HTTPException(400, "无效预览地址")
        _project(request, parts[2])
        try:
            url = services(request).preview.grant(parts[2], parts[3] or "index.html", request.state.creator_origin)
        except (ValueError, OSError):
            raise HTTPException(404, "预览资源不存在") from None
        return {"url": url + ("?" + parsed.query if parsed.query else ""), "expires_in": 3600}
    websocket = path == "/api/ws"
    if not websocket and not path.startswith("/files/") and not RESOURCE_API.fullmatch(path):
        raise HTTPException(400, "该接口不支持资源票据")
    ticket = request.app.state.access.issue(path, parsed.query, websocket=websocket)
    base = str(request.base_url).rstrip("/")
    if websocket:
        base = base.replace("http://", "ws://", 1).replace("https://", "wss://", 1)
    return {"url": base + parsed.path + "?" + (parsed.query + "&" if parsed.query else "") + "__ticket=" + ticket,
            "expires_in": 30 if websocket else 300}


@app.get("/api/settings")
async def get_settings(request: Request):
    return services(request).settings.masked()


@app.get("/api/onboarding")
async def get_onboarding(request: Request) -> OnboardingStatus:
    return request.app.state.onboarding.status()


@app.post("/api/onboarding/complete")
async def complete_onboarding(request: Request) -> OnboardingStatus:
    return request.app.state.onboarding.complete()


@app.put("/api/settings")
async def put_settings(request: Request, patch: dict):
    try:
        masked = services(request).settings.update(patch)
    except ValueError as error:
        # Validation messages intentionally omit settings values (which may contain secrets).
        from pydantic import ValidationError
        detail = "；".join(e["msg"] for e in error.errors()) if isinstance(error, ValidationError) else str(error)
        raise HTTPException(422, detail) from None
    services(request).reload()
    if "concurrency" in patch and (jobs := getattr(request.app.state, "canvas_generations", None)):
        jobs.wake_workflows()
    return masked


@app.get("/api/roles")
async def roles(request: Request):
    return [role.public() for role in services(request).roles.values()]


# Engine and provider status probe the local machine (PATH lookups, toolchain subprocesses), so
# these handlers are plain functions: they run in the threadpool and leave the event loop free.
@app.get("/api/engines")
def engines(request: Request):
    return services(request).engine_status()


@app.get("/api/engines/paths")
def engine_paths(request: Request):
    from .trailer import media_tools
    svc = services(request)
    paths = {f"{engine_id if engine_id != 'cocos' else 'cocos_creator'}_path": svc.engines[engine_id].executable()
             for engine_id in ("godot", "cocos", "unity", "unreal")}
    ffmpeg, ffprobe = media_tools(svc.settings)
    paths.update(blender_path=svc.blender.executable(), browser_path=svc.engines["web"].browser(),
                 node_path=svc.engines["web"].node(), ffmpeg_path=ffmpeg, ffprobe_path=ffprobe)
    return {key: str(Path(value).resolve()) if value else None for key, value in paths.items()}


@app.get("/api/engines/toolchains")
def toolchain_environments(request: Request):
    from .engines.toolchain import LocalToolchain
    return {key: engine.environment() for key, engine in services(request).engines.items()
            if isinstance(engine, LocalToolchain)}


@app.get("/api/providers")
def providers(request: Request):
    settings = services(request).settings
    image = [dict(id=pid, name=cls.name, configured=cls(settings.get(f"image.{pid}", {})).configured())
             for pid, cls in image_providers.PROVIDERS.items()]
    blender = services(request).blender.executable()
    model3d = [dict(id="parametric", name="参数化建模（Blender）", configured=bool(blender), modes=["parametric"])]
    model3d += [dict(id=pid, name=cls.name, configured=cls(settings.get(f"model3d.{pid}", {})).configured(),
                     modes=list(cls.modes)) for pid, cls in model3d_providers.PROVIDERS.items()]
    speech = [dict(id=key, name=name, configured=tts.configured(key, settings.get(f"tts.{key}")))
              for key, name in tts.NAMES.items()]
    videos = [dict(id=key, name=name, configured=video.configured(settings.get(f"video.{key}")))
              for key, name in video.NAMES.items()]
    return {"image": image, "video": videos, "model3d": model3d, "tts": speech}


# ---- projects -----------------------------------------------------------------------------------

class ProjectOpen(ProjectDetails):
    engine: Literal["godot", "web", "dsl", "aot", "wechat", "android", "cocos", "unity", "unreal"]
    dimension: Literal["2d", "3d"]
    quality: Quality | None = None
    directory: str = Field(min_length=1, max_length=2000)
    creation_stage: CreationStage = "refine"


PROJECT_RESPONSE = {200: {"model": ProjectRecord}}


@app.get("/api/projects", responses={200: {"model": list[ProjectRecord]}})
async def list_projects(request: Request):
    return services(request).storage.list_projects()


@app.post("/api/projects", responses=PROJECT_RESPONSE)
async def create_project(request: Request, body: ProjectIn):
    from . import creation_requests
    svc = services(request)
    if body.dimension not in svc.engines[body.engine].dimensions:
        raise HTTPException(400, "该引擎不支持所选维度")
    parent = body.parent_directory if body.parent_directory is not None else svc.settings.get("creation.project_directory", "")
    try:
        if body.request_id or body.plugin_type:
            payload = body.model_dump(exclude={"request_id"})
            if not body.plugin_type:
                payload.pop("plugin_type")
            return creation_requests.create_project(svc, payload, body.request_id or uuid.uuid4().hex)
        project = svc.storage.create_project(body.name, body.engine, body.dimension, body.description,
                                             body.quality or svc.settings.get("creation.quality", "high"), parent_directory=parent,
                                             creation_stage=body.creation_stage,
                                             validation_brief=body.validation_brief.model_dump() if body.validation_brief else None)
        svc.ensure_scaffold(project["id"])
    except creation_requests.CreationConflict as error:
        raise HTTPException(409, str(error)) from error
    except PathError:
        raise  # Use the shared HTTP 400 response for project directory errors.
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except OSError as error:
        raise HTTPException(400, "无法创建工程，请检查保存位置、磁盘空间与写入权限") from error
    return svc.storage.get_project(project["id"])


@app.post("/api/projects/open", responses=PROJECT_RESPONSE)
async def open_project(request: Request, body: ProjectOpen):
    svc = services(request)
    if body.dimension not in svc.engines[body.engine].dimensions:
        raise HTTPException(400, "该引擎不支持所选维度")
    try:
        project = svc.storage.create_project(body.name, body.engine, body.dimension, body.description,
            body.quality or svc.settings.get("creation.quality", "high"), source_directory=body.directory,
            creation_stage=body.creation_stage)
        # Opening an existing project must not write a scaffold into user source.
        return svc.refresh_preview(project["id"])
    except OSError as error:
        raise HTTPException(400, "无法打开工程，请检查文件夹位置与访问权限") from error


@app.get("/api/projects/{pid}", responses=PROJECT_RESPONSE)
async def get_project(request: Request, pid: str):
    return _project(request, pid)


@app.patch("/api/projects/{pid}", responses=PROJECT_RESPONSE)
async def edit_project(request: Request, pid: str, body: ProjectDetails):
    _project(request, pid)
    svc = services(request)
    project = svc.storage.update_project(pid, **body.model_dump(exclude_unset=True))
    svc.bus.publish("project.updated", pid, {"project": project})
    return project


@app.get("/api/projects/{pid}/download")
def download_project(request: Request, pid: str):
    project = _project(request, pid)
    team = request.app.state.team
    if any(not task.done() and team.runs[rid]["project_id"] == pid for rid, task in list(team.active.items())):
        raise HTTPException(409, "项目正在制作中，请等待完成或取消运行后下载工程")
    fd, name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    archive = Path(name)
    try:
        services(request).storage.export_game(pid, archive)
    except Exception:
        archive.unlink(missing_ok=True)
        raise
    filename = "".join(c for c in project["name"] if c.isalnum() or c in "-_ ").strip() or pid
    return FileResponse(archive, media_type="application/zip", filename=f"{filename}-source.zip",
                        background=BackgroundTask(archive.unlink, missing_ok=True))


@app.get("/api/projects/{pid}/artifact")
def download_artifact(request: Request, pid: str, path: str):
    _project(request, pid)
    root = services(request).storage.game_dir(pid)
    target = safe_join(root, path)
    if not target.exists():
        raise HTTPException(404, "构建产物不存在，请重新导出")
    # An HTML export needs its JS/WASM/assets alongside it to be playable.
    if target.suffix.lower() == ".html" and "build" in target.relative_to(root).parts:
        target = target.parent
    if target.is_file():
        return FileResponse(target, filename=target.name)
    fd, name = tempfile.mkstemp(suffix=".zip")
    os.close(fd)
    archive = Path(name)
    try:
        write_archive(target, archive)
    except Exception:
        archive.unlink(missing_ok=True)
        raise
    return FileResponse(archive, media_type="application/zip", filename=f"{target.name}.zip",
                        background=BackgroundTask(archive.unlink, missing_ok=True))


@app.delete("/api/projects/{pid}")
async def delete_project(request: Request, pid: str):
    _project(request, pid)
    await request.app.state.canvas_workflows.cancel_project(pid)
    await request.app.state.canvas_generations.cancel_project(pid)
    team: Team = request.app.state.team
    for rid, run in list(team.runs.items()):
        if run["project_id"] == pid:
            await team.cancel(rid)
    svc = services(request)
    svc.preview.revoke(pid)
    svc.storage.delete_project(pid)
    team.forget_project(pid)
    return {"ok": True}


@app.get("/api/assets")
async def all_assets(
    request: Request,
    kind: Literal["image", "model", "video", "audio", "file"] | None = None,
    project_id: str | None = None,
):
    store = services(request).storage
    items = []
    for project in store.list_projects():
        pid = project["id"]
        if project_id and pid != project_id:
            continue
        try:
            project_assets = store.list_assets(pid)
        except (KeyError, OSError, ValueError):
            continue
        for asset in project_assets:
            if kind is not None and asset.get("kind") != kind:
                continue
            items.append({
                **asset,
                "project_id": pid,
                "project_name": project.get("name", pid),
                "project_engine": project.get("engine"),
            })
    items.sort(key=lambda item: str(item.get("created_at") or ""), reverse=True)
    return items


@app.get("/api/projects/{pid}/assets")
async def assets(request: Request, pid: str):
    _project(request, pid)
    return services(request).storage.list_assets(pid)


@app.get("/api/projects/{pid}/asset-library")
def asset_library(request: Request, pid: str, query: str = Query("", max_length=120), kind: MediaKind | None = None):
    _project(request, pid)
    return {"assets": search_project_assets(services(request).storage, pid, query, kind)}


@app.post("/api/projects/{pid}/asset-library/reuse")
def reuse_asset(request: Request, pid: str, body: ReuseProjectAsset):
    _project(request, pid)
    svc = services(request)
    try:
        asset, created = copy_project_asset(svc.storage, pid, body)
    except KeyError:
        raise HTTPException(404, "源项目或素材不存在") from None
    except (OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from None
    if created:
        svc.publish_asset(pid, asset)
    return asset


@app.get("/api/projects/{pid}/files")
async def files(request: Request, pid: str):
    _project(request, pid)
    return services(request).storage.file_tree(pid)


class FileSnapshot(TypedDict):
    path: str
    content: str
    revision: str
    truncated: bool


@app.get("/api/projects/{pid}/file")
async def file(request: Request, pid: str, path: str) -> FileSnapshot:
    _project(request, pid)
    try:
        return _file_snapshot(services(request), pid, path)
    except FileNotFoundError:
        raise HTTPException(404, "文件不存在") from None


EDITOR_LIMIT = 200_000


def _file_snapshot(svc: Services, pid: str, path: str) -> FileSnapshot:
    if Path(path).suffix.lower() not in TEXT_SUFFIXES:
        raise HTTPException(415, "该文件不支持文本编辑，请下载后使用对应软件打开")
    data, revision = svc.storage.read_game_bytes_snapshot(pid, path)
    try:
        content = data.decode("utf-8").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeDecodeError:
        raise HTTPException(415, "文件不是 UTF-8 文本，请下载后使用对应软件打开") from None
    return {"path": path, "content": content[:EDITOR_LIMIT], "revision": revision,
            "truncated": len(content) > EDITOR_LIMIT}


class FileIn(BaseModel):
    content: str = Field(max_length=EDITOR_LIMIT)
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


@app.put("/api/projects/{pid}/file")
async def save_file(request: Request, pid: str, path: str, body: FileIn) -> FileSnapshot:
    _project(request, pid)
    svc = services(request)
    try:
        snapshot = _file_snapshot(svc, pid, path)
        if snapshot["truncated"]:
            raise HTTPException(413, "文件超过 200000 字，请在本地编辑以免丢失内容")
        svc.storage.write_game_file(pid, path, body.content, expected_revision=body.expected_revision)
        project = svc.storage.update_project(pid)
        svc.bus.publish("project.updated", pid, {"project": project})
        svc.bus.publish("file.updated", pid, {"path": path})
        return _file_snapshot(svc, pid, path)
    except FileNotFoundError:
        raise HTTPException(404, "文件不存在") from None
    except FileConflictError:
        raise HTTPException(409, "文件已被专家或其他窗口修改。请保留当前修改，重新加载最新文件后合并。") from None


class ImageIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=1500)
    purpose: Literal["concept", "sprite", "texture", "ui", "background", "icon"] = "concept"
    size: str = Field("1024x1024", pattern=r"^\d{3,4}x\d{3,4}$")
    provider: str | None = None
    reference_asset_id: str | None = Field(None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    style: str = ""


@app.post("/api/projects/{pid}/images")
async def create_image(request: Request, pid: str, body: ImageIn):
    _project(request, pid)
    svc = services(request)
    try:
        created = await svc.generate_image(pid, body.prompt, purpose=body.purpose, size=body.size,
                                           provider=body.provider, style=body.style, reference_asset_id=body.reference_asset_id)
    except (KeyError, FileNotFoundError):
        raise HTTPException(404, "未找到生成所需的资产或文件") from None
    except (image_providers.ImageError, ValueError) as error:
        raise HTTPException(400, str(error)) from None
    for asset in created:
        svc.publish_asset(pid, asset)
    return created[0]


@app.post("/api/settings/tts/preview", response_class=Response, responses={
    200: {"content": {mime: {"schema": {"type": "string", "format": "binary"}} for mime in ("audio/mpeg", "audio/wav")}}
})
async def preview_speech(request: Request, body: tts.SpeechInput):
    try:
        audio, suffix, _, _ = await services(request).speech_audio(body)
    except tts.SpeechError as error:
        raise HTTPException(400, str(error)) from None
    return Response(audio, media_type="audio/wav" if suffix == ".wav" else "audio/mpeg",
                    headers={"Cache-Control": "no-store"})


@app.post("/api/projects/{pid}/speech")
async def create_speech(request: Request, pid: str, body: tts.SpeechInput):
    _project(request, pid)
    svc = services(request)
    try:
        asset = await svc.generate_speech(pid, body)
    except tts.SpeechError as error:
        raise HTTPException(400, str(error)) from None
    svc.publish_asset(pid, asset)
    return asset


@app.post("/api/projects/{pid}/game-audio", status_code=201)
async def create_game_audio(request: Request, pid: str, body: game_audio.GameAudioInput):
    _project(request, pid)
    svc = services(request)
    try:
        asset = await svc.generate_game_audio(pid, body)
    except game_audio.GameAudioError as error:
        status = {"NOT_CONFIGURED": 409, "INVALID_ARGUMENTS": 422}.get(error.error_code, 502)
        raise HTTPException(status, str(error)) from None
    svc.publish_asset(pid, asset)
    return asset


UPLOAD_LIMIT = 20 * 1024 * 1024
# 只收可直接作为参考或导入工程的格式；不收 html/svg 等可执行内容。
UPLOAD_KINDS = {".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image", ".gif": "image",
                ".mp4": "video", ".webm": "video",
                ".glb": "model", ".vrm": "model", ".obj": "model", ".fbx": "model",
                ".mp3": "audio", ".wav": "audio", ".ogg": "audio",
                ".txt": "file", ".md": "file", ".json": "file", ".csv": "file", ".docx": "file", ".vrma": "file"}


class UploadIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    data: str = Field(min_length=1, max_length=(UPLOAD_LIMIT + 2) // 3 * 4)  # base64
    pixel_effect: PixelEffectSheet | None = None
    request_id: str | None = Field(None, min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")


class LocalModelIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    path: str = Field(min_length=1, max_length=2000)
    request_id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")


@app.post("/api/projects/{pid}/imports/local-model")
def import_local_model(request: Request, pid: str, body: LocalModelIn):
    """Authenticated local-file handoff, copied into project storage; never exposes a file URL."""
    _project(request, pid)
    source = Path(body.path)
    if not source.is_absolute() or source.suffix.lower() not in {".glb", ".vrm"}:
        raise HTTPException(400, "请选择本机 GLB / VRM 的绝对路径")
    limit = 200 * 1024 * 1024
    try:
        if not source.is_file():
            raise OSError("模型文件不存在")
        if source.stat().st_size > limit:
            raise HTTPException(413, "模型超过 200 MB")
        with source.open("rb") as stream:
            content = stream.read(limit + 1)
    except OSError:
        raise HTTPException(400, "无法读取所选模型文件") from None
    if len(content) > limit:
        raise HTTPException(413, "模型超过 200 MB")
    from .modeling.validation import _document
    try:
        _document(content)
    except (ValueError, TypeError, KeyError, struct.error):
        raise HTTPException(400, "所选文件不是完整的 GLB / VRM 容器") from None
    from . import creation_requests
    svc = services(request)
    try:
        asset, created = creation_requests.upload_asset(svc.storage, pid, body.request_id, name=source.stem[:110] + source.suffix.lower(),
            kind="model", content=content, source="local_import", metadata=dict(bytes=len(content), original_name=source.name), preview_data=None)
    except creation_requests.CreationConflict as error:
        raise HTTPException(409, str(error)) from None
    if created:
        svc.publish_asset(pid, asset)
    return asset


def _upload_source(sheet: PixelEffectSheet | None) -> str:
    """特效图集按来源区分：pixelfx 像素特效、若境自制 2D／3D 特效；其余为用户附件。"""
    if not sheet:
        return "upload"
    if sheet.composition:
        return "effect_custom"
    if sheet.style == "pixel":
        return "pixelfx"
    return "effect_3d" if sheet.dimension == "3d" else "effect_2d"


@app.post("/api/projects/{pid}/uploads")
async def upload_asset(request: Request, pid: str, body: UploadIn):
    """用户附件存入项目资产库（来源 upload），专家可用 list_assets / import_asset 使用。"""
    _project(request, pid)
    name = Path(body.name.replace("\\", "/")).name
    suffix = Path(name).suffix.lower()
    kind = UPLOAD_KINDS.get(suffix)
    if not kind:
        raise HTTPException(415, "暂不支持该类型的附件，可上传图片、视频（mp4/webm）、3D 模型（glb/vrm/obj/fbx）、VRMA 动作、音频、Word（docx）与文本资料")
    try:
        content = base64.b64decode(body.data, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "附件内容无法解析，请重新选择文件") from None
    if not content:
        raise HTTPException(400, "附件是空文件")
    if len(content) > UPLOAD_LIMIT:
        raise HTTPException(413, "附件超过 20 MB")
    svc = services(request)
    metadata = {"bytes": len(content)}
    preview_data = None
    if body.pixel_effect:
        if suffix != ".png":
            raise HTTPException(415, "像素特效须上传 PNG 精灵图")
        try:
            preview_data = body.pixel_effect.inspect(content)
        except ValueError as error:
            raise HTTPException(400, str(error)) from None
        sheet = body.pixel_effect.model_dump(exclude_none=True)
        if body.pixel_effect.composition:
            sheet["source"] = "用户制作"
        elif sheet["style"] == "pixel":
            sheet.update(source="https://github.com/patch-gg/pixelfx", library_version="0.3.0", license="MIT",
                         attribution="Copyright (c) 2026 Patch; Copyright (c) 2026 Hugo Duprez")
            metadata.update(license="MIT", source_url=sheet["source"])
        elif body.pixel_effect.is_small_magic_preset:
            sheet.update(source="https://patch.gg/play/blendi/small-magic", reference_version="2.2.1",
                         attribution="灵感参考 Small Magic · blendi，特效由若境原创")
            metadata["source_url"] = sheet["source"]
        else:
            sheet["source"] = "若境自制"
        metadata.update(purpose="pixel_effect", pixel_effect=sheet)
    if suffix == ".vrma":
        from .modeling.vrma import inspect_vrma
        try:
            metadata["vrma"] = inspect_vrma(content)
        except (ValueError, KeyError, IndexError, TypeError, struct.error) as error:
            raise HTTPException(400, "VRMA 动作无法读取：" + str(error)[:300]) from None
    if body.request_id:
        from . import creation_requests
        try:
            asset, created = creation_requests.upload_asset(svc.storage, pid, body.request_id,
                name=name, kind=kind, content=content, source=_upload_source(body.pixel_effect),
                metadata=metadata, preview_data=preview_data)
        except creation_requests.CreationConflict as error:
            raise HTTPException(409, str(error)) from error
        if created:
            svc.publish_asset(pid, asset)
        return asset
    path = svc.storage.new_asset_path(pid, kind, suffix, Path(name).stem)
    _atomic_write(path, content)
    preview = None
    if preview_data:
        preview = path.with_name(path.stem + "_preview.png")
        _atomic_write(preview, preview_data)
    asset = svc.storage.add_asset(pid, kind, path, name=name, source=_upload_source(body.pixel_effect), preview=preview, meta=metadata)
    svc.publish_asset(pid, asset)
    return asset


class ModelIn(BaseModel):
    mode: Literal["parametric", "text", "image"]
    prompt: str = Field("", max_length=4000)
    image_asset_id: str | None = None
    provider: str | None = None
    spec: ModelSpec | None = None


@app.post("/api/projects/{pid}/models")
async def create_model(request: Request, pid: str, body: ModelIn):
    _project(request, pid)
    svc = services(request)
    try:
        if body.mode == "parametric":
            if body.spec is not None:
                asset = await svc.build_parametric(pid, body.spec)
            else:
                # Without a spec, the modeler expert designs one from the prompt.
                run = request.app.state.team.start(pid, body.prompt or "制作一个 3D 模型", "expert", "modeler",
                                                   conversation_id=svc.storage.conversations.active_id(pid))
                return JSONResponse({"run_id": run["id"], "detail": "已交给 3D 建模师处理"}, status_code=202)
        else:
            provider = body.provider if body.provider and body.provider != "parametric" else None
            if provider is None and svc.settings.get("model3d.default") == "parametric":
                provider = next((pid_ for pid_, cls in model3d_providers.PROVIDERS.items()
                                 if cls(svc.settings.get(f"model3d.{pid_}", {})).configured()), None)
            asset = await svc.generate_model(pid, prompt=body.prompt, provider=provider,
                                             image_asset_id=body.image_asset_id if body.mode == "image" else None)
    except (model3d_providers.Model3DError, ValueError, RuntimeError, KeyError) as error:
        raise HTTPException(400, str(error)) from None
    svc.publish_asset(pid, asset)
    return asset


class BuildIn(BaseModel):
    action: Literal["detect", "open", "validate", "run", "export"]
    target: str | None = None


@app.get("/api/projects/{pid}/wechat-preview", response_model=wechat_review.WechatPreview | None)
def wechat_preview(request: Request, pid: str):
    if _project(request, pid)["engine"] != "wechat":
        raise HTTPException(400, "真机预览仅适用于微信工程")
    return wechat_review.current_preview(services(request).storage, pid)


@app.post("/api/projects/{pid}/wechat-preview/review", response_model=wechat_review.WechatPreview)
def review_wechat_preview(request: Request, pid: str, body: wechat_review.DeviceReview):
    if _project(request, pid)["engine"] != "wechat":
        raise HTTPException(400, "真机验收仅适用于微信工程")
    try:
        svc = services(request)
        result = wechat_review.submit_review(svc.storage, pid, body)
        svc.bus.publish("wechat.preview.updated", pid, {})
        return result
    except FileConflictError as error:
        raise HTTPException(409, str(error)) from None


@app.post("/api/projects/{pid}/build")
async def build(request: Request, pid: str, body: BuildIn):
    _project(request, pid)
    from .runtime.rollout import RecoveryRequired, RunLease
    lease = None
    try:
        lease = RunLease(services(request).storage.project_dir(pid) / "runtime" / "project")
        return await services(request).build(pid, body.action, body.target, str(request.base_url).rstrip("/"))
    except RecoveryRequired as error:
        raise HTTPException(409, "工程正在运行或恢复，请稍后再构建") from error
    except RuntimeError as error:
        from .operations import error_code
        return {"ok": False, "action": body.action, "log": str(error), "target": body.target,
                "artifacts": getattr(error, "operation_artifacts", []), "url": None,
                "error_code": error_code(error), "usage": getattr(error, "operation_usage", {})}
    finally:
        if lease:
            lease.close()


class ConsoleIn(BaseModel):
    level: Literal["log", "warn", "error"] = "log"
    message: str = Field("", max_length=2000)
    source: str = Field("", max_length=500)
    line: int = Field(0, ge=0, le=10_000_000)


@app.post("/api/projects/{pid}/console")
async def console(request: Request, pid: str, body: ConsoleIn):
    _project(request, pid)
    svc = services(request)
    entries = svc.console.setdefault(pid, [])
    entries.append(body.model_dump())
    del entries[:-200]
    svc.bus.publish("game.console", pid, body.model_dump())
    return {"ok": True}


# ---- runs ---------------------------------------------------------------------------------------

@app.post("/api/projects/{pid}/runs")
async def start_run(request: Request, pid: str, body: RunIn):
    _project(request, pid)
    def before_start():
        if body.expected_game_revision:
            from .iteration import ensure_idle
            store = services(request).storage
            ensure_idle(store, pid)
            if store.game_revision(pid) != body.expected_game_revision:
                raise LibraryConflict("试玩版本已更新，请重新加载游戏后再标注。")
        if "expected_canvas_revision" in body.model_fields_set:
            require_canvas_revision(request, pid, body.expected_canvas_revision)
    try:
        return request.app.state.team.gateway.submit(pid, body, channel=body.channel,
                                                    request_id=body.request_id, before_start=before_start)
    except (LibraryConflict, FileConflictError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@app.get("/api/projects/{pid}/runs")
async def list_runs(request: Request, pid: str):
    _project(request, pid)
    live = {rid: run for rid, run in request.app.state.team.runs.items() if run["project_id"] == pid}
    runs = [live.get(run["id"], run) for run in services(request).storage.list_runs(pid, include_events=False)]
    return [{k: v for k, v in run.items() if k not in {"events", "canvas_plan"}} for run in runs]


@app.get("/api/projects/{pid}/runs/page")
async def runs_page(request: Request, pid: str, limit: int = Query(30, ge=1, le=100), cursor: str | None = None,
                    conversation_id: str | None = None):
    from .run_index import summary
    _project(request, pid)
    try:
        page = services(request).storage.runs_page(pid, limit=limit, cursor=cursor, conversation_id=conversation_id)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    live = request.app.state.team.runs
    page["items"] = [summary(live[item["id"]]) if item["id"] in live else item for item in page["items"]]
    if conversation_id is not None:
        for item in page["items"]:
            item.setdefault("conversation_id", conversation_id)
            item.setdefault("conversation_sequence", 0)
    return page


@app.get("/api/projects/{pid}/runs/active")
async def active_runs(request: Request, pid: str):
    from .run_index import ACTIVE, summary
    _project(request, pid)
    records = {item["id"]: item for item in services(request).storage.active_runs(pid)}
    records.update({rid: summary(run) for rid, run in request.app.state.team.runs.items() if run["project_id"] == pid})
    return sorted((run for run in records.values() if run["status"] in ACTIVE),
                  key=lambda run: (run["created_at"], run["id"]), reverse=True)


def _run_metadata(request, rid):
    try:
        return dict(request.app.state.team.get(rid, include_events=False))
    except KeyError:
        raise HTTPException(404, "运行不存在") from None


@app.get("/api/runs/{rid}/events")
async def run_events(request: Request, rid: str, before_seq: int | None = Query(None, ge=0),
                     limit: int = Query(200, ge=1, le=500)):
    run = _run_metadata(request, rid)
    svc = services(request)
    return await asyncio.to_thread(svc.storage.run_event_page, run, svc.bus.history(rid), before_seq=before_seq, limit=limit)


@app.get("/api/runs/{rid}")
async def get_run(request: Request, rid: str):
    run = _run_metadata(request, rid)
    svc = services(request)
    page = await asyncio.to_thread(svc.storage.run_event_page, run, svc.bus.history(rid))
    run.update(events=page["items"], next_before_seq=page["next_before_seq"])
    run.pop("canvas_plan", None)
    run["live_permissions"] = svc.live_permissions.cards(rid)
    run["mcp_apps"] = list_apps(services(request).storage, run)
    run["plan_proposal"] = request.app.state.team.proposal_view(run)
    if revision := await asyncio.to_thread(request.app.state.team.execution_plan_revision, run):
        run["execution_plan_revision"] = revision
    return run


@app.post("/api/runs/{rid}/pause")
async def pause_run(request: Request, rid: str):
    from .runtime.rollout import RecoveryRequired
    try:
        request.app.state.team.pause(rid)
        return {"ok": True}
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except RecoveryRequired as error:
        raise HTTPException(409, str(error)) from None


@app.post("/api/runs/{rid}/cancel")
async def cancel_run(request: Request, rid: str):
    from .runtime.rollout import RecoveryRequired
    try:
        request.app.state.team.get(rid)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    try:
        return {"ok": await request.app.state.team.cancel(rid)}
    except RecoveryRequired as error:
        raise HTTPException(409, str(error)) from None


class SteeringIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field("", max_length=4000)
    attachment_refs: list[AttachmentIn] = Field(default_factory=list, max_length=10)
    request_id: str = Field(min_length=1, max_length=80, pattern=r"^[A-Za-z0-9_-]+$")
    visual_decision: VisualDecision | None = None
    target_task_id: str | None = Field(None, min_length=1, max_length=100)
    memory_scope: SteeringMemoryScope = "auto"

    @model_validator(mode="after")
    def require_content(self):
        if not self.text and not self.attachment_refs:
            raise ValueError("请填写补充要求或选择图片。")
        return self


class SteeringUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=4000)
    memory_scope: SteeringMemoryScope | None = None


@app.post("/api/runs/{rid}/steering")
async def steer_run(request: Request, rid: str, body: SteeringIn):
    try:
        return request.app.state.team.steer(rid, body.text, body.request_id,
            visual_decision=body.visual_decision.model_dump() if body.visual_decision else None,
            target_task_id=body.target_task_id, attachment_refs=[ref.model_dump() for ref in body.attachment_refs],
            memory_scope=body.memory_scope)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(503, "补充要求尚未保存，请稍后重试。") from None


@app.patch("/api/runs/{rid}/steering/{sid}")
async def update_steering(request: Request, rid: str, sid: str, body: SteeringUpdateIn):
    try:
        return request.app.state.team.update_steering(rid, sid, body.text, memory_scope=body.memory_scope)
    except KeyError:
        raise HTTPException(404, "运行或补充要求不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(503, "补充要求修改尚未保存，请稍后重试。") from None


@app.delete("/api/runs/{rid}/steering/{sid}")
async def withdraw_steering(request: Request, rid: str, sid: str):
    try:
        return request.app.state.team.withdraw_steering(rid, sid)
    except KeyError:
        raise HTTPException(404, "运行或补充要求不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(503, "补充要求撤回尚未保存，请稍后重试。") from None


@app.post("/api/runs/{rid}/plan")
async def decide_plan(request: Request, rid: str, body: PlanDecisionIn):
    try:
        return request.app.state.team.decide_plan(rid, body.action, body.feedback, body.answers, review_hash=body.review_hash)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except ValueError as error:
        raise HTTPException(409, str(error)) from None


@app.post("/api/runs/{rid}/resume")
async def resume_run(request: Request, rid: str, body: ResumeIn):
    from .runtime.rollout import RecoveryRequired
    try:
        return request.app.state.team.resume(rid, [item.model_dump() for item in body.resolutions],
                                             max_run_tokens=body.max_run_tokens, stage_tokens=body.stage_tokens)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except (RecoveryRequired, FileConflictError) as error:
        raise HTTPException(409, str(error)) from None


class LivePermissionDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    option: str = Field(min_length=1, max_length=200)


@app.post("/api/runs/{rid}/permissions/{identity}")
async def decide_live_permission(request: Request, rid: str, identity: str, body: LivePermissionDecision):
    if not services(request).live_permissions.resolve(rid, identity, body.option):
        raise HTTPException(409, "审批请求已结束或选项无效，请刷新运行详情。")
    return {"ok": True}


@app.get("/api/runs/{rid}/permissions")
def run_permissions(request: Request, rid: str):
    from .runtime.permissions import read_audit
    from .runtime.rollout import JournalError
    try:
        storage = request.app.state.services.storage
        return read_audit(storage, storage.find_run(rid))
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except JournalError as error:
        raise HTTPException(409, str(error)) from None


@app.websocket("/api/ws")
async def events(websocket: WebSocket, project: str | None = None, replay: bool = False,
                 instance: str | None = None, after: int | None = None):
    await websocket.accept()
    bus = websocket.app.state.services.bus
    with bus.subscribe(project) as queue:
        if replay:
            hello, frames = bus.resume_frames(project, instance, after)
            await websocket.send_json(hello)
            for frame in frames:
                await websocket.send_json(frame)
        async def pump():
            while True:
                await websocket.send_json(await queue.get())

        sender = asyncio.create_task(pump())
        try:
            while True:
                message: Ping = await websocket.receive_json()
                if message.get("type") == "ping":
                    await websocket.send_json(Pong(type="pong"))
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            sender.cancel()


# ---- static -------------------------------------------------------------------------------------

def _serve(root: Path, path: str) -> Path:
    target = safe_join(root, path)
    if target.is_dir():
        target = safe_join(root, (target / "index.html").relative_to(root.resolve()).as_posix())
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return target


@app.get("/files/{pid}/{path:path}")
async def project_file(request: Request, pid: str, path: str, download: bool = False):
    _project(request, pid)
    try:
        store = services(request).storage
        normalized = path.replace("\\", "/")
        target = ordinary_file(store.game_dir(pid), normalized[5:]) if normalized.startswith("game/") else ordinary_file(store.project_dir(pid), normalized)
    except (ValueError, OSError):
        raise HTTPException(404, "文件不存在") from None
    inline = target.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".avif", ".ico", ".glb", ".mp3", ".ogg", ".wav"}
    return FileResponse(target, filename=target.name if download or not inline else None,
                        media_type=None if inline else "application/octet-stream")


@app.get("/play/{pid}/{path:path}")
async def play(request: Request, pid: str, path: str):
    """Both embedded and standalone previews leave the creator origin before executing code."""
    svc = services(request)
    project = _project(request, pid)
    if project["engine"] == "dsl":
        from .web_artifact import DSL_ENTRY
        if path and path != DSL_ENTRY:
            raise HTTPException(404, "不是 DSL 网页试玩入口")
        try:
            url = svc.preview.snapshot(pid, DSL_ENTRY, request.state.creator_origin)["url"]
        except (ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from None
    else:
        _serve(svc.storage.game_dir(pid), path or "index.html")
        url = svc.preview.grant(pid, path or "index.html", request.state.creator_origin)
    if request.url.query:
        url += "?" + request.url.query
    return RedirectResponse(url, status_code=307, headers={"Cache-Control": "no-store"})


@app.get("/api/projects/{pid}/native-play")
def native_play_status(request: Request, pid: str):
    project = _project(request, pid)
    return services(request).native_play.status(project)


@app.post("/api/projects/{pid}/native-play")
def launch_native_play(request: Request, pid: str):
    from .runtime.rollout import RecoveryRequired
    project = _project(request, pid)
    try:
        return services(request).native_play.launch(project)
    except RecoveryRequired as error:
        raise HTTPException(409, "工程正在运行或恢复，请稍后再启动游戏") from error
    except ValueError as error:
        raise HTTPException(409, str(error)) from error
    except OSError as error:
        raise HTTPException(500, f"启动 Windows 游戏失败：{error}") from error


@app.get("/api/projects/{pid}/preview")
def preview_url(request: Request, pid: str, snapshot: bool = False):
    svc = services(request)
    project = _project(request, pid)
    path = svc.engine_for(project).preview_path(svc.storage.game_dir(pid))
    if not path:
        raise HTTPException(404, "尚未生成可试玩页面")
    parent = request.state.creator_origin
    if snapshot or project["engine"] == "dsl":
        try:
            return svc.preview.snapshot(pid, path, parent)
        except (ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from None
    return {"url": svc.preview.grant(pid, path, parent)}


WEB_DIST = Path(os.environ.get("RUOJING_WEB_DIST") or Path(__file__).resolve().parents[2] / "web" / "dist")
if (WEB_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
