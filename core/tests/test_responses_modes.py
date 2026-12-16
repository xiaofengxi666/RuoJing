"""Hosted Responses modes, relay compatibility and the settings connection test."""
import asyncio
import json

import httpx
import pytest

from ruojing.llm import LLMError, OpenAICompatible, prompt_cache_session, tracked_chat
from ruojing.model_api import _service_url
from ruojing.runtime.budget import RunTokenBudget
from test_api import client
from test_native_model_protocols import sse
from test_runtime_budgets import expert


RELAY = dict(protocol="openai_responses", base_url="https://api.orange30.top", model="gpt-6.3-astra",
             api_key="fixture", reasoning_effort="persistent")
INVALID = "The request parameters are invalid. Please check the error code and parameter."
ANSWER = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]}


def reject(message=INVALID, status=400, **extra):
    return httpx.Response(status, json={"error": {"type": "invalid_request_error", "message": message, **extra}})


def complete(*items, **metadata):
    return sse({"type": "response.completed", "response": {"output": items,
        "usage": {"input_tokens": 16, "output_tokens": 4}, **metadata}})


def transport(monkeypatch, *responses):
    requests, queue = [], iter(responses)
    real = httpx.AsyncClient

    def handle(request):
        requests.append(request)
        return next(queue)

    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handle), **kw))
    return requests


def test_clock_rejection_then_tool_continuation_shares_budget_and_warns_once(services, monkeypatch, tmp_path):
    svc = services(lambda *_: pytest.fail("use the HTTP adapter"))
    svc.settings.update({"llm": RELAY, "agent": {"status_line": False}})
    tool = {"type": "function_call", "call_id": "list", "name": "list_files", "arguments": "{}"}
    requests = transport(monkeypatch, reject(), complete(tool), complete(ANSWER))
    svc.model = OpenAICompatible(lambda: svc.settings.section("llm"))
    agent = expert(svc, run_id="r_compat")
    agent.ctx.token_budget = RunTokenBudget(tmp_path / "budget", 100000)
    result = asyncio.run(agent.run("list files"))
    assert result.status == "completed" and result.text == "OK"
    assert len(requests) == 3 and all(r.url.path == "/v1/responses" for r in requests)
    assert _service_url(RELAY["base_url"], RELAY["protocol"])[0] == RELAY["base_url"] + "/v1/models"
    native, first, second = [json.loads(r.content) for r in requests]
    assert native["tools"][-1] == {"type": "clock"}
    assert first["input"] == native["input"] and first["tools"] == native["tools"][:-1]
    assert native["max_output_tokens"] == first["max_output_tokens"]
    assert len({r.headers["session_id"] for r in requests}) == 1
    for body in (first, second):
        assert body["reasoning"] == {"effort": "max"} and body["store"] is False
        assert all(t["type"] == "function" for t in body["tools"])
        assert not {"multi_agent", "reasoning_fallback", "reasoning_mode"}.intersection(body)
    assert second["input"][-2] == tool
    output = second["input"][-1]
    assert output["type"] == "function_call_output" and output["call_id"] == "list"
    assert "[本地任务预算]" in output["output"] and "剩余" in output["output"]
    assert [c["network_attempts"] for c in result.model_calls] == [2, 1]
    assert [c["retries"] for c in result.model_calls] == [1, 0]
    for record in result.model_calls:
        assert record["reasoning_effort"] == record["reasoning_fallback"] == "persistent"
        assert record["sent_reasoning_effort"] == "max" and "sent_reasoning_mode" not in record
    assert result.usage["completion_tokens"] == 8
    assert len(agent.ctx.token_budget.data["entries"]) == 2
    assert svc.settings.get("llm.reasoning_effort") == "persistent"
    events = svc.bus.history("r_compat")
    assert len([e for e in events if e["type"] == "tool.started"]) == 1
    notices = [e["data"]["message"] for e in events if e["type"] == "agent.recovery"]
    assert len(notices) == 1 and "最高" in notices[0] and "托管时钟" in notices[0]


def test_ultra_rejection_removes_beta_fields_and_reuses_only_for_same_connection(monkeypatch):
    requests = transport(monkeypatch, reject("Unknown parameter: multi_agent", param="multi_agent"),
                         complete(ANSWER), complete(ANSWER), complete(ANSWER, multi_agent={"enabled": True}),
                         complete({"type": "reasoning_deadline", "id": "rd_1"}, ANSWER))
    cfg = {**RELAY, "reasoning_effort": "ultra"}
    model = OpenAICompatible(lambda: cfg)
    tools = [{"type": "function", "function": {"name": "delegate_task", "parameters": {"type": "object"}}}]
    messages = [{"role": "user", "content": "check"}]
    records = [{}, {}, {}, {}]

    async def run():
        with prompt_cache_session("project", "test", "one"):
            await tracked_chat(records[0], model, messages, tools)
            await tracked_chat(records[1], model.for_connection(cfg), messages)
            await tracked_chat(records[2], model.for_connection({**cfg, "api_key": "other-account"}), messages)
            await tracked_chat(records[3], model, messages, reasoning_effort="persistent")
        await model.aclose()

    asyncio.run(run())
    assert ["OpenAI-Beta" in r.headers for r in requests] == [True, False, False, True, False]
    bodies = [json.loads(r.content) for r in requests]
    assert ["multi_agent" in b for b in bodies] == [True, False, False, True, False]
    assert "delegate_task" in bodies[1]["instructions"] and "instructions" not in bodies[2]
    assert bodies[0]["tools"] == bodies[1]["tools"]
    assert [r.get("reasoning_fallback") for r in records] == ["ultra", "ultra", None, None]
    assert records[2]["reasoning_mode_confirmed"] and records[3]["reasoning_mode_confirmed"]


@pytest.mark.parametrize("status,message,extra", [
    (401, INVALID, {}), (403, INVALID, {}), (400, "maximum context length exceeded", {}),
    (400, "insufficient_quota", {}), (400, "clock: deadline exceeded", {}),
    (400, INVALID, {"param": "input"}), (400, INVALID, {"code": "invalid_image"}),
    (400, "invalid tool schema", {}), (422, "unknown parameter", {"param": "tools[0].parameters"}),
])
def test_other_errors_do_not_change_modes(monkeypatch, status, message, extra):
    requests = transport(monkeypatch, reject(message, status, **extra))
    with pytest.raises(LLMError) as error:
        asyncio.run(OpenAICompatible(lambda: RELAY).chat([]))
    assert error.value.status == status and len(requests) == 1


@pytest.mark.parametrize("host,history", [
    ("api.openai.com", {}), ("8888.name", {}),
    ("api.orange30.top", {"reasoning_deadline": {"type": "reasoning_deadline", "id": "rd_1"}}),
    ("api.orange30.top", {"responses_mode": "persistent", "openai_responses": [{"type": "current_time_reminder"}]}),
])
def test_opaque_rejection_is_specific_to_fresh_orange_requests(monkeypatch, host, history):
    requests = transport(monkeypatch, reject())
    cfg = {**RELAY, "base_url": f"https://{host}/v1"}
    with pytest.raises(LLMError) as error:
        asyncio.run(OpenAICompatible(lambda: cfg).chat([{"role": "user", "content": "go", "_native_history": history}]))
    assert error.value.status == 400 and len(requests) == 1


def test_failed_compatibility_request_does_not_loop_or_poison_future_requests(monkeypatch):
    requests = transport(monkeypatch, reject(), reject(), complete({"type": "reasoning_deadline", "id": "rd_1"}, ANSWER))
    model = OpenAICompatible(lambda: RELAY)

    async def run():
        with pytest.raises(LLMError):
            await model.chat([])
        assert (await model.chat([])).content == "OK"
        await model.aclose()

    asyncio.run(run())
    assert ["experimental" in json.loads(r.content)["reasoning"] for r in requests] == [True, False, True]


def test_compatibility_cache_never_replaces_a_hosted_deadline(monkeypatch):
    deadline = {"type": "reasoning_deadline", "id": "original"}
    requests = transport(monkeypatch, reject(), complete(ANSWER), reject(), complete(ANSWER))
    llm = OpenAICompatible(lambda: RELAY)

    async def run():
        await llm.chat([])
        with pytest.raises(LLMError):
            await llm.chat([{"role": "user", "content": "go", "_native_history": {"reasoning_deadline": deadline}}])
        # Expiry allows the provider to support the mode later without an app restart.
        for key in llm._relay_fallbacks:
            llm._relay_fallbacks[key] = 0
        await llm.chat([])
        await llm.aclose()

    asyncio.run(run())
    first, fallback, resumed, fresh = [json.loads(r.content) for r in requests]
    assert first["reasoning"] == resumed["reasoning"] == fresh["reasoning"]
    assert fallback["reasoning"] == {"effort": "max"}
    assert resumed["input"][0] == deadline


def test_unconfirmed_ultra_does_not_reissue_or_duplicate_tool_calls(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("use the HTTP adapter"))
    svc.settings.update({"llm": {**RELAY, "reasoning_effort": "ultra"}})
    tool = {"type": "function_call", "call_id": "list", "name": "list_files", "arguments": "{}"}
    requests = transport(monkeypatch, complete(tool), complete(ANSWER))
    svc.model = OpenAICompatible(lambda: svc.settings.section("llm"))
    result = asyncio.run(expert(svc, run_id="r_ultra").run("list files"))
    assert result.status == "completed" and result.text == "OK"
    assert len(requests) == 2
    assert all(c["sent_reasoning_mode"] == "ultra" and c["reasoning_mode_confirmed"] is False
               and c["sent_reasoning_effort"] == "max" for c in result.model_calls)
    events = svc.bus.history("r_ultra")
    assert len([e for e in events if e["type"] == "tool.started"]) == 1
    notices = [e["data"]["message"] for e in events if e["type"] == "agent.recovery"]
    assert len(notices) == 1 and "未确认" in notices[0] and "Ultra" in notices[0]


def test_unsaved_connection_test_reports_real_mode_without_disclosing_provider_data(tmp_path, monkeypatch):
    requests = transport(monkeypatch, reject(), complete(ANSWER), complete(ANSWER),
                         complete(ANSWER, multi_agent={"enabled": True}), reject("private-provider-body"))
    with client(tmp_path, monkeypatch) as http:
        path = "/api/settings/model/test"
        result = http.post(path, json=RELAY)
        assert result.status_code == 200 and "托管时钟" in result.json()["notice"]
        ultra = {**RELAY, "reasoning_effort": "ultra"}
        assert "未确认" in http.post(path, json=ultra).json()["notice"]
        confirmed = http.post(path, json=ultra).json()
        assert confirmed["ok"] and "notice" not in confirmed
        failed = http.post(path, json=ultra)
        assert failed.status_code == 400 and "private-provider-body" not in failed.text
        assert http.post(path, json={**RELAY, "protocol": "openai"}).status_code == 422
        assert http.get("/api/settings").json()["llm"]["reasoning_effort"] == "auto"
    assert len(requests) == 5
    assert json.loads(requests[0].content)["tools"] == [{"type": "clock"}]
    assert requests[2].headers["OpenAI-Beta"] == "responses_multi_agent=v1"


def test_benchmark_meter_keeps_requested_mode_and_counts_every_attempt(monkeypatch):
    from ruojing.benchmark import MeteredModel
    from ruojing.harnessdev import BudgetedModel

    requests = transport(monkeypatch, reject(), reject(), reject())
    meter = MeteredModel(dict(RELAY), 5)
    with pytest.raises(LLMError) as error:
        asyncio.run(meter.chat([{"role": "user", "content": "go"}]))
    assert error.value.status == 400 and len(requests) == meter.calls == 1
    assert not meter.client._allow_mode_fallback and not meter.client._relay_fallbacks
    assert "experimental" in json.loads(requests[0].content)["reasoning"]
    assert not BudgetedModel(dict(RELAY), None, "s").provider._allow_mode_fallback
