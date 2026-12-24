"""Streaming model client for OpenAI Chat Completions and Responses, Anthropic Messages and Google Gemini.

Streams text deltas to a callback and reassembles streamed tool calls; the agent loop only sees ChatResult."""
import asyncio
import base64
import copy
import hashlib
import json
import math
import mimetypes
import random
import re
import time
import uuid
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from dataclasses import dataclass, field
from contextvars import ContextVar
from ipaddress import ip_address
from pathlib import Path
from typing import Awaitable, Callable, Protocol
from urllib.parse import urlparse
import weakref

import httpx

from .circuit_breaker import BreakerOpenError, CircuitBreakerRegistry
from .paths import filesystem_path
from .http_sse import sse_payloads
from .model_policy import REASONING_EFFORTS, RESPONSES_MODES, openai_effort, reasoning_protocol, relay_rejected_mode
from .model_protocols import (MODEL_PROTOCOLS, AnthropicStream, GeminiStream, ResponsesStream, chat_url,
                              hosted_mode_active, model_headers, native_request, persistent_deadline)


DeltaCallback = Callable[[str], Awaitable[None] | None]
RetryCallback = Callable[[dict], Awaitable[None] | None]
ToolCallCallback = Callable[["ToolCall", int], Awaitable[None] | None]

_request_records = ContextVar("model_request_records", default=())
cloud_run_id: ContextVar[str | None] = ContextVar("cloud_model_run_id", default=None)
# 本次请求在工具回合后等待首个有效事件的秒数与来源；由 chat() 设置，_stream() 读取（不改 _stream 签名）。
_first_event_wait = ContextVar("post_tool_first_event_wait", default=None)

# 工具回合后首事件等待的标定：按（服务地址, 模型）记录近期实际观测到的首事件延迟。
# 样本不足时沿用整体读超时；样本足够后取 P95 的 3 倍作为短阈值，再以下限兜底，避免慢推理被误判为挂死。
POST_TOOL_MIN_WAIT = 20.0
POST_TOOL_MIN_SAMPLES = 5
POST_TOOL_HEADROOM = 3.0
_post_tool_latency: dict[tuple[str, str], deque] = {}


def record_post_tool_latency(url: str, model: str, wait_ms: int) -> None:
    _post_tool_latency.setdefault((url, model), deque(maxlen=50)).append(max(0, int(wait_ms)))


def post_tool_latency_profile(url: str, model: str) -> dict:
    samples = sorted(_post_tool_latency.get((url, model), ()))
    if not samples:
        return dict(samples=0, p50_ms=None, p95_ms=None)
    def pick(q):
        return samples[min(len(samples) - 1, max(0, math.ceil(q * len(samples)) - 1))]
    return dict(samples=len(samples), p50_ms=pick(.5), p95_ms=pick(.95))


def post_tool_wait(cfg: dict, url: str, model: str, ceiling: float) -> tuple[float, str]:
    """Seconds to wait for the first meaningful event after tool results, and the setting that chose it.

    llm.post_tool_first_event_timeout > 0 固定阈值；0（默认）按近期延迟分布自动标定，样本不足时等于整体读超时。"""
    try:
        configured = float(cfg.get("post_tool_first_event_timeout", 0) or 0)
    except (TypeError, ValueError):
        configured = 0
    if configured > 0:
        return configured, "llm.post_tool_first_event_timeout"
    profile = post_tool_latency_profile(url, model)
    if profile["samples"] < POST_TOOL_MIN_SAMPLES:
        return ceiling, "default"
    return min(ceiling, max(POST_TOOL_MIN_WAIT, POST_TOOL_HEADROOM * profile["p95_ms"] / 1000)), "calibrated"


async def tracked_chat(record, provider, messages, tools=None, *, include_parent=False, **options):
    """Attribute actual HTTP attempts to a logical call, including timeouts. A benchmark can also meter an individual attempt."""
    parents = _request_records.get() if include_parent else ()
    token = _request_records.set((*parents, record))
    try:
        if tools is None:
            return await provider.chat(messages, **options)
        return await provider.chat(messages, tools, **options)
    finally:
        _request_records.reset(token)


def _observe_request(body):
    records = _request_records.get()
    if records:
        parts = dict(model=body["model"], system=[m for m in body["messages"] if m.get("role") in {"system", "developer"}],
                     tools=body.get("tools", []))
        hashes = {key: hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
                  for key, value in parts.items()}
        for record in records:
            record["network_attempts"] += 1
            record["prompt_fingerprints"] = hashes
            if "reasoning_effort" in body:
                record["sent_reasoning_effort"] = body["reasoning_effort"]
            if "reasoning_mode" in body:
                record["sent_reasoning_mode"] = body["reasoning_mode"]
            if "reasoning_fallback" in body:
                record.pop("sent_reasoning_mode", None)
                record["reasoning_fallback"] = body["reasoning_fallback"]


def reasoning_notice(record):
    """User-facing diagnostics must not include the relay's error body."""
    if mode := record.get("reasoning_fallback"):
        if mode == "persistent":
            return "网关拒绝了持续推理参数，已改用最高强度。若境按本地任务预算继续，不使用托管时钟。"
        return "网关拒绝了 Ultra 参数，已改用最高强度，不使用托管子智能体。"
    if record.get("reasoning_mode_confirmed") is False:
        if record.get("sent_reasoning_mode") == "ultra":
            return "已请求 Ultra 和最高强度，网关未确认启用托管多智能体。"
        return "已请求持续推理，网关未返回托管时钟或截止时间，无法确认已启用。"
    return ""


def _use_max_reasoning(body, headers):
    """Rebuild a rejected Responses request from the same local messages and tool results."""
    body["reasoning_fallback"] = body.pop("reasoning_mode")
    body["reasoning_effort"] = "max"
    headers.pop("OpenAI-Beta", None)


def is_local_model_host(host: str) -> bool:
    if host.lower().rstrip(".") == "localhost":
        return True
    try:
        return ip_address(host).is_loopback
    except ValueError:
        return False


class LLMError(RuntimeError):
    def __init__(self, message: str, *, code: str = "model_error", status: int | None = None,
                 transport_error: str | None = None, retry_after: float | None = None, context_window: int | None = None):
        super().__init__(message)
        self.code = code
        self.status = status  # 服务端明确拒绝请求时的 HTTP 状态码
        self.transport_error = transport_error
        self.retry_after = retry_after
        self.context_window = context_window

    @property
    def rejected(self) -> bool:
        """明确拒绝的 4xx 可释放预算预留。408 和普通限流的用量仍按未知处理。"""
        return (type(self.status) is int and 400 <= self.status < 500 and self.status != 408
                and (self.status != 429 or self.code == "quota_exceeded"))

    @property
    def connection_interrupted(self) -> bool:
        return self.code == "incomplete_stream" or (self.code == "model_error" and (
            self.status in {408, 502, 504, 520} or self.transport_error in {
                "ConnectError", "ConnectTimeout", "ReadError", "ReadTimeout", "RemoteProtocolError",
                "WriteError", "WriteTimeout", "CloseError", "PoolTimeout", "ProxyError"}))


# 限流与过载单独计数：分钟级限流窗口远长于普通网络抖动的退避，几秒内连试几次只会全部失败。
RATE_LIMIT_STATUS = {429, 503, 529}
RATE_LIMIT_BASE_DELAY, RATE_LIMIT_MAX_DELAY = 10, 120
# 服务端要求等待更久时不占着并发通道空等，交给运行级暂停。
RATE_LIMIT_MAX_WAIT = 300


def retry_delay(kind: str, attempt: int, retry_after: float | None) -> float:
    if retry_after is not None:
        return retry_after
    if kind == "rate":
        return min(RATE_LIMIT_MAX_DELAY, RATE_LIMIT_BASE_DELAY * 2 ** (attempt - 1)) * random.uniform(0.7, 1.3)
    return min(30, 2 ** attempt * random.uniform(0.9, 1.1))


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
    # Signed provider blocks required when continuing a tool turn.
    native_history: dict = field(default_factory=dict, repr=False)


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


def cache_creation_tokens(usage: dict) -> int | None:
    """显式缓存新写入的输入 Token：百炼放在 prompt_tokens_details，
    Anthropic 风格放在顶层 cache_creation_input_tokens；未上报时返回 None。"""
    details = usage.get("prompt_tokens_details")
    for value in (details.get("cache_creation_input_tokens") if isinstance(details, dict) else None,
                  usage.get("cache_creation_input_tokens")):
        if type(value) is int and value >= 0:
            return value
    return None


class ChatModel(Protocol):
    async def chat(self, messages: list[dict], tools: list[dict] | None = None, *,
                   on_delta: DeltaCallback | None = None, model: str | None = None,
                   on_retry: RetryCallback | None = None, max_tokens: int | None = None,
                   on_tool_call: ToolCallCallback | None = None,
                   reasoning_effort: str | None = None, escalate_output: bool = False) -> ChatResult: ...


def image_part(path: Path) -> dict:
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    data = base64.b64encode(filesystem_path(path).read_bytes()).decode()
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
# 稳定角色/工程指南与项目动态状态的分界标记：启用显式缓存时只在其前面的稳定段打断点，发送前总会移除。
SYSTEM_CACHE_SPLIT = "\n\n<!-- ruojing:dynamic-context -->\n\n"
_CACHE_EPHEMERAL = {"type": "ephemeral"}
# 百炼显式缓存支持的模型（2026-10 文档，取华北2/新加坡部署范围并只收千问系列）；不在名单内的模型
# 走默认的隐式缓存。显式与隐式互斥，缓存写入另有计价，因此默认关闭，由 llm.explicit_cache 开启。
_DASHSCOPE_EXPLICIT_CACHE = frozenset({
    "qwen-plus", "qwen-flash", "qwen3.5-plus", "qwen3.6-plus", "qwen3.7-plus", "qwen3.5-flash", "qwen3.6-flash",
    "qwen3.7-flash", "qwen3.8-flash", "qwen3.7-max", "qwen3.8-max", "qwen3-coder-flash", "qwen3-vl-plus",
})
_MODEL_SNAPSHOT = re.compile(r"-(?:\d{4}-\d{2}-\d{2}|\d{4})$")


def supports_explicit_cache(base_url: str, model: str) -> bool:
    """只对确认支持 cache_control: {"type": "ephemeral"} 的服务与模型返回 True：百炼上的千问白名单，
    以及 OpenRouter 转发的 Anthropic 模型。同一服务上托管的 DeepSeek/Kimi/GLM 等不在其列。"""
    url = (base_url or "").lower()
    name = (model or "").strip().lower()
    if "dashscope" in url and "aliyuncs.com" in url:
        return _MODEL_SNAPSHOT.sub("", name) in _DASHSCOPE_EXPLICIT_CACHE
    if "openrouter.ai" in url:
        return name.startswith("anthropic/")
    return False


def _strip_split(messages: list[dict]) -> list[dict]:
    """不使用显式缓存时，分界标记只是内部约定，不能原样发给模型。"""
    if not any(isinstance(m.get("content"), str) and SYSTEM_CACHE_SPLIT in m["content"] for m in messages):
        return messages
    return [{**m, "content": m["content"].replace(SYSTEM_CACHE_SPLIT, "\n\n")}
            if isinstance(m.get("content"), str) and SYSTEM_CACHE_SPLIT in m["content"] else m for m in messages]


def _marked(content) -> list[dict]:
    """把消息内容转成 content 数组，并在最后一个片段上打断点（不修改调用方的对象）。"""
    parts = [dict(part) for part in content] if isinstance(content, list) else [{"type": "text", "text": str(content)}]
    if parts:
        parts[-1] = {**parts[-1], "cache_control": dict(_CACHE_EPHEMERAL)}
    return parts


def _split_system(messages: list[dict]) -> list[dict]:
    """在第一条 System 的分界标记处拆成稳定段和动态段，并在稳定段末尾打断点（不修改调用方的对象）。"""
    out = [dict(message) for message in messages]
    for index, message in enumerate(out):
        if message.get("role") == "system":
            content = message.get("content")
            if isinstance(content, str) and SYSTEM_CACHE_SPLIT in content:
                head, tail = content.split(SYSTEM_CACHE_SPLIT, 1)
                out[index] = {**message, "content": [
                    {"type": "text", "text": head, "cache_control": dict(_CACHE_EPHEMERAL)},
                    {"type": "text", "text": tail}]}
            break
    return out


_cache_session = ContextVar("prompt_cache_session", default=None)


@contextmanager
def prompt_cache_session(*identity):
    """让同一会话的请求带上固定标识。Responses 服务按它把各步路由到同一份提示词缓存；
    FreeHand 实测缺少 session_id 头时 8K 前缀 0/4 命中，带上后 98%（runtime/providers.py，2026-10-11）。"""
    key = str(uuid.uuid5(uuid.NAMESPACE_URL, "ruojing:" + json.dumps(identity, ensure_ascii=False, default=str)))
    token = _cache_session.set(key)
    try:
        yield key
    finally:
        _cache_session.reset(token)


def apply_cache_policy(messages: list[dict], tools: list[dict] | None = None, *, base_url: str = "",
                       model: str = "", enabled: bool = False) -> tuple[list[dict], list[dict] | None]:
    """按需注入显式缓存断点（思路参考 opencode packages/ai/src/cache-policy.ts，未复制代码），最多 2 个：
    1. System 稳定段（角色说明与引擎指南）末尾：同角色的不同任务/运行可复用；工具定义随 System 一起缓存，
       百炼会忽略打在 tools 上的标记，所以 tools 原样发送。
    2. 最后一条消息：同一任务的下一步命中上一步写入的前缀。只在已有助手回复的多步循环里打，
       摘要、路由等一次性请求（只有 system + user）通常不会复用缓存，不主动产生缓存写入费用。
    未启用或模型不在白名单时不加断点（服务商按隐式缓存处理），只移除分界标记。"""
    if not enabled or not supports_explicit_cache(base_url, model):
        return _strip_split(messages), tools
    out = _split_system(messages)
    last = out[-1] if out else {}
    multi_step = any(message.get("role") == "assistant" for message in out[:-1])
    if multi_step and last.get("content") and (last.get("role") in {"user", "tool"}
                                or (last.get("role") == "assistant" and not last.get("tool_calls"))):
        out[-1] = {**last, "content": _marked(last["content"])}
    return out, tools


def supports_reasoning_control(base_url: str, model: str, protocol: str = "openai") -> bool:
    return reasoning_protocol(base_url, model, protocol) is not None


class OpenAICompatible:
    def __init__(self, config: Callable[[], dict], retries: int | None = None, timeout: float = 300,
                 stream_retries: int | None = None, rate_retries: int | None = None,
                 circuit_breaker: CircuitBreakerRegistry | None = None, *, allow_mode_fallback: bool = True):
        self._config = config
        self._allow_mode_fallback = allow_mode_fallback
        self._retries = retries
        self._stream_retries = stream_retries
        self._rate_retries = rate_retries
        self._timeout = timeout
        # 同一事件循环内复用连接池，避免每一步都重新建立 TCP/TLS 连接。
        self._clients: weakref.WeakKeyDictionary = weakref.WeakKeyDictionary()
        # Shared by for_connection copies. Only a successful compatibility request
        # can suppress another probe, scoped to this client, endpoint, account and mode.
        self._relay_fallbacks = {}
        self._breakers = circuit_breaker if circuit_breaker is not None else CircuitBreakerRegistry()

    @classmethod
    def single_attempt(cls, config, *, timeout=120):
        """Evaluators meter each HTTP attempt and must preserve the requested mode."""
        return cls(config, retries=0, stream_retries=0, rate_retries=0, timeout=timeout, allow_mode_fallback=False)

    def for_connection(self, config):
        """Share connection pools, keeping endpoint credentials local to one request."""
        client = copy.copy(self)
        client._config = lambda: config
        return client

    def _client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        trust_env = self._config().get("use_environment_proxy", True)
        pools = self._clients.setdefault(loop, {})
        client = pools.get(trust_env)
        if client is None or client.is_closed:
            client = pools[trust_env] = httpx.AsyncClient(timeout=httpx.Timeout(self._timeout, connect=20),
                                                          trust_env=trust_env)
        return client

    async def aclose(self) -> None:
        for client in self._clients.pop(asyncio.get_running_loop(), {}).values():
            await client.aclose()

    async def chat(self, messages, tools=None, *, on_delta=None, model=None, on_retry=None, max_tokens=None,
                   on_tool_call=None, reasoning_effort=None, escalate_output=False) -> ChatResult:
        for record in _request_records.get():
            record.setdefault("network_attempts", 0)
        cfg = self._config()
        managed = cfg.get("managed_cloud")
        from .model_policy import MAAS_FLASH, ModelCapabilityError, has_images, prepare_request, request_model
        if managed:
            if not cfg.get("api_key"):
                raise LLMError("请在设置中登录若境云模型。", code="cloud_login_required", status=401)
            model = request_model(cfg, messages)
            if not (model == MAAS_FLASH and reasoning_effort == "off" and has_images(messages)):
                reasoning_effort = "auto"
            for record in _request_records.get():
                record["model"] = model
        try:
            limit, effective_effort = prepare_request(cfg, messages, tools, model=model,
                max_tokens=max_tokens, reasoning_effort=reasoning_effort, escalated=escalate_output)
        except ModelCapabilityError as error:
            raise LLMError(str(error), code=error.code) from None
        if not cfg.get("api_key") and not is_local_model_host(urlparse(cfg.get("base_url", "")).hostname or ""):
            raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
        name = model or cfg["model"]
        base_url = cfg.get("base_url", "")
        wire_protocol = cfg.get("protocol", "openai")
        if wire_protocol not in MODEL_PROTOCOLS:
            raise LLMError("未知的大模型协议，请检查模型连接设置")
        if wire_protocol == "anthropic":
            # Messages API 只有显式缓存：稳定 System 段在这里打断点，对话尾部的断点由协议转换补上。
            cached_messages, cached_tools = _split_system(messages), tools
        else:
            cached_messages, cached_tools = apply_cache_policy(messages, tools, base_url=base_url, model=name,
                        enabled=wire_protocol == "openai" and cfg.get("explicit_cache") is True)
        body = {"model": name, "messages": cached_messages, "stream": True, "stream_options": {"include_usage": True}}
        openai_wire = wire_protocol in {"openai", "openai_responses"}
        protocol = reasoning_protocol(base_url, name, wire_protocol, managed=managed)
        if protocol == "maas":
            body["max_completion_tokens"] = limit
            body["temperature"] = cfg.get("temperature", 0.4)
        elif openai_wire and (protocol == "openai" or _REASONING_MODEL.match(name.lower())):
            body["max_completion_tokens"] = limit
        else:
            body["temperature"] = cfg.get("temperature", 0.4)
            body["max_tokens"] = limit
        effort = effective_effort
        if protocol and effort != "auto":
            if effort not in REASONING_EFFORTS:
                raise LLMError("不支持的思考强度", code="invalid_reasoning_effort")
            if protocol == "openai":
                if effort in RESPONSES_MODES:
                    body["reasoning_mode"] = effort
                if effort != "persistent":
                    body["reasoning_effort"] = openai_effort(base_url, name, effort)
            else:
                body["thinking"] = {"type": "disabled" if effort == "off" else "enabled"}
                if effort != "off":
                    body["reasoning_effort"] = "high" if effort == "medium" else effort
                    body.pop("temperature", None)
        if cached_tools:
            body["tools"] = cached_tools
            body["tool_choice"] = "auto"
        headers = model_headers(wire_protocol, cfg.get("api_key"))
        if managed:
            headers["Idempotency-Key"] = uuid.uuid4().hex
            if run := cloud_run_id.get():
                headers["X-Ruojing-Run-ID"] = run
        if wire_protocol == "openai_responses" and (session := _cache_session.get()):
            body["prompt_cache_key"] = session
            headers["session_id"] = session
        url = chat_url(base_url, wire_protocol, name)
        mode = body.get("reasoning_mode")
        if mode == "ultra":
            headers["OpenAI-Beta"] = "responses_multi_agent=v1"
        fallback_key = None
        if mode and self._allow_mode_fallback and not hosted_mode_active(cached_messages, mode):
            fallback_key = (url, name, hash(cfg.get("api_key")), mode)
            if self._relay_fallbacks.get(fallback_key, 0) > time.monotonic():
                _use_max_reasoning(body, headers)
        stream_options = {"protocol": wire_protocol} if wire_protocol != "openai" else {}
        if on_tool_call is not None:
            stream_options["on_tool_call"] = on_tool_call
        limits = {"request": self._retries if self._retries is not None else int(cfg.get("max_retries", 3)),
                  "stream": self._stream_retries if self._stream_retries is not None else int(cfg.get("max_stream_retries", 2)),
                  "rate": self._rate_retries if self._rate_retries is not None else int(cfg.get("max_rate_limit_retries", 6))}
        if managed:
            # A lost stream can still be billed at the gateway. Retrying it with a
            # new identity would start and pay for a second model call.
            limits = dict.fromkeys(limits, 0)
        # 连接失败、限流与输出中途断开分开计数：前两者尚无输出，后者需要丢弃已推送的文本片段。
        used = dict.fromkeys(limits, 0)
        # 工具回合后的首事件阈值：标定/配置的短阈值用于识别纯心跳挂死；每次挂死重发后翻倍，
        # 最多放宽到整体读超时，避免慢推理（大上下文预填充）被反复截断。
        first_wait, wait_source = ((self._timeout, "cloud") if managed else post_tool_wait(cfg, url, name, self._timeout))
        if "reasoning_mode" in body and wait_source == "calibrated":
            # Ordinary turns on this model can be much faster than hosted agent or clock activity.
            first_wait, wait_source = self._timeout, body["reasoning_mode"]
        breaker = self._breakers.get(f"{url}|{name}")
        stalls = 0
        negotiated = False
        while True:
            try:
                breaker.check()
            except BreakerOpenError as open_error:
                raise LLMError(
                    f"LLM 端点熔断保护中（近期错误率过高），请约 {math.ceil(open_error.retry_after)} 秒后重试。",
                    code="circuit_open",
                    retry_after=open_error.retry_after,
                ) from None
            try:
                limit_seconds = (first_wait if not stalls
                                 else min(max(first_wait, self._timeout), first_wait * 2 ** stalls))
                token = _first_event_wait.set((limit_seconds, wait_source if not stalls else wait_source + "+backoff"))
                try:
                    result = await self._stream(url, headers, body, on_delta, **stream_options)
                except LLMError as error:
                    if (error.code != "unsupported_reasoning_mode" or not fallback_key
                            or "reasoning_mode" not in body or any(used.values())):
                        raise
                    # This is one rejected parameter set, not an interrupted generation.
                    # Keep the same circuit-breaker probe, session and budget reservation.
                    negotiated = True
                    _use_max_reasoning(body, headers)
                    result = await self._stream(url, headers, body, on_delta, **stream_options)
                finally:
                    _first_event_wait.reset(token)
                breaker.record(success=True)
                if negotiated:
                    if len(self._relay_fallbacks) >= 32:
                        self._relay_fallbacks.pop(next(iter(self._relay_fallbacks)))
                    self._relay_fallbacks[fallback_key] = time.monotonic() + 600
                result.retries = sum(used.values()) + int(negotiated)
                return result
            except _Retryable as error:
                if error.code != "empty_response":
                    breaker.record(success=False)
                # 长时间等待限流只给能把等待告知用户的调用方（传入 on_retry 的专家主循环）。
                # 画布、模板草稿和工具内的模型调用外层有自己的超时，长等待只会把明确的限流报错变成超时。
                kind = "stream" if error.stream else "rate" if error.rate and on_retry is not None else "request"
                # 限流用专门的错误码：运行层据此暂停并保留检查点，而不是把任务判为失败。
                code = "rate_limited" if error.rate else error.code
                details = dict(code=code, status=error.status, transport_error=error.transport_error,
                               retry_after=error.retry_after)
                if used[kind] >= limits[kind]:
                    raise LLMError(str(error), **details) from None
                # A long server delay must not be shortened into an early retry.
                longest = RATE_LIMIT_MAX_WAIT if kind == "rate" else 60
                if error.retry_after is not None and error.retry_after > longest:
                    raise LLMError(f"{error}；服务要求等待超过 {longest} 秒，请稍后继续。", **details) from None
                used[kind] += 1
                attempt = used[kind]
                if error.stalled:
                    stalls += 1
                delay = retry_delay(kind, attempt, error.retry_after)
                if on_retry:
                    data = {"attempt": attempt, "max_retries": limits[kind],
                            "delay_seconds": round(delay, 2), "reason": str(error)}
                    if kind == "rate":
                        data["kind"] = "rate_limit"
                    if kind == "stream":
                        # 工具在完整响应前从不执行，重新采样是安全的；界面需丢弃未完成的流式文本。
                        data.update(kind="stream", reset=error.emitted)
                    pending = on_retry(data)
                    if asyncio.iscoroutine(pending):
                        await pending
                await asyncio.sleep(delay)

    async def _stream(self, url, headers, body, on_delta, on_tool_call=None, *, protocol="openai") -> ChatResult:
        result = ChatResult()
        calls: dict[int, dict] = {}
        dispatched: set[int] = set()
        after_tool = bool(body["messages"] and body["messages"][-1].get("role") == "tool")
        started = None
        wait = {}
        first_wait, wait_source = _first_event_wait.get() or (self._timeout, "default")
        adapter_type = {"anthropic": AnthropicStream, "google": GeminiStream}.get(protocol)
        adapter = adapter_type() if adapter_type else None
        if protocol == "openai_responses":
            adapter = ResponsesStream(body.get("reasoning_mode"))
        wire_body = body
        if adapter:
            try:
                wire_body = native_request(protocol, body)
            except (KeyError, ValueError, TypeError) as error:
                raise LLMError("无法转换模型消息，请检查工具调用历史或图片格式") from error
        elif any("_native_history" in message for message in body["messages"]):
            wire_body = {**body, "messages": [{k: v for k, v in m.items() if k != "_native_history"}
                                              for m in body["messages"]]}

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
            http = self._client()
            _observe_request(body)
            if after_tool:
                wait.update(limit_ms=round(first_wait * 1000), limit_source=wait_source)
                for record in _request_records.get():
                    record.setdefault("post_tool_waits", []).append(wait)
            # Measure the same interval as the deadline, after local client setup.
            started = time.monotonic()
            async with (asyncio.timeout(first_wait if after_tool else None) as deadline,
                        http.stream("POST", url, headers=headers, json=wire_body) as response):
                is_cloud = "Idempotency-Key" in headers
                if is_cloud and response.status_code in {401, 402, 409}:
                    status = response.status_code
                    if status == 401:
                        raise LLMError("若境云模型登录已过期，请在设置中重新登录。", code="cloud_login_required", status=status)
                    if status == 409:
                        raise LLMError("云模型请求已受理，可在积分明细查看结算结果。", code="cloud_request_duplicate", status=status)
                    try:
                        error = json.loads(await response.aread()).get("error", {}).get("code")
                    except (ValueError, AttributeError):
                        error = None
                    if error == "cloud_run_limit":
                        raise LLMError("本次任务已达到云模型积分上限，请缩小任务范围后另开任务。", code=error, status=status)
                    raise LLMError("若境云模型可用积分不足，请补充积分后继续。", code="quota_exceeded", status=status)
                if response.status_code in {408, 429} or response.status_code >= 500:
                    text = (await response.aread()).decode("utf-8", "replace")
                    if response.status_code == 429 and _quota_error(text):
                        raise LLMError(f"LLM 账户额度或余额不足（HTTP 429），请充值或更换 API Key 后继续：{text[:300]}",
                                       code="quota_exceeded", status=response.status_code)
                    limited = response.status_code in RATE_LIMIT_STATUS
                    raise _Retryable(f"LLM 服务{'限流或过载' if limited else '暂时不可用'} HTTP {response.status_code}",
                                     retry_after=_retry_hint(response.headers, text), rate=limited, status=response.status_code)
                if response.status_code >= 400:
                    text = (await response.aread()).decode("utf-8", "replace")
                    code = ("context_limit" if response.status_code in {400, 413} and _context_error(text)
                            else "quota_exceeded" if _quota_error(text) else "model_error")
                    if code == "model_error" and relay_rejected_mode(url, body.get("reasoning_mode"), response.status_code, text):
                        raise LLMError("网关拒绝高级推理参数，请检查模型服务对该模式的支持。", code="unsupported_reasoning_mode",
                                       status=response.status_code)
                    raise LLMError(f"LLM 请求失败 HTTP {response.status_code}: {text[:500]}", code=code,
                                   status=response.status_code, context_window=_reported_window(text) if code == "context_limit" else None)
                async for payload in sse_payloads(response):
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        raise LLMError("LLM 流返回了无效 JSON，已停止执行本批工具。", code="invalid_stream") from None
                    if not isinstance(chunk, dict):
                        raise LLMError("LLM 流格式无效。", code="invalid_stream")
                    if adapter:
                        try:
                            chunk = adapter.chunk(chunk)
                        except (KeyError, TypeError, ValueError, AttributeError):
                            raise LLMError("LLM 流数据结构无效，已停止执行本批工具。", code="invalid_stream") from None
                    if chunk.get("error"):
                        if is_cloud:
                            raise _Retryable("云模型连接中断，可在积分明细查看结算结果。", stream=True,
                                             code="incomplete_stream", emitted=bool(result.content))
                        error = json.dumps(chunk["error"], ensure_ascii=False)
                        if not result.content and not calls and _context_error(error):
                            raise LLMError("LLM 服务报告上下文超限。", code="context_limit", context_window=_reported_window(error))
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
                        if after_tool and "first_event" not in wait:
                            first = next((key for key in ("reasoning_content", "content", "tool_calls", "hosted_activity")
                                          if delta.get(key)), None)
                            if first or choice.get("finish_reason"):
                                wait.update(first_event=first or "finish", wait_ms=round((time.monotonic() - started) * 1000))
                                if "reasoning_mode" not in body:
                                    record_post_tool_latency(url, body["model"], wait["wait_ms"])
                                deadline.reschedule(None)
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
                            # Native APIs can interleave parallel calls before either one's arguments are complete.
                            if index > 0 and adapter is None:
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
        except TimeoutError:
            if not after_tool or started is None or not deadline.expired():
                raise
            wait.update(first_event=None, wait_ms=round((time.monotonic() - started) * 1000))
            raise _Retryable("工具返回后未收到有效模型事件，已结束等待。", stream=True,
                             code="incomplete_stream", transport_error="ReadTimeout", stalled=True) from None
        except httpx.TransportError as error:
            transport_error = type(error).__name__
            if not result.content and not result.reasoning and not calls:
                raise _Retryable(f"无法连接 LLM 服务：{transport_error}", transport_error=transport_error) from None
            raise _Retryable(f"LLM 流中断：{type(error).__name__}；未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content), transport_error=transport_error) from None
        except (TypeError, AttributeError, KeyError):
            raise LLMError("LLM 流数据结构无效，已停止执行本批工具。", code="invalid_stream") from None
        finally:
            if after_tool and started is not None and "wait_ms" not in wait:
                wait.update(first_event=None, wait_ms=round((time.monotonic() - started) * 1000))
        if result.finish_reason is None:
            if not result.content and not result.reasoning and not calls:
                raise _Retryable("LLM 未返回有效响应")
            raise _Retryable("LLM 流缺少结束标记，未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content))
        if result.finish_reason == "network_error":  # GLM：服务端推理中断
            raise _Retryable("LLM 服务推理中断，未执行本批工具。", stream=True,
                             code="incomplete_stream", emitted=bool(result.content))
        if result.finish_reason == "reasoning_deadline_exceeded":
            raise LLMError("持续推理已达到服务端的 24 小时期限，本批工具未执行。", code=result.finish_reason)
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
        if adapter and result.tool_calls:
            result.native_history = adapter.history()
        if "reasoning_mode" in body:
            for record in _request_records.get():
                record["reasoning_mode_confirmed"] = adapter.mode_confirmed
        if body.get("reasoning_mode") == "persistent" and result.finish_reason == "length":
            if cutoff := persistent_deadline(adapter.history()):
                result.native_history = {"reasoning_deadline": cutoff}
        return result


class _Retryable(Exception):
    def __init__(self, message: str, *, retry_after: float | None = None, stream: bool = False,
                 code: str = "model_error", emitted: bool = False, rate: bool = False,
                 status: int | None = None, transport_error: str | None = None, stalled: bool = False):
        super().__init__(message)
        self.stalled = stalled  # 工具回合后只收到心跳、超过首事件阈值
        self.retry_after = retry_after
        self.status = status
        self.transport_error = transport_error
        self.stream = stream  # 输出中途失败，按流重试预算计数
        self.rate = rate  # 限流或过载，可按独立预算等待更久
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


def _reported_window(text: str) -> int | None:
    match = re.search(r"(?:maximum context length|available context size)\s*(?:is|of|:|=)?\s*\(?\s*"
                      r"(\d{1,9}(?:,\d{3})*)\s*tokens?\b", text, re.I)
    if match:
        return int(match[1].replace(",", "")) or None
    return None


def _context_error(text: str) -> bool:
    return any(marker in text.lower() for marker in (
        "context_length_exceeded", "maximum context length", "context window", "context_length_error",
        "exceeds the available context size",
        "range of input length",  # DashScope
        "exceeded model token limit",  # Moonshot
        "prompt is too long", "input is too long", "prompt 超长"))


def _quota_error(text: str) -> bool:
    """余额或额度耗尽时重试只会白等。不能误伤 DashScope 的 Throttling.RateQuota 等限流。"""
    return any(marker in text.lower() for marker in (
        "insufficient_quota", "exceeded_current_quota", "usage_limit_reached", "insufficient balance",
        "insufficient_balance", "available quota is insufficient", "arrearage", "billing_hard_limit",
        "credit balance", "余额不足", "欠费"))
