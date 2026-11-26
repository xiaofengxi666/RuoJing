"""Model calls shared by the canvas and the effect picker."""
import asyncio
import time

from .llm import LLMError, cache_creation_tokens, cached_tokens, parse_json, tracked_chat
from .pricing import price_snapshot
from .usage import UsageLedger


MODEL_POLICIES = {"fast": "routing", "balanced": "focused", "quality": "complex"}


async def ask_creator_model(svc, pid: str | None, prompt: str, *, purpose: str,
                            model_policy: str | None = None) -> tuple[dict, dict]:
    tier = MODEL_POLICIES.get(model_policy or "")
    selected = svc.model_name("designer", purpose="canvas", tier=tier)
    call = dict(model=selected or svc.settings.get("llm.model"), status="interrupted",
                prompt_tokens=None, completion_tokens=None,
                pricing=price_snapshot(svc.settings.section("llm"), selected or svc.settings.get("llm.model")))
    started = time.monotonic()
    try:
        async with svc.lanes.use("llm"):
            call["pricing"] = price_snapshot(svc.settings.section("llm"), call["model"])
            reply = await asyncio.wait_for(
                tracked_chat(call, svc.model, [{"role": "user", "content": prompt}], model=call["model"]), timeout=180)
        call["status"] = "completed"
        usage = reply.usage or {}
        for key in ("prompt_tokens", "completion_tokens"):
            if type(usage.get(key)) is int:
                call[key] = usage[key]
        if (cached := cached_tokens(usage)) is not None:
            call["cached_tokens"] = cached
        if (created := cache_creation_tokens(usage)) is not None:
            call["cache_creation_tokens"] = created
        return parse_json(reply.content), call
    except (LLMError, TimeoutError):
        call["status"] = "failed"
        raise
    finally:
        call["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        if pid is not None:
            try:
                UsageLedger(svc.storage).record(pid, purpose, call)
            except (KeyError, OSError):
                pass
