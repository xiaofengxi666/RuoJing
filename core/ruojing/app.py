"""HTTP + WebSocket surface of the core (see docs/api.md)."""
import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import __version__
from . import tools as _tools  # noqa: F401 — registers the built-in tools
from .modeling.spec import ModelSpec
from .library import MAX_SELECTED_SKILLS
from .library_api import router as library_router
from .capability_api import router as capability_router
from .model_api import router as model_router
from .storage_api import router as storage_router
from .providers import image as image_providers
from .providers import model3d as model3d_providers
from .runtime.team import Team
from .services import Services
from .storage import PathError, safe_join
from .tools import builtin as _builtin  # noqa: F401

CONSOLE_HOOK = """<script>(function(){var u="/api/projects/%s/console",token=new URLSearchParams(location.search).get("__ruojing_smoke"),errors=0;function s(l,m,src,line){if(l==="error"){errors++;if(token)document.documentElement.setAttribute("data-ruojing-smoke-errors",String(errors))}var b=JSON.stringify({level:l,message:String(m).slice(0,2000),source:String(src||""),line:line||0});try{fetch(u,{method:"POST",headers:{"Content-Type":"application/json"},body:b,keepalive:true}).catch(function(){})}catch(e){}}
addEventListener("error",function(e){var t=e.target;if(t&&t!==window&&(t.src||t.href)){s("error","资源加载失败: "+(t.src||t.href),"",0)}else{s("error",e.message,e.filename,e.lineno)}},true);
addEventListener("unhandledrejection",function(e){var r=e.reason;s("error","Unhandled rejection: "+(r&&(r.stack||r.message)||r),"",0)});
var ce=console.error,cw=console.warn;console.error=function(){s("error",[].map.call(arguments,String).join(" "));return ce.apply(console,arguments)};console.warn=function(){s("warn",[].map.call(arguments,String).join(" "));return cw.apply(console,arguments)};
if(token)addEventListener("load",function(){setTimeout(function(){document.documentElement.setAttribute("data-ruojing-smoke",token);document.documentElement.setAttribute("data-ruojing-smoke-url",location.href);document.documentElement.setAttribute("data-ruojing-smoke-errors",String(errors))},0)},{once:true});})();</script>"""


@asynccontextmanager
async def lifespan(app: FastAPI):
    services = Services.create()
    app.state.services = services
    app.state.team = Team(services)
    yield
    await app.state.team.shutdown()


app = FastAPI(title="若境 Core", version=__version__, lifespan=lifespan)
app.include_router(library_router)
app.include_router(capability_router)
app.include_router(model_router)
app.include_router(storage_router)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.middleware("http")
async def remember_base_url(request: Request, call_next):
    # Headless browsers launched by QA must reach this server on the address it actually listens on.
    if request.url.hostname in {"127.0.0.1", "localhost"}:
        request.app.state.services.base_url = f"{request.url.scheme}://{request.url.netloc}"
    return await call_next(request)


def services(request: Request) -> Services:
    return request.app.state.services


def _project(request: Request, pid: str) -> dict:
    try:
        return services(request).storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None


@app.exception_handler(PathError)
async def path_error(_, error: PathError):
    return JSONResponse({"detail": str(error)}, status_code=400)


# ---- basics -------------------------------------------------------------------------------------

@app.get("/api/health")
async def health():
    return {"ok": True, "version": __version__}


@app.get("/api/settings")
async def get_settings(request: Request):
    return services(request).settings.masked()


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
    return masked


@app.get("/api/roles")
async def roles(request: Request):
    return [role.public() for role in services(request).roles.values()]


@app.get("/api/engines")
async def engines(request: Request):
    return [engine.public() for engine in services(request).engines.values()]


@app.get("/api/providers")
async def providers(request: Request):
    settings = services(request).settings
    image = [dict(id=pid, name=cls.name, configured=cls(settings.get(f"image.{pid}", {})).configured())
             for pid, cls in image_providers.PROVIDERS.items()]
    blender = services(request).blender.executable()
    model3d = [dict(id="parametric", name="参数化建模（Blender）", configured=bool(blender), modes=["parametric"])]
    model3d += [dict(id=pid, name=cls.name, configured=cls(settings.get(f"model3d.{pid}", {})).configured(),
                     modes=list(cls.modes)) for pid, cls in model3d_providers.PROVIDERS.items()]
    return {"image": image, "model3d": model3d}


# ---- projects -----------------------------------------------------------------------------------

class ProjectIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    engine: Literal["godot", "web", "cocos", "unity", "unreal"]
    dimension: Literal["2d", "3d"]
    description: str = Field("", max_length=4000)


@app.get("/api/projects")
async def list_projects(request: Request):
    return services(request).storage.list_projects()


@app.post("/api/projects")
async def create_project(request: Request, body: ProjectIn):
    svc = services(request)
    if body.dimension not in svc.engines[body.engine].dimensions:
        raise HTTPException(400, "该引擎不支持所选维度")
    project = svc.storage.create_project(body.name, body.engine, body.dimension, body.description)
    svc.ensure_scaffold(project["id"])
    return svc.storage.get_project(project["id"])


@app.get("/api/projects/{pid}")
async def get_project(request: Request, pid: str):
    return _project(request, pid)


@app.delete("/api/projects/{pid}")
async def delete_project(request: Request, pid: str):
    _project(request, pid)
    team: Team = request.app.state.team
    for rid, run in list(team.runs.items()):
        if run["project_id"] == pid:
            await team.cancel(rid)
    services(request).storage.delete_project(pid)
    return {"ok": True}


@app.get("/api/projects/{pid}/assets")
async def assets(request: Request, pid: str):
    _project(request, pid)
    return services(request).storage.list_assets(pid)


@app.get("/api/projects/{pid}/files")
async def files(request: Request, pid: str):
    _project(request, pid)
    return services(request).storage.file_tree(pid)


@app.get("/api/projects/{pid}/file")
async def file(request: Request, pid: str, path: str):
    _project(request, pid)
    try:
        return {"path": path, "content": services(request).storage.read_game_file(pid, path)}
    except FileNotFoundError:
        raise HTTPException(404, "文件不存在") from None


class ImageIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=1500)
    purpose: Literal["concept", "sprite", "texture", "ui", "background", "icon"] = "concept"
    size: str = Field("1024x1024", pattern=r"^\d{3,4}x\d{3,4}$")
    provider: str | None = None
    style: str = ""


@app.post("/api/projects/{pid}/images")
async def create_image(request: Request, pid: str, body: ImageIn):
    _project(request, pid)
    svc = services(request)
    try:
        created = await svc.generate_image(pid, body.prompt, purpose=body.purpose, size=body.size,
                                           provider=body.provider, style=body.style)
    except (image_providers.ImageError, ValueError) as error:
        raise HTTPException(400, str(error)) from None
    for asset in created:
        svc.publish_asset(pid, asset)
    return created[0]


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
                run = request.app.state.team.start(pid, body.prompt or "制作一个 3D 模型", "expert", "modeler")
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
    action: Literal["validate", "run", "export"]
    target: str | None = None


@app.post("/api/projects/{pid}/build")
async def build(request: Request, pid: str, body: BuildIn):
    _project(request, pid)
    try:
        return await services(request).build(pid, body.action, body.target, str(request.base_url).rstrip("/"))
    except RuntimeError as error:
        return {"ok": False, "action": body.action, "log": str(error), "artifacts": [], "url": None}


class ConsoleIn(BaseModel):
    level: str = "log"
    message: str = ""
    source: str = ""
    line: int = 0


@app.post("/api/projects/{pid}/console")
async def console(request: Request, pid: str, body: ConsoleIn):
    svc = services(request)
    entries = svc.console.setdefault(pid, [])
    entries.append(body.model_dump())
    del entries[:-200]
    svc.bus.publish("game.console", pid, body.model_dump())
    return {"ok": True}


# ---- runs ---------------------------------------------------------------------------------------

class RunIn(BaseModel):
    prompt: str = Field(min_length=2, max_length=8000)
    mode: Literal["team", "expert"] = "team"
    role: str | None = None
    team_id: str | None = Field(None, min_length=1, max_length=100)
    skill_ids: list[str] | None = Field(None, max_length=MAX_SELECTED_SKILLS)


@app.post("/api/projects/{pid}/runs")
async def start_run(request: Request, pid: str, body: RunIn):
    _project(request, pid)
    try:
        return request.app.state.team.start(pid, body.prompt, body.mode, body.role, skill_ids=body.skill_ids, team_id=body.team_id)
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@app.get("/api/projects/{pid}/runs")
async def list_runs(request: Request, pid: str):
    _project(request, pid)
    live = {rid: run for rid, run in request.app.state.team.runs.items() if run["project_id"] == pid}
    runs = [live.get(run["id"], run) for run in services(request).storage.list_runs(pid)]
    return [{k: v for k, v in run.items() if k != "events"} for run in runs]


@app.get("/api/runs/{rid}")
async def get_run(request: Request, rid: str):
    try:
        run = dict(request.app.state.team.get(rid))
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    run["events"] = services(request).bus.history(rid)
    return run


@app.post("/api/runs/{rid}/cancel")
async def cancel_run(request: Request, rid: str):
    return {"ok": await request.app.state.team.cancel(rid)}


@app.websocket("/api/ws")
async def events(websocket: WebSocket, project: str | None = None):
    await websocket.accept()
    bus = websocket.app.state.services.bus
    with bus.subscribe(project) as queue:
        async def pump():
            while True:
                await websocket.send_json(await queue.get())

        sender = asyncio.create_task(pump())
        try:
            while True:
                message = await websocket.receive_json()
                if message.get("type") == "ping":
                    await websocket.send_json({"type": "pong"})
        except (WebSocketDisconnect, RuntimeError):
            pass
        finally:
            sender.cancel()


# ---- static -------------------------------------------------------------------------------------

def _serve(root: Path, path: str) -> Path:
    target = safe_join(root, path)
    if target.is_dir():
        target = target / "index.html"
    if not target.is_file():
        raise HTTPException(404, "文件不存在")
    return target


@app.get("/files/{pid}/{path:path}")
async def project_file(request: Request, pid: str, path: str):
    _project(request, pid)
    return FileResponse(_serve(services(request).storage.project_dir(pid), path))


@app.get("/play/{pid}/{path:path}")
async def play(request: Request, pid: str, path: str):
    """Serve the game folder; HTML pages get a console hook that reports runtime errors back to the core."""
    _project(request, pid)
    target = _serve(services(request).storage.game_dir(pid), path or "index.html")
    headers = {"Cache-Control": "no-store"}
    if target.suffix.lower() == ".html":
        html = target.read_text("utf-8", errors="replace")
        hook = CONSOLE_HOOK % pid
        lowered = html.lower()
        index = lowered.find("<head>")
        html = html[:index + 6] + hook + html[index + 6:] if index >= 0 else hook + html
        return HTMLResponse(html, headers=headers)
    return FileResponse(target, headers=headers)


WEB_DIST = Path(os.environ.get("RUOJING_WEB_DIST") or Path(__file__).resolve().parents[2] / "web" / "dist")
if (WEB_DIST / "index.html").is_file():
    app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
