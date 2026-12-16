"""Creator-authenticated endpoints for a user-selected Agentic Hub market."""
from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from typing import Literal

from .capabilities import ROLE_IDS
from .config import SkillMarketSettings
from .library import LibraryConflict
from .skill_market import MarketError, SkillMarket
from .skillhub import SkillHubExport

router = APIRouter(prefix="/api/skill-market")


def market(request):
    return SkillMarket(request.app.state.services)


async def call(action):
    try:
        return await action
    except MarketError as error:
        raise HTTPException(error.status, str(error)) from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except OSError:
        raise HTTPException(503, "无法保存市场包，请检查本地存储空间和访问权限") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


class Selection(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    asset_id: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    version: str = Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")


class ExpertMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: str = Field(min_length=1, max_length=40)
    roles: list[str] = Field(min_length=1, max_length=len(ROLE_IDS))


class Install(Selection):
    market_url: str = Field(max_length=2000)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    expected_version: int | None = Field(default=None, ge=1)
    kind: Literal["skill", "expert", "plugin"] = "skill"
    expert: ExpertMapping | None = None


class Publish(SkillHubExport):
    market_url: str = Field(max_length=2000)
    asset_id: str = Field(default="", max_length=200, pattern=r"^(?:[A-Za-z0-9][A-Za-z0-9._-]*)?$")
    visibility: Literal["public", "private"] = "public"
    version_desc: str = Field(default="", max_length=2000)


class DeleteVersion(Selection):
    market_url: str = Field(max_length=2000)
    confirm: Literal[True]


def same_market(client, url):
    try:
        normalized = SkillMarketSettings(base_url=url).base_url
    except ValueError:
        raise HTTPException(422, "市场地址无效") from None
    if normalized != client.base:
        raise HTTPException(409, "市场连接已更换，请刷新并重新确认此操作")


@router.get("/config")
def configuration(request: Request):
    return request.app.state.services.settings.masked()["skill_market"]


@router.put("/config")
def save_configuration(request: Request, body: SkillMarketSettings):
    return request.app.state.services.settings.update({"skill_market": body.model_dump()})["skill_market"]


@router.post("/test")
async def test_connection(request: Request):
    client = market(request)
    if client.config.api_key:
        return {"ok": True, "account": await call(client.account()), "market_url": client.base}
    result = await call(client.search(page_size=1))
    return {"ok": True, "account": None, "total": result["total"], "market_url": client.base}


@router.get("/assets")
async def assets(request: Request, keyword: str = Query("", max_length=200),
                 plugin_type: Literal["", "skill", "swarmskill", "app", "agent-plugin", "system-plugin", "agent-connector",
                                      "agent-mcp", "agent-template", "agent-group", "agent-expert", "agent-expert-group"] = "",
                 page: int = Query(1, ge=1), page_size: int = Query(12, ge=1, le=50),
                 order_by: Literal["install_count", "update_time", "create_time"] = "install_count",
                 mine: bool = False):
    return await call(market(request).search(keyword=keyword, plugin_type=plugin_type, page=page,
                                             page_size=page_size, order_by=order_by, mine=mine))


@router.get("/assets/{asset_id}/versions/{version}")
async def detail(request: Request,
                 asset_id: str = Path(max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$"),
                 version: str = Path(max_length=100, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+-]*$")):
    selection = Selection(asset_id=asset_id, version=version)
    return await call(market(request).detail(selection.asset_id, selection.version))


@router.post("/preview")
async def preview(request: Request, body: Selection):
    return await call(market(request).preview(body.asset_id, body.version))


@router.post("/install")
async def install(request: Request, body: Install):
    client = market(request)
    same_market(client, body.market_url)
    return await call(client.install(body.asset_id, body.version, body.sha256, body.expected_version,
                                     kind=body.kind, expert=body.expert))


@router.post("/updates")
async def updates(request: Request):
    return await call(market(request).updates())


@router.post("/download")
async def download(request: Request, body: Selection):
    metadata, raw = await call(market(request).download(body.asset_id, body.version))
    filename = "skillhub-" + metadata["checksum_sha256"][:16] + ".zip"
    return Response(raw, media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="' + filename + '"'})


@router.post("/publish")
async def publish(request: Request, body: Publish):
    client = market(request)
    same_market(client, body.market_url)
    spec = SkillHubExport(**{key: getattr(body, key) for key in SkillHubExport.model_fields})
    return await call(client.publish(spec, asset_id=body.asset_id,
                                     visibility=body.visibility, version_desc=body.version_desc))


@router.post("/delete-version")
async def delete_version(request: Request, body: DeleteVersion):
    client = market(request)
    same_market(client, body.market_url)
    await call(client.delete_version(body.asset_id, body.version))
    return {"ok": True}


@router.post("/login")
async def start_login(request: Request):
    if request.url.hostname not in {"127.0.0.1", "localhost", "::1", "testserver"}:
        raise HTTPException(422, "浏览器登录需要在若境所在电脑打开客户端；远程访问请使用用户令牌")
    return await call(request.app.state.services.market_login.start())


@router.get("/login/{identity}")
def login_status(request: Request, identity: str):
    return request.app.state.services.market_login.status(identity)


@router.delete("/login/{identity}")
def cancel_login(request: Request, identity: str):
    request.app.state.services.market_login.cancel(identity)
    return {"ok": True}
