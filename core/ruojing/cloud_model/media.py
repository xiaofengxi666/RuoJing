"""Authenticated Huawei MaaS image and video endpoints on the operator gateway."""

import base64
import io
import re
from urllib.parse import urlsplit

import httpx
from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import read_object

MEDIA_API = "https://api.modelarts-maas.com/v1"
IMAGE_MODELS = {"qwen-image", "qwen_image_edit", "qwen-image-edit-2509"}
VIDEO_MODELS = {
    "vidu/viduq3-turbo_text2video", "vidu/viduq3-pro_text2video",
    "vidu/viduq3-turbo_img2video", "vidu/viduq3-pro_img2video",
    "pixverse/pixverse-v6-t2v", "pixverse/pixverse-v6-it2v",
}
MAX_IMAGE_BYTES = 8 * 1024 * 1024


def public_image_url(value):
    try:
        url = urlsplit(value)
        return (url.scheme == "https" and bool(url.hostname) and url.username is None and url.password is None
                and not url.fragment and not any(char.isspace() for char in value))
    except ValueError:
        return False


def validate_image(value, *, remote=False):
    if remote:
        if len(value) > 4096 or not public_image_url(value):
            raise HTTPException(422, "PixVerse 首帧需要云端可访问的 HTTPS 图片链接")
        return
    prefix, _, encoded = value.partition(",")
    formats = {"data:image/jpeg;base64": "JPEG", "data:image/png;base64": "PNG"}
    try:
        if prefix not in formats or len(encoded) > 4 * ((MAX_IMAGE_BYTES + 2) // 3):
            raise ValueError
        raw = base64.b64decode(encoded, validate=True)
        with Image.open(io.BytesIO(raw)) as picture:
            if picture.format != formats[prefix] or picture.width * picture.height > 24_000_000:
                raise ValueError
            picture.verify()
    except (ValueError, OSError, Image.DecompressionBombError):
        raise HTTPException(422, "请提供有效的 JPEG 或 PNG 参考图，文件须在 8 MiB 以内") from None


class MediaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: str = Field(min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=5000)
    size: str
    image: str | None = None
    seconds: int | None = Field(default=None, ge=1, le=15, strict=True)

    def upstream(self, kind):
        if kind == "images":
            if (self.model not in IMAGE_MODELS or len(self.prompt) > 800 or self.seconds is not None
                    or bool(self.image) != (self.model != "qwen-image")):
                raise HTTPException(422, "请核对千问图片型号、参考图和提示词（最多 800 字）")
            if self.size not in {"512x512", "1024x1024", "1536x1024", "1024x1536", "1280x720", "720x1280", "768x1344", "1344x768"}:
                raise HTTPException(422, "不支持的千问图片尺寸")
            body = {"model": self.model, "prompt": self.prompt, "response_format": "b64_json"}
            if self.image:
                validate_image(self.image)
                body["image"] = self.image
            else:
                body["size"] = self.size
            return body
        if kind != "video" or self.model not in VIDEO_MODELS or self.size not in {"1280x720", "720x1280"} or not self.seconds:
            raise HTTPException(422, "请核对华为云视频型号、画幅与时长")
        needs_image = self.model.endswith(("_img2video", "-it2v"))
        if needs_image != bool(self.image):
            raise HTTPException(422, "视频型号需要与首帧输入匹配")
        pixverse = self.model.startswith("pixverse/")
        ratio = "16:9" if self.size == "1280x720" else "9:16"
        inputs = {"prompt": self.prompt}
        if self.image:
            validate_image(self.image, remote=pixverse)
            inputs["media"] = [{"type": "image_url", "url": self.image}]
        return {"model": self.model, "input": inputs, "parameters": {
            "duration": self.seconds, "resolution": "720p", ("ratio" if pixverse else "aspect_ratio"): ratio}}


def provider_json(response):
    if not response.is_success:
        status = response.status_code
        detail = {400: "华为云拒绝了生成参数，请检查尺寸、时长和参考图",
                  401: "华为云鉴权失败", 403: "华为云未授权该模型或账户额度不足",
                  404: "华为云找不到该模型或任务", 429: "华为云当前限流，请稍后重试"}.get(status, "华为云媒体服务暂时不可用")
        raise HTTPException(status if 400 <= status < 500 else 502, detail)
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
        return data
    except ValueError:
        raise HTTPException(502, "华为云媒体响应格式无效") from None


def add_routes(app, ledger, key, authenticate, enabled):
    headers = {"Authorization": f"Bearer {key}"}

    async def owner(request):
        account = await authenticate(request)
        if account not in enabled:
            raise HTTPException(403, "该账号尚未获授权使用华为云图片和视频服务")
        return account

    @app.post("/v1/media/{kind}/generations")
    async def submit(kind: str, request: Request):
        account = await owner(request)
        try:
            data = MediaRequest.model_validate(await read_object(request, 12 * 1024 * 1024))
        except ValidationError:
            raise HTTPException(422, "华为云素材生成参数无效") from None
        body = data.upstream(kind)
        try:
            response = await app.state.http.post(f"{MEDIA_API}/{kind}/generations", headers=headers, json=body)
        except httpx.HTTPError:
            raise HTTPException(502, "华为云提交结果未确认，请核对原任务") from None
        result = provider_json(response)
        if kind == "video":
            task = result.get("task_id")
            if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", task):
                raise HTTPException(502, "华为云未返回视频任务编号")
            await run_in_threadpool(ledger.save_media_task, account, task)
            result = {"task_id": task}
        else:
            items = result.get("data")
            if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict) or not isinstance(items[0].get("b64_json"), str):
                raise HTTPException(502, "千问未返回生成图片")
            result = {"data": [{"b64_json": items[0]["b64_json"]}]}
        return JSONResponse(result, headers={"Cache-Control": "no-store"})

    @app.get("/v1/media/video/generations/{task}")
    async def status(task: str, request: Request):
        account = await owner(request)
        if not await run_in_threadpool(ledger.owns_media_task, account, task):
            raise HTTPException(404, "视频任务不存在")
        try:
            response = await app.state.http.get(f"{MEDIA_API}/video/generations/{task}", headers=headers)
        except httpx.HTTPError:
            raise HTTPException(502, "华为云视频状态暂时不可用，请接回原任务") from None
        result = provider_json(response)
        if result.get("task_id") != task:
            raise HTTPException(502, "华为云返回的视频任务编号不匹配")
        content = result.get("content") or {}
        url = content.get("result_url") if isinstance(content, dict) else None
        data = {"status": result.get("status"), "task_id": task}
        if data["status"] == "succeeded":
            if not isinstance(url, str) or not public_image_url(url):
                raise HTTPException(502, "华为云视频已完成，尚未取得有效的下载链接")
            data["url"] = url
        return JSONResponse(data, headers={"Cache-Control": "no-store"})
