"""Team library, skill-pack plugins and MCP configuration endpoints."""
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, Field

from .capabilities import MCPInput, TeamInput
from .library import PluginInput
from .library_api import library, mutate
from .mcp_client import MCPError, exchange

router = APIRouter(prefix="/api")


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
    try:
        return await exchange(item, "tools/list")
    except MCPError as error:
        raise HTTPException(400, str(error)) from None


@router.get("/extensions/plugins")
async def plugins(request: Request):
    return library(request).entries("plugins")


@router.post("/extensions/plugins", status_code=201)
async def install_plugin(request: Request, body: PluginInput):
    return mutate(lambda: library(request).install_plugin(body))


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
