"""OpenAI-compatible Chat Completions client (Qwen/DeepSeek/GLM/Kimi/Doubao/OpenAI/vLLM/Ollama ...).

Streams text deltas to a callback and reassembles streamed tool calls; the agent loop only sees ChatResult."""
import asyncio
import base64
import json
import mimetypes
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Awaitable, Callable, Protocol

import httpx

DeltaCallback = Callable[[str], Awaitable[None] | None]


class LLMError(RuntimeError):
    pass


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


class ChatModel(Protocol):
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, *,
                   on_delta: DeltaCallback | None = None, model: str | None = None) -> ChatResult: ...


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
    def __init__(self, config: Callable[[], dict], retries: int = 3, timeout: float = 300):
        self._config = config
        self._retries = retries
        self._timeout = timeout

    async def chat(self, messages, tools=None, *, on_delta=None, model=None) -> ChatResult:
        cfg = self._config()
        if not cfg.get("api_key") and "127.0.0.1" not in cfg.get("base_url", "") and "localhost" not in cfg.get("base_url", ""):
            raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
        body = {"model": model or cfg["model"], "messages": messages, "stream": True,
                "temperature": cfg.get("temperature", 0.4), "max_tokens": cfg.get("max_tokens", 8192),
                "stream_options": {"include_usage": True}}
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {cfg.get('api_key', '')}"}
        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        delay = 2.0
        for attempt in range(self._retries + 1):
            try:
                return await self._stream(url, headers, body, on_delta)
            except _Retryable as error:
                if attempt == self._retries:
                    raise LLMError(str(error)) from None
                await asyncio.sleep(delay)
                delay *= 2

    async def _stream(self, url, headers, body, on_delta) -> ChatResult:
        result = ChatResult()
        calls: dict[int, dict] = {}
        async with httpx.AsyncClient(timeout=httpx.Timeout(self._timeout, connect=20)) as client:
            try:
                async with client.stream("POST", url, headers=headers, json=body) as response:
                    if response.status_code == 429 or response.status_code >= 500:
                        raise _Retryable(f"LLM 服务暂时不可用 HTTP {response.status_code}")
                    if response.status_code >= 400:
                        text = (await response.aread()).decode("utf-8", "replace")
                        raise LLMError(f"LLM 请求失败 HTTP {response.status_code}: {text[:500]}")
                    async for line in response.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        chunk = json.loads(payload)
                        if chunk.get("usage"):
                            result.usage = chunk["usage"]
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            if delta.get("content"):
                                result.content += delta["content"]
                                if on_delta:
                                    maybe = on_delta(delta["content"])
                                    if asyncio.iscoroutine(maybe):
                                        await maybe
                            for call in delta.get("tool_calls") or []:
                                slot = calls.setdefault(call.get("index", len(calls)), {"id": "", "name": "", "arguments": ""})
                                slot["id"] = call.get("id") or slot["id"]
                                function = call.get("function") or {}
                                slot["name"] += function.get("name") or ""
                                slot["arguments"] += function.get("arguments") or ""
                            if choice.get("finish_reason"):
                                result.finish_reason = choice["finish_reason"]
            except (httpx.ConnectError, httpx.ReadTimeout, httpx.RemoteProtocolError) as error:
                if not result.content and not calls:
                    raise _Retryable(f"无法连接 LLM 服务：{error}") from None
                raise LLMError(f"LLM 流中断：{error}") from None
        result.tool_calls = [ToolCall(id=c["id"] or f"call_{i}", name=c["name"], arguments=c["arguments"] or "{}")
                             for i, c in sorted(calls.items())]
        return result


class _Retryable(Exception):
    pass
