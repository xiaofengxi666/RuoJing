import asyncio
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.budget import RunBudgetPause, RunTokenBudget
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.team import Team


@pytest.fixture(autouse=True)
def fixed_estimate(monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)


def test_run_and_stage_share_reservations_usage_and_cached_responses(tmp_path):
    calls = []
    async def chat(*args, **kwargs):
        calls.append(kwargs["max_tokens"])
        response = reply("ok")
        response.usage = dict(prompt_tokens=100, completion_tokens=300)
        return response
    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000)
        budget.add_stage("style", 450)
        budget.add_stage("build", 600)
        provider = SimpleNamespace(chat=chat)
        await budget.chat(provider, [], identity="style-one", stage_id="style", max_tokens=700)
        assert calls == [350]
        with pytest.raises(RunBudgetPause) as error:
            await budget.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert error.value.budget["stage_id"] == "style"
        await budget.chat(provider, [], identity="build-one", stage_id="build", max_tokens=700)
        assert budget.snapshot()["used"] == 800  # Not double-counted across stage and run.
        assert budget.snapshot()["stages"]["style"]["used"] == 400
        restored = RunTokenBudget(tmp_path, 999999)
        restored.add_stage("style", 999999)
        assert restored.snapshot("style")["limit"] == 450
        restored.increase(1000, "style")
        with pytest.raises(RunBudgetPause) as error:
            await restored.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert "stage_id" not in error.value.budget and restored.data["blocked"]
        restored.increase(2000)
        await restored.chat(provider, [], identity="style-one", stage_id="style", max_tokens=700)
        assert len(calls) == 2  # Original stage response is replayed, with no charge.
        await restored.chat(provider, [], identity="style-two", stage_id="style", max_tokens=700)
        assert len(calls) == 3 and restored.snapshot("style")["used"] == 800
    asyncio.run(scenario())


def test_concurrent_stage_wait_does_not_overdraw_or_reset_after_crash(tmp_path):
    async def scenario():
        entered, release, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        requests = []
        async def chat(*args, **kwargs):
            requests.append(kwargs)
            entered.set()
            await release.wait()
            result = reply("missing usage")
            result.usage = {}
            return result
        budget = RunTokenBudget(tmp_path, 0)
        budget.add_stage("asset", 500)
        original = budget.condition.wait
        async def wait():
            waiting.set()
            return await original()
        budget.condition.wait = wait
        provider = SimpleNamespace(chat=chat)
        first = asyncio.create_task(budget.chat(provider, [], identity="one", stage_id="asset", max_tokens=400))
        await entered.wait()
        second = asyncio.create_task(budget.chat(provider, [], identity="two", stage_id="asset", max_tokens=400))
        await waiting.wait()
        assert budget.snapshot("asset")["reserved"] == 500 and len(requests) == 1
        release.set()
        await first
        with pytest.raises(RunBudgetPause):
            await second
        restored = RunTokenBudget(tmp_path, 0)
        assert restored.snapshot("asset")["estimated_tokens"] == 500
        assert restored.snapshot("asset")["used"] == restored.snapshot()["used"] == 500
    asyncio.run(scenario())


def test_stage_pause_api_contract_restart_and_resume_no_duplicate_writes(services):
    def script(messages, tools):
        return reply("done") if tool_results(messages) else reply("", call("write_file", path="stage.txt", content="once"))
    svc = services(script)
    pid = svc.storage.create_project("stage-budget", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = team.start(pid, "阶段预算", mode="expert", role="designer")
        task = team._task("style", "designer", "风格", "写 stage.txt")
        task["max_stage_tokens"] = 1
        run.update(phase="tasks", tasks=[task])
        team._save(run)
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and not svc.model.requests
        assert run["token_budget"]["stages"]["style"]["blocked"]
        restored = Team(svc)
        await restored.restore()
        with pytest.raises(RecoveryRequired):
            restored.resume(run["id"], max_run_tokens=100000)
        with pytest.raises(RecoveryRequired):
            restored.resume(run["id"], stage_tokens={"unknown": 1000})
        resumed = restored.resume(run["id"], stage_tokens={"style": 100000})
        await restored.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert (svc.storage.game_dir(pid) / "stage.txt").read_text("utf-8") == "once"
        assert resumed["token_budget"]["stages"]["style"]["used"] > 0
        assert resumed["token_budget"]["limit"] == 0
    asyncio.run(scenario())


def test_controlled_phase_failure_cannot_escape_limit_through_replanning(services):
    svc = services(lambda *_: pytest.fail("must not replan a controlled graph"))
    pid = svc.storage.create_project("controlled", "web", "2d")["id"]
    task = Team._task("build", "web_engineer", "build", "build")
    task.update(status="incomplete", max_stage_tokens=100)
    run = dict(tasks=[task], project_id=pid)
    asyncio.run(Team(svc)._recover(run, svc.storage.get_project(pid)))


def test_stage_cli_and_validation():
    from pydantic import ValidationError
    from ruojing.cli import execute, parser
    from ruojing.submissions import ResumeIn
    sent = []
    execute(parser().parse_args(["resume", "r", "--stage-tokens", "style=1000", "--stage-tokens", "build=2000"]),
            SimpleNamespace(request=lambda *args: sent.append(args) or {}))
    assert sent[-1][2]["stage_tokens"] == {"style": 1000, "build": 2000}
    for invalid in (True, 0, 1.5, "1000", 100000001):
        with pytest.raises(ValidationError):
            ResumeIn(stage_tokens={"style": invalid})


PRICED = {"input": 2.0, "output": 8.0, "cache_read": 0.2, "currency": "CNY"}


def _cached_chat(prompt, completion, cached):
    async def chat(*args, **kwargs):
        response = reply("ok")
        response.usage = dict(prompt_tokens=prompt, completion_tokens=completion,
                              prompt_tokens_details={"cached_tokens": cached})
        return response
    return SimpleNamespace(chat=chat)


def test_cost_weighted_ledger_charges_cache_hits_at_price_ratio(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, cost_weighted=True)
        await budget.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=PRICED, max_tokens=500)
        snap = budget.snapshot()
        assert snap["used"] == 100 + 100 + 90 and snap["raw_used"] == 1100 and snap["raw_limit"] == 40000
        raw = RunTokenBudget(tmp_path / "raw", 10000)
        (tmp_path / "raw").mkdir(exist_ok=True)
        await raw.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=PRICED, max_tokens=500)
        assert raw.snapshot()["used"] == 1100
        restored = RunTokenBudget(tmp_path, 10000)  # Rules persist with the ledger.
        assert restored.snapshot()["used"] == 290
    (tmp_path / "raw").mkdir()
    asyncio.run(scenario())


def test_unpriced_cache_hits_fall_back_to_raw_tokens(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 10000, cost_weighted=True)
        await budget.chat(_cached_chat(1000, 100, 900), [], identity="one", accounting=None, max_tokens=500)
        assert budget.snapshot()["used"] == 1100
    asyncio.run(scenario())


def test_raw_token_cap_still_pauses_cost_weighted_runs(tmp_path):
    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000, cost_weighted=True)
        free = {**PRICED, "cache_read": 0.0}
        for index in range(4):
            await budget.chat(_cached_chat(1000, 0, 1000), [], identity=index, accounting=free, max_tokens=300)
        assert budget.snapshot()["used"] == 0 and budget.raw_used() == 4000
        with pytest.raises(RunBudgetPause):
            await budget.chat(_cached_chat(1000, 0, 1000), [], identity="over", accounting=free, max_tokens=300)
    asyncio.run(scenario())


def test_verification_reserve_stops_build_requests_but_admits_qa(tmp_path):
    from ruojing.llm import LLMError

    async def scenario():
        budget = RunTokenBudget(tmp_path, 1000, verification_reserve=0.4)
        provider = _cached_chat(100, 300, 0)
        await budget.chat(provider, [], identity="build-1", role="web_engineer", max_tokens=300)
        with pytest.raises(LLMError) as error:  # 600 left, 400 reserved, 356 needed.
            await budget.chat(provider, [], identity="build-2", role="web_engineer", max_tokens=300)
        assert error.value.code == "build_budget" and not budget.data["blocked"]
        await budget.chat(provider, [], identity="qa-1", role="qa", max_tokens=300)
        assert budget.snapshot()["used"] == 800 and budget.snapshot()["verification_reserve"] == 400
    asyncio.run(scenario())


def test_build_budget_stop_unlocks_verification_dependents():
    from ruojing.runtime.scheduler import dependency_satisfied

    assert dependency_satisfied({"status": "incomplete", "termination_reason": "build_budget"})
    assert not dependency_satisfied({"status": "incomplete", "termination_reason": "task_token_budget"})


def test_default_validation_hook_applies_only_to_native_agents():
    from ruojing.runtime.hooks import hooks
    from ruojing.runtime.harness import load_harness

    rules = load_harness().content["hooks"]
    rule = next(r for r in rules if r["handler"] == "require_validation")
    assert rule["options"] == {"native_only": True} and "agent" in rule["roles"]
    ctx = SimpleNamespace(project_id="p", run_id="r", task_id="t", role="web_engineer", session_id="s",
                          active_call_id=None, emit=lambda *args, **kwargs: None)
    def run(**data):
        return asyncio.run(hooks.dispatch(rules, "before_finish", ctx, data)).blocked
    assert run(changed_files=["a.js"], validation_current=False, native=True)
    assert not run(changed_files=["a.js"], validation_current=False)  # CLI runtime
    assert not run(changed_files=["a.js"], validation_current=True, native=True)
