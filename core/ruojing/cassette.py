"""Record and replay model responses with a JSONL cassette.

A cassette stores successful Chat Completions responses keyed by a request hash. Replay
never calls the provider; it matches the same messages, tools, model and sampling options
and fires the normal streaming callbacks. Tool side effects are not recorded.
"""
import asyncio
import dataclasses
import hashlib
import json
import re
from collections import defaultdict, deque
from datetime import datetime, timezone
from pathlib import Path

from .llm import ChatResult, LLMError, ToolCall
from .cassette_normalize import RequestNormalizer

CASSETTE_VERSION = 2


class CassetteError(LLMError):
    def __init__(self, message, *, code="cassette_error"):
        super().__init__(message, code=code)


class CassetteMismatch(CassetteError):
    def __init__(self, message):
        super().__init__(message, code="cassette_mismatch")


def cassette_path(path) -> Path:
    """A path without a suffix is a directory; explicit .jsonl/.json paths are files."""
    target = Path(path)
    return target if target.suffix else target / "cassette.jsonl"


def read_cassette_model(path) -> str:
    """Read just the metadata model name, without loading response entries."""
    target = cassette_path(path)
    if not target.is_file():
        raise CassetteError(f"Cassette 不存在：{target}")
    with target.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError as error:
                raise CassetteError(f"Cassette 格式无效：{error}") from None
            if not isinstance(entry, dict):
                raise CassetteError("Cassette 记录必须是 JSON 对象")
            if entry.get("kind") == "meta":
                if entry.get("version") not in {1, CASSETTE_VERSION}:
                    raise CassetteError("Cassette 版本不受支持")
                return str(entry.get("model") or "")
    raise CassetteError("Cassette 缺少元数据")


class CassetteModel:
    """Wrap a model to record responses, or replay a cassette without the inner model."""

    def __init__(self, inner, path, mode="replay", default_model="", *, bindings=None):
        if mode not in {"record", "replay"}:
            raise ValueError("cassette mode 必须是 record 或 replay")
        self.inner = inner
        self.mode = mode
        self.path = cassette_path(path)
        self.default_model = default_model
        self.recorded_model = default_model
        self.version = CASSETTE_VERSION
        self.bindings = {}
        for name, value in (bindings or {}).items():
            self.bind(name, value)
        self.calls = 0
        self.responses = 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        self.usage_complete = True
        self.by_model = {}
        self._lock = asyncio.Lock()
        self._queues = defaultdict(deque)
        self._remaining = 0
        if mode == "record":
            self._prepare_record()
        else:
            self._load()

    @property
    def remaining(self) -> int:
        return self._remaining

    def bind(self, name, value):
        """Bind a stable label to this run's path/identity; never infer arbitrary paths."""
        if (not isinstance(name, str) or not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_.-]*", name)
                or not isinstance(value, (str, Path)) or not str(value)):
            raise ValueError("cassette 绑定须包含有效名称和非空路径或标识")
        if name in self.bindings and self.bindings[name] != str(value):
            raise ValueError("cassette 绑定不能在运行中改变")
        self.bindings[name] = str(value)

    def _prepare_record(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        meta = {"kind": "meta", "version": CASSETTE_VERSION,
                "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "model": self.default_model}
        try:
            with self.path.open("x", encoding="utf-8") as stream:
                stream.write(json.dumps(meta, ensure_ascii=False) + "\n")
        except FileExistsError:
            raise CassetteError(f"Cassette 已存在，不能覆盖：{self.path}") from None

    def _load(self):
        if not self.path.is_file():
            raise CassetteError(f"Cassette 不存在：{self.path}")
        seen_meta = False
        with self.path.open("r", encoding="utf-8") as stream:
            for line_number, line in enumerate(stream, 1):
                if not line.strip():
                    continue
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError as error:
                    raise CassetteError(f"Cassette 第 {line_number} 行格式无效：{error}") from None
                if not isinstance(entry, dict):
                    raise CassetteError(f"Cassette 第 {line_number} 行必须是对象")
                kind = entry.get("kind")
                if kind == "meta":
                    if seen_meta or self._remaining:
                        raise CassetteError("Cassette 元数据必须唯一且位于响应之前")
                    if entry.get("version") not in {1, CASSETTE_VERSION}:
                        raise CassetteError("Cassette 版本不受支持")
                    self.version = entry["version"]
                    seen_meta = True
                    self.recorded_model = str(entry.get("model") or self.default_model)
                    self.default_model = self.default_model or self.recorded_model
                elif kind == "response":
                    if not seen_meta:
                        raise CassetteError("Cassette 响应之前缺少元数据")
                    key, response = entry.get("key"), entry.get("response")
                    if not isinstance(key, str) or not isinstance(response, dict):
                        raise CassetteError(f"Cassette 第 {line_number} 行缺少请求或响应")
                    try:
                        self._result(response)
                    except (TypeError, ValueError, KeyError):
                        raise CassetteError(f"Cassette 第 {line_number} 行响应格式无效") from None
                    order = entry.get("request_index", line_number)
                    if type(order) is not int or order < 1:
                        raise CassetteError(f"Cassette 第 {line_number} 行请求序号无效")
                    self._queues[key].append((order, str(entry.get("model") or self.recorded_model), response))
                    self._remaining += 1
                else:
                    raise CassetteError(f"Cassette 第 {line_number} 行类型未知")
        if not seen_meta:
            raise CassetteError("Cassette 缺少元数据")
        for key, rows in self._queues.items():
            self._queues[key] = deque((name, response) for _, name, response in sorted(rows, key=lambda row: row[0]))

    def _key(self, messages, tools, kwargs) -> str:
        return self._request(messages, tools, kwargs)[0]

    def _request(self, messages, tools, kwargs):
        options = {key: value for key, value in kwargs.items() if not key.startswith("on_")}
        payload = {"messages": messages, "tools": tools, "options": options,
                   "model": options.get("model") or self.default_model}
        normalizer = None
        if self.version >= 2:
            normalizer = RequestNormalizer(messages, self.bindings)
            try:
                payload = normalizer.request(messages, tools, kwargs, self.default_model)
            except ValueError as error:
                raise CassetteError(str(error)) from None
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest(), normalizer

    async def chat(self, messages, tools=None, **kwargs):
        key, normalizer = self._request(messages, tools, kwargs)
        if self.mode == "record":
            return await self._record(key, messages, tools, kwargs, normalizer)
        return await self._replay(key, kwargs, normalizer)

    async def _record(self, key, messages, tools, kwargs, normalizer):
        if self.inner is None:
            raise CassetteError("录制模式需要真实模型")
        async with self._lock:
            self.calls += 1
            request_index = self.calls
        try:
            result = await self.inner.chat(messages, tools, **kwargs)
        except BaseException:
            async with self._lock:
                self.usage_complete = False
            raise
        name = kwargs.get("model") or self.default_model
        async with self._lock:
            self.responses += 1
            self._add_usage(result.usage, name)
            try:
                response = normalizer.response(dataclasses.asdict(result))
            except ValueError as error:
                raise CassetteError(str(error)) from None
            entry = {"kind": "response", "key": key, "model": name, "request_index": request_index,
                     "response": response}
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return result

    async def _replay(self, key, kwargs, normalizer):
        async with self._lock:
            self.calls += 1
            queue = self._queues.get(key)
            if not queue:
                raise CassetteMismatch(
                    f"Cassette 没有匹配的模型响应（剩余 {self._remaining} 条）；"
                    "请求内容、工具定义或模型参数与录制时不同。")
            name, response = queue[0]
            try:
                expanded = normalizer.response(response, decode=True) if normalizer else response
                result = self._result(expanded)
            except (TypeError, ValueError, KeyError):
                raise CassetteMismatch("Cassette 响应无法映射到当前请求；请检查运行绑定与录制内容。") from None
            queue.popleft()
            self._remaining -= 1
            self.responses += 1
            self._add_usage(response.get("usage") or {}, name)
        await self._fire_callbacks(kwargs, result)
        return result

    @staticmethod
    def _result(data):
        payload = dict(data)
        payload.pop("model", None)
        raw_calls = payload.pop("tool_calls", [])
        if not isinstance(raw_calls, list) or not isinstance(payload.get("usage", {}), dict):
            raise ValueError("invalid response shape")
        if any(not isinstance(payload.get(key, ""), str) for key in ("content", "reasoning")):
            raise ValueError("invalid response text")
        if payload.get("finish_reason") is not None and not isinstance(payload["finish_reason"], str):
            raise ValueError("invalid finish reason")
        if type(payload.get("retries", 0)) is not int or payload.get("retries", 0) < 0:
            raise ValueError("invalid retries")
        calls = []
        for item in raw_calls:
            if not isinstance(item, dict) or any(not isinstance(item.get(key), str) for key in ("id", "name", "arguments")):
                raise ValueError("invalid tool call")
            calls.append(ToolCall(**item))
        fields = {field.name for field in dataclasses.fields(ChatResult)}
        values = {key: value for key, value in payload.items() if key in fields}
        return ChatResult(tool_calls=calls, **values)

    @staticmethod
    async def _fire_callbacks(kwargs, result: ChatResult):
        if (callback := kwargs.get("on_delta")) and result.content:
            value = callback(result.content)
            if hasattr(value, "__await__"):
                await value
        if callback := kwargs.get("on_tool_call"):
            for index, tool_call in enumerate(result.tool_calls):
                value = callback(tool_call, index)
                if hasattr(value, "__await__"):
                    await value

    def _add_usage(self, usage, model):
        bucket = self.by_model.setdefault(model, {
            "requests": 0, "responses": 0, "elapsed_seconds": 0.0,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0}, "usage_complete": True})
        bucket["requests"] += 1
        bucket["responses"] += 1
        for key in self.usage:
            value = usage.get(key)
            if type(value) is not int or value < 0:
                self.usage_complete = False
                bucket["usage_complete"] = False
            else:
                self.usage[key] += value
                bucket["usage"][key] += value

    def costs(self, input_price, output_price, model_prices=None):
        prices = {self.default_model: {"input": input_price, "output": output_price}, **(model_prices or {})}
        result = {}
        for name, bucket in self.by_model.items():
            rate = prices.get(name, {})
            input_rate, output_rate = rate.get("input"), rate.get("output")
            complete = bucket["usage_complete"] and input_rate is not None and output_rate is not None
            estimated = (round((bucket["usage"]["prompt_tokens"] * input_rate
                                + bucket["usage"]["completion_tokens"] * output_rate) / 1_000_000, 8)
                         if complete else None)
            result[name] = {**bucket, "prices_per_million": rate, "estimated_cost": estimated}
        costs = [bucket["estimated_cost"] for bucket in result.values()]
        return result, (round(sum(costs), 8) if costs and all(cost is not None for cost in costs) else None)
