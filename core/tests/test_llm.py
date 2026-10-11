import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from ruojing.llm import LLMError, OpenAICompatible, _retry_after


def event(delta=None, finish=None, index=0):
    return "data: " + json.dumps({"choices": [{"index": index, "delta": delta or {}, "finish_reason": finish}]}) + "\n\n"


def client(monkeypatch, responses, *, retries=0):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(json.loads(request.content))
        return responses.pop(0)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    return OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": "test"}, retries=retries), requests


def test_fragmented_tool_calls_usage_and_multiline_sse(monkeypatch):
    stream = event({"content": "忽略另一个候选"}, index=1)
    stream += event({"content": "开始", "tool_calls": [{"index": 0, "id": "call_a", "function": {"name": "read_file", "arguments": '{"path":'}}]})
    stream += event({"tool_calls": [{"index": 0, "function": {"arguments": '"a.js"}'}}]}, "tool_calls")
    stream += 'data: {"choices": [],\ndata: "usage": {"prompt_tokens": 123, "completion_tokens": 45}}\n\ndata: [DONE]\n\n'
    model, requests = client(monkeypatch, [httpx.Response(200, text=stream)])
    deltas = []
    result = asyncio.run(model.chat([], on_delta=deltas.append))
    assert result.content == "开始" and deltas == ["开始"]
    assert result.tool_calls[0].arguments == '{"path":"a.js"}'
    assert result.tool_calls[0].id == "call_a"
    assert result.usage == {"prompt_tokens": 123, "completion_tokens": 45}
    assert len(requests) == 1


def test_auxiliary_request_output_limit_does_not_change_main_request(monkeypatch):
    responses = [httpx.Response(200, text=event({"content": "ok"}, "stop")) for _ in range(3)]
    model, requests = client(monkeypatch, responses)
    asyncio.run(model.chat([], max_tokens=2048))
    asyncio.run(model.chat([]))
    asyncio.run(model.chat([], max_tokens=99999))
    assert [request["max_tokens"] for request in requests] == [2048, 8192, 8192]
    assert all("tools" not in request for request in requests)


@pytest.mark.parametrize("suffix", ["", "data: [DONE]\n\n"])
def test_silent_eof_or_done_without_finish_never_returns_partial_tools(monkeypatch, suffix):
    stream = event({"tool_calls": [{"index": 0, "id": "x", "function": {"name": "write_file", "arguments": '{}'}}]}) + suffix
    model, requests = client(monkeypatch, [httpx.Response(200, text=stream)], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "incomplete_stream"
    assert len(requests) == 1


@pytest.mark.parametrize("stream", [
    'data: broken-json\n\n',
    'data: {"error": {"message": "provider error"}}\n\n',
    'data: {"choices": [5]}\n\n',
    event(finish="unexpected"),
    event(finish="tool_calls"),
    event({"tool_calls": [{"index": 0, "function": {"name": "write_file"}}]}, "tool_calls"),
])
def test_invalid_protocol_is_a_model_error_without_retry(monkeypatch, stream):
    model, requests = client(monkeypatch, [httpx.Response(200, text=stream)], retries=3)
    with pytest.raises(LLMError):
        asyncio.run(model.chat([]))
    assert len(requests) == 1


def test_retry_after_is_observable_and_preserves_the_request(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(429, headers={"Retry-After": "7"}),
                                          httpx.Response(200, text=event({"content": "完成"}, "stop"))], retries=2)
    waits, events = [], []

    async def sleep(delay):
        assert events[-1]["delay_seconds"] == delay
        waits.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    result = asyncio.run(model.chat([{"role": "user", "content": "test"}], on_retry=events.append))
    assert waits == [7]
    assert events[0]["attempt"] == 1 and result.retries == 1
    assert requests[0] == requests[1]


def test_retry_after_date_and_invalid_values():
    date = format_datetime(datetime.now(timezone.utc) + timedelta(seconds=20), usegmt=True)
    assert 18 <= _retry_after(date) <= 20
    assert _retry_after("-1") is None
    assert _retry_after("NaN") is None
    assert _retry_after("0") == 0


@pytest.mark.parametrize("status,headers,body,code", [
    (401, {}, "invalid key", "model_error"),
    (400, {}, '{"error":{"code":"context_length_exceeded"}}', "context_limit"),
    (429, {"Retry-After": "120"}, "", "model_error"),
])
def test_permanent_errors_and_long_server_wait_do_not_retry(monkeypatch, status, headers, body, code):
    model, requests = client(monkeypatch, [httpx.Response(status, headers=headers, text=body)], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == code and len(requests) == 1


def test_partial_transport_failure_is_not_replayed(monkeypatch):
    class BrokenStream(httpx.AsyncByteStream):
        async def __aiter__(self):
            yield event({"content": "部分结果"}).encode()
            raise httpx.ReadError("disconnected")

    model, requests = client(monkeypatch, [httpx.Response(200, stream=BrokenStream())], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "incomplete_stream" and len(requests) == 1


def test_empty_stream_can_retry_before_any_output(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(200, text="data: [DONE]\n\n"),
                                          httpx.Response(200, text=event({"content": "ok"}, "stop"))], retries=1)

    async def sleep(_):
        pass

    monkeypatch.setattr(asyncio, "sleep", sleep)
    assert asyncio.run(model.chat([])).content == "ok"
    assert len(requests) == 2


def test_cancelling_backoff_does_not_start_another_request(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(503)], retries=3)

    async def main():
        scheduled = asyncio.Event()
        runner = asyncio.create_task(model.chat([], on_retry=lambda data: scheduled.set()))
        await scheduled.wait()
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner
        assert len(requests) == 1

    asyncio.run(main())
