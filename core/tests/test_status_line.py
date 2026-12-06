"""The per-step status line states runtime facts and never rewrites earlier history."""
import asyncio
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
