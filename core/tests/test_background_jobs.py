"""Offline runtime tests: fake asset work, no model/provider requests."""
import asyncio
import json

import pytest
from pydantic import BaseModel

from conftest import call, reply
from ruojing.runtime import jobs
from ruojing.runtime.agent import Agent
from ruojing.runtime.inbox import RunInbox
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import RecoveryRequired, SessionJournal, rollout_dir
from ruojing.runtime.tools import ToolContext, ToolOutput, ToolRegistry


class Args(BaseModel):
    pass


def setup_agent(services, monkeypatch):
    monkeypatch.setattr(jobs, "FOREGROUND_SECONDS", 0.01)
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("synthetic background job test", "web", "2d")["id"]
    reg = ToolRegistry()
    ctx = ToolContext(svc, pid, run_id="run_jobs", task_id="asset", session_id="task:asset")
    return svc, reg, ctx


def make_agent(svc, reg, ctx, **kwargs):
    return Agent(Role("test", "test", "test", "", reg.names()), svc.model, reg, ctx, system="fixture", **kwargs)


def test_independent_work_overlaps_asset_and_idle_wait_does_not_poll_model(services, monkeypatch):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        release, waiting = asyncio.Event(), asyncio.Event()
        requests, actions = [], []

        @reg.register("asset", "fixture asset", Args, background_safe=True)
        async def asset(ctx, args):
            actions.append("start")
            await release.wait()
            actions.append("finish")
            return ToolOutput("synthetic asset ready", ["fixture-asset"], {"completion_tokens": 7})

        @reg.register("independent", "fixture independent work", Args)
        async def independent(ctx, args):
            assert not release.is_set()
            actions.append("independent")
            return "independent work done"

        async def chat(messages, tools=None, **kwargs):
            requests.append(json.loads(json.dumps(messages)))
            if len(requests) == 1:
                return reply("", call("asset"))
            if len(requests) == 2:
                assert "background_job" in str(messages)
                return reply("", call("independent"))
            if len(requests) == 3:
                waiting.set()
                return reply("waiting for the asset")
            assert "synthetic asset ready" in str(messages)
            return reply("done with asset")

        svc.model.chat = chat
        agent = make_agent(svc, reg, ctx)
        task = asyncio.create_task(agent.run("make asset"))
        await asyncio.wait_for(waiting.wait(), 3)
        await asyncio.sleep(0.04)
        assert not task.done() and len(requests) == 3
        release.set()
        result = await asyncio.wait_for(task, 3)
        assert result.status == "completed"
        assert result.artifacts == ["fixture-asset"]
        assert result.usage["completion_tokens"] == 4 * 5 + 7
        assert actions == ["start", "independent", "finish"]
        assert not agent.jobs.running

    asyncio.run(main())


def test_targeted_input_wakes_waiting_expert_without_waking_other_tasks(services, monkeypatch):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        release, waiting, steered = asyncio.Event(), asyncio.Event(), asyncio.Event()
        run = {"steering": []}
        inbox = RunInbox(run)
        ctx.steering = lambda: inbox.messages("asset")
        ctx.wait_for_steering = lambda after: inbox.wait("asset", after)

        @reg.register("asset", "fixture asset", Args, background_safe=True)
        async def asset(ctx, args):
            await release.wait()
            return "ready"

        count = 0
        async def chat(messages, tools=None, **kwargs):
            nonlocal count
            count += 1
            if count == 1:
                return reply("", call("asset"))
            if count == 2:
                waiting.set()
            if "use blue" in str(messages):
                steered.set()
            return reply("waiting" if not release.is_set() else "done")

        svc.model.chat = chat
        task = asyncio.create_task(make_agent(svc, reg, ctx).run("asset"))
        await asyncio.wait_for(waiting.wait(), 3)
        run["steering"].append({"id": "other", "seq": 1, "text": "unrelated", "target_task_id": "code", "status": "queued"})
        inbox.notify()
        await asyncio.sleep(0.03)
        assert count == 2
        run["steering"].append({"id": "one", "seq": 2, "text": "use blue", "target_task_id": "asset", "status": "queued"})
        inbox.notify()
        await asyncio.wait_for(steered.wait(), 3)
        assert not release.is_set() and not task.done()
        assert not run["steering"][0].get("received")
        assert run["steering"][1]["received_by"] == ["task:asset"]
        release.set()
        assert (await asyncio.wait_for(task, 3)).status == "completed"

    asyncio.run(main())


def test_completed_result_survives_lost_wakeup_without_regenerating(services, monkeypatch):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        release, sampling = asyncio.Event(), asyncio.Event()
        generated = []

        @reg.register("asset", "fixture asset", Args, background_safe=True)
        async def asset(ctx, args):
            generated.append(1)
            await release.wait()
            return ToolOutput("durable result", ["fixture-asset"], {"completion_tokens": 9})

        calls = 0
        async def chat(messages, tools=None, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                return reply("", call("asset"))
            sampling.set()
            await asyncio.Event().wait()

        svc.model.chat = chat
        agent = make_agent(svc, reg, ctx)
        task = asyncio.create_task(agent.run("asset"))
        await asyncio.wait_for(sampling.wait(), 3)
        release.set()
        async def committed():
            while not any(e["type"] == "tool.completed" for e in agent.journal.events):
                await asyncio.sleep(0)
        await asyncio.wait_for(committed(), 3)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

        seen = []
        async def resumed(messages, tools=None, **kwargs):
            seen.append(json.loads(json.dumps(messages)))
            return reply("done")
        svc.model.chat = resumed
        result = await make_agent(svc, reg, ctx).run("asset")
        assert result.status == "completed" and generated == [1]
        assert result.artifacts == ["fixture-asset"]
        assert result.usage["completion_tokens"] == 5 + 9 + 5
        assert sum("durable result" in str(m.get("content")) for m in seen[0]) == 1

    asyncio.run(main())


@pytest.mark.parametrize("decision", ["skip", "retry"])
def test_interrupted_asset_requires_explicit_resolution(services, monkeypatch, decision):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        entered, release, cleaned = asyncio.Event(), asyncio.Event(), asyncio.Event()
        generated = []

        @reg.register("asset", "fixture external operation", Args, background_safe=True)
        async def asset(ctx, args):
            generated.append(1)
            from ruojing.providers.task_receipts import record
            record("fixture-provider", "fixture-remote-task", "generate")
            entered.set()
            try:
                await release.wait()
                return "ready"
            finally:
                cleaned.set()

        async def chat(messages, tools=None, **kwargs):
            if not any(m["role"] == "tool" for m in messages):
                return reply("", call("asset"))
            return reply("waiting")
        svc.model.chat = chat
        agent = make_agent(svc, reg, ctx)
        task = asyncio.create_task(agent.run("asset"))
        await asyncio.wait_for(entered.wait(), 3)
        await asyncio.sleep(0.03)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        assert cleaned.is_set() and not agent.jobs.running
        with pytest.raises(RecoveryRequired):
            await make_agent(svc, reg, ctx).run("asset")
        journal = SessionJournal.existing(next(rollout_dir(svc.storage, ctx.project_id, ctx.run_id).glob("*.jsonl")))
        pending = journal.pending(reg)
        assert len(pending) == 1
        assert pending[0]["external_tasks"] == [{"provider": "fixture-provider", "task_id": "fixture-remote-task", "operation": "generate"}]
        assert "fixture-remote-task" in pending[0]["message"]
        journal.resolve(pending[0]["key"], decision)
        release.set()
        result = await make_agent(svc, reg, ctx).run("asset")
        assert result.status == "completed"
        assert len(generated) == (2 if decision == "retry" else 1)

    asyncio.run(main())


def test_final_report_is_barrier_for_pending_assets(services, monkeypatch):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        release, reporting = asyncio.Event(), asyncio.Event()
        reports = []

        @reg.register("asset", "fixture", Args, background_safe=True)
        async def asset(ctx, args):
            await release.wait()
            return "asset ready"

        @reg.register("finish", "fixture report", Args)
        async def finish(ctx, args):
            assert release.is_set()
            reports.append(1)
            return "submitted"

        async def chat(messages, tools=None, **kwargs):
            if not any(m["role"] == "tool" for m in messages):
                return reply("", call("asset"))
            reporting.set()
            return reply("", call("finish"))
        svc.model.chat = chat
        task = asyncio.create_task(make_agent(svc, reg, ctx, stop_tools=frozenset({"finish"})).run("asset"))
        await asyncio.wait_for(reporting.wait(), 3)
        await asyncio.sleep(0.03)
        assert not reports and not task.done()
        release.set()
        result = await asyncio.wait_for(task, 3)
        assert result.status == "completed" and not result.tool_errors
        assert reports == [1]

    asyncio.run(main())


def test_duplicate_pending_asset_reuses_job(services, monkeypatch):
    svc, reg, ctx = setup_agent(services, monkeypatch)

    async def main():
        release, waiting = asyncio.Event(), asyncio.Event()
        generated, handles = [], []

        @reg.register("asset", "fixture", Args, background_safe=True)
        async def asset(ctx, args):
            generated.append(1)
            await release.wait()
            return "ready"

        count = 0
        async def chat(messages, tools=None, **kwargs):
            nonlocal count
            count += 1
            if count <= 2:
                return reply("", call("asset"))
            if count == 3:
                handles.extend(json.loads(m["content"])["background_job"] for m in messages if m["role"] == "tool")
                waiting.set()
            return reply("waiting" if not release.is_set() else "done")
        svc.model.chat = chat
        task = asyncio.create_task(make_agent(svc, reg, ctx).run("asset"))
        await asyncio.wait_for(waiting.wait(), 3)
        release.set()
        assert (await asyncio.wait_for(task, 3)).status == "completed"
        assert generated == [1] and len(handles) == 2 and handles[0] == handles[1]

    asyncio.run(main())


def test_inbox_does_not_lose_input_sent_before_wait_starts():
    async def main():
        run = {"steering": []}
        inbox = RunInbox(run)
        task = asyncio.create_task(inbox.wait("asset", 0))
        run["steering"].append({"seq": 1, "status": "queued", "target_task_id": "asset"})
        inbox.notify()
        await asyncio.wait_for(task, 1)
        assert inbox.messages("code") == []
        run["steering"].append({"seq": 2, "status": "queued"})
        assert len(inbox.messages("code")) == 1
    asyncio.run(main())


def test_inbox_restores_read_receipts_only_for_matching_task_journals():
    class Journal:
        def __init__(self, session_id, cursor):
            self.identity = {"session_id": session_id}
            self.cursor = cursor
        def snapshot(self):
            return {"execution": {"steering_seen": self.cursor}}

    run = {"steering": [
        {"id": "one", "seq": 1, "status": "queued", "target_task_id": "asset"},
        {"id": "two", "seq": 2, "status": "queued"},
    ]}
    inbox = RunInbox(run)
    assert inbox.restore_receipts([Journal("task:asset", 2), Journal("task:code", 1)])
    assert run["steering"][0]["received_by"] == ["task:asset"]
    assert run["steering"][1]["received_by"] == ["task:asset"]
    assert run["steering"][1]["received"] is True
    assert inbox.restore_receipts([Journal("task:asset", 2), Journal("task:code", 1)]) is False
