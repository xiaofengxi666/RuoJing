"""Cooperative pauses with isolated model/tool fixtures; no provider calls."""
import asyncio
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from test_background_jobs import Args, make_agent, setup_agent
from ruojing.llm import LLMError
from ruojing.runtime.rollout import RecoveryRequired, RunPaused
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolOutput


def test_pause_preserves_inflight_model_decision_for_resume(services, monkeypatch):
    svc, registry, ctx = setup_agent(services, monkeypatch)
    paused, requests, actions = [False], [], []
    ctx.should_pause = lambda: paused[0]

    @registry.register("record_work", "synthetic work", Args)
    async def record_work(ctx, args):
        actions.append("executed")
        return "done"

    async def chat(messages, tools=None, **kwargs):
        requests.append(messages[:])
        if len(requests) == 1:
            paused[0] = True
            return reply("", call("record_work"))
        return reply("done")

    svc.model.chat = chat

    async def main():
        agent = make_agent(svc, registry, ctx)
        with pytest.raises(RunPaused):
            await agent.run("synthetic task")
        assert not actions and len(requests) == 1
        snapshot = agent.journal.snapshot()
        assert snapshot["execution"]["phase"] == "tools"
        assert snapshot["execution"]["next_call"] == 0
        assert not agent.journal.pending(registry)
        paused[0] = False
        resumed = make_agent(svc, registry, replace(ctx, state={}))
        result = await resumed.run("synthetic task")
        assert result.status == "completed"
        assert actions == ["executed"] and len(requests) == 2

    asyncio.run(main())


@pytest.mark.parametrize("parallel", [False, True])
def test_pause_finishes_current_tool_and_resumes_next_tool_once(services, monkeypatch, parallel):
    svc, registry, ctx = setup_agent(services, monkeypatch)
    svc.settings.update({"agent": {"max_parallel_tools": 1}})
    paused, actions = [False], []
    ctx.should_pause = lambda: paused[0]

    # These synthetic operations have side effects and must not be speculatively prewarmed.
    @registry.register("first", "synthetic first operation", Args, parallel_safe=parallel, replay_safe=False)
    async def first(ctx, args):
        paused[0] = True
        await asyncio.sleep(0)
        actions.append("first finished")
        return "first done"

    @registry.register("second", "synthetic second operation", Args, parallel_safe=parallel, replay_safe=False)
    async def second(ctx, args):
        actions.append("second finished")
        return "second done"

    svc.model.script = lambda messages, tools: (reply("", call("first"), call("second"))
        if not tool_results(messages) else reply("done"))

    async def main():
        agent = make_agent(svc, registry, ctx)
        with pytest.raises(RunPaused):
            await agent.run("synthetic task")
        assert actions == ["first finished"]
        assert agent.journal.snapshot()["execution"]["next_call"] == (0 if parallel else 1)
        assert agent.journal.tool_record("1:0")["type"] == "tool.completed"
        assert not agent.journal.pending(registry)
        paused[0] = False
        result = await make_agent(svc, registry, replace(ctx, state={})).run("synthetic task")
        assert result.status == "completed"
        assert actions == ["first finished", "second finished"]
        assert len(svc.model.requests) == 2

    asyncio.run(main())


def test_parallel_pause_drains_started_tool_and_defers_queued_call(services, monkeypatch):
    svc, registry, ctx = setup_agent(services, monkeypatch)
    svc.settings.update({"agent": {"max_parallel_tools": 2}})
    actions = []

    async def main():
        started, notified, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        ctx.request_pause = lambda error: notified.set()

        @registry.register("slow", "synthetic in-flight work", Args, parallel_safe=True, replay_safe=False)
        async def slow(ctx, args):
            started.set()
            await release.wait()
            actions.append("finished")
            return "done"

        @registry.register("pause", "synthetic recoverable pause", Args, parallel_safe=True, replay_safe=False)
        async def pause(ctx, args):
            await started.wait()
            raise RecoveryRequired("synthetic pause")

        @registry.register("later", "synthetic queued work", Args, parallel_safe=True, replay_safe=False)
        async def later(ctx, args):
            actions.append("unexpected later work")
            return "done"

        svc.model.script = lambda messages, tools: reply("", call("slow"), call("pause"), call("later"))
        agent = make_agent(svc, registry, ctx)
        running = asyncio.create_task(agent.run("synthetic task"))
        try:
            await asyncio.wait_for(notified.wait(), 3)
            assert not running.done() and not actions
        finally:
            release.set()
        with pytest.raises(RecoveryRequired):
            await asyncio.wait_for(running, 3)
        assert actions == ["finished"]
        assert agent.journal.tool_record("1:0")["type"] == "tool.completed"
        assert agent.journal.tool_record("1:2") is None

    asyncio.run(main())


@pytest.mark.parametrize("pause_kind", ["peer", "rate_limited"])
def test_pause_drains_background_work_and_delivers_its_result_after_resume(services, monkeypatch, pause_kind):
    svc, registry, ctx = setup_agent(services, monkeypatch)
    paused, actions, requests = [False], [], []
    ctx.should_pause = lambda: paused[0]

    async def main():
        release, pause_requested, notified = asyncio.Event(), asyncio.Event(), asyncio.Event()
        causes = []

        def notify_pause(error):
            causes.append(error)
            notified.set()

        ctx.request_pause = notify_pause

        @registry.register("asset", "synthetic slow asset", Args, background_safe=True)
        async def asset(ctx, args):
            actions.append("asset started")
            await release.wait()
            actions.append("asset finished")
            return ToolOutput("synthetic asset ready", ["synthetic-asset"], {"completion_tokens": 7})

        @registry.register("independent", "synthetic independent work", Args)
        async def independent(ctx, args):
            actions.append("independent finished")
            return "done"

        async def chat(messages, tools=None, **kwargs):
            requests.append(messages[:])
            if len(requests) == 1:
                return reply("", call("asset"))
            if len(requests) == 2:
                pause_requested.set()
                if pause_kind == "rate_limited":
                    raise LLMError("synthetic rate limit", code="rate_limited")
                paused[0] = True
                return reply("", call("independent"))
            assert "synthetic asset ready" in str(messages)
            return reply("done")

        svc.model.chat = chat
        agent = make_agent(svc, registry, ctx)
        running = asyncio.create_task(agent.run("synthetic task"))
        try:
            await asyncio.wait_for(pause_requested.wait(), 3)
            await asyncio.wait_for(notified.wait(), 3)
            assert not running.done() and actions == ["asset started"]
            assert causes[0].reason == ("peer_pause" if pause_kind == "peer" else "rate_limited")
        finally:
            release.set()
        with pytest.raises(RunPaused):
            await asyncio.wait_for(running, 3)
        assert actions == ["asset started", "asset finished"]
        assert not agent.journal.pending(registry)
        paused[0] = False
        result = await make_agent(svc, registry, replace(ctx, state={})).run("synthetic task")
        assert result.status == "completed" and result.artifacts == ["synthetic-asset"]
        assert result.usage["completion_tokens"] == (3 if pause_kind == "peer" else 2) * 5 + 7
        assert actions == ["asset started", "asset finished"] + (["independent finished"] if pause_kind == "peer" else [])

    asyncio.run(main())


@pytest.mark.parametrize("notify_early,sibling_pauses", [(False, False), (True, False), (True, True)])
def test_team_connects_pause_signal_and_preserves_finished_sibling(services, monkeypatch, notify_early, sibling_pauses):
    svc = services(lambda messages, tools: reply("done"))
    pid = svc.storage.create_project("synthetic scheduler pause", "web", "2d")["id"]
    team = Team(svc)
    run = dict(id="run_pause", project_id=pid, tasks=[
        dict(id=name, title=name, role="web_engineer", instructions="synthetic task",
             status="pending", depends_on=[]) for name in ("throttled", "inflight", "later")],
        notes=[], mode="expert", runtime_settings=svc.settings.section("agent"))
    monkeypatch.setattr(team, "_task_changed", lambda run, task: None)
    monkeypatch.setattr(team, "_save", lambda run: True)

    async def main():
        started, notified, draining, sibling_finished = (asyncio.Event() for _ in range(4))
        contexts = []
        notifications = []
        cause = RunPaused("synthetic rate limit", "rate_limited")
        def emit(run, event, data, **kwargs):
            if event == "log":
                assert run["pause_reason"] == "rate_limited"
                notifications.append(data)
                notified.set()
        monkeypatch.setattr(team, "_emit", emit)

        async def worker(run, task):
            assert task["id"] != "later"
            if task["id"] == "throttled":
                await started.wait()
                if notify_early:
                    team._ctx(run, task["id"], task["role"]).request_pause(cause)
                    await draining.wait()
                raise cause
            ctx = team._ctx(run, task["id"], task["role"])
            contexts.append(ctx)
            assert not ctx.should_pause()
            started.set()
            await notified.wait()
            assert ctx.should_pause()
            sibling_finished.set()
            if sibling_pauses:
                raise RunPaused("synthetic peer pause", "peer_pause")
            task["status"] = "completed"

        monkeypatch.setattr(team, "_work", worker)
        running = asyncio.create_task(team._run_tasks(run))
        if notify_early:
            try:
                await asyncio.wait_for(sibling_finished.wait(), 3)
                # Leave the initiating task draining while the scheduler sees its sibling finish.
                await asyncio.sleep(0.01)
                assert not running.done() and run["tasks"][2]["status"] == "pending"
            finally:
                draining.set()
        with pytest.raises(RunPaused) as caught:
            await asyncio.wait_for(running, 3)
        assert caught.value is cause and len(notifications) == 1
        assert [task["status"] for task in run["tasks"]] == ["pending", "pending" if sibling_pauses else "completed", "pending"]
        assert not contexts[0].should_pause()

    asyncio.run(main())


def test_rate_limit_pause_survives_restart_and_resumes_without_rewriting(services):
    recovered = [False]

    def script(messages, tools):
        if not tools:
            return reply("done")
        if not tool_results(messages):
            return reply("", call("write_file", path="once.txt", content="synthetic result"))
        if not recovered[0]:
            raise LLMError("synthetic rate limit", code="rate_limited")
        return reply("done")

    svc = services(script)
    pid = svc.storage.create_project("synthetic rate limit pause", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and run["pause_reason"] == "rate_limited"
        assert run["tasks"][0]["status"] == "pending" and not run["pending_calls"]
        assert any(item["path"] == "once.txt" for item in run["tasks"][0]["changes"])
        path = svc.storage.game_dir(pid) / "once.txt"
        modified = path.stat().st_mtime_ns
        requests = len(svc.model.requests)
        restarted = Team(svc)
        await restarted.restore()
        assert not restarted.active and len(svc.model.requests) == requests
        recovered[0] = True
        resumed = restarted.resume(run["id"])
        await restarted.active[run["id"]]
        assert resumed["status"] == "completed" and not resumed.get("pause_reason")
        assert resumed["recovery"]["replans"] == 0
        assert path.stat().st_mtime_ns == modified
        assert path.read_text("utf-8") == "synthetic result"

    asyncio.run(main())
