"""A run allowance must survive concurrency, pauses and crash boundaries."""
import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from conftest import call, creator_client, reply, tool_results
from ruojing.llm import ChatResult, LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunBudgetPause, RunTokenBudget
from ruojing.runtime.rollout import JournalError, RecoveryRequired, SessionJournal, rollout_dir
from ruojing.runtime.scheduler import execute
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.submissions import ResumeIn, RunInput


@pytest.fixture(autouse=True)
def fixed_estimate(monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)


@pytest.mark.parametrize('invalid', [True, 0, -1, '4000', 1.5, 100_000_001])
def test_initial_run_budget_rejects_invalid_limits(invalid):
    with pytest.raises(ValidationError):
        RunInput(prompt='检查配色', max_run_tokens=invalid)


def test_mcp_initial_budget_is_validated_before_submission():
    pytest.importorskip('mcp')
    from ruojing.mcp_server import create_server
    sent = []
    client = SimpleNamespace(submit=lambda *args, **metadata: sent.append((args, metadata)) or {})

    async def main():
        server = create_server(client)
        body = dict(project_id='p', prompt='检查配色', request_id='initial', mode='agent', max_run_tokens=4000)
        await server.call_tool('submit_task', body)
        assert sent[0][0][1]['max_run_tokens'] == 4000
        assert sent[0][1] == dict(channel='mcp', request_id='initial')
        for invalid in (True, 0, '4000', 1.5, 100_000_001):
            with pytest.raises(Exception, match='validation'):
                await server.call_tool('submit_task', {**body, 'max_run_tokens': invalid})
        assert len(sent) == 1

    asyncio.run(main())


def test_refusal_before_dispatch_and_strict_increase(tmp_path):
    async def chat(*a, **kw):
        pytest.fail("no request should be sent")

    async def main():
        budget = RunTokenBudget(tmp_path, 1)
        with pytest.raises(RunBudgetPause):
            await budget.chat(SimpleNamespace(chat=chat), [], identity="a", max_tokens=1000)
        assert budget.snapshot()["used"] == budget.snapshot()["reserved"] == 0
        assert budget.snapshot()["required"] == 356
        for invalid in (0, True, 1, 1.2, 355, 100_000_001):
            with pytest.raises(RecoveryRequired):
                budget.increase(invalid)
        assert budget.snapshot()["limit"] == 1
        budget.increase(500)
        assert not budget.snapshot()["blocked"]
        assert budget.snapshot()["limit"] == 500

    asyncio.run(main())


@pytest.mark.parametrize("spent", [150, 800])
def test_concurrent_requests_wait_for_shared_reservations(tmp_path, spent):
    async def main():
        entered, release, waiting = asyncio.Event(), asyncio.Event(), asyncio.Event()
        calls = []

        async def chat(*args, **kwargs):
            calls.append(kwargs["max_tokens"])
            if len(calls) == 1:
                entered.set()
                await release.wait()
            return ChatResult(content="done", usage={"prompt_tokens": 100, "completion_tokens": spent - 100})

        budget = RunTokenBudget(tmp_path, 800)
        original_wait = budget.condition.wait

        async def wait():
            waiting.set()
            return await original_wait()

        budget.condition.wait = wait
        model = SimpleNamespace(chat=chat)
        first = asyncio.create_task(budget.chat(model, [], identity="a", max_tokens=700))
        await entered.wait()
        second = asyncio.create_task(budget.chat(model, [], identity="b", max_tokens=700))
        await waiting.wait()
        assert calls == [700] and budget.snapshot()["reserved"] == 800
        assert not budget.snapshot()["blocked"]
        release.set()
        await first
        if spent == 800:
            with pytest.raises(RunBudgetPause):
                await second
            assert calls == [700]
        else:
            await second
            assert calls == [700, 550]
        assert budget.snapshot()["used"] == spent * len(calls)
        assert budget.snapshot()["reserved"] == 0

    asyncio.run(main())


def test_quota_wakes_budget_waiter_without_dispatch_or_charge(services, tmp_path, monkeypatch):
    svc = services(lambda messages, tools: reply("unused"))

    async def main():
        entered, waiting, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        budget = RunTokenBudget(tmp_path, 800)
        original_wait = budget.condition.wait
        calls, pauses = [], []

        async def wait():
            waiting.set()
            return await original_wait()

        async def chat(messages, tools=None, **kwargs):
            calls.append(messages)
            entered.set()
            await release.wait()
            raise LLMError("insufficient quota", code="quota_exceeded", status=429)

        monkeypatch.setattr(budget.condition, "wait", wait)
        monkeypatch.setattr(svc.model, "chat", chat)
        ctx = ToolContext(svc, "project", run_id="run", active_tool="inspect", token_budget=budget,
                          should_pause=lambda: bool(pauses), request_pause=pauses.append)
        first = asyncio.create_task(ctx.chat([], max_tokens=700))
        await asyncio.wait_for(entered.wait(), 3)
        second = asyncio.create_task(replace(ctx, active_call_id="second").chat([], max_tokens=700))
        try:
            await asyncio.wait_for(waiting.wait(), 3)
        finally:
            release.set()
        outcomes = await asyncio.gather(first, second, return_exceptions=True)
        assert [error.reason for error in outcomes] == ["quota_exceeded", "peer_pause"]
        assert pauses == [outcomes[0]] and len(calls) == 1
        assert budget.snapshot()["reserved"] == budget.snapshot()["used"] == 0
        assert [entry["status"] for entry in budget.data["entries"]] == ["rejected"]

    asyncio.run(main())


def test_restart_reuses_durable_response_without_double_charge(tmp_path):
    calls = []

    async def chat(*args, **kwargs):
        calls.append(kwargs)
        return reply("cached", call("write_file", path="x.txt", content="once"))

    async def main():
        model = SimpleNamespace(chat=chat)
        budget = RunTokenBudget(tmp_path, 1000)
        response = await budget.chat(model, [], identity="same", max_tokens=900)
        resumed = RunTokenBudget(tmp_path, 999999)  # persisted allowance wins over settings
        resumed.increase(2000)
        cached = await resumed.chat(model, [], identity="same", max_tokens=900)
        assert cached == response and len(calls) == 1
        assert resumed.snapshot()["used"] == 15
        # Same ordinal with different input is never a cache hit.
        await resumed.chat(model, [{"role": "user", "content": "changed"}], identity="same", max_tokens=900)
        assert len(calls) == 2 and resumed.snapshot()["used"] == 30

    asyncio.run(main())


def test_inflight_after_crash_and_missing_usage_keep_allowance(tmp_path):
    async def main():
        entered, release = asyncio.Event(), asyncio.Event()

        async def chat(*args, **kwargs):
            entered.set()
            await release.wait()
            return ChatResult(content="no usage")

        budget = RunTokenBudget(tmp_path / "original", 1000)
        task = asyncio.create_task(budget.chat(SimpleNamespace(chat=chat), [], identity="a", max_tokens=700))
        await entered.wait()
        crash = tmp_path / "crash"
        crash.mkdir()
        (crash / "budget.json").write_bytes(budget.path.read_bytes())
        recovered = RunTokenBudget(crash, 1000)
        assert recovered.snapshot()["used"] == recovered.snapshot()["estimated_tokens"] == 800
        assert recovered.snapshot()["unknown_requests"] == 1
        assert recovered.snapshot()["reserved"] == 0
        release.set()
        await task
        assert budget.snapshot()["used"] == budget.snapshot()["estimated_tokens"] == 800
        assert budget.snapshot()["unknown_requests"] == 0
        with pytest.raises(RunBudgetPause):
            await recovered.chat(SimpleNamespace(chat=chat), [], identity="a", max_tokens=700)
        recovered.increase(2000)
        await recovered.chat(SimpleNamespace(chat=chat), [], identity="a", max_tokens=700)
        assert recovered.snapshot()["used"] == 1600  # old unknown request did not become free

    asyncio.run(main())


def test_weighted_snapshot_classifies_cache_writes(tmp_path):
    async def chat(*args, **kwargs):
        return ChatResult(content="done", usage={
            "prompt_tokens": 100,
            "completion_tokens": 10,
            "prompt_tokens_details": {"cached_tokens": 20, "cache_creation_input_tokens": 30},
        })

    async def main():
        pricing = dict(currency="CNY", input=2, cache_read=1, cache_write=4, output=6)
        budget = RunTokenBudget(tmp_path, 1000, cost_weighted=True, reference_price=pricing)
        await budget.chat(SimpleNamespace(chat=chat), [], identity="cached", max_tokens=20, accounting=pricing)

        snapshot = budget.snapshot()
        uncached = snapshot["uncached_input_tokens"]
        assert uncached == 50
        hit, written = snapshot["cached_input_tokens"], snapshot["cache_creation_tokens"]
        assert (hit, written) == (20, 30)
        classified_input = budget.usage()["prompt_tokens"] - snapshot["unclassified_input_tokens"]
        assert hit + written + uncached == classified_input == 100
        reported_charge = uncached + hit // 2 + written * 2 + snapshot["output_tokens"] * 3
        assert reported_charge == snapshot["used"] == 150

    asyncio.run(main())


def test_corrupt_ledger_fails_closed(tmp_path):
    budget = RunTokenBudget(tmp_path, 1000)
    data = json.loads(budget.path.read_text("utf-8"))
    data["data"]["limit"] = 999999
    budget.path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(JournalError):
        RunTokenBudget(tmp_path, 1000)


def test_scheduler_drains_workers_and_preserves_completed_sibling():
    async def main():
        started, paused, finish = asyncio.Event(), asyncio.Event(), asyncio.Event()
        tasks = [dict(id=name, status="pending", depends_on=[]) for name in ("pause", "complete", "later")]

        async def worker(task):
            if task["id"] == "pause":
                await started.wait()
                paused.set()
                raise RunBudgetPause(dict(used=100, limit=100))
            assert task["id"] == "complete"
            started.set()
            await finish.wait()
            task["status"] = "completed"

        running = asyncio.create_task(execute(tasks, worker, limit=2))
        await paused.wait()
        assert not running.done()
        finish.set()
        with pytest.raises(RunBudgetPause):
            await running
        assert [t["status"] for t in tasks] == ["pending", "completed", "pending"]

    asyncio.run(main())


def budget_script(messages, tools):
    value = (reply("finished") if tool_results(messages) else
             reply("", call("write_file", path="once.txt", content="kept")))
    value.usage = dict(prompt_tokens=300, completion_tokens=100)
    return value


def test_pause_after_write_restart_increase_and_resume_without_replay(services):
    svc = services(budget_script)
    svc.settings.update({"agent": {"max_run_tokens": 500}})
    pid = svc.storage.create_project("budget", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and run["pause_reason"] == "run_token_budget"
        assert run["tasks"][0]["status"] == "pending"
        assert run["pending_calls"] == [] and run["token_budget"]["used"] == 400
        path = svc.storage.game_dir(pid) / "once.txt"
        stamp = path.stat().st_mtime_ns
        assert path.read_text("utf-8") == "kept"
        # Global settings cannot silently extend an existing run or resume it on boot.
        svc.settings.update({"agent": {"max_run_tokens": 0}})
        new = Team(svc)
        await new.restore()
        assert not new.active and len(svc.model.requests) == 1
        with pytest.raises(RunBudgetPause):
            new.resume(run["id"])
        with pytest.raises(RecoveryRequired):
            new.resume(run["id"], max_run_tokens=600)
        resumed = new.resume(run["id"], max_run_tokens=1200)
        await new.active[run["id"]]
        assert resumed["status"] == "completed" and not resumed.get("pause_reason")
        assert resumed["token_budget"]["used"] == sum(resumed["usage"].values()) == 800
        assert resumed["token_budget"]["limit"] == 1200
        assert path.stat().st_mtime_ns == stamp and len(svc.model.requests) == 2
        assert len([e for e in svc.bus.history(run["id"]) if e["type"] == "file.changed"
                    and e["data"].get("path") == "once.txt"]) == 1

    asyncio.run(main())


def test_crash_between_model_response_and_checkpoint_does_not_request_twice(services, monkeypatch):
    svc = services(lambda m, t: reply("done") if tool_results(m) else reply("", call("write_file", path="once.txt", content="once")))
    svc.settings.update({"agent": {"max_run_tokens": 5000}})
    price = dict(model=svc.settings.get("llm.model"), base_url=svc.settings.get("llm.base_url"),
                 currency="CNY", input=2, output=8)
    svc.settings.update({"llm": {"model_prices": [price]}})
    pid = svc.storage.create_project("response crash", "web", "2d")["id"]
    checkpoint = Agent._checkpoint
    crashed = False

    def fail_once(self):
        nonlocal crashed
        if self.execution["phase"] == "tools" and not crashed:
            crashed = True
            raise JournalError("simulated crash before model decision checkpoint")
        return checkpoint(self)

    monkeypatch.setattr(Agent, "_checkpoint", fail_once)

    async def main():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and len(svc.model.requests) == 1
        assert run["token_budget"]["used"] == 10 + 5 * 4
        svc.settings.update({"llm": {"model_prices": [{**price, "input": 6}]}})
        resumed = team.resume(run["id"])
        await team.active[run["id"]]
        assert resumed["status"] == "completed"
        assert len(svc.model.requests) == 2 and resumed["token_budget"]["used"] == 10 + 20 + 30 + 20
        calls = [call for rows in resumed["session_model_calls"].values() for call in rows]
        assert [call["pricing"]["input"] for call in calls] == [2, 6]
        assert (svc.storage.game_dir(pid) / "once.txt").read_text("utf-8") == "once"

    asyncio.run(main())


@pytest.mark.parametrize("value", [0, -1, 1.1, "1000", True, 100_000_001])
def test_resume_schema_rejects_invalid_totals(value):
    with pytest.raises(ValidationError):
        ResumeIn(max_run_tokens=value)


def test_budget_resume_api_and_cancel(services, monkeypatch):
    from ruojing.services import Services
    svc = services(budget_script)
    svc.settings.update({"agent": {"max_run_tokens": 500}})
    pid = svc.storage.create_project("api budget", "web", "2d")["id"]
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: svc))
    with creator_client(monkeypatch) as http:
        async def wait_for_worker(rid):
            if worker := http.app.state.team.active.get(rid):
                await asyncio.wait_for(asyncio.shield(worker), 30)

        run = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="write once", mode="expert", role="web_engineer")).json()
        rid = run["id"]
        http.portal.call(wait_for_worker, rid)
        detail = http.get(f"/api/runs/{rid}").json()
        assert detail["pause_reason"] == "run_token_budget"
        for value in (None, 500, 600):
            body = {} if value is None else {"max_run_tokens": value}
            assert http.post(f"/api/runs/{rid}/resume", json=body).status_code == 409
        assert http.post(f"/api/runs/{rid}/resume", json={"max_run_tokens": True}).status_code == 422
        assert http.post(f"/api/runs/{rid}/resume", json={"max_run_tokens": 1200}).status_code == 200
        http.portal.call(wait_for_worker, rid)
        assert http.get(f"/api/runs/{rid}").json()["status"] == "completed"
        run2 = http.post(f"/api/projects/{pid}/runs", json=dict(prompt="another run", mode="expert", role="designer")).json()
        rid2 = run2["id"]
        assert http.post(f"/api/runs/{rid2}/cancel").status_code == 200
        assert http.get(f"/api/runs/{rid2}").json()["status"] == "cancelled"
        assert http.post(f"/api/runs/{rid2}/resume", json={"max_run_tokens": 1200}).status_code == 409


def test_cli_forwards_explicit_total():
    from ruojing import cli
    sent = []
    client = SimpleNamespace(request=lambda *args: sent.append(args) or {})
    args = cli.parser().parse_args(["resume", "r", "--max-run-tokens", "2000"])
    cli.execute(args, client)
    assert sent[-1] == ("POST", "/api/runs/r/resume", {"resolutions": [], "max_run_tokens": 2000})


def test_mcp_forwards_explicit_total():
    pytest.importorskip("mcp")
    from ruojing import mcp_server
    sent = []
    client = SimpleNamespace(request=lambda *args: sent.append(args) or {})

    async def main():
        server = mcp_server.create_server(client)
        await server.call_tool("resume_run", {"run_id": "r", "max_run_tokens": 3000})
        assert sent[-1] == ("POST", "/api/runs/r/resume", {"resolutions": [], "max_run_tokens": 3000})
        for invalid in (True, 0, "4000", 1.5, 100_000_001):
            with pytest.raises(Exception, match="validation"):
                await server.call_tool("resume_run", {"run_id": "r", "max_run_tokens": invalid})
        assert len(sent) == 1

    asyncio.run(main())


@pytest.mark.parametrize("rounds", [1, 2])
def test_vision_usage_shares_run_budget_without_double_counting(services, rounds):
    from test_view_image import PNG

    def script(messages, tools):
        if isinstance(messages[0]["content"], list):
            return reply("a visible button")
        return reply("done") if len(tool_results(messages)) >= rounds else reply("", call("view_image", path="image.png"))

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 1000}})
    svc.roles["designer"] = replace(svc.roles["designer"], tools=["view_image"])
    pid = svc.storage.create_project("vision budget", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "image.png", PNG)

    async def main():
        team = Team(svc)
        run = team.start(pid, "review image", "expert", "designer")
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert len(svc.model.requests) == 2 * rounds + 1
        assert run["token_budget"]["used"] == sum(run["usage"].values()) == 15 * (2 * rounds + 1)
        assert sum(run["session_usage"]["task:task"].values()) == run["token_budget"]["used"]

    asyncio.run(main())


def test_visual_review_budget_deferral_is_safe_without_mutation_approval(services, monkeypatch):
    from test_view_image import PNG

    evidence_id = "pt_" + "a" * 32

    def script(messages, tools):
        if isinstance(messages[0]["content"], list):
            return reply(json.dumps(dict(observations="button visible", issues=[], limitations="still image")))
        result = reply("done") if tool_results(messages) else reply("", call("review_playtest", evidence_id=evidence_id, focus="layout"))
        result.usage = dict(prompt_tokens=300, completion_tokens=100)
        return result

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 500}})
    svc.roles["designer"] = replace(svc.roles["designer"], tools=["review_playtest"])
    pid = svc.storage.create_project("deferred review", "web", "2d")["id"]
    directory = svc.storage.project_dir(pid) / "runtime/playtests/ev1"
    directory.mkdir(parents=True)
    (directory / "frame.png").write_bytes(PNG)
    report = directory / "report.json"
    report.write_text("{}", "utf-8")
    stamp = report.stat().st_mtime_ns

    async def main():
        team = Team(svc)
        create_context = team._ctx

        def with_evidence(*args, **kwargs):
            ctx = create_context(*args, **kwargs)
            evidence = dict(id=evidence_id, directory="runtime/playtests/ev1", device="desktop", checks=[],
                            revision=ctx.services.storage.game_revision(pid),
                            screenshots=[dict(file="frame.png", label="start")])
            ctx.state["playtests"] = {evidence_id: evidence}
            return ctx

        # Only the initial task gets a fixture. Resume must recover its evidence from the journal.
        with monkeypatch.context() as patch:
            patch.setattr(team, "_ctx", with_evidence)
            run = team.start(pid, "review screenshots", "expert", "designer")
            await team.active[run["id"]]
        assert run["status"] == "interrupted" and run.get("pause_reason") == "run_token_budget", run["error"]
        assert run["pending_calls"] == [] and len(svc.model.requests) == 1
        assert report.stat().st_mtime_ns == stamp
        journal = SessionJournal.existing(next(rollout_dir(svc.storage, pid, run["id"]).glob("*.jsonl")))
        assert journal.latest("tool.deferred")
        resumed = team.resume(run["id"], max_run_tokens=2000)
        await team.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["token_budget"]["used"] == 815 and len(svc.model.requests) == 3
        assert "visual_review" in json.loads(report.read_text("utf-8"))

    asyncio.run(main())


def test_exhausted_budget_does_not_block_delivery_wording(services, scripted_playtesting):
    from test_team import minimal_script, passing_build
    svc = services(minimal_script)
    svc.build = passing_build
    svc.settings.update({"agent": {"max_run_tokens": 10000}})
    pid = svc.storage.create_project("summary budget", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        summarize = team._summarize
        before_summary = {}

        async def exhaust_at_summary(run, project):
            # Deterministic fixture: the next summary prompt no longer fits.
            budget = team._budget(run)
            budget.data["limit"] = budget.snapshot()["used"] + 200
            budget._persist()
            before_summary["tasks"] = json.loads(json.dumps(run["tasks"]))
            before_summary["requests"] = len(svc.model.requests)
            return await summarize(run, project)

        team._summarize = exhaust_at_summary
        run = team.start(pid, "finish then summarize")
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert all(t["status"] == "completed" for t in run["tasks"])
        assert run["tasks"] == before_summary["tasks"]
        assert len(svc.model.requests) == before_summary["requests"]
        assert "summary" not in run["session_model_calls"]

    asyncio.run(main())


def test_team_concurrent_experts_share_allowance_and_keep_completed_tasks(services):
    svc = services(lambda m, t: ChatResult(content="done", usage=dict(prompt_tokens=300, completion_tokens=100)))
    svc.settings.update({"agent": {"max_run_tokens": 800}, "concurrency": {"tasks": 2}})
    pid = svc.storage.create_project("concurrent budget", "web", "2d")["id"]

    async def main():
        first, second_waiting, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        original_chat = svc.model.chat

        async def chat(*a, **kw):
            if not first.is_set():
                first.set()
                await release.wait()
            return await original_chat(*a, **kw)

        svc.model.chat = chat
        team = Team(svc)
        run = team.start(pid, "three independent tasks", "expert", "designer")
        run.update(phase="tasks", tasks=[team._task(str(i), "designer", str(i), "work") for i in range(3)])
        budget = team._budget(run)
        wait = budget.condition.wait

        async def waiting():
            second_waiting.set()
            return await wait()

        budget.condition.wait = waiting
        await first.wait()
        await second_waiting.wait()
        assert budget.snapshot()["reserved"] == 800
        release.set()
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        assert [t["status"] for t in run["tasks"]] == ["completed", "completed", "pending"]
        assert len(svc.model.requests) == 2 and run["token_budget"]["used"] == 800
        resumed = team.resume(run["id"], max_run_tokens=1200)
        await team.active[run["id"]]
        assert resumed["status"] == "completed" and len(svc.model.requests) == 3
        assert resumed["token_budget"]["used"] == 1200

    asyncio.run(main())


def test_partial_usage_and_cancelled_requests_are_conservative(tmp_path):
    async def main():
        started = asyncio.Event()

        async def partial(*a, **kw):
            return ChatResult(content="ok", usage={"prompt_tokens": 10})

        budget = RunTokenBudget(tmp_path, 2000)
        await budget.chat(SimpleNamespace(chat=partial), [], identity="partial", max_tokens=700)
        assert budget.snapshot()["used"] == 710

        async def pending(*a, **kw):
            started.set()
            await asyncio.Event().wait()

        future = asyncio.create_task(budget.chat(SimpleNamespace(chat=pending), [], identity="cancel", max_tokens=700))
        await started.wait()
        future.cancel()
        with pytest.raises(asyncio.CancelledError):
            await future
        assert budget.snapshot()["used"] == budget.snapshot()["estimated_tokens"] == 1510
        assert budget.snapshot()["reserved"] == 0 and budget.snapshot()["unknown_requests"] == 1

    asyncio.run(main())


def test_missing_usage_uses_the_actual_clamped_output_reservation(services):
    def script(messages, tools):
        if tool_results(messages):
            return reply("done")
        return ChatResult(tool_calls=[call("write_file", path="kept.txt", content="kept")],
                          usage={"prompt_tokens": 100})

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 500, "max_task_output_tokens": 1024}})
    pid = svc.storage.create_project("missing usage", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and run.get("pause_reason") == "run_token_budget", run["error"]
        assert run["session_model_calls"]["task:task"][0]["unreported_output_reserve"] == 400
        assert run["token_budget"]["used"] == 500
        resumed = team.resume(run["id"], max_run_tokens=1500)
        await team.active[run["id"]]
        assert resumed["status"] == "completed"
        assert resumed["token_budget"]["used"] == 515

    asyncio.run(main())


def test_snapshot_persistence_failure_stops_before_dispatch(tmp_path):
    updates = 0

    def changed(*args):
        nonlocal updates
        updates += 1
        if updates == 2:
            raise OSError("snapshot disk failure")

    async def chat(*args, **kwargs):
        pytest.fail("request was sent without a durable run snapshot")

    budget = RunTokenBudget(tmp_path, 1000, changed=changed)
    with pytest.raises(JournalError):
        asyncio.run(budget.chat(SimpleNamespace(chat=chat), [], identity="a", max_tokens=700))


def test_context_compaction_requests_are_included_in_the_shared_allowance(services):
    from pydantic import BaseModel
    from ruojing.runtime.context import SUMMARY_FIELDS, SUMMARY_INSTRUCTION
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import ToolContext, ToolRegistry
    local = ToolRegistry()

    class Args(BaseModel):
        content: str

    @local.register("remember", "record context", Args, parallel_safe=True)
    async def remember(ctx, args):
        return "seen"

    turns, summaries = 0, 0

    def script(messages, tools):
        nonlocal turns, summaries
        if messages[-1].get("content") == SUMMARY_INSTRUCTION:
            summaries += 1
            return reply(json.dumps({key: "saved progress" for key in SUMMARY_FIELDS}))
        turns += 1
        return reply("done") if turns > 6 else reply("", call("remember", content="x" * 6000))

    svc = services(script)
    svc.settings.update({"agent": {"context_budget": 16000}})
    pid = svc.storage.create_project("compaction budget", "web", "2d")["id"]
    budget = RunTokenBudget(rollout_dir(svc.storage, pid, "compact"), 10000)
    ctx = ToolContext(svc, pid, run_id="compact", session_id="task:compact", token_budget=budget)
    role = Role("worker", "worker", "worker", "", ["remember"])
    result = asyncio.run(Agent(role, svc.model, local, ctx, system="original instructions").run("task"))
    assert result.status == "completed", result.text
    assert summaries > 0 and result.diagnostics["summary_calls"] == summaries
    assert budget.snapshot()["used"] == sum(result.usage.values()) == 15 * (turns + summaries)


@pytest.mark.parametrize("status, released", [(400, True), (404, True), (408, False), (429, False), (500, False), (None, False)])
def test_explicit_rejection_releases_reservation_but_unconfirmed_failures_keep_it(tmp_path, status, released):
    from ruojing.llm import LLMError

    async def main():
        async def refuse(*a, **kw):
            raise LLMError("refused", status=status)

        budget = RunTokenBudget(tmp_path, 2000)
        with pytest.raises(LLMError):
            await budget.chat(SimpleNamespace(chat=refuse), [], identity="vision", max_tokens=700)
        snapshot = budget.snapshot()
        assert snapshot["reserved"] == 0
        if released:
            assert snapshot["used"] == snapshot["estimated_tokens"] == snapshot["unknown_requests"] == 0
            assert RunTokenBudget(tmp_path, 2000).snapshot()["used"] == 0  # 重启后仍认可拒绝记录
        else:
            assert snapshot["used"] == snapshot["estimated_tokens"] == 800 and snapshot["unknown_requests"] == 1

    asyncio.run(main())


def test_rejected_vision_model_is_free_in_budget_usage_and_cost(services):
    """端点拒绝视觉模型名（HTTP 400）时，运行预算、逐次调用与用量汇总的口径一致：已知 0 Token、0 费用。"""
    from ruojing.llm import LLMError
    from ruojing.usage import add, bucket
    from test_view_image import PNG

    def script(messages, tools):
        if isinstance(messages[0]["content"], list):
            raise LLMError("LLM 请求失败 HTTP 400: unsupported model", status=400)
        return reply("done") if tool_results(messages) else reply("", call("view_image", path="image.png"))

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 1000}, "llm": {"vision_model": "vision-x", "model_prices": [
        dict(model="vision-x", base_url=svc.settings.get("llm.base_url"), currency="CNY", input=2, output=8)]}})
    svc.roles["designer"] = replace(svc.roles["designer"], tools=["view_image"])
    pid = svc.storage.create_project("rejected vision", "web", "2d")["id"]
    svc.storage.write_game_bytes(pid, "image.png", PNG)

    async def main():
        team = Team(svc)
        run = team.start(pid, "review image", "expert", "designer")
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert run["token_budget"]["used"] == sum(run["usage"].values()) == 30
        assert run["token_budget"]["unknown_requests"] == run["token_budget"]["estimated_tokens"] == 0
        vision = next(c for c in run["session_model_calls"]["task:task"] if c["model"] == "vision-x")
        assert vision["status"] == "failed" and vision["http_status"] == 400
        totals = bucket()
        for item in run["session_model_calls"]["task:task"]:
            add(totals, item)
        assert totals["unknown_calls"] == 0 and totals["failed"] == 1
        assert totals["prompt_tokens"] + totals["completion_tokens"] == 30
        assert totals["costs"]["currencies"]["CNY"]["calls"] == 1 and totals["costs"]["unpriced_calls"] == 2

    asyncio.run(main())
