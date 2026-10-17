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
import weakref

import httpx

DeltaCallback = Callable[[str], Awaitable[None] | None]
RetryCallback = Callable[[dict], Awaitable[None] | None]
ToolCallCallback = Callable[["ToolCall", int], Awaitable[None] | None]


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
    # 思考模式（DeepSeek/Kimi/GLM/Qwen 等）的推理过程；工具调用轮次需原样回传。
    reasoning: str = ""


def cached_tokens(usage: dict) -> int | None:
    """命中提示词缓存的输入 Token：DeepSeek 用 prompt_cache_hit_tokens，OpenAI/DashScope/Kimi 等用
    prompt_tokens_details.cached_tokens，早期 Moonshot 放在顶层 cached_tokens；未上报时返回 None。"""
    details = usage.get("prompt_tokens_details")
    for value in (usage.get("prompt_cache_hit_tokens"),
                  details.get("cached_tokens") if isinstance(details, dict) else None,
                  usage.get("cached_tokens")):
        if type(value) is int and value >= 0:
            return value
    return None


class ChatModel(Protocol):
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, *,
                   on_delta: DeltaCallback | None = None, model: str | None = None,
                   on_retry: RetryCallback | None = None, max_tokens: int | None = None,
                   on_tool_call: ToolCallCallback | None = None) -> ChatResult: ...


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


# OpenAI 推理模型（o 系列、gpt-5）只接受 max_completion_tokens，且不接受自定义 temperature。
_REASONING_MODEL = re.compile(r"(?:.*/)?(?:o\d|gpt-5)")
# GLM 用 sensitive 表示内容审核拦截。
_FINISH_ALIASES = {"sensitive": "content_filter"}
# 稳定角色/工程指南与项目动态状态的分界标记，供支持显式断点的服务商拆分为前后两段缓存块。
SYSTEM_CACHE_SPLIT = "\n\n<!-- ruojing:dynamic-context -->\n\n"
_CACHE_EPHEMERAL = {"type": "ephemeral"}


def supports_explicit_cache(base_url: str, model: str) -> bool:
    """判断服务端点与模型是否支持显式 cache_control: {"type": "ephemeral"} 断点注入。"""
    url = (base_url or "").lower()
    m = (model or "").lower().lstrip("~")
    if "dashscope.aliyuncs.com" in url or "anthropic.com" in url:
        return True
    if "openrouter.ai" in url or "ai-gateway" in url:
        return m.startswith(("anthropic/", "claude-", "qwen/", "alibaba/qwen"))
    return m.startswith(("claude-", "anthropic/"))


def _with_cache_part(content, *, split_system: bool = False) -> list[dict]:
    if isinstance(content, list):
        parts = [dict(part) for part in content]
        for index in range(len(parts) - 1, -1, -1):
            if parts[index].get("type") == "text":
                parts[index].setdefault("cache_control", dict(_CACHE_EPHEMERAL))
                return parts
        if parts:
            parts[-1].setdefault("cache_control", dict(_CACHE_EPHEMERAL))
        return parts
    text = str(content or "")
    if split_system and SYSTEM_CACHE_SPLIT in text:
        head, tail = text.split(SYSTEM_CACHE_SPLIT, 1)
        return [
            {"type": "text", "text": head, "cache_control": dict(_CACHE_EPHEMERAL)},
            {"type": "text", "text": tail, "cache_control": dict(_CACHE_EPHEMERAL)},
        ]
    return [{"type": "text", "text": text, "cache_control": dict(_CACHE_EPHEMERAL)}]


def apply_cache_policy(messages: list[dict], tools: list[dict] | None = None, *,
                       base_url: str = "", model: str = "") -> tuple[list[dict], list[dict] | None]:
    """参考 opencode-dev 的 applyCachePolicy：针对支持显式缓存断点的协议（DashScope Qwen / Anthropic / OpenRouter），
    在不修改调用方原始消息的前提下，为工具定义尾部、System 首尾稳定/动态边界及对话尾部注入最多 4 个 ephemeral 断点。"""
    if not supports_explicit_cache(base_url, model):
        return messages, tools
    budget = 4
    m_lower = (model or "").lower().lstrip("~")
    is_qwen = "dashscope.aliyuncs.com" in (base_url or "").lower() or "qwen" in m_lower
    out_tools = tools
    # Anthropic / Claude 支持在最后一个 tool 定义上打断点；Qwen 将 tools 与 system 一并缓存，忽略 tool 上的断点。
    if tools and not is_qwen and budget > 0:
        out_tools = [dict(t) for t in tools]
        out_tools[-1] = {**out_tools[-1], "cache_control": dict(_CACHE_EPHEMERAL)}
        budget -= 1
    out_messages = [dict(msg) for msg in messages]
    # 1. System 首尾边界（若包含稳定角色与动态项目上下文分界，则拆成两段分别打断点）
    for idx, msg in enumerate(out_messages):
        if msg.get("role") == "system" and msg.get("content") and budget > 0:
            parts = _with_cache_part(msg["content"], split_system=budget >= 2)
            used = sum(1 for p in parts if "cache_control" in p)
            if used > budget:
                parts = _with_cache_part(str(msg["content"]).replace(SYSTEM_CACHE_SPLIT, "\n\n"), split_system=False)
                used = 1
            out_messages[idx] = {**msg, "content": parts}
            budget -= used
            break
    # 2. 对话尾部（最后一条非 system 消息，推进多步工具调用的前缀复用）
    if budget > 0 and out_messages:
        last_idx = len(out_messages) - 1
        last = out_messages[last_idx]
        if last.get("role") in {"user", "tool"} and last.get("content"):
            out_messages[last_idx] = {**last, "content": _with_cache_part(last["content"])}
            budget -= 1
        elif last.get("role") == "assistant" and last.get("content") and not last.get("tool_calls"):
            out_messages[last_idx] = {**last, "content": _with_cache_part(last["content"])}
            budget -= 1
    return out_messages, out_tools


class OpenAICompatible:
    def __init__(self, config: Callable[[], dict], retries: int | None = None, timeout: float = 300,
                 stream_retries: int | None = None):
        self._config = config
        self._retries = retries
        self._stream_retries = stream_retries
        self._timeout = timeout
        # 同一事件循环内复用连接池，避免每一步都重新建立 TCP/TLS 连接。
        self._clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()

    def _client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        client = self._clients.get(loop)
        if client is None or client.is_closed:
            client = self._clients[loop] = httpx.AsyncClient(timeout=httpx.Timeout(self._timeout, connect=20))
        return client

    async def aclose(self) -> None:
        if client := self._clients.pop(asyncio.get_running_loop(), None):
            await client.aclose()

    async def chat(self, messages, tools=None, *, on_delta=None, model=None, on_retry=None, max_tokens=None,
                   on_tool_call=None) -> ChatResult:
        cfg = self._config()
        if not cfg.get("api_key") and "127.0.0.1" not in cfg.get("base_url", "") and "localhost" not in cfg.get("base_url", ""):
            raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
        name = model or cfg["model"]
        limit = min(cfg.get("max_tokens", 8192), max_tokens) if max_tokens is not None else cfg.get("max_tokens", 8192)
        base_url = cfg.get("base_url", "")
        cached_messages, cached_tools = apply_cache_policy(messages, tools, base_url=base_url, model=name)
        body = {"model": name, "messages": cached_messages, "stream": True, "stream_options": {"include_usage": True}}
        if _REASONING_MODEL.match(name.lower()):
            body["max_completion_tokens"] = limit
        else:
            body["temperature"] = cfg.get("temperature", 0.4)
            body["max_tokens"] = limit
        if cached_tools:
            body["tools"] = cached_tools
            body["tool_choice"] = "auto"
        headers = {"Authorization": f"Bearer {cfg.get('api_key', '')}"}
        url = cfg["base_url"].rstrip("/") + "/chat/completions"
        limits = {False: self._retries if self._retries is not None else int(cfg.get("max_retries", 3)),
                  True: self._stream_retries if self._stream_retries is not None else int(cfg.get("max_stream_retries", 2))}
        # 连接/限流失败与输出中途断开分开计数：前者尚无输出，后者需要丢弃已推送的文本片段。
        used = {False: 0, True: 0}
        while True:
            try:
                if on_tool_call is not None:
                    result = await self._stream(url, headers, body, on_delta, on_tool_call)
                else:
                    result = await self._stream(url, headers, body, on_delta)
                result.retries = used[False] + used[True]
                return result
            except _Retryable as error:
                if used[error.stream] >= limits[error.stream]:
                    raise LLMError(str(error), code=error.code) from None
                # A long server delay must not be shortened into an early retry.
                if error.retry_after is not None and error.retry_after > 60:
                    raise LLMError(f"{error}；服务要求等待超过 60 秒，请稍后继续。", code=error.code) from None
                used[error.stream] += 1
                attempt = used[error.stream]
                delay = error.retry_after if error.retry_after is not None else min(30, 2 ** attempt * random.uniform(0.9, 1.1))
                if on_retry:
                    data = {"attempt": attempt, "max_retries": limits[error.stream],
                            "delay_seconds": round(delay, 2), "reason": str(error)}
                    if error.stream:
                        # 工具在完整响应前从不执行，重新采样是安全的；界面需丢弃未完成的流式文本。
                        data.update(kind="stream", reset=error.emitted)
                    pending = on_retry(data)
                    if asyncio.iscoroutine(pending):
                        await pending
                await asyncio.sleep(delay)

    async def _stream(self, url, headers, body, on_delta, on_tool_call=None) -> ChatResult:
        result = ChatResult()
        calls: dict[int, dict] = {}
        dispatched: set[int] = set()

        async def flush_ready(before_index: int | None = None):
            if not on_tool_call:
                return
            for idx, slot in sorted(calls.items()):
                if idx in dispatched or (before_index is not None and idx >= before_index):
                    continue
                if slot["id"] and slot["name"]:
                    dispatched.add(idx)
                    maybe = on_tool_call(ToolCall(id=slot["id"], name=slot["name"],
                                                  arguments=slot["arguments"] or "{}"), idx)
                    if asyncio.iscoroutine(maybe):
                        await maybe

        try:
            async with self._client().stream("POST", url, headers=headers, json=body) as response:
                if response.status_code in {408, 429} or response.status_code >= 500:
                    text = (await response.aread()).decode("utf-8", "replace")
                    if response.status_code == 429 and _quota_error(text):
                        raise LLMError(f"LLM 账户额度或余额不足（HTTP 429），请充值或更换 API Key 后继续：{text[:300]}",
                                       code="quota_exceeded")
                    raise _Retryable(f"LLM 服务暂时不可用 HTTP {response.status_code}",
                                     retry_after=_retry_hint(response.headers, text))
                if response.status_code >= 400:
                    text = (await response.aread()).decode("utf-8", "replace")
                    code = ("context_limit" if response.status_code in {400, 413} and _context_error(text)
                            else "quota_exceeded" if _quota_error(text) else "model_error")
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
                        error = json.dumps(chunk["error"], ensure_ascii=False)
                        if not result.content and not calls and _context_error(error):
                            raise LLMError("LLM 服务报告上下文超限。", code="context_limit")
                        if _quota_error(error):
                            raise LLMError(f"LLM 账户额度或余额不足，请充值或更换 API Key 后继续：{error[:300]}",
                                           code="quota_exceeded")
                        raise _Retryable("LLM 流返回服务错误，未执行本批工具。", stream=True,
                                         code="stream_error", emitted=bool(result.content))
                    if chunk.get("usage"):
                        result.usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        if choice.get("index", 0) != 0:
                            continue
                        delta = choice.get("delta") or {}
                        if isinstance(delta.get("reasoning_content"), str):
                            result.reasoning += delta["reasoning_content"]
                        if delta.get("content"):
                            result.content += delta["content"]
                            if on_delta:
                                maybe = on_delta(delta["content"])
                                if asyncio.iscoroutine(maybe):
                                    await maybe
                        for call in delta.get("tool_calls") or []:
                            index = call.get("index")
                            if index is None:
                                # 个别服务不发 index：出现新的 id 才开新槽位，否则续写最后一个。
                                last = max(calls, default=None)
                                fresh = bool(call.get("id")) and last is not None and calls[last]["id"] not in {"", call["id"]}
                                index = 0 if last is None else last + 1 if fresh else last
                            if not isinstance(index, int) or index < 0:
                                raise LLMError("LLM 工具调用索引无效。", code="invalid_stream")
                            if index > 0:
                                await flush_ready(before_index=index)
                            slot = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                            slot["id"] = call.get("id") or slot["id"]
                            function = call.get("function") or {}
                            # 有的服务在每个分片里重复完整函数名，不能拼成 "write_filewrite_file"。
                            if (name := function.get("name") or "") and name != slot["name"]:
                                slot["name"] += name
                            slot["arguments"] += function.get("arguments") or ""
                        if choice.get("finish_reason"):
                            result.finish_reason = _FINISH_ALIASES.get(choice["finish_reason"], choice["finish_reason"])
                            if result.finish_reason == "tool_calls":
                                await flush_ready()
        except httpx.TransportError as error:
            if not result.content and not calls:
                raise _Retryable(f"无法连接 LLM 服务：{type(error).__name__}") from None
            raise _Retryable(f"LLM 流中断：{type(error).__name__}；未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content)) from None
        except (TypeError, AttributeError, KeyError):
            raise LLMError("LLM 流数据结构无效，已停止执行本批工具。", code="invalid_stream") from None
        if result.finish_reason is None:
            if not result.content and not calls:
                raise _Retryable("LLM 未返回有效响应")
            raise _Retryable("LLM 流缺少结束标记，未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content))
        if result.finish_reason == "network_error":  # GLM：服务端推理中断
            raise _Retryable("LLM 服务推理中断，未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content))
        if result.finish_reason not in {"stop", "tool_calls", "length", "content_filter"}:
            raise LLMError(f"LLM 返回未知结束原因：{result.finish_reason}", code="invalid_stream")
        if calls and (any(not c["id"] or not c["name"] for c in calls.values())
                      or len({c["id"] for c in calls.values()}) != len(calls)):
            raise LLMError("LLM 工具调用缺少名称、标识或标识重复，未执行本批工具。", code="invalid_stream")
        if result.finish_reason == "tool_calls" and not calls:
            raise LLMError("LLM 声明工具调用但没有返回工具。", code="invalid_stream")
        if result.finish_reason == "stop" and not result.content.strip() and not calls:
            # 正常结束却没有正文和工具调用（思考模型偶发只输出推理）：尚未推送正文，按请求预算重新采样。
            raise _Retryable("LLM 返回了空响应", code="empty_response")
        result.tool_calls = [ToolCall(id=c["id"], name=c["name"], arguments=c["arguments"] or "{}")
                             for i, c in sorted(calls.items())]
        return result


class _Retryable(Exception):
    def __init__(self, message: str, *, retry_after: float | None = None, stream: bool = False,
                 code: str = "model_error", emitted: bool = False):
        super().__init__(message)
        self.retry_after = retry_after
        self.stream = stream  # 输出中途失败，按流重试预算计数
        self.code = code
        self.emitted = emitted  # 已向界面推送过文本片段


def _retry_after(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return float(value)
    try:
        date = parsedate_to_datetime(value)
        return max(0, (date - datetime.now(timezone.utc)).total_seconds())
    except (ValueError, TypeError, OverflowError):
        return None


def _retry_hint(headers, text: str) -> float | None:
    """Retry-After 头（含 OpenAI 的 retry-after-ms），其次是正文里的 "try again in 1.5s"。"""
    millis = (headers.get("retry-after-ms") or "").strip()
    if re.fullmatch(r"\d+(?:\.\d+)?", millis):
        return float(millis) / 1000
    if (seconds := _retry_after(headers.get("retry-after"))) is not None:
        return seconds
    match = re.search(r"(?:try again|retry)\s+(?:in|after)\s+(\d+(?:\.\d+)?)\s*(ms|milliseconds?|s|secs?|seconds?)\b",
                      text, re.I)
    if not match:
        return None
    return float(match.group(1)) / (1000 if match.group(2).lower().startswith("m") else 1)


def _context_error(text: str) -> bool:
    return any(marker in text.lower() for marker in (
        "context_length_exceeded", "maximum context length", "context window", "context_length_error",
        "range of input length",  # DashScope
        "exceeded model token limit",  # Moonshot
        "prompt is too long", "input is too long", "prompt 超长"))


def _quota_error(text: str) -> bool:
    """余额或额度耗尽时重试只会白等。不能误伤 DashScope 的 Throttling.RateQuota 等限流。"""
    return any(marker in text.lower() for marker in (
        "insufficient_quota", "exceeded_current_quota", "usage_limit_reached", "insufficient balance",
        "insufficient_balance", "arrearage", "billing_hard_limit", "credit balance", "余额不足", "欠费"))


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
