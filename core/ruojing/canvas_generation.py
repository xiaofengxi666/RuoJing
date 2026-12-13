"""Creation jobs survive page navigation, and retain outcomes separately from canvas edits."""
import asyncio
import copy
import json
import logging
import re
import time
import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .canvas_api import ID, _check_revision, _read
from .canvas_media import GENERATION_TYPES, GenerationInput
from .cloud_model.media import public_image_url
from .llm import cache_creation_tokens, cached_tokens, image_part, tracked_chat
from .generation_results import committed_results
from .operations import OperationError
from .pricing import price_snapshot
from .providers import game_audio, image as image_providers, model3d as model_providers, tts, video, task_receipts
from .storage import _atomic_write, _write_json, now
from .usage import UsageLedger

router = APIRouter(prefix="/api/projects/{pid}/canvas/generations", tags=["canvas"])
log = logging.getLogger(__name__)
ACTIVE = {"queued", "running"}
PROJECT_RUNNING_LIMIT = 12


class GenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(pattern=ID)
    request_id: str = Field(pattern=ID)
    expected_revision: str | None = None
    acknowledge_job_id: str | None = Field(default=None, pattern=ID)


class IncompleteText(ValueError):
    def __init__(self, text, finish_reason):
        super().__init__("文本达到模型输出上限，已保留未完成片段；请缩短要求或调整输出额度后重新生成。下游不会使用此片段。")
        self.text, self.finish_reason = text, finish_reason


def generation_sources(doc: dict, node: dict) -> list[dict]:
    upstream_ids = {e["from"] for e in doc["edges"] if e["to"] == node["id"]}
    data = node["data"]
    ignore_images = bool(data.get("reference_asset_id") or data.get("reference_url")) or (node["type"] == "model3d" and data["mode"] == "text")
    return [source for source in doc["nodes"] if source["id"] in upstream_ids
            and not (ignore_images and source["type"] == "image")]


def generation_input(storage, pid: str, doc: dict, node: dict, *, pending: set[str] | None = None) -> dict:
    """Snapshot only explicit, immediate inputs. Never treat missing outputs as generated results."""
    data = copy.deepcopy(node["data"])
    upstream = generation_sources(doc, node)
    texts, images = [], []
    pending_texts, pending_images = [], []
    pending = pending or set()
    for source in upstream:
        value = source["data"]
        if source["type"] == "text":
            if source["id"] in pending:
                pending_texts.append(source["id"])
                continue
            if not value.get("output_text", "").strip():
                raise HTTPException(400, f"请先生成上游文本「{source['name']}」")
            texts.append(value["output_text"])
        elif source["type"] == "image":
            if source["id"] in pending:
                pending_images.append(source["id"])
                continue
            if not value.get("asset_id"):
                raise HTTPException(400, f"请先生成或上传上游图片「{source['name']}」")
            images.append(value["asset_id"])
        else:
            raise HTTPException(400, "生成节点仅接收文本和图片输出")
    if node["type"] == "audio" and (images or pending_images):
        raise HTTPException(400, "音频生成接收文本节点的输出")
    if node["type"] == "model3d" and data["mode"] == "text":
        images = []
    elif data.get("reference_asset_id"):
        images = [data["reference_asset_id"]]
    images = list(dict.fromkeys(images))
    if node["type"] in {"image", "video", "model3d"} and len(images) + len(pending_images) > 1:
        raise HTTPException(400, "当前服务每次使用一张参考图，请在节点中明确选择")
    for asset_id in images:
        try:
            asset = storage.get_asset(pid, asset_id)
            if asset["kind"] != "image" or not storage.asset_path(pid, asset).is_file():
                raise KeyError(asset_id)
        except (KeyError, FileNotFoundError):
            raise HTTPException(400, "参考图已不存在，请重新选择项目中的图片") from None
    if node["type"] == "model3d" and data["mode"] == "image" and not (images or pending_images):
        raise HTTPException(400, "请上传 / 选择参考图，连接图片节点，或切换为文生 3D")
    prompt = "\n\n".join([*texts, data["prompt"].strip()]).strip()
    if not prompt and not pending_texts and not (node["type"] == "model3d" and (images or pending_images)):
        raise HTTPException(400, "请填写提示词，或连接已经生成结果的文本节点")
    if len(prompt) > 20000:
        raise HTTPException(400, "上游文本与提示词合计超过 20000 字，请精简后生成")
    if node["type"] == "audio":
        if data["audio_kind"] == "speech":
            if len(prompt) > 10000:
                raise HTTPException(400, "配音文本合计最多 10000 字")
        elif len(prompt) > 800 or (len(prompt) < 3 and not pending_texts):
            raise HTTPException(400, "音效和音乐的提示词合计需为 3–800 字")
    return {"data": data, "prompt": prompt, "images": images, "name": node["name"]}


class CanvasGenerationJobs:
    def __init__(self, services):
        self.svc = services
        self.running: dict[tuple[str, str], asyncio.Task] = {}
        self._active_lanes: dict[tuple[str, str], tuple[str, ...]] = {}
        self.reservations: dict[tuple[str, str], str] = {}
        self._workflow_wakeups: dict[str, asyncio.Event] = {}
        self.epoch = uuid.uuid4().hex
        self._latest: dict[str, dict[str, dict]] = {}
        self._versions: dict[str, int] = {}

    def _folder(self, pid):
        self.svc.storage.get_project(pid)
        return self.svc.storage.project_dir(pid) / "canvas-generations"

    def _save(self, pid, job):
        self._load(pid)
        job["updated_at"] = now()
        job["version"] = job.get("version", 0) + 1
        job["resumable"] = self._resumable(job)
        folder = self._folder(pid)
        folder.mkdir(exist_ok=True)
        _write_json(folder / f"{job['id']}.json", job)
        self._index(pid, job)
        self._versions[pid] += 1

    @staticmethod
    def _resumable(job):
        return (job["status"] == "interrupted" and bool(job.get("input"))
                and task_receipts.reconnectable(job.get("provider_records", []), kind=job["type"]))

    def _index(self, pid, job):
        current = self._latest[pid].get(job["node_id"])
        if not current or current["id"] == job["id"] or self._order(job) >= self._order(current):
            # Readers must not observe a running coroutine's unpersisted changes.
            self._latest[pid][job["node_id"]] = copy.deepcopy(job)

    @staticmethod
    def _order(job):
        return job["created_at"], job.get("created_ns", 0), job["id"]

    def _load(self, pid):
        if pid in self._latest:
            return
        folder = self._folder(pid)
        self._latest[pid], self._versions[pid] = {}, 0
        for path in folder.glob("gen_*.json"):
            try:
                job = json.loads(path.read_text("utf-8"))
                self._index(pid, job)
            except (OSError, ValueError):
                continue

    def list(self, pid):
        # The manager owns these records. Scan history once, then update the
        # per-node index on writes instead of reading every old attempt per poll.
        self._load(pid)
        for job in list(self._latest[pid].values()):
            if job["status"] in ACTIVE and (pid, job["id"]) not in self.running:
                job = copy.deepcopy(job)
                job.update(status="interrupted", finished_at=None,
                           error="服务已重启，生成结果尚未确认。请检查资产库及服务商任务，再决定是否重新生成。")
                self._save(pid, job)
        return sorted(self._latest[pid].values(), key=self._order, reverse=True)

    def get(self, pid, job_id):
        self._load(pid)
        path = self._folder(pid) / f"{job_id}.json"
        if not path.is_file():
            return None
        job = json.loads(path.read_text("utf-8"))
        if job["status"] in ACTIVE and (pid, job["id"]) not in self.running:
            job.update(status="interrupted", finished_at=None,
                       error="服务已重启，生成结果尚未确认。请检查资产库及服务商任务，再决定是否重新生成。")
            self._save(pid, job)
        return job

    def version(self, pid):
        self.list(pid)
        return self._versions[pid]

    def _check_provider(self, kind, data):
        provider = data["provider"]
        settings = self.svc.settings
        if kind == "text":
            cfg = settings.section("llm")
            if not cfg.get("base_url") or not (provider or cfg.get("model")):
                raise HTTPException(400, "请先在设置 → 大语言模型配置文本服务")
            if not cfg.get("api_key") and urlsplit(cfg["base_url"]).hostname not in {"localhost", "127.0.0.1", "::1"}:
                raise HTTPException(400, "请先在设置 → 大语言模型填写 API Key")
        elif kind == "image":
            provider = provider or settings.get("image.default")
            try:
                backend = image_providers.create(provider, settings)
            except OperationError as e:
                raise HTTPException(400, str(e)) from None
            if not backend.configured():
                raise HTTPException(400, "请先在设置 → 图片生成配置所选服务")
            data["provider"] = provider
            if data.get("reference_asset_id") and not backend.supports_reference:
                raise HTTPException(400, "所选图片服务不支持参考图编辑")
        elif kind == "model3d":
            provider = provider or settings.get("model3d.default")
            if provider == "parametric":
                provider = next((key for key, cls in model_providers.PROVIDERS.items()
                                 if cls(settings.get(f"model3d.{key}", {})).configured()), "")
            if provider not in model_providers.PROVIDERS or not model_providers.create(provider, settings).configured():
                raise HTTPException(400, "请先在设置 → 3D 生成配置 Tripo、Meshy 或混元 3D")
            data["provider"] = provider
        elif kind == "audio":
            if data["audio_kind"] == "speech":
                provider = provider or settings.get("tts.default")
                if provider not in tts.NAMES or not tts.configured(provider, settings.get(f"tts.{provider}", {})):
                    raise HTTPException(400, "请先在设置中配置语音合成服务")
                data["provider"] = provider
            else:
                config = settings.get(f"game_audio.{data['audio_kind']}", {})
                if not game_audio.configured(config):
                    raise HTTPException(400, "请先在设置中配置对应的游戏音效或音乐服务")
                data["provider"] = config.get("provider", "custom")
        elif kind == "video":
            provider = provider or settings.get("video.default")
            if provider not in video.NAMES:
                raise HTTPException(400, "未知的视频生成服务")
            if data.get("reference_url") and (provider != "pixverse" or data.get("reference_asset_id")
                                               or not public_image_url(data["reference_url"])):
                raise HTTPException(400, "PixVerse 首帧请填写公网 HTTPS 图片链接")
            if not video.configured(settings.get(f"video.{provider}", {})):
                raise HTTPException(400, "请先在设置 → 视频生成填写服务地址、API Key 和模型名称")
            data["provider"] = provider

    def start(self, pid, body):
        job_id = "gen_" + body.request_id
        job = self.get(pid, job_id)
        if job:
            if job["node_id"] != body.node_id:
                raise HTTPException(409, "请求编号已用于另一个节点")
            return job
        doc, revision = _read(self.svc.storage, pid)
        _check_revision(revision, body)
        node = next((n for n in (doc or {}).get("nodes", []) if n["id"] == body.node_id), None)
        if not node or node["type"] not in GENERATION_TYPES:
            raise HTTPException(400, "请选择媒体生成节点")
        return self.start_snapshot(pid, doc, node, body.request_id, acknowledge_job_id=body.acknowledge_job_id)

    def start_snapshot(self, pid, doc, node, request_id, *, workflow_id=None, workflow_attempt=None,
                       acknowledge_job_id=None, provider=None):
        job_id = "gen_" + request_id
        existing = self.get(pid, job_id)
        if existing:
            if existing["node_id"] != node["id"] or existing.get("workflow_id") != workflow_id:
                raise HTTPException(409, "请求编号已用于另一个生成任务")
            return existing
        owner = self.reservations.get((pid, node["id"]))
        if owner and owner != workflow_id:
            raise HTTPException(409, "此节点正在批量生成工作流中，请等待完成或停止工作流")
        for job in self.list(pid):
            if job["node_id"] != node["id"]:
                continue
            if job["status"] == "interrupted" and job["id"] != acknowledge_job_id:
                raise HTTPException(409, "上次生成结果未确认，请先接回原任务；确需重新生成时须核对并确认可能重复计费。")
            if job["status"] in ACTIVE:
                if workflow_id and job.get("workflow_id") != workflow_id:
                    raise HTTPException(409, "此节点已有正在运行的生成任务")
                return job
        if self.available_slots(pid) <= 0:
            raise HTTPException(429, "同时生成的节点过多，请等待当前任务完成")
        snapshot = generation_input(self.svc.storage, pid, doc, node)
        # Keep the requested provider here: resolving a default must not make the
        # unchanged node appear stale. The provider adapters retain resolved metadata.
        inputs = GenerationInput(type=node["type"], prompt=snapshot["prompt"], images=snapshot["images"],
            provider=snapshot["data"]["provider"], size=snapshot["data"].get("size"),
            seconds=None if snapshot["data"].get("audio_kind") == "speech" else snapshot["data"].get("seconds"),
            audio_kind=snapshot["data"].get("audio_kind"), mode=snapshot["data"].get("mode")).model_dump()
        if node["type"] != "audio":
            inputs.pop("audio_kind")
        if url := snapshot["data"].get("reference_url"):
            inputs["reference_url"] = url
        else:
            inputs.pop("reference_url")
        if provider:
            snapshot["data"]["provider"] = provider
        self._check_provider(node["type"], snapshot["data"])
        previous_id = node["data"].get("job_id")
        previous = self.get(pid, previous_id) if previous_id else None
        ancestors = [previous_id]
        if previous and previous["node_id"] == node["id"]:
            ancestors += previous.get("previous_job_ids", [previous.get("previous_job_id")])
        job = dict(id=job_id, node_id=node["id"], type=node["type"], status="queued", created_at=now(), created_ns=time.time_ns(),
                   updated_at=now(), assets=[], text="", error="", input=inputs, name=snapshot["name"],
                   previous_job_id=previous_id, previous_job_ids=list(dict.fromkeys(ancestors))[-120:],
                   workflow_id=workflow_id, workflow_attempt=workflow_attempt, finished_at=None)
        self._save(pid, job)
        self._launch(pid, job, snapshot)
        return copy.deepcopy(job)

    def _launch(self, pid, job, snapshot, *, reconnect=False):
        key = pid, job["id"]
        task = asyncio.create_task(self._execute(pid, job, snapshot, reconnect=reconnect), name=job["id"])
        self.running[key] = task
        provider = job["provider_records"][0]["provider"] if reconnect else snapshot["data"]["provider"]
        self._active_lanes[key] = self._job_lanes(job["type"], provider)

        def finished(_):
            if self.running.get(key) is task:
                del self.running[key]
                self._active_lanes.pop(key, None)
                self.wake_workflows()

        task.add_done_callback(finished)

    def available_slots(self, pid):
        return PROJECT_RUNNING_LIMIT - sum(project == pid for project, _ in self.running)

    @staticmethod
    def _job_lanes(kind, provider):
        if kind in {"image", "model3d"} and provider:
            return (kind, f"{kind}_{provider}")
        if kind == "audio":
            return ("tts",)
        return ("llm" if kind == "text" else kind,)

    def provider_available(self, kind, provider):
        # Reserve both limits at dispatch so a busy service cannot occupy DAG slots
        # while an independent node for another service is ready.
        for lane in self._job_lanes(kind, provider):
            limit = self.svc.settings.get(f"concurrency.{lane}", 0)
            if limit and sum(lane in active for active in self._active_lanes.values()) >= limit:
                return False
        return True

    async def wait_for_workflow_update(self, pid):
        await self._workflow_wakeups.setdefault(pid, asyncio.Event()).wait()

    def wake_workflows(self, pid=None):
        for project in list(self._workflow_wakeups) if pid is None else [pid]:
            event = self._workflow_wakeups.pop(project, None)
            if event is not None:
                event.set()

    def resume(self, pid, job_id, *, workflow_id=None, workflow_attempt=None):
        job = self.get(pid, job_id)
        if not job:
            raise HTTPException(404, "生成任务不存在")
        if job.get("workflow_id") != workflow_id:
            raise HTTPException(409, "请从所属批量工作流继续此任务")
        if job["status"] in ACTIVE or job["status"] == "completed":
            return job
        if not self._resumable(job):
            raise HTTPException(409, "此任务没有可接回的完整回执，请核对服务商任务后再决定是否重新生成")
        self.list(pid)
        if self._latest[pid][job["node_id"]]["id"] != job_id:
            raise HTTPException(409, "此节点已有更新的生成记录，请处理最新任务")
        owner = self.reservations.get((pid, job["node_id"]))
        if owner and owner != workflow_id:
            raise HTTPException(409, "此节点已被另一个工作流占用")
        if self.available_slots(pid) <= 0:
            raise HTTPException(429, "同时生成的节点过多，请等待当前任务完成")
        inputs = GenerationInput.model_validate(job["input"]).model_dump()
        snapshot = dict(data=inputs, prompt=inputs["prompt"], images=inputs["images"], name=job.get("name", job["node_id"]))
        job.update(status="queued", error="", error_code=None, workflow_attempt=workflow_attempt, finished_at=None)
        self._save(pid, job)
        self._launch(pid, job, snapshot, reconnect=True)
        return copy.deepcopy(job)

    async def wait(self, pid, job_id):
        task = self.running.get((pid, job_id))
        if task:
            cancellations = asyncio.current_task().cancelling()
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                if not task.cancelled() or asyncio.current_task().cancelling() > cancellations:
                    raise
        return self.get(pid, job_id)

    def cancel(self, pid, job_id):
        job = self.get(pid, job_id)
        if not job:
            raise HTTPException(404, "生成任务不存在")
        task = self.running.get((pid, job_id))
        if task and job["status"] in ACTIVE:
            task.cancel()
            if job["status"] == "queued":
                if job.get("provider_records"):
                    job.update(status="interrupted", error="已停止接回等待，原服务商任务的结果仍待确认。")
                else:
                    job.update(status="cancelled", error="已停止排队，未提交生成请求。")
                job["finished_at"] = now()
                self._save(pid, job)
        return job

    async def _text(self, pid, snapshot):
        svc, data = self.svc, snapshot["data"]
        model = data["provider"] or svc.model_name("designer", purpose="canvas") or svc.settings.get("llm.model")
        if snapshot["images"] and not data["provider"]:
            model = svc.settings.get("llm.vision_model") or model
        content = [{"type": "text", "text": snapshot["prompt"]}]
        content += [image_part(svc.storage.asset_path(pid, svc.storage.get_asset(pid, aid))) for aid in snapshot["images"]]
        call = dict(model=model, status="failed", prompt_tokens=None, completion_tokens=None,
                    pricing=price_snapshot(svc.settings.section("llm"), model))
        started = time.monotonic()
        try:
            async with svc.lanes.use("llm"):
                result = await asyncio.wait_for(tracked_chat(call, svc.model, [
                    {"role": "system", "content": "你是创意写作助手。按用户需求输出可直接使用的文本，不调用工具。"},
                    {"role": "user", "content": content if snapshot["images"] else snapshot["prompt"]},
                ], model=model), timeout=180)
            text = (result.content or "").strip()
            call.update(finish_reason=result.finish_reason,
                        **{k: (result.usage or {}).get(k) for k in ("prompt_tokens", "completion_tokens")})
            for key, value in (("cached_tokens", cached_tokens(result.usage)), ("cache_creation_tokens", cache_creation_tokens(result.usage))):
                if value is not None:
                    call[key] = value
            if result.finish_reason == "length":
                call["status"] = "incomplete"
                raise IncompleteText(text, result.finish_reason)
            if not text:
                raise ValueError("文本服务未返回内容")
            if len(text) > 20000:
                raise ValueError("生成文本超过 20000 字，请在提示词中缩短篇幅后重试")
            call["status"] = "completed"
            return text
        finally:
            call["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            UsageLedger(svc.storage).record(pid, "canvas_text", call)

    async def _execute(self, pid, job, snapshot, *, reconnect=False):
        def receipt(record):
            job.setdefault("provider_records", []).append(copy.deepcopy(record))
            self._save(pid, job)

        try:
            with task_receipts.observe(receipt, history=job.get("provider_records", []), reconnect=reconnect), task_receipts.guard():
                job["status"] = "running"
                self._save(pid, job)
                async with asyncio.timeout(2400):
                    await self._produce(pid, job, snapshot)
                job["status"] = "completed"
        except IncompleteText as error:
            job.update(status="incomplete", text=error.text, finish_reason=error.finish_reason,
                       error=str(error), error_code="MODEL_OUTPUT_TRUNCATED")
        except asyncio.CancelledError:
            job.update(status="interrupted", error="生成等待已中断。服务商任务可能仍在运行，请检查后再重新生成。")
        except TimeoutError:
            job.update(status="interrupted", error="生成等待超时，请检查服务商任务状态后再重新生成。")
        except Exception as error:
            uncertain = bool(getattr(error, "uncertain", False) or getattr(error, "operation_uncertain", False))
            message = str(error)[:1000]
            if not isinstance(error, (OperationError, ValueError)):
                log.exception("Canvas generation failed: %s", job["id"])
                message = ("生成结果尚未确认，请核对服务商任务；有完整回执时可接回原任务。" if uncertain
                           else "生成未完成，请检查服务配置和连接后重试。")
            job.update(status="interrupted" if uncertain else "failed", error=message,
                       error_code=getattr(error, "error_code", None))
        finally:
            try:
                job["finished_at"] = now()
                self._save(pid, job)
            except (KeyError, OSError):
                log.warning("Could not persist canvas generation %s", job["id"])

    async def _produce(self, pid, job, snapshot):
        svc, kind, data = self.svc, job["type"], snapshot["data"]
        if kind == "text":
            job["text"] = await self._text(pid, snapshot)
        elif kind == "image":
            job["assets"] = await svc.generate_image(pid, snapshot["prompt"], size=data["size"],
                provider=data["provider"] or None, name=snapshot["name"],
                **({"reference_asset_id": snapshot["images"][0]} if snapshot["images"] else {}))
        elif kind == "audio":
            if data["audio_kind"] == "speech":
                asset = await svc.generate_speech(pid, tts.SpeechInput(text=snapshot["prompt"], provider=data["provider"]))
            else:
                asset = await svc.generate_game_audio(pid, game_audio.GameAudioInput(
                    kind=data["audio_kind"], prompt=snapshot["prompt"], seconds=data["seconds"], name=snapshot["name"]))
            job["assets"] = [asset]
        elif kind == "model3d":
            job["assets"] = [await svc.generate_model(pid, prompt=snapshot["prompt"],
                provider=data["provider"] or None, name=snapshot["name"],
                image_asset_id=snapshot["images"][0] if snapshot["images"] else None)]
        else:
            image = svc.storage.asset_path(pid, svc.storage.get_asset(pid, snapshot["images"][0])) if snapshot["images"] else None
            source = task_receipts.recovery_provider(f"video.{data['provider']}" if data["provider"] else None, kind="video")
            provider = source.removeprefix("video.")
            config = svc.settings.get(source, {})
            reference = {"reference_url": data["reference_url"]} if data.get("reference_url") else {}
            receipt = video.generation_receipt(config, snapshot["prompt"], size=data["size"], seconds=data["seconds"],
                                              image=image, provider=provider, **reference)
            job["assets"] = committed_results(svc.storage, pid, "video", source, receipt)
            if not job["assets"]:
                async with svc.lanes.use("video"):
                    content, suffix, task_id = await video.generate(config,
                        snapshot["prompt"], size=data["size"], seconds=data["seconds"], image=image, provider=provider, **reference)
                path = svc.storage.new_asset_path(pid, "video", suffix, snapshot["name"])
                _atomic_write(path, content)
                job["assets"] = [svc.storage.add_asset(pid, "video", path, name=snapshot["name"], source=source,
                    prompt=snapshot["prompt"], meta={**task_receipts.result_meta(receipt, content, task_id=task_id),
                                                   "seconds": data["seconds"], "size": data["size"]})]
        if kind != "text" and not job["assets"]:
            raise ValueError("生成服务未返回可用结果，请检查服务记录后重试。")
        # Store provenance with each candidate so selecting an older model or
        # reloading after a later failed attempt still uses that result's inputs.
        job["assets"] = [svc.storage.update_asset_meta(pid, asset["id"],
            {"canvas_generation_input": job["input"], "canvas_generation_job_id": job["id"]})
            for asset in job["assets"]]
        for asset in job["assets"]:
            svc.publish_asset(pid, asset)

    async def close(self):
        tasks = list(self.running.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def cancel_project(self, pid):
        tasks = [task for (project_id, _), task in self.running.items() if project_id == pid]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._latest.pop(pid, None)
        self._versions.pop(pid, None)
        self.wake_workflows(pid)


def _jobs(request, pid):
    try:
        request.app.state.services.storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return request.app.state.canvas_generations


@router.get("")
async def list_generations(request: Request, pid: str):
    return _jobs(request, pid).list(pid)


@router.get("/state")
async def generation_state(request: Request, pid: str, since: str | None = None):
    jobs = _jobs(request, pid)
    workflows = request.app.state.canvas_workflows
    workflow_version = workflows.version(pid)
    revision = f"{jobs.epoch}:{jobs.version(pid)}:{workflow_version}"
    active = any(project_id == pid for project_id, _ in jobs.running) or workflows.active(pid)
    if since == revision:
        return {"revision": revision, "changed": False, "active": active}
    return {"revision": revision, "changed": True, "active": active,
            "jobs": jobs.list(pid), "workflows": workflows.list(pid)}


@router.post("", status_code=202)
async def start_generation(request: Request, pid: str, body: GenerateIn):
    return _jobs(request, pid).start(pid, body)


@router.get("/{job_id}")
async def get_generation(request: Request, pid: str, job_id: str):
    if not re.fullmatch(r"gen_[A-Za-z0-9_-]{1,48}", job_id):
        raise HTTPException(422, "生成任务编号无效")
    job = _jobs(request, pid).get(pid, job_id)
    if job is None:
        raise HTTPException(404, "生成任务不存在")
    return job


@router.post("/{job_id}/resume", status_code=202)
async def resume_generation(request: Request, pid: str, job_id: str):
    if not re.fullmatch(ID, job_id):
        raise HTTPException(400, "生成任务编号无效")
    return _jobs(request, pid).resume(pid, job_id)
