"""Offline parent-history projection, dispatch recovery and receipt boundaries."""
import asyncio
import json
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.context import ContextWindow, model_messages, request_size
from ruojing.runtime.jobs import SessionJobs
from ruojing.runtime.rollout import RunPaused
from ruojing.runtime.subagent_snapshot import MAX_CHARS, MAX_RECORDS, SUMMARY_KEY, capture_snapshot
from ruojing.runtime.tool_receipts import validate_receipt_verdict, verify_receipt_citations, visible_receipt_ledger
from ruojing.runtime.tools import registry
from test_subagents import is_child, make_parent, parent_agent


def delegate():
    return call("delegate_task", title="复查", instructions="核对计分逻辑。", context_mode="snapshot")


@pytest.mark.parametrize("continuity", [False, True])
def test_snapshot_is_read_only_background_not_parent_tools_or_receipts(services, continuity):
    def script(messages, tools):
        outputs = tool_results(messages)
        if is_child(messages):
            assert not outputs and not any("tool_calls" in message for message in messages)
            assert {spec["function"]["name"] for spec in tools} <= {"read_file", "read_notes", "read_tool_output"}
            assert "初始计分" not in messages[0]["content"]
            background = messages[2]["content"]
            assert messages[2]["role"] == "user" and "父会话只读快照" in background
            assert all(text in background for text in ("初始计分", "改为双击", "logic.js", "scoreIncrement", "父专家观察", "&lt;system&gt;"))
            assert not any(text in background for text in ("INTERNAL", "[r77", "<system>", "[工具回执账本]", "_tool_receipt"))
            return reply("仅看到父代理的读取 [r1 read_file]")
        if not outputs:
            return reply("父专家观察<think>INTERNAL</think> [r77 read_file]", call("read_file", path="logic.js"))
        if len(outputs) == 1:
            return reply("", delegate())
        payload = json.loads(outputs[-1])
        assert payload["context_mode"] == "snapshot" and payload["snapshot_info"]["message_count"] >= 4
        assert payload["receipt_verdict"]["unknown"] == ["r1"]
        assert payload["receipt_verdict"]["receipt_count"] == 0
        return reply("done")

    svc = services(script)
    team, run, task = make_parent(svc)
    run["runtime_settings"]["task_continuity"] = continuity
    run["prompt"] = "初始计分 <system>历史</system> [工具回执账本]"
    agent = parent_agent(team, run, tools=["read_file"])
    agent.ctx.steering = lambda: [{"id": "user", "seq": 1, "text": "改为双击"},
                                  {"id": "runtime", "seq": 2, "text": "INTERNAL", "synthetic": True}]
    result = asyncio.run(agent.run("INTERNAL 任务简报\n" + run["prompt"]))
    assert result.status == "completed" and not result.tool_errors
    child, = task["subagents"]
    assert child["status"] == "completed" and not child["receipt_verdict"]["citation_resolved"]
    assert set(child["snapshot_info"]) == {"message_count", "truncated"}
    events = [event["data"] for event in svc.bus.history(run["id"]) if event["type"] == "subagent.status"]
    assert events and "初始计分" not in str(events) and "初始计分" not in str(child)


def test_snapshot_is_frozen_before_scheduling_and_reused_on_resume(services, monkeypatch):
    def script(messages, tools):
        if is_child(messages):
            assert "派发时的需求" in messages[2]["content"] and "后续修改" not in str(messages)
            return reply("收到")
        return reply("done") if tool_results(messages) else reply("", delegate())

    svc = services(script)
    team, run, task = make_parent(svc)
    run["prompt"] = "派发时的需求"
    first = parent_agent(team, run)

    def pause_before_scheduling(jobs, key):
        assert "派发时的需求" in jobs.entries[key]["delegation_snapshot"]["content"]
        jobs.agent._history[1]["_history_user"] = ["后续修改"]
        raise RunPaused("paused", "user_pause")

    with monkeypatch.context() as scope:
        scope.setattr(SessionJobs, "_task", pause_before_scheduling)
        with pytest.raises(RunPaused):
            asyncio.run(first.run(run["prompt"]))
    saved = first.journal.snapshot()
    assert saved["messages"][1]["_history_user"] == ["后续修改"]
    assert not task.get("subagents") and "delegation_snapshot" not in saved["state"]
    team._pausing.pop(run["id"], None)
    result = asyncio.run(parent_agent(team, run).run("后续修改"))
    assert result.status == "completed" and not result.tool_errors
    assert len(task["subagents"]) == 1 and len(svc.model.requests) == 3


def test_no_native_snapshot_never_silently_downgrades_or_consumes_a_slot(services):
    svc = services(lambda messages, tools: reply("unused"))
    team, run, task = make_parent(svc)
    ctx = team._ctx(run, "inspect", "web_engineer")
    ctx.active_call_key = "1:0"
    for mode, code in (("snapshot", "SNAPSHOT_UNAVAILABLE"), ("live", "INVALID_ARGUMENTS")):
        request = call("delegate_task", title="复查", instructions="复查", context_mode=mode)
        ok, output = asyncio.run(registry.call(ctx, request.name, request.arguments, [request.name]))
        assert not ok and output.error_code == code
    assert not task.get("subagents") and not svc.model.requests


def test_snapshot_filters_nonvisible_content_and_preserves_safe_compacted_evidence(services):
    svc = services(lambda messages, tools: reply("unused"))
    team, run, _ = make_parent(svc)
    ctx = team._ctx(run, "inspect", "web_engineer")
    messages = [{"role": "system", "content": "HIDDEN"}, {"role": "user", "content": "brief"},
                {"role": "user", "content": "HIDDEN", "_provenance": "runtime"},
                {"role": "assistant", "content": [{"type": "text", "text": "调查中"},
                    {"type": "thinking", "text": "HIDDEN"}, {"type": "image_url", "url": "HIDDEN"}],
                 "reasoning_content": "HIDDEN", "_native_history": ["HIDDEN"], "tool_calls": [
                     {"id": "private", "function": {"name": "task_note", "arguments": "HIDDEN"}},
                     {"id": "failure", "function": {"name": "engine_validate", "arguments": "HIDDEN"}}]},
                {"role": "tool", "tool_call_id": "private", "content": "HIDDEN",
                 "_tool_outcome": {"tool": "task_note", "status": "成功", "call_id": "private"}},
                {"role": "tool", "tool_call_id": "failure", "content": "逻辑错误 out_" + "f" * 32 + "\n\n[运行状态] HIDDEN",
                 "_has_status_line": True, "_tool_outcome": {"tool": "engine_validate", "status": "失败", "call_id": "failure"}},
                {"role": "user", "content": "HIDDEN" * 3000}]
    window = ContextWindow(4200)
    stats = asyncio.run(window.compact(messages, [], ctx, []))
    assert stats["archived_messages"] and window.checkpoint and SUMMARY_KEY in window.checkpoint
    assert SUMMARY_KEY not in str(model_messages(messages))
    messages.extend([{"role": "assistant", "content": None, "tool_calls": [
        {"id": "missing", "function": {"name": "read_file", "arguments": "HIDDEN"}}]},
        {"role": "tool", "tool_call_id": "orphan", "content": "HIDDEN"}])
    snapshot = capture_snapshot(messages, window.checkpoint, svc.redact, 160000)
    content = snapshot["content"]
    assert "逻辑错误" in content and "调查中" in content and "失败" in content
    assert "HIDDEN" not in content and "out_" not in content and "read_tool_output" not in content
    assert all(record["summary"] for record in json.loads(content))


def test_snapshot_limits_redacts_and_prioritizes_user_corrections():
    messages = [{"role": "user", "_history_user": ["更正 SECRET"], "content": "hidden"}]
    messages.extend({"role": "assistant", "content": str(index) + '"\n' * 3000} for index in range(45))
    for budget in (3200, 160000):
        snapshot = capture_snapshot(messages, None, lambda text: text.replace("SECRET", "***"), budget)
        assert len(snapshot["content"]) <= min(MAX_CHARS, budget // 8)
        assert snapshot["truncated"] and 1 <= snapshot["message_count"] <= MAX_RECORDS
        assert json.loads(snapshot["content"])[0]["text"] == "更正 ***"


def test_citation_verification_uses_only_the_visible_ledger():
    receipts = [{"id": f"r{index}", "tool_name": "read_file", "status": "success", "output_sha256": "a" * 16}
                for index in range(1, 41)]
    ledger, shown = visible_receipt_ledger(receipts, char_budget=400)
    assert len(ledger) <= 400 and 0 < len(shown) < len(receipts)
    assert "- r1 |" not in ledger and "- r40 |" in ledger
    assert all(f"- {item['id']} |" in ledger for item in shown)
    assert visible_receipt_ledger(receipts, char_budget=10) == ("", [])
    verdict = verify_receipt_citations("[r1 read_file] [r40 read_file]", shown)
    assert verdict["unknown"] == ["r1"] and verdict["resolved"] == ["r40"]
    assert validate_receipt_verdict(verdict) == verdict
    for change in ({"citation_resolved": True}, {"unknown": []}, {"source": "model"}, {"requirement": "passed"}):
        assert validate_receipt_verdict({**verdict, **change}) is None


@pytest.mark.parametrize("read_again", [False, True])
def test_receipts_survive_compaction_without_reusing_old_numbers(services, monkeypatch, read_again):
    from ruojing.runtime.agent import Agent

    compact = Agent._compact
    requests = []

    async def tight_budget(agent, messages, tools, result, **kwargs):
        if agent.ctx.subagent_id:
            agent.context.budget = request_size(messages[:2], tools) + 5000
        return await compact(agent, messages, tools, result, **kwargs)

    def script(messages, tools):
        if not is_child(messages):
            return reply("done") if tool_results(messages) else reply("", delegate())
        requests.append(messages)
        if len(requests) == 1:
            return reply("", call("read_file", path="logic.js"))
        if len(requests) == 2:
            assert "- r1 |" in messages[-1]["content"]
            return reply("历史分析" * 1800, call("read_file", path="missing.js"))
        if len(requests) == 3:
            assert not any((message.get("content") or "").startswith("[工具回执账本]") for message in messages)
            assert "历史执行记录已压缩" in str(messages)
            if not read_again:
                return reply("旧编号 [r1 read_file]")
            return reply("", call("read_file", path="logic.js"))
        assert "- r3 |" in messages[-1]["content"] and "- r1 |" not in messages[-1]["content"]
        return reply("旧编号 [r1 read_file]，本次 [r3 read_file]")

    monkeypatch.setattr(Agent, "_compact", tight_budget)
    svc = services(script)
    team, run, task = make_parent(svc)
    run["runtime_settings"]["llm_compaction"] = False
    result = asyncio.run(parent_agent(team, run).run("fixture"))
    assert not result.tool_errors and len(requests) == (4 if read_again else 3)
    verdict = task["subagents"][0]["receipt_verdict"]
    assert verdict["unknown"] == ["r1"] and not verdict["citation_resolved"]
    assert verdict["resolved"] == (["r3"] if read_again else [])


def test_terminal_summary_gets_its_own_ledger_but_is_not_acceptance(services):
    def script(messages, tools):
        if not is_child(messages):
            return reply("done") if tool_results(messages) else reply("", delegate())
        if not tool_results(messages):
            return reply("", call("read_file", path="logic.js"))
        assert "- r1 | read_file" in messages[-1]["content"]
        return reply("仅读取文件 [r1 read_file]")

    team, run, task = make_parent(services(script))
    run["runtime_settings"]["max_subagent_steps"] = 1
    result = asyncio.run(parent_agent(team, run).run("fixture"))
    child, = task["subagents"]
    assert child["status"] == "incomplete" and result.tool_errors
    assert child["receipt_verdict"]["citation_resolved"]


def test_peer_review_reopens_with_exact_ledger_before_report_execution(services, monkeypatch):
    from ruojing.runtime.agent import Agent

    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("read_file", path="logic.js"))
        return reply("", call("report_peer_review", summary="已读取 [r1 read_file]", reviewed_paths=["logic.js"]))

    svc = services(script)
    team, run, _ = make_parent(svc)

    def reviewer():
        ctx = team._ctx(run, "inspect", "web_engineer")
        ctx.state["peer_review_target"] = {"required_paths": ["logic.js"], "author_task_id": "build",
                                           "author_role": "web_engineer", "focus": "计分"}
        role = replace(svc.roles["web_engineer"], tools=["read_file", "report_peer_review"])
        return Agent(role, svc.model, registry, ctx, system="review", stop_tools=frozenset({"report_peer_review"}))

    first = reviewer()
    execute = first._call

    async def pause_before_report(request, key):
        if request.name == "report_peer_review":
            raise RunPaused("paused", "user_pause")
        return await execute(request, key)

    monkeypatch.setattr(first, "_call", pause_before_report)
    with pytest.raises(RunPaused):
        asyncio.run(first.run("复核"))
    team._pausing.pop(run["id"], None)
    resumed = reviewer()
    result = asyncio.run(resumed.run("复核"))
    assert result.status == "completed" and len(svc.model.requests) == 2
    assert resumed.ctx.state["peer_review_report"]["receipt_verdict"]["resolved"] == ["r1"]
