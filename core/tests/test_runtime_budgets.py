"""Bounded recovery must preserve real writes, failure gates and durable counters."""
import asyncio

import httpx
import pytest

from conftest import call, reply, tool_results
from ruojing.config import Settings
from ruojing.llm import ChatResult
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import estimate_tokens
from ruojing.runtime.tools import ToolContext, registry
from test_llm import client, event


def expert(svc, *, steps=8, run_id="", stop_tools=frozenset()):
    project = svc.storage.create_project("budget regression", "web", "2d")
    role = svc.roles["web_engineer"]
    ctx = ToolContext(svc, project["id"], role=role.id, run_id=run_id, task_id="build")
    return Agent(role, svc.model, registry, ctx, system="sys", max_steps=steps, stop_tools=stop_tools)


@pytest.mark.parametrize("effort", ["auto", "off", "low", "high", "max"])
def test_deepseek_chat_completions_effort_payload(monkeypatch, effort):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url="https://api.deepseek.com/v1", api_key="test", model="deepseek-flash",
                                 reasoning_effort=effort, max_tokens=16384)
    asyncio.run(model.chat([]))
    body = requests[0]
    assert body["max_tokens"] == 16384
    assert "output_config" not in body
    if effort == "auto":
        assert "thinking" not in body and "reasoning_effort" not in body
    elif effort == "off":
        assert body["thinking"] == {"type": "disabled"} and "reasoning_effort" not in body
    else:
        assert body["thinking"] == {"type": "enabled"} and body["reasoning_effort"] == effort
        assert "temperature" not in body


@pytest.mark.parametrize("endpoint,model_name", [
    ("https://other.example/v1", "deepseek-flash"),
    ("https://api.deepseek.com.example/v1", "deepseek-flash"),
    ("https://api.deepseek.com", "deepseek-chat"),
])
def test_other_endpoints_and_unverified_models_keep_original_payload(monkeypatch, endpoint, model_name):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url=endpoint, api_key="test", model=model_name, reasoning_effort="low")
    asyncio.run(model.chat([], reasoning_effort="off"))
    assert "thinking" not in requests[0] and "reasoning_effort" not in requests[0]


@pytest.mark.parametrize("setting,expected", [("auto", ["high", "low", "off"]), ("high", ["high"] * 3)])
def test_truncation_changes_auto_effort_only_and_never_writes_partial_tools(services, setting, expected):
    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts <= 2:
            return ChatResult(tool_calls=[call("write_file", path="truncated.js", content="invalid")],
                              finish_reason="length", reasoning="private", usage={"completion_tokens": 100})
        return reply("completed")

    svc = services(script)
    svc.settings.update({"llm": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash",
                                  "reasoning_effort": setting}})
    agent = expert(svc)
    agent.ctx.state["model_tier"] = "complex"
    result = asyncio.run(agent.run("small module"))
    assert result.status == "completed"
    assert [request["reasoning_effort"] for request in svc.model.requests] == expected
    assert not (svc.storage.game_dir(agent.ctx.project_id) / "truncated.js").exists()
    assert result.model_calls[0]["finish_reason"] == "length"
    assert result.model_calls[0]["reasoning_chars"] == len("private")
    assert "reasoning" not in result.model_calls[0]


@pytest.mark.parametrize("existing", [False, True])
def test_second_truncation_guides_incremental_writes_without_losing_existing_content(services, existing):
    attempts = 0
    original = "export const kept = 7;\n" if existing else "// module\n"
    setup = ([call("read_file", path="module.js"),
              call("edit_file", path="module.js", old=original, new=original + "/* PART-1 */\n")]
             if existing else [call("write_file", path="module.js", content=original + "/* PART-1 */\n")])
    commands = [*setup,
        call("edit_file", path="module.js", old="/* PART-1 */", new="export const a = 1;\n/* PART-2 */"),
        call("edit_file", path="module.js", old="/* PART-2 */", new="export const b = 2;"),
        call("read_file", path="module.js")]

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            assert "PART-1" not in messages[-1]["content"]
        if attempts <= 2:
            return ChatResult(tool_calls=[call("write_file", path="module.js", content="incomplete overwrite")],
                              finish_reason="length", usage={"completion_tokens": 100})
        if attempts == 3:
            assert "PART-1" in messages[-1]["content"] and "edit_file" in messages[-1]["content"]
            assert target.read_text(encoding="utf-8") == original if existing else not target.exists()
            assert not tool_results(messages)
        done = len(tool_results(messages))
        return reply("completed") if done == len(commands) else reply("", commands[done])

    svc = services(script)
    agent = expert(svc, steps=12)
    target = svc.storage.game_dir(agent.ctx.project_id) / "module.js"
    if existing:
        target.write_text(original, encoding="utf-8")
    result = asyncio.run(agent.run("完成长文件，保留已有实现"))
    assert result.status == "completed" and not result.tool_errors
    assert result.diagnostics["nudges"] == 2
    assert target.read_text(encoding="utf-8") == original + "export const a = 1;\nexport const b = 2;\n"


@pytest.mark.parametrize("missing_tool", ["read_file", "write_file", "edit_file"])
def test_multipart_recovery_requires_file_tools_and_keeps_retry_limit(services, missing_tool):
    svc = services(lambda *_: ChatResult(finish_reason="length", usage={"completion_tokens": 100}))
    agent = expert(svc)
    agent.allowed_tools.remove(missing_tool)
    result = asyncio.run(agent.run("结构化结果"))
    assert result.status == "incomplete" and result.termination_reason == "model_length"
    assert len(svc.model.requests) == 3 and result.diagnostics["nudges"] == 2
    assert all("PART-1" not in request["messages"][-1]["content"] for request in svc.model.requests)


def test_second_truncation_escalates_after_journal_resume(services):
    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts == 2:
            raise asyncio.CancelledError()
        if attempts < 4:
            return ChatResult(finish_reason="length", usage={"completion_tokens": 100})
        assert "PART-1" in messages[-1]["content"]
        return reply("completed")

    svc = services(script)
    agent = expert(svc, run_id="run_truncation")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run("long module"))
    resumed = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=8)
    result = asyncio.run(resumed.run("long module"))
    assert result.status == "completed" and result.diagnostics["nudges"] == 2
    assert result.diagnostics["resumptions"] == 1
    assert resumed.execution["length_recoveries"] == 2


def truncated_then_done(limits):
    def script(messages, tools):
        limits.append(len(limits))
        if len(limits) == 1:
            return ChatResult(tool_calls=[call("write_file", path="game.js", content="cut")],
                              finish_reason="length", usage={"completion_tokens": 8192})
        done = len(tool_results(messages))
        return reply("completed") if done else reply("", call("write_file", path="game.js", content="const ok = 1;"))
    return script


@pytest.mark.parametrize("llm,raised", [
    ({}, 32768),                                         # 默认 qwen-plus：内置表 32K
    ({"model": "qwen3.6-plus"}, 32768),                  # 模型可输出 64K，受截断后上限设置约束
    ({"model": "deepseek-chat"}, None),                  # 模型上限就是 8K，提高没有意义
    ({"model": "some-local-model"}, None),               # 未知模型不猜测
    ({"model": "some-local-model",
      "model_limits": [{"pattern": "local", "context_window": 128000, "max_output": 20000}]}, 20000),
    ({"truncation_max_tokens": 0}, None),                # 用户关闭
])
def test_truncated_reply_is_resampled_once_with_a_larger_output_cap(services, llm, raised):
    svc = services(truncated_then_done([]))
    svc.settings.update({"llm": llm})
    agent = expert(svc)
    result = asyncio.run(agent.run("写完整游戏"))
    assert result.status == "completed"
    requests = svc.model.requests
    # 只有截断后的那一次请求提高上限，之后回到常规值。
    assert [request["max_tokens"] for request in requests] == [8192, raised or 8192, 8192]
    assert [request["escalate_output"] for request in requests] == [False, bool(raised), False]
    assert result.diagnostics.get("output_escalations", 0) == int(bool(raised))
    assert (svc.storage.game_dir(agent.ctx.project_id) / "game.js").read_text(encoding="utf-8") == "const ok = 1;"


def test_larger_output_cap_respects_task_budget_and_context_window(services):
    svc = services(truncated_then_done([]))
    svc.settings.update({"agent": {"max_task_output_tokens": 20000}})
    asyncio.run(expert(svc).run("写完整游戏"))
    assert [request["max_tokens"] for request in svc.model.requests] == [8192, 20000 - 8192, 8192]
    # 窗口放不下更大的输出时不提高，避免把截断变成上下文超限。
    svc = services(truncated_then_done([]))
    svc.settings.update({"llm": {"model_limits": [{"pattern": "qwen", "context_window": 32000, "max_output": 30000}]}})
    asyncio.run(expert(svc).run("写完整游戏"))
    second = svc.model.requests[1]
    assert second["escalate_output"] and 8192 < second["max_tokens"]
    assert second["max_tokens"] + estimate_tokens(second["messages"]) + 1024 <= 32000


def test_provider_rejecting_the_larger_cap_falls_back_for_the_rest_of_the_task(services):
    from ruojing.llm import LLMError
    seen = []
    script = truncated_then_done([])

    def guarded(messages, tools):
        return script(messages, tools)

    svc = services(guarded)
    original = svc.model.chat

    async def chat(messages, tools=None, **kwargs):
        seen.append((kwargs["max_tokens"], kwargs.get("escalate_output", False)))
        if kwargs.get("escalate_output"):
            raise LLMError("LLM 请求失败 HTTP 400: max_tokens must be <= 8192", status=400)
        return await original(messages, tools, **kwargs)

    svc.model.chat = chat
    agent = expert(svc)
    result = asyncio.run(agent.run("写完整游戏"))
    assert result.status == "completed"
    assert seen == [(8192, False), (32768, True), (8192, False), (8192, False)]
    assert agent.execution["output_escalation_rejected"] is True and "escalate_output" not in agent.execution


def test_recent_writes_extend_budget_and_engineer_stop_tools_do_not_block_completion(services):
    def script(messages, tools):
        done = len(tool_results(messages))
        return reply("done") if done == 8 else reply("", call("write_file", path=f"part{done}.js", content=f"export const n = {done};"))

    svc = services(script)
    agent = expert(svc, stop_tools=frozenset({"report_qa", "report_experience"}))
    result = asyncio.run(agent.run("module"))
    assert result.status == "completed" and result.steps == 9
    assert result.diagnostics["continuations"] == 1
    assert agent.max_steps == 16
    assert any("还剩 4 步" in (message.get("content") or "") for message in svc.model.requests[4]["messages"])


@pytest.mark.parametrize("pattern", ["repeat_write", "only_reads", "disabled"])
def test_no_budget_extension_for_stalls_or_disabled_setting(services, pattern):
    def script(messages, tools):
        done = len(tool_results(messages))
        if not tools:
            return reply("全部完成")
        if pattern == "only_reads" and done:
            return reply("", call("read_file", path="part.js"))
        return reply("", call("write_file", path="part.js", content=str(done) if pattern == "disabled" else "same"))

    svc = services(script)
    if pattern == "disabled":
        svc.settings.update({"agent": {"max_continuations": 0}})
    result = asyncio.run(expert(svc).run("module"))
    assert result.status == "incomplete" and result.termination_reason == "max_steps" and result.steps == 8
    assert result.diagnostics.get("continuations", 0) == 0


@pytest.mark.parametrize("plan,extended", [
    ("WWWWRVRR", True),   # 收到收尾提醒后转去校验，不再写入
    ("WVRRWRVR", True),   # 修改后对新版本重新校验
    ("WWWVRVRR", False),  # 同一工程版本上重复校验
    ("WWWWRFRR", False),  # 校验未通过
])
def test_passing_checks_count_as_progress_once_per_revision(services, plan, extended):
    def script(messages, tools):
        done = len(tool_results(messages))
        if not tools or done >= len(plan):
            return reply("done")
        if plan[done] == "W":
            return reply("", call("write_file", path=f"part{done}.js", content=f"export const n = {done};"))
        return reply("", call("read_file", path="part0.js", offset=done) if plan[done] == "R" else call("engine_validate"))

    svc = services(script)

    async def build(pid, action, target=None):
        return {"ok": "F" not in plan, "action": action, "log": "", "artifacts": [], "url": ""}

    svc.build = build
    result = asyncio.run(expert(svc).run("module"))
    assert result.diagnostics.get("continuations", 0) == int(extended)
    assert (result.status, result.termination_reason, result.steps) == (
        ("completed", "final_response", 9) if extended else ("incomplete", "max_steps", 8))


def test_output_budget_clamps_request_and_stops_without_extra_summary(services):
    def script(messages, tools):
        result = reply("", call("write_file", path=f"part{len(tool_results(messages))}.js", content="const n = 1;"))
        result.usage["completion_tokens"] = 800 if not tool_results(messages) else 224
        return result

    svc = services(script)
    svc.settings.update({"agent": {"max_task_output_tokens": 1024}})
    result = asyncio.run(expert(svc).run("module"))
    assert result.status == "incomplete" and result.termination_reason == "task_token_budget"
    assert [request["max_tokens"] for request in svc.model.requests] == [1024, 224]
    assert result.usage["completion_tokens"] == 1024


def test_missing_usage_cannot_allow_unbounded_output(services):
    svc = services(lambda messages, tools: ChatResult(tool_calls=[call("write_file", path="part.js", content="const a=1;")]))
    svc.settings.update({"agent": {"max_task_output_tokens": 1024}})
    result = asyncio.run(expert(svc).run("module"))
    assert result.termination_reason == "task_token_budget" and len(svc.model.requests) == 1
    assert result.model_calls[0]["unreported_output_reserve"] == 1024


def test_time_budget_prevents_starting_a_tool_after_model_reply(services, monkeypatch):
    svc = services(lambda messages, tools: reply("", call("write_file", path="part.js", content="const a=1;")))
    svc.settings.update({"agent": {"max_task_seconds": 60}})
    monkeypatch.setattr(Agent, "_elapsed", lambda self: 60 if svc.model.requests else 0)
    result = asyncio.run(expert(svc).run("module"))
    assert result.status == "incomplete" and result.termination_reason == "task_time_budget"
    assert len(svc.model.requests) == 1 and result.artifacts == []


def test_restart_preserves_continuation_limit_and_completed_writes(services):
    interrupted = False

    def script(messages, tools):
        nonlocal interrupted
        done = len(tool_results(messages))
        if not tools:
            return reply("partial")
        if done == 8 and not interrupted:
            interrupted = True
            raise asyncio.CancelledError()
        return reply("", call("write_file", path=f"part{done}.js", content=f"export const n={done};"))

    svc = services(script)
    agent = expert(svc, run_id="run_budget")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run("module"))
    restored = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=8)
    result = asyncio.run(restored.run("module"))
    assert result.status == "incomplete" and result.termination_reason == "max_steps"
    assert result.steps == 16 and result.diagnostics["continuations"] == 1
    assert result.diagnostics["resumptions"] == 1
    assert len(list(svc.storage.game_dir(agent.ctx.project_id).glob("part*.js"))) == 16


def test_new_settings_merge_old_files_and_reject_invalid_budgets(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"agent":{"max_steps":24},"llm":{"max_tokens":16384}}', encoding="utf-8")
    settings = Settings(path)
    assert settings.get("llm.reasoning_effort") == "auto"
    assert settings.get("agent.max_continuations") == 1
    for patch in [{"llm": {"reasoning_effort": "unknown"}}, {"agent": {"max_continuations": 4}},
                  {"agent": {"max_task_output_tokens": 0}}, {"agent": {"max_task_seconds": 0}}]:
        with pytest.raises(ValueError):
            settings.update(patch)


@pytest.mark.parametrize("quality,initial_steps,step_cap", [("low", 8, 12), ("medium", 16, 20)])
def test_continuations_respect_quality_step_cap(services, quality, initial_steps, step_cap):
    def script(messages, tools):
        done = len(tool_results(messages))
        return reply("partial") if not tools else reply("", call("write_file", path=f"part{done}.js", content=str(done)))

    svc = services(script)
    svc.settings.update({"agent": {"max_steps": 48}})
    agent = expert(svc)
    agent.ctx.state["runtime_settings"] = svc.settings.section("agent")
    agent.ctx.state["production"] = {"id": quality}
    agent = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=initial_steps)
    result = asyncio.run(agent.run("module"))
    assert result.steps == step_cap and result.termination_reason == "max_steps"
