"""Generative 3D backends (text/image → textured .glb): Tripo, Meshy, and a local Hunyuan3D-2 api_server.

Organic assets (characters, creatures, props with irregular shapes) come from here; hard-surface and
blockout geometry goes through the parametric Blender pipeline in ruojing.modeling instead."""
import asyncio
import base64
import mimetypes
from dataclasses import dataclass
from pathlib import Path

import httpx


class Model3DError(RuntimeError):
    pass


@dataclass
class GeneratedModel:
    data: bytes
    task_id: str | None = None  # 服务商侧的任务 id；绑骨/动画等后续任务凭它引用模型，本地后端没有


def _data_uri(path: Path) -> str:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


async def _poll(client: httpx.AsyncClient, url: str, headers: dict, read, interval: float = 4, attempts: int = 300):
    """`read(json)` returns (done, url_or_None, error_or_None)."""
    for _ in range(attempts):
        response = await client.get(url, headers=headers)
        done, result, error = read(response.json())
        if error:
            raise Model3DError(error)
        if done:
            return result
        await asyncio.sleep(interval)
    raise Model3DError("3D 生成超时")


class Model3DProvider:
    id = "base"
    name = "base"
    modes = ("text", "image")

    def __init__(self, config: dict):
        self.config = config

    def configured(self) -> bool:
        return bool(self.config.get("api_key"))

    async def generate(self, *, prompt: str = "", image: Path | None = None) -> GeneratedModel:
        raise NotImplementedError


class Tripo(Model3DProvider):
    """Tripo OpenAPI v3（v2 已于 2026-11-01 下线）：每种能力一个端点，文件与上游任务统一走 `input` 字段。"""
    id = "tripo"
    name = "Tripo3D"
    base = "https://openapi.tripo3d.ai/v3"
    model = "tripo-v3.1"  # 固定模型版本，保证同一项目的产出一致

    async def _create(self, client: httpx.AsyncClient, headers: dict, endpoint: str, body: dict) -> dict:
        response = await client.post(f"{self.base}/{endpoint}", headers=headers, json=body)
        try:
            return response.json()
        except ValueError:
            return {"code": response.status_code, "message": response.text[:300]}

    async def generate(self, *, prompt="", image=None):
        headers = {"Authorization": f"Bearer {self.config['api_key']}"}
        async with httpx.AsyncClient(timeout=120) as client:
            if image is not None:
                upload = await client.post(f"{self.base}/files", headers=headers,
                                           files={"file": (image.name, image.read_bytes(), mimetypes.guess_type(image.name)[0] or "image/png")})
                token = (upload.json().get("data") or {}).get("file_token") if upload.status_code < 400 else None
                if not token:
                    raise Model3DError(f"Tripo 上传图片失败：{upload.text[:300]}")
                created = await self._create(client, headers, "generation/image-to-model", {"input": token, "model": self.model})
                if created.get("code") != 0:
                    # 官方文档对图生模型的字段名前后不一（input / file_token）；创建失败不计费，换字段重试一次
                    created = await self._create(client, headers, "generation/image-to-model",
                                                 {"file_token": token, "model": self.model})
            else:
                created = await self._create(client, headers, "generation/text-to-model", {"prompt": prompt[:1000], "model": self.model})
            if created.get("code") != 0:
                raise Model3DError(f"Tripo 提交失败：{created.get('message', created)}")
            task_id = created["data"]["task_id"]

            def read(data):
                task = data.get("data") or {}
                status = task.get("status")
                if status in {"failed", "banned", "expired", "cancelled", "unknown"}:
                    return False, None, f"Tripo 任务失败：{status}"
                if status == "success":
                    url = (task.get("output") or {}).get("model_url")
                    if not url:
                        return False, None, "Tripo 没有返回模型地址"
                    return True, url, None
                return False, None, None

            url = await _poll(client, f"{self.base}/tasks/{task_id}", headers, read, interval=2)
            # 模型地址 5 分钟后过期，轮询成功后立即下载
            return GeneratedModel((await client.get(url, timeout=300)).content, task_id)


class Meshy(Model3DProvider):
    id = "meshy"
    name = "Meshy"
    base = "https://api.meshy.ai/openapi"

    async def generate(self, *, prompt="", image=None):
        headers = {"Authorization": f"Bearer {self.config['api_key']}"}

        def read(data):
            status = data.get("status")
            if status in {"FAILED", "CANCELED", "EXPIRED"}:
                return False, None, f"Meshy 任务失败：{data.get('task_error', {}).get('message', status)}"
            return status == "SUCCEEDED", (data.get("model_urls") or {}).get("glb"), None

        async with httpx.AsyncClient(timeout=120) as client:
            if image is not None:
                created = (await client.post(f"{self.base}/v1/image-to-3d", headers=headers,
                                             json={"image_url": _data_uri(image), "should_texture": True,
                                                   "enable_pbr": True})).json()
                if "result" not in created:
                    raise Model3DError(f"Meshy 提交失败：{created}")
                task_id = created["result"]
                url = await _poll(client, f"{self.base}/v1/image-to-3d/{task_id}", headers, read)
            else:
                preview = (await client.post(f"{self.base}/v2/text-to-3d", headers=headers,
                                             json={"mode": "preview", "prompt": prompt[:600], "art_style": "realistic"})).json()
                if "result" not in preview:
                    raise Model3DError(f"Meshy 提交失败：{preview}")
                await _poll(client, f"{self.base}/v2/text-to-3d/{preview['result']}", headers, read)
                refine = (await client.post(f"{self.base}/v2/text-to-3d", headers=headers,
                                            json={"mode": "refine", "preview_task_id": preview["result"], "enable_pbr": True})).json()
                if "result" not in refine:
                    raise Model3DError(f"Meshy 提交失败：{refine}")
                task_id = refine["result"]  # 绑骨要求带贴图的模型，引用 refine 任务而不是 preview
                url = await _poll(client, f"{self.base}/v2/text-to-3d/{task_id}", headers, read)
            if not url:
                raise Model3DError("Meshy 没有返回 glb 地址")
            return GeneratedModel((await client.get(url, timeout=300)).content, task_id)


class Hunyuan3DLocal(Model3DProvider):
    """Tencent Hunyuan3D-2 `api_server.py` (POST /generate returns a .glb). Text input needs the server
    started with --enable_t23d."""
    id = "hunyuan3d_local"
    name = "混元3D（本地部署）"

    def configured(self) -> bool:
        return bool(self.config.get("base_url"))

    async def generate(self, *, prompt="", image=None):
        body = {"texture": True, "seed": 1234, "octree_resolution": 256, "num_inference_steps": 30, "type": "glb"}
        if image is not None:
            body["image"] = base64.b64encode(image.read_bytes()).decode()
        else:
            body["text"] = prompt
        async with httpx.AsyncClient(timeout=1800) as client:
            try:
                response = await client.post(self.config["base_url"].rstrip("/") + "/generate", json=body)
            except httpx.ConnectError:
                raise Model3DError(f"无法连接混元3D 服务：{self.config['base_url']}") from None
            if response.status_code >= 400 or not response.content.startswith(b"glTF"):
                raise Model3DError(f"混元3D 生成失败：{response.text[:300]}")
            return GeneratedModel(response.content)


PROVIDERS: dict[str, type[Model3DProvider]] = {cls.id: cls for cls in (Tripo, Meshy, Hunyuan3DLocal)}


def create(provider_id: str, settings) -> Model3DProvider:
    if provider_id not in PROVIDERS:
        raise Model3DError(f"未知的 3D 生成后端：{provider_id}")
    return PROVIDERS[provider_id](settings.get(f"model3d.{provider_id}", {}))
