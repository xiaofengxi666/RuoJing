"""Kling's versioned media APIs share submission receipts and the GET /tasks endpoint."""
import asyncio
import base64
import io
import re
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from ..operations import OperationError, http_error_code
from .task_receipts import Generation, pause_before_poll


def frame(path: Path, size: tuple[int, int] | None = None) -> str:
    """Encode one local frame in a format accepted by both Kling media endpoints."""
    try:
        with Image.open(path) as picture:
            width, height = picture.size
            if size is None and (min(width, height) < 300 or not 0.4 <= width / height <= 2.5):
                raise ValueError("可灵参考图的宽高均须至少 300 像素，宽高比须在 2:5 到 5:2 之间")
            if size is None and picture.format in {"JPEG", "PNG"}:
                data = path.read_bytes()
            else:
                output = io.BytesIO()
                picture = ImageOps.exif_transpose(picture).convert("RGBA")
                if size is not None:
                    # Kling derives video aspect ratio from its first frame.
                    picture = ImageOps.pad(picture, size, color="black")
                picture.save(output, format="PNG")
                data = output.getvalue()
    except OSError as exc:
        raise ValueError("无法读取可灵参考图，请重新选择图片") from exc
    if len(data) > 30 * 1024 * 1024:
        raise ValueError("可灵参考图须在 30 MB 以内")
    return base64.b64encode(data).decode("ascii")


async def run_task(client: httpx.AsyncClient, config: dict, generation: Generation, operation: str,
                   body: dict, kind: str, error: type[OperationError]) -> tuple[str, list[str]]:
    base = config["base_url"].rstrip("/")
    headers = {"Authorization": f"Bearer {config['api_key']}"}
    task_id = generation.final_task
    if not task_id:
        request = generation.begin(generation.mode, operation)
        response = await client.post(f"{base}/{operation}/{config['model']}", json=body, headers=headers)
        if response.is_error:
            if response.status_code < 500 and response.status_code != 408:
                generation.rejected(request)
            raise error(f"可灵提交失败（HTTP {response.status_code}），请核对 API Key、账户额度和输入参数",
                        error_code=http_error_code(response.status_code))
        payload = response.json()
        if not isinstance(payload, dict):
            raise error("可灵提交响应格式无效，请核对服务商任务")
        code = payload.get("code")
        if isinstance(code, int) and code != 0:
            if 1000 <= code < 2000:
                generation.rejected(request)
            raise error(f"可灵提交失败（服务码 {code}）")
        task = payload.get("data")
        task_id = task.get("id") if isinstance(task, dict) else None
        if code != 0 or not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task_id):
            raise error("可灵未返回有效任务编号，请核对服务商任务后再决定是否重新生成")
        generation.accepted(request, task_id)

    for _ in range(240):
        pause_before_poll()
        response = await client.get(f"{base}/tasks", params={"task_ids": task_id}, headers=headers)
        if response.is_error:
            raise error(f"查询可灵任务 {task_id} 失败（HTTP {response.status_code}）",
                        error_code=http_error_code(response.status_code))
        payload = response.json()
        if not isinstance(payload, dict) or payload.get("code") != 0 or not isinstance(payload.get("data"), list):
            raise error(f"可灵未返回任务 {task_id} 的状态")
        task = next((item for item in payload["data"] if isinstance(item, dict) and item.get("id") == task_id), {})
        status = task.get("status")
        if status == "succeeded":
            urls = [item["url"] for item in task.get("outputs") or []
                    if isinstance(item, dict) and item.get("type") == kind and isinstance(item.get("url"), str)
                    and item["url"].startswith(("https://", "http://"))]
            if not urls:
                raise error(f"可灵任务 {task_id} 已完成，但缺少生成文件", error_code="ARTIFACT_MISSING")
            return task_id, urls
        if status == "failed":
            raise error(f"可灵任务 {task_id} 失败：{task.get('message') or '请查看服务商任务记录'}",
                        error_code="REMOTE_TASK_FAILED")
        if task and status not in {"submitted", "processing"}:
            raise error(f"可灵任务 {task_id} 状态未知", error_code="REMOTE_TASK_UNKNOWN")
        await asyncio.sleep(5)
    raise error(f"可灵任务等待超时，可接回任务 {task_id} 继续查询", error_code="TIMEOUT", uncertain=True)
