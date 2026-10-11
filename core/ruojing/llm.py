"""OpenAI-compatible Chat Completions client (Qwen/DeepSeek/GLM/Kimi/Doubao/OpenAI/vLLM/Ollama ...).

Streams text deltas to a callback and reassembles streamed tool calls; the agent loop only sees ChatResult."""
import asyncio
import base64
import json
import mimetypes
import random
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Protocol

import httpx

DeltaCallback = Callable[[str], Awaitable[None] | None]
RetryCallback = Callable[[dict], Awaitable[None] | None]


class LLMError(RuntimeError):
    def __init__(self, message: str, *, code: str = "model_error"):
        super().__init__(message)
        self.code = code


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: str


@dataclass
class ChatResult:
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    finish_reason: str | None = None
    retries: int = 0


class ChatModel(Protocol):
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, *,
                   on_delta: DeltaCallback | None = None, model: str | None = None,
                   on_retry: RetryCallback | None = None, max_tokens: int | None = None) -> ChatResult: ...


def image_part(path: Path) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    data = base64.b64encode(path.read_bytes()).decode()
    return {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}


def parse_json(text: str):
    """Models wrap JSON in prose or fences; take the first balanced object."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    candidate = fenced.group(1) if fenced else text
    start = candidate.find("{")
    if start < 0:
        raise LLMError("模型没有返回 JSON")
    depth, in_str, escape = 0, False, False
    for index in range(start, len(candidate)):
        ch = candidate[index]
        if in_str:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(candidate[start:index + 1])
    raise LLMError("模型返回的 JSON 不完整")


class OpenAICompatible:
    def __init__(self, config: Callable[[], dict], retries: int | None = None, timeout: float = 300):
        self._config = config
        self._retries = retries
        self._timeout = timeout

    async def chat(self, messages, tools=None, *, on_delta=None, model=None, on_retry=None, max_tokens=None) -> ChatResult:
        cfg = self._config()
        if not cfg.get("api_key") and "127.0.0.1" not in cfg.get("base_url", "") and "localhost" not in cfg.get("base_url", ""):
            raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
        body = {"model": model or cfg["model"], "messages": messages, "stream": True,
                "temperature": cfg.get("temperature", 0.4),
                "max_tokens": min(cfg.get("max_tokens", 8192), max_tokens) if max_tokens is not None else cfg.get("max_tokens", 8192),
                "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {cfg.get('api_key', '')}"}
        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        retries = self._retries if self._retries is not None else int(cfg.get("max_retries", 3))
        for attempt in range(retries + 1):
            try:
                result = await self._stream(url, headers, body, on_delta)
                result.retries = attempt
                return result
            except _Retryable as error:
                if attempt == retries:
                    raise LLMError(str(error)) from None
                # A long server delay must not be shortened into an early retry.
                if error.retry_after is not None and error.retry_after > 60:
                    raise LLMError(f"{error}；服务要求等待超过 60 秒，请稍后继续。") from None
                delay = error.retry_after if error.retry_after is not None else min(30, 2 ** (attempt + 1) * random.uniform(0.9, 1.1))
                if on_retry:
                    pending = on_retry({"attempt": attempt + 1, "max_retries": retries,
                                        "delay_seconds": round(delay, 2), "reason": str(error)})
                    if asyncio.iscoroutine(pending):
                        await pending
                await asyncio.sleep(delay)

    async def _stream(self, url, headers, body, on_delta) -> ChatResult:
        result = ChatResult()
        calls: dict[int, dict] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(self._timeout, connect=20)) as client:
            try:
                async with client.stream("POST", url, headers=headers, json=body) as response:
                    if response.status_code in {408, 429} or response.status_code >= 500:
                        raise _Retryable(f"LLM 服务暂时不可用 HTTP {response.status_code}",
                                         retry_after=_retry_after(response.headers.get("retry-after")))
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", "replace")
                        code = "context_limit" if response.status_code in {400, 413} and _context_error(text) else "model_error"
                        raise LLMError(f"LLM 请求失败 HTTP {response.status_code}: {text[:500]}", code=code)
                    async for payload in _sse_payloads(response):
                        if payload == "[DONE]":
                            break
                        try:
                            chunk = json.loads(payload)
                        except json.JSONDecodeError:
                            raise LLMError("LLM 流返回了无效 JSON，已停止执行本批工具。", code="invalid_stream") from None
                        if not isinstance(chunk, dict):
                            raise LLMError("LLM 流格式无效。", code="invalid_stream")
                        if chunk.get("error"):
                            if not result.content and not calls and _context_error(json.dumps(chunk["error"])):
                                raise LLMError("LLM 服务报告上下文超限。", code="context_limit")
                            raise LLMError("LLM 流返回服务错误，已停止执行本批工具。", code="stream_error")
                        if chunk.get("usage"):
                            result.usage = chunk["usage"]
                        for choice in chunk.get("choices") or []:
                            if choice.get("index", 0) != 0:
                                continue
                            delta = choice.get("delta") or {}
                            if delta.get("content"):
                                result.content += delta["content"]
                                if on_delta:
                                    maybe = on_delta(delta["content"])
                                    if asyncio.iscoroutine(maybe):
                                        await maybe
                            for call in delta.get("tool_calls") or []:
                                index = call.get("index", 0)
                                if not isinstance(index, int) or index < 0:
                                    raise LLMError("LLM 工具调用索引无效。", code="invalid_stream")
                                slot = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                                slot["id"] = call.get("id") or slot["id"]
                                function = call.get("function") or {}
                                slot["name"] += function.get("name") or ""
                                slot["arguments"] += function.get("arguments") or ""
                            if choice.get("finish_reason"):
                                result.finish_reason = choice["finish_reason"]
            except httpx.TransportError as error:
                if not result.content and not calls:
                    raise _Retryable(f"无法连接 LLM 服务：{type(error).__name__}") from None
                raise LLMError(f"LLM 流中断：{type(error).__name__}；未执行本批工具。", code="incomplete_stream") from None
            except (TypeError, AttributeError, KeyError):
                raise LLMError("LLM 流数据结构无效，已停止执行本批工具。", code="invalid_stream") from None
        if result.finish_reason is None:
            if not result.content and not calls:
                raise _Retryable("LLM 未返回有效响应")
            raise LLMError("LLM 流缺少结束标记，未执行本批工具。", code="incomplete_stream")
        if result.finish_reason not in {"stop", "tool_calls", "length", "content_filter"}:
            raise LLMError(f"LLM 返回未知结束原因：{result.finish_reason}", code="invalid_stream")
        if calls and (any(not c["id"] or not c["name"] for c in calls.values())
                      or len({c["id"] for c in calls.values()}) != len(calls)):
            raise LLMError("LLM 工具调用缺少名称、标识或标识重复，未执行本批工具。", code="invalid_stream")
        if result.finish_reason == "tool_calls" and not calls:
            raise LLMError("LLM 声明工具调用但没有返回工具。", code="invalid_stream")
        result.tool_calls = [ToolCall(id=c["id"], name=c["name"], arguments=c["arguments"] or "{}")
                             for i, c in sorted(calls.items())]
        return result


class _Retryable(Exception):
    def __init__(self, message: str, *, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if value.isascii() and value.isdigit():
        try:
            return float(value)
        except ValueError:
            return None
    try:
        date = parsedate_to_datetime(value)
        return max(0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def _context_error(text: str) -> bool:
    return any(marker in text.lower() for marker in (
        "context_length_exceeded", "maximum context length", "context window", "context_length_error"))


async def _sse_payloads(response):
    """SSE data may span several lines; blank lines terminate one event."""
    parts = []
    async for line in response.aiter_lines():
        if not line:
            if parts:
                yield "\n".join(parts)
                parts = []
        elif line.startswith("data:"):
            parts.append(line[5:].lstrip(" "))
    if parts:
        yield "\n".join(parts)
