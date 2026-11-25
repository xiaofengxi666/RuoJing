import asyncio
import json

import pytest
from conftest import call, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.roles import Role
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry


def test_ask_user_pauses_and_resumes_with_the_answer(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("ask_user", question="选哪个方向？", options=["A", "B"]))
        return reply("收到：" + tool_results(messages)[0])

    svc = services(script)
    project = svc.storage.create_project("提问", "web", "2d")
    role = Role("tester", "测试", "测试", "", ["ask_user"])
    ctx = ToolContext(svc, project["id"], run_id="run_ask", task_id="t1", role="tester")
    agent = Agent(role, svc.model, registry, ctx, system="sys")

    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(agent.run("需要用户决定"))

    pending = agent.journal.pending(registry)
    assert error.value.pending == pending
    assert pending and pending[0]["tool"] == "ask_user"
    arguments = json.loads(pending[0]["arguments"])
    assert arguments["question"] == "选哪个方向？"
    assert arguments["options"] == ["A", "B"]

    agent.journal.resolve(pending[0]["key"], "answer", "A")
    resumed = Agent(role, svc.model, registry, ctx, system="sys")
    result = asyncio.run(resumed.run("需要用户决定"))

    assert result.status == "completed"
    assert "收到：A" in result.text
    assert resumed.journal.pending(registry) == []


def test_ask_user_skip_continues_without_an_answer(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("ask_user", question="需要你决定"))
        return reply("继续执行")

    svc = services(script)
    project = svc.storage.create_project("跳过提问", "web", "2d")
    role = Role("tester", "测试", "测试", "", ["ask_user"])
    ctx = ToolContext(svc, project["id"], run_id="run_ask_skip", task_id="t1", role="tester")
    agent = Agent(role, svc.model, registry, ctx, system="sys")

    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("需要用户决定"))
    pending = agent.journal.pending(registry)
    agent.journal.resolve(pending[0]["key"], "skip")
    resumed = Agent(role, svc.model, registry, ctx, system="sys")
    result = asyncio.run(resumed.run("需要用户决定"))

    assert result.status == "completed"
    assert result.text == "继续执行"
    assert not result.tool_errors
    assert resumed.journal.pending(registry) == []


def test_team_resume_routes_an_answer_to_the_ask_user_call(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("ask_user", question="选哪个方向？", options=["A", "B"]))
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("团队提问", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "需要用户决定", mode="expert", role="designer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted"
        pending = run["pending_calls"]
        assert pending and pending[0]["tool"] == "ask_user"
        with pytest.raises(RecoveryRequired):
            team.resume(run["id"], [{
                "session_id": pending[0]["session_id"], "key": pending[0]["key"],
                "decision": "answer", "value": "  ",
            }])
        run = team.resume(run["id"], [{
            "session_id": pending[0]["session_id"], "key": pending[0]["key"],
            "decision": "answer", "value": "A",
        }])
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["tasks"][0]["status"] == "completed"


@pytest.mark.parametrize("restart", [False, True], ids=["while-sibling-runs", "after-restart"])
def test_task_question_releases_slot_and_resumes_only_its_branch(services, monkeypatch, restart):
    writes = []
    def script(messages, tools):
        prompt = next(m["content"] for m in messages if m["role"] == "user")
        if not prompt.startswith("# 任务：choose\n"):
            return reply("独立工作已完成")
        results = tool_results(messages)
        if not results:
            writes.append("before.txt")
            return reply("", call("write_file", path="before.txt", content="once"))
        if len(results) == 1:
            return reply("", call("ask_user", question="采用哪个布局？", scope="task"))
        return reply("确认布局：" + results[-1])

    svc = services(script)
    pid = svc.storage.create_project("任务提问并行恢复", "web", "2d")["id"]
    team = Team(svc)

    async def main():
        release, spare_done, child_done = asyncio.Event(), asyncio.Event(), asyncio.Event()
        original = team._work
        async def work(run, task):
            if task["id"] == "slow":
                await release.wait()
            await original(run, task)
            if task["id"] == "spare":
                spare_done.set()
            if task["id"] == "child":
                child_done.set()
        monkeypatch.setattr(team, "_work", work)
        run = team.start(pid, "确定布局", mode="expert", role="web_engineer")
        tasks = [team._task(tid, "web_engineer", tid, tid, deps) for tid, deps in
                 [("choose", []), ("slow", []), ("spare", []), ("child", ["choose"])]]
        run.update(phase="tasks", tasks=tasks)
        rid = run["id"]
        worker = team.active[rid]
        try:
            await asyncio.wait_for(spare_done.wait(), 8)
            assert [t["status"] for t in tasks] == ["waiting_for_user", "running", "completed", "pending"]
            pending, = run["pending_calls"]
            assert tasks[0]["waiting_calls"] == [pending] and pending["scope"] == "task"
            answer = dict(session_id=pending["session_id"], key=pending["key"], decision="answer", value="双栏")
            if restart:
                release.set()
                await worker
                assert run["status"] == "interrupted" and run["pause_reason"] == "task_questions"
                restored = Team(svc)
                await restored.restore()
                assert not restored.active and restored.get(rid)["pending_calls"] == [pending]
                run = restored.resume(rid, [answer])
                await restored.active[rid]
            else:
                with pytest.raises(RecoveryRequired):
                    team.resume(rid, [answer, {**answer, "key": "stale"}])
                assert run["pending_calls"] == [pending]
                team.resume(rid, [answer])
                await asyncio.wait_for(child_done.wait(), 8)
                assert tasks[1]["status"] == "running" and not run["pending_calls"]
                with pytest.raises(RecoveryRequired):
                    team.resume(rid, [answer])
        finally:
            release.set()
            await worker
        assert run["status"] == "completed", run["error"]
        assert [task["status"] for task in run["tasks"]] == ["completed"] * 4
        assert "双栏" in run["tasks"][0]["result"] and not run["pending_calls"]
        assert writes == ["before.txt"] and run["tasks"][0]["changes"][0]["edits"] == 1

    asyncio.run(main())
