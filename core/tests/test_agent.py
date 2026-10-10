import asyncio

import pytest
from pydantic import BaseModel

from conftest import call, reply, tool_results

from ruojing.llm import LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, ToolRegistry, registry


def test_parallel_tool_calls_and_validation_errors(services):
    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            return reply("写两个文件", call("write_file", path="a.js", content="export const a = 1;\n"),
                         call("write_file", path="src/b.js", content="export const b = 2;\n"),
                         call("read_file"))  # missing "path": validation error goes back to the model
        return reply("完成：a.js 与 src/b.js")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], run_id="run_x", task_id="t1", role=role.id)
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("做点事"))
    assert result.text == "完成：a.js 与 src/b.js"
    assert result.status == "completed"
    assert result.termination_reason == "final_response"
    assert [failure["tool"] for failure in result.tool_errors] == ["read_file"]
    game = svc.storage.game_dir(project["id"])
    assert (game / "a.js").read_text() == "export const a = 1;\n"
    assert (game / "src/b.js").is_file()
    second = svc.model.requests[1]["messages"]
    assert any("参数校验失败" in m for m in tool_results(second))
    types = [e["type"] for e in svc.bus.history("run_x")]
    assert types.count("tool.started") == 3 and types.count("tool.completed") == 3


def test_role_cannot_use_foreign_tools(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="x.txt", content="no"))
        return reply("好的")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["qa"]
    ctx = ToolContext(svc, project["id"], role=role.id)
    asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("测试"))
    assert not (svc.storage.game_dir(project["id"]) / "x.txt").exists()
    assert "不能使用工具 write_file" in tool_results(svc.model.requests[1]["messages"])[0]


def test_paths_cannot_escape_the_project(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="../../evil.txt", content="x"))
        return reply("ok")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"], role=role.id), system="s").run("x"))
    assert "路径越界" in tool_results(svc.model.requests[1]["messages"])[0]


def test_step_exhaustion_remains_incomplete_despite_success_summary(services):
    def script(messages, tools):
        if tools:
            return reply("", call("write_file", path="partial.js", content="// partial"))
        # Even a provider ignoring tool_choice must not execute tools during the last summary.
        return reply("全部完成", call("write_file", path="too_late.js", content="no"))

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"], role=role.id),
                               system="sys", max_steps=1).run("实现游戏"))
    assert result.status == "incomplete"
    assert result.termination_reason == "max_steps"
    assert result.text == "全部完成"
    assert result.steps == 1
    assert result.usage == {"prompt_tokens": 20, "completion_tokens": 10}
    assert "partial.js" in result.artifacts
    assert not (svc.storage.game_dir(project["id"]) / "too_late.js").exists()


@pytest.mark.parametrize("content", ["", "  \n", None])
def test_empty_final_response_is_incomplete(services, content):
    svc = services(lambda messages, tools: reply(content))
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "incomplete"
    assert result.termination_reason == "empty_response"


@pytest.mark.parametrize("reason,status", [("length", "incomplete"), ("content_filter", "failed")])
def test_incomplete_model_stream_does_not_execute_partial_tool_batch(services, reason, status):
    def script(messages, tools):
        response = reply("未完整结束", call("write_file", path="partial.txt", content="no"))
        response.finish_reason = reason
        return response

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == status
    assert result.termination_reason == f"model_{reason}"
    assert not (svc.storage.game_dir(project["id"]) / "partial.txt").exists()


def test_model_error_preserves_partial_artifacts_and_usage(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="partial.txt", content="partial"))
        raise LLMError("connection lost")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "failed"
    assert result.termination_reason == "model_error"
    assert result.text == "connection lost"
    assert result.artifacts == ["partial.txt"]
    assert result.usage == {"prompt_tokens": 10, "completion_tokens": 5}


def test_required_stop_tool_cannot_be_replaced_by_a_summary(services):
    svc = services(lambda messages, tools: reply("计划已提交"))
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["producer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="s",
                               stop_tools=frozenset({"submit_plan"})).run("x"))
    assert result.status == "incomplete"
    assert result.termination_reason == "missing_stop_tool"


def test_parallel_reads_are_joined_before_mutation_and_stop_ends_batch(services):
    local = ToolRegistry()
    events = []
    active = 0
    peak = 0

    class Args(BaseModel):
        label: str = ""

    @local.register("read", "read", Args, parallel_safe=True)
    async def read(ctx, args):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        events.append(f"start:{args.label}")
        await asyncio.sleep(0.01)
        events.append(f"end:{args.label}")
        active -= 1
        return args.label

    @local.register("write", "write", Args)
    async def write(ctx, args):
        assert active == 0
        events.append("write")
        await asyncio.sleep(0.01)
        ctx.state["written"] = True
        return "written"

    @local.register("stop", "stop", Args, parallel_safe=True)
    async def stop(ctx, args):
        assert ctx.state["written"]
        events.append("stop")
        return "submitted"

    svc = services(lambda messages, tools: reply("", call("read", label="a"), call("read", label="b"),
                                                 call("write"), call("stop"), call("write")))
    project = svc.storage.create_project("测试", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["read", "write", "stop"])
    result = asyncio.run(Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s",
                               stop_tools=frozenset({"stop"})).run("x"))
    assert peak == 2
    assert events == ["start:a", "start:b", "end:a", "end:b", "write", "stop"]
    assert result.status == "completed"
    assert result.termination_reason == "stop_tool"
    assert result.text == "submitted"
    assert len(svc.model.requests) == 1


def test_tool_mutations_are_serial_by_default(services):
    local = ToolRegistry()
    events = []

    class Args(BaseModel):
        label: str

    @local.register("write", "write", Args)
    async def write(ctx, args):
        events.append(f"start:{args.label}")
        await asyncio.sleep(0.01)
        events.append(f"end:{args.label}")
        return "written"

    svc = services(lambda messages, tools: reply("done") if tool_results(messages)
                   else reply("", call("write", label="a"), call("write", label="b")))
    project = svc.storage.create_project("测试", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["write"])
    result = asyncio.run(Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s").run("x"))
    assert events == ["start:a", "end:a", "start:b", "end:b"]
    assert result.status == "completed"


def test_cancellation_waits_for_parallel_tool_cleanup(services):
    local = ToolRegistry()
    started = []
    cleaned = []

    class Args(BaseModel):
        label: str

    @local.register("read", "read", Args, parallel_safe=True)
    async def read(ctx, args):
        started.append(args.label)
        try:
            await asyncio.sleep(10)
        finally:
            await asyncio.sleep(0.01)
            cleaned.append(args.label)

    svc = services(lambda messages, tools: reply("", call("read", label="a"), call("read", label="b")))
    project = svc.storage.create_project("测试", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["read"])
    agent = Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s")

    async def main():
        runner = asyncio.create_task(agent.run("x"))
        while len(started) < 2:
            await asyncio.sleep(0)
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner
        assert sorted(cleaned) == ["a", "b"]

    asyncio.run(main())
