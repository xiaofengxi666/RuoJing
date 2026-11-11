"""Offline delegation scenarios; scripted model responses, no provider requests."""
import asyncio
import json
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.events import now
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunBudgetPause
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.subagents import READ_TOOLS
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry


def is_child(messages):
    return "# 只读子代理" in messages[0]["content"]


def delegation(title="定位实现"):
    return call("delegate_task", title=title, instructions="读取 logic.js，说明分数增加的数值和文件路径。")


def test_subagent_tool_schema_snapshot(services):
    from test_runtime_snapshots import assert_snapshot
    services(lambda m, t: reply("unused"))
    assert_snapshot("subagent_tool_schema.json", registry.specs(["delegate_task"]))


def make_parent(svc, *, stage_limit=0, permission_mode="auto"):
    svc.reload()
    project = svc.storage.create_project("isolated subagent fixture", "web", "2d")
    svc.storage.write_game_file(project["id"], "logic.js", "export const scoreIncrement = 7;\n")
    team = Team(svc)
    task = team._task("inspect", "web_engineer", "检查", "调查代码")
    task["status"] = "running"
    if stage_limit:
        task["max_stage_tokens"] = stage_limit
    run = dict(id="run_subagents", project_id=project["id"], prompt="fixture", mode="expert",
               role="web_engineer", tasks=[task], status="running", created_at=now(), finished_at=None,
               runtime_settings=svc.settings.section("agent"), context={}, usage={}, permission_mode=permission_mode)
    team.runs[run["id"]] = run
    return team, run, task


def parent_agent(team, run, *, tools=None):
    ctx = team._ctx(run, "inspect", "web_engineer")
    role = team.services.roles["web_engineer"]
    if tools is not None:
        role = replace(role, tools=tools)
    return Agent(role, team.services.model, registry, ctx, system="Parent fixture", max_steps=8)


def test_real_team_entry_delivers_isolated_child_and_counts_usage_once(services):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            assert "PARENT_PRIVATE_SENTINEL" not in str(messages)
            assert {tool["function"]["name"] for tool in tools} <= READ_TOOLS
            return reply("", call("read_file", path="logic.js")) if not outputs else reply("logic.js: scoreIncrement = 7")
        if not tools:
            return reply("交付说明")
        if not outputs:
            assert "delegate_task" in {tool["function"]["name"] for tool in tools}
            return reply("", delegation())
        assert '"status": "completed"' in outputs[0]
        assert "scoreIncrement = 7" in outputs[0]
        return reply("已收到子代理证据。")

    svc = services(script)
    project = svc.storage.create_project("team child fixture", "web", "2d")
    svc.storage.write_game_file(project["id"], "logic.js", "export const scoreIncrement = 7;\n")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "PARENT_PRIVATE_SENTINEL", mode="expert", role="web_engineer")
        await asyncio.wait_for(team.active[run["id"]], 5)
        assert run["status"] == "completed", run.get("error")
        child, = run["tasks"][0]["subagents"]
        assert child["status"] == "completed" and child["steps"] == 2
        assert child["usage"] == {"prompt_tokens": 20, "completion_tokens": 10}
        assert run["usage"] == {"prompt_tokens": len(svc.model.requests) * 10,
                                "completion_tokens": len(svc.model.requests) * 5}
        assert svc.storage.find_run(run["id"])["tasks"][0]["subagents"] == [child]
        events = svc.bus.history(run["id"])
        assert any(e["type"] == "tool.completed" and e["data"].get("subagent_id") == child["id"] for e in events)
        assert len([j for j in team._journals(run) if j.identity["session_id"] == child["session_id"]]) == 1

    asyncio.run(main())


def test_background_child_overlaps_parent_work_without_polling_or_task_slot_deadlock(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.jobs.FOREGROUND_SECONDS", 0.005)
    svc = services(lambda m, t: reply("unused"))
    svc.settings.update({"concurrency": {"tasks": 1, "subagents": 1, "llm": 2}})
    team, run, task = make_parent(svc)

    async def main():
        release, waiting = asyncio.Event(), asyncio.Event()
        parent_requests = []

        async def chat(messages, tools=None, **kwargs):
            if is_child(messages):
                await release.wait()
                return reply("child evidence")
            parent_requests.append(json.loads(json.dumps(messages)))
            if not tool_results(messages):
                return reply("", delegation())
            if "child evidence" in str(messages):
                return reply("all done")
            if len(tool_results(messages)) == 1:
                assert "background_job" in str(messages)
                return reply("", call("read_file", path="logic.js"))
            waiting.set()
            return reply("waiting for the child")

        svc.model.chat = chat
        agent = parent_agent(team, run)
        active = asyncio.create_task(agent.run("inspect"))
        await asyncio.wait_for(waiting.wait(), 3)
        count = len(parent_requests)
        await asyncio.sleep(0.03)
        assert len(parent_requests) == count and not active.done()
        assert task["subagents"][0]["status"] == "running"
        release.set()
        assert (await asyncio.wait_for(active, 3)).status == "completed"
        assert "child evidence" in str(agent.messages)
        assert not agent.jobs.running

    asyncio.run(main())


def test_parent_cancellation_reaps_running_and_queued_children(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.jobs.FOREGROUND_SECONDS", 0.005)
    svc = services(lambda m, t: reply("unused"))
    svc.settings.update({"concurrency": {"subagents": 1, "llm": 2}})
    team, run, task = make_parent(svc)

    async def main():
        waiting, child_stopped = asyncio.Event(), asyncio.Event()

        async def chat(messages, tools=None, **kwargs):
            if is_child(messages):
                try:
                    await asyncio.Event().wait()
                finally:
                    child_stopped.set()
            count = len(tool_results(messages))
            if count < 2:
                return reply("", delegation(f"child {count}"))
            waiting.set()
            return reply("waiting")

        svc.model.chat = chat
        agent = parent_agent(team, run)
        active = asyncio.create_task(agent.run("inspect"))
        await asyncio.wait_for(waiting.wait(), 3)
        assert {child["status"] for child in task["subagents"]} == {"pending", "running"}
        active.cancel()
        with pytest.raises(asyncio.CancelledError):
            await active
        assert child_stopped.is_set()
        assert all(child["status"] == "cancelled" for child in task["subagents"])
        assert not agent.jobs.running
        assert svc.lanes.use("subagents").in_use == 0

    asyncio.run(main())


def test_child_permissions_stay_read_only_even_with_full_parent_access(services):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            names = {tool["function"]["name"] for tool in tools}
            assert names <= READ_TOOLS
            if not outputs:
                return reply("", call("write_file", path="should-not-exist.txt", content="no"), delegation("nested"))
            assert all("不能使用工具" in text for text in outputs)
            return reply("只读范围已确认")
        return reply("done") if outputs else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc, permission_mode="full")
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed"
    assert len(task["subagents"]) == 1
    assert task["subagents"][0]["status"] == "completed"
    assert task["subagents"][0]["steps"] == 2
    assert not (svc.storage.game_dir(run["project_id"]) / "should-not-exist.txt").exists()


def test_child_tools_are_intersection_with_parent_and_delegation_can_be_disabled(services):
    def script(messages, tools):
        if is_child(messages):
            assert {tool["function"]["name"] for tool in tools} == {"read_file", "read_notes", "read_tool_output"}
            return reply("limited child")
        return reply("done") if tool_results(messages) else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc)
    asyncio.run(parent_agent(team, run, tools=["read_file"]).run("inspect"))
    assert task["subagents"][0]["result"] == "limited child"
    run["runtime_settings"]["max_subagents"] = 0
    assert "delegate_task" not in parent_agent(team, run).allowed_tools


def test_child_count_limit_and_incomplete_status_are_reported_to_parent(services):
    def script(messages, tools):
        if is_child(messages):
            if tools:
                return reply("", call("read_file", path="logic.js"))
            return reply("尚未完成调查")
        outputs = tool_results(messages)
        if len(outputs) < 2:
            return reply("", delegation(f"attempt {len(outputs)}"))
        assert '"status": "incomplete"' in outputs[0]
        assert "子代理额度已用完" in outputs[1]
        return reply("已记录未完成情况")

    svc = services(script)
    svc.settings.update({"agent": {"max_subagents": 1, "max_subagent_steps": 1}})
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert len(task["subagents"]) == 1
    assert task["subagents"][0]["termination_reason"] == "max_steps"
    assert len(result.tool_errors) == 2


def test_parent_stage_budget_pauses_child_and_resumes_same_session(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)

    def script(messages, tools):
        value = reply("child evidence") if is_child(messages) else (
            reply("done") if tool_results(messages) else reply("", delegation()))
        value.usage = {"prompt_tokens": 100, "completion_tokens": 100}
        return value

    svc = services(script)
    team, run, task = make_parent(svc, stage_limit=500)

    async def main():
        with pytest.raises(RunBudgetPause):
            await parent_agent(team, run).run("inspect")
        child, = task["subagents"]
        assert child["status"] == "pending"
        assert len(svc.model.requests) == 1
        budget = team._budget(run)
        assert budget.snapshot("inspect")["used"] == 200
        budget.increase(2000, "inspect")
        # 夹具直接驱动 Agent；真实运行由 Team 在任务轮结束时清除协作暂停标记。
        team._pausing.pop(run["id"], None)
        result = await parent_agent(team, run).run("inspect")
        assert result.status == "completed"
        assert task["subagents"] == [child] and child["status"] == "completed"
        assert budget.snapshot("inspect")["used"] == 600
        assert run["usage"] == {"prompt_tokens": 300, "completion_tokens": 300}

    asyncio.run(main())


def test_finished_child_replays_after_parent_result_was_not_checkpointed(services, monkeypatch):
    def script(messages, tools):
        if is_child(messages):
            return reply("saved child evidence")
        return reply("done") if tool_results(messages) else reply("", delegation())

    svc = services(script)
    team, run, task = make_parent(svc)
    original = SessionJournal.append
    dropped = False

    def interrupted_append(journal, kind, data):
        nonlocal dropped
        if kind == "tool.completed" and journal.identity["session_id"] == "task:inspect" and not dropped:
            dropped = True
            raise asyncio.CancelledError()
        return original(journal, kind, data)

    async def main():
        monkeypatch.setattr(SessionJournal, "append", interrupted_append)
        with pytest.raises(asyncio.CancelledError):
            await parent_agent(team, run).run("inspect")
        assert task["subagents"][0]["status"] == "completed"
        assert len(svc.model.requests) == 2
        monkeypatch.setattr(SessionJournal, "append", original)
        # Reload the persisted run as a new coordinator would after restart.
        restored = svc.storage.find_run(run["id"])
        fresh = Team(svc)
        result = await parent_agent(fresh, restored).run("inspect")
        assert result.status == "completed"
        assert len(svc.model.requests) == 3
        assert len(restored["tasks"][0]["subagents"]) == 1
        assert restored["usage"] == {"prompt_tokens": 30, "completion_tokens": 15}
        journals = list(rollout_dir(svc.storage, run["project_id"], run["id"]).glob("*.jsonl"))
        assert len(journals) == 2

    asyncio.run(main())


def test_team_resume_after_shared_budget_pause_keeps_one_child(services, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)

    def script(messages, tools):
        value = reply("child evidence") if is_child(messages) else (
            reply("done") if not tools or tool_results(messages) else reply("", delegation()))
        value.usage = {"prompt_tokens": 100, "completion_tokens": 100}
        return value

    svc = services(script)
    svc.settings.update({"agent": {"max_run_tokens": 500}})
    project = svc.storage.create_project("resumable child fixture", "web", "2d")

    async def main():
        original = Team(svc)
        run = original.start(project["id"], "只读检查", mode="expert", role="web_engineer")
        await asyncio.wait_for(original.active[run["id"]], 5)
        assert run["status"] == "interrupted"
        assert run["pause_reason"] == "run_token_budget"
        child_id = run["tasks"][0]["subagents"][0]["id"]
        restored = Team(svc)
        resumed = restored.resume(run["id"], max_run_tokens=4000)
        await asyncio.wait_for(restored.active[run["id"]], 5)
        assert resumed["status"] == "completed", resumed.get("error")
        assert [child["id"] for child in resumed["tasks"][0]["subagents"]] == [child_id]
        assert len([request for request in svc.model.requests if is_child(request["messages"])]) == 1
        assert sum(resumed["usage"].values()) == len(svc.model.requests) * 200

    asyncio.run(main())


def test_child_output_budget_caps_requests_and_reports_incomplete(services):
    def script(messages, tools):
        if is_child(messages):
            value = reply("", call("read_file", path="logic.js"))
            value.usage = {"prompt_tokens": 10, "completion_tokens": 1024}
            return value
        outputs = tool_results(messages)
        if outputs:
            assert "task_token_budget" in outputs[0]
            return reply("已收到未完成结果")
        return reply("", delegation())

    svc = services(script)
    svc.settings.update({"agent": {"max_subagent_output_tokens": 1024}})
    team, run, task = make_parent(svc)
    result = asyncio.run(parent_agent(team, run).run("inspect"))
    assert result.status == "completed" and result.tool_errors
    child, = task["subagents"]
    assert child["status"] == "incomplete" and child["termination_reason"] == "task_token_budget"
    requests = [request for request in svc.model.requests if is_child(request["messages"])]
    assert len(requests) == 1 and requests[0]["max_tokens"] <= 1024


@pytest.mark.parametrize("key,value", [("max_subagents", -1), ("max_subagents", 9), ("max_subagents", True),
                                      ("max_subagent_steps", 0), ("max_subagent_steps", 25),
                                      ("max_subagent_output_tokens", 1), ("max_subagent_seconds", 601)])
def test_subagent_settings_reject_invalid_values_before_saving(tmp_path, key, value):
    from ruojing.config import Settings
    settings = Settings(tmp_path / "settings.json")
    with pytest.raises(ValueError):
        settings.update({"agent": {key: value}})
    assert not settings.path.exists()
