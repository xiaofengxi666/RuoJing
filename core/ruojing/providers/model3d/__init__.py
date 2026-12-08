"""Generative 3D backends (text/image → textured .glb): Tripo, Meshy, and a local Hunyuan3D-2 api_server.

Organic assets (characters, creatures, props with irregular shapes) come from here; hard-surface and
blockout geometry goes through the parametric Blender pipeline in ruojing.modeling instead."""
import asyncio
import base64
import mimetypes
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from ...operations import OperationError, http_error_code
from ..task_receipts import record as record_task
from ..task_receipts import Generation, guard, pause_before_poll


class Model3DError(OperationError):
    pass


@dataclass
class GeneratedModel:
    data: bytes
    task_id: str | None = None  # 服务商侧的任务 id；绑骨/动画等后续任务凭它引用模型，本地后端没有


# 标准动作名：工具参数、剪辑命名、精灵图行名都用它们，各服务商在内部映射到自己的动作库
MOTIONS = ("idle", "walk", "run", "jump", "fall", "attack", "shoot", "hurt", "death")
RIG_TYPES = ("biped", "quadruped", "hexapod", "octopod", "serpentine", "aquatic")


@dataclass
class RigSource:
    """绑骨输入：同一服务商生成且本地未改动的模型先引用任务 id，被拒（过期等）再上传 glb；其余直接上传。"""
    task_id: str | None = None
    glb: Path | None = None


@dataclass
class AnimationFile:
    data: bytes
    motions: list[str]  # 文件内动画剪辑按 glTF 顺序对应的标准动作名


@dataclass
class AnimatedModel:
    files: list[AnimationFile]
    rig_type: str
    unsupported: list[str] = field(default_factory=list)  # 该服务商动作库里没有的标准动作
    task_ids: list[str] = field(default_factory=list)
    credits: float = 0
    input: str = "upload"  # 模型实际怎么交给服务商的："task_id" 或 "upload"


def _data_uri(path: Path, mime: str | None = None) -> str:
    mime = mime or mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


async def _poll(client: httpx.AsyncClient, url: str, headers: dict, read, interval: float = 4, attempts: int = 300):
    """`read(json)` returns (done, url_or_None, error_or_None)."""
    for _ in range(attempts):
        pause_before_poll()
        response = await client.get(url, headers=headers)
        if response.status_code >= 400:
            raise Model3DError(f"3D 状态查询失败 HTTP {response.status_code}",
                               error_code=http_error_code(response.status_code), uncertain=True)
        done, result, error = read(response.json())
        if error:
            raise Model3DError(error, error_code="REMOTE_TASK_FAILED")
        if done:
            return result
        await asyncio.sleep(interval)
    raise Model3DError("3D 生成超时", error_code="TIMEOUT", uncertain=True)


class Model3DProvider:
    id = "base"
    name = "base"
    modes = ("text", "image")
    supports_multiview = False

    def __init__(self, config: dict):
        self.config = config

    def configured(self) -> bool:
        return bool(self.config.get("api_key"))

    async def generate(self, *, prompt: str = "", image: Path | None = None) -> GeneratedModel:
        raise NotImplementedError

    generation_recipe = None

    def generation_receipt(self, *, prompt="", image=None, images=None):
        if self.generation_recipe is None:
            return None
        return Generation(self.id, self.base, self.config, self.generation_recipe, prompt=prompt, image=image, images=images)

    rig_types: tuple[str, ...] = ()  # 支持的骨架类型；为空表示不支持绑骨

    async def animate(self, source: RigSource, *, rig_type: str | None, motions: list[str],
                      height: float = 1.7) -> AnimatedModel:
        raise Model3DError(f"{self.name} 不支持自动绑骨与动画", error_code="UNSUPPORTED_OPERATION")


class Tripo(Model3DProvider):
    """Tripo OpenAPI v3（v2 已于 2026-11-01 下线）：每种能力一个端点，文件与上游任务统一走 `input` 字段。"""
    id = "tripo"
    name = "Tripo3D"
    base = "https://openapi.tripo3d.ai/v3"
    model = "tripo-v3.1"  # 固定模型版本，保证同一项目的产出一致
    generation_recipe = {"model": model, "version": 1}
    rig_types = RIG_TYPES
    # 人形用 v1.0 绑骨（90+ 人形预设只适用于它），其他骨架用 v2.5
    rig_models = {"biped": "v1.0-20240301"}
    rig_model_other = "v2.5-20260210"
    presets = {"idle": "preset:idle", "walk": "preset:walk", "run": "preset:run", "jump": "preset:jump",
               "fall": "preset:fall", "attack": "preset:slash", "shoot": "preset:shoot", "hurt": "preset:hurt"}
    other_presets = {"quadruped": "preset:quadruped:walk", "hexapod": "preset:hexapod:walk",
                     "octopod": "preset:octopod:walk", "serpentine": "preset:serpentine:march",
                     "aquatic": "preset:aquatic:march"}
    retarget_batch = 5

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.config['api_key']}"}

    async def _create(self, client: httpx.AsyncClient, endpoint: str, body: dict, *, generation=None, stage=None) -> dict:
        request = generation.begin(stage, endpoint) if generation else None
        response = await client.post(f"{self.base}/{endpoint}", headers=self._headers(), json=body)
        try:
            data = response.json()
        except ValueError:
            if generation:
                raise Model3DError("Tripo 提交结果无法解析，请核对服务方状态。", uncertain=True) from None
            data = {"code": response.status_code, "message": response.text[:300]}
        if response.status_code in {401, 403, 429} or response.status_code >= 500:
            if generation and response.status_code < 500:
                generation.rejected(request)
            detail = str(data.get("message", ""))[:300] if isinstance(data, dict) else ""
            if self.config.get("api_key"):
                detail = detail.replace(self.config["api_key"], "***")
            raise Model3DError(f"Tripo 请求失败 HTTP {response.status_code}：{detail}",
                               error_code=http_error_code(response.status_code),
                               uncertain=bool(generation and response.status_code >= 500))
        task_id = (data.get("data") or {}).get("task_id") if isinstance(data, dict) and isinstance(data.get("data"), dict) else None
        if isinstance(data, dict) and data.get("code") == 0 and isinstance(task_id, str) and task_id.strip():
            if generation:
                generation.accepted(request, task_id)
            else:
                record_task(self.id, task_id, endpoint)
        elif generation:
            if isinstance(data, dict) and type(data.get("code")) is int and data["code"] != 0:
                generation.rejected(request)
            else:
                raise Model3DError("Tripo 提交结果缺少有效任务回执，请核对服务方状态。", uncertain=True)
        return data

    async def _submit(self, client: httpx.AsyncClient, endpoint: str, body: dict) -> str:
        created = await self._create(client, endpoint, body)
        if created.get("code") != 0:
            raise Model3DError(f"Tripo 提交失败：{created.get('message', created)}")
        return created["data"]["task_id"]

    async def _upload(self, client: httpx.AsyncClient, path: Path, what: str) -> str:
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        upload = await client.post(f"{self.base}/files", headers=self._headers(),
                                   files={"file": (path.name, path.read_bytes(), mime)})
        token = (upload.json().get("data") or {}).get("file_token") if upload.status_code < 400 else None
        if not token:
            raise Model3DError(f"Tripo 上传{what}失败：{upload.text[:300]}")
        return token

    async def _wait(self, client: httpx.AsyncClient, task_id: str) -> dict:
        def read(data):
            task = data.get("data") or {}
            status = task.get("status")
            if status in {"failed", "banned", "expired", "cancelled", "unknown"}:
                return False, None, f"Tripo 任务失败：{status}"
            return status == "success", task, None

        return await _poll(client, f"{self.base}/tasks/{task_id}", self._headers(), read, interval=2)

    async def _download(self, client: httpx.AsyncClient, url) -> bytes:
        if isinstance(url, dict):
            url = url.get("url")
        if not url:
            raise Model3DError("Tripo 没有返回模型地址")
        # 模型地址 5 分钟后过期，任务成功后立即下载
        response = await client.get(url, timeout=300)
        response.raise_for_status()
        return response.content

    async def generate(self, *, prompt="", image=None):
        generation = self.generation_receipt(prompt=prompt, image=image)
        with guard(generation.records):
            async with httpx.AsyncClient(timeout=120) as client:
                task_id = generation.final_task
                if not task_id:
                    if image is not None:
                        token = await self._upload(client, image, "图片")
                        created = await self._create(client, "generation/image-to-model", {"input": token, "model": self.model},
                                                     generation=generation, stage="image")
                        if created.get("code") != 0:
                            # 仅在服务方明确拒绝创建后尝试兼容字段；未知提交结果不会进入此分支。
                            created = await self._create(client, "generation/image-to-model",
                                                         {"file_token": token, "model": self.model}, generation=generation, stage="image")
                    else:
                        created = await self._create(client, "generation/text-to-model",
                                                     {"prompt": prompt[:1000], "model": self.model}, generation=generation, stage="text")
                    if created.get("code") != 0:
                        raise Model3DError(f"Tripo 提交失败：{created.get('message', created)}")
                    task_id = created["data"]["task_id"]
                task = await self._wait(client, task_id)
                return GeneratedModel(await self._download(client, (task.get("output") or {}).get("model_url")), task_id)

    def preset(self, rig_type: str, motion: str) -> str | None:
        if rig_type == "biped":
            return self.presets.get(motion)
        return self.other_presets.get(rig_type) if motion == "walk" else None

    async def _rig_check(self, client: httpx.AsyncClient, model_input: str) -> tuple[str, dict]:
        check_id = await self._submit(client, "animations/rig-check", {"input": model_input})
        return check_id, (await self._wait(client, check_id)).get("output") or {}

    async def animate(self, source, *, rig_type, motions, height=1.7):
        """rig-check（免费）→ rig → retarget（每批最多 5 个预设动作）。"""
        result = AnimatedModel([], rig_type or "biped")
        async with httpx.AsyncClient(timeout=120) as client:
            model_input = source.task_id or await self._upload(client, source.glb, "模型")
            try:
                check_id, output = await self._rig_check(client, model_input)
            except Model3DError:
                if not source.task_id or source.glb is None:
                    raise
                # 任务 id 过期或不被接受；rig-check 免费，换成上传 glb 再查一次
                model_input = await self._upload(client, source.glb, "模型")
                check_id, output = await self._rig_check(client, model_input)
            result.input = "task_id" if model_input == source.task_id else "upload"
            if output.get("riggable") is False:
                raise Model3DError("Tripo 判定该模型无法自动绑骨（建议用 A-pose/T-pose 的全身模型）")
            result.rig_type = rig_type or output.get("rig_type") or "biped"
            if result.rig_type not in self.rig_types:
                raise Model3DError(f"Tripo 推荐的骨架类型 {result.rig_type} 暂无预设动作")
            chosen = [m for m in motions if self.preset(result.rig_type, m)]
            result.unsupported = [m for m in motions if m not in chosen]
            if not chosen:
                raise Model3DError(f"Tripo 的 {result.rig_type} 骨架没有这些动作的预设：{'、'.join(motions)}")
            rig_id = await self._submit(client, "animations/rig", {
                "input": model_input, "model": self.rig_models.get(result.rig_type, self.rig_model_other),
                "rig_type": result.rig_type, "spec": "tripo", "out_format": "glb"})
            rig = await self._wait(client, rig_id)
            result.task_ids += [check_id, rig_id]
            result.credits += float(rig.get("credits_consumed") or 0)
            for start in range(0, len(chosen), self.retarget_batch):
                batch = chosen[start:start + self.retarget_batch]
                presets = [self.preset(result.rig_type, m) for m in batch]
                body = {"input": rig_id, "out_format": "glb", "bake_animation": True}
                body.update({"animation": presets[0]} if len(presets) == 1 else {"animations": presets})
                task_id = await self._submit(client, "animations/retarget", body)
                task = await self._wait(client, task_id)
                result.task_ids.append(task_id)
                result.credits += float(task.get("credits_consumed") or 0)
                result.files += await self._retarget_files(client, task.get("output") or {}, batch, presets)
        return result

    async def _retarget_files(self, client, output: dict, motions: list[str], presets: list[str]) -> list[AnimationFile]:
        """文档没说清批量重定向返回一个多剪辑文件还是每个动作一个文件，两种都接受。"""
        urls = output.get("model_urls")
        if isinstance(urls, dict):
            by_preset = dict(zip(presets, motions))
            if set(urls) <= set(by_preset):
                return [AnimationFile(await self._download(client, url), [by_preset[key]]) for key, url in urls.items()]
            urls = list(urls.values())
        if isinstance(urls, list) and len(urls) == len(motions) > 1:
            return [AnimationFile(await self._download(client, url), [m]) for url, m in zip(urls, motions)]
        if isinstance(urls, list) and len(urls) == 1:
            return [AnimationFile(await self._download(client, urls[0]), motions)]
        if not urls and output.get("model_url"):
            return [AnimationFile(await self._download(client, output["model_url"]), motions)]
        raise Model3DError(f"Tripo 重定向结果无法识别：{str(output)[:300]}")


class Meshy(Model3DProvider):
    supports_multiview = True
    id = "meshy"
    name = "Meshy"
    base = "https://api.meshy.ai/openapi"
    generation_recipe = {"version": 1, "art_style": "realistic", "enable_pbr": True, "should_texture": True}
    rig_types = ("biped",)  # API 只支持带贴图的人形；四足仅网页版可用
    # 动作库 500+ 条，文档未给出稳定的 id 对照，运行时按名称搜索（候选词按优先级排列）
    search_terms = {"idle": ["idle"], "walk": ["walking", "walk"], "run": ["running", "run"], "jump": ["jump"],
                    "fall": ["falling", "fall"], "attack": ["attack", "slash", "punch"], "shoot": ["shoot"],
                    "hurt": ["hit reaction", "hit", "hurt"], "death": ["dying", "death", "die"]}
    max_actions = 10
    max_upload = 100 * 1024 * 1024  # model_url 的 data URI 上限（按 glb 原始大小）
    _action_cache: dict[str, int | None] = {}

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.config['api_key']}"}

    @staticmethod
    def _read(data):
        status = data.get("status")
        if status in {"FAILED", "CANCELED", "EXPIRED"}:
            return False, None, f"Meshy 任务失败：{(data.get('task_error') or {}).get('message', status)}"
        return status == "SUCCEEDED", data, None

    async def _submit(self, client: httpx.AsyncClient, path: str, body: dict, *, generation=None, stage=None) -> str:
        request = generation.begin(stage, path) if generation else None
        response = await client.post(f"{self.base}/{path}", headers=self._headers(), json=body)
        if response.status_code in {401, 403, 429} or response.status_code >= 500:
            if generation and response.status_code < 500:
                generation.rejected(request)
            raise Model3DError(f"Meshy 请求失败 HTTP {response.status_code}", error_code=http_error_code(response.status_code),
                               uncertain=bool(generation and response.status_code >= 500))
        try:
            created = response.json()
        except ValueError:
            created = {"message": response.text[:300]}
        if not isinstance(created, dict) or not isinstance(created.get("result"), str) or not created["result"].strip():
            if generation and 400 <= response.status_code < 500:
                generation.rejected(request)
            raise Model3DError("Meshy 提交失败或缺少有效任务回执，请核对服务方状态。",
                               uncertain=bool(generation and response.status_code < 400))
        if generation:
            generation.accepted(request, created["result"])
        else:
            record_task(self.id, created["result"], path)
        return created["result"]

    async def _wait(self, client: httpx.AsyncClient, path: str) -> dict:
        return await _poll(client, f"{self.base}/{path}", self._headers(), self._read)

    async def generate(self, *, prompt="", image=None, images=None):
        if images and (image is not None or not 2 <= len(images) <= 4):
            raise Model3DError("多视图需要 2–4 张图片，不能同时指定单图输入", error_code="INVALID_INPUT")
        generation = self.generation_receipt(prompt=prompt, image=image, images=images)
        with guard(generation.records):
            async with httpx.AsyncClient(timeout=120) as client:
                task_id = generation.final_task
                if images:
                    if not task_id:
                        task_id = await self._submit(client, "v1/multi-image-to-3d", {
                            "image_urls": [_data_uri(path) for path in images], "should_texture": True, "enable_pbr": True},
                            generation=generation, stage="multiview")
                    task = await self._wait(client, f"v1/multi-image-to-3d/{task_id}")
                elif image is not None:
                    if not task_id:
                        task_id = await self._submit(client, "v1/image-to-3d", {
                            "image_url": _data_uri(image), "should_texture": True, "enable_pbr": True},
                            generation=generation, stage="image")
                    task = await self._wait(client, f"v1/image-to-3d/{task_id}")
                else:
                    if not task_id:
                        preview = generation.task("preview") or await self._submit(client, "v2/text-to-3d",
                            {"mode": "preview", "prompt": prompt[:600], "art_style": "realistic"},
                            generation=generation, stage="preview")
                        await self._wait(client, f"v2/text-to-3d/{preview}")
                        task_id = await self._submit(client, "v2/text-to-3d",
                            {"mode": "refine", "preview_task_id": preview, "enable_pbr": True}, generation=generation, stage="refine")
                    task = await self._wait(client, f"v2/text-to-3d/{task_id}")
                url = (task.get("model_urls") or {}).get("glb")
                if not url:
                    raise Model3DError("Meshy 没有返回 glb 地址")
                response = await client.get(url, timeout=300)
                response.raise_for_status()
                return GeneratedModel(response.content, task_id)

    async def action_id(self, client: httpx.AsyncClient, motion: str) -> int | None:
        if motion in self._action_cache:
            return self._action_cache[motion]
        found = None
        for term in self.search_terms.get(motion, []):
            response = await client.get(f"{self.base}/v1/animations/library", headers=self._headers(),
                                        params={"search": term})
            if response.status_code >= 400:
                # 查询失败不能当成“动作库里没有”，否则会被缓存并静默跳过该动作
                raise Model3DError(f"Meshy 动作库查询失败（HTTP {response.status_code}）：{response.text[:200]}")
            data = response.json()
            items = data if isinstance(data, list) else next(
                (data[k] for k in ("result", "data", "items") if isinstance(data.get(k), list)), [])
            items = [i for i in items if isinstance(i, dict) and isinstance(i.get("action_id", i.get("id")), int)]
            norm = lambda text: " ".join(str(text).lower().replace("_", " ").split())
            exact = [i for i in items if norm(i.get("name", "")) == term]
            partial = [i for i in items if term in norm(i.get("name", ""))]
            if exact or partial:
                item = (exact or partial)[0]
                found = item.get("action_id", item.get("id"))
                break
        self._action_cache[motion] = found
        return found

    async def animate(self, source, *, rig_type, motions, height=1.7):
        """rigging（5 credits）→ animations（action_ids 一次最多 10 个，单文件多剪辑，3 credits/个）。"""
        if (rig_type or "biped") != "biped":
            raise Model3DError("Meshy 的绑骨接口只支持人形角色；其他骨架请用 Tripo")
        result = AnimatedModel([], "biped")
        async with httpx.AsyncClient(timeout=120) as client:
            ids = {m: await self.action_id(client, m) for m in motions}
            chosen = [m for m in motions if ids[m] is not None][:self.max_actions]
            result.unsupported = [m for m in motions if m not in chosen]
            if not chosen:
                raise Model3DError(f"Meshy 动作库里没找到这些动作：{'、'.join(motions)}")
            body, rig_id = {"height_meters": height}, None
            if source.task_id:
                try:
                    rig_id = await self._submit(client, "v1/rigging", {**body, "input_task_id": source.task_id})
                    result.input = "task_id"
                except Model3DError:
                    if source.glb is None:
                        raise
                    # 任务 id 过期或不被接受（提交被拒不计费），改为上传 glb
            if rig_id is None:
                if source.glb.stat().st_size > self.max_upload:
                    raise Model3DError("Meshy 绑骨只接受 100MB 以内的 glb，请先减面")
                rig_id = await self._submit(client, "v1/rigging", {
                    **body, "model_url": _data_uri(source.glb, "application/octet-stream")})
            rig = await self._wait(client, f"v1/rigging/{rig_id}")
            anim_id = await self._submit(client, "v1/animations",
                                         {"rig_task_id": rig_id, "action_ids": [ids[m] for m in chosen]})
            task = await self._wait(client, f"v1/animations/{anim_id}")
            url = (task.get("result") or {}).get("animation_glb_url") or task.get("animation_glb_url")
            if not url:
                raise Model3DError("Meshy 没有返回动画 glb 地址")
            result.files.append(AnimationFile((await client.get(url, timeout=300)).content, chosen))
            result.task_ids += [rig_id, anim_id]
            result.credits = sum(float(t.get("consumed_credits") or 0) for t in (rig, task))
        return result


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
                raise Model3DError("无法连接混元3D 服务", error_code="CONNECTION_FAILED") from None
            if response.status_code >= 400 or not response.content.startswith(b"glTF"):
                raise Model3DError(f"混元3D 生成失败 HTTP {response.status_code}",
                                   error_code=http_error_code(response.status_code) if response.status_code >= 400 else "ARTIFACT_INVALID")
            return GeneratedModel(response.content)


PROVIDERS: dict[str, type[Model3DProvider]] = {cls.id: cls for cls in (Tripo, Meshy, Hunyuan3DLocal)}


def create(provider_id: str, settings) -> Model3DProvider:
    if provider_id not in PROVIDERS:
        raise Model3DError(f"未知的 3D 生成后端：{provider_id}")
    return PROVIDERS[provider_id](settings.get(f"model3d.{provider_id}", {}))


def generation_provider(settings, requested: str | None = None) -> str | None:
    provider = requested or settings.get("model3d.default")
    if provider != "parametric":
        return provider
    # The local Hunyuan URL is prefilled. Require an explicit selection to use it.
    for candidate in ("tripo", "meshy"):
        if create(candidate, settings).configured():
            return candidate
    return None
