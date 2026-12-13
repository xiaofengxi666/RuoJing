"""Durable remote submission receipts; payloads contain hashes, never credentials.

An attempted POST without a matching outcome is deliberately not reconnectable.
Only generation recipes listed here support recovery; animation stays manual.
"""
import hashlib
import json
import uuid
from contextlib import contextmanager
from contextvars import ContextVar

from ..operations import OperationError

_observer = ContextVar("provider_task_receipt", default=None)
STAGES = {
    ("dashscope", "text"): {"text": "image-synthesis"},
    ("comfyui", "text"): {"text": "prompt"},
    ("kling", "text"): {"text": "image-generation"},
    ("kling", "image"): {"image": "image-generation"},
    ("video.openai", "text"): {"text": "videos"},
    ("video.openai", "image"): {"image": "videos"},
    ("video.kling", "text"): {"text": "text-to-video"},
    ("video.kling", "image"): {"image": "image-to-video"},
    ("tripo", "text"): {"text": "generation/text-to-model"},
    ("tripo", "image"): {"image": "generation/image-to-model"},
    ("meshy", "text"): {"preview": "v2/text-to-3d", "refine": "v2/text-to-3d"},
    ("meshy", "image"): {"image": "v1/image-to-3d"},
    ("meshy", "multiview"): {"multiview": "v1/multi-image-to-3d"},
}
GENERATION_KINDS = {"dashscope": "image", "comfyui": "image", "kling": "image", "video.openai": "video", "video.kling": "video",
                    "tripo": "model3d", "meshy": "model3d"}
for _provider in ("video.vidu", "video.pixverse"):
    GENERATION_KINDS[_provider] = "video"
    for _mode in ("text", "image"):
        STAGES[_provider, _mode] = {_mode: "video/generations"}


def fingerprint(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def result_meta(generation, data, *, index=0, count=1, task_id=None):
    """Bind a locally committed result to its remote task, recipe and exact bytes."""
    return {"provider_task_id": task_id or generation.final_task, "provider_generation_fingerprint": generation.fingerprint,
            "provider_result_index": index, "provider_result_count": count,
            "provider_result_sha256": hashlib.sha256(data).hexdigest()}


def reconnectable(records, *, kind=None):
    """Validate a complete receipt epoch, including each stage's POST outcome."""
    if not records:
        return False
    first = records[0]
    if kind is not None and GENERATION_KINDS.get(first.get("provider")) != kind:
        return False
    identity = tuple(first.get(k) for k in ("version", "provider", "mode", "fingerprint"))
    stages = STAGES.get((first.get("provider"), first.get("mode")))
    if identity[0] != 1 or not isinstance(identity[3], str) or len(identity[3]) != 64 or not stages:
        return False
    requests, outcomes, tasks = {}, set(), {}
    for item in records:
        if tuple(item.get(k) for k in ("version", "provider", "mode", "fingerprint")) != identity:
            return False
        stage, rid = item.get("stage"), item.get("request_id")
        if stage not in stages or item.get("operation") != stages[stage] or not isinstance(rid, str) or not rid:
            return False
        kind = item.get("event")
        if kind == "provider.request":
            if rid in requests or stage in tasks or (stage == "refine" and "preview" not in tasks):
                return False
            requests[rid] = stage
        elif kind in {"provider.task", "provider.rejected"}:
            if requests.get(rid) != stage or rid in outcomes:
                return False
            outcomes.add(rid)
            if kind == "provider.task":
                if not isinstance(item.get("task_id"), str) or not item["task_id"].strip() or stage in tasks:
                    return False
                tasks[stage] = item["task_id"]
        else:
            return False
    return bool(tasks) and set(requests) == outcomes and set(requests.values()) <= set(tasks)


def _blocked(message):
    return OperationError(message, error_code="REMOTE_RECOVERY_MISMATCH", uncertain=True)


@contextmanager
def observe(callback, *, history=(), reconnect=False, pending_pause=None):
    token = _observer.set({"callback": callback, "records": list(history), "reconnect": reconnect,
                           "pending_pause": pending_pause})
    try:
        yield
    finally:
        _observer.reset(token)


def pause_before_poll():
    scope = _observer.get()
    if scope and (pending := scope["pending_pause"]) and (pause := pending()) and reconnectable(scope["records"]):
        raise pause


@contextmanager
def tracking():
    """Share receipts across service/adapter layers, retaining any durable observer."""
    if _observer.get() is not None:
        yield
    else:
        # Direct calls still need consistent uncertainty if a local save fails.
        # This transient scope does not make a direct REST call restartable.
        with observe(lambda _: None):
            yield


def record(provider, task_id, operation):
    scope = _observer.get()
    if scope:
        scope["callback"]({"provider": str(provider), "task_id": str(task_id), "operation": str(operation)})


def recovery_provider(requested, *, kind=None):
    scope = _observer.get()
    if not scope or not scope["reconnect"]:
        return requested
    if not reconnectable(scope["records"], kind=kind):
        raise _blocked("远程提交回执不完整，不能自动重提；请核对服务方任务状态。")
    original = scope["records"][0]["provider"]
    if requested and requested != original:
        raise _blocked("恢复调用的服务商与原任务不一致，已停止恢复。")
    return original


@contextmanager
def guard(records=None):
    """A failed download/local save must not turn an accepted POST into a fresh retry."""
    scope = _observer.get()
    records = records if records is not None else (scope["records"] if scope else [])
    try:
        yield
    except Exception as error:
        rejected = {r.get("request_id") for r in records if r.get("event") == "provider.rejected"}
        outstanding = any(r.get("event") == "provider.request" and r.get("request_id") not in rejected for r in records)
        if outstanding and getattr(error, "error_code", None) != "REMOTE_TASK_FAILED":
            error.uncertain = True
            error.operation_uncertain = True
        raise


class Generation:
    def __init__(self, provider, base, config, recipe, *, prompt, image, images=None, reference_url=None):
        self.provider = provider
        self.recipe = recipe
        self.mode = "multiview" if images else "image" if image is not None or reference_url else "text"
        inputs = {"provider": provider, "base": base, "config": config, "recipe": recipe,
            "mode": self.mode, "prompt": prompt,
            "image": hashlib.sha256(image.read_bytes()).hexdigest() if image is not None else None,
            "image_suffix": image.suffix.lower() if image is not None else None}
        if images:
            inputs["images"] = [{"sha256": hashlib.sha256(path.read_bytes()).hexdigest(), "suffix": path.suffix.lower()}
                                for path in images]
        if reference_url:
            inputs["reference_url"] = reference_url
        self.fingerprint = fingerprint(inputs)
        self.scope = _observer.get()
        self.records = self.scope["records"] if self.scope else []
        self.recovering = bool(self.scope and self.scope["reconnect"])
        if self.recovering and (not reconnectable(self.records) or self.records[0]["fingerprint"] != self.fingerprint):
            raise _blocked("生成输入或服务商配置与原任务不一致，已停止恢复；请恢复原配置后再接回任务。")

    def task(self, stage):
        return next((r["task_id"] for r in self.records if r.get("event") == "provider.task"
                     and r.get("stage") == stage), None)

    @property
    def final_task(self):
        return self.task("refine" if self.provider == "meshy" and self.mode == "text" else self.mode)

    def _emit(self, event, data):
        record = {**data, "event": event}
        if self.scope:
            self.scope["callback"](record)  # Commit before advancing the in-memory receipt state.
        self.records.append(record)

    def begin(self, stage, operation):
        request = {"version": 1, "provider": self.provider, "mode": self.mode, "fingerprint": self.fingerprint,
                   "stage": stage, "operation": operation, "request_id": uuid.uuid4().hex}
        self._emit("provider.request", request)
        return request

    def accepted(self, request, task_id):
        self._emit("provider.task", {**request, "task_id": task_id})

    def rejected(self, request):
        self._emit("provider.rejected", request)
