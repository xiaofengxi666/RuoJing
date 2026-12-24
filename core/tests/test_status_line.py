"""The per-step status line states runtime facts and never rewrites earlier history."""
import asyncio
import json
import re
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.config import DEFAULTS
from ruojing.llm import ChatResult, LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.rollout import RunPaused
from ruojing.runtime.tools import ToolContext, registry


LINE = re.compile(r"\n\n\[运行状态\] 第 (\d)/8 步 \| 上下文约 ([\d,]+) / 1,048,576 Token \| "
                  r"本任务输入 ([\d,]+)(?:（缓存命中 (\d+)%）)?、输出 ([\d,]+) / 262,144"
                  r"(?: \| 整次运行预算 ([\d,]+) / 500,000)? \| 已用 \d+\.\d / 30 分钟$")


def usage(prompt, cached):
    return {"prompt_tokens": prompt, "completion_tokens": 50, "prompt_tokens_details": {"cached_tokens": cached}}


def script(messages, tools):
    done = tool_results(messages)
    if not done:
        return ChatResult(tool_calls=[call("list_files"), call("read_project")], usage=usage(1000, 0))
    if len(done) == 2:
        return ChatResult(tool_calls=[call("list_files")], usage=usage(3000, 3000))
    return reply("完成")


def test_inspect_status_returns_session_counters_without_exposing_plan_or_prompt(services, tmp_path):
    def inspect(messages, tools):
        if tool_results(messages):
            return reply("结束")
        return ChatResult(tool_calls=[call("inspect_run_status")], usage=usage(1000, 0))

    service = services(inspect)
    service.settings.update({"llm": {"model": "deepseek-flash"}, "agent": {"inspect_run_status": True, "status_line": True}})
    pid = service.storage.create_project("状态", "web", "2d")["id"]
    ctx = ToolContext(service, pid, run_id="run_status", task_id="build", role="web_engineer",
                      token_budget=RunTokenBudget(tmp_path / "budget", 500000))
    ctx.state["execution_plan"] = dict(steps=[dict(title="未公开任务", status=status)
                                              for status in ("blocked", "completed", "in_progress")])
    agent = Agent(service.roles[ctx.role], service.model, registry, ctx, system="内部指令", max_steps=8)
    result = asyncio.run(agent.run("用户私有内容"))
    assert result.status == "completed" and result.steps == 2 and ctx.inspect_status is None
    text, = tool_results(service.model.requests[-1]["messages"])
    assert all(secret not in text for secret in ("内部指令", "未公开任务", "用户私有内容", pid, ctx.run_id))
    status = json.loads(text)
    assert status["step"] == 1 and status["remaining_steps"] == 7
    assert status["task"]["prompt_tokens"] == 1000 and status["task"]["completion_tokens"] == 50
    assert status["task"]["remaining_output_tokens"] == 262144 - 50
    assert status["context"]["window_tokens"] == 1048576 and status["context"]["used_percent"] > 0
    assert status["context"]["chars"] > 0 and status["context"]["char_budget"] == 2_000_000
    assert status["context"]["auto_compact_token_limit"] == 320_000
    assert status["plan"] == dict(total=3, unfinished=2, blocked=1)
    assert status["run_budget"]["remaining"] == 500000 - 1050


@pytest.mark.parametrize("restriction", [{"subagent_id": "child"}, {"verification_revision": "locked"},
                                         {"tool_ceiling": frozenset({"inspect_run_status"})},
                                         {"state": {"peer_review_target": "build"}}, {"state": {"runtime_settings": {}}}])
def test_inspect_status_is_not_available_to_restricted_sessions_or_old_snapshots(services, restriction):
    service = services(script)
    service.settings.update({"agent": {"inspect_run_status": True}})
    pid = service.storage.create_project("隔离", "web", "2d")["id"]
    ctx = ToolContext(service, pid, run_id="run_test", role="web_engineer", inspect_status=lambda: pytest.fail(), **restriction)
    name = "inspect_run_status"
    role = service.roles[ctx.role]
    agent = Agent(replace(role, tools=[*role.tools, name]), service.model, registry, ctx, system="test")
    assert name not in agent.allowed_tools and not registry.specs([name], ctx=ctx)
    ok, output = asyncio.run(registry.call(ctx, name, {}, [name]))
    assert not ok and output.error_code == "PERMISSION_DENIED"


def test_status_polling_does_not_count_time_or_tokens_as_progress(services):
    service = services(lambda messages, tools: reply("", call("inspect_run_status")) if tools else reply("结束"))
    service.settings.update({"agent": {"inspect_run_status": True, "loop_hard_limit": 3}})
    pid = service.storage.create_project("循环", "web", "2d")["id"]
    ctx = ToolContext(service, pid, run_id="run_poll", task_id="build", role="web_engineer")
    result = asyncio.run(Agent(service.roles[ctx.role], service.model, registry, ctx, system="test", max_steps=8).run("查看进度"))
    assert result.stop_reason == "loop_capped" and result.diagnostics["progress_calls"] == 0


@pytest.mark.parametrize("enabled,budgeted", [(False, False), (True, False), (True, True)])
def test_status_line_is_appended_once_per_tool_step_and_keeps_the_prefix(services, tmp_path, enabled, budgeted):
    assert DEFAULTS["agent"]["status_line"] is False
    svc = services(script)
    svc.settings.update({"llm": {"model": "deepseek-flash"}, "agent": {"status_line": enabled}})
    pid = svc.storage.create_project("status line", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="web_engineer", task_id="build",
                      token_budget=RunTokenBudget(tmp_path / "budget", 500000) if budgeted else None)
    result = asyncio.run(Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="sys", max_steps=8).run("small module"))
    assert result.status == "completed" and result.steps == 3
    first, second, final = (request["messages"] for request in svc.model.requests)
    if not enabled:
        assert not any("[运行状态]" in str(message.get("content")) for message in final)
        return
    assert [bool(LINE.search(text)) for text in tool_results(final)] == [False, True, True]
    step, context, prompt, cached, output, run_used = LINE.search(tool_results(second)[-1]).groups()
    assert (step, prompt, cached, output) == ("1", "1,000", "0", "50") and int(context.replace(",", "")) > 0
    assert run_used == ("1,050" if budgeted else None)
    step, _, prompt, cached, output, run_used = LINE.search(tool_results(final)[-1]).groups()
    assert (step, prompt, cached, output) == ("2", "4,000", "75", "100")
    assert run_used == ("4,100" if budgeted else None)
    # 状态行只追加在尚未发送过的最新工具结果上，此前的请求前缀逐字不变。
    assert final[:len(second)] == second and second[:len(first)] == first


def test_status_line_is_not_repeated_after_resume(services):
    replies = [reply("", call("list_files")), LLMError("pause", code="rate_limited"), reply("完成")]

    def paused(messages, tools):
        item = replies.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    svc = services(paused)
    svc.settings.update({"llm": {"model": "deepseek-flash"}, "agent": {"status_line": True}})
    pid = svc.storage.create_project("status resume", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_status", task_id="build")
    role = svc.roles["web_engineer"]
    with pytest.raises(RunPaused):
        asyncio.run(Agent(role, svc.model, registry, ctx, system="sys", max_steps=8).run("small module"))
    resumed = Agent(role, svc.model, registry, replace(ctx, state={}), system="sys", max_steps=8)
    assert asyncio.run(resumed.run("small module")).status == "completed"
    before, after = (tool_results(request["messages"]) for request in svc.model.requests[1:])
    assert before == after and len(before) == 1 and before[0].count("[运行状态]") == 1 and LINE.search(before[0])
