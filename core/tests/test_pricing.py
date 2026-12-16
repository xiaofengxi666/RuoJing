import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from conftest import call, reply, tool_results
from ruojing.config import Settings
from ruojing.pricing import add_cost, cost_bucket, estimate_call, price_snapshot, summarize_calls
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import JournalError, SessionJournal, rollout_dir
from ruojing.runtime.tools import ToolContext, ToolOutput, ToolRegistry


PRICE = dict(model="example", base_url="https://example.test/v1", currency="CNY",
             input=2, output=8, cache_read=0.5, cache_write=3, source="account agreement")
CALL = dict(status="completed", prompt_tokens=1000, completion_tokens=200,
            cached_tokens=400, cache_creation_tokens=100, pricing=PRICE)


def test_cache_tokens_are_subsets_not_extra_input_and_currencies_stay_separate():
    estimate = estimate_call(CALL)
    assert estimate["amount"] == pytest.approx(0.0031)
    assert estimate["breakdown"] == dict(input=0.001, output=0.0016, cache_read=0.0002, cache_write=0.0003)
    bucket = cost_bucket()
    add_cost(bucket, CALL)
    add_cost(bucket, {**CALL, "pricing": {**PRICE, "currency": "USD"}})
    add_cost(bucket, {**CALL, "pricing": None})
    assert bucket == dict(currencies={c: dict(amount=0.0031, calls=1) for c in ("CNY", "USD")},
                          unpriced_calls=1, reasons={"price_missing": 1})


@pytest.mark.parametrize("patch,reason", [
    ({"pricing": None}, "price_missing"), ({"status": "failed"}, "request_unconfirmed"),
    ({"network_attempts": 2}, "request_unconfirmed"),
    ({"prompt_tokens": None}, "usage_missing"), ({"completion_tokens": True}, "usage_missing"),
    ({"cached_tokens": None}, "cache_usage_missing"), ({"cache_creation_tokens": None}, "cache_usage_missing"),
    ({"cached_tokens": -1}, "usage_invalid"), ({"cache_creation_tokens": 1001}, "usage_invalid"),
    ({"pricing": {**PRICE, "cache_read": None}}, "cache_price_missing"),
])
def test_unknowns_never_become_free(patch, reason):
    result = estimate_call({**CALL, **patch})
    assert result["amount"] is None and result["reason"] == reason


def test_run_cost_summary_reuses_request_price_snapshots():
    summary = summarize_calls([CALL, {**CALL, "status": "interrupted"},
                               {**CALL, "pricing": {**PRICE, "currency": "USD"}}])
    assert summary["currencies"] == {
        "CNY": {"amount": pytest.approx(0.0031), "calls": 1},
        "USD": {"amount": pytest.approx(0.0031), "calls": 1},
    }
    assert summary["unpriced_calls"] == 1
    assert summary["reasons"] == {"request_unconfirmed": 1}


def test_team_persists_derived_cost_summary_with_run_calls(services):
    from ruojing.runtime.team import Team

    svc = services(lambda *_: reply("ok"))
    project_id = svc.storage.create_project("运行费用记录", "web", "2d")["id"]
    team = Team(svc)
    run = dict(id="run-cost", project_id=project_id, usage={"prompt_tokens": 0, "completion_tokens": 0})
    team._add_usage(run, {"prompt_tokens": 1000, "completion_tokens": 200}, "task:build", [CALL])
    assert run["cost_summary"]["currencies"]["CNY"]["amount"] == pytest.approx(0.0031)
    assert run["session_model_calls"]["task:build"] == [CALL]


def test_explicit_free_zero_and_flat_input_pricing():
    assert estimate_call({**CALL, "pricing": {**PRICE, "input": 0, "output": 0, "cache_read": 0, "cache_write": 0}})["amount"] == 0
    flat = {**PRICE, "cache_read": None, "cache_write": None}
    assert estimate_call(dict(status="completed", prompt_tokens=1000, completion_tokens=200, pricing=flat))["amount"] == 0.0036
    assert estimate_call({**CALL, "pricing": flat, "cached_tokens": 0, "cache_creation_tokens": 0})["amount"] == 0.0036


def test_prices_match_exact_endpoint_and_model_and_snapshot_is_independent():
    cfg = dict(base_url=PRICE["base_url"] + "/", model_prices=[deepcopy(PRICE)])
    frozen = price_snapshot(cfg, "example")
    cfg["model_prices"][0]["input"] = 999
    assert frozen == PRICE
    assert price_snapshot(cfg, "EXAMPLE") is None
    assert price_snapshot({**cfg, "base_url": "https://another.test/v1"}, "example") is None


@pytest.mark.parametrize("patch", [dict(input=-1), dict(output=None), dict(input="2"), dict(input=True),
    dict(output=float("nan")), dict(cache_write=float("inf")), dict(currency="usd"), dict(currency="US"),
    dict(base_url="https://u:p@example.test/v1"), dict(base_url="https://example.test/v1?key=secret"),
    dict(base_url="file:///prices"), dict(extra=1)])
def test_invalid_prices_never_replace_valid_settings(tmp_path, patch):
    settings = Settings(tmp_path / "settings.json")
    settings.update({"llm": {"model_prices": [PRICE]}})
    old = settings.path.read_bytes()
    with pytest.raises(ValueError):
        settings.update({"llm": {"model_prices": [{**PRICE, **patch}]}})
    assert settings.path.read_bytes() == old


def test_duplicate_endpoint_model_prices_are_rejected(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    with pytest.raises(ValueError, match="只能"):
        settings.update({"llm": {"model_prices": [PRICE, {**PRICE, "base_url": PRICE["base_url"] + "/"}]}})


def test_budget_response_replay_keeps_original_price_and_request_id(tmp_path):
    requests = []
    replayed = []

    async def chat(*args, **kwargs):
        requests.append(kwargs)
        return reply("saved")

    async def main():
        first, second = {}, {}
        budget = RunTokenBudget(tmp_path, 10000)
        await budget.chat(SimpleNamespace(chat=chat), [], identity="request", max_tokens=1024,
                          accounting=PRICE, on_accounting=first.update, on_replay=lambda: replayed.append("first"))
        recovered = RunTokenBudget(tmp_path, 10000)
        await recovered.chat(SimpleNamespace(chat=chat), [], identity="request", max_tokens=1024,
                             accounting={**PRICE, "input": 999}, on_accounting=second.update,
                             on_replay=lambda: replayed.append("second"))
        assert replayed == ["second"] and "on_replay" not in requests[0]
        assert len(requests) == 1 and first == second and first["pricing"] == PRICE
        assert "accounting" not in requests[0]

    asyncio.run(main())


@pytest.mark.parametrize("with_budget,crash_event", [(False, "tool.completed"), (True, "tool.completed"), (True, "model.call")])
def test_tool_model_calls_survive_completion_checkpoint_gap(services, monkeypatch, with_budget, crash_event):
    local = ToolRegistry()

    class Args(BaseModel):
        pass

    @local.register("inspect", "model-backed inspection", Args, replay_safe=True)
    async def inspect(ctx, args):
        response = await ctx.chat([{"role": "user", "content": "inspection"}])
        return ToolOutput(response.content, usage=response.usage)

    def script(messages, tools):
        if messages[-1]["content"] == "inspection":
            return reply("observed")
        return reply("done") if tool_results(messages) else reply("", call("inspect"))

    svc = services(script)
    price = {**PRICE, "cache_read": None, "cache_write": None}
    svc.settings.update({"llm": dict(model="example", base_url=PRICE["base_url"], model_prices=[price])})
    pid = svc.storage.create_project("durable costs", "web", "2d")["id"]
    root = rollout_dir(svc.storage, pid, "costs")
    role = Role("worker", "worker", "worker", "", ["inspect"])
    original, crashed = SessionJournal.append, False

    def fail_after_completion(self, kind, data):
        nonlocal crashed
        original(self, kind, data)
        if kind == crash_event and not crashed:
            crashed = True
            raise JournalError("crash after durable tool completion")

    monkeypatch.setattr(SessionJournal, "append", fail_after_completion)

    async def run():
        budget = RunTokenBudget(root, 100000) if with_budget else None
        ctx = ToolContext(svc, pid, run_id="costs", task_id="t", role="worker", token_budget=budget)
        return await Agent(role, svc.model, local, ctx, system="sys").run("work")

    with pytest.raises(JournalError):
        asyncio.run(run())
    svc.settings.update({"llm": {"model_prices": [{**price, "input": 999}]}})
    result = asyncio.run(run())
    assert result.status == "completed" and len(svc.model.requests) == 3
    assert len(result.model_calls) == 3 and result.usage == dict(prompt_tokens=30, completion_tokens=15)
    assert [c["pricing"]["input"] for c in result.model_calls] == [2, 2, 999]
    assert [c["purpose"] for c in result.model_calls].count("inspect") == 1
    # A second restore reads the finished result without re-counting the journal event.
    assert asyncio.run(run()).model_calls == result.model_calls


def test_multiple_model_requests_in_one_tool_are_not_accidental_cache_hits(services, tmp_path):
    svc = services(lambda *_: reply("ok"))
    pid = svc.storage.create_project("multiple requests", "web", "2d")["id"]
    records = []
    ctx = ToolContext(svc, pid, token_budget=RunTokenBudget(tmp_path / "budget", 100000), record_model_call=records.append)

    async def main():
        await ctx.chat([])
        await ctx.chat([])

    asyncio.run(main())
    assert len(svc.model.requests) == len(records) == 2
    assert records[0]["request_id"] != records[1]["request_id"]
