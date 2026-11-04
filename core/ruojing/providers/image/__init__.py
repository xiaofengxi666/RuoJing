"""Image generation and reference editing, with explicit provider capabilities."""
import asyncio
import base64
import copy
import json
import io
import random
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ...operations import OperationError, http_error_code

PURPOSE_HINTS = {
    "concept": "game concept art, cohesive art direction, detailed, high quality",
    "sprite": "single game sprite, centered, full body, plain flat solid background, clean silhouette, no text",
    "texture": "seamless tileable texture, top-down flat lighting, no shadows, no perspective",
    "ui": "game UI element, clean vector style, flat, centered on plain background, no text",
    "background": "game background environment, wide composition, no characters, no text",
    "icon": "game item icon, centered, simple background, bold readable shape",
}
NEGATIVE = "text, watermark, signature, logo, blurry, low quality, deformed"


class ImageError(OperationError):
    pass


@dataclass
class GeneratedImage:
    data: bytes
    suffix: str = ".png"
    meta: dict = field(default_factory=dict)


def build_prompt(prompt: str, purpose: str, style: str = "") -> str:
    parts = [prompt.strip(), style.strip(), PURPOSE_HINTS.get(purpose, "")]
    return ", ".join(p for p in parts if p)


def _suffix(content_type: str, url: str = "") -> str:
    if "jpeg" in content_type or url.lower().split("?")[0].endswith((".jpg", ".jpeg")):
        return ".jpg"
    if "webp" in content_type:
        return ".webp"
    return ".png"


async def _download(client: httpx.AsyncClient, url: str) -> GeneratedImage:
    response = await client.get(url, timeout=120)
    response.raise_for_status()
    return GeneratedImage(response.content, _suffix(response.headers.get("content-type", ""), url), {"source_url": url})


class ImageProvider:
    id = "base"
    name = "base"
    supports_reference = False

    def __init__(self, config: dict):
        self.config = config

    def configured(self) -> bool:
        return bool(self.config.get("api_key"))

    async def generate(self, prompt: str, *, size: str = "1024x1024", negative: str = NEGATIVE, n: int = 1) -> list[GeneratedImage]:
        raise NotImplementedError


class DashScopeImages(ImageProvider):
    """通义万相 text2image: submit an async task, then poll the task endpoint."""
    id = "dashscope"
    name = "通义万相（阿里云百炼）"

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1):
        base = self.config.get("base_url", "https://dashscope.aliyuncs.com").rstrip("/")
        headers = {"Authorization": f"Bearer {self.config['api_key']}", "X-DashScope-Async": "enable"}
        body = {"model": self.config.get("model", "wanx2.1-t2i-turbo"),
                "input": {"prompt": prompt[:800], "negative_prompt": negative[:500]},
                "parameters": {"size": size.replace("x", "*"), "n": max(1, min(n, 4))}}
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(f"{base}/api/v1/services/aigc/text2image/image-synthesis", headers=headers, json=body)
            if response.status_code >= 400:
                raise ImageError(f"通义万相提交失败 HTTP {response.status_code}", error_code=http_error_code(response.status_code))
            data = response.json()
            if response.status_code >= 400 or "output" not in data:
                raise ImageError(f"通义万相提交失败：{data.get('message') or response.text[:300]}")
            task_id = data["output"]["task_id"]
            for _ in range(180):
                await asyncio.sleep(2)
                poll = (await client.get(f"{base}/api/v1/tasks/{task_id}", headers={"Authorization": headers["Authorization"]})).json()
                status = poll.get("output", {}).get("task_status")
                if status == "SUCCEEDED":
                    urls = [r["url"] for r in poll["output"].get("results", []) if r.get("url")]
                    if not urls:
                        raise ImageError("通义万相没有返回图片（可能被内容审核拦截）")
                    return [await _download(client, url) for url in urls]
                if status in {"FAILED", "CANCELED", "UNKNOWN"}:
                    raise ImageError(f"通义万相任务失败：{poll.get('output', {}).get('message', status)}")
        raise ImageError("通义万相任务超时", error_code="TIMEOUT", uncertain=True)


class OpenAIImages(ImageProvider):
    id = "openai"
    name = "OpenAI 兼容 Images API"
    supports_reference = True

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        base = self.config.get("base_url", "https://api.openai.com/v1").rstrip("/")
        body = {"model": self.config.get("model", "gpt-image-1"), "prompt": f"{prompt}\nAvoid: {negative}",
                "size": size, "n": max(1, min(n, 4))}
        async with httpx.AsyncClient(timeout=300) as client:
            headers = {"Authorization": f"Bearer {self.config['api_key']}"}
            if reference is not None:
                # Normalize supported uploads (including WebP/GIF) without changing the source asset.
                from PIL import Image, ImageOps
                output = io.BytesIO()
                with Image.open(reference) as picture:
                    ImageOps.exif_transpose(picture).convert("RGBA").save(output, format="PNG")
                response = await client.post(f"{base}/images/edits", headers=headers,
                    data={key: str(value) for key, value in body.items()},
                    files={"image": ("reference.png", output.getvalue(), "image/png")})
            else:
                response = await client.post(f"{base}/images/generations", json=body, headers=headers)
            if response.status_code >= 400:
                raise ImageError(f"图片接口失败 HTTP {response.status_code}",
                    error_code=http_error_code(response.status_code))
            images = []
            for item in response.json().get("data", []):
                if item.get("b64_json"):
                    images.append(GeneratedImage(base64.b64decode(item["b64_json"]), ".png",
                                                 {"revised_prompt": item.get("revised_prompt")}))
                elif item.get("url"):
                    images.append(await _download(client, item["url"]))
            if not images:
                raise ImageError("图片接口没有返回结果", error_code="ARTIFACT_MISSING")
            return images


DEFAULT_WORKFLOW = {
    "3": {"class_type": "KSampler", "inputs": {"seed": 0, "steps": 28, "cfg": 6.5, "sampler_name": "dpmpp_2m",
                                               "scheduler": "karras", "denoise": 1, "model": ["4", 0],
                                               "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["5", 0]}},
    "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": ""}},
    "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
    "6": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["4", 1]}},
    "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
    "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "ruojing", "images": ["8", 0]}},
}


class ComfyUIImages(ImageProvider):
    """Local ComfyUI. A custom API-format workflow may use the placeholders {{prompt}}, {{negative}},
    {{width}}, {{height}}, {{seed}}; otherwise a plain SDXL txt2img graph is used."""
    id = "comfyui"
    name = "本地 ComfyUI"

    def configured(self) -> bool:
        return bool(self.config.get("base_url"))

    def _workflow(self, prompt, negative, width, height) -> dict:
        seed = random.randint(0, 2**31 - 1)
        path = self.config.get("workflow_path")
        if path:
            text = Path(path).read_text("utf-8")
            for key, value in {"prompt": prompt, "negative": negative, "width": width, "height": height, "seed": seed}.items():
                encoded = json.dumps(value)
                text = text.replace(f'"{{{{{key}}}}}"', encoded).replace(f"{{{{{key}}}}}", encoded.strip('"'))
            return json.loads(text)
        graph = copy.deepcopy(DEFAULT_WORKFLOW)
        graph["4"]["inputs"]["ckpt_name"] = self.config.get("checkpoint", "")
        graph["5"]["inputs"].update(width=width, height=height)
        graph["6"]["inputs"]["text"] = prompt
        graph["7"]["inputs"]["text"] = negative
        graph["3"]["inputs"]["seed"] = seed
        return graph

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1):
        base = self.config["base_url"].rstrip("/")
        width, height = (int(v) for v in size.lower().split("x"))
        async with httpx.AsyncClient(timeout=60) as client:
            try:
                response = await client.post(f"{base}/prompt", json={"prompt": self._workflow(prompt, negative, width, height),
                                                                      "client_id": uuid.uuid4().hex})
            except httpx.ConnectError:
                raise ImageError("无法连接 ComfyUI", error_code="CONNECTION_FAILED") from None
            if response.status_code >= 400:
                raise ImageError(f"ComfyUI 拒绝工作流 HTTP {response.status_code}", error_code=http_error_code(response.status_code))
            prompt_id = response.json()["prompt_id"]
            for _ in range(600):
                await asyncio.sleep(1)
                history = (await client.get(f"{base}/history/{prompt_id}")).json()
                if prompt_id not in history:
                    continue
                entry = history[prompt_id]
                if entry.get("status", {}).get("status_str") == "error":
                    raise ImageError("ComfyUI 执行出错，请查看 ComfyUI 控制台")
                images = []
                for output in entry.get("outputs", {}).values():
                    for image in output.get("images", []):
                        view = await client.get(f"{base}/view", params={"filename": image["filename"],
                                                                        "subfolder": image.get("subfolder", ""),
                                                                        "type": image.get("type", "output")})
                        images.append(GeneratedImage(view.content, Path(image["filename"]).suffix or ".png",
                                                     {"comfy_file": image["filename"]}))
                if images:
                    return images
        raise ImageError("ComfyUI 生成超时", error_code="TIMEOUT", uncertain=True)


PROVIDERS: dict[str, type[ImageProvider]] = {cls.id: cls for cls in (DashScopeImages, OpenAIImages, ComfyUIImages)}


def create(provider_id: str, settings) -> ImageProvider:
    if provider_id not in PROVIDERS:
        raise ImageError(f"未知的图片后端：{provider_id}")
    return PROVIDERS[provider_id](settings.get(f"image.{provider_id}", {}))
