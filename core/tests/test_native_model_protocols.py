import asyncio
import json

import httpx
import pytest

from ruojing.llm import LLMError, OpenAICompatible
from ruojing.model_api import _service_url
from ruojing.model_policy import connection_config
from ruojing.model_protocols import chat_url
from test_api import client


def sse(*events):
    return httpx.Response(200, text="".join("data: " + json.dumps(event) + "\n\n" for event in events))


def anthropic_text():
    return sse({"type": "message_start", "message": {"usage": {"input_tokens": 9}}},
               {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": "OK"}},
               {"type": "message_delta", "delta": {"stop_reason": "end_turn"}, "usage": {"output_tokens": 2}},
               {"type": "message_stop"})


def google_text():
    return sse({"candidates": [{"content": {"parts": [{"text": "OK"}]}, "finishReason": "STOP"}],
                "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 2, "totalTokenCount": 11}})


@pytest.mark.parametrize("protocol", ["anthropic", "google"])
def test_native_chat_tool_round_trip(protocol, monkeypatch):
    signed = {"functionCall": {"name": "lookup", "args": {"item": "x"}}, "thoughtSignature": "opaque-signature"}
    if protocol == "anthropic":
        tools_response = sse(
            {"type": "message_start", "message": {"usage": {"input_tokens": 4, "cache_read_input_tokens": 3,
                                                            "cache_creation_input_tokens": 2}}},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "tool_use", "id": "tool_1",
                                                                           "name": "lookup", "input": {}}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '{"item":'}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "input_json_delta", "partial_json": '"x"}'}},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}, "usage": {"output_tokens": 2}},
            {"type": "message_stop"})
        replies = [tools_response, anthropic_text()]
    else:
        replies = [sse({"candidates": [{"content": {"parts": [signed]}, "finishReason": "STOP"}],
                         "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 1, "thoughtsTokenCount": 1}}),
                   google_text()]
    requests, deltas, calls = [], [], []
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": [
        {"type": "text", "text": "question"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}]
    tools = [{"type": "function", "function": {"name": "lookup", "description": "Find an item",
              "parameters": {"type": "object", "properties": {"item": {"type": "string"}}}}}]
    def handle(request):
        requests.append(request)
        return replies.pop(0)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            config = {"base_url": "https://example.test/v1", "api_key": "private", "model": "test", "protocol": protocol}
            model = OpenAICompatible(lambda: config, retries=0, stream_retries=0)
            monkeypatch.setattr(model, "_client", lambda: http)
            result = await model.chat(messages, tools, on_tool_call=lambda call, index: calls.append((index, call.name)))
            assert result.finish_reason == "tool_calls" and calls == [(0, "lookup")]
            assert (result.usage["prompt_tokens"], result.usage["completion_tokens"]) == (9, 2)
            call, = result.tool_calls
            assert json.loads(call.arguments) == {"item": "x"}
            messages.extend([{"role": "assistant", "content": None, "_native_history": result.native_history,
                              "tool_calls": [{"id": call.id, "type": "function", "function": {
                                  "name": call.name, "arguments": call.arguments}}]},
                             {"role": "tool", "tool_call_id": call.id, "content": "found"}])
            result = await model.chat(messages, tools, on_delta=deltas.append)
            assert result.content == "OK" and result.finish_reason == "stop" and result.usage["total_tokens"] == 11

    asyncio.run(run())
    first, second = (json.loads(r.content) for r in requests)
    assert deltas == ["OK"] and "authorization" not in requests[0].headers
    if protocol == "anthropic":
        assert requests[0].url.path == "/v1/messages" and requests[0].headers["x-api-key"] == "private"
        assert requests[0].headers["anthropic-version"] == "2023-06-01"
        assert first["system"][0]["text"] == "rules" and first["tools"][0]["input_schema"] == tools[0]["function"]["parameters"]
        assert first["messages"][0]["content"][1]["source"]["media_type"] == "image/png"
        assert second["messages"][-1]["content"] == [{"type": "tool_result", "tool_use_id": "tool_1", "content": "found"}]
    else:
        assert requests[0].url.path == "/v1/models/test:streamGenerateContent" and requests[0].url.params["alt"] == "sse"
        assert requests[0].headers["x-goog-api-key"] == "private"
        assert first["systemInstruction"]["parts"][0]["text"] == "rules"
        assert first["tools"][0]["functionDeclarations"][0]["parametersJsonSchema"] == tools[0]["function"]["parameters"]
        assert first["contents"][0]["parts"][1]["inlineData"] == {"mimeType": "image/png", "data": "AA=="}
        assert second["contents"][-2] == {"role": "model", "parts": [signed]}
        assert second["contents"][-1]["parts"][0]["functionResponse"] == {"name": "lookup", "response": {"result": "found"}}


@pytest.mark.parametrize("protocol", ["google", "anthropic"])
def test_settings_discovery_and_unsaved_connection_test(protocol, tmp_path, monkeypatch):
    requests = []
    def handle(request):
        requests.append(request)
        if request.method == "GET":
            payload = {"data": [{"id": "offered"}]} if protocol == "anthropic" else {"models": [
                {"name": "models/embed", "supportedGenerationMethods": ["embedContent"]},
                {"name": "models/offered", "supportedGenerationMethods": ["generateContent"]}]}
            return httpx.Response(200, json=payload)
        return google_text() if protocol == "google" else anthropic_text()
    create_client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: create_client(transport=httpx.MockTransport(handle), **kw))
    with client(tmp_path, monkeypatch) as http:
        cfg = {"base_url": "https://test.invalid/v1", "model": "offered", "api_key": "test-secret"}
        assert http.put("/api/settings", json={"llm": cfg}).status_code == 200
        assert http.post("/api/settings/model/test", json={**cfg, "api_key": "***", "protocol": protocol}).json()["ok"]
        assert http.get("/api/settings").json()["llm"]["protocol"] == "openai"
        assert http.put("/api/settings", json={"llm": {"protocol": protocol}}).status_code == 200
        assert http.get("/api/settings/models").json()["models"] == ["offered"]
        for request in requests:
            assert request.headers["x-api-key" if protocol == "anthropic" else "x-goog-api-key"] == "test-secret"
        settings = {**cfg, "protocol": protocol, "expert_connections": [{"role": "qa", **cfg}]}
        assert connection_config(settings, "llm.expert_connections.qa")["protocol"] == "openai"


@pytest.mark.parametrize("base, protocol, expected", [
    ("https://api.anthropic.com", "anthropic", "https://api.anthropic.com/v1/messages"),
    ("https://api.anthropic.com/", "anthropic", "https://api.anthropic.com/v1/messages"),
    ("https://api.anthropic.com/v1/", "anthropic", "https://api.anthropic.com/v1/messages"),
    ("https://relay.test/anthropic", "anthropic", "https://relay.test/anthropic/v1/messages"),
    ("https://relay.test/api/v2", "anthropic", "https://relay.test/api/v2/messages"),
    # 其他协议的版本段各家不同（/v4、/v1beta、/compatible-mode/v1），不做推断。
    ("https://open.bigmodel.cn/api/paas/v4", "openai", "https://open.bigmodel.cn/api/paas/v4/chat/completions"),
    ("https://example.test", "openai_responses", "https://example.test/responses"),
])
def test_anthropic_base_url_gets_missing_version(base, protocol, expected):
    assert chat_url(base, protocol, "test") == expected


def test_anthropic_model_list_gets_missing_version():
    assert _service_url("https://api.anthropic.com", "anthropic")[0] == "https://api.anthropic.com/v1/models"
    assert _service_url("https://example.test", "openai")[0] == "https://example.test/models"


def test_interrupted_anthropic_stream_does_not_complete_tool_call(monkeypatch):
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: sse(
            {"type": "content_block_start", "index": 0, "content_block": {
                "type": "tool_use", "id": "unfinished", "name": "lookup", "input": {}}},
            {"type": "message_delta", "delta": {"stop_reason": "tool_use"}}))) as http:
            model = OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": "test", "protocol": "anthropic"},
                                     retries=0, stream_retries=0)
            monkeypatch.setattr(model, "_client", lambda: http)
            with pytest.raises(LLMError) as error:
                await model.chat([{"role": "user", "content": "hello"}])
            assert error.value.code == "incomplete_stream"
    asyncio.run(run())


def test_openai_responses_stateless_tool_turn_with_encrypted_reasoning(monkeypatch):
    reasoning = {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": "opaque-reasoning"}
    call = {"type": "function_call", "call_id": "call_1", "name": "lookup", "arguments": '{"item":"x"}', "id": "fc_1"}
    other = {**call, "id": "fc_2", "call_id": "call_2", "arguments": '{"item":"y"}'}
    message = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]}
    usage = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15, "input_tokens_details": {"cached_tokens": 4}}
    responses = [
        sse({"type": "response.output_item.added", "output_index": 1, "item": {**call, "arguments": ""}},
            {"type": "response.output_item.added", "output_index": 2, "item": {**other, "arguments": ""}},
            {"type": "response.output_item.done", "output_index": 2, "item": other},
            {"type": "response.output_item.done", "output_index": 1, "item": call},
            {"type": "response.completed", "response": {"output": [reasoning, call, other], "usage": usage}}),
        sse({"type": "response.output_text.delta", "output_index": 0, "delta": "O"},
            {"type": "response.completed", "response": {"output": [message], "usage": usage}}),
    ]
    requests = []
    def handle(request):
        assert request.url.path == "/v1/responses" and request.headers["Authorization"] == "Bearer secret"
        requests.append(json.loads(request.content))
        return responses.pop(0)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as http:
            model = OpenAICompatible(lambda: {"base_url": "https://example.test/v1", "model": "gpt-5",
                "api_key": "secret", "protocol": "openai_responses"})
            monkeypatch.setattr(model, "_client", lambda: http)
            messages = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}}]}]
            tools = [{"type": "function", "function": {"name": "lookup", "parameters": {"type": "object"}}}]
            completed = []
            result = await model.chat(messages, tools, on_tool_call=lambda tool, index: completed.append((index, tool.arguments)))
            assert result.finish_reason == "tool_calls" and len(result.tool_calls) == 2
            assert completed == [(0, call["arguments"]), (1, other["arguments"])]
            assert result.tool_calls[0].arguments == call["arguments"] and result.tool_calls[0].id == "call_1"
            assert result.usage["prompt_tokens_details"]["cached_tokens"] == 4
            messages.extend([{"role": "assistant", "_native_history": result.native_history},
                             {"role": "tool", "tool_call_id": "call_1", "content": "result"},
                             {"role": "tool", "tool_call_id": "call_2", "content": "second result"}])
            deltas = []
            result = await model.chat(messages, tools, on_delta=deltas.append)
            assert result.content == "OK" and deltas == ["O", "K"]
    asyncio.run(run())
    first, second = requests
    assert first["store"] is False and first["max_output_tokens"] > 0 and "temperature" not in first
    assert first["tools"][0]["name"] == "lookup" and first["tools"][0]["strict"] is False
    assert first["input"][0]["content"][0]["type"] == "input_image"
    assert second["input"][1:] == [reasoning, call, other, {"type": "function_call_output", "call_id": "call_1", "output": "result"},
                                   {"type": "function_call_output", "call_id": "call_2", "output": "second result"}]
