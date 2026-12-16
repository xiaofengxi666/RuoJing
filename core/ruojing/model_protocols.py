"""Translate the agent's message history and streaming events for native model APIs."""
import json
import re
import uuid
from typing import Literal, get_args
from urllib.parse import quote, urlsplit


ModelProtocol = Literal["openai", "openai_responses", "anthropic", "google"]
MODEL_PROTOCOLS = get_args(ModelProtocol)


def model_headers(protocol, key):
    if protocol == "anthropic":
        return {"anthropic-version": "2023-06-01", **({"x-api-key": key} if key else {})}
    if protocol == "google":
        return {"x-goog-api-key": key} if key else {}
    return {"Authorization": f"Bearer {key}"} if key else {}


def api_base(base, protocol):
    """Anthropic 官方 SDK 的基础地址不带版本号；末段不是版本号（/v1 等）时补上 /v1。"""
    base = base.rstrip("/")
    if protocol == "anthropic" and not re.fullmatch(r"v\d+", urlsplit(base).path.rsplit("/", 1)[-1]):
        base += "/v1"
    if protocol == "openai_responses" and base.lower() == "https://api.orange30.top":
        base += "/v1"
    return base


def chat_url(base, protocol, model):
    base = api_base(base, protocol)
    if protocol == "google":
        name = quote(model.removeprefix("models/"), safe="")
        return f"{base}/models/{name}:streamGenerateContent?alt=sse"
    paths = {"openai": "/chat/completions", "openai_responses": "/responses", "anthropic": "/messages"}
    return base + paths[protocol]


def _content_parts(content, protocol):
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    parts = []
    for part in content or []:
        if part["type"] == "text":
            if part["text"]:
                cache = {"cache_control": part["cache_control"]} if "cache_control" in part else {}
                parts.append({"type": "text", "text": part["text"], **cache} if protocol == "anthropic" else {"text": part["text"]})
        elif part["type"] == "image_url":
            url = part["image_url"]["url"]
            if url.startswith("data:") and ";base64," in url:
                mime, data = url[5:].split(";base64,", 1)
                parts.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}}
                             if protocol == "anthropic" else {"inlineData": {"mimeType": mime, "data": data}})
            elif protocol == "anthropic":
                parts.append({"type": "image", "source": {"type": "url", "url": url}})
            else:
                parts.append({"fileData": {"fileUri": url}})
        else:
            raise ValueError("模型协议不支持此消息内容类型")
    return parts


# Anthropic 每个请求最多 4 个缓存断点；thinking 块不能带断点。
ANTHROPIC_CACHE_BREAKPOINTS = 4
_CACHE_EPHEMERAL = {"type": "ephemeral"}
_UNCACHEABLE_BLOCKS = {"thinking", "redacted_thinking"}


def _anthropic_cache_points(turns, limit):
    """多步循环里打断点的轮次：本次请求的末尾，以及前两次请求的末尾（最近两个 assistant 轮各自的前一轮）。

    Anthropic 没有隐式缓存，不打断点时每一步都按全价重读整段历史。前一次请求在同一位置写入过缓存，
    这里精确命中；单步新增内容块超过服务端约 20 块的回看范围时也不会错过。只有 system + user 的
    一次性请求不打，不主动产生缓存写入费用。做法参考 FreeHand runtime/providers.py 的 cache_points（未复制代码）。"""
    if limit <= 0 or not any(turn["role"] == "assistant" for turn in turns):
        return []
    points = [len(turns) - 1]
    for index in range(len(turns) - 1, 0, -1):
        if len(points) >= limit:
            break
        if turns[index]["role"] == "assistant" and index - 1 not in points:
            points.append(index - 1)
    return points


def _mark_anthropic_cache(turns, system):
    used = sum("cache_control" in part for part in system)
    for index in _anthropic_cache_points(turns, ANTHROPIC_CACHE_BREAKPOINTS - used):
        content = turns[index]["content"]
        slot = next((i for i in range(len(content) - 1, -1, -1) if content[i].get("type") not in _UNCACHEABLE_BLOCKS), None)
        if slot is not None and "cache_control" not in content[slot]:
            content[slot] = {**content[slot], "cache_control": dict(_CACHE_EPHEMERAL)}


def native_request(protocol, body):
    """Group consecutive tool results into one user turn and preserve their call identities."""
    if protocol == "openai_responses":
        return _responses_request(body)
    anthropic = protocol == "anthropic"
    system, turns, functions = [], [], {}
    parts_key = "content" if anthropic else "parts"
    for message in body["messages"]:
        role = message["role"]
        content = message.get("content")
        if role in {"system", "developer"}:
            system.extend(_content_parts(content, protocol))
            continue
        if role == "tool":
            call_id = message["tool_call_id"]
            if anthropic:
                parts = [{"type": "tool_result", "tool_use_id": call_id,
                          "content": content if isinstance(content, str) else _content_parts(content, protocol)}]
            else:
                function = functions[call_id]
                parts = [{"functionResponse": {**function, "response": {"result": content}}}]
        else:
            parts = _content_parts(content, protocol)
            history = message.get("_native_history", {})
            calls = message.get("tool_calls") or []
            # Gemini requires signed parts to be sent back verbatim, including their order.
            if protocol == "google" and history.get("google"):
                parts = list(history["google"])
                native_calls = [p["functionCall"] for p in parts if "functionCall" in p]
                for call, native in zip(calls, native_calls, strict=True):
                    functions[call["id"]] = {k: native[k] for k in ("name", "id") if k in native}
            else:
                if anthropic and history.get("anthropic"):
                    parts = [*history["anthropic"], *parts]
                for call in calls:
                    function = call["function"]
                    arguments = json.loads(function["arguments"] or "{}")
                    if anthropic:
                        parts.append({"type": "tool_use", "id": call["id"], "name": function["name"], "input": arguments})
                    else:
                        functions[call["id"]] = {"name": function["name"], "id": call["id"]}
                        parts.append({"functionCall": {**functions[call["id"]], "args": arguments}})
        if not parts:
            continue
        speaker = ("assistant" if anthropic else "model") if role == "assistant" else "user"
        if turns and turns[-1]["role"] == speaker:
            turns[-1][parts_key].extend(parts)
        else:
            turns.append({"role": speaker, parts_key: parts})

    tools = [t["function"] for t in body.get("tools", [])]
    if anthropic:
        _mark_anthropic_cache(turns, system)
        request = {"model": body["model"], "max_tokens": body["max_tokens"], "stream": True, "messages": turns}
        if system:
            request["system"] = system
        if tools:
            request["tools"] = [{"name": t["name"], "description": t.get("description", ""),
                                 "input_schema": t["parameters"]} for t in tools]
        # Current Claude models use provider-managed sampling.
        return request
    request = {"contents": turns, "generationConfig": {"maxOutputTokens": body["max_tokens"],
                                                       "temperature": body["temperature"]}}
    if system:
        request["systemInstruction"] = {"parts": system}
    if tools:
        request["tools"] = [{"functionDeclarations": [{"name": t["name"], "description": t.get("description", ""),
                                                       "parametersJsonSchema": t["parameters"]} for t in tools]}]
    return request


def _chunk(delta=None, finish=None, usage=None):
    return {"choices": [{"delta": delta or {}, "finish_reason": finish}], "usage": usage}


def persistent_deadline(native):
    """Keep only the last server-issued cutoff when the rest of a turn cannot be replayed."""
    if not isinstance(native, dict):
        return None
    history = native.get("openai_responses")
    if isinstance(history, (tuple, list)):
        for item in reversed(history):
            if isinstance(item, dict) and item.get("type") == "reasoning_deadline":
                return item
    saved = native.get("reasoning_deadline")
    return saved if isinstance(saved, dict) and saved.get("type") == "reasoning_deadline" else None


def hosted_mode_active(messages, mode):
    """Never discard a running hosted clock or agent tree to retry a rejected turn."""
    for message in messages:
        native = message.get("_native_history") or {}
        if mode == "persistent" and persistent_deadline(native):
            return True
        if native.get("responses_mode") == mode and native.get("openai_responses"):
            return True
    return False


def _responses_request(body):
    items = []
    mode = body.get("reasoning_mode")
    for message in body["messages"]:
        native = message.get("_native_history", {})
        history = native.get("openai_responses")
        if mode == "persistent" and native.get("reasoning_deadline"):
            items.append(native["reasoning_deadline"])
        # The hosted clock and multi-agent histories are incompatible. On a mode switch
        # fall back to the ordinary assistant text and function calls kept by the agent.
        if history and native.get("responses_mode") in (None, mode):
            calls = iter(message.get("tool_calls") or ())
            for item in history:
                if item.get("type") == "function_call" and (call := next(calls, None)):
                    item = {**item, "call_id": call["id"]}
                items.append(item)
            continue
        role, content = message["role"], message.get("content")
        if role == "tool":
            items.append({"type": "function_call_output", "call_id": message["tool_call_id"], "output": content})
            continue
        if isinstance(content, list):
            parts = []
            for part in content:
                if part["type"] == "text":
                    parts.append({"type": "input_text", "text": part["text"]})
                elif part["type"] == "image_url":
                    image = part["image_url"]
                    parts.append({"type": "input_image", "image_url": image["url"], "detail": image.get("detail", "auto")})
                else:
                    raise ValueError("Responses 不支持此消息内容类型")
            content = parts
        if content:
            items.append({"role": role, "content": content})
        for call in message.get("tool_calls") or []:
            items.append({"type": "function_call", "call_id": call["id"], **call["function"]})
    request = {"model": body["model"], "input": items, "stream": True, "store": False,
               "include": ["reasoning.encrypted_content"],
               "max_output_tokens": body.get("max_completion_tokens") or body["max_tokens"]}
    if "temperature" in body:
        request["temperature"] = body["temperature"]
    if "reasoning_effort" in body:
        request["reasoning"] = {"effort": body["reasoning_effort"]}
    if body.get("prompt_cache_key"):
        request["prompt_cache_key"] = body["prompt_cache_key"]
    if body.get("tools"):
        # Responses otherwise converts optional tool parameters into required ones by default.
        request["tools"] = [{"type": "function", "strict": False, **tool["function"]} for tool in body["tools"]]
    if mode == "ultra":
        request["multi_agent"] = {"enabled": True}
        request["instructions"] = (
            "有可用的子智能体工具且分工能提高速度或质量时，主动将相互独立的工作交给子智能体。"
            "避免重复工作和并发修改同一文件，核对并整合结果后再向用户答复。"
        )
    elif mode == "persistent":
        # Stateless continuations repeat these settings and replay the server's original deadline.
        request["reasoning"] = {"experimental": {"persistent": {"deadline": "24h"}}}
        request.setdefault("tools", []).append({"type": "clock"})
    elif body.get("reasoning_fallback") == "persistent" and body.get("tools"):
        request["instructions"] = (
            "以若境报告的本地任务预算为限。根据工具结果持续核对目标，发现问题就修正并复验。"
            "目标达成后及时交付，遇到无法解决的阻碍时说明原因。"
        )
    if (mode == "ultra" or body.get("reasoning_fallback") == "ultra") and any(
            tool.get("name") == "delegate_task" for tool in request.get("tools", ())):
        request["instructions"] = request.get("instructions", "") + "若无托管子智能体，可用 delegate_task 委派独立的只读调查。"
    return request


class ResponsesStream:
    def __init__(self, mode=None):
        self.mode = mode
        self.mode_confirmed = False
        self.root_items = set()
        self.indices = {}
        self.done = set()
        self.text = {}
        self.output = []

    def history(self):
        history = {"openai_responses": self.output} if self.output else {}
        if self.mode and history:
            history["responses_mode"] = self.mode
        return history

    @staticmethod
    def _root(item):
        return (item.get("agent") or {}).get("agent_name", "/root") == "/root"

    def _call(self, index, item, done):
        if index in self.done:
            return None
        slot = self.indices.setdefault(index, len(self.indices))
        if done:
            self.done.add(index)
        return {"index": slot, "id": item["call_id"], "function": {"name": item["name"],
                "arguments": item["arguments"] if done else ""}}

    def chunk(self, event):
        kind = event["type"]
        if kind in {"error", "response.failed"}:
            return {"error": event.get("response", {}).get("error") or event.get("message") or "Responses 请求失败"}
        if kind == "response.output_text.delta":
            index = event["output_index"]
            # An Ultra relay that omits item.added must wait for attribution in the final output.
            if self.mode == "ultra" and index not in self.root_items:
                return {}
            self.text[index] = self.text.get(index, "") + event["delta"]
            return _chunk({"content": event["delta"]})
        if kind == "response.reasoning_summary_text.delta":
            return _chunk({"reasoning_content": event["delta"]})
        if kind in {"response.output_item.added", "response.output_item.done"}:
            item = event["item"]
            if self.mode == "ultra" and self._root(item):
                self.root_items.add(event["output_index"])
            if self.mode and item["type"] in {"reasoning_deadline", "current_time_reminder", "clock_call",
                                             "multi_agent_call", "reasoning"}:
                return _chunk({"hosted_activity": item["type"]})
            if item["type"] == "function_call":
                call = self._call(event["output_index"], item, kind == "response.output_item.done")
                return _chunk({"tool_calls": [call]}) if call else {}
        if kind not in {"response.completed", "response.incomplete"}:
            return {}
        response = event["response"]
        self.output = response["output"]
        if self.mode == "ultra":
            self.mode_confirmed = (response.get("multi_agent") or {}).get("enabled") is True or any(
                (item.get("agent") or {}).get("agent_name") or item["type"] in {"multi_agent_call", "multi_agent_call_output"}
                for item in self.output)
        elif self.mode == "persistent":
            self.mode_confirmed = any(item["type"] in {"reasoning_deadline", "current_time_reminder", "clock_call"}
                                      for item in self.output)
        delta, refused = {}, False
        for index, item in enumerate(self.output):
            if item["type"] == "function_call":
                call = self._call(index, item, True)
                if call:
                    delta.setdefault("tool_calls", []).append(call)
            elif item["type"] == "message" and self._root(item):
                full = "".join(part["text"] for part in item["content"] if part["type"] == "output_text")
                emitted = self.text.get(index, "")
                if not full.startswith(emitted):
                    raise ValueError("Responses 文本分片与最终响应不一致")
                delta["content"] = delta.get("content", "") + full[len(emitted):]
                refused |= any(part["type"] == "refusal" for part in item["content"])
        finish = "tool_calls" if self.indices else "stop"
        if kind == "response.incomplete":
            reason = (response.get("incomplete_details") or {}).get("reason")
            finish = "length" if reason == "max_output_tokens" else reason or "incomplete"
        if refused:
            finish = "content_filter"
        meta = response.get("usage") or {}
        usage = {}
        for key, target in (("input_tokens", "prompt_tokens"), ("output_tokens", "completion_tokens"),
                            ("input_tokens_details", "prompt_tokens_details"), ("total_tokens", "total_tokens")):
            if key in meta:
                usage[target] = meta[key]
        return _chunk(delta, finish, usage)


class AnthropicStream:
    def __init__(self):
        self.usage = {}
        self.stop = None
        self.thinking = {}
        self.call_indices = {}

    def history(self):
        return {"anthropic": list(self.thinking.values())} if self.thinking else {}

    def chunk(self, event):
        kind = event["type"]
        if kind == "error":
            return event
        if kind == "message_start":
            self.usage.update(event["message"].get("usage") or {})
        elif kind == "content_block_start":
            block = event["content_block"]
            index = event["index"]
            if block["type"] == "tool_use":
                self.call_indices[index] = len(self.call_indices)
                args = json.dumps(block["input"], ensure_ascii=False) if block.get("input") else ""
                return _chunk({"tool_calls": [{"index": self.call_indices[index], "id": block["id"],
                               "function": {"name": block["name"], "arguments": args}}]})
            if block["type"] in {"thinking", "redacted_thinking"}:
                self.thinking[index] = dict(block)
            if block["type"] == "text":
                return _chunk({"content": block.get("text", "")})
        elif kind == "content_block_delta":
            delta = event["delta"]
            if delta["type"] == "text_delta":
                return _chunk({"content": delta["text"]})
            if delta["type"] == "thinking_delta":
                self.thinking[event["index"]]["thinking"] += delta["thinking"]
                return _chunk({"reasoning_content": delta["thinking"]})
            if delta["type"] == "signature_delta":
                self.thinking[event["index"]]["signature"] = delta["signature"]
            if delta["type"] == "input_json_delta":
                return _chunk({"tool_calls": [{"index": self.call_indices[event["index"]],
                                               "function": {"arguments": delta["partial_json"]}}]})
        elif kind == "message_delta":
            self.usage.update(event.get("usage") or {})
            self.stop = event["delta"].get("stop_reason") or self.stop
        elif kind == "message_stop":
            finish = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length",
                      "model_context_window_exceeded": "length", "tool_use": "tool_calls", "refusal": "content_filter"}
            usage = {}
            if "input_tokens" in self.usage:
                read = self.usage.get("cache_read_input_tokens", 0)
                created = self.usage.get("cache_creation_input_tokens", 0)
                usage.update(prompt_tokens=self.usage["input_tokens"] + read + created,
                             prompt_tokens_details={"cached_tokens": read}, cache_creation_input_tokens=created)
            if "output_tokens" in self.usage:
                usage["completion_tokens"] = self.usage["output_tokens"]
            if "prompt_tokens" in usage and "completion_tokens" in usage:
                usage["total_tokens"] = usage["prompt_tokens"] + usage["completion_tokens"]
            return _chunk(finish=finish.get(self.stop, self.stop), usage=usage)
        return {}


class GeminiStream:
    def __init__(self):
        self.parts = []
        self.calls = 0

    def history(self):
        return {"google": self.parts} if self.calls else {}

    def chunk(self, event):
        if event.get("error"):
            return event
        if event.get("promptFeedback", {}).get("blockReason"):
            return _chunk(finish="content_filter")
        candidate = next((c for c in event.get("candidates", []) if c.get("index", 0) == 0), {})
        delta = {}
        for part in candidate.get("content", {}).get("parts", []):
            self.parts.append(part)
            if "text" in part:
                key = "reasoning_content" if part.get("thought") else "content"
                delta[key] = delta.get(key, "") + part["text"]
            if "functionCall" in part:
                call = part["functionCall"]
                delta.setdefault("tool_calls", []).append({"index": self.calls, "id": call.get("id") or uuid.uuid4().hex,
                    "function": {"name": call["name"], "arguments": json.dumps(call.get("args", {}), ensure_ascii=False)}})
                self.calls += 1
        reason = candidate.get("finishReason")
        finish = {"STOP": "tool_calls" if self.calls else "stop", "MAX_TOKENS": "length"}
        if reason in {"SAFETY", "RECITATION", "BLOCKLIST", "PROHIBITED_CONTENT", "SPII", "IMAGE_SAFETY"}:
            reason = "content_filter"
        meta = event.get("usageMetadata", {})
        usage = {}
        if "promptTokenCount" in meta:
            usage["prompt_tokens"] = meta["promptTokenCount"]
        if "candidatesTokenCount" in meta or "thoughtsTokenCount" in meta:
            usage["completion_tokens"] = meta.get("candidatesTokenCount", 0) + meta.get("thoughtsTokenCount", 0)
        if "totalTokenCount" in meta:
            usage["total_tokens"] = meta["totalTokenCount"]
        if "cachedContentTokenCount" in meta:
            usage["prompt_tokens_details"] = {"cached_tokens": meta["cachedContentTokenCount"]}
        return _chunk(delta, finish.get(reason, reason), usage)
