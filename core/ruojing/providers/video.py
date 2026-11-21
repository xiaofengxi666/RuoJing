"""An explicitly configured, OpenAI-compatible Videos API (submit / poll / content)."""
import asyncio
import mimetypes
import re
from pathlib import Path

import httpx

from ..operations import OperationError, http_error_code
from .task_receipts import Generation, guard, pause_before_poll


class VideoError(OperationError):
    pass


def generation_receipt(config, prompt, *, size, seconds, image=None):
    return Generation("video.openai", config.get("base_url", "").rstrip("/"), config,
                      {"size": size, "seconds": seconds}, prompt=prompt, image=image)


async def generate(config: dict, prompt: str, *, size: str, seconds: int, image: Path | None = None) -> tuple[bytes, str, str]:
    base = config.get("base_url", "").rstrip("/")
    if not base or not config.get("api_key") or not config.get("model"):
        raise VideoError("请先在设置 → 视频生成填写服务地址、API Key 和模型名称")
    generation = generation_receipt(config, prompt, size=size, seconds=seconds, image=image)
    with guard(generation.records):
        return await _generate(config, prompt, size=size, seconds=seconds, image=image, generation=generation)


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
                async with client.stream("GET", f"{base}/videos/{task_id}/content", headers=headers, follow_redirects=True) as content:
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
            if status in {"failed", "cancelled", "canceled", "expired"}:
                raise VideoError(f"视频生成未完成（{status}），请在服务商后台检查任务 {task_id}",
                                 error_code="REMOTE_TASK_FAILED")
            await asyncio.sleep(3)
            response = await client.get(f"{base}/videos/{task_id}", headers=headers)
            if response.is_error:
                raise VideoError(f"查询视频任务失败（HTTP {response.status_code}），请检查任务 {task_id}")
            task = response.json()
        raise VideoError(f"视频任务等待超时，可接回任务 {task_id} 继续查询", error_code="TIMEOUT", uncertain=True)
