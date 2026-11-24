import asyncio
import sys

import pytest

from ruojing.runtime.codex_agent import CodexAgent
from ruojing.runtime.codex_app_server import CodexAppServerError
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.rollout import RunPaused, SessionJournal, rollout_dir
from ruojing.runtime.tools import ToolContext, registry
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


FAKE_CODEX_SERVER = r'''
import json
import sys

def write(value):
    sys.stdout.write(json.dumps(value, separators=(",", ":")) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    message = json.loads(raw)
    method = message.get("method")
    params = message.get("params") or {}
    request_id = message.get("id")
    if method == "initialize":
        write({"jsonrpc": "2.0", "id": request_id, "result": {}})
    elif method == "thread/start":
        assert params["sandbox"] == "read-only"
        assert params["approvalPolicy"] == "never"
        assert any(tool["name"] == "write_file" for tool in params["dynamicTools"])
        write({"jsonrpc": "2.0", "id": request_id,
               "result": {"thread": {"id": "thread-fixture", "modelProvider": "fixture"}}})
    elif method == "turn/start":
        write({"jsonrpc": "2.0", "id": request_id,
               "result": {"turn": {"id": "turn-fixture", "status": "inProgress"}}})
        write({"jsonrpc": "2.0", "id": "tool-call-fixture", "method": "item/tool/call",
               "params": {"threadId": "thread-fixture", "turnId": "turn-fixture", "callId": "call-fixture",
                          "tool": "write_file", "arguments": {"path": "codex.txt", "content": "via registry"}}})
        tool_response = json.loads(sys.stdin.readline())
        assert tool_response["id"] == "tool-call-fixture"
        assert tool_response["result"]["success"] is True
        write({"jsonrpc": "2.0", "method": "thread/tokenUsage/updated",
               "params": {"threadId": "thread-fixture", "turnId": "turn-fixture",
                          "tokenUsage": {"last": {"inputTokens": 13, "outputTokens": 7,
                              "cachedInputTokens": 0, "cacheWriteInputTokens": 0},
                              "total": {"inputTokens": 13, "outputTokens": 7,
                              "cachedInputTokens": 0, "cacheWriteInputTokens": 0}}}})
        write({"jsonrpc": "2.0", "method": "item/agentMessage/delta",
               "params": {"threadId": "thread-fixture", "turnId": "turn-fixture",
                          "itemId": "message-fixture", "delta": "已完成"}})
        write({"jsonrpc": "2.0", "method": "item/completed",
               "params": {"threadId": "thread-fixture", "turnId": "turn-fixture", "completedAtMs": 1,
                          "item": {"type": "agentMessage", "id": "message-fixture", "text": "已完成"}}})
        write({"jsonrpc": "2.0", "method": "turn/completed",
               "params": {"threadId": "thread-fixture",
                          "turn": {"id": "turn-fixture", "status": "completed",
                                   "items": [{"type": "agentMessage", "id": "message-fixture", "text": "已完成"}]}}})
    elif method == "turn/interrupt":
        write({"jsonrpc": "2.0", "id": request_id, "result": {}})
'''


FAKE_INTERRUPT_SERVER = r'''
import json
import sys
import time

mode = sys.argv[1]

def write(value):
    sys.stdout.write(json.dumps(value, separators=(",", ":")) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    message = json.loads(raw)
    method = message.get("method")
    params = message.get("params") or {}
    request_id = message.get("id")
    if method == "initialize":
        write({"id": request_id, "result": {}})
    elif method == "thread/resume":
        write({"id": request_id, "result": {"thread": {"id": "thread-interrupt"}}})
        if mode == "stale":
            old = {"inputTokens": 19, "outputTokens": 5, "cachedInputTokens": 1, "cacheWriteInputTokens": 0}
            write({"method": "thread/tokenUsage/updated", "params": {"threadId": "thread-interrupt", "turnId": "turn-old", "tokenUsage": {"last": old, "total": old}}})
    elif method == "thread/start":
        write({"id": request_id, "result": {"thread": {"id": "thread-interrupt"}}})
    elif method == "turn/start":
        if mode == "crash":
            write({"id": request_id, "result": {"turn": {"id": "turn-crash", "status": "inProgress"}}})
            break
        if mode == "stale":
            write({"id": request_id, "result": {"turn": {"id": "turn-new", "status": "inProgress"}}})
            old = {"inputTokens": 19, "outputTokens": 5, "cachedInputTokens": 1, "cacheWriteInputTokens": 0}
            write({"method": "thread/tokenUsage/updated", "params": {"threadId": "thread-interrupt", "turnId": "turn-old", "tokenUsage": {"last": old, "total": old}}})
            old = {"inputTokens": 29, "outputTokens": 9, "cachedInputTokens": 3, "cacheWriteInputTokens": 0}
            write({"method": "thread/tokenUsage/updated", "params": {"threadId": "thread-interrupt", "turnId": "turn-old", "tokenUsage": {"last": old, "total": old}}})
            write({"method": "item/completed", "params": {"threadId": "thread-interrupt", "turnId": "turn-old",
                   "item": {"type": "agentMessage", "id": "old-message", "text": "旧 turn 的响应"}}})
            write({"method": "turn/completed", "params": {"threadId": "thread-interrupt", "turn": {"id": "turn-old", "status": "completed",
                   "items": [{"type": "agentMessage", "id": "old-message", "text": "旧 turn 的响应"}]}}})
            time.sleep(0.1)
            write({"method": "item/completed", "params": {"threadId": "thread-interrupt", "turnId": "turn-new",
                   "item": {"type": "agentMessage", "id": "new-message", "text": "新 turn 的响应"}}})
            write({"method": "turn/completed", "params": {"threadId": "thread-interrupt", "turn": {"id": "turn-new", "status": "completed",
                   "items": [{"type": "agentMessage", "id": "new-message", "text": "新 turn 的响应"}]}}})
            continue
        write({"id": request_id, "result": {"turn": {"id": "turn-interrupt", "status": "inProgress"}}})
        usage = {"inputTokens": 31, "outputTokens": 7, "cachedInputTokens": 2, "cacheWriteInputTokens": 0}
        write({"method": "thread/tokenUsage/updated", "params": {"threadId": "thread-interrupt", "turnId": "turn-interrupt", "tokenUsage": {"last": usage, "total": usage}}})
        write({"id": "tool-call-1", "method": "item/tool/call", "params": {"threadId": "thread-interrupt", "turnId": "turn-interrupt", "callId": "call-1", "tool": "write_file", "arguments": {"path": "first.txt", "content": "first"}}})
    elif request_id == "tool-call-1":
        expected = mode == "stop"
        assert message.get("result", {}).get("success") is expected
        write({"id": "tool-call-2", "method": "item/tool/call", "params": {"threadId": "thread-interrupt", "turnId": "turn-interrupt", "callId": "call-2", "tool": "write_file", "arguments": {"path": "second.txt", "content": "second"}}})
    elif request_id == "tool-call-2":
        assert message.get("result", {}).get("success") is False
    elif method == "turn/interrupt":
        write({"id": request_id, "result": {}})
        write({"method": "turn/completed", "params": {"threadId": "thread-interrupt", "turn": {"id": "turn-interrupt", "status": "interrupted", "items": []}}})
        break
'''


@pytest.fixture
def fake_codex_server():
    return sys.executable, "-u", "-c", FAKE_CODEX_SERVER


@pytest.fixture
def fake_interrupt_server():
    return sys.executable, "-u", "-c", FAKE_INTERRUPT_SERVER


def test_codex_runtime_is_limited_to_single_agent_mode():
    assert RunInput(prompt="制作游戏", mode="agent").runtime == "native"
    assert RunInput(prompt="制作游戏", mode="agent", runtime="codex").runtime == "codex"
    with pytest.raises(ValueError, match="仅支持单智能体模式"):
        RunInput(prompt="制作游戏", mode="team", runtime="codex")


def test_codex_runtime_rejects_unenforceable_run_token_limit(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 预算", "web", "2d")
    service.settings.update({"agent": {"max_run_tokens": 1000}})

    with pytest.raises(ValueError, match="Token 总上限"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="codex")


def test_codex_dynamic_tools_use_registry_and_save_native_thread(services, fake_codex_server):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 工具桥", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id="run_codex_fixture", task_id="task", role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    thread_ids = []
    runner = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8,
                        command=fake_codex_server, on_thread=thread_ids.append)

    result = asyncio.run(runner.run("写一个文件"))

    assert result.status == "completed"
    assert result.text == "已完成"
    assert result.usage == {"prompt_tokens": 13, "completion_tokens": 7}
    assert thread_ids == ["thread-fixture"]
    assert (service.storage.game_dir(project["id"]) / "codex.txt").read_text("utf-8") == "via registry"
    journal = SessionJournal.existing(next(rollout_dir(service.storage, project["id"], "run_codex_fixture").glob("*.jsonl")))
    assert journal.finished()["result"]["text"] == "已完成"
    assert any(event["type"] == "tool.completed" and event["data"]["call"]["name"] == "write_file"
               for event in journal.events)
    event_types = [event["type"] for event in service.bus.history("run_codex_fixture")]
    assert "agent.message" in event_types and "tool.started" in event_types and "tool.completed" in event_types


def test_codex_runtime_fails_promptly_when_app_server_exits_mid_turn(services, fake_interrupt_server):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 服务进程退出", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    runner = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8,
                        command=(*fake_interrupt_server, "crash"))

    with pytest.raises(CodexAppServerError, match="closed stdout"):
        asyncio.run(asyncio.wait_for(runner.run("继续当前任务"), timeout=2))


def test_codex_pause_interrupts_turn_rejects_followup_tools_and_records_usage(services, fake_interrupt_server, monkeypatch):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 审批暂停", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id="run_codex_pause", task_id="task", role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    tool_calls = []

    async def pause_tool(ctx, name, arguments, allowed):
        tool_calls.append(name)
        raise RunPaused("需要先完成用户审批。", "user_pause")

    monkeypatch.setattr(registry, "call", pause_tool)
    usage_reports = []
    context.report_usage = lambda usage, calls: usage_reports.append((dict(usage), list(calls)))
    runner = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8,
                        command=(*fake_interrupt_server, "pause"))

    with pytest.raises(RunPaused, match="用户审批"):
        asyncio.run(runner.run("写文件"))

    assert tool_calls == ["write_file"]
    assert usage_reports[-1][0] == {"prompt_tokens": 31, "completion_tokens": 7}
    assert usage_reports[-1][1][-1]["status"] == "failed"
    journal = SessionJournal.existing(next(rollout_dir(service.storage, project["id"], "run_codex_pause").glob("*.jsonl")))
    assert any(event["type"] == "model.usage" for event in journal.events)
    assert any(event["type"] == "model.call" and event["data"]["status"] == "failed" for event in journal.events)


def test_codex_stop_tool_ends_turn_and_missing_stop_tool_is_incomplete(services, fake_interrupt_server, fake_codex_server):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 提交阶段", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id="run_codex_stop", task_id="task", role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    stopped = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8,
                         stop_tools=frozenset({"write_file"}), command=(*fake_interrupt_server, "stop"))

    result = asyncio.run(stopped.run("写文件并提交"))

    assert result.status == "completed"
    assert result.termination_reason == "stop_tool"
    assert result.model_calls[-1]["status"] == "completed"
    assert (service.storage.game_dir(project["id"]) / "first.txt").is_file()
    assert not (service.storage.game_dir(project["id"]) / "second.txt").exists()

    missing_project = service.storage.create_project("Codex 缺少提交", "web", "2d")
    missing_context = ToolContext(service, missing_project["id"], run_id="run_codex_missing_stop", task_id="task", role=role.id)
    missing_context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                                 production_route="engine", generation_options={"image": False, "model3d": False},
                                 character_stage={"stage": "prototype"})
    missing = CodexAgent(registry, missing_context, role, system="fixture instructions", max_steps=8,
                         stop_tools=frozenset({"submit_character_stage"}), command=fake_codex_server)

    incomplete = asyncio.run(missing.run("提交结构化结果"))

    assert incomplete.status == "incomplete"
    assert incomplete.termination_reason == "missing_stop_tool"
    assert "submit_character_stage" in incomplete.text


def test_codex_usage_notifications_stay_attached_to_their_turn(services, fake_interrupt_server):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 旧用量通知", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], role=role.id)
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    runner = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8,
                        thread_id="thread-interrupt", command=(*fake_interrupt_server, "stale"))

    result = asyncio.run(runner.run("继续当前任务"))

    assert result.status == "completed"
    assert result.text == "新 turn 的响应"
    assert result.usage == {"prompt_tokens": 29, "completion_tokens": 9}
    old_turn = next(call for call in result.model_calls if call["request_id"] == "codex-turn:turn-old")
    new_turn = next(call for call in result.model_calls if call["request_id"] == "codex-turn:turn-new")
    assert old_turn["prompt_tokens"] == 29 and old_turn["completion_tokens"] == 9
    assert new_turn["prompt_tokens"] is None and new_turn["completion_tokens"] is None


def test_codex_recovery_prefers_usage_snapshot_after_turn_record(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Codex 用量恢复", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id="run_codex_usage_recovery", role=role.id)
    identity = {"project_id": project["id"], "run_id": context.run_id, "session_id": "task", "role": role.id}
    journal = SessionJournal(rollout_dir(service.storage, project["id"], context.run_id), identity)
    journal.append("model.call", {"request_id": "codex-turn:turn-late", "model": "Codex CLI", "status": "completed",
                                   "prompt_tokens": 11, "completion_tokens": 3})
    journal.append("model.usage", {"turn_id": "turn-late", "usage": {"inputTokens": 23, "outputTokens": 8}})
    runner = CodexAgent(registry, context, role, system="fixture instructions", max_steps=8, command=(sys.executable,))
    runner.journal = journal

    runner._restore_journal_state()

    assert runner.result.usage == {"prompt_tokens": 23, "completion_tokens": 8}
    assert len(runner.result.model_calls) == 1
    assert runner.result.model_calls[0]["status"] == "completed"
