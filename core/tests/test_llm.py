import asyncio
import json
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest

from ruojing.llm import (
    LLMError, OpenAICompatible, SYSTEM_CACHE_SPLIT, _context_error, _retry_after, _retry_hint, apply_cache_policy, cache_creation_tokens,
    cached_tokens, tracked_chat
)


def event(delta=None, finish=None, index=0):
    return "data: " + json.dumps({"choices": [{"index": index, "delta": delta or {}, "finish_reason": finish}]}) + "\n\n"


def client(monkeypatch, responses, *, retries=0, stream_retries=0, model="test", rate_retries=None):
    requests = []
    real_client = httpx.AsyncClient

    def handler(request):
        requests.append(json.loads(request.content))
        return responses.pop(0)

    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: real_client(transport=transport, **kwargs))
    # 限流与过载有独立预算；未指定时沿用请求重试次数，保持既有用例的含义。
    return OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": model}, retries=retries,
                            stream_retries=stream_retries,
                            rate_retries=retries if rate_retries is None else rate_retries), requests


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
    (403, {}, '{"error":{"type":"authentication_failed","message":"access denied"}}', "model_error"),
    (400, {}, '{"error":{"code":"context_length_exceeded"}}', "context_limit"),
    (429, {"Retry-After": "400"}, "", "rate_limited"),
    (500, {"Retry-After": "120"}, "", "model_error"),
])
def test_permanent_errors_and_long_server_wait_do_not_retry(monkeypatch, status, headers, body, code):
    model, requests = client(monkeypatch, [httpx.Response(status, headers=headers, text=body)], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == code and len(requests) == 1
    assert caught.value.status == status
    assert caught.value.rejected is (status in {400, 401, 403})


def test_rate_limits_wait_longer_on_their_own_budget(monkeypatch, no_sleep):
    # 分钟级限流：普通请求重试已关闭时仍按独立预算等待，退避从 10 秒起翻倍并带抖动。
    responses = [httpx.Response(429), httpx.Response(529), httpx.Response(503, headers={"Retry-After": "200"}),
                 httpx.Response(200, text=event({"content": "ok"}, "stop"))]
    model, requests = client(monkeypatch, responses, retries=0, rate_retries=3)
    events = []
    result = asyncio.run(model.chat([], on_retry=events.append))
    assert result.content == "ok" and result.retries == 3 and len(requests) == 4
    assert 7 <= no_sleep[0] <= 13 and 14 <= no_sleep[1] <= 26 and no_sleep[2] == 200
    assert [item["kind"] for item in events] == ["rate_limit"] * 3
    assert events[0]["max_retries"] == 3 and "429" in events[0]["reason"]


def test_exhausted_rate_limit_budget_reports_its_own_code(monkeypatch, no_sleep):
    # 限流耗尽与一般故障分开：运行层据此暂停而不是判任务失败。
    model, requests = client(monkeypatch, [httpx.Response(429) for _ in range(3)], retries=5, rate_retries=2)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([], on_retry=lambda data: None))
    assert caught.value.code == "rate_limited" and len(requests) == 3


def test_callers_that_cannot_report_waiting_keep_the_short_request_budget(monkeypatch, no_sleep):
    # 工具内与画布等调用外层有自己的超时：限流按普通请求预算快速给出明确错误。
    model, requests = client(monkeypatch, [httpx.Response(429) for _ in range(2)], retries=1, rate_retries=6)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "rate_limited" and len(requests) == 2 and no_sleep[0] < 3


def test_other_server_errors_do_not_use_the_rate_limit_budget(monkeypatch, no_sleep):
    model, requests = client(monkeypatch, [httpx.Response(500), httpx.Response(500)], retries=1, rate_retries=6)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "model_error" and len(requests) == 2


def test_truncation_recovery_may_exceed_the_normal_output_cap_but_not_the_model_table(monkeypatch):
    responses = [httpx.Response(200, text=event({"content": "ok"}, "stop")) for _ in range(4)]
    model, requests = client(monkeypatch, responses)
    config = {"base_url": "http://localhost/v1", "model": "test", "max_tokens": 8192, "truncation_max_tokens": 32768}
    model._config = lambda: config
    asyncio.run(model.chat([], max_tokens=20000))
    asyncio.run(model.chat([], max_tokens=20000, escalate_output=True))
    asyncio.run(model.chat([], max_tokens=99999, escalate_output=True))
    config["model_limits"] = [{"pattern": "test", "max_output": 12000}]
    asyncio.run(model.chat([], max_tokens=20000, escalate_output=True))
    assert [request["max_tokens"] for request in requests] == [8192, 20000, 32768, 12000]


class BrokenStream(httpx.AsyncByteStream):
    async def __aiter__(self):
        yield event({"content": "部分结果"}).encode()
        raise httpx.ReadError("disconnected")


def test_partial_transport_failure_without_stream_budget_fails_without_tools(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(200, stream=BrokenStream())], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "incomplete_stream" and len(requests) == 1
    assert caught.value.connection_interrupted


@pytest.mark.parametrize("fault,pauses", [
    (httpx.ConnectTimeout("connect"), True), (httpx.ReadError("read"), True),
    (httpx.RemoteProtocolError("disconnected"), True), (httpx.UnsupportedProtocol("bad URL"), False),
    (httpx.Response(504), True), (httpx.Response(520), True), (httpx.Response(401), False), (httpx.Response(500), False),
    (httpx.Response(200, text="data: invalid JSON\n\n"), False),
])
def test_exhausted_connection_error_classification(monkeypatch, fault, pauses):
    async def request():
        def respond(_):
            if isinstance(fault, Exception):
                raise fault
            return fault
        model = OpenAICompatible(lambda: {"base_url": "http://localhost/v1", "model": "test"}, retries=0)
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(model, "_client", lambda: client)
            with pytest.raises(LLMError) as caught:
                await model.chat([])
        assert caught.value.connection_interrupted is pauses
    asyncio.run(request())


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
    (403, '{"error":{"type":"billing_error","message":"The available quota is insufficient. Please contact the site administrator."}}'),
    (429, '{"error":{"code":"1113","message":"您的账户已欠费，请充值后重试。"}}'),
    (402, '{"error":{"message":"Insufficient Balance"}}'),
    (403, '{"error":{"type":"authentication_failed","message":"403 insufficient balance"}}'),
])
def test_exhausted_quota_is_not_retried(monkeypatch, status, body):
    model, requests = client(monkeypatch, [httpx.Response(status, text=body)], retries=3)
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "quota_exceeded" and len(requests) == 1
    assert caught.value.status == status and caught.value.rejected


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
    instances = []
    real_client = httpx.AsyncClient

    def make(**kwargs):
        created.append(kwargs)
        ok = lambda request: httpx.Response(200, text=event({"content": "ok"}, "stop"))
        instance = real_client(transport=httpx.MockTransport(ok), **kwargs)
        instances.append(instance)
        return instance

    monkeypatch.setattr(httpx, "AsyncClient", make)
    config = {"base_url": "http://localhost/v1", "model": "test"}
    model = OpenAICompatible(lambda: config, retries=0)

    async def main():
        await asyncio.gather(model.chat([]), model.chat([]))
        config["use_environment_proxy"] = False
        await model.chat([])
        config["use_environment_proxy"] = True
        await model.chat([])
        await model.aclose()
        assert all(instance.is_closed for instance in instances)
        await model.chat([])  # 关闭后按需重建
        await model.aclose()

    asyncio.run(main())
    assert [kwargs["trust_env"] for kwargs in created] == [True, False, True]


def test_empty_stream_can_retry_before_any_output(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(200, text="data: [DONE]\n\n"),
                                          httpx.Response(200, text=event({"content": "ok"}, "stop"))], retries=1)

    async def sleep(_):
        pass

    monkeypatch.setattr(asyncio, "sleep", sleep)
    assert asyncio.run(model.chat([])).content == "ok"
    assert len(requests) == 2


def test_cancelling_backoff_does_not_start_another_request(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(503),
        httpx.Response(200, text=event({"content": "ok"}, "stop"))], retries=3)

    async def main():
        scheduled = asyncio.Event()
        paused, concurrent = {}, {}
        runner = asyncio.create_task(tracked_chat(paused, model, [{"role": "system", "content": "one"}],
                                                   on_retry=lambda data: scheduled.set()))
        await scheduled.wait()
        await tracked_chat(concurrent, model, [{"role": "system", "content": "two"}])
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner
        assert len(requests) == 2 and paused["network_attempts"] == concurrent["network_attempts"] == 1
        hashes, other = paused["prompt_fingerprints"], concurrent["prompt_fingerprints"]
        assert hashes["system"] != other["system"] and hashes["model"] == other["model"] and hashes["tools"] == other["tools"]

    asyncio.run(main())


def test_reasoning_content_is_collected_but_not_streamed_as_text(monkeypatch):
    stream = event({"reasoning_content": "先读文件"}) + event({"reasoning_content": "再修改"})
    stream += event({"content": "", "tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": "{}"}}]}, "tool_calls")
    model, _ = client(monkeypatch, [httpx.Response(200, text=stream)])
    deltas = []
    result = asyncio.run(model.chat([], on_delta=deltas.append))
    assert result.reasoning == "先读文件再修改" and result.content == "" and deltas == []
    assert result.tool_calls[0].name == "read_file"


@pytest.mark.parametrize("usage,expected", [
    ({"prompt_tokens": 100, "prompt_cache_hit_tokens": 80, "prompt_cache_miss_tokens": 20}, 80),  # DeepSeek
    ({"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 64}}, 64),  # OpenAI / DashScope
    ({"prompt_tokens": 100, "cached_tokens": 32}, 32),  # 早期 Moonshot
    ({"prompt_tokens": 100, "prompt_tokens_details": None}, None),
    ({"prompt_tokens": 100, "prompt_cache_hit_tokens": -1}, None),
])
def test_cached_tokens_across_vendor_usage_shapes(usage, expected):
    assert cached_tokens(usage) == expected


@pytest.mark.parametrize("empty", [event(finish="stop"), event({"content": " \n"}, "stop"),
                                   event({"reasoning_content": "只想不答"}) + event(finish="stop")])
def test_empty_stop_response_is_resampled_then_reported(monkeypatch, no_sleep, empty):
    responses = [httpx.Response(200, text=empty), httpx.Response(200, text=event({"content": "ok"}, "stop"))]
    model, requests = client(monkeypatch, responses, retries=1)
    assert asyncio.run(model.chat([])).content == "ok" and len(requests) == 2
    responses.extend(httpx.Response(200, text=empty) for _ in range(2))
    with pytest.raises(LLMError) as caught:
        asyncio.run(model.chat([]))
    assert caught.value.code == "empty_response" and len(requests) == 4


DASHSCOPE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
CACHE_MESSAGES = [
    {"role": "system", "content": f"稳定角色说明{SYSTEM_CACHE_SPLIT}动态项目上下文"},
    {"role": "user", "content": "初始任务"},
    {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "read_file", "arguments": "{}"}}]},
    {"role": "tool", "tool_call_id": "c1", "content": "文件内容"},
]
CACHE_TOOLS = [{"type": "function", "function": {"name": "read_file"}}, {"type": "function", "function": {"name": "write_file"}}]


def test_explicit_cache_marks_stable_system_and_tail_for_whitelisted_qwen():
    for model in ("qwen-plus", "qwen3.6-plus", "qwen3.7-plus-2026-05-26"):
        messages, tools = apply_cache_policy(CACHE_MESSAGES, CACHE_TOOLS, base_url=DASHSCOPE, model=model, enabled=True)
        # 百炼忽略 tools 上的标记，工具定义随 System 一起缓存
        assert tools is CACHE_TOOLS
        assert messages[0]["content"] == [
            {"type": "text", "text": "稳定角色说明", "cache_control": {"type": "ephemeral"}},
            {"type": "text", "text": "动态项目上下文"},
        ]
        assert messages[-1]["content"] == [{"type": "text", "text": "文件内容", "cache_control": {"type": "ephemeral"}}]
        assert sum("cache_control" in part for m in messages if isinstance(m["content"], list) for part in m["content"]) == 2
    # 原始消息未被修改
    assert isinstance(CACHE_MESSAGES[0]["content"], str) and isinstance(CACHE_MESSAGES[-1]["content"], str)
    messages, _ = apply_cache_policy(CACHE_MESSAGES, None, base_url="https://openrouter.ai/api/v1",
                                     model="anthropic/claude-sonnet-4", enabled=True)
    assert messages[0]["content"][0]["cache_control"] == {"type": "ephemeral"}


@pytest.mark.parametrize("base_url,model,enabled", [
    (DASHSCOPE, "qwen-plus", False),               # 默认关闭：保持隐式缓存
    (DASHSCOPE, "deepseek-v4-pro", True),          # 百炼托管的第三方模型不在白名单
    (DASHSCOPE, "kimi-k2.5", True),
    (DASHSCOPE, "glm-5.1", True),
    (DASHSCOPE, "qwen-max", True),                 # 文档未列出的千问模型
    ("https://api.openai.com/v1", "gpt-4o", True),
    ("https://api.deepseek.com/v1", "deepseek-chat", True),
    ("https://openrouter.ai/api/v1", "qwen/qwen-plus", True),
])
def test_cache_split_marker_is_removed_without_explicit_cache(base_url, model, enabled):
    messages, tools = apply_cache_policy(CACHE_MESSAGES, CACHE_TOOLS, base_url=base_url, model=model, enabled=enabled)
    assert tools is CACHE_TOOLS
    assert messages[0]["content"] == "稳定角色说明\n\n动态项目上下文"
    assert messages[1:] == CACHE_MESSAGES[1:]
    assert not any(SYSTEM_CACHE_SPLIT in str(m["content"]) for m in messages)


def test_explicit_cache_setting_controls_request_body(monkeypatch):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))] * 2)
    model._config = lambda: {"base_url": DASHSCOPE, "api_key": "k", "model": "qwen-plus"}
    asyncio.run(model.chat([dict(m) for m in CACHE_MESSAGES[:2]]))
    model._config = lambda: {"base_url": DASHSCOPE, "api_key": "k", "model": "qwen-plus", "explicit_cache": True}
    asyncio.run(model.chat([dict(m) for m in CACHE_MESSAGES[:2]]))
    plain, cached = (r["messages"] for r in requests)
    assert plain[0]["content"] == "稳定角色说明\n\n动态项目上下文" and plain[1]["content"] == "初始任务"
    assert cached[0]["content"][0]["cache_control"] == {"type": "ephemeral"}
    # 只有 system + user 的一次性请求不在尾部写缓存
    assert cached[1]["content"] == "初始任务"


@pytest.mark.parametrize("usage,expected", [
    ({"prompt_tokens": 2000, "prompt_tokens_details": {"cached_tokens": 0, "cache_creation_input_tokens": 1500}}, 1500),
    ({"input_tokens": 2000, "cache_creation_input_tokens": 1200}, 1200),
    ({"prompt_tokens": 100, "prompt_tokens_details": {"cached_tokens": 64}}, None),
])
def test_cache_creation_tokens_usage_shapes(usage, expected):
    assert cache_creation_tokens(usage) == expected
