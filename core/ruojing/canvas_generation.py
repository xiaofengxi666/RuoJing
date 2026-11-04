"""Creation jobs survive page navigation, and retain outcomes separately from canvas edits."""
import asyncio
import copy
import json
import logging
import time
import uuid
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .canvas_api import ID, _check_revision, _read
from .canvas_media import GENERATION_TYPES, GenerationInput
from .llm import image_part
from .operations import OperationError
from .pricing import price_snapshot
from .providers import image as image_providers, model3d as model_providers, video
from .storage import _atomic_write, _write_json, now
from .usage import UsageLedger

router = APIRouter(prefix="/api/projects/{pid}/canvas/generations", tags=["canvas"])
log = logging.getLogger(__name__)
ACTIVE = {"queued", "running"}


class GenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    node_id: str = Field(pattern=ID)
    request_id: str = Field(pattern=ID)
    expected_revision: str | None = None


def generation_sources(doc: dict, node: dict) -> list[dict]:
    upstream_ids = {e["from"] for e in doc["edges"] if e["to"] == node["id"]}
    data = node["data"]
    ignore_images = bool(data.get("reference_asset_id")) or (node["type"] == "model3d" and data["mode"] == "text")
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
    if node["type"] == "image" and (images or pending_images):
        raise HTTPException(400, "当前图片节点支持文生图，请连接文本节点")
    if node["type"] == "model3d" and data["mode"] == "text":
        images = []
    elif data.get("reference_asset_id"):
        images = [data["reference_asset_id"]]
    images = list(dict.fromkeys(images))
    if node["type"] in {"video", "model3d"} and len(images) + len(pending_images) > 1:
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
    return {"data": data, "prompt": prompt, "images": images, "name": node["name"]}


class CanvasGenerationJobs:
    def __init__(self, services):
        self.svc = services
        self.running: dict[tuple[str, str], asyncio.Task] = {}
        self.video_lane = asyncio.Semaphore(2)
        self.reservations: dict[tuple[str, str], str] = {}
        self.epoch = uuid.uuid4().hex
        self._latest: dict[str, dict[str, dict]] = {}
        self._versions: dict[str, int] = {}

    def _folder(self, pid):
        self.svc.storage.get_project(pid)
        return self.svc.storage.project_dir(pid) / "canvas-generations"

    def _save(self, pid, job):
        self._load(pid)
        job["updated_at"] = now()
        folder = self._folder(pid)
        folder.mkdir(exist_ok=True)
        _write_json(folder / f"{job['id']}.json", job)
        self._index(pid, job)
        self._versions[pid] += 1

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
                job.update(status="interrupted", error="服务已重启，生成结果尚未确认。请检查资产库及服务商任务，再决定是否重新生成。")
                self._save(pid, job)
        return sorted(self._latest[pid].values(), key=self._order, reverse=True)

    def get(self, pid, job_id):
        self._load(pid)
        path = self._folder(pid) / f"{job_id}.json"
        if not path.is_file():
            return None
        job = json.loads(path.read_text("utf-8"))
        if job["status"] in ACTIVE and (pid, job["id"]) not in self.running:
            job.update(status="interrupted", error="服务已重启，生成结果尚未确认。请检查资产库及服务商任务，再决定是否重新生成。")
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
            try:
                backend = image_providers.create(provider or settings.get("image.default"), settings)
            except OperationError as e:
                raise HTTPException(400, str(e)) from None
            if not backend.configured():
                raise HTTPException(400, "请先在设置 → 图片生成配置所选服务")
        elif kind == "model3d":
            provider = provider or settings.get("model3d.default")
            if provider == "parametric":
                provider = next((key for key, cls in model_providers.PROVIDERS.items()
                                 if cls(settings.get(f"model3d.{key}", {})).configured()), "")
            if provider not in model_providers.PROVIDERS or not model_providers.create(provider, settings).configured():
                raise HTTPException(400, "请先在设置 → 3D 生成配置 Tripo、Meshy 或混元 3D")
            data["provider"] = provider
        elif kind == "video":
            if provider not in {"", "openai"}:
                raise HTTPException(400, "请选择兼容 Videos API 的视频服务")
            cfg = settings.get("video.openai", {})
            if not all(cfg.get(key) for key in ("base_url", "api_key", "model")):
                raise HTTPException(400, "请先在设置 → 视频生成填写服务地址、API Key 和模型名称")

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
            raise HTTPException(400, "请选择图片、文本、视频或 3D 生成节点")
        return self.start_snapshot(pid, doc, node, body.request_id)

    def start_snapshot(self, pid, doc, node, request_id, *, workflow_id=None):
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
            if job["node_id"] == node["id"] and job["status"] in ACTIVE:
                if workflow_id and job.get("workflow_id") != workflow_id:
                    raise HTTPException(409, "此节点已有正在运行的生成任务")
                return job
        if sum(key[0] == pid for key in self.running) >= 12:
            raise HTTPException(429, "同时生成的节点过多，请等待当前任务完成")
        snapshot = generation_input(self.svc.storage, pid, doc, node)
        # Keep the requested provider here: resolving a default must not make the
        # unchanged node appear stale. The provider adapters retain resolved metadata.
        inputs = GenerationInput(type=node["type"], prompt=snapshot["prompt"], images=snapshot["images"],
            provider=snapshot["data"]["provider"], size=snapshot["data"].get("size"),
            seconds=snapshot["data"].get("seconds"), mode=snapshot["data"].get("mode")).model_dump()
        self._check_provider(node["type"], snapshot["data"])
        previous_id = node["data"].get("job_id")
        previous = self.get(pid, previous_id) if previous_id else None
        ancestors = [previous_id]
        if previous and previous["node_id"] == node["id"]:
            ancestors += previous.get("previous_job_ids", [previous.get("previous_job_id")])
        job = dict(id=job_id, node_id=node["id"], type=node["type"], status="queued", created_at=now(), created_ns=time.time_ns(),
                   updated_at=now(), assets=[], text="", error="", input=inputs,
                   previous_job_id=previous_id, previous_job_ids=list(dict.fromkeys(ancestors))[-120:], workflow_id=workflow_id)
        self._save(pid, job)
        task = asyncio.create_task(self._execute(pid, job, snapshot), name=job_id)
        self.running[pid, job_id] = task
        task.add_done_callback(lambda _: self.running.pop((pid, job_id), None))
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
                job.update(status="cancelled", error="已停止排队，未提交生成请求。")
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
                result = await asyncio.wait_for(svc.model.chat([
                    {"role": "system", "content": "你是创意写作助手。按用户需求输出可直接使用的文本，不调用工具。"},
                    {"role": "user", "content": content if snapshot["images"] else snapshot["prompt"]},
                ], model=model), timeout=180)
            text = (result.content or "").strip()
            if not text:
                raise ValueError("文本服务未返回内容")
            if len(text) > 20000:
                raise ValueError("生成文本超过 20000 字，请在提示词中缩短篇幅后重试")
            call.update(status="completed", **{k: (result.usage or {}).get(k) for k in ("prompt_tokens", "completion_tokens")})
            return text
        finally:
            call["elapsed_ms"] = round((time.monotonic() - started) * 1000)
            UsageLedger(svc.storage).record(pid, "canvas_text", call)

    async def _execute(self, pid, job, snapshot):
        svc, kind, data = self.svc, job["type"], snapshot["data"]
        try:
            job["status"] = "running"
            self._save(pid, job)
            async with asyncio.timeout(2400):
                if kind == "text":
                    job["text"] = await self._text(pid, snapshot)
                elif kind == "image":
                    job["assets"] = await svc.generate_image(pid, snapshot["prompt"], size=data["size"],
                                                             provider=data["provider"] or None, name=snapshot["name"])
                elif kind == "model3d":
                    job["assets"] = [await svc.generate_model(pid, prompt=snapshot["prompt"],
                        provider=data["provider"] or None, name=snapshot["name"],
                        image_asset_id=snapshot["images"][0] if snapshot["images"] else None)]
                else:
                    image = svc.storage.asset_path(pid, svc.storage.get_asset(pid, snapshot["images"][0])) if snapshot["images"] else None
                    async with self.video_lane:
                        content, suffix, task_id = await video.generate(svc.settings.get("video.openai", {}),
                            snapshot["prompt"], size=data["size"], seconds=data["seconds"], image=image)
                    path = svc.storage.new_asset_path(pid, "video", suffix, snapshot["name"])
                    _atomic_write(path, content)
                    job["assets"] = [svc.storage.add_asset(pid, "video", path, name=snapshot["name"], source="video.openai",
                        prompt=snapshot["prompt"], meta={"provider_task_id": task_id, "seconds": data["seconds"], "size": data["size"]})]
            if kind != "text" and not job["assets"]:
                raise ValueError("生成服务未返回可用结果，请检查服务记录后重试。")
            # Store provenance with each candidate so selecting an older model or
            # reloading after a later failed attempt still uses that result's inputs.
            job["assets"] = [svc.storage.update_asset_meta(pid, asset["id"],
                {"canvas_generation_input": job["input"], "canvas_generation_job_id": job["id"]})
                for asset in job["assets"]]
            for asset in job["assets"]:
                svc.publish_asset(pid, asset)
            job["status"] = "completed"
        except asyncio.CancelledError:
            job.update(status="interrupted", error="生成等待已中断。服务商任务可能仍在运行，请检查后再重新生成。")
        except TimeoutError:
            job.update(status="interrupted", error="生成等待超时，请检查服务商任务状态后再重新生成。")
        except (OperationError, ValueError) as error:
            job.update(status="interrupted" if getattr(error, "uncertain", False) else "failed", error=str(error)[:1000])
        except Exception:
            log.exception("Canvas generation failed: %s", job["id"])
            job.update(status="failed", error="生成未完成，请检查服务配置和连接后重试。")
        finally:
            try:
                self._save(pid, job)
            except (KeyError, OSError):
                log.warning("Could not persist canvas generation %s", job["id"])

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
