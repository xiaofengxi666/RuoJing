import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from ruojing.llm import LLMError, OpenAICompatible, _context_error, _retry_after, _retry_hint


def event(delta=None, finish=None, index=0):
    return "data: " + json.dumps({"choices": [{"index": index, "delta": delta or {}, "finish_reason": finish}]}) + "\n\n"


def client(monkeypatch, responses, *, retries=0, stream_retries=0, model="test"):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(json.loads(request.content))
        return responses.pop(0)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    return OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": model}, retries=retries,
                            stream_retries=stream_retries), requests


@pytest.fixture
def no_sleep(monkeypatch):
    waits = []

    async def sleep(delay):
        waits.append(delay)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    return waits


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


class BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield event({"content": "部分结果"}).encode()
        raise httpx.ReadError("disconnected")


def test_partial_transport_failure_without_stream_budget_fails_without_tools(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(200, stream=BrokenStream())], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "incomplete_stream" and len(requests) == 1


@pytest.mark.parametrize("broken", [
    lambda: httpx.Response(200, stream=BrokenStream()),
    lambda: httpx.Response(200, text=event({"content": "部分结果"})),  # 缺少结束标记
    lambda: httpx.Response(200, text=event({"content": "部分结果"}) + 'data: {"error": {"message": "overloaded"}}\n\n'),
    lambda: httpx.Response(200, text=event({"content": "部分结果"}, "network_error")),  # GLM
])
def test_interrupted_stream_is_resampled_and_ui_told_to_drop_partial_text(monkeypatch, no_sleep, broken):
    # 工具只在完整响应后执行，所以整段重新采样是安全的；请求重试预算不受影响。
    model, requests = client(monkeypatch, [broken(), httpx.Response(200, text=event({"content": "完整结果"}, "stop"))],
                             retries=0, stream_retries=2)
    deltas, events = [], []
    result = asyncio.run(model.chat([{"role": "user", "content": "x"}], on_delta=deltas.append, on_retry=events.append))
    assert result.content == "完整结果" and result.retries == 1
    assert deltas == ["部分结果", "完整结果"]
    assert events[0]["kind"] == "stream" and events[0]["reset"] is True
    assert events[0]["attempt"] == 1 and events[0]["max_retries"] == 2
    assert requests[0] == requests[1]


def test_stream_retry_budget_is_separate_and_keeps_the_failure_code(monkeypatch, no_sleep):
    responses = [httpx.Response(503), *[httpx.Response(200, stream=BrokenStream()) for _ in range(3)]]
    model, requests = client(monkeypatch, responses, retries=1, stream_retries=2)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "incomplete_stream" and len(requests) == 4


@pytest.mark.parametrize("status,body", [
    (429, '{"error":{"code":"insufficient_quota","message":"You exceeded your current quota"}}'),
    (429, '{"error":{"code":"1113","message":"您的账户已欠费，请充值后重试。"}}'),
    (402, '{"error":{"message":"Insufficient Balance"}}'),
])
def test_exhausted_quota_is_not_retried(monkeypatch, status, body):
    model, requests = client(monkeypatch, [httpx.Response(status, text=body)], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "quota_exceeded" and len(requests) == 1


def test_rate_limit_quota_wording_still_retries(monkeypatch, no_sleep):
    # DashScope 的限流错误码里也有 Quota 字样，不能当成余额耗尽。
    model, requests = client(monkeypatch, [httpx.Response(429, text='{"code":"Throttling.RateQuota"}'),
                                          httpx.Response(200, text=event({"content": "ok"}, "stop"))], retries=1)
    assert asyncio.run(model.chat([])).content == "ok" and len(requests) == 2


def test_retry_delay_from_millisecond_header_decimal_and_body():
    assert _retry_after("1.5") == 1.5
    assert _retry_hint(httpx.Headers({"retry-after-ms": "250", "retry-after": "9"}), "") == 0.25
    assert _retry_hint(httpx.Headers({}), "Rate limit reached. Please try again in 11.054s.") == 11.054
    assert _retry_hint(httpx.Headers({}), "please retry after 300ms") == 0.3
    assert _retry_hint(httpx.Headers({}), "busy") is None


@pytest.mark.parametrize("text", [
    "<400> InternalError.Algo.InvalidParameter: Range of input length should be [1, 129024]",
    "Invalid request: Your request exceeded model token limit: 8192",
    "This model's maximum context length is 65536 tokens.",
])
def test_vendor_context_limit_messages(text):
    assert _context_error(text)


def test_glm_sensitive_finish_is_content_filter(monkeypatch):
    model, _ = client(monkeypatch, [httpx.Response(200, text=event({"content": "x"}, "sensitive"))])
    assert asyncio.run(model.chat([])).finish_reason == "content_filter"


def test_repeated_names_and_missing_indexes_in_tool_call_chunks(monkeypatch):
    stream = event({"tool_calls": [{"id": "a", "function": {"name": "read_file", "arguments": '{"path":'}}]})
    stream += event({"tool_calls": [{"function": {"name": "read_file", "arguments": '"a.js"}'}}]})
    stream += event({"tool_calls": [{"id": "b", "function": {"name": "read_file", "arguments": '{"path":"b.js"}'}}]}, "tool_calls")
    model, _ = client(monkeypatch, [httpx.Response(200, text=stream)])
    calls = asyncio.run(model.chat([])).tool_calls
    assert [(c.id, c.name, c.arguments) for c in calls] == [
        ("a", "read_file", '{"path":"a.js"}'), ("b", "read_file", '{"path":"b.js"}')]


@pytest.mark.parametrize("name,reasoning", [("o4-mini", True), ("openai/gpt-5", True), ("gpt-4o", False), ("qwen-plus", False)])
def test_reasoning_models_use_completion_token_limit_without_temperature(monkeypatch, name, reasoning):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))], model=name)
    asyncio.run(model.chat([], max_tokens=1024))
    assert ("max_completion_tokens" in requests[0]) is reasoning
    assert ("max_tokens" in requests[0]) is not reasoning
    assert ("temperature" in requests[0]) is not reasoning


def test_connection_pool_is_reused_within_one_event_loop(monkeypatch):
    created = []
    real_client = httpx.AsyncClient

    def make(**kwargs):
        created.append(kwargs)
        ok = lambda request: httpx.Response(200, text=event({"content": "ok"}, "stop"))
        return real_client(transport=httpx.MockTransport(ok), **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", make)
    model = OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": "test"}, retries=0)

    async def main():
        await asyncio.gather(model.chat([]), model.chat([]))
        await model.chat([])
        await model.aclose()
        await model.chat([])  # 关闭后按需重建
        await model.aclose()

    asyncio.run(main())
    assert len(created) == 2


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
