import asyncio
import json

import pytest
from pydantic import BaseModel

from conftest import reply
from ruojing.llm import LLMError
from ruojing.model_policy import ModelContextError, estimate_text_tokens, prepare_request
from ruojing.model_protocols import native_request
from ruojing.runtime.context import (
    ContextLimitError, ContextWindow, STEERING_HEADER, SUMMARY_FIELDS, SUMMARY_INSTRUCTION, SUMMARY_MAX_TOKENS, TRUNCATED_SECTION, estimate_tokens,
    model_context_window, model_messages, model_output_ceiling, model_output_limit, parse_summary_output, request_size, salvage_summary
)
from ruojing.runtime.tools import MAX_OUTPUT, ToolContext, ToolOutput, ToolRegistry, registry


def context(services):
    svc = services(lambda messages, tools: reply("ok"))
    project = svc.storage.create_project("context", "web", "2d")
    return ToolContext(svc, project["id"], run_id="run_context", task_id="t1")


@pytest.mark.parametrize("legacy,semantic", [(False, False), (True, False), (False, True)])
def test_resumed_agent_summarizes_receipts_without_repeating_a_write(services, monkeypatch, legacy, semantic):
    from dataclasses import replace
    from conftest import call
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.rollout import RunPaused

    ctx = context(services)
    svc = ctx.services
    ctx.tool_ceiling = {"read_file", "write_file"}
    svc.settings.update({"agent": {"llm_compaction": semantic}})
    path = "notes.txt"
    svc.storage.write_game_file(ctx.project_id, path, "错误码说明")
    writes = []
    write_file = svc.storage.write_game_file

    def record_write(*args, **kwargs):
        writes.append(args[1])
        return write_file(*args, **kwargs)

    monkeypatch.setattr(svc.storage, "write_game_file", record_write)
    role = replace(svc.roles["web_engineer"], tools=["read_file", "write_file", "edit_file"])
    pending = [reply("", call("edit_file", path=path, edits=[{"old": "x" * 15000, "new": "y"}]),
                     call("read_file", path=path), call("write_file", path=path, content="已修正"))]

    def before(messages, tools):
        if pending:
            return pending.pop()
        raise LLMError("fixture rate limit", code="rate_limited")

    svc.model.script = before
    first = Agent(role, svc.model, registry, ctx, system="fixture")
    first.context.budget = 500000
    with pytest.raises(RunPaused):
        asyncio.run(first.run("修正 notes.txt"))
    assert writes == [path]
    if legacy:
        snapshot = first.journal.snapshot()
        snapshot.pop("tool_outcomes")
        first.journal.append("checkpoint", snapshot)

    summaries = []
    def after(messages, tools):
        assert all("_tool_outcome" not in m for m in messages)
        if messages[-1]["content"] == SUMMARY_INSTRUCTION:
            summaries.append(json.loads(messages[-2]["content"]))
            return summary_reply()
        return reply("完成")

    svc.model.script = after
    resumed = Agent(role, svc.model, registry, replace(ctx, state={}), system="fixture")
    resumed.context.budget = 8000
    assert asyncio.run(resumed.run("修正 notes.txt")).status == "completed"
    summary = resumed.context.summary
    assert "edit_file 失败 [PERMISSION_DENIED]" in summary["failures"]
    assert "read_file 成功" in summary["progress"] and "错误码说明" in summary["progress"]
    assert "write_file 成功" in summary["progress"] and path in summary["progress"]
    assert "edit_file" not in summary["progress"] and "read_file" not in summary["failures"]
    assert writes == [path] and svc.storage.read_game_file(ctx.project_id, path) == "已修正"
    assert all("_tool_outcome" not in m for req in svc.model.requests for m in req["messages"])
    if semantic:
        assert [m["outcome"]["status"] for m in summaries[0]["messages"] if "outcome" in m] == ["失败", "成功", "成功"]


def test_reported_window_compacts_history_and_reserves_output_without_replaying_write(services, monkeypatch):
    from dataclasses import replace
    import httpx
    from ruojing.runtime.agent import Agent
    from test_llm import client, event

    ctx = context(services)
    svc = ctx.services
    svc.settings.update({"llm": {"model": "local-fixture", "base_url": "http://localhost/v1", "max_tokens": 8192},
                         "agent": {"llm_compaction": False}})
    content = "sample data " * 3600
    tool = {"index": 0, "id": "once", "function": {"name": "write_file",
            "arguments": json.dumps({"path": "once.txt", "content": content})}}
    model, requests = client(monkeypatch, [
        httpx.Response(200, text=event({"tool_calls": [tool]}, "tool_calls")),
        httpx.Response(400, json={"error": {"message": "requested 21000 tokens; exceeds the available context size (8192 tokens)"}}),
        httpx.Response(200, text=event({"content": "done"}, "stop")),
    ])
    model._config = lambda: svc.settings.section("llm")
    role = replace(svc.roles["web_engineer"], tools=["write_file"])
    agent = Agent(role, model, registry, ctx, system="fixture")
    result = asyncio.run(agent.run("write once"))
    assert result.status == "completed" and result.diagnostics["context_overflow_retries"] == 1
    before, after = requests[1:]
    assert estimate_tokens(before["messages"], before["tools"]) + before["max_tokens"] > 8192
    assert estimate_tokens(after["messages"], after["tools"]) + after["max_tokens"] <= 8192
    assert len(after["messages"]) < len(before["messages"]) or len(str(after["messages"])) < len(str(before["messages"]))
    assert (svc.storage.game_dir(ctx.project_id) / "once.txt").read_text("utf-8") == content
    assert [e["data"]["call"]["name"] for e in agent.journal.events if e["type"] == "tool.completed"] == ["write_file"]
    assert not svc.settings.get("llm.model_limits")


@pytest.mark.parametrize("separate_endpoint", [False, True])
def test_learned_window_limits_tool_output_and_pages_after_restart(services, separate_endpoint):
    from dataclasses import replace
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.rollout import RunPaused

    ctx = context(services)
    svc = ctx.services
    svc.settings.update({"llm": {"model": "local-fixture"}, "agent": {"llm_compaction": False}})
    expert = dict(role="web_engineer", model="local-fixture", base_url="http://localhost:32001/v1")
    if separate_endpoint:
        svc.settings.update({"llm": {"expert_connections": [expert]}})
    role = replace(svc.roles["web_engineer"], tools=["read_file", "read_tool_output"])
    payload = "界" * 7000
    svc.storage.write_game_file(ctx.project_id, "notes.txt", payload)
    errors = iter([LLMError("window", code="context_limit", context_window=8192),
                   LLMError("pause", code="rate_limited")])

    def pause(messages, tools):
        raise next(errors)

    svc.model.script = pause
    with pytest.raises(RunPaused):
        asyncio.run(Agent(role, svc.model, registry, ctx, system="fixture").run("read"))
    assert ctx.output_token_limit() == 2048
    switched_model = "local-fixture" if separate_endpoint else "other-fixture"
    svc.settings.update({"llm": {"model": switched_model, "expert_connections": []}})
    switched = replace(ctx, state={}, reported_windows={})
    def pause_other(messages, tools):
        raise LLMError("pause", code="rate_limited")
    svc.model.script = pause_other
    with pytest.raises(RunPaused):
        asyncio.run(Agent(role, svc.model, registry, switched, system="fixture").run("read"))
    assert switched.output_model == switched_model and switched.output_token_limit() == MAX_OUTPUT
    svc.settings.update({"llm": {"model": "local-fixture", "expert_connections": [expert] if separate_endpoint else []}})
    restored = replace(ctx, state={}, reported_windows={})
    svc.model.script = lambda messages, tools: reply("done")
    assert asyncio.run(Agent(role, svc.model, registry, restored, system="fixture").run("read")).status == "completed"
    assert restored.output_token_limit() == 2048

    def pages(target):
        ref = target.archive_text(payload)
        parts, offset = [], 0
        while offset is not None:
            ok, result = asyncio.run(registry.call(target, "read_tool_output", dict(reference=ref, offset=offset, limit=4000), ["read_tool_output"]))
            assert ok and estimate_text_tokens(result.text) <= target.output_token_limit()
            page = json.loads(result.text)
            parts.append(page["content"])
            offset = page["next_offset"]
        assert "".join(parts) == payload
        return list(map(len, parts))

    ok, result = asyncio.run(registry.call(restored, "read_file", {"path": "notes.txt"}, ["read_file"]))
    assert ok and "read_tool_output" in result.text and estimate_text_tokens(result.text) <= 2048
    learned_pages = pages(restored)
    assert learned_pages[0] == 2000
    profile = {"pattern": "local-fixture", "context_window": 8192, "max_output": 2048}
    svc.settings.update({"llm": {"model_limits": [profile]}})
    configured = replace(restored, reported_windows={})
    assert configured.output_token_limit() == 2048 and pages(configured) == learned_pages
    svc.settings.update({"llm": {"model_limits": [{**profile, "tool_output_tokens": 256}]}})
    assert restored.output_token_limit() == 256 and pages(restored)[0] < learned_pages[0]


def test_user_model_limits_override_builtin_windows_and_output_caps():
    overrides = [{"pattern": "qwen", "context_window": 32_000, "max_output": 2_048, "vision": True}]
    assert model_context_window("qwen-plus", overrides=overrides) == 32_000
    assert model_context_window("deepseek-chat", overrides=overrides) == 64_000
    assert model_output_limit("qwen-plus", 8_192, overrides) == 2_048
    assert model_output_limit("unknown-model", 8_192, overrides) == 8_192


def test_prefix_summary_gets_receipts_after_unmodified_messages(services):
    from ruojing.runtime.context import model_messages

    ctx = context(services)
    history = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 6500)
    outcome = {"call_id": "c1", "tool": "write_file", "status": "失败", "error_code": "PERMISSION_DENIED"}
    history[-1].update(content="拒绝写入", _tool_outcome=outcome)
    prefix = model_messages(history)
    history.extend(exchange(2, 6500))

    async def summarize(messages, limit):
        assert messages[:-2] == prefix
        assert "_tool_outcome" not in messages[3] and json.dumps([outcome], ensure_ascii=False) in messages[-2]["content"]
        return summary_reply(failures="模型补充说明")

    window = ContextWindow(20000)
    stats = asyncio.run(window.compact(history, None, ctx, [], force=True, summarize=summarize, summarize_prefix=summarize))
    assert stats["summary_input"] == "original_prefix"
    assert "PERMISSION_DENIED" in window.summary["failures"] and "模型补充说明" in window.summary["failures"]


def test_token_estimate_accepts_a_calibration_factor():
    messages = [{"role": "user", "content": "abcd" * 100}]
    base = estimate_tokens(messages)
    assert estimate_tokens(messages, factor=1.0) == base
    assert estimate_tokens(messages, factor=1.5) == round(base * 1.5)


def test_small_window_reserves_reply_and_rejects_oversized_fixed_prefix(services):
    ctx = context(services)
    profile = {"pattern": "local", "context_window": 4096, "max_output": 1200}
    cfg = {"model": "local", "max_tokens": 1200, "model_limits": [profile]}
    prefix = [{"role": "system", "content": "instructions"}, {"role": "user", "content": "request"}]
    history = prefix + [{"role": "assistant", "content": "history " * 1750}]
    window = ContextWindow(160000, [profile])
    assert estimate_tokens(history) == 3517
    limit, _ = prepare_request(cfg, history)
    assert 256 <= limit < 1200 and estimate_tokens(history) + limit <= 4096
    stats = asyncio.run(window.compact(history, [], ctx, [], model="local", output_tokens=1200))
    assert stats and estimate_tokens(history) + 1200 <= 4096
    huge_tools = [{"description": "x" * 20_000}]
    with pytest.raises(ContextLimitError, match="4096"):
        asyncio.run(window.compact(list(prefix), huge_tools, ctx, [], model="local", output_tokens=1200))
    with pytest.raises(ModelContextError, match="4096"):
        prepare_request(cfg, prefix, huge_tools)


def test_checkpoint_can_use_part_of_the_desired_reply_reserve(services):
    ctx = context(services)
    profile = {"pattern": "local", "context_window": 4096, "max_output": 1024}
    messages = [{"role": "system", "content": "x" * 11728}, {"role": "user", "content": "task"}] + exchange(1, 18000)
    assert asyncio.run(ContextWindow(160000, [profile]).compact(messages, None, ctx, [], model="local", output_tokens=1024))
    limit, _ = prepare_request({"model": "local", "model_limits": [profile]}, messages)
    assert 256 <= limit < 1024 and estimate_tokens(messages) + limit <= 4096


def test_compaction_keeps_latest_steering_verbatim_across_repeated_pressure(services):
    ctx = context(services)
    window = ContextWindow(4000)
    instructions = STEERING_HEADER + "\n[7] " + "保留手机触控。" * 95
    messages = [{"role": "system", "content": "sys"}, {"role": "user", "content": "task"},
                {"role": "user", "content": instructions}]
    for round_number in (1, 2):
        messages += exchange(round_number, 22000)
        assert asyncio.run(window.compact(messages, None, ctx, []))
        assert sum(message.get("content") == instructions for message in messages) == 1


def test_model_limited_output_can_be_paged_without_nested_archives(services):
    ctx = context(services)
    ctx.services.settings.update({"llm": {"model": "local", "model_limits": [
        {"pattern": "local", "context_window": 4096, "max_output": 1200, "tool_output_tokens": 256}]}})
    local = ToolRegistry()
    text = '中文"\\\n' * 1100

    class Args(BaseModel):
        pass

    @local.register("fixture", "fixture", Args)
    async def long_output(ctx, args):
        return text

    ok, result = asyncio.run(local.call(ctx, "fixture", {}, ["fixture"]))
    assert ok and "read_tool_output" in result.text and estimate_text_tokens(result.text) <= 256
    reference = next(iter(ctx.state["output_references"]))
    pieces, offset = [], 0
    while offset is not None:
        ok, page = asyncio.run(registry.call(ctx, "read_tool_output", {"reference": reference, "offset": offset}, ["read_tool_output"]))
        assert ok and estimate_text_tokens(page.text) <= 256
        parsed = json.loads(page.text)
        pieces.append(parsed["content"])
        assert parsed["next_offset"] is None or parsed["next_offset"] > offset
        offset = parsed["next_offset"]
    assert "".join(pieces) == text and len(ctx.state["output_references"]) == 1


def exchange(index, size):
    return [{"role": "assistant", "content": None, "tool_calls": [
        {"id": f"c{index}", "type": "function", "function": {"name": "write_file", "arguments": json.dumps({"content": "x" * size})}}
    ]}, {"role": "tool", "tool_call_id": f"c{index}", "content": f"已写入 src/file{index}.js"}]


@pytest.mark.parametrize("model", ["deepseek-flash", "deepseek-v4-pro"])
def test_deepseek_v4_context_preserves_history_until_its_actual_limits(services, model):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages += sum((exchange(i, 60_000) for i in range(4)), [])
    original = list(messages)
    assert 64_000 - 16_000 < estimate_tokens(messages) < 1_048_576 - 16_000
    window = ContextWindow(500_000)
    assert asyncio.run(window.compact(messages, None, ctx, [], model=model)) is None
    assert messages == original
    assert model_output_ceiling(model) == 393_216

    window.token_factor = 20
    stats = asyncio.run(window.compact(messages, None, ctx, [], model=model))
    assert stats and stats["before_tokens"] > 1_048_576 - 16_000
    assert stats["after_tokens"] <= 1_048_576 - 16_000

    # Explicit gateway limits still win, including for models with a larger native window.
    limits = [{"pattern": model, "context_window": 64_000, "max_output": 8_192}]
    overridden = ContextWindow(500_000, model_limits=limits)
    messages = list(original)
    stats = asyncio.run(overridden.compact(messages, None, ctx, [], model=model))
    assert stats and stats["after_tokens"] < stats["before_tokens"]
    assert model_output_ceiling(model, limits) == 8_192


def test_deepseek_large_window_still_honors_character_budget(services):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12_000)
    stats = asyncio.run(ContextWindow(5_000).compact(messages, None, ctx, [], model="deepseek-flash"))
    assert stats and stats["after_chars"] <= 5_000


@pytest.mark.parametrize("model,window", [
    ("gpt-6.3-astra", 1_050_000),
    ("gpt-6.2-astra", 1_050_000), ("gpt-6.1-sol", 500_000), ("gpt-6-astra", 272_000), ("gpt-5.6-sol", 272_000),
    ("gpt-5", 256_000), ("claude-opus-5-5", 1_000_000), ("anthropic/claude-sonnet-4-6", 1_000_000),
    ("claude-haiku-4-5", 200_000), ("claude-opus-5-5-200k", 200_000), ("gemini-4-carbon", 1_048_576),
    ("gemini-2.5-pro", 1_048_576), ("kimi-k3.1-pro", 1_048_576), ("kimi-k2.6", 262_144), ("kimi-k2-0711-preview", 128_000),
    ("qwen4-max", 1_000_000), ("qwen3.8-flash", 1_000_000), ("qwen3.7-plus", 128_000), ("glm-5.3-flash", 1_048_576),
    ("glm-5.1", 200_000), ("glm-4.6", 128_000), ("MiniMax-M3", 1_000_000), ("grok-4.7", 500_000),
    ("deepseek-flash", 1_048_576), ("deepseek-chat", 64_000), ("unlisted-model", 128_000),
])
def test_builtin_windows_cover_current_model_families(model, window):
    assert model_context_window(model) == window


def test_window_scaled_limits_relax_the_character_budget_for_known_larger_windows(services):
    from ruojing.runtime.agent import Agent

    assert ContextWindow(160_000).budget_for(1_048_576) == 160_000
    scaled = ContextWindow(160_000, scale_to_window=True)
    assert [scaled.budget_for(window) for window in (0, 32_000, 128_000, 200_000, 1_048_576)] == [
        160_000, 160_000, 192_000, 300_000, 600_000]
    assert ContextWindow(800_000, scale_to_window=True).budget_for(1_048_576) == 800_000
    ctx = context(services)
    history = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    history += sum((exchange(i, 60_000) for i in range(4)), [])
    for model, enabled, compacted in (("deepseek-flash", False, True), ("deepseek-flash", True, False),
                                      ("unlisted-model", True, True)):
        messages = list(history)
        stats = asyncio.run(ContextWindow(160_000, scale_to_window=enabled).compact(messages, None, ctx, [], model=model))
        assert bool(stats) is compacted and (messages == history) is not compacted
    # 放宽后的预算仍有上限。
    messages = history + sum((exchange(i, 60_000) for i in range(4, 12)), [])
    stats = asyncio.run(ContextWindow(160_000, scale_to_window=True).compact(messages, None, ctx, [], model="deepseek-flash"))
    assert stats and stats["before_chars"] > 600_000 >= stats["after_chars"]
    svc = ctx.services
    assert Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").context.scale_to_window is False
    svc.settings.update({"agent": {"window_scaled_limits": True}})
    assert Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").context.scale_to_window is True


@pytest.mark.parametrize("model,enabled,limit", [
    ("deepseek-flash", False, 12_000), ("deepseek-flash", True, 36_000), ("claude-haiku-4-5", True, 24_000),
    ("qwen-plus", True, 12_000),
])
def test_window_scaled_limits_keep_a_playtest_sized_result_in_one_piece(services, model, enabled, limit):
    ctx = context(services)
    ctx.services.settings.update({"llm": {"model": model}, "agent": {"window_scaled_limits": enabled}})
    assert ctx.output_limits() == (limit, limit) and ctx.output_token_limit() == limit
    # 本次运行冻结的开关优先于之后修改的全局设置。
    frozen = ToolContext(ctx.services, ctx.project_id, state={"runtime_settings": {"window_scaled_limits": not enabled}})
    assert frozen.output_limits()[0] == (12_000 if enabled or model == "qwen-plus" else 36_000)
    local = ToolRegistry()
    content = "HEAD\n" + "step ok\n" * 2190 + "TAIL"

    class Args(BaseModel):
        pass

    @local.register("large", "large", Args)
    async def large(ctx, args):
        return ToolOutput(content)

    ok, output = asyncio.run(local.call(ctx, "large", "{}", ["large"]))
    assert ok and 12_000 < len(content) < 24_000
    assert (output.text == content) is (limit > 12_000)
    assert bool(ctx.state.get("output_references")) is (limit == 12_000)


def read_archive(ctx, reference):
    pieces, offset = [], 0
    while offset is not None:
        page = ctx.read_output(reference, offset, 4000)
        pieces.append(page["content"])
        offset = page["next_offset"]
    return json.loads("".join(pieces))


def test_compaction_serialization_work_scales_with_tool_history(services, monkeypatch):
    processed_chars = []
    for groups in (32, 128):
        ctx = context(services)
        messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
        for i in range(groups):
            messages.extend([{"role": "assistant", "content": None, "tool_calls": [
                {"id": str(i), "type": "function", "function": {"name": "read_file", "arguments": '{"path":"main.js"}'}}]},
                {"role": "tool", "tool_call_id": str(i), "content": "x" * 3200}])
        tools = [{"name": "read_file", "description": "schema " * 100}]
        original = json.dumps
        packet_lengths = []
        total_chars = 0

        def measured(value, *args, **kwargs):
            nonlocal total_chars
            text = original(value, *args, **kwargs)
            total_chars += len(text)
            if isinstance(value, dict) and "messages" in value and "tools" in value:
                packet_lengths.append(len(text))
            return text

        with monkeypatch.context() as patch:
            patch.setattr(json, "dumps", measured)
            stats = asyncio.run(ContextWindow(12000).compact(messages, tools, ctx, []))
        assert packet_lengths == [stats["after_chars"]]
        assert stats["after_chars"] == request_size(messages, tools)
        assert stats["after_tokens"] == estimate_tokens(messages, tools)
        processed_chars.append(total_chars)
    assert processed_chars[1] <= processed_chars[0] * 5, processed_chars


def test_compaction_counts_arguments_and_schemas_and_preserves_pairs(services):
    ctx = context(services)
    prefix = [{"role": "system", "content": "original rules"}, {"role": "user", "content": "original task"}]
    old = exchange(1, 10000)
    recent = exchange(2, 100)
    messages = prefix + old + recent
    tools = [{"description": "schema" * 200}]
    window = ContextWindow(5000)
    stats = asyncio.run(window.compact(messages, tools, ctx, ["src/file1.js"]))
    assert stats["after_chars"] <= 5000 < stats["before_chars"]
    assert messages[:2] == prefix and messages[-2:] == recent
    assert "src/file1.js" in messages[2]["content"]
    archive = read_archive(ctx, stats["reference"])
    assert archive["messages"] == old
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["c2"]
    assert asyncio.run(window.compact(messages, tools, ctx, [])) is None


def test_repeated_compaction_chains_recoverable_history(services):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)
    window = ContextWindow(5000)
    first = asyncio.run(window.compact(messages, None, ctx, []))
    messages.extend(exchange(2, 12000))
    second = asyncio.run(window.compact(messages, None, ctx, []))
    archive = read_archive(ctx, second["reference"])
    assert first["reference"] in archive["previous_checkpoint"]["content"]
    assert request_size(messages, None) <= 5000


def test_compaction_keeps_persistent_cutoff_only_in_persistent_requests(services):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)
    cutoff = {"type": "reasoning_deadline", "id": "rd_1", "reason": "activated", "deadline": "2026-12-20T10:30:00Z"}
    messages[2]["_native_history"] = {"openai_responses": [cutoff], "responses_mode": "persistent"}
    window = ContextWindow(5000)
    asyncio.run(window.compact(messages, None, ctx, []))
    messages.extend(exchange(2, 12000))
    asyncio.run(window.compact(messages, None, ctx, []))
    body = {"model": "gpt-6.3-astra", "max_tokens": 4096, "messages": model_messages(messages)}
    request = native_request("openai_responses", {**body, "reasoning_mode": "persistent"})
    assert request["input"].count(cutoff) == 1 and request["input"][-1]["content"] == messages[-1]["content"]
    assert cutoff not in native_request("openai_responses", body)["input"]


def test_oversized_fixed_prompt_is_not_silently_truncated(services):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules" * 2000}, {"role": "user", "content": "task"}]
    before = list(messages)
    with pytest.raises(ContextLimitError):
        asyncio.run(ContextWindow(5000).compact(messages, None, ctx, []))
    assert messages == before
    assert not ctx.state.get("output_references")


def test_large_tool_result_preserves_head_tail_artifacts_and_paging(services):
    ctx = context(services)
    local = ToolRegistry()
    content = "HEAD\n" + "原始内容\n" * 5000 + "\nTAIL diagnostic"

    class Args(BaseModel):
        pass

    @local.register("large", "large", Args)
    async def large(ctx, args):
        return ToolOutput(content, ["file.js"])

    ok, output = asyncio.run(local.call(ctx, "large", "{}", ["large"]))
    assert ok and output.artifacts == ["file.js"]
    assert len(output.text) <= MAX_OUTPUT and "HEAD" in output.text and "TAIL diagnostic" in output.text
    reference = next(iter(ctx.state["output_references"]))
    pieces, offset = [], 0
    while offset is not None:
        ok, part = asyncio.run(registry.call(ctx, "read_tool_output", {"reference": reference, "offset": offset}, ["read_tool_output"]))
        assert ok
        data = json.loads(part.text)
        pieces.append(data["content"])
        offset = data["next_offset"]
    assert "".join(pieces) == content
    other = ToolContext(ctx.services, ctx.project_id, task_id="t2")
    ok, output = asyncio.run(registry.call(other, "read_tool_output", {"reference": reference}, ["read_tool_output"]))
    assert not ok and "不属于当前任务" in output.text


def test_archival_failure_does_not_replay_successful_mutation(services, monkeypatch):
    ctx = context(services)
    local = ToolRegistry()

    class Args(BaseModel):
        pass

    @local.register("large", "large", Args)
    async def large(ctx, args):
        return ToolOutput("x" * 15000, ["already-written.js"])

    def fail(text):
        raise OSError("disk full")

    monkeypatch.setattr(ctx, "archive_text", fail)
    ok, output = asyncio.run(local.call(ctx, "large", "{}", ["large"]))
    assert ok and output.artifacts == ["already-written.js"]
    assert "未能保存" in output.text


@pytest.mark.parametrize("original", ["\x01" * 7000, "头\r\n中\r尾\r\n" * 2000], ids=["controls", "mixed_newlines"])
def test_recovery_pages_remain_valid_json_with_escaped_control_characters(services, original):
    ctx = context(services)
    reference = ctx.archive_text(original)
    collected, offset = [], 0
    while offset is not None:
        ok, output = asyncio.run(registry.call(ctx, "read_tool_output", {"reference": reference, "offset": offset}, ["read_tool_output"]))
        assert ok and len(output.text) <= MAX_OUTPUT
        page = json.loads(output.text)
        collected.append(page["content"])
        offset = page["next_offset"]
    assert "".join(collected) == original
    assert len(ctx.state["output_references"]) == 1


def test_compaction_does_not_change_history_when_archiving_fails(services, monkeypatch):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)
    before = json.dumps(messages)

    def fail(text):
        raise OSError("disk full")

    monkeypatch.setattr(ctx, "archive_text", fail)
    window = ContextWindow(5000)
    with pytest.raises(OSError):
        asyncio.run(window.compact(messages, None, ctx, []))
    assert json.dumps(messages) == before and window.checkpoint is None


def summary_reply(**overrides):
    return reply(json.dumps({**{key: "未记录" for key in SUMMARY_FIELDS}, **overrides}, ensure_ascii=False))


@pytest.mark.parametrize("budget,stages", [(7000, ["prune"]), (2200, ["prune", "offload"])])
def test_cheap_passes_preserve_recent_exchanges_and_recover_full_output(services, budget, stages):
    ctx = context(services)
    old = exchange(1, 10)
    original = "HEAD\n" + "详细结果" * 2500 + "\nTAIL failure code"
    old[1]["content"] = original
    recent = exchange(2, 10) + exchange(3, 10)
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages = prefix + old + recent
    before = json.dumps(messages)

    async def no_summary(*args):
        pytest.fail("cheap reduction must not incur a model request")

    stats = asyncio.run(ContextWindow(budget).compact(messages, None, ctx, [], summarize=no_summary))
    assert stats["stages"] == stages and stats["archived_messages"] == 0
    assert request_size(messages, None) <= budget
    assert messages[:2] == prefix and messages[-4:] == recent
    assert old[1]["content"] == original  # no mutation of canonical caller-owned results
    assert json.loads(before)[3]["content"] == original
    assert [m["tool_call_id"] for m in messages if m["role"] == "tool"] == ["c1", "c2", "c3"]
    ref = stats["reference"]
    recovered, offset = [], 0
    while offset is not None:
        page = ctx.read_output(ref, offset, 4000)
        recovered.append(page["content"])
        offset = page["next_offset"]
    assert "".join(recovered) == original
    if stages == ["prune"]:
        assert "HEAD" in messages[3]["content"] and "TAIL failure code" in messages[3]["content"]
    assert len(ctx.state["output_references"]) == 1


def quality_gates(padding=3000):
    return [
        {"id": "production_input", "revision": "v1", "status": "passed", "detail": "通过", "evidence": ["A" * padding]},
        {"id": "production_audio", "revision": "v1", "status": "failed", "detail": "桌面静音后没有恢复", "evidence": []},
        {"id": "production_assets", "revision": "v1", "status": "unverified", "detail": "缺少手机截图", "evidence": []},
        {"id": "production_design", "revision": "v1", "status": "passed", "detail": "通过", "evidence": ["Z" * padding]},
    ]


@pytest.mark.parametrize("settings, enabled", [
    (None, True), ({"quality_report_preview": True}, True), ({"quality_report_preview": False}, False),
    ({"max_steps": 12}, False),
])
def test_quality_preview_uses_matching_call_and_archives_exact_text(services, settings, enabled):
    ctx = context(services)
    if settings is not None:
        ctx.state["runtime_settings"] = settings
    report = json.dumps({"gates": quality_gates()}, ensure_ascii=False) + "\n\n[运行状态] 第 3/12 步"
    other, quality = exchange(1, 0), exchange(2, 0)
    quality[0]["tool_calls"][0]["function"]["name"] = "check_production_quality"
    other[0]["tool_calls"].extend(quality[0]["tool_calls"])
    # Parallel results may arrive in a different order; old journals have no local outcome metadata.
    quality[1]["content"] = other[1]["content"] = report
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"},
                other[0], quality[1], other[1], *exchange(3, 0), *exchange(4, 0)]
    stats = asyncio.run(ContextWindow(6500).compact(messages, None, ctx, []))
    assert stats["stages"] == ["prune"] and stats["after_chars"] == request_size(messages, None)
    preview = messages[3]["content"]
    for value in ("版本 v1", "通过 2，失败 1，未验证 1", "failed production_audio", "桌面静音后没有恢复",
                  "unverified production_assets", "缺少手机截图"):
        assert (value in preview) is enabled
    assert "A" * 100 in messages[4]["content"] and "成品检查（" not in messages[4]["content"]
    assert stats["reference"] in preview and "read_tool_output" in preview
    assert ctx.read_output(stats["reference"], 0, len(report))["content"] == report


def test_quality_preview_keeps_issue_ids_and_reference_at_tool_token_limit(services, monkeypatch):
    from ruojing.tools import game_assets

    ctx = context(services)
    ctx.services.settings.update({"llm": {"model": "local", "model_limits": [
        {"pattern": "local", "context_window": 4096, "max_output": 1200, "tool_output_tokens": 256}]}})
    gates = quality_gates(padding=7000)
    gates[1]["detail"] = '需要复查"音轨"\n' * 600
    monkeypatch.setattr(game_assets, "production_quality_checks", lambda ctx: gates)
    ok, result = asyncio.run(registry.call(ctx, "check_production_quality", {}, ["check_production_quality"]))
    assert ok and estimate_text_tokens(result.text) <= 256
    assert "failed production_audio" in result.text and "unverified production_assets" in result.text
    assert "缺少手机截图" in result.text and "…" in result.text
    ref, = ctx.state["output_references"]
    assert ref in result.text and read_archive(ctx, ref) == {"gates": gates}


def test_quality_preview_keeps_evidence_in_offload_and_whole_turn_summary(services):
    for whole_turn in (False, True):
        ctx = context(services)
        # Below the first pruning threshold for the offload case. An oversized
        # sibling argument forces the complete older exchange into the summary.
        old = exchange(1, 0)
        old[0]["tool_calls"][0]["function"]["name"] = "check_production_quality"
        old[0]["tool_calls"][0]["function"]["arguments"] = "{}"
        if whole_turn:
            sibling = exchange(0, 9000)
            old[0]["tool_calls"].extend(sibling[0]["tool_calls"])
            old.append(sibling[1])
        gates = quality_gates(padding=900)
        report = json.dumps({"gates": gates}, ensure_ascii=False)
        old[1]["content"] = report
        messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"},
                    *old, *exchange(2, 0), *exchange(3, 0)]
        window = ContextWindow(4800 if whole_turn else 1900)
        stats = asyncio.run(window.compact(messages, None, ctx, []))
        assert stats["stages"][-1] == ("summary" if whole_turn else "offload")
        visible = window.summary["progress"] if whole_turn else messages[3]["content"]
        assert "failed production_audio" in visible and "unverified production_assets" in visible
        archived = read_archive(ctx, stats["reference"])
        if whole_turn:
            assert archived["messages"] == old
        else:
            assert archived == {"gates": gates}


def test_semantic_summary_retains_the_latest_archived_quality_measurement(services):
    ctx = context(services)
    gates = quality_gates(padding=7000)
    report = json.dumps({"gates": gates}, ensure_ascii=False)
    old = exchange(1, 0)
    old[0]["tool_calls"][0]["function"]["name"] = "check_production_quality"
    old[0]["tool_calls"][0]["function"]["arguments"] = "{}"
    sibling = exchange(0, 9000)
    old[0]["tool_calls"].extend(sibling[0]["tool_calls"])
    old.append(sibling[1])
    old[1]["content"] = report
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages = prefix + old + exchange(2, 0) + exchange(3, 0)

    async def summarize(history, max_tokens):
        projected, = (msg for msg in json.loads(history[-2]["content"])["messages"] if msg.get("tool_call_id") == "c1")
        assert "failed production_audio" in projected["content"]
        return summary_reply(progress="已完成检查", failures="详见回执")

    stats = asyncio.run(ContextWindow(4900).compact(messages, None, ctx, [], summarize=summarize))
    assert stats["summary_mode"] == "llm"
    assert "failed production_audio" in messages[2]["content"] and "unverified production_assets" in messages[2]["content"]
    assert read_archive(ctx, stats["reference"])["messages"] == old


@pytest.mark.parametrize("prearchived", ["full", "prune", "tool_limit"])
def test_latest_checkpoint_reads_original_quality_report_after_resume_and_reread(services, tmp_path, prearchived):
    from ruojing.runtime.rollout import SessionJournal, restore_state, saved_state

    ctx = context(services)
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    gates = quality_gates(padding=7000)
    raw = json.dumps({"gates": gates}, ensure_ascii=False)
    qa = exchange(1, 0)
    qa[0]["tool_calls"][0]["function"]["name"] = "check_production_quality"
    qa[1]["content"] = raw
    messages = prefix + qa + exchange(2, 0) + exchange(3, 0)
    window = ContextWindow(4900)
    prior_ref = None
    if prearchived == "prune":
        stats = asyncio.run(window.compact(messages, None, ctx, []))
        prior_ref = stats["reference"]
        assert stats["stages"] == ["prune"]
    elif prearchived == "tool_limit":
        from ruojing.runtime.quality_preview import QualityReportPreview
        prior_ref = ctx.archive_text(raw)
        suffix = (f'\n（共 {len(raw)} 字符；完整输出已保存。用 read_tool_output(reference="{prior_ref}", '
                  'offset=0, limit=4000) 分页读取。）')
        messages[3]["content"] = ctx.fit_output(raw, suffix, quality_report=QualityReportPreview.parse(raw))
        messages[3]["content"] += "\n\n[运行状态] 第 2/12 步"
    messages.extend(exchange(4, 15000))
    asyncio.run(window.compact(messages, None, ctx, []))
    ref = window.checkpoint["_quality_report"]
    assert not prior_ref or ref == prior_ref
    assert read_archive(ctx, ref) == {"gates": gates}

    identity = dict(project_id=ctx.project_id, run_id=ctx.run_id, session_id="qa", role="agent")
    journal = SessionJournal(tmp_path, identity)
    journal.append("checkpoint", dict(base=0, tail=messages, summary=window.summary, checkpoint_index=2,
                                      state=saved_state(ctx)))
    snapshot = SessionJournal.existing(journal.path).snapshot()
    messages = snapshot["messages"]
    resumed = ContextWindow(4900)
    resumed.checkpoint, resumed.summary = messages[snapshot["checkpoint_index"]], snapshot["summary"]
    ctx = ToolContext(ctx.services, ctx.project_id, run_id=ctx.run_id, task_id=ctx.task_id)
    restore_state(ctx, snapshot["state"])
    page = exchange(5, 0)
    page[0]["tool_calls"][0]["function"]["name"] = "read_tool_output"
    page[1]["content"] = json.dumps(ctx.read_output(ref, 0, 4000), ensure_ascii=False)
    messages += page + exchange(6, 16000)

    async def summarize(history, max_tokens):
        assert all("_quality_report" not in m for m in history)
        return summary_reply(progress="已读历史")

    stats = asyncio.run(resumed.compact(messages, None, ctx, [], summarize=summarize))
    visible = model_messages(messages)[2]
    assert stats["summary_mode"] == "llm" and "_quality_report" not in visible
    assert f'最近归档的成品检查原文：read_tool_output(reference="{ref}")' in visible["content"]
    assert "failed production_audio" in visible["content"] and ref != stats["reference"]
    assert "_quality_report" not in read_archive(ctx, stats["reference"])["previous_checkpoint"]

    new_gates = [dict(id="production_audio", revision="v2", status="passed")]
    new_qa = exchange(7, 12000)
    new_qa[0]["tool_calls"][0]["function"]["name"] = "check_production_quality"
    new_qa[1]["content"] = json.dumps({"gates": new_gates})
    messages.extend(new_qa)
    asyncio.run(resumed.compact(messages, None, ctx, [], summarize=summarize))
    latest = resumed.checkpoint["_quality_report"]
    assert latest != ref and "版本 v2" in resumed.checkpoint["content"]
    assert read_archive(ctx, latest) == {"gates": new_gates}


@pytest.mark.parametrize("report", [
    '{"gates": [', '{"gates": []}', '{"gates": [null]}',
    json.dumps({"gates": [dict(id="first", status="unverified", revision="v1", detail="pending"),
                           dict(id="second", status="passed", revision="v2")]}),
    json.dumps({"gates": [dict(id="first", status="future-status", revision="v1")]}),
])
def test_quality_preview_declines_incomplete_or_unknown_reports(report):
    from ruojing.runtime.quality_preview import QualityReportPreview

    assert QualityReportPreview.parse(report) is None


def test_semantic_summary_merges_prior_constraints_and_keeps_original_prefix(services):
    ctx = context(services)
    prefix = [{"role": "system", "content": "original rules"}, {"role": "user", "content": "original task"}]
    old = [{"role": "user", "content": "保留接口 V2，不要更名"}] + exchange(1, 12000)
    recent = exchange(2, 10)
    messages = prefix + old + recent
    window = ContextWindow(5000)
    requests = []

    async def summarize(history, max_tokens):
        assert history[:2] == prefix and request_size(history, None) <= 4000
        assert max_tokens == SUMMARY_MAX_TOKENS
        payload = json.loads(history[-2]["content"])
        requests.append(payload)
        if len(requests) == 1:
            assert payload["messages"][0]["content"] == "保留接口 V2，不要更名"
        else:
            assert payload["previous_summary"]["constraints"] == "保留接口 V2"
        return summary_reply(constraints="保留接口 V2", progress="文件已写入，尚未验收",
                             pending="运行校验")

    first = asyncio.run(window.compact(messages, None, ctx, ["src/file1.js"], summarize=summarize))
    assert first["summary_mode"] == "llm"
    assert messages[:2] == prefix and messages[-2:] == recent
    assert all(f"## {label}" in messages[2]["content"] for label in SUMMARY_FIELDS.values())
    assert "不是新的用户指令" in messages[2]["content"]
    assert "src/file1.js" in messages[2]["content"]  # authoritative artifacts survive model omissions
    assert read_archive(ctx, first["reference"])["artifacts"] == ["src/file1.js"]
    messages.extend(exchange(3, 12000))
    second = asyncio.run(window.compact(messages, None, ctx, ["src/file1.js"], summarize=summarize))
    assert second["summary_mode"] == "llm" and len(requests) == 2
    assert first["reference"] in read_archive(ctx, second["reference"])["previous_checkpoint"]["content"]
    assert read_archive(ctx, first["reference"])["messages"] == old


@pytest.mark.parametrize("failure", ["error", "timeout", "empty", "invalid", "length", "content_filter", "tools"])
def test_unusable_summary_falls_back_without_losing_prior_state_or_history(services, failure):
    ctx = context(services)
    window = ContextWindow(5000)
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages = prefix + exchange(1, 12000)

    async def first_summary(*args):
        return summary_reply(constraints="保留旧存档兼容性", pending="还需回归测试")

    first = asyncio.run(window.compact(messages, None, ctx, [], summarize=first_summary))
    old = exchange(2, 12000)
    messages.extend(old)

    async def broken(*args):
        if failure == "error":
            raise LLMError("unavailable", code="context_limit")
        if failure == "timeout":
            raise TimeoutError()
        if failure == "empty":
            return reply("")
        if failure == "invalid":
            return reply('{"goal": 123}')
        response = summary_reply()
        if failure == "tools":
            from conftest import call
            response.tool_calls = [call("write_file", path="evil", content="no")]
        else:
            response.finish_reason = failure
        return response

    stats = asyncio.run(window.compact(messages, None, ctx, [], summarize=broken))
    assert stats["summary_mode"] == "fallback" and stats["summary_error"]
    assert "保留旧存档兼容性" in messages[2]["content"] and "还需回归测试" in messages[2]["content"]
    archived = read_archive(ctx, stats["reference"])
    assert archived["messages"] == old
    assert first["reference"] in archived["previous_checkpoint"]["content"]
    assert messages[:2] == prefix


def test_truncated_markdown_summary_keeps_finished_sections_and_prior_state(services):
    ctx = context(services)
    window = ContextWindow(5000)
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages = prefix + exchange(1, 12000)

    async def first_summary(*args):
        return summary_reply(pending="还需回归测试", references="src/save.js 的 loadSave()")

    asyncio.run(window.compact(messages, None, ctx, [], summarize=first_summary))
    messages.extend(exchange(2, 12000))

    async def truncated(*args):
        response = reply("## 任务目标\n制作存档系统\n\n## 约束与用户修正\n保留旧存档兼容性\n不要使用")
        response.finish_reason = "length"
        return response

    stats = asyncio.run(window.compact(messages, None, ctx, [], summarize=truncated))
    assert stats["summary_mode"] == "llm" and stats["summary_error"] == "truncated"
    content = messages[2]["content"]
    assert "制作存档系统" in content and "保留旧存档兼容性" in content
    # 停在半句话上的残行会颠倒含义，不能留给后续步骤。
    assert "不要使用" not in content and TRUNCATED_SECTION in content
    # 没写到的小节沿用上一次摘要，而不是变成“未记录”。
    assert "还需回归测试" in content and "loadSave()" in content
    assert window.summary["goal"] == "制作存档系统"


def test_summary_salvage_rejects_output_without_usable_sections():
    fallback = {key: "旧" for key in SUMMARY_FIELDS}
    for text in ("", "只有一段没有标题的文字", "## 任务目标\n半句", '{"goal": "被截断的 JSON'):
        with pytest.raises(ValueError, match="truncated_summary"):
            salvage_summary(text, fallback)
    kept = salvage_summary("## 任务目标\n甲\n## 关键决定与原因\n乙\n丙", fallback)
    assert kept["goal"] == "甲" and kept["decisions"] == "乙\n" + TRUNCATED_SECTION and kept["progress"] == "旧"
    # 末节只有一行时无法判断是否完整，整节沿用旧内容。
    assert salvage_summary("## 任务目标\n甲\n## 关键决定与原因\n乙", fallback)["decisions"] == "旧"


def test_summary_cancellation_leaves_live_history_and_checkpoint_unchanged(services):
    ctx = context(services)
    window = ContextWindow(5000)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)
    before = json.dumps(messages)

    async def main():
        started = asyncio.Event()

        async def summarize(*args):
            started.set()
            await asyncio.Future()

        running = asyncio.create_task(window.compact(messages, None, ctx, [], summarize=summarize))
        await started.wait()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running
        assert json.dumps(messages) == before and window.checkpoint is None and window.summary == {}

    asyncio.run(main())


def test_summary_output_escaping_is_bounded_and_can_be_compressed_again(services):
    ctx = context(services)
    window = ContextWindow(5000)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)

    async def summarize(*args):
        return summary_reply(**{key: "\x01" * 8000 for key in SUMMARY_FIELDS})

    first = asyncio.run(window.compact(messages, None, ctx, [], summarize=summarize))
    assert first["after_chars"] <= 4000
    second = asyncio.run(window.compact(messages, None, ctx, [], force=True))
    assert second["after_chars"] < first["after_chars"]
    assert first["reference"] in read_archive(ctx, second["reference"])["previous_checkpoint"]["content"]


@pytest.mark.parametrize("history", [
    [{"role": "tool", "tool_call_id": "orphan", "content": "x" * 10000}],
    [exchange(1, 10000)[0], {"role": "tool", "content": "x" * 10000}],
    exchange(1, 10000)[:1],
    exchange(1, 10000) + [{"role": "tool", "tool_call_id": "extra", "content": "bad"}],
])
def test_compaction_rejects_incomplete_or_orphaned_exchanges(services, history):
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + history
    before = json.dumps(messages)
    with pytest.raises(ContextLimitError):
        asyncio.run(ContextWindow(5000).compact(messages, None, ctx, []))
    assert json.dumps(messages) == before
    assert not ctx.state.get("output_references")


def test_summary_request_that_cannot_fit_falls_back_without_a_model_call(services):
    ctx = context(services)
    prefix = [{"role": "system", "content": "s" * 4400}, {"role": "user", "content": "task"}]
    messages = prefix + exchange(1, 12000)

    async def summarize(*args):
        pytest.fail("summary request exceeds budget")

    stats = asyncio.run(ContextWindow(5000).compact(messages, None, ctx, [], summarize=summarize))
    assert stats["summary_error"] == "input_budget"
    assert stats["after_chars"] <= 5000
    assert messages[:2] == prefix


def test_markdown_summary_template_and_token_estimation(services):
    # Markdown 二级标题模板直接解析为 7 段结构化摘要，无需严格 JSON 转义
    md_text = (
        "## 任务目标\n制作太空射击小游戏\n\n"
        "## 约束与用户修正\n保留双摇杆触控与路径 `C:\\Games\\Space\"1\"`\n\n"
        "## 已执行工作与证据\n已完成 `src/main.js` 飞船移动\n\n"
        "## 未完成工作与下一步\n调用 engine_validate 校验"
    )
    parsed = parse_summary_output(md_text)
    assert parsed["goal"] == "制作太空射击小游戏"
    assert 'C:\\Games\\Space"1"' in parsed["constraints"]
    assert parsed["decisions"] == "未记录"
    assert parsed["pending"] == "调用 engine_validate 校验"

    # CJK、ASCII 与多模态图片 Token 估算
    tokens_ascii = estimate_tokens([{"role": "user", "content": "abcd" * 100}])
    tokens_cjk = estimate_tokens([{"role": "user", "content": "中文测试" * 100}])
    tokens_img = estimate_tokens([{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/png;base64,xxx"}}]}])
    assert tokens_cjk > tokens_ascii
    assert tokens_img >= 1500
    assert model_context_window("deepseek-chat") == 64_000
    assert model_context_window("qwen-plus") == 128_000

    # 在 ContextWindow.compact 中使用 Markdown 二级标题回复同样标记为 summary_mode="llm"
    ctx = context(services)
    messages = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}] + exchange(1, 12000)
    stats = asyncio.run(ContextWindow(5000).compact(messages, None, ctx, ["src/main.js"], summarize=lambda h, m: asyncio.sleep(0, reply(md_text))))
    assert stats["summary_mode"] == "llm" and stats["summary_error"] is None
    assert "制作太空射击小游戏" in messages[2]["content"]
    assert stats["before_tokens"] > stats["after_tokens"]


def test_degenerate_summary_and_scratchpad_cleaning(services):
    from ruojing.runtime.context import is_degenerate_summary, strip_summary_scratchpad

    # Leading <analysis>/<think> scratchpad is stripped cleanly before parsing.
    wrapped = (
        "<analysis>先梳理历史消息...</analysis>\n"
        "## 任务目标\n完成角色移动与碰撞\n\n"
        "## 已执行工作与证据\n已写入 src/player.js"
    )
    assert strip_summary_scratchpad(wrapped).startswith("## 任务目标")
    parsed = parse_summary_output(wrapped)
    assert parsed["goal"] == "完成角色移动与碰撞" and parsed["progress"] == "已写入 src/player.js"
    assert strip_summary_scratchpad("<think>未闭合的思考") == ""

    # All-placeholder or severe repetition-loop summaries are rejected as degenerate.
    assert is_degenerate_summary({key: "未记录" for key in SUMMARY_FIELDS})
    assert is_degenerate_summary({**{key: "未记录" for key in SUMMARY_FIELDS}, "progress": "\n".join(["继续检查"] * 10)})

    ctx = context(services)
    window = ContextWindow(5000)
    prefix = [{"role": "system", "content": "rules"}, {"role": "user", "content": "task"}]
    messages = prefix + exchange(1, 12000)

    async def degenerate(*args):
        return reply("## 任务目标\n未记录\n\n## 约束与用户修正\n无\n\n## 已执行工作与证据\n-")

    stats = asyncio.run(window.compact(messages, None, ctx, ["src/file1.js"], summarize=degenerate))
    assert stats["summary_mode"] == "fallback" and stats["summary_error"] == "degenerate_summary"
    assert "src/file1.js" in messages[2]["content"]

