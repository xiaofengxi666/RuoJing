"""Cooperative pauses with isolated model/tool fixtures; no provider calls."""
import asyncio
from dataclasses import replace
import json
import threading

import pytest

from conftest import FakeModel, call, reply, role_of, tool_results
from test_background_jobs import Args, make_agent, setup_agent
from test_verification import contract, passing_build, qa_model
from ruojing.benchmark import seed_game
from ruojing.delivery import current_delivery
from ruojing.llm import LLMError
from ruojing.runtime.rollout import RecoveryRequired, RunPaused
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolOutput
from ruojing.tools import playtest


@pytest.mark.parametrize("exit_before_pause_settled", [False, True])
def test_user_pause_api_drains_first_write_and_keeps_second_until_resume(tmp_path, monkeypatch, exit_before_pause_settled):
    from conftest import creator_client
    from ruojing.runtime.tools import registry
    from ruojing.services import Services
    from test_gateway_recovery import settled
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    entered, release = threading.Event(), threading.Event()
    writes = []
    original = registry.call

    async def gated(ctx, name, arguments, allowed):
        if name == "write_file":
            path = json.loads(arguments)["path"]
            writes.append(path)
            if path == "first.txt":
                entered.set()
                assert await asyncio.to_thread(release.wait, 10)
        return await original(ctx, name, arguments, allowed)

    monkeypatch.setattr(registry, "call", gated)
    model = FakeModel(lambda m, t: reply("done") if tool_results(m) else reply("",
        call("write_file", path="first.txt", content="one"), call("write_file", path="next.txt", content="two")))
    create_services = Services.create
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: create_services(model=model)))
    with creator_client(monkeypatch) as http:
        pid = http.post("/api/projects", json={"name": "pause", "engine": "web", "dimension": "2d"}).json()["id"]
        start = http.post(f"/api/projects/{pid}/runs", json=dict(mode="expert", role="web_engineer", prompt="write twice"))
        rid = start.json()["id"]
        try:
            assert entered.wait(10)
            http.post(f"/api/runs/{rid}/pause").raise_for_status()
            assert http.get(f"/api/runs/{rid}").json()["pause_reason"] == "user_pause"
        finally:
            release.set()
        assert settled(http, rid)["status"] == "interrupted" and writes == ["first.txt"]
        http.post(f"/api/runs/{rid}/pause").raise_for_status()
        if exit_before_pause_settled:
            # Recreate the durable snapshot just after Pause was acknowledged, before status was settled.
            storage = http.app.state.services.storage
            snapshot = storage.find_run(rid)
            snapshot["status"] = "running"
            storage.save_run(snapshot)
    with creator_client(monkeypatch) as http:
        assert http.get(f"/api/runs/{rid}").json()["status"] == "interrupted" and len(model.requests) == 1
        http.post(f"/api/runs/{rid}/resume", json={}).raise_for_status()
        assert settled(http, rid)["status"] == "completed"
        assert writes == ["first.txt", "next.txt"]
        assert http.post(f"/api/runs/{rid}/pause").status_code == 409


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


@pytest.mark.parametrize("pause_kind", ["peer", "rate_limited", "quota_exceeded", "incomplete_stream"])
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
                if pause_kind != "peer":
                    raise LLMError("synthetic provider error", code=pause_kind)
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
            assert causes[0].reason == {"peer": "peer_pause", "incomplete_stream": "model_connection"}.get(pause_kind, pause_kind)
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


@pytest.mark.parametrize("reason", ["rate_limited", "quota_exceeded"])
@pytest.mark.parametrize("notify_early,sibling_pauses", [(False, False), (True, False), (True, True)])
def test_team_connects_pause_signal_and_preserves_finished_sibling(services, monkeypatch, notify_early, sibling_pauses, reason):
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
        cause = RunPaused("synthetic provider pause", reason)
        def emit(run, event, data, **kwargs):
            if event == "log":
                assert run["pause_reason"] == reason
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


@pytest.mark.parametrize("reason", ["rate_limited", "quota_exceeded", "model_connection"])
def test_provider_pause_survives_restart_and_resumes_without_rewriting(services, reason):

    def script(messages, tools):
        if not tools:
            return reply("done")
        if not tool_results(messages):
            return reply("", call("write_file", path="once.txt", content="synthetic result"))
        if svc.settings.get("llm.api_key") != "replacement-test-key":
            if reason == "model_connection":
                raise LLMError("connection lost", transport_error="ReadTimeout")
            raise LLMError("synthetic provider detail", code=reason)
        return reply("done")

    svc = services(script)
    pid = svc.storage.create_project("synthetic provider pause", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and run["pause_reason"] == reason
        if reason == "quota_exceeded":
            assert "充值" in run["error"] and "synthetic provider detail" not in run["error"]
        assert run["tasks"][0]["status"] == "pending" and not run["pending_calls"]
        assert any(item["path"] == "once.txt" for item in run["tasks"][0]["changes"])
        path = svc.storage.game_dir(pid) / "once.txt"
        modified = path.stat().st_mtime_ns
        requests = len(svc.model.requests)
        restarted = Team(svc)
        await restarted.restore()
        assert not restarted.active and len(svc.model.requests) == requests
        svc.settings.update({"llm": {"api_key": "replacement-test-key"}})
        resumed = restarted.resume(run["id"])
        await restarted.active[run["id"]]
        assert resumed["status"] == "completed" and not resumed.get("pause_reason")
        assert resumed["recovery"]["replans"] == 0
        assert path.stat().st_mtime_ns == modified
        assert path.read_text("utf-8") == "synthetic result"

    asyncio.run(main())


def test_guarded_stream_resume_checks_the_locked_journal_and_ledger(services, monkeypatch):
    from ruojing.runtime.rollout import SessionJournal

    def disconnect(messages, tools):
        raise LLMError("truncated tool generation", code="incomplete_stream")

    async def main():
        svc = services(disconnect)
        pid = svc.storage.create_project("stream checkpoint", "web", "2d")["id"]
        team = Team(svc)
        run = team.start(pid, "检查当前游戏", mode="agent", max_run_tokens=400000, game_wiki_enabled=False)
        rid = run["id"]
        await team.active[rid]
        assert run["pause_reason"] == "model_connection" and run["token_budget"]["unknown_requests"] == 1
        failed = run["session_model_calls"]["task:task"][-1]
        assert failed["unreported_output_reserve"] == svc.model.requests[0]["max_tokens"]
        identity = failed["request_id"]
        for options in (dict(stream_request_id="stale"), dict(stream_request_id=identity, max_run_tokens=500000),
                        dict(stream_request_id=identity, resolutions=[dict(decision="retry")])):
            with pytest.raises(RecoveryRequired):
                team.resume(rid, **options)
        with monkeypatch.context() as changed:
            changed.setattr(SessionJournal, "pending", lambda *_: [dict(resumable=True, tool="external")])
            with pytest.raises(RecoveryRequired):
                team.resume(rid, stream_request_id=identity)
        with monkeypatch.context() as changed:
            get = svc.settings.get
            changed.setattr(svc.settings, "get", lambda key, *args: True if key == "llm.managed_cloud" else get(key, *args))
            with pytest.raises(RecoveryRequired):
                team.resume(rid, stream_request_id=identity)
        with monkeypatch.context() as changed:
            latest = SessionJournal.latest

            def tool_checkpoint(journal, kind):
                stored = latest(journal, kind)
                return {**stored, "execution": {**stored["execution"], "phase": "tools"}} if kind == "checkpoint" else stored

            changed.setattr(SessionJournal, "latest", tool_checkpoint)
            with pytest.raises(RecoveryRequired):
                team.resume(rid, stream_request_id=identity)
        assert not team.active and len(svc.model.requests) == 1
        resumed = team.resume(rid, stream_request_id=identity)
        await team.active[rid]
        assert resumed["resume_count"] == 1 and resumed["token_budget"]["unknown_requests"] == 2
        assert resumed["token_budget"]["used"] > run["token_budget"]["used"]
        second = resumed["session_model_calls"]["task:task"][-1]["request_id"]
        assert second != identity
        with pytest.raises(RecoveryRequired):
            team.resume(rid, stream_request_id=second)
        assert not team.active and len(svc.model.requests) == 2

    asyncio.run(main())


def test_stream_failure_cannot_replenish_the_task_output_limit(services):
    def disconnect(messages, tools):
        raise LLMError("missing finish", code="incomplete_stream")

    async def main():
        svc = services(disconnect)
        svc.settings.update({"agent": {"max_task_output_tokens": 1024}})
        pid = svc.storage.create_project("task output limit", "web", "2d")["id"]
        team = Team(svc)
        run = team.start(pid, "检查工程", mode="agent", max_run_tokens=400000, game_wiki_enabled=False)
        rid = run["id"]
        await team.active[rid]
        failed = run["session_model_calls"]["task:task"][-1]
        assert failed["completion_tokens"] is None and failed["unreported_output_reserve"] == 1024
        resumed = team.resume(rid, stream_request_id=failed["request_id"])
        await team.active[rid]
        assert resumed["tasks"][0]["termination_reason"] == "task_token_budget"
        assert len(svc.model.requests) == 1 and resumed["token_budget"]["used"] == run["token_budget"]["used"]

    asyncio.run(main())


@pytest.mark.parametrize("defer_safe", [True, False])
@pytest.mark.parametrize("error,reason", [(LLMError("insufficient balance", code="quota_exceeded", status=403), "quota_exceeded"),
                                          (LLMError("connection lost", transport_error="ReadError"), "model_connection")])
def test_provider_pause_inside_tool_preserves_its_replay_boundary(services, monkeypatch, defer_safe, error, reason):
    svc, registry, ctx = setup_agent(services, monkeypatch)
    attempts = []

    @registry.register("inspect_artifact", "synthetic tool with a model call", Args, replay_safe=False)
    async def inspect_artifact(ctx, args):
        return (await ctx.chat([{"role": "user", "content": "inspect"}], budget_defer_safe=defer_safe)).content

    def script(messages, tools):
        if not tools:
            attempts.append("inspect")
            if len(attempts) == 1:
                raise error
            return reply("inspection done")
        return reply("done") if tool_results(messages) else reply("", call("inspect_artifact"))

    svc.model.script = script

    async def main():
        agent = make_agent(svc, registry, ctx)
        with pytest.raises(RunPaused) as caught:
            await agent.run("inspect once")
        assert caught.value.reason == reason and attempts == ["inspect"]
        failure = agent.result.model_calls[-1]
        assert failure["source"] == "tool" and failure["error_code"] == error.code
        assert failure["prompt_tokens"] == failure["completion_tokens"] == (0 if error.rejected else None)
        resumed = make_agent(svc, registry, replace(ctx, state={}))
        if defer_safe:
            assert not agent.journal.pending(registry)
            assert agent.journal.tool_record("1:0")["data"]["reason"] == reason
            assert (await resumed.run("inspect once")).status == "completed"
            assert attempts == ["inspect", "inspect"]
        else:
            with pytest.raises(RecoveryRequired) as pending:
                await resumed.run("inspect once")
            assert pending.value.pending[0]["tool"] == "inspect_artifact" and attempts == ["inspect"]

    asyncio.run(main())


@pytest.mark.parametrize("edit_while_offline", [False, True])
def test_resume_web_repair_between_desktop_and_mobile(services, scripted_playtesting, monkeypatch, edit_while_offline):
    devices = []

    async def browser(executable, game, output, scenario, **kwargs):
        devices.append(scenario.device)
        return await scripted_playtesting(executable, game, output, scenario, **kwargs)
    monkeypatch.setattr(playtest, "run_scenario", browser)
    normal_chat = FakeModel.chat
    offline = True
    async def chat(self, messages, tools=None, **kwargs):
        if (offline and isinstance(messages[0]["content"], str) and role_of(messages).startswith("游戏体验")
                and len(tool_results(messages)) == 1):
            raise LLMError("interrupted between device checks", transport_error="ReadTimeout")
        return await normal_chat(self, messages, tools, **kwargs)
    monkeypatch.setattr(FakeModel, "chat", chat)

    def script(messages, tools):
        if role_of(messages).startswith("QA"):
            return qa_model(messages, tools)
        done = tool_results(messages)
        if not done:
            return reply("", call("read_file", path="src/main.js"))
        if len(done) == 1:
            return reply("", call("edit_file", path="src/main.js", edits=[
                dict(old="x = 0; y = 0; render();", new="x = 0; y = 0; moves = 0; render();")]),
                         call("engine_validate"))
        return reply("重开计数已修复")

    async def main():
        nonlocal offline
        svc = services(script)
        svc.build = passing_build
        pid = svc.storage.create_project("重开计数恢复", "web", "2d")["id"]
        seed_game(svc.storage.game_dir(pid), "broken-restart")
        plan = dict(summary="修复并验收重开计数", acceptance=contract(), tasks=[
            dict(id="repair", role="web_engineer", title="修复重开", instructions="让重开时计数归零。",
                 depends_on=[], required_artifacts=["src/main.js"])])
        team = Team(svc)
        run = team.start(pid, "修复重开计数", canvas_plan=plan, quality="low",
                         expert_roles=["web_engineer", "playtester", "qa"], max_run_tokens=400000)
        rid = run["id"]
        await team.active[rid]
        assert (run["status"], run.get("pause_reason")) == ("interrupted", "model_connection"), run["error"]
        assert devices == ["desktop"] and not run["pending_calls"]
        desktop = run["playtest_checkpoint"]["reports"][0]
        used = run["token_budget"]["used"]
        source = svc.storage.game_dir(pid) / "src/main.js"
        assert "y = 0; moves = 0; render();" in source.read_text("utf-8")
        repaired_at = source.stat().st_mtime_ns
        await team.shutdown()

        fresh = services(script)
        fresh.build = passing_build
        if edit_while_offline:
            fresh.storage.write_game_file(pid, "style.css", "/* a new revision */")
        restored = Team(fresh)
        await restored.restore()
        assert not restored.active and not fresh.model.requests
        offline = False
        resumed = restored.resume(rid)
        await restored.active[rid]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["token_budget"]["limit"] == 400000 and resumed["token_budget"]["used"] >= used > 0
        assert source.stat().st_mtime_ns == repaired_at
        maker = next(t for t in resumed["tasks"] if t["id"] == "repair")
        assert [(c["path"], c["edits"]) for c in maker["changes"]] == [("src/main.js", 1)]
        checked = next(t["experience"]["evidence"] for t in resumed["tasks"] if t.get("experience"))
        assert [e["device"] for e in checked] == ["desktop", "mobile"]
        assert all(e["revision"] == fresh.storage.game_revision(pid) for e in checked)
        assert (checked[0]["id"] != desktop["id"]) == edit_while_offline
        assert devices == (["desktop", "desktop", "mobile"] if edit_while_offline else ["desktop", "mobile"])
        if edit_while_offline:
            assert any(desktop["id"] in e["data"].get("message", "") and "桌面" in e["data"]["message"]
                       for e in fresh.bus.history(rid) if e["type"] == "log")
            for task in resumed["tasks"]:
                if task["role"] in {"playtester", "qa"}:
                    assert task["review_results"][0]["session_id"] == f"task:{task['id']}:verify:1"
        assert current_delivery(fresh.storage, pid)["accepted"]
    asyncio.run(main())
