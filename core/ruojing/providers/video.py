"""An explicitly configured, OpenAI-compatible Videos API (submit / poll / content)."""
import asyncio
import mimetypes
import re
from pathlib import Path

import httpx

from ..operations import OperationError


class VideoError(OperationError):
    pass


async def generate(config: dict, prompt: str, *, size: str, seconds: int, image: Path | None = None) -> tuple[bytes, str, str]:
    base = config.get("base_url", "").rstrip("/")
    if not base or not config.get("api_key") or not config.get("model"):
        raise VideoError("请先在设置 → 视频生成填写服务地址、API Key 和模型名称")
    headers = {"Authorization": f"Bearer {config['api_key']}"}
    body = {"model": config["model"], "prompt": prompt, "size": size, "seconds": str(seconds)}
    fields = {key: (None, value) for key, value in body.items()}
    async with httpx.AsyncClient(timeout=120) as client:
        if image:
            with image.open("rb") as source:
                response = await client.post(f"{base}/videos", headers=headers,
                    files={**fields, "input_reference": (image.name, source, mimetypes.guess_type(image.name)[0] or "image/png")})
        else:
            response = await client.post(f"{base}/videos", headers=headers, files=fields)
        if response.is_error:
            raise VideoError(f"视频服务提交失败（HTTP {response.status_code}），请核对模型、尺寸和时长是否受支持")
        task = response.json()
        task_id = task.get("id", "")
        if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task_id):
            raise VideoError("视频服务未返回有效任务编号，请使用兼容 Videos API 的服务")
        for _ in range(400):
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
                raise VideoError(f"视频生成未完成（{status}），请在服务商后台检查任务 {task_id}")
            await asyncio.sleep(3)
            response = await client.get(f"{base}/videos/{task_id}", headers=headers)
            if response.is_error:
                raise VideoError(f"查询视频任务失败（HTTP {response.status_code}），请检查任务 {task_id}")
            task = response.json()
        raise VideoError(f"视频任务等待超时，请先在服务商后台检查任务 {task_id}，避免重复提交")
