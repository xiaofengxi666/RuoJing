"""作品封面、宣传图与实机预告片。"""
import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from .history_api import storage
from .promo import CoverChoice, capture_first_screen, cover_candidates, cover_path, render_poster, templates
from .storage import FileConflictError
from .trailer import TrailerError, media_tools, record_trailer, verified_routes

router = APIRouter(prefix="/api/projects/{pid}/promo", tags=["publication"])


class CaptureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    device: Literal["desktop", "mobile"] = "desktop"
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


class PosterIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    cover: CoverChoice
    template: str = Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")
    title: str = Field(min_length=1, max_length=80)
    tagline: str = Field("", max_length=120)
    params: dict[str, bool | float | str] = Field(default_factory=dict, max_length=12)


class TrailerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


def _info(store, pid):
    revision = store.game_revision(pid)
    return dict(revision=revision, candidates=cover_candidates(store, pid, revision),
                templates=[template.public() for template in templates().values()])


@router.get("")
def promo_info(pid: str, request: Request):
    return _info(storage(request, pid), pid)


@router.post("/captures")
async def capture(pid: str, body: CaptureIn, request: Request):
    store = storage(request, pid)
    try:
        record = await capture_first_screen(request.app.state.services, pid, body.device, body.expected_revision)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    return dict(capture=record, **_info(store, pid))


@router.post("/poster")
async def poster(pid: str, body: PosterIn, request: Request):
    store = storage(request, pid)
    template = templates().get(body.template)
    if not template:
        raise HTTPException(404, "宣传图模板不存在")
    browser = request.app.state.services.engines["web"].browser()
    if not browser:
        raise HTTPException(409, "未找到 Edge/Chrome，请在设置中配置浏览器路径后再生成宣传图")
    try:
        # 参数错误属于输入问题，先于版本检查和启动浏览器。
        template.fill(body.title, body.tagline, body.params)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    try:
        if store.game_revision(pid) != body.expected_revision:
            raise ValueError("工程版本已改变，请重新检查后生成")
        image = cover_path(store, pid, body.expected_revision, body.cover)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    async with request.app.state.services.lanes.use("engine"):
        try:
            data = await render_poster(browser, template, image, title=body.title, tagline=body.tagline, values=body.params)
        except (ValueError, OSError, TimeoutError) as error:
            raise HTTPException(502, str(error) or "宣传图渲染超时") from None
    return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})


@router.get("/trailer")
def trailer_routes(pid: str, request: Request):
    store = storage(request, pid)
    services = request.app.state.services
    try:
        revision = store.game_revision(pid)
        _, routes = verified_routes(store, pid, revision)
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    browser = services.engines["web"].browser()
    ffmpeg, ffprobe = media_tools(services.settings)
    return dict(revision=revision, routes=[dict(id=identity, name=route.name, device=route.device)
                                          for identity, route in routes.items()],
                missing_tools=[label for label, executable in
                               (("Edge/Chrome", browser), ("FFmpeg", ffmpeg), ("ffprobe", ffprobe)) if not executable])


async def _wait_for_disconnect(request):
    while (await request.receive())["type"] != "http.disconnect":
        pass


@router.post("/trailer", response_class=Response, responses={200: {"content": {"video/mp4": {}}}})
async def trailer(pid: str, body: TrailerIn, request: Request):
    storage(request, pid)
    capture_task = asyncio.create_task(record_trailer(request.app.state.services, pid, body.expected_revision,
                                                       body.evidence_id))
    disconnect_task = asyncio.create_task(_wait_for_disconnect(request))
    try:
        done, _ = await asyncio.wait((capture_task, disconnect_task), return_when=asyncio.FIRST_COMPLETED)
        if disconnect_task in done:
            raise HTTPException(499, "录制已取消")
        data = capture_task.result()
    except (KeyError, FileConflictError) as error:
        raise HTTPException(409, str(error)) from None
    except (TrailerError, OSError) as error:
        raise HTTPException(502, str(error)) from None
    finally:
        for task in (disconnect_task, capture_task):
            task.cancel()
        await asyncio.gather(disconnect_task, capture_task, return_exceptions=True)
    return Response(data, media_type="video/mp4", headers={"Cache-Control": "no-store",
                    "Content-Disposition": 'attachment; filename="trailer.mp4"',
                    "X-Game-Revision": body.expected_revision, "X-Trailer-Evidence": body.evidence_id})
