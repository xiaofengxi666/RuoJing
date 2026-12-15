import asyncio
import json

import pytest
from pydantic import BaseModel

from conftest import call, reply, tool_results

from ruojing.llm import LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import (SUMMARY_FIELDS, SUMMARY_INSTRUCTION, SUMMARY_MAX_TOKENS, PREFIX_SUMMARY_INSTRUCTION,
                                     estimate_tokens, request_size)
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


@pytest.mark.parametrize("configured_steps", [24, 48])
def test_step_exhaustion_remains_incomplete_despite_success_summary(services, configured_steps):
    def script(messages, tools):
        if "已达到步数上限" not in (messages[-1].get("content") or ""):
            return reply("", call("write_file", path="partial.js", content="// partial"))
        # Even a provider ignoring the instruction must not execute tools during the last summary.
        return reply("全部完成", call("write_file", path="too_late.js", content="no"))

    svc = services(script)
    svc.settings.update({"agent": {"max_steps": configured_steps}})
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], role=role.id,
                      state={"runtime_settings": svc.settings.section("agent")})
    result = asyncio.run(Agent(role, svc.model, registry, ctx,
                               system="sys", max_steps=1).run("实现游戏"))
    assert result.status == "incomplete"
    assert result.termination_reason == "max_steps"
    assert result.text == "全部完成"
    assert result.steps == 1
    assert result.usage == {"prompt_tokens": 20, "completion_tokens": 10}
    assert "partial.js" in result.artifacts
    assert not (svc.storage.game_dir(project["id"]) / "too_late.js").exists()
    # 总结请求沿用上一步的工具定义，请求开头不变，服务商才有机会命中缓存。
    task_request, summary_request = svc.model.requests
    assert summary_request["tools"] == task_request["tools"] != []
    assert summary_request["messages"][:len(task_request["messages"])] == task_request["messages"]


def test_step_summary_retries_without_tools_when_model_only_calls_tools(services):
    def script(messages, tools):
        if "已达到步数上限" not in (messages[-1].get("content") or ""):
            return reply("", call("write_file", path="partial.js", content="// partial"))
        return reply("", call("write_file", path="too_late.js", content="no")) if tools else reply("只完成了一部分")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"], role=role.id),
                               system="sys", max_steps=1).run("实现游戏"))
    assert result.status == "incomplete" and result.termination_reason == "max_steps"
    assert result.text == "只完成了一部分"
    assert [bool(request["tools"]) for request in svc.model.requests] == [True, True, False]
    assert result.usage == {"prompt_tokens": 30, "completion_tokens": 15}
    assert not (svc.storage.game_dir(project["id"]) / "too_late.js").exists()


def test_failed_engine_runs_trigger_recovery_and_preserve_check_evidence(services):
    svc = services(lambda messages, tools: reply("", call("engine_run")))
    project = svc.storage.create_project("browser failure", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], run_id="run_browser_failure", role=role.id)

    async def failed_build(pid, action, target=None):
        return {"ok": False, "action": action, "log": "浏览器启动失败（退出码 1）",
                "artifacts": [], "url": "/play/fixture/index.html"}

    svc.build = failed_build
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("验证页面"))
    assert result.status == "incomplete"
    assert result.termination_reason == "repeated_tool_errors"
    assert result.steps == 4
    assert len(result.tool_errors) == 4
    assert all(error["tool"] == "engine_run" for error in result.tool_errors)
    assert "浏览器启动失败" in result.text
    assert ctx.state["engine_checks"]["run"]["ok"] is False
    assert ctx.state["engine_checks"]["run"]["revision"] == svc.storage.game_revision(project["id"])
    events = svc.bus.history("run_browser_failure")
    assert any(event["type"] == "agent.recovery" for event in events)
    assert all(not event["data"]["ok"] for event in events if event["type"] == "tool.completed")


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
    if reason == "length":
        assert "本批工具未执行" in result.text and "拆成多次" in result.text


@pytest.mark.parametrize("reason", ["length", "content_filter"])
def test_truncated_reply_gets_one_corrective_turn_without_its_tool_calls(services, reason):
    def script(messages, tools):
        if any("被截断" in str(m["content"]) or "内容审核" in str(m["content"]) for m in messages if m["role"] == "user"):
            return reply("", call("write_file", path="small.txt", content="ok")) if not tool_results(messages) else reply("分块写完")
        response = reply("敏感片段" if reason == "content_filter" else "写到一半", call("write_file", path="huge.txt", content="x"))
        response.finish_reason = reason
        return response

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    role = svc.roles["web_engineer"]
    result = asyncio.run(Agent(role, svc.model, registry, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "completed" and result.text == "分块写完"
    assert result.diagnostics["nudges"] == 1
    game = svc.storage.game_dir(project["id"])
    assert (game / "small.txt").is_file() and not (game / "huge.txt").exists()
    history = svc.model.requests[1]["messages"]
    truncated = history[-2]
    # 未执行的调用不留在历史里；被拦截的原文不回传。
    assert truncated["role"] == "assistant" and "tool_calls" not in truncated
    assert ("敏感片段" not in truncated["content"]) if reason == "content_filter" else truncated["content"] == "写到一半"


def test_missing_stop_tool_is_nudged_once_before_giving_up(services):
    local = ToolRegistry()

    class Args(BaseModel):
        summary: str = ""

    @local.register("report", "report", Args)
    async def report(ctx, args):
        return "已提交"

    svc = services(lambda messages, tools: reply("", call("report", summary="ok"))
                   if any("必须调用 report" in str(m["content"]) for m in messages) else reply("我测完了"))
    project = svc.storage.create_project("测试", "web", "2d")
    role = Role("checker", "checker", "checker", "", ["report"])
    result = asyncio.run(Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s",
                               stop_tools=frozenset({"report"})).run("x"))
    assert result.status == "completed" and result.termination_reason == "stop_tool"
    assert len(svc.model.requests) == 2


def test_replayed_post_note_is_recorded_once(services):
    svc = services(lambda m, t: None)
    project = svc.storage.create_project("测试", "web", "2d")
    notes = []
    ctx = ToolContext(svc, project["id"], task_id="t1", role="designer")
    ctx.state["team_notes"] = notes
    for _ in range(2):
        ok, _ = asyncio.run(registry.call(ctx, "post_note", {"kind": "interface", "text": "主角 hero.png "}, ["post_note"]))
        assert ok
    assert [note["text"] for note in notes] == ["主角 hero.png"]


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


def test_parallel_reads_respect_configured_limit(services):
    local = ToolRegistry()
    active, peak = 0, 0

    class Args(BaseModel):
        label: str

    @local.register("read", "read", Args, parallel_safe=True)
    async def read(ctx, args):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.001)
        active -= 1
        return args.label

    svc = services(lambda messages, tools: reply("done") if tool_results(messages) else reply("", *[call("read", label=str(i)) for i in range(10)]))
    svc.settings.update({"agent": {"max_parallel_tools": 2}})
    project = svc.storage.create_project("测试", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["read"])
    result = asyncio.run(Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "completed" and peak == 2


def test_repeated_errors_allow_one_recovery_attempt_then_stop(services):
    svc = services(lambda messages, tools: reply("", call("read_file", path="missing.js")))
    project = svc.storage.create_project("测试", "web", "2d")
    ctx = ToolContext(svc, project["id"], run_id="run_repeat")
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").run("x"))
    assert result.status == "incomplete" and result.termination_reason == "repeated_tool_errors"
    assert result.steps == 4 and len(result.tool_errors) == 4
    assert any("连续失败 3 次" in (m.get("content") or "") for m in svc.model.requests[-1]["messages"])
    assert [e["type"] for e in svc.bus.history("run_repeat")].count("agent.recovery") == 1


def test_repeated_error_guidance_can_recover(services):
    def script(messages, tools):
        errors = len(tool_results(messages))
        if errors < 3:
            return reply("", call("read_file", path="missing.js"))
        if errors == 3:
            return reply("", call("write_file", path="new.js", content="// fixed"))
        return reply("已改用新文件")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "completed" and "new.js" in result.artifacts


def test_provider_context_overflow_compacts_once_without_replaying_write(services):
    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return reply("", call("write_file", path="large.js", content="x" * 30000))
        if attempts == 2:
            raise LLMError("context length", code="context_limit")
        assert messages[0]["content"] == "original rules"
        assert messages[1]["content"] == "original task"
        assert "read_tool_output" in messages[2]["content"]
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("测试", "web", "2d")
    ctx = ToolContext(svc, project["id"], run_id="run_overflow")
    svc.settings.update({"agent": {"llm_compaction": False}})
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="original rules").run("original task"))
    assert result.status == "completed" and attempts == 3
    assert result.diagnostics["context_compactions"] == 1
    assert [e["type"] for e in svc.bus.history("run_overflow")].count("file.changed") == 1
    assert (svc.storage.game_dir(project["id"]) / "large.js").read_text() == "x" * 30000


def test_fixed_context_overflow_returns_incomplete_before_model_request(services):
    svc = services(lambda messages, tools: pytest.fail("must not send an oversized prompt"))
    svc.settings.update({"agent": {"context_budget": 16000}})
    project = svc.storage.create_project("测试", "web", "2d")
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry,
                               ToolContext(svc, project["id"]), system="x" * 16001).run("task"))
    assert result.status == "incomplete" and result.termination_reason == "context_limit"


@pytest.mark.parametrize("retry_limit,expected_status,overflows", [(3, "completed", 2), (1, "incomplete", 1), (0, "incomplete", 0)])
def test_repeated_provider_overflow_is_bounded_and_never_replays_mutations(services, retry_limit, expected_status, overflows):
    local = ToolRegistry()
    writes = []
    requests = []
    summaries = []

    class Args(BaseModel):
        index: int
        content: str

    @local.register("write", "mutation", Args)
    async def write(ctx, args):
        writes.append(args.index)
        return f"written:{args.index}"

    def script(messages, tools):
        if messages[-1].get("content") in {SUMMARY_INSTRUCTION, PREFIX_SUMMARY_INSTRUCTION}:
            assert tools == (local.specs(["write"]) if messages[-1]["content"] == PREFIX_SUMMARY_INSTRUCTION else [])
            summaries.append(messages)
            return reply(json.dumps({key: "saved state" for key in SUMMARY_FIELDS}))
        requests.append(request_size(messages, tools))
        if len(requests) <= 6:
            index = len(requests) - 1
            tool_call = call("write", index=index, content="x" * 6000)
            tool_call.id = f"write-{index}"
            return reply("", tool_call)
        if len(requests) < 9:
            raise LLMError("provider overflow", code="context_limit")
        return reply("完成")

    svc = services(script)
    svc.settings.update({"agent": {"max_context_retries": retry_limit}})
    project = svc.storage.create_project("overflow", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["write"])
    ctx = ToolContext(svc, project["id"], run_id="overflow_many")
    result = asyncio.run(Agent(role, svc.model, local, ctx, system="original rules").run("original task"))
    assert result.status == expected_status
    assert result.steps == 7 and writes == list(range(6))
    assert result.diagnostics["context_overflow_retries"] == overflows
    assert result.diagnostics["summary_calls"] == overflows == len(summaries)
    assert len(requests) == 7 + overflows
    assert all(later < earlier for earlier, later in zip(requests[6:], requests[7:]))
    for request in svc.model.requests:
        assert request["messages"][:2] == [{"role": "system", "content": "original rules"},
                                         {"role": "user", "content": "original task"}]
    events = svc.bus.history("overflow_many")
    assert sum(e["type"] == "tool.started" for e in events) == 6
    assert all("saved state" not in e["data"].get("text", "") for e in events)
    successful_requests = 6 + overflows + (expected_status == "completed")
    assert result.usage == {"prompt_tokens": 10 * successful_requests, "completion_tokens": 5 * successful_requests}
    assert all(r["max_tokens"] == SUMMARY_MAX_TOKENS for r in svc.model.requests
               if r["messages"][-1].get("content") in {SUMMARY_INSTRUCTION, PREFIX_SUMMARY_INSTRUCTION})
    if expected_status == "incomplete":
        assert result.termination_reason == "context_limit"


def test_provider_overflow_without_reducible_history_stops_immediately(services):
    def script(messages, tools):
        raise LLMError("overflow", code="context_limit")

    svc = services(script)
    project = svc.storage.create_project("overflow", "web", "2d")
    result = asyncio.run(Agent(svc.roles["designer"], svc.model, registry,
                               ToolContext(svc, project["id"]), system="s").run("task"))
    assert result.termination_reason == "context_limit" and result.status == "incomplete"
    assert len(svc.model.requests) == 1 and result.diagnostics["context_overflow_retries"] == 0


def test_reverse_completion_keeps_model_order_and_mutation_barrier(services):
    local = ToolRegistry()
    completions = []
    gates = {}

    class Args(BaseModel):
        label: str = ""

    @local.register("read", "read", Args, parallel_safe=True)
    async def read(ctx, args):
        if args.label == "a":
            await gates["b"].wait()
        elif args.label == "b":
            await gates["c"].wait()
        completions.append(args.label)
        gates[args.label].set()
        return args.label

    @local.register("write", "mutation", Args)
    async def write(ctx, args):
        assert completions == ["c", "b", "a"]
        completions.append("write")
        return "written"

    def script(messages, tools):
        if tool_results(messages):
            results = [(m["tool_call_id"], m["content"]) for m in messages if m["role"] == "tool"]
            assert results == [("read-a", "a"), ("read-b", "b"), ("read-c", "c"), ("write", "written")]
            return reply("done")
        calls = [call("read", label=label) for label in "abc"] + [call("write")]
        for c, identifier in zip(calls, ["read-a", "read-b", "read-c", "write"]):
            c.id = identifier
        return reply("", *calls)

    svc = services(script)
    project = svc.storage.create_project("parallel order", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["read", "write"])

    async def main():
        gates.update({label: asyncio.Event() for label in "abc"})
        return await Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s").run("task")

    result = asyncio.run(main())
    assert result.status == "completed"
    assert completions == ["c", "b", "a", "write"]


def test_non_context_model_error_does_not_trigger_summary_or_recovery(services):
    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return reply("", call("write_file", path="saved.js", content="x" * 30000))
        raise LLMError("unauthorized", code="model_error")

    svc = services(script)
    project = svc.storage.create_project("failure", "web", "2d")
    ctx = ToolContext(svc, project["id"])
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").run("task"))
    assert result.status == "failed" and result.termination_reason == "model_error"
    assert attempts == 2 and result.diagnostics["summary_calls"] == 0
    assert not ctx.state.get("output_references")


def test_identical_successful_calls_get_advisory_reminders(services):
    # 成功的重复调用不会终止任务，只在第 3、5 次后追加提醒；换成其他调用会重新计数。
    def script(messages, tools):
        done = len(tool_results(messages))
        if done == 2:
            return reply("", call("list_files"))
        return reply("", call("read_file", path="a.js")) if done < 8 else reply("看完了")

    svc = services(script)
    project = svc.storage.create_project("repeat", "web", "2d")
    svc.storage.write_game_file(project["id"], "a.js", "let a = 1;\n")
    ctx = ToolContext(svc, project["id"], run_id="run_reminder")
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").run("x"))
    assert result.status == "completed" and result.diagnostics["repeat_reminders"] == 2
    users = [m["content"] for m in svc.model.requests[-1]["messages"] if m["role"] == "user"][1:]
    assert users[0].startswith("你在用完全相同的参数重复调用同一个工具")
    assert "已连续 5 次" in users[1] and '"path": "a.js"' in users[1]
    # 重置后第 3 次 read_file 是第 6 个结果：提醒紧跟在它之后，之前的请求没有提醒。
    assert svc.model.requests[5]["messages"][-1]["role"] == "tool"
    sixth = svc.model.requests[6]["messages"]
    assert sixth[-1]["role"] == "user" and sixth[-2]["role"] == "tool"
    assert [e["type"] for e in svc.bus.history("run_reminder")].count("agent.recovery") == 2


def test_steering_resets_repeat_chain(services):
    steering = []

    def script(messages, tools):
        done = len(tool_results(messages))
        if done == 2 and not steering:
            steering.append({"id": "s1", "seq": 1, "text": "顺便检查 a.js"})
        return reply("", call("read_file", path="a.js")) if done < 4 else reply("好了")

    svc = services(script)
    project = svc.storage.create_project("repeat steer", "web", "2d")
    svc.storage.write_game_file(project["id"], "a.js", "let a = 1;\n")
    ctx = ToolContext(svc, project["id"])
    ctx.steering = lambda: steering
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").run("x"))
    assert result.status == "completed" and "repeat_reminders" not in result.diagnostics


def test_reasoning_is_replayed_within_a_tool_chain_and_dropped_after_user_turns(services):
    def script(messages, tools):
        done = len(tool_results(messages))
        if done < 2:
            response = reply("", call("list_files"))
            response.reasoning = f"思考{done}"
            return response
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("reasoning", "web", "2d")
    steering = []
    ctx = ToolContext(svc, project["id"])
    ctx.steering = lambda: steering

    original = svc.model.script

    def steer_after_first(messages, tools):
        if len(tool_results(messages)) == 1 and not steering:
            steering.append({"id": "s1", "seq": 1, "text": "补充"})
        return original(messages, tools)

    svc.model.script = steer_after_first
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").run("x"))
    assert result.status == "completed"
    second = svc.model.requests[1]["messages"]
    assert [m.get("reasoning_content") for m in second if m["role"] == "assistant"] == ["思考0"]
    # 补充要求作为新一轮用户消息出现后，之前的推理内容不再回传。
    later = svc.model.requests[-1]["messages"]
    assistants = [m for m in later if m["role"] == "assistant"]
    assert "reasoning_content" not in assistants[0] and assistants[-1]["reasoning_content"] == "思考1"


def test_model_call_records_cache_hits_and_empty_response_stays_incomplete(services):
    def script(messages, tools):
        if not tool_results(messages):
            response = reply("", call("list_files"))
            response.usage = {"prompt_tokens": 100, "completion_tokens": 5, "prompt_cache_hit_tokens": 64}
            return response
        raise LLMError("LLM 返回了空响应", code="empty_response")

    svc = services(script)
    project = svc.storage.create_project("cache", "web", "2d")
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ToolContext(svc, project["id"]),
                               system="s").run("x"))
    assert result.status == "incomplete" and result.termination_reason == "empty_response"
    assert result.model_calls[0]["cached_tokens"] == 64
    assert "cached_tokens" not in result.model_calls[1]


def test_tool_progress_and_parallel_safe_prewarming(services):
    local = ToolRegistry()

    class Args(BaseModel):
        label: str = ""

    @local.register("slow_read", "slow read", Args, parallel_safe=True)
    async def slow_read(ctx, args):
        ctx.progress(f"正在读取 {args.label}", percent=50)
        return f"content:{args.label}"

    @local.register("mutate", "mutate", Args)
    async def mutate(ctx, args):
        ctx.progress("正在写入", percent=80)
        return "mutated"

    def script(messages, tools):
        if tool_results(messages):
            return reply("完成")
        return reply("", call("slow_read", label="a"), call("mutate", label="b"), call("slow_read", label="c"))

    svc = services(script)
    project = svc.storage.create_project("prewarm", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["slow_read", "mutate"])
    ctx = ToolContext(svc, project["id"], run_id="run_prewarm")
    result = asyncio.run(Agent(role, svc.model, local, ctx, system="s").run("x"))
    assert result.status == "completed"
    # Only the first parallel_safe prefix before a mutation barrier is prewarmed during streaming.
    assert result.diagnostics.get("prewarmed_tools") == 1
    progress_events = [e for e in svc.bus.history("run_prewarm") if e["type"] == "tool.progress"]
    assert len(progress_events) == 3
    assert progress_events[0]["data"]["message"] == "正在读取 a"
    assert progress_events[0]["data"]["percent"] == 50
    assert progress_events[0]["data"]["tool"] == "slow_read"


def test_token_budget_uses_default_model_when_no_role_model_is_configured(services):
    """未配置角色模型时按默认模型的上下文窗口估算 Token；字符预算未超也要压缩中文长历史。"""
    local = ToolRegistry()

    class Args(BaseModel):
        n: int = 0

    @local.register("dump", "dump", Args, parallel_safe=True)
    async def dump(ctx, args):
        return "中" * 11_000

    def script(messages, tools):
        if len(tool_results(messages)) < 7:
            return reply("", call("dump", n=len(messages)))
        return reply("完成")

    svc = services(script)
    # deepseek 窗口 64k，扣除预留后约 48k Tokens；7×11k 个汉字≈51k Tokens，但只有 77k 字符，低于 16 万字符预算。
    svc.settings.update({"llm": {"model": "deepseek-chat"}, "agent": {"llm_compaction": False}})
    project = svc.storage.create_project("token budget", "web", "2d")
    role = Role("worker", "worker", "worker", "", ["dump"])
    result = asyncio.run(Agent(role, svc.model, local, ToolContext(svc, project["id"]), system="s").run("x"))
    assert result.status == "completed"
    assert result.diagnostics["context_compactions"] >= 1


class PrewarmingModel:
    """先按 announced 回调工具调用并让预热任务跑完，再返回 final 中的调用（可以与预热时的参数不同）。"""

    def __init__(self, turns):
        self.turns = turns
        self.requests = []

    async def chat(self, messages, tools=None, *, on_tool_call=None, **_):
        self.requests.append(json.loads(json.dumps(messages)))
        announced, final, before_return = self.turns[len(self.requests) - 1]
        for index, tc in enumerate(announced):
            if on_tool_call:
                on_tool_call(tc, index)
        for _ in range(20):
            await asyncio.sleep(0)
        if before_return:
            before_return()
        return final


@pytest.mark.parametrize("same_turn", [True, False])
def test_streamed_read_cannot_cross_a_committed_write(services, same_turn):
    from ruojing.llm import ToolCall

    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("prewarm ordering", "web", "2d")["id"]
    local = ToolRegistry()
    values = ["before"]
    reads = []

    class Args(BaseModel):
        pass

    @local.register("lookup", "read", Args, parallel_safe=True)
    async def lookup(ctx, args):
        reads.append(values[-1])
        return reads[-1]

    @local.register("update_value", "write", Args)
    async def update_value(ctx, args):
        values.append("after")
        return "written"

    read = ToolCall("read", "lookup", "{}")
    write = ToolCall("write", "update_value", "{}")
    # A provider announces a read, then its final response inserts a write before the read
    # or drops the read and uses the same ID on the next turn.
    turns = [([read], reply("", write, read) if same_turn else reply("", write), None)]
    if not same_turn:
        turns.append(([], reply("", read), None))
    model = PrewarmingModel([*turns, ([], reply("done"), None)])
    role = Role("worker", "worker", "worker", "", ["lookup", "update_value"])
    result = asyncio.run(Agent(role, model, local, ToolContext(svc, pid), system="s").run("update"))
    assert result.status == "completed"
    assert reads == ["before", "after"]
    assert tool_results(model.requests[-1]) == ["written", "after"]


def test_prewarmed_result_is_discarded_when_final_arguments_differ(services):
    from ruojing.llm import ToolCall
    svc = services(lambda m, t: reply("unused"))
    project = svc.storage.create_project("prewarm args", "web", "2d")
    svc.storage.write_game_file(project["id"], "a.js", "const a = 1;\n")
    svc.storage.write_game_file(project["id"], "b.js", "const b = 2;\n")
    early = ToolCall(id="c1", name="read_file", arguments=json.dumps({"path": "a.js"}))
    final = ToolCall(id="c1", name="read_file", arguments=json.dumps({"path": "b.js"}))
    model = PrewarmingModel([([early], reply("", final), None), ([], reply("完成"), None)])
    ctx = ToolContext(svc, project["id"])
    result = asyncio.run(Agent(svc.roles["web_engineer"], model, registry, ctx, system="s").run("x"))
    assert result.status == "completed" and "prewarmed_tools" not in result.diagnostics
    assert "const b = 2;" in tool_results(model.requests[1])[0]
    # 只有实际采用的读取记入版本表
    revisions = ctx.state["file_revisions"]
    assert list(revisions) == [svc.storage.game_file_key(project["id"], "b.js")]


def test_cancelled_prewarm_does_not_count_as_reading_the_file(services):
    from ruojing.llm import ToolCall
    svc = services(lambda m, t: reply("unused"))
    project = svc.storage.create_project("prewarm cancel", "web", "2d")
    svc.storage.write_game_file(project["id"], "a.js", "const a = 1;\n")
    steering = []
    read = ToolCall(id="r1", name="read_file", arguments=json.dumps({"path": "a.js"}))
    edit = call("edit_file", path="a.js", old="const a = 1;", new="const a = 2;")
    model = PrewarmingModel([
        # 预热的 read_file 已执行完，但推理期间用户追加了要求，这批工具作废
        ([read], reply("", read), lambda: steering.append({"id": "s1", "seq": 1, "text": "改成 2"})),
        ([], reply("", edit), None),
        ([], reply("完成"), None),
    ])
    ctx = ToolContext(svc, project["id"])
    ctx.steering = lambda: steering
    result = asyncio.run(Agent(svc.roles["web_engineer"], model, registry, ctx, system="s").run("x"))
    assert result.status == "completed"
    assert "必须先 read_file" in tool_results(model.requests[2])[-1]
    assert svc.storage.read_game_file(project["id"], "a.js") == "const a = 1;\n"
    assert not ctx.state.get("file_revisions")


def test_user_model_output_limit_caps_each_request(services):
    svc = services(lambda messages, tools: reply("完成"))
    svc.settings.update({"llm": {"model_limits": [
        {"pattern": "qwen", "context_window": 32_000, "max_output": 1_024, "vision": False}]}})
    project = svc.storage.create_project("模型上限", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], role=role.id)
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system="sys").run("做点事"))
    assert result.status == "completed"
    assert svc.model.requests[0]["max_tokens"] == 1_024


def test_agent_calibrates_token_estimate_from_reported_usage(services):
    def script(messages, tools):
        result = reply("完成")
        result.usage["prompt_tokens"] = int(estimate_tokens(messages, tools) * 0.4)
        return result

    svc = services(script)
    project = svc.storage.create_project("Token 校准", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], role=role.id)
    agent = Agent(role, svc.model, registry, ctx, system="sys" * 500)
    result = asyncio.run(agent.run("做点事"))
    assert result.status == "completed"
    assert agent.token_factor < 1.0
    assert agent.context.token_factor == agent.token_factor
