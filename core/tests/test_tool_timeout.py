import asyncio

import pytest
from pydantic import BaseModel

from conftest import call, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import RecoveryRequired, SessionJournal
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolRegistry


class NoArgs(BaseModel):
    pass


def _registry(delay: float, timeout: float, *, parallel_safe: bool = False) -> ToolRegistry:
    registry = ToolRegistry()

    @registry.register("slow_tool", "测试用慢工具", NoArgs, parallel_safe=parallel_safe, timeout=timeout)
    async def slow_tool(ctx, args):
        await asyncio.sleep(delay)
        return "迟到的结果"

    return registry


def test_registry_timeout_returns_a_model_readable_failure(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("工具超时", "web", "2d")
    ctx = ToolContext(svc, project["id"])
    ok, output = asyncio.run(_registry(1, 0.01).call(ctx, "slow_tool", {}, ["slow_tool"]))
    assert ok is False
    assert output.timed_out is True
    assert output.error_code == "TOOL_TIMEOUT"
    assert output.uncertain is True
    assert "执行超过" in output.text
    assert "结果未确认" in output.text


def test_external_cancellation_is_not_converted_to_timeout(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("工具取消", "web", "2d")
    ctx = ToolContext(svc, project["id"])

    async def scenario():
        task = asyncio.create_task(_registry(10, 60).call(ctx, "slow_tool", {}, ["slow_tool"]))
        await asyncio.sleep(0.01)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(scenario())


def test_read_timeout_is_completed_and_does_not_block_success(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("slow_tool"))
        return reply("已检查实际状态")

    svc = services(script)
    project = svc.storage.create_project("读超时", "web", "2d")
    role = Role(id="tester", name="测试", title="测试", description="", tools=["slow_tool"])
    ctx = ToolContext(svc, project["id"], run_id="run_read_timeout", task_id="t1", role=role.id)
    registry = _registry(1, 0.01, parallel_safe=True)
    agent = Agent(role, svc.model, registry, ctx, system="sys")
    result = asyncio.run(agent.run("触发一次只读超时"))

    assert result.status == "completed"
    assert result.diagnostics["tool_timeouts"] == 1
    assert "pending_calls" not in result.diagnostics
    assert agent.journal.pending(registry) == []
    completed = [event for event in agent.journal.events if event["type"] == "tool.completed"]
    assert completed[-1]["data"]["timed_out"] is True


def test_write_timeout_is_recorded_and_pauses_until_resolved(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("slow_tool"))
        return reply("已检查实际状态")

    svc = services(script)
    project = svc.storage.create_project("写超时", "web", "2d")
    role = Role(id="tester", name="测试", title="测试", description="", tools=["slow_tool"])
    ctx = ToolContext(svc, project["id"], run_id="run_write_timeout", task_id="t1", role=role.id)
    registry = _registry(1, 0.01)
    agent = Agent(role, svc.model, registry, ctx, system="sys")
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("触发一次写超时"))
    pending = agent.journal.pending(registry)
    assert pending and pending[0]["tool"] == "slow_tool"
    assert pending[0]["reason"] == "uncertain"
    assert agent.journal.latest("finished") is None
    completed = agent.journal.latest("tool.completed")
    assert completed["error_code"] == "TOOL_TIMEOUT"
    assert completed["uncertain"] is True
    assert len(svc.model.requests) == 1

    agent.journal.resolve(pending[0]["key"], "skip")
    assert agent.journal.pending(registry) == []
    resumed = Agent(role, svc.model, registry, ctx, system="sys")
    result = asyncio.run(resumed.run("触发一次写超时"))
    assert result.status == "completed"
    assert result.diagnostics["tool_timeouts"] == 1
    assert "执行结果未确认" in result.tool_errors[-1]["error"]


def test_expired_task_budget_does_not_dispatch_a_handler(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("过期", "web", "2d")
    registry = ToolRegistry()
    dispatched = []

    @registry.register("write", "write", NoArgs)
    async def write(ctx, args):
        dispatched.append(True)
        return "written"

    async def scenario():
        ctx = ToolContext(svc, project["id"], deadline=asyncio.get_running_loop().time() - 1)
        return await registry.call(ctx, "write", {}, ["write"])

    ok, output = asyncio.run(scenario())
    assert not ok and output.error_code == "TASK_TIME_BUDGET"
    assert not output.uncertain and not dispatched


@pytest.mark.parametrize("parallel_safe", [False, True])
def test_agent_task_deadline_bounds_normal_and_prewarmed_tools(services, parallel_safe):
    svc = services(lambda messages, tools: reply("", call("slow_tool")))
    project = svc.storage.create_project("任务截止时间", "web", "2d")
    registry = _registry(10, 60, parallel_safe=parallel_safe)
    role = Role("tester", "测试", "测试", "", ["slow_tool"])
    ctx = ToolContext(svc, project["id"], role=role.id)
    agent = Agent(role, svc.model, registry, ctx, system="sys")
    agent.max_task_seconds = 0.1

    async def scenario():
        # A test-level guard catches a missing task deadline without waiting 60 seconds.
        async with asyncio.timeout(2):
            return await agent.run("截止前完成")

    result = asyncio.run(scenario())
    assert result.status == "incomplete"
    assert result.termination_reason == ("task_time_budget" if parallel_safe else "uncertain_tool")
    assert result.diagnostics["tool_timeouts"] == 1
    assert len(svc.model.requests) == 1


def test_internal_timeout_does_not_claim_the_registry_deadline_expired(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("内部超时", "web", "2d")
    registry = ToolRegistry()

    @registry.register("inner", "inner", NoArgs, timeout=600)
    async def inner(ctx, args):
        raise TimeoutError("untrusted provider details")

    ok, output = asyncio.run(registry.call(ToolContext(svc, project["id"]), "inner", {}, ["inner"]))
    assert not ok and output.error_code == "TOOL_TIMEOUT" and output.uncertain
    assert "内部调用超时" in output.text and "600" not in output.text
    assert "untrusted" not in output.text


def test_suppressed_timeout_cancellation_is_still_a_timeout(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("取消被吞掉", "web", "2d")
    registry = ToolRegistry()

    @registry.register("cleanup", "cleanup", NoArgs, timeout=0.01)
    async def cleanup(ctx, args):
        try:
            await asyncio.sleep(10)
        except asyncio.CancelledError:
            return "partial"

    ok, output = asyncio.run(registry.call(ToolContext(svc, project["id"]), "cleanup", {}, ["cleanup"]))
    assert not ok and output.uncertain and output.error_code == "TOOL_TIMEOUT"


@pytest.mark.parametrize("timeout", [0, -1, float("nan"), float("inf")])
def test_invalid_tool_deadlines_are_rejected(timeout):
    with pytest.raises(ValueError):
        ToolRegistry().register("invalid", "invalid", NoArgs, timeout=timeout)


def test_external_cancellation_keeps_the_mutation_pending(services):
    svc = services(lambda messages, tools: reply("", call("slow_tool")))
    project = svc.storage.create_project("取消恢复", "web", "2d")
    registry = _registry(10, 60)
    role = Role("tester", "测试", "测试", "", ["slow_tool"])
    ctx = ToolContext(svc, project["id"], run_id="run_cancel", task_id="t1", role=role.id)
    agent = Agent(role, svc.model, registry, ctx, system="sys")

    async def scenario():
        async with asyncio.timeout(2):
            task = asyncio.create_task(agent.run("执行"))
            while not getattr(agent, "journal", None) or not agent.journal.latest("tool.started"):
                await asyncio.sleep(0)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    asyncio.run(scenario())
    assert agent.journal.pending(registry)
    assert agent.journal.latest("tool.completed") is None
    assert agent.journal.latest("finished") is None


def test_team_write_timeout_remains_resumable_without_repeating_the_write(services, monkeypatch):
    from ruojing.runtime.tools import registry

    svc = services(lambda messages, tools: reply("已核对") if tool_results(messages) else
                   reply("", call("write_file", path="once.txt", content="written")))
    project = svc.storage.create_project("写入后超时", "web", "2d")
    tool = registry._tools["write_file"]
    original, writes = tool.handler, []

    async def delayed(ctx, args):
        await original(ctx, args)
        writes.append(args.path)
        await asyncio.sleep(10)

    monkeypatch.setattr(tool, "handler", delayed)
    monkeypatch.setattr(tool, "timeout", 0.05)

    async def scenario():
        team = Team(svc)
        run = team.start(project["id"], "写入文件", mode="expert", role="web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        assert run["pending_calls"][0]["reason"] == "uncertain"
        assert writes == ["once.txt"]
        pending = run["pending_calls"][0]
        restored = Team(svc)
        run = restored.resume(run["id"], [{"session_id": pending["session_id"], "key": pending["key"],
                                           "decision": "skip"}])
        await restored.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert writes == ["once.txt"]
        assert (svc.storage.game_dir(project["id"]) / "once.txt").read_text() == "written"

    asyncio.run(scenario())


def test_same_model_batch_stops_before_the_next_tool_when_time_is_spent(services, monkeypatch):
    svc = services(lambda messages, tools: reply("", call("write"), call("later")))
    project = svc.storage.create_project("批次截止时间", "web", "2d")
    registry, writes = ToolRegistry(), []

    @registry.register("write", "write", NoArgs)
    async def write(ctx, args):
        writes.append("write")
        return "written"

    @registry.register("later", "later", NoArgs)
    async def later(ctx, args):
        writes.append("later")
        return "should not run"

    role = Role("tester", "测试", "测试", "", ["write", "later"])
    agent = Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="sys")
    monkeypatch.setattr(agent, "_elapsed", lambda: agent.max_task_seconds if writes else 0)
    result = asyncio.run(agent.run("执行"))
    assert writes == ["write"] and result.termination_reason == "task_time_budget"


def test_prewarmed_state_does_not_replace_the_durable_call_key(services, monkeypatch):
    svc = services(lambda messages, tools: reply("完成") if tool_results(messages) else reply("", call("read")))
    project = svc.storage.create_project("预热恢复", "web", "2d")
    registry, reads = ToolRegistry(), []

    @registry.register("read", "read", NoArgs, parallel_safe=True)
    async def read(ctx, args):
        reads.append(1)
        ctx.writable_state()["file_revisions"] = {"once.txt": "revision"}
        return "read once"

    role = Role("tester", "测试", "测试", "", ["read"])
    ctx = ToolContext(svc, project["id"], run_id="run_prewarm", task_id="t1", role=role.id)
    append = SessionJournal.append

    def crash_after_result(self, kind, data):
        append(self, kind, data)
        if kind == "tool.completed":
            raise asyncio.CancelledError()

    monkeypatch.setattr(SessionJournal, "append", crash_after_result)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("执行"))
    monkeypatch.setattr(SessionJournal, "append", append)
    resumed = Agent(role, svc.model, registry, ctx, system="sys")
    result = asyncio.run(resumed.run("执行"))
    assert result.status == "completed" and reads == [1]
    assert resumed.journal.tool_record("1:0")["type"] == "tool.completed"


def test_legacy_uncertain_event_is_readable_and_cannot_be_resolved_with_an_answer(tmp_path):
    identity = {"project_id": "p", "run_id": "r", "session_id": "s", "role": "tester"}
    journal = SessionJournal(tmp_path, identity)
    journal.append("tool.uncertain", {"key": "1:0", "call": {"id": "c", "name": "write", "arguments": "{}"}})
    restored = SessionJournal.existing(journal.path)
    assert restored.pending(ToolRegistry())[0]["reason"] == "uncertain"
    with pytest.raises(RecoveryRequired):
        restored.resolve("1:0", "answer", "allowed")
    restored.resolve("1:0", "skip")
    assert not restored.pending(ToolRegistry())
