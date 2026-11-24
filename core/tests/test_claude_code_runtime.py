import asyncio
import json
import sys
import time

import pytest

from ruojing.runtime.claude_code import ClaudeCodeAgent, ClaudeCodeError
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.tools import ToolContext, ToolOutput, registry
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


FAKE_CLAUDE = r'''
import json
import sys
sys.stdin.reconfigure(encoding="utf-8")
sys.stdout.reconfigure(encoding="utf-8")

def write(value):
    sys.stdout.write(json.dumps(value, separators=(",", ":")) + "\n")
    sys.stdout.flush()

def respond(request_id, response):
    write({"type": "control_request", "request_id": request_id,
           "request": {"subtype": "mcp_message", "message": response}})
    return json.loads(sys.stdin.readline())

args = sys.argv[1:]
assert "--strict-mcp-config" in args
assert args[args.index("--tools") + 1] == ""
session_flag = "--resume" if "--resume" in args else "--session-id"
session_id = args[args.index(session_flag) + 1]

for raw in sys.stdin:
    message = json.loads(raw)
    if message.get("type") == "control_request":
        request = message.get("request") or {}
        if request.get("subtype") == "initialize":
            assert request["sdkMcpServers"] == ["ruojing"]
            write({"type": "control_response", "response": {"subtype": "success",
                   "request_id": message["request_id"], "response": {}}})
        elif request.get("subtype") == "interrupt":
            write({"type": "control_response", "response": {"subtype": "success",
                   "request_id": message["request_id"], "response": {}}})
        continue
    if message.get("type") != "user":
        continue
    prompt = message["message"]["content"]
    if "--resume" in args:
        assert session_id == "claude-session-fixture"
        assert "继续当前 Claude Code 会话" in prompt, repr(prompt)
    write({"type": "system", "subtype": "init", "session_id": session_id})
    initialized = respond("mcp-initialize", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
        "params": {"protocolVersion": "2025-06-18"}})
    assert initialized["response"]["response"]["mcp_response"]["result"]["serverInfo"]["name"] == "ruojing"
    listed = respond("mcp-list", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = listed["response"]["response"]["mcp_response"]["result"]["tools"]
    assert any(tool["name"] == "write_file" for tool in tools)
    called = respond("mcp-call", {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
        "params": {"name": "write_file", "arguments": {"path": "claude.txt", "content": "via registry"},
                   "_meta": {"claudecode/toolUseId": "toolu-claude-fixture"}}})
    tool_result = called["response"]["response"]["mcp_response"]["result"]
    assert tool_result["isError"] is False
    write({"type": "stream_event", "event": {"type": "message_start", "message": {"id": "message-1"}}})
    write({"type": "stream_event", "event": {"type": "content_block_delta", "index": 0,
           "delta": {"type": "text_delta", "text": "已完成"}}})
    write({"type": "assistant", "message": {"id": "message-1", "content": [
        {"type": "text", "text": "已完成"}], "usage": {"input_tokens": 13, "output_tokens": 7,
        "cache_read_input_tokens": 2, "cache_creation_input_tokens": 1}}})
    write({"type": "result", "subtype": "success", "is_error": False, "result": "已完成",
           "usage": {"input_tokens": 13, "output_tokens": 7, "cache_read_input_tokens": 2,
                     "cache_creation_input_tokens": 1}, "modelUsage": {"claude-sonnet-fixture": {}}})
    break
'''


FAKE_CLAUDE_EXIT = r'''
import json
import sys
for raw in sys.stdin:
    message = json.loads(raw)
    if message.get("type") == "control_request":
        write = lambda value: (sys.stdout.write(json.dumps(value) + "\n"), sys.stdout.flush())
        write({"type": "control_response", "response": {"subtype": "success",
               "request_id": message["request_id"], "response": {}}})
    elif message.get("type") == "user":
        sys.exit(3)
'''


@pytest.fixture
def fake_claude():
    return sys.executable, "-u", "-c", FAKE_CLAUDE


def make_context(service, project, *, run_id="run_claude_fixture"):
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id=run_id, task_id="task", role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    return role, context


def test_claude_code_uses_ruojing_mcp_tools_and_records_session(services, fake_claude):
    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code 工具桥", "web", "2d")
    role, context = make_context(service, project)
    session_ids = []
    runner = ClaudeCodeAgent(registry, context, role, system="fixture instructions", max_steps=8,
                             command=fake_claude, on_session=session_ids.append)

    result = asyncio.run(runner.run("写一个文件"))

    assert result.status == "completed"
    assert result.text == "已完成"
    assert result.steps == 1
    assert result.usage == {"prompt_tokens": 16, "completion_tokens": 7}
    assert session_ids == [runner.session_id]
    assert (service.storage.game_dir(project["id"]) / "claude.txt").read_text("utf-8") == "via registry"
    journal = SessionJournal.existing(next(rollout_dir(service.storage, project["id"], "run_claude_fixture").glob("*.jsonl")))
    assert journal.finished()["result"]["text"] == "已完成"
    assert any(event["type"] == "tool.completed" and event["data"]["call"]["name"] == "write_file"
               for event in journal.events)
    assert any(event["type"] == "model.call" and event["data"]["source"] == "claude_code_cli"
               for event in journal.events)


def test_claude_code_resumes_saved_session(services, fake_claude):
    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code 会话恢复", "web", "2d")
    role, context = make_context(service, project, run_id="run_claude_resume")
    runner = ClaudeCodeAgent(registry, context, role, system="fixture instructions", max_steps=8,
                             command=fake_claude, session_id="claude-session-fixture")

    result = asyncio.run(runner.run("继续任务"))

    assert result.status == "completed"
    assert result.text == "已完成"


@pytest.mark.parametrize("decision,tool_name", [
    ("retry", "write_file"),
    ("answer", "ask_user"),
    ("skip", "write_file"),
])
def test_claude_code_restores_resolved_tool_calls(services, monkeypatch, decision, tool_name):
    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code 恢复决策", "web", "2d")
    role, context = make_context(service, project, run_id=f"run_claude_{decision}")
    session_id = "claude-session-recovery"
    runner = ClaudeCodeAgent(registry, context, role, system="fixture instructions", max_steps=8,
                             command=fake_claude, session_id=session_id)
    runner._started = time.monotonic()
    identity = {"project_id": project["id"], "run_id": context.run_id,
                "session_id": context.session_id or context.task_id, "role": role.id}
    journal = SessionJournal(rollout_dir(service.storage, project["id"], context.run_id), identity)
    runner.journal = journal
    key = f"claude_code:{session_id}:call-recovery"
    call = {"id": "call-recovery", "name": tool_name,
            "arguments": json.dumps({"path": "recovered.txt", "content": "recovered"}, ensure_ascii=False)}
    journal.append("tool.started", {"key": key, "call": call, "approval_target": None})
    approval_target = None
    if decision in {"retry", "skip"}:
        approval_target = "approval-fixture"
        journal.append("tool.approval_required", {"key": key, "call": call,
            "approval_target": approval_target, "message": "需要批准", "permission": {"tool": tool_name}})
    value = "玩家偏好像素风格" if decision == "answer" else ""
    resolution_key = key if approval_target is None else f"{key}@approval:{approval_target}"
    journal.resolve(resolution_key, decision, value)

    calls = []
    pending_during_call = []

    async def recover_tool(call_ctx, name, arguments, allowed):
        calls.append((call_ctx, name, arguments, allowed))
        pending_during_call.extend(item for item in journal.pending(registry) if item["key"] == key)
        return True, ToolOutput("重放成功")

    monkeypatch.setattr(registry, "call", recover_tool)
    asyncio.run(runner._restore_resolved_calls())

    assert len(calls) == int(decision == "retry")
    if decision == "retry":
        assert calls[0][0].approval_target == approval_target
        assert len(pending_during_call) == 1
    result_event = journal.tool_record(key)
    assert result_event["type"] == "tool.completed"
    assert result_event["data"]["ok"] is (decision != "skip")
    if decision == "skip":
        assert result_event["data"]["error_code"] == "USER_SKIPPED"
    if decision == "answer":
        assert "用户回答：" + value in runner._final_message
    if decision == "retry":
        resolved_seq = next(event["seq"] for event in journal.events
                            if event["type"] == "tool.resolved" and event["data"]["key"] == key)
        started_seq = next(event["seq"] for event in journal.events
                           if event["type"] == "tool.started" and event["data"]["key"] == key
                           and event["seq"] > resolved_seq)
        assert started_seq < result_event["seq"]


def test_claude_code_recovered_stop_tool_finalizes_without_new_prompt(services, fake_claude, monkeypatch):
    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code 恢复提交", "web", "2d")
    role, context = make_context(service, project, run_id="run_claude_stop_recovery")
    session_id = "claude-session-stop-recovery"
    key = f"claude_code:{session_id}:call-submit"
    identity = {"project_id": project["id"], "run_id": context.run_id,
                "session_id": context.session_id or context.task_id, "role": role.id}
    journal = SessionJournal(rollout_dir(service.storage, project["id"], context.run_id), identity)
    call = {"id": "call-submit", "name": "write_file",
            "arguments": json.dumps({"path": "submitted.txt", "content": "submitted"})}
    journal.append("tool.started", {"key": key, "call": call, "approval_target": None})
    journal.append("tool.approval_required", {"key": key, "call": call, "approval_target": "submit-approval",
        "message": "需要批准", "permission": {"tool": "write_file"}})
    journal.resolve(f"{key}@approval:submit-approval", "retry")

    calls = []

    async def submit_tool(call_ctx, name, arguments, allowed):
        calls.append((name, arguments))
        return True, ToolOutput("提交成功")

    monkeypatch.setattr(registry, "call", submit_tool)
    runner = ClaudeCodeAgent(registry, context, role, system="fixture instructions", max_steps=8,
                             stop_tools=frozenset({"write_file"}), command=fake_claude,
                             session_id=session_id)

    result = asyncio.run(runner.run("这段提示不应再次发送"))

    assert calls == [("write_file", call["arguments"])]
    assert result.status == "completed"
    assert result.termination_reason == "stop_tool"
    assert result.text == "提交成功"
    journal_after = SessionJournal.existing(journal.path)
    assert journal_after.finished()["result"]["termination_reason"] == "stop_tool"
    assert any(event["type"] == "agent.message" and event["data"]["text"] == "提交成功"
               for event in service.bus.history(context.run_id))


def test_claude_code_reports_cli_exit_promptly(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code 进程退出", "web", "2d")
    role, context = make_context(service, project, run_id="run_claude_exit")
    runner = ClaudeCodeAgent(registry, context, role, system="fixture instructions", max_steps=8,
                             command=(sys.executable, "-u", "-c", FAKE_CLAUDE_EXIT))

    with pytest.raises(ClaudeCodeError, match="已退出"):
        asyncio.run(asyncio.wait_for(runner.run("继续任务"), timeout=2))


def test_claude_code_runtime_is_single_agent_and_requires_disabled_run_token_cap(services):
    assert RunInput(prompt="制作游戏", mode="agent", runtime="claude_code").runtime == "claude_code"
    with pytest.raises(ValueError, match="仅支持单智能体模式"):
        RunInput(prompt="制作游戏", mode="team", runtime="claude_code")
    with pytest.raises(ValueError, match="Token 总上限"):
        RunInput(prompt="制作游戏", mode="agent", runtime="claude_code", max_run_tokens=1000)

    service = services(lambda *_: None)
    project = service.storage.create_project("Claude Code Token 上限", "web", "2d")
    service.settings.update({"agent": {"max_run_tokens": 1000}})
    with pytest.raises(ValueError, match="Token 总上限"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="claude_code")
