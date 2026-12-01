"""Independent text/image requests made by team tools and producer handoff reviews."""
import base64
import binascii
import hashlib
import json
import time
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from ..llm import ChatResult, LLMError
from .adapters import AgentRuntimeError, get_runtime
from .hooks import dispatch, remember_notes
from .task_worker import TaskWorker
from .tools import registry


def _input(messages, *, local_images):
    instructions, parts = [], []
    for message in messages:
        content = message["content"]
        if message["role"] == "system" and isinstance(content, str):
            instructions.append(content)
            continue
        if message["role"] != "user":
            raise LLMError("CLI 评审输入须为系统指令或用户证据")
        for part in ([{"type": "text", "text": content}] if isinstance(content, str) else content):
            if part["type"] == "text":
                parts.append({"type": "text", "text": part["text"]})
                continue
            url = (part.get("image_url") or {}).get("url", "")
            header, separator, data = url.partition(";base64,")
            if part["type"] != "image_url" or not header.startswith("data:image/") or not separator or not data:
                raise LLMError("CLI 评审需要实际图片数据")
            if local_images:
                parts.append({"type": "image_data", "media_type": header.removeprefix("data:"), "data": data})
            else:
                parts.append({"type": "image", "source": {
                    "type": "base64", "media_type": header.removeprefix("data:"), "data": data}})
    return instructions, parts


def _codex_input(parts, directory):
    suffixes = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp",
                "image/gif": ".gif", "image/avif": ".avif"}
    inputs = []
    image_number = 0
    for part in parts:
        if part["type"] != "image_data":
            inputs.append(part)
            continue
        suffix = suffixes.get(part["media_type"], ".img")
        path = Path(directory) / f"evidence-{image_number}{suffix}"
        try:
            image = base64.b64decode(part["data"], validate=True)
        except (binascii.Error, ValueError) as error:
            raise LLMError("CLI 评审图片数据无效") from error
        path.write_bytes(image)
        inputs.append({"type": "localImage", "path": str(path.resolve())})
        image_number += 1
    return inputs


async def review(ctx, messages, purpose, *, max_tokens):
    runtime = ctx.review_runtime
    adapter = get_runtime(runtime)
    transport = adapter.review
    if not transport:
        raise LLMError("该运行时未提供独立 CLI 评审")
    instructions, parts = _input(messages, local_images=transport.local_images)
    instructions.append("只根据本次附上的材料回答评审问题，只输出所要求的评审结果。")
    if max_tokens:
        instructions.append(f"请将评审答复控制在 {max_tokens} tokens 以内。")
    # An exact replay may reuse the finished review. Changes to evidence, a question or its
    # originating call must start a fresh context. The journal stores no image payloads.
    identity = [ctx.session_id, ctx.active_call_key, purpose, instructions, parts]
    key = hashlib.sha256(json.dumps(identity, ensure_ascii=False).encode()).hexdigest()[:32]
    child = replace(ctx, session_id=f"cli-review:{key}", tool_ceiling=frozenset(), delegate_task=None,
                    state={"runtime_settings": ctx.state.get("runtime_settings", {})}, harness=None,
                    review_runtime=None, report_usage=None, record_model_call=None)
    agent = TaskWorker(None, registry).create_agent(ctx.roles[ctx.role], child, runtime=runtime,
        system="\n".join(instructions), max_steps=0)
    started = time.monotonic()
    result = agent.result
    status = "failed"
    try:
        if transport.local_images:
            with TemporaryDirectory(prefix="ruojing-cli-review-") as image_dir:
                result = await agent.run(_codex_input(parts, image_dir))
        else:
            result = await agent.run(parts)
        if result.status != "completed" or not result.text.strip():
            raise LLMError(result.text or "CLI 评审没有返回结论")
        status = "completed"
        return ChatResult(content=result.text, usage=result.usage, finish_reason="stop")
    except AgentRuntimeError as error:
        raise LLMError(str(error)) from error
    finally:
        # Attribute the auxiliary turn to the calling tool, including unreported CLI usage.
        calls = result.model_calls or [dict(request_id=f"cli-review:{key}", model=adapter.contract.label,
            source=transport.usage_source, pricing=None,
            role=ctx.role, status=status, prompt_tokens=None, completion_tokens=None)]
        elapsed = round((time.monotonic() - started) * 1000)
        for call in calls:
            record = {**call, "purpose": purpose, "elapsed_ms": call.get("elapsed_ms", elapsed)}
            if ctx.record_model_call:
                ctx.record_model_call(record)
                ctx.emit("agent.model_call", record)
        remember_notes(ctx, await dispatch(ctx, "after_model", purpose=purpose, status=status,
                                           model=calls[-1]["model"], elapsed_ms=elapsed))
