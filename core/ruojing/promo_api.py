"""作品封面候选、首屏拍摄与宣传图渲染；宣传图只返回给创作者，不写入工程。"""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from .history_api import storage
from .promo import CoverChoice, capture_first_screen, cover_candidates, cover_path, render_poster, templates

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
