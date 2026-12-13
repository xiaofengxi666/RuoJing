"""Image generation and reference editing, with explicit provider capabilities."""
import asyncio
import base64
import copy
import json
import io
import random
import re
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from PIL import Image, ImageOps

from ...operations import OperationError, http_error_code
from .. import kling, maas
from ..task_receipts import Generation, guard, pause_before_poll, result_meta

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


def _submission(response, generation, request, label):
    if response.is_error:
        if response.status_code < 500 and response.status_code != 408:
            generation.rejected(request)
        raise ImageError(f"{label} HTTP {response.status_code}", error_code=http_error_code(response.status_code))


def _accepted(generation, request, task_id):
    if not isinstance(task_id, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", task_id):
        raise ImageError("图片服务未返回有效任务编号，请核对服务商任务后再决定是否重新生成")
    generation.accepted(request, task_id)
    return task_id


def _results(images, generation):
    for index, image in enumerate(images):
        image.meta.update(result_meta(generation, image.data, index=index, count=len(images)))
    return images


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

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        return None


class DashScopeImages(ImageProvider):
    """通义万相 text2image: submit an async task, then poll the task endpoint."""
    id = "dashscope"
    name = "通义万相（阿里云百炼）"

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        base = self.config.get("base_url", "https://dashscope.aliyuncs.com").rstrip("/")
        return Generation(self.id, base, self.config, {"size": size, "negative": negative, "n": max(1, min(n, 4))},
                          prompt=prompt, image=reference)

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1):
        generation = self.generation_receipt(prompt, size=size, negative=negative, n=n)
        with guard(generation.records):
            return await self._generate(prompt, size=size, negative=negative, n=n, generation=generation)

    async def _generate(self, prompt, *, size, negative, n, generation):
        base = self.config.get("base_url", "https://dashscope.aliyuncs.com").rstrip("/")
        headers = {"Authorization": f"Bearer {self.config['api_key']}", "X-DashScope-Async": "enable"}
        body = {"model": self.config.get("model", "wanx2.1-t2i-turbo"),
                "input": {"prompt": prompt[:800], "negative_prompt": negative[:500]},
                "parameters": {"size": size.replace("x", "*"), "n": max(1, min(n, 4))}}
        async with httpx.AsyncClient(timeout=60) as client:
            task_id = generation.final_task
            if not task_id:
                request = generation.begin("text", "image-synthesis")
                response = await client.post(f"{base}/api/v1/services/aigc/text2image/image-synthesis", headers=headers, json=body)
                _submission(response, generation, request, "通义万相提交失败")
                task_id = _accepted(generation, request, response.json().get("output", {}).get("task_id"))
            for _ in range(180):
                pause_before_poll()
                await asyncio.sleep(2)
                response = await client.get(f"{base}/api/v1/tasks/{task_id}", headers={"Authorization": headers["Authorization"]})
                response.raise_for_status()
                poll = response.json()
                status = poll.get("output", {}).get("task_status")
                if status == "SUCCEEDED":
                    urls = [r["url"] for r in poll["output"].get("results", []) if r.get("url")]
                    if not urls:
                        raise ImageError("通义万相没有返回图片（可能被内容审核拦截）")
                    return _results([await _download(client, url) for url in urls], generation)
                if status in {"FAILED", "CANCELED", "CANCELLED"}:
                    raise ImageError(f"通义万相任务失败：{poll.get('output', {}).get('message', status)}",
                                     error_code="REMOTE_TASK_FAILED")
                if status == "UNKNOWN":
                    raise ImageError("通义万相尚未确认任务状态，可稍后接回原任务", error_code="REMOTE_TASK_UNKNOWN", uncertain=True)
        raise ImageError("通义万相任务超时", error_code="TIMEOUT", uncertain=True)


class OpenAIImages(ImageProvider):
    id = "openai"
    name = "OpenAI 兼容 Images API"
    supports_reference = True

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        return Generation(self.id, self.config.get("base_url", "https://api.openai.com/v1").rstrip("/"), self.config,
                          {"size": size, "negative": negative, "n": max(1, min(n, 4))}, prompt=prompt, image=reference)

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        generation = self.generation_receipt(prompt, size=size, negative=negative, n=n, reference=reference)
        with guard(generation.records):
            return await self._generate(prompt, size=size, negative=negative, n=n, reference=reference, generation=generation)

    async def _generate(self, prompt, *, size, negative, n, reference, generation):
        base = self.config.get("base_url", "https://api.openai.com/v1").rstrip("/")
        body = {"model": self.config.get("model", "gpt-image-1"), "prompt": f"{prompt}\nAvoid: {negative}",
                "size": size, "n": max(1, min(n, 4))}
        async with httpx.AsyncClient(timeout=300) as client:
            headers = {"Authorization": f"Bearer {self.config['api_key']}"}
            if reference is not None:
                # Normalize supported uploads (including WebP/GIF) without changing the source asset.
                output = io.BytesIO()
                with Image.open(reference) as picture:
                    ImageOps.exif_transpose(picture).convert("RGBA").save(output, format="PNG")
                request = generation.begin("image", "images/edits")
                response = await client.post(f"{base}/images/edits", headers=headers,
                    data={key: str(value) for key, value in body.items()},
                    files={"image": ("reference.png", output.getvalue(), "image/png")})
            else:
                request = generation.begin("text", "images/generations")
                response = await client.post(f"{base}/images/generations", json=body, headers=headers)
            _submission(response, generation, request, "图片接口失败")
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


class QwenMaaSImages(ImageProvider):
    id = "qwen_maas"
    name = "华为云 MaaS · 千问图片"
    supports_reference = True

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        return Generation(self.id, self.config.get("base_url", ""), maas.receipt_config(self.config),
                          {"size": size, "n": n}, prompt=prompt, image=reference)

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        if n != 1:
            raise ImageError("华为云千问每次生成一张图片", error_code="INVALID_INPUT")
        if len(prompt) > 800:
            raise ImageError("千问图片提示词含风格描述合计最多 800 字", error_code="INVALID_INPUT")
        model = self.config["edit_model"] if reference else self.config["model"]
        body = {"model": model, "prompt": prompt, "size": size}
        if reference:
            body["image"] = maas.reference_image(reference, edit=True)
        generation = self.generation_receipt(prompt, size=size, n=n, reference=reference)
        with guard(generation.records):
            async with httpx.AsyncClient(timeout=180, trust_env=False) as client:
                _, result = await maas.submit(client, self.config, "images", body, generation, ImageError)
            try:
                encoded = result["data"][0]["b64_json"].split(",")[-1]
                data = base64.b64decode(encoded, validate=True)
                with Image.open(io.BytesIO(data)) as picture:
                    suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}[picture.format]
                    picture.verify()
            except (IndexError, KeyError, TypeError, AttributeError, ValueError, OSError):
                raise ImageError("千问未返回可读取的图片", error_code="ARTIFACT_MISSING") from None
            return _results([GeneratedImage(data, suffix, {"model": model})], generation)


class KlingImages(ImageProvider):
    id = "kling"
    name = "可灵 AI"
    supports_reference = True
    ratios = ((1, 1), (16, 9), (9, 16), (4, 3), (3, 4), (3, 2), (2, 3), (21, 9))

    def configured(self):
        return all(self.config.get(key) for key in ("api_key", "base_url", "model"))

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        return Generation(self.id, self.config["base_url"].rstrip("/"), self.config,
                          {"size": size, "negative": negative, "n": max(1, min(n, 4))}, prompt=prompt, image=reference)

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        receipt = self.generation_receipt(prompt, size=size, negative=negative, n=n, reference=reference)
        width, height = map(int, size.split("x"))
        if min(width, height) <= 0:
            raise ImageError("图片宽高须大于零", error_code="INVALID_INPUT")
        x, y = min(self.ratios, key=lambda ratio: abs(width / height - ratio[0] / ratio[1]))
        contents = [{"type": "prompt", "text": f"{prompt}\nAvoid: {negative}" if negative else prompt}]
        if reference is not None and not receipt.final_task:
            contents.append({"type": "refer_image", "id": "reference", "url": kling.frame(reference)})
        body = {"contents": contents, "settings": {"aspect_ratio": f"{x}:{y}", "n": receipt.recipe["n"]}}
        with guard(receipt.records):
            async with httpx.AsyncClient(timeout=120) as client:
                try:
                    _, urls = await kling.run_task(client, self.config, receipt, "image-generation", body, "image", ImageError)
                    images = []
                    for url in urls:
                        response = await client.get(url, follow_redirects=True)
                        response.raise_for_status()
                        with Image.open(io.BytesIO(response.content)) as picture:
                            output = io.BytesIO()
                            ImageOps.fit(picture, (width, height), method=Image.Resampling.LANCZOS).save(output, format="PNG")
                        images.append(GeneratedImage(output.getvalue()))
                    return _results(images, receipt)
                except httpx.HTTPError as exc:
                    raise ImageError("可灵图片服务连接或下载失败，请检查网络后重试", error_code="CONNECTION_FAILED") from exc
                except OSError as exc:
                    raise ImageError("可灵返回的图片无法读取", error_code="ARTIFACT_MISSING") from exc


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
    {{width}}, {{height}}, {{seed}}, {{n}}; otherwise a plain SDXL txt2img graph is used."""
    id = "comfyui"
    name = "本地 ComfyUI"

    def configured(self) -> bool:
        return bool(self.config.get("base_url"))

    def _workflow(self, prompt, negative, width, height, *, n=1, template=None) -> dict:
        seed = random.randint(0, 2**31 - 1)
        path = self.config.get("workflow_path")
        if path:
            text = template if template is not None else Path(path).read_text("utf-8")
            for key, value in {"prompt": prompt, "negative": negative, "width": width, "height": height,
                               "seed": seed, "n": max(1, min(n, 4))}.items():
                encoded = json.dumps(value)
                text = text.replace(f'"{{{{{key}}}}}"', encoded).replace(f"{{{{{key}}}}}", encoded.strip('"'))
            return json.loads(text)
        graph = copy.deepcopy(template if template is not None else DEFAULT_WORKFLOW)
        graph["4"]["inputs"]["ckpt_name"] = self.config.get("checkpoint", "")
        graph["5"]["inputs"].update(width=width, height=height, batch_size=max(1, min(n, 4)))
        graph["6"]["inputs"]["text"] = prompt
        graph["7"]["inputs"]["text"] = negative
        graph["3"]["inputs"]["seed"] = seed
        return graph

    def generation_receipt(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1, reference=None):
        path = self.config.get("workflow_path")
        recipe = {"size": size, "negative": negative, "n": max(1, min(n, 4)),
                  "workflow": Path(path).read_text("utf-8") if path else DEFAULT_WORKFLOW}
        return Generation(self.id, self.config["base_url"].rstrip("/"), self.config, recipe, prompt=prompt, image=reference)

    async def generate(self, prompt, *, size="1024x1024", negative=NEGATIVE, n=1):
        generation = self.generation_receipt(prompt, size=size, negative=negative, n=n)
        with guard(generation.records):
            return await self._generate(prompt, size=size, negative=negative, n=n, generation=generation)

    async def _generate(self, prompt, *, size, negative, n, generation):
        base = self.config["base_url"].rstrip("/")
        width, height = (int(v) for v in size.lower().split("x"))
        async with httpx.AsyncClient(timeout=60) as client:
            prompt_id = generation.final_task
            if not prompt_id:
                graph = self._workflow(prompt, negative, width, height, n=n, template=generation.recipe["workflow"])
                request = generation.begin("text", "prompt")
                try:
                    response = await client.post(f"{base}/prompt", json={"prompt": graph, "client_id": uuid.uuid4().hex})
                except httpx.ConnectError:
                    raise ImageError("无法连接 ComfyUI", error_code="CONNECTION_FAILED") from None
                _submission(response, generation, request, "ComfyUI 拒绝工作流")
                prompt_id = _accepted(generation, request, response.json().get("prompt_id"))
            for _ in range(600):
                pause_before_poll()
                await asyncio.sleep(1)
                response = await client.get(f"{base}/history/{prompt_id}")
                response.raise_for_status()
                history = response.json()
                if prompt_id not in history:
                    continue
                entry = history[prompt_id]
                if entry.get("status", {}).get("status_str") == "error":
                    raise ImageError("ComfyUI 执行出错，请查看 ComfyUI 控制台", error_code="REMOTE_TASK_FAILED")
                images = []
                outputs = entry.get("outputs", {})
                # JSON object order may change between history responses. Keep
                # batch indices stable when a custom graph has multiple outputs.
                for output_id in sorted(outputs):
                    output = outputs[output_id]
                    for image in output.get("images", []):
                        view = await client.get(f"{base}/view", params={"filename": image["filename"],
                                                                        "subfolder": image.get("subfolder", ""),
                                                                        "type": image.get("type", "output")})
                        view.raise_for_status()
                        images.append(GeneratedImage(view.content, Path(image["filename"]).suffix or ".png",
                                                     {"comfy_file": image["filename"]}))
                if images:
                    return _results(images, generation)
        raise ImageError("ComfyUI 生成超时", error_code="TIMEOUT", uncertain=True)


PROVIDERS: dict[str, type[ImageProvider]] = {cls.id: cls for cls in (DashScopeImages, OpenAIImages, ComfyUIImages, KlingImages, QwenMaaSImages)}


def create(provider_id: str, settings) -> ImageProvider:
    if provider_id not in PROVIDERS:
        raise ImageError(f"未知的图片后端：{provider_id}")
    return PROVIDERS[provider_id](settings.get(f"image.{provider_id}", {}))
