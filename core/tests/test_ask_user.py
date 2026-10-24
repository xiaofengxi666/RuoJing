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
