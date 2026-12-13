import asyncio
import json
import sys
from pathlib import Path

import pytest

from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.jiuwenswarm_acp import JiuwenSwarmAcpAgent, JiuwenSwarmAcpError, _acp_command
from ruojing.runtime.tools import ToolContext, registry
from ruojing.runtime.task_worker import TaskSpec, TaskWorker
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


FAKE_ACP_SERVER = r'''
import json
import os
import sys

def write(value):
    sys.stdout.buffer.write((json.dumps(value, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()

for raw in sys.stdin.buffer:
    message = json.loads(raw.decode("utf-8"))
    method = message.get("method")
    params = message.get("params") or {}
    request_id = message.get("id")
    if method == "initialize":
        assert params["protocolVersion"] == 1
        assert params["clientInfo"]["name"] == "ruojing"
        assert params["clientCapabilities"] == {}
        write({"jsonrpc": "2.0", "id": request_id, "result": {"protocolVersion": 1}})
    elif method == "session/new":
        assert params["cwd"] == os.getcwd()
        assert params["mcpServers"] == []
        assert "project_dir" not in params and "work_mode" not in params
        write({"jsonrpc": "2.0", "id": request_id, "result": {"sessionId": "acp-fixture"}})
    elif method == "session/prompt":
        assert params["sessionId"] == "acp-fixture"
        text = params["prompt"][0]["text"]
        assert "若境系统说明" in text and "制作一个可玩的原型" in text
        assert "工程师上次完成了目录扫描" in text
        assert os.getcwd() in text
        write({"jsonrpc": "2.0", "id": "permission-request", "method": "session/request_permission",
               "params": {"options": [{"optionId": "deny", "kind": "reject_once"}]}})
        permission = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
        assert permission["id"] == "permission-request"
        assert permission["result"]["outcome"]["optionId"] == "deny"
        write({"jsonrpc": "2.0", "id": "unsupported-request", "method": "fs/read_text_file",
               "params": {"sessionId": "acp-fixture", "path": "main.js"}})
        unsupported = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
        assert unsupported["id"] == "unsupported-request"
        assert unsupported["error"]["code"] == -32601
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "acp-fixture",
              "update": {"sessionUpdate": "tool_call", "toolCallId": "tool-1", "toolCall": {"name": "read_file"},
                         "title": "读取工程", "rawInput": {"path": "main.js"}}}})
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "acp-fixture",
              "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "已完成"}}}})
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "acp-fixture",
              "update": {"sessionUpdate": "tool_call_update", "toolCallId": "tool-1", "status": "completed",
                         "result": "源码已读取"}}})
        write({"jsonrpc": "2.0", "id": request_id, "result": {"stopReason": "end_turn"}})
    elif method == "session/cancel":
        write({"jsonrpc": "2.0", "id": request_id, "result": None})
'''


WAITING_ACP_SERVER = r'''
import json
from pathlib import Path
import sys

marker = Path(sys.argv[1])
def write(value):
    sys.stdout.write(json.dumps(value) + "\n")
    sys.stdout.flush()

for raw in sys.stdin:
    message = json.loads(raw)
    method = message.get("method")
    if method == "initialize":
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"sessionId": "cancel-fixture"}})
    elif method == "session/prompt":
        marker.write_text("prompt", "utf-8")
    elif method == "session/cancel":
        marker.write_text("cancel", "utf-8")
        write({"jsonrpc": "2.0", "id": message["id"], "result": None})
'''


OVER_BUDGET_ACP_SERVER = r'''
import json
import sys

def write(value):
    sys.stdout.buffer.write((json.dumps(value) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()

for raw in sys.stdin.buffer:
    message = json.loads(raw.decode("utf-8"))
    method = message.get("method")
    if method == "initialize":
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"protocolVersion": 1}})
    elif method == "session/new":
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"sessionId": "limit-fixture"}})
    elif method == "session/prompt":
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "limit-fixture",
              "update": {"sessionUpdate": "tool_call", "toolCallId": "tool-1", "title": "第一步"}}})
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "limit-fixture",
              "update": {"sessionUpdate": "tool_call", "toolCallId": "tool-2", "title": "超额调用"}}})
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "limit-fixture",
              "update": {"sessionUpdate": "tool_call_update", "toolCallId": "tool-2", "status": "completed"}}})
        cancel = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
        assert cancel["method"] == "session/cancel"
        write({"jsonrpc": "2.0", "id": cancel["id"], "result": None})
        write({"jsonrpc": "2.0", "id": message["id"], "result": {"stopReason": "cancelled"}})
'''


def _runtime_context(service, *, max_task_seconds=30):
    project = service.storage.create_project("Jiuwen ACP", "web", "2d")
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id="run_jiuwen_fixture", task_id="task", role=role.id)
    context.state.update(single_agent=True, runtime_settings={**service.settings.section("agent"),
                         "max_task_seconds": max_task_seconds},
                         production_route="engine", generation_options={"image": False, "model3d": False})
    return project, role, context


def test_jiuwenswarm_runtime_validation_and_budget_limit(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Jiuwen 校验", "web", "2d")

    assert RunInput(prompt="制作游戏", mode="agent", runtime="jiuwenswarm").runtime == "jiuwenswarm"
    with pytest.raises(ValueError, match="仅支持单智能体模式"):
        RunInput(prompt="制作游戏", mode="team", runtime="jiuwenswarm")
    with pytest.raises(ValueError, match="仅支持单智能体模式"):
        Team(service).start(project["id"], "制作游戏", mode="team", runtime="jiuwenswarm")
    with pytest.raises(ValueError, match="Gateway 管理"):
        RunInput(prompt="制作游戏", mode="agent", runtime="jiuwenswarm", permission_mode="ask")
    with pytest.raises(ValueError, match="Gateway 管理"):
        RunInput(prompt="制作游戏", mode="agent", runtime="jiuwenswarm", permission_mode="full",
                 full_access_confirmed=True)
    with pytest.raises(ValueError, match="Gateway 管理"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="jiuwenswarm",
                            permission_mode="ask")
    with pytest.raises(ValueError, match="未提供可核算的 Token 用量"):
        Team(service).start(project["id"], "制作游戏", mode="agent", runtime="jiuwenswarm",
                            max_run_tokens=1000)


def test_task_worker_runs_jiuwenswarm_acp_and_drains_final_updates(services, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    service = services(lambda *_: None)
    project, role, context = _runtime_context(service)
    fake_command = (sys.executable, "-u", "-c", FAKE_ACP_SERVER)
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: fake_command)
    context.state["runtime_settings"]["jiuwenswarm_gateway_url"] = "ws://127.0.0.1:19001/acp"
    context.project["directory"]

    with service.bus.subscribe(project["id"]) as live_events:
        result = asyncio.run(TaskWorker(service.model, registry).execute(
            TaskSpec("task", role.id, "网页制作", "制作一个可玩的原型"), role, context,
            system="若境系统说明", prompt="制作一个可玩的原型", max_steps=4, runtime="jiuwenswarm",
            reopen={"round": 1, "limit": 2, "previous_result": "工程师上次完成了目录扫描",
                    "artifacts": ["index.html"], "changes": [{"path": "index.html"}]},
        ))
        observed = []
        while not live_events.empty():
            observed.append(live_events.get_nowait())

    assert result.status == "completed"
    assert result.result == "已完成"
    assert result.steps == 1
    assert result.usage == {"prompt_tokens": 0, "completion_tokens": 0}
    event_types = [event["type"] for event in observed]
    assert "agent.delta" in event_types
    assert "agent.message" in event_types
    [started] = [event["data"] for event in observed if event["type"] == "tool.started"]
    [completed] = [event["data"] for event in observed if event["type"] == "tool.completed"]
    assert started == {"call_id": "tool-1", "tool": "read_file", "arguments": '{"path": "main.js"}'}
    assert completed == {"call_id": "tool-1", "tool": "read_file", "ok": True, "output": "源码已读取"}


@pytest.mark.parametrize("status", ["failed", "cancelled"])
def test_acp_nested_arguments_progress_and_terminal_content(services, monkeypatch, status):
    service = services(lambda *_: None)
    project, _, context = _runtime_context(service)
    monkeypatch.setattr(service, "redact", lambda text: text.replace("fixture-secret", "***"))
    runner = JiuwenSwarmAcpAgent(context, system="", max_steps=2)
    def update(**data):
        runner._notification("session/update", {"update": data})
    with service.bus.subscribe(project["id"]) as events:
        update(sessionUpdate="tool_call", toolCall={"id": "c", "name": "read_file", "arguments": "fixture-secret" + "x" * 2000})
        update(sessionUpdate="tool_call_update", toolCallId="c", status="in_progress", title="读取工程")
        for _ in range(2):
            update(sessionUpdate="tool_call_update", toolCallId="c", status=status,
                   content=[{"type": "content", "content": {"type": "text", "text": "fixture-secret" + "y" * 12000}}])
        started, progress, finished = (events.get_nowait() for _ in range(3))
        assert events.empty()
    assert len(started["data"]["arguments"]) == 2000 and started["data"]["arguments"].startswith("***")
    assert progress["data"]["call_id"] == "c"
    assert finished["type"] == "tool.completed" and not finished["data"]["ok"]
    assert finished["data"]["tool"] == "read_file"
    assert len(finished["data"]["output"]) == 12000 and finished["data"]["output"].startswith("***")


def test_jiuwenswarm_cancellation_sends_session_cancel_and_closes_process(services, tmp_path, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    service = services(lambda *_: None)
    _, _, context = _runtime_context(service)
    marker = tmp_path / "acp-cancel.txt"
    command = (sys.executable, "-u", "-c", WAITING_ACP_SERVER, str(marker))
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: command)
    runner = JiuwenSwarmAcpAgent(context, system="instructions", max_steps=4)

    async def cancel_run():
        task = asyncio.create_task(runner.run("task"))
        for _ in range(300):
            if marker.exists():
                break
            await asyncio.sleep(0.01)
        assert marker.read_text("utf-8") == "prompt"
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(cancel_run())

    assert marker.read_text("utf-8") == "cancel"
    assert runner.transport.returncode is not None


def test_jiuwenswarm_timeout_cancels_gateway_before_process_exit(services, tmp_path, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    service = services(lambda *_: None)
    _, _, context = _runtime_context(service, max_task_seconds=1)
    marker = tmp_path / "acp-timeout.txt"
    command = (sys.executable, "-u", "-c", WAITING_ACP_SERVER, str(marker))
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: command)
    runner = JiuwenSwarmAcpAgent(context, system="instructions", max_steps=4)

    with pytest.raises(JiuwenSwarmAcpError, match="超过单任务运行时长预算"):
        asyncio.run(runner.run("task"))

    assert marker.read_text("utf-8") == "cancel"
    assert runner.transport.returncode is not None


def test_jiuwenswarm_step_limit_does_not_count_the_over_budget_call(services, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    service = services(lambda *_: None)
    _, _, context = _runtime_context(service)
    command = (sys.executable, "-u", "-c", OVER_BUDGET_ACP_SERVER)
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: command)
    runner = JiuwenSwarmAcpAgent(context, system="instructions", max_steps=1)

    result = asyncio.run(runner.run("task"))

    assert result.status == "incomplete"
    assert result.termination_reason == "max_steps"
    assert result.steps == 1
    assert not any(event["data"].get("call_id") == "tool-2" for event in service.bus.history("run_jiuwen_fixture"))


def test_jiuwenswarm_command_discovery_checks_both_console_names(monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    found = {"agent-gateway-acp": "C:/tools/agent-gateway-acp.exe"}
    monkeypatch.setattr(jiuwenswarm_acp.shutil, "which", lambda name: found.get(name))

    command = _acp_command(None, "", "ws://127.0.0.1:19001/acp")

    assert command == ("C:/tools/agent-gateway-acp.exe", "--gateway-url", "ws://127.0.0.1:19001/acp")


def test_jiuwenswarm_process_start_failure_is_reported_as_task_failure(services, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    service = services(lambda *_: None)
    _, role, context = _runtime_context(service)
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: ("missing-jiuwenswarm-acp",))

    result = asyncio.run(TaskWorker(service.model, registry).execute(
        TaskSpec("task", role.id, "网页制作", "制作一个可玩的原型"), role, context,
        system="若境系统说明", prompt="制作一个可玩的原型", max_steps=4, runtime="jiuwenswarm",
    ))

    assert result.status == "failed"
    assert "JiuwenSwarm ACP 运行失败" in result.error


def test_acp_session_load_config_options_and_permission_bridge(services, monkeypatch):
    from ruojing.runtime import jiuwenswarm_acp

    resume_server = r'''
import json, sys
def write(v):
    sys.stdout.buffer.write((json.dumps(v, ensure_ascii=False) + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()
seen_configs = {}
for raw in sys.stdin.buffer:
    msg = json.loads(raw.decode("utf-8"))
    method, params, rid = msg.get("method"), msg.get("params") or {}, msg.get("id")
    if method == "initialize":
        write({"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": 1, "agentCapabilities": {"loadSession": True}}})
    elif method == "session/load":
        assert params["sessionId"] == "prev-sess-42"
        write({"jsonrpc": "2.0", "id": rid, "result": {"sessionId": "prev-sess-42"}})
    elif method == "session/set_config_option":
        seen_configs[params["configId"]] = params["value"]
        write({"jsonrpc": "2.0", "id": rid, "result": {"ok": True}})
    elif method == "session/prompt":
        assert seen_configs == {"model": "grok-code", "reasoning_effort": "high"}
        write({"jsonrpc": "2.0", "id": "perm-1", "method": "session/request_permission",
               "params": {"options": [{"optionId": "allow-1", "kind": "allow_once"}, {"optionId": "deny-1", "kind": "reject_once"}]}})
        perm = json.loads(sys.stdin.buffer.readline().decode("utf-8"))
        assert perm["result"]["outcome"]["optionId"] == "allow-1"
        write({"jsonrpc": "2.0", "method": "session/update", "params": {"sessionId": "prev-sess-42",
              "update": {"sessionUpdate": "agent_message_chunk", "content": {"type": "text", "text": "已恢复并放行"}}}})
        write({"jsonrpc": "2.0", "id": rid, "result": {"stopReason": "end_turn"}})
'''
    service = services(lambda *_: None)
    _, _, context = _runtime_context(service)
    context.state["acp_config_options"] = {"model": "grok-code", "reasoning_effort": "high"}
    context.state["acp_permission_handler"] = lambda params: "allow_once"
    monkeypatch.setattr(jiuwenswarm_acp, "_acp_command", lambda *_: (sys.executable, "-u", "-c", resume_server))
    runner = JiuwenSwarmAcpAgent(context, system="sys", max_steps=3, reopen={"previous_session_id": "prev-sess-42"})
    result = asyncio.run(runner.run("继续"))
    assert result.status == "completed" and result.text == "已恢复并放行"
    assert result.diagnostics["session_id"] == "prev-sess-42"
    assert result.diagnostics["session_resumed"] is True
    assert result.diagnostics["config_options"] == {"model": "grok-code", "reasoning_effort": "high"}
