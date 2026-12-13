"""Video generation through OpenAI-compatible services, Kling and Huawei MaaS."""
import asyncio
import mimetypes
import re
from pathlib import Path

import httpx

from ..operations import OperationError, http_error_code
from . import kling, maas
from .task_receipts import Generation, guard, pause_before_poll

NAMES = {"openai": "OpenAI 兼容 Videos API", "kling": "可灵 AI", "vidu": "华为云 · Vidu Q3", "pixverse": "华为云 · PixVerse V6"}


class VideoError(OperationError):
    pass


def configured(config):
    return all(config.get(key) for key in ("base_url", "api_key", "model"))


def generation_receipt(config, prompt, *, size, seconds, image=None, provider="openai", reference_url=None):
    # Video node durations are integer choices, while persisted GenerationInput
    # validates seconds as a float. Keep the durable fingerprint stable on resume.
    seconds = int(seconds)
    recipe = {"size": size, "seconds": seconds}
    settings = maas.receipt_config(config) if provider in {"vidu", "pixverse"} else config
    return Generation(f"video.{provider}", config.get("base_url", "").rstrip("/"), settings,
                      recipe, prompt=prompt, image=image, reference_url=reference_url)


async def generate(config: dict, prompt: str, *, size: str, seconds: int, image: Path | None = None,
                   provider: str = "openai", reference_url: str | None = None) -> tuple[bytes, str, str]:
    if provider not in NAMES:
        raise VideoError(f"未知的视频服务商：{provider}")
    if not configured(config):
        raise VideoError("请先在设置 → 视频生成填写服务地址、API Key 和模型名称")
    generation = generation_receipt(config, prompt, size=size, seconds=seconds, image=image, provider=provider,
                                    reference_url=reference_url)
    with guard(generation.records):
        if provider in {"vidu", "pixverse"}:
            return await _maas_video(config, provider, generation, prompt, size, seconds, image, reference_url)
        if provider == "kling":
            settings = {"duration": seconds, "resolution": "720p"}
            width, height = map(int, size.split("x"))
            if image is None:
                operation = "text-to-video"
                settings["aspect_ratio"] = {"1280x720": "16:9", "720x1280": "9:16"}[size]
                body = {"prompt": prompt, "settings": settings}
            else:
                operation = "image-to-video"
                contents = [{"type": "prompt", "text": prompt}]
                if not generation.final_task:
                    contents.append({"type": "first_frame", "id": "frame_1", "url": kling.frame(image, (width, height))})
                body = {"contents": contents, "settings": settings}
            async with httpx.AsyncClient(timeout=120) as client:
                task_id, urls = await kling.run_task(client, config, generation, operation, body, "video", VideoError)
                return await _download(client, urls[0], task_id)
        return await _generate(config, prompt, size=size, seconds=seconds, image=image, generation=generation)


async def _maas_video(config, provider, generation, prompt, size, seconds, image, reference_url):
    if (reference_url and (provider != "pixverse" or image)) or (image and provider == "pixverse"):
        raise VideoError("PixVerse 首帧使用公网 HTTPS 图片链接，Vidu 首帧可选用项目图片", error_code="INVALID_INPUT")
    if provider == "vidu":
        model = f"vidu/viduq3-{config['model']}_" + ("img2video" if image else "text2video")
    else:
        model = "pixverse/pixverse-v6-" + ("it2v" if reference_url else "t2v")
    async with httpx.AsyncClient(timeout=150, trust_env=False) as client:
        task = generation.final_task
        if not task:
            body = {"model": model, "prompt": prompt, "size": size, "seconds": seconds}
            if image:
                body["image"] = maas.reference_image(image, size=tuple(map(int, size.split("x"))))
            elif reference_url:
                body["image"] = reference_url
            request, result = await maas.submit(client, config, "video", body, generation, VideoError)
            task = result.get("task_id")
            if not isinstance(task, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,160}", task):
                raise VideoError("缺少华为云视频任务号，请核对已提交任务")
            generation.accepted(request, task)
        headers = {"Authorization": f"Bearer {config['api_key']}"}
        for _ in range(240):
            pause_before_poll()
            response = await client.get(f"{config['base_url']}/video/generations/{task}", headers=headers)
            response.raise_for_status()
            result = response.json()
            if result["status"] == "succeeded":
                return await _download(client, result["url"], task)
            if result["status"] in {"failed", "canceled", "cancelled", "expired"}:
                raise VideoError(f"华为云视频任务 {task} 未完成（{result['status']}）", error_code="REMOTE_TASK_FAILED")
            if result["status"] not in {"pending", "queued", "submitted", "running", "processing"}:
                raise VideoError(f"华为云任务 {task} 状态未知，请接回原任务", error_code="REMOTE_TASK_UNKNOWN")
            await asyncio.sleep(3)
    raise VideoError(f"华为云任务 {task} 仍在处理，可稍后接回", error_code="TIMEOUT", uncertain=True)


async def _download(client, url, task_id, headers=None):
    async with client.stream("GET", url, headers=headers, follow_redirects=True) as content:
        if content.is_error:
            raise VideoError(f"下载视频失败（HTTP {content.status_code}），服务端任务编号：{task_id}")
        parts, total = [], 0
        async for chunk in content.aiter_bytes():
            total += len(chunk)
            if total > 100 * 1024 * 1024:
                raise VideoError("生成视频超过 100 MB，请在服务商后台下载")
            parts.append(chunk)
        data = b"".join(parts)
        if data[4:8] == b"ftyp":
            return data, ".mp4", task_id
        if data.startswith(b"\x1a\x45\xdf\xa3"):
            return data, ".webm", task_id
        raise VideoError("视频服务没有返回可播放的 MP4 / WebM 文件")


async def _generate(config, prompt, *, size, seconds, image, generation):
    base = config["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer {config['api_key']}"}
    body = {"model": config["model"], "prompt": prompt, "size": size, "seconds": str(seconds)}
    fields = {key: (None, value) for key, value in body.items()}
    async with httpx.AsyncClient(timeout=120) as client:
        task_id = generation.task(generation.mode)
        if task_id:
            # A complete receipt authorizes polling/download only, never a new POST.
            task = {"id": task_id, "status": "queued"}
        else:
            request = generation.begin(generation.mode, "videos")
            if image:
                with image.open("rb") as source:
                    response = await client.post(f"{base}/videos", headers=headers,
                        files={**fields, "input_reference": (image.name, source, mimetypes.guess_type(image.name)[0] or "image/png")})
            else:
                response = await client.post(f"{base}/videos", headers=headers, files=fields)
            if response.is_error:
                if response.status_code < 500 and response.status_code != 408:
                    generation.rejected(request)
                raise VideoError(f"视频服务提交失败（HTTP {response.status_code}），请核对模型、尺寸和时长是否受支持",
                                 error_code=http_error_code(response.status_code))
            task = response.json()
            task_id = task.get("id", "")
            if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task_id):
                raise VideoError("视频服务未返回有效任务编号，请核对服务商任务后再决定是否重新生成")
            generation.accepted(request, task_id)
        for _ in range(400):
            pause_before_poll()
            status = task.get("status")
            if status == "completed":
                return await _download(client, f"{base}/videos/{task_id}/content", task_id, headers)
            if status in {"failed", "cancelled", "canceled", "expired"}:
                raise VideoError(f"视频生成未完成（{status}），请在服务商后台检查任务 {task_id}",
                                 error_code="REMOTE_TASK_FAILED")
            await asyncio.sleep(3)
            response = await client.get(f"{base}/videos/{task_id}", headers=headers)
            if response.is_error:
                raise VideoError(f"查询视频任务失败（HTTP {response.status_code}），请检查任务 {task_id}")
            task = response.json()
        raise VideoError(f"视频任务等待超时，可接回任务 {task_id} 继续查询", error_code="TIMEOUT", uncertain=True)
