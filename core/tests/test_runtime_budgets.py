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
from test_native_model_protocols import sse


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


@pytest.mark.parametrize("effort", ["auto", "off", "low", "medium", "high", "max"])
def test_maas_v2_flash_uses_one_output_limit_and_documented_efforts(monkeypatch, effort):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url="https://api.modelarts-maas.com/v2/", api_key="test",
                                 model="deepseek-v4.1-flash-1017", reasoning_effort=effort, max_tokens=8192)
    asyncio.run(model.chat([], max_tokens=4000))
    body, = requests
    assert body["max_completion_tokens"] == 4000 and "max_tokens" not in body
    if effort == "auto":
        assert "thinking" not in body and "reasoning_effort" not in body
    elif effort == "off":
        assert body["thinking"] == {"type": "disabled"} and "reasoning_effort" not in body
    else:
        assert body["thinking"] == {"type": "enabled"}
        assert body["reasoning_effort"] == ("high" if effort == "medium" else effort)


def test_maas_auto_preserves_maker_default_then_reduces_after_cutoff(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("use the HTTP adapter"))
    svc.settings.update({"llm": {"base_url": "https://api.modelarts-maas.com/v2", "protocol": "openai",
                                  "model": "deepseek-v4.1-flash-1017", "api_key": "fixture",
                                  "reasoning_effort": "auto", "truncation_max_tokens": 0}})
    svc.model, requests = client(monkeypatch, [
        httpx.Response(200, text=event({"content": "partial"}, "length")),
        httpx.Response(200, text=event({"content": "done"}, "stop"))])
    svc.model._config = lambda: svc.settings.section("llm")
    result = asyncio.run(expert(svc).run("explain"))
    assert result.status == "completed"
    first, second = requests
    assert "thinking" not in first and "reasoning_effort" not in first
    assert second["thinking"] == {"type": "disabled"}


@pytest.mark.parametrize("preset,sent", [("auto", None), ("off", "none"), ("low", "low"), ("medium", "medium"),
                                        ("high", "high"), ("max", "max")])
@pytest.mark.parametrize("endpoint", ["https://8888.name/v1", "https://api.orange30.top/v1"])
def test_astra_relay_uses_chat_completions_effort(monkeypatch, preset, sent, endpoint):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url=endpoint, api_key="test", model="gpt-6.2-astra",
                                 reasoning_effort=preset, max_tokens=2048)
    asyncio.run(model.chat([]))
    body = requests[0]
    assert body.get("reasoning_effort") == sent
    assert body["max_completion_tokens"] == 2048
    assert not {"thinking", "temperature", "max_tokens"}.intersection(body)


@pytest.mark.parametrize("mode", ["ultra", "persistent"])
def test_advanced_reasoning_in_agent_does_not_replay_truncated_tools(services, monkeypatch, mode):
    svc = services(lambda *_: pytest.fail("use the HTTP adapter"))
    svc.settings.update({"llm": {"base_url": "https://api.orange30.top/v1", "protocol": "openai_responses",
                                  "model": "gpt-6.3-astra", "api_key": "fixture", "reasoning_effort": mode}})
    cutoff = {"type": "reasoning_deadline", "deadline": "2026-12-20T12:00:00Z", "reason": "activated", "id": "rd_1"}
    partial = {"type": "function_call", "call_id": "partial", "name": "write_file", "arguments": "{"}
    call_item = {"type": "function_call", "call_id": "list", "name": "list_files", "arguments": "{}"}
    answer = {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": "OK"}]}
    svc.model, requests = client(monkeypatch, [
        sse({"type": "response.incomplete", "response": {"incomplete_details": {"reason": "max_output_tokens"},
             "output": [cutoff, partial] if mode == "persistent" else [partial]}}),
        sse({"type": "response.completed", "response": {"output": [call_item]}}),
        sse({"type": "response.completed", "response": {"output": [answer]}}),
    ])
    svc.model._config = lambda: svc.settings.section("llm")
    agent = expert(svc)
    result = asyncio.run(agent.run("list files"))
    assert result.status == "completed" and len(requests) == 3
    assert [c["sent_reasoning_mode"] for c in result.model_calls] == [mode] * 3
    assert [c.get("sent_reasoning_effort") for c in result.model_calls] == ["max" if mode == "ultra" else None] * 3
    assert [body["max_output_tokens"] for body in requests] == [8192, 32768, 8192]
    for body in requests[1:]:
        assert partial not in body["input"]
        assert body["input"].count(cutoff) == (1 if mode == "persistent" else 0)
    assert [item["call_id"] for item in requests[-1]["input"] if item.get("type") == "function_call_output"] == ["list"]


@pytest.mark.parametrize("preset,expected", [("off", "low"), ("medium", "medium"), ("max", "max"),
                                             ("persistent", None), ("ultra", None)])
def test_astra_63_chat_omits_responses_only_features(monkeypatch, preset, expected):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url="https://api.openai.com/v1", api_key="test", model="gpt-6.3-astra",
                                 reasoning_effort=preset, protocol="openai")
    asyncio.run(model.chat([]))
    assert requests[0].get("reasoning_effort") == expected
    assert not {"reasoning", "reasoning_mode", "multi_agent", "tools", "temperature"}.intersection(requests[0])


@pytest.mark.parametrize("endpoint,model_name", [
    ("https://8888.name.example/v1", "gpt-6.2-astra"),
    ("https://8888.name/v1", "unverified"),
    ("https://api.orange30.top.example/v1", "gpt-6.2-astra"),
    ("https://api.orange30.top/v1", "gpt-6.1-terra"),
    ("https://other.example/v1", "deepseek-flash"),
    ("https://api.deepseek.com.example/v1", "deepseek-flash"),
    ("https://api.deepseek.com", "deepseek-chat"),
    ("https://api.modelarts-maas.com/v1", "deepseek-v4.1-flash-1017"),
    ("https://api.modelarts-maas.com/V2", "deepseek-v4.1-flash-1017"),
    ("https://api.modelarts-maas.com/v2?abc", "deepseek-v4.1-flash-1017"),
    ("https://api.modelarts-maas.com/v2#abc", "deepseek-v4.1-flash-1017"),
    ("http://api.modelarts-maas.com/v2", "deepseek-v4.1-flash-1017"),
    ("https://api.modelarts-maas.com.example/v2", "deepseek-v4.1-flash-1017"),
    ("https://api.modelarts-maas.com/v2", "deepseek-v4.1-flash-1017-test"),
    ("https://api.modelarts-maas.com/v2", "glm-5.4"),
])
def test_other_endpoints_and_unverified_models_keep_original_payload(monkeypatch, endpoint, model_name):
    model, requests = client(monkeypatch, [httpx.Response(200, text=event({"content": "ok"}, "stop"))])
    model._config = lambda: dict(base_url=endpoint, api_key="test", model=model_name, reasoning_effort="low")
    asyncio.run(model.chat([], reasoning_effort="off"))
    assert "thinking" not in requests[0] and "reasoning_effort" not in requests[0]


@pytest.mark.parametrize("tier,setting,cut_at,expected", [
    ("focused", "auto", {1}, ["low", "off", "low"]),
    ("complex", "auto", {1, 2}, ["high", "low", "off", "high"]),
    ("complex", "auto", {1, 3}, ["high", "low", "high", "low", "high"]),
    ("focused", "high", {1, 2}, ["high"] * 4),
    ("focused", "off", {1}, ["off"] * 3),
])
def test_truncation_changes_auto_effort_only_and_never_writes_partial_tools(services, tier, setting, cut_at, expected):
    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts in cut_at:
            return ChatResult(tool_calls=[call("write_file", path="truncated.js", content="invalid")],
                              finish_reason="length", reasoning="private", usage={"completion_tokens": 100})
        return reply("completed") if attempts == len(expected) else reply("", call("list_files"))

    svc = services(script)
    svc.settings.update({"llm": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash",
                                  "reasoning_effort": setting, "truncation_max_tokens": 0}})
    agent = expert(svc)
    agent.ctx.state["model_tier"] = tier
    result = asyncio.run(agent.run("small module"))
    assert result.status == "completed"
    assert [request["reasoning_effort"] for request in svc.model.requests] == expected
    assert [record["reasoning_effort"] for record in result.model_calls] == expected
    assert result.diagnostics["nudges"] == len(cut_at)
    if setting == "auto" and "off" in expected:
        restored = svc.model.requests[expected.index("off") + 1]["messages"]
        last_tool = max(index for index, message in enumerate(restored) if message["role"] == "tool")
        assert restored[last_tool + 1]["role"] == "user" and "截断恢复已结束" in restored[last_tool + 1]["content"]
    if setting != "auto":
        assert not any(record.get("length_retry") for record in result.model_calls)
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
        if attempts == 4:
            assert "PART-1" in messages[-1]["content"]
            return reply("", call("list_files"))
        return reply("completed")

    svc = services(script)
    svc.settings.update({"llm": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash"}})
    agent = expert(svc, run_id="run_truncation")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run("long module"))
    resumed = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=8)
    result = asyncio.run(resumed.run("long module"))
    assert result.status == "completed" and result.diagnostics["nudges"] == 2
    assert result.diagnostics["resumptions"] == 1
    assert resumed.execution["length_recoveries"] == 2
    assert [request["reasoning_effort"] for request in svc.model.requests] == ["low", "off", "off", "off", "low"]


@pytest.mark.parametrize("pending", [True, False])
def test_legacy_checkpoint_uses_only_an_outstanding_length_retry(services, monkeypatch, pending):
    from ruojing.runtime.rollout import SessionJournal

    attempts = 0

    def script(messages, tools):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return ChatResult(finish_reason="length", usage={"completion_tokens": 100})
        if attempts == (2 if pending else 3):
            raise asyncio.CancelledError()
        return reply("completed") if tool_results(messages) else reply("", call("list_files"))

    svc = services(script)
    svc.settings.update({"llm": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash"}})
    agent = expert(svc, run_id="run_legacy")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run("module"))
    snapshot = SessionJournal.snapshot

    def legacy(journal):
        saved = snapshot(journal)
        state = saved["execution"]
        assert state["length_recoveries"] == 1
        if state.pop("length_retry", None):
            state["escalate_output"] = True
        return saved

    monkeypatch.setattr(SessionJournal, "snapshot", legacy)
    resumed = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=8)
    assert asyncio.run(resumed.run("module")).status == "completed"
    assert [request["reasoning_effort"] for request in svc.model.requests] == ["low", "off", "off" if pending else "low", "low"]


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
    svc.settings.update({"llm": {"base_url": "https://api.deepseek.com", "model": "deepseek-flash"}})
    original = svc.model.chat

    async def chat(messages, tools=None, **kwargs):
        seen.append((kwargs["max_tokens"], kwargs.get("escalate_output", False), kwargs["reasoning_effort"]))
        if kwargs.get("escalate_output"):
            raise LLMError("LLM 请求失败 HTTP 400: max_tokens must be <= 8192", status=400)
        return await original(messages, tools, **kwargs)

    svc.model.chat = chat
    agent = expert(svc)
    result = asyncio.run(agent.run("写完整游戏"))
    assert result.status == "completed"
    assert seen == [(8192, False, "low"), (32768, True, "off"), (8192, False, "off"), (8192, False, "low")]
    assert agent.execution["output_escalation_rejected"] is True and "length_retry" not in agent.execution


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
    assert settings.get("agent.max_task_seconds") == 1800
    settings.update({"agent": {"max_task_seconds": 86400}})
    assert Settings(path).get("agent.max_task_seconds") == 86400
    for patch in [{"llm": {"reasoning_effort": "unknown"}}, {"agent": {"max_continuations": 4}},
                  {"agent": {"max_task_seconds": 86401}},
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


@pytest.mark.parametrize("case,expected_max", [
    ("current_passed_minor_only", 14),
    ("polished_after_dual_pass", 16),
    ("mobile_missing", 20),
    ("open_major_visual_defect", 20),
])
def test_web_continuation_is_bounded_once_dual_playtest_passed_without_blocking_visuals(services, case, expected_max):
    def script(messages, tools):
        done = len(tool_results(messages))
        if done >= 11:
            return reply("交付总结")
        return reply("", call("write_file", path=f"part{done}.js", content=str(done)))

    svc = services(script)
    agent = expert(svc)
    agent = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=10)
    pid = agent.ctx.project_id
    svc.storage.write_game_file(pid, "seed.js", "export const v = 1;")
    passed_rev = svc.storage.game_revision(pid)
    devices = ("desktop",) if case == "mobile_missing" else ("desktop", "mobile")
    playtests = {}
    for index, device in enumerate(devices):
        identity = f"pt_{index:032x}"
        entry = dict(id=identity, device=device, ok=True, revision=passed_rev,
                     input_actions=["key" if device == "desktop" else "touch"],
                     checks=[dict(area=area, passed=True) for area in ("start", "controls", "progress", "ending", "restart")])
        if device == "mobile":
            severity = "major" if case == "open_major_visual_defect" else "minor"
            entry["visual_review"] = dict(id="vr_1", issues=[dict(
                id="vi_1", severity=severity, kind="defect", status="open", detail="小字层级")])
        playtests[identity] = entry
    agent.ctx.state["playtests"] = playtests
    if case == "current_passed_minor_only":
        original = svc.storage.game_revision
        agent.ctx.services.storage.game_revision = lambda project_id: passed_rev if project_id == pid else original(project_id)
    result = asyncio.run(agent.run("module"))
    assert result.status == "completed"
    assert agent.max_steps == expected_max


@pytest.mark.parametrize("finish", [
    "summary", "finish_at_limit", "ignore", "limits_off", "restart", "new_failure", "late_failure", "steering", "late_steering",
])
def test_web_minor_polish_finishes_early_after_one_rechecked_round(services, scripted_playtesting, monkeypatch, finish):
    import json
    from ruojing.tools import playtest

    interrupted = False
    steering = []
    play_calls = 0

    async def browser(*args):
        nonlocal play_calls
        result = await scripted_playtesting(*args)
        play_calls += 1
        if finish in {"new_failure", "late_failure"} and play_calls == 5:
            result.update(ok=False, errors=["重开断言未通过"])
            result["checks"][-1]["passed"] = False
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    def script(messages, tools):
        nonlocal interrupted
        done = tool_results(messages)
        if not tools:
            return reply("已保留成果；仍需完成收尾。")
        if len(done) in {0, 1, 5, 6}:
            return reply("", call("play_game", name="完整功能流程", device="desktop" if len(done) in {0, 5} else "mobile",
                                  steps=[dict(action="inspect", label="受控浏览器提供真实输入记录")]))
        if len(done) in {2, 7}:
            return reply("", call("review_playtest", evidence_id=json.loads(done[-1])["id"], focus="核对界面布局"))
        if len(done) == 3:
            assert ("最多合并做一轮" in messages[-1]["content"]) == (finish != "limits_off")
            return reply("", call("read_file", path="style.css"))
        if len(done) == 4:
            return reply("", call("edit_file", path="style.css", old="12px", new="14px"))
        if len(done) == 8:
            if not steering:
                reminded = any("一轮样式微调已复验通过" in (message.get("content") or "") for message in messages[-3:])
                assert reminded == (finish != "limits_off")
            if finish in {"summary", "finish_at_limit"}:
                return reply("交付完成；其余配色建议留作后续事项。")
            if finish == "restart" and not interrupted:
                interrupted = True
                raise asyncio.CancelledError()
            if finish == "new_failure":
                return reply("", call("play_game", name="完整功能流程", device="mobile",
                                      steps=[dict(action="inspect", label="受控浏览器提供真实输入记录")]))
            if finish == "steering" and not steering:
                steering.append(dict(id="message-1", seq=1, status="queued", text="新增一个说明按钮"))
        if finish == "late_failure" and len(done) == 11:
            return reply("", call("play_game", name="完整功能流程", device="mobile",
                                  steps=[dict(action="inspect", label="受控浏览器提供真实输入记录")]))
        if finish in {"ignore", "limits_off", "new_failure", "late_failure", "steering", "late_steering"} and len(done) == 13:
            return reply("本轮完成")
        return reply("", call("write_file", path=f"part{len(done)}.js", content=str(len(done))))

    svc = services(script)
    svc.settings.update({"agent": {"max_continuations": 3, "web_wrap_up_limits": finish != "limits_off"}})
    agent = expert(svc, steps=8 if finish == "finish_at_limit" else 20, run_id="run_polish" if finish == "restart" else "")
    late = [dict(id="message-2", seq=1, status="queued", text="收尾后再增加一个说明按钮")]
    agent.ctx.steering = lambda: (late if finish == "late_steering" and agent.execution["step"] >= 13 else steering)
    svc.storage.write_game_file(agent.ctx.project_id, "style.css", "body {font-size:12px}")
    if finish == "restart":
        with pytest.raises(asyncio.CancelledError):
            asyncio.run(agent.run("完成游戏并打磨"))
        agent = Agent(agent.role, svc.model, registry, agent.ctx, system="sys", max_steps=20)
    result = asyncio.run(agent.run("完成游戏并打磨"))
    if finish in {"summary", "finish_at_limit"}:
        assert result.status == "completed" and result.steps == 9
    elif finish in {"ignore", "restart"}:
        assert (result.status, result.termination_reason, result.steps) == ("incomplete", "max_steps", 12)
        assert len(list(svc.storage.game_dir(agent.ctx.project_id).glob("part*.js"))) == 4
        if finish == "restart":
            assert result.diagnostics["resumptions"] == 1
    else:
        assert result.status == "completed" and result.steps == 14
    assert result.diagnostics.get("web_polish_rounds", 0) == int(finish != "limits_off")
    assert agent.max_steps == {"limits_off": 20, "new_failure": 20, "late_failure": 20, "steering": 32, "late_steering": 32}.get(finish, 12)
    assert result.diagnostics.get("continuations", 0) == int(finish == "finish_at_limit")
    if finish in {"new_failure", "late_failure"}:
        assert "finish_step" not in agent.execution["web_wrap_up"]
    entries = list(agent.ctx.state["playtests"].values())
    assert len(entries) == (5 if finish in {"new_failure", "late_failure"} else 4)
    assert sum(bool(entry.get("visual_review")) for entry in entries) == 2


@pytest.mark.parametrize("case,limited", [
    ("passed", True), ("continued_once", True), ("missing_visual", False), ("missing_area", False),
    ("controlled_visual", False), ("negative_only", False), ("mobile_without_touch", False),
    ("split_revisions", False), ("required_visual_missing_mobile", False),
    ("required_visual_failed", False), ("current_regression", False),
    ("required_visual_pending_after_edit", True), ("scoped_desktop", True),
    ("repeat_without_rereview", True), ("split_scenarios", True), ("required_playtest_missing", False),
])
def test_web_wrap_up_never_substitutes_for_missing_or_failed_acceptance(services, case, limited):
    from ruojing.playtesting import CORE_AREAS

    def script(messages, tools):
        done = len(tool_results(messages))
        if done == 11 and case != "continued_once":
            return reply("交付总结")
        return reply("", call("write_file", path=f"part{done}.js", content=str(done)))

    svc = services(script)
    svc.settings.update({"agent": {"max_continuations": 3}})
    agent = expert(svc, steps=8)
    pid = agent.ctx.project_id
    svc.storage.write_game_file(pid, "style.css", "body {font-size:12px}")
    revision = svc.storage.game_revision(pid)
    entries = {}
    for index, device in enumerate(("desktop", "mobile")):
        entry = dict(id=f"pt_{index:032x}", revision=revision, device=device, ok=True,
                     input_actions=["key" if device == "desktop" else "touch"],
                     checks=[dict(area=area, passed=True) for area in CORE_AREAS],
                     visual_review=dict(id=f"vr_{index}", issues=[], assessments=[]))
        entries[entry["id"]] = entry
    desktop, mobile = entries.values()
    if case == "missing_visual":
        for entry in entries.values():
            entry.pop("visual_review")
    elif case == "missing_area":
        mobile["checks"] = [check for check in mobile["checks"] if check["area"] != "restart"]
    elif case == "controlled_visual":
        mobile["capture_environment"] = {"visual_setup": {"scene": "menu"}}
    elif case == "negative_only":
        mobile["checks"] = [dict(check, operator="unchanged") for check in mobile["checks"]]
    elif case == "mobile_without_touch":
        mobile["input_actions"] = ["click"]
    elif case == "split_revisions":
        mobile["revision"] = "another-revision"
    elif case.startswith("required_visual"):
        agent.ctx.state["acceptance"] = dict(criteria=[dict(id="layout", method="visual_review", required=True)])
        desktop["visual_review"]["assessments"] = [dict(criterion_id="layout", status="passed")]
        if case != "required_visual_missing_mobile":
            mobile["visual_review"]["assessments"] = [dict(criterion_id="layout", status="failed" if case == "required_visual_failed" else "passed")]
    elif case == "current_regression":
        svc.storage.write_game_file(pid, "style.css", "body {font-size:14px}")
        current = svc.storage.game_revision(pid)
        entries["failed"] = dict(mobile, id="failed", revision=current, ok=False)
        original = svc.storage.game_revision
        svc.storage.game_revision = lambda project_id: current if project_id == pid else original(project_id)
    elif case == "scoped_desktop":
        agent.ctx.state["acceptance"] = dict(criteria=[], web_coverage=dict(devices=["desktop"], areas=["controls"]))
        entries.pop(mobile["id"])
        desktop["checks"] = [dict(area="controls", passed=True)]
    elif case == "repeat_without_rereview":
        repeated = dict(mobile, id="repeated")
        repeated.pop("visual_review")
        entries["repeated"] = repeated
    elif case == "split_scenarios":
        entries["ending"] = dict(desktop, id="ending", scenario=dict(name="ending"),
                                 checks=[check for check in desktop["checks"] if check["area"] in {"ending", "restart"}])
        desktop["checks"] = [check for check in desktop["checks"] if check["area"] not in {"ending", "restart"}]
    elif case == "required_playtest_missing":
        agent.ctx.state["acceptance"] = dict(criteria=[dict(id="restart_check", method="playtest", required=True)])
    agent.ctx.state["playtests"] = entries
    result = asyncio.run(agent.run("实现并验证"))
    if case == "continued_once":
        assert (result.status, result.termination_reason, result.steps) == ("incomplete", "max_steps", 14)
    else:
        assert result.status == "completed"
    # 写入后的版本待复验，只给 6 步；没有合格基线或发现回归时保留完整 8 步修复额度。
    assert agent.max_steps == (14 if limited else 16)
    assert result.diagnostics.get("continuations", 0) == 1
