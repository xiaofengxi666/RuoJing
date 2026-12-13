"""Team library, skill-pack plugins, MCP configuration and the Blender real-time channel endpoints."""
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .bundled import PINOC_AUTH_SECONDS, is_pinoc
from . import codex_market
from .capabilities import MCPInput, TeamInput
from .library import PluginInput
from .library_api import library, mutate
from .mcp_client import MCPError, exchange
from .modeling.blender_rt import BlenderRT, BlenderRTError, backend_url
from .runtime.egress_scope import managed_egress
from .runtime.capability_preflight import CapabilityCheck, CreationCapabilityInput

router = APIRouter(prefix="/api")


@router.get("/capabilities/status")
def capability_status(request: Request):
    from .capability_status import snapshot
    return snapshot(request.app.state.services)


@router.post("/capabilities/creation")
def creation_capabilities(request: Request, body: CreationCapabilityInput) -> list[CapabilityCheck]:
    return mutate(lambda: request.app.state.team.preview_capabilities(body))


@router.get("/teams")
async def teams(request: Request):
    return library(request).entries("teams")


@router.post("/teams", status_code=201)
async def create_team(request: Request, body: TeamInput):
    return mutate(lambda: library(request).save("teams", body))


@router.put("/teams/{item_id}")
async def update_team(request: Request, item_id: str, body: TeamInput):
    return mutate(lambda: library(request).save("teams", body, item_id))


@router.delete("/teams/{item_id}")
async def delete_team(request: Request, item_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).delete("teams", item_id, version))
    return {"ok": True}


def masked(item):
    return {**item, **{key: {name: "***" for name in item[key]} for key in ("headers", "env")}}


class ComputerUseServer(BaseModel):
    id: str
    name: str
    description: str


class ComputerUseCatalog(BaseModel):
    servers: list[ComputerUseServer]
    blender_enabled: bool


@router.get("/extensions/computer-use")
async def computer_use_catalog(request: Request) -> ComputerUseCatalog:
    extensions = library(request)
    return ComputerUseCatalog(servers=[ComputerUseServer.model_validate(item) for item in extensions.enabled_mcps()],
                              blender_enabled=extensions.blender_rt()["enabled"])


@router.get("/extensions/mcp")
async def mcps(request: Request):
    return [masked(item) for item in library(request).entries("mcps")]


def save_mcp(request, body, item_id=None):
    old = next((item for item in library(request).entries("mcps") if item["id"] == item_id), None)
    same_target = old and all(old[key] == getattr(body, key) for key in ("transport", "url", "command", "args"))
    for key in ("headers", "env"):
        for name, value in getattr(body, key).items():
            if value == "***":
                if not same_target or name not in old[key]:
                    raise ValueError("连接目标已变化，请重新填写鉴权与环境变量")
                getattr(body, key)[name] = old[key][name]
    return masked(library(request).save("mcps", body, item_id))


@router.post("/extensions/mcp", status_code=201)
async def create_mcp(request: Request, body: MCPInput):
    return mutate(lambda: save_mcp(request, body))


@router.put("/extensions/mcp/{item_id}")
async def update_mcp(request: Request, item_id: str, body: MCPInput):
    return mutate(lambda: save_mcp(request, body, item_id))


@router.delete("/extensions/mcp/{item_id}")
async def delete_mcp(request: Request, item_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).delete("mcps", item_id, version))
    return {"ok": True}


@router.post("/extensions/mcp/{item_id}/test")
async def test_mcp(request: Request, item_id: str):
    item = next((item for item in library(request).entries("mcps") if item["id"] == item_id), None)
    if item is None:
        raise HTTPException(404, "MCP 服务不存在")
    if item.get("plugin_id") and not any(p["id"] == item["plugin_id"] and p["enabled"]
                                         for p in library(request).entries("plugins")):
        raise HTTPException(409, "所属插件已停用")
    try:
        async with managed_egress(request.app.state.services, "mcp_test"):
            if is_pinoc(item):
                return await exchange(item, "tools/list", timeout=PINOC_AUTH_SECONDS + 30)
            return await exchange(item, "tools/list")
    except MCPError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/extensions/plugins")
async def plugins(request: Request):
    return library(request).entries("plugins")


@router.get("/extensions/catalog")
def extension_catalog():
    return list(codex_market.catalog().values())


@router.post("/extensions/catalog/{slug}/install", status_code=201)
def install_catalog_entry(request: Request, slug: str, skill: str | None = Query(None, max_length=200),
                          expected_version: int | None = Query(None, ge=1)):
    return mutate(lambda: codex_market.install(library(request), slug, skill, expected_version=expected_version))


@router.post("/extensions/catalog/{slug}/mcp/{key}", status_code=201)
def install_catalog_connection(request: Request, slug: str, key: str):
    return mutate(lambda: masked(codex_market.install_connection(library(request), slug, key)))


@router.get("/extensions/project-types")
def project_types(request: Request):
    return [{**{key: item[key] for key in ("name", "engine", "dimension")},
             "id": plugin["id"] + "/" + item["key"], "plugin_name": plugin["name"]}
            for plugin in library(request).entries("plugins") if plugin["enabled"]
            for item in plugin.get("project_types", [])]


@router.post("/extensions/plugins", status_code=201)
async def install_plugin(request: Request, body: PluginInput):
    return mutate(lambda: library(request).install_plugin(body))


@router.post("/extensions/plugins/preview")
def preview_plugin(request: Request, body: PluginInput):
    def validate():
        body.check_host()
        skills = {s["id"]: s for s in library(request).skills()} if any(p.skill_ids for p in body.canvas) else {}
        body.normalized_canvas(local_skills=skills)
        return body.model_dump()
    return mutate(validate)


class PluginToggle(BaseModel):
    enabled: bool
    expected_version: int = Field(ge=1)


@router.patch("/extensions/plugins/{item_id}")
async def toggle_plugin(request: Request, item_id: str, body: PluginToggle):
    return mutate(lambda: library(request).toggle_plugin(item_id, body.enabled, body.expected_version))


@router.delete("/extensions/plugins/{item_id}")
async def delete_plugin(request: Request, item_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).delete("plugins", item_id, version))
    return {"ok": True}


@router.get("/extensions/blender-rt")
async def blender_rt_state(request: Request):
    return {**library(request).blender_rt(), "backend_url": backend_url()}


@router.patch("/extensions/blender-rt")
async def toggle_blender_rt(request: Request, body: PluginToggle):
    item = mutate(lambda: library(request).toggle_blender_rt(body.enabled, body.expected_version))
    return {**item, "backend_url": backend_url()}


@router.post("/extensions/blender-rt/test")
async def test_blender_rt(request: Request):
    """允许在启用前检测：只读 /doctor，不会在 Blender 中执行代码。"""
    try:
        addon = await BlenderRT().doctor()
    except BlenderRTError as error:
        raise HTTPException(400, str(error)) from None
    return {"summary": addon.get("summary") or "通道健康", "protocol": addon.get("protocol_label") or addon.get("protocol"),
            "ping_ms": addon.get("ping_ms")}


@router.post("/extensions/blender-rt/start")
async def start_blender_rt(request: Request):
    """Explicit creator action; launching a GUI does not grant AI execution access."""
    try:
        return await request.app.state.services.blender_gui.start()
    except BlenderRTError as error:
        raise HTTPException(400, str(error)) from None
