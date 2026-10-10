"""Generative 3D backends (text/image → textured .glb): Tripo, Meshy, and a local Hunyuan3D-2 api_server.

Organic assets (characters, creatures, props with irregular shapes) come from here; hard-surface and
blockout geometry goes through the parametric Blender pipeline in ruojing.modeling instead."""
import asyncio
import base64
import mimetypes
from pathlib import Path

import httpx


class Model3DError(RuntimeError):
    pass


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

    async def generate(self, *, prompt: str = "", image: Path | None = None) -> bytes:
        raise NotImplementedError


class Tripo(Model3DProvider):
    id = "tripo"
    name = "Tripo3D"
    base = "https://api.tripo3d.ai/v2/openapi"

    async def generate(self, *, prompt="", image=None):
        headers = {"Authorization": f"Bearer {self.config['api_key']}"}
        async with httpx.AsyncClient(timeout=120) as client:
            if image is not None:
                upload = await client.post(f"{self.base}/upload", headers=headers,
                                           files={"file": (image.name, image.read_bytes(), mimetypes.guess_type(image.name)[0] or "image/png")})
                token = upload.json().get("data", {}).get("image_token")
                if not token:
                    raise Model3DError(f"Tripo 上传图片失败：{upload.text[:300]}")
                body = {"type": "image_to_model", "file": {"type": image.suffix.lstrip(".").replace("jpeg", "jpg") or "png", "file_token": token}}
            else:
                body = {"type": "text_to_model", "prompt": prompt[:1000]}
            created = (await client.post(f"{self.base}/task", headers=headers, json=body)).json()
            if created.get("code") != 0:
                raise Model3DError(f"Tripo 提交失败：{created.get('message', created)}")
            task_id = created["data"]["task_id"]

            def read(data):
                task = data.get("data", {})
                status = task.get("status")
                if status in {"failed", "banned", "expired", "cancelled", "unknown"}:
                    return False, None, f"Tripo 任务失败：{status}"
                if status == "success":
                    output = task.get("output", {})
                    model = output.get("pbr_model") or output.get("model") or output.get("base_model")
                    return True, model.get("url") if isinstance(model, dict) else model, None
                return False, None, None

            url = await _poll(client, f"{self.base}/task/{task_id}", headers, read)
            return (await client.get(url, timeout=300)).content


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
                url = await _poll(client, f"{self.base}/v1/image-to-3d/{created['result']}", headers, read)
            else:
                preview = (await client.post(f"{self.base}/v2/text-to-3d", headers=headers,
                                             json={"mode": "preview", "prompt": prompt[:600], "art_style": "realistic"})).json()
                if "result" not in preview:
                    raise Model3DError(f"Meshy 提交失败：{preview}")
                await _poll(client, f"{self.base}/v2/text-to-3d/{preview['result']}", headers, read)
                refine = (await client.post(f"{self.base}/v2/text-to-3d", headers=headers,
                                            json={"mode": "refine", "preview_task_id": preview["result"], "enable_pbr": True})).json()
                url = await _poll(client, f"{self.base}/v2/text-to-3d/{refine['result']}", headers, read)
            if not url:
                raise Model3DError("Meshy 没有返回 glb 地址")
            return (await client.get(url, timeout=300)).content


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
            return response.content


PROVIDERS: dict[str, type[Model3DProvider]] = {cls.id: cls for cls in (Tripo, Meshy, Hunyuan3DLocal)}


def create(provider_id: str, settings) -> Model3DProvider:
    if provider_id not in PROVIDERS:
        raise Model3DError(f"未知的 3D 生成后端：{provider_id}")
    return PROVIDERS[provider_id](settings.get(f"model3d.{provider_id}", {}))
