"""The Harness game-tool bridge, driven by the official MCP Streamable HTTP client."""
import asyncio
import sys
import types
from types import SimpleNamespace

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from ruojing.runtime.adapters import AgentResult
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.deepseek_harness import DeepSeekHarnessAgent
from ruojing.runtime.harness_bridge import GAME_TOOLS, TOKEN_ENV, GameToolBridge, patch_yaml
from ruojing.runtime.tools import ToolContext, registry


def _context(service, project, *, run_id="run_bridge"):
    role = creator_role(service.roles, "web")
    context = ToolContext(service, project["id"], run_id=run_id, task_id="task", session_id="task:task",
                          role=role.id, permission_mode="auto")
    context.state.update(single_agent=True, runtime_settings=service.settings.section("agent"),
                         production_route="engine", generation_options={"image": False, "model3d": False})
    return role, context


async def _client(bridge, token):
    http = httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=30)
    return http, streamable_http_client(bridge.url, http_client=http)


async def _with_session(bridge, token, body):
    http, transport = await _client(bridge, token)
    async with http, transport as (read, write, _), ClientSession(read, write) as session:
        await session.initialize()
        return await body(session)


def _bridge(service, project, *, max_steps=4, native_calls=lambda: 0):
    role, context = _context(service, project)
    import time
    bridge = GameToolBridge(registry, context, role, max_steps=max_steps, result=AgentResult(text=""),
                            started=time.monotonic(), native_calls=native_calls)
    return bridge, context


def test_bridge_lists_only_game_tools_and_rejects_wrong_token(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Bridge list", "web", "2d")
    bridge, _ = _bridge(service, project)

    async def scenario():
        await bridge.start()
        try:
            listed = await _with_session(bridge, bridge.token, lambda s: s.list_tools())
            async with httpx.AsyncClient() as http:
                missing = await http.post(bridge.url, json={})
                wrong = await http.post(bridge.url, json={}, headers={"Authorization": "Bearer nope"})
            return [tool.name for tool in listed.tools], missing.status_code, wrong.status_code
        finally:
            await bridge.close()

    names, missing, wrong = asyncio.run(scenario())

    assert names and set(names) <= GAME_TOOLS
    assert "read_project" in names
    assert not {"write_file", "edit_file", "read_file", "host_run_command", "delegate_task"} & set(names)
    assert (missing, wrong) == (401, 401)
    assert bridge._server is None


def test_bridge_runs_registry_tool_and_records_receipt(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Bridge call", "web", "2d")
    bridge, context = _bridge(service, project)

    async def scenario():
        await bridge.start()
        try:
            return await _with_session(bridge, bridge.token, lambda s: s.call_tool("read_project", {}))
        finally:
            await bridge.close()

    result = asyncio.run(scenario())

    assert result.isError is False and result.content[0].text
    assert bridge.calls == 1
    events = [event["type"] for event in service.bus.history(context.run_id)]
    assert events.count("tool.started") == 1 and events.count("tool.completed") == 1


def test_bridge_refuses_unlisted_tool_and_stops_before_running_past_limit(services):
    service = services(lambda *_: None)
    project = service.storage.create_project("Bridge limit", "web", "2d")
    native = {"count": 1}
    bridge, _ = _bridge(service, project, max_steps=2, native_calls=lambda: native["count"])
    interrupts = []
    bridge.on_interrupt = lambda: interrupts.append(True)

    async def scenario():
        await bridge.start()
        try:
            async def body(session):
                refused = await session.call_tool("write_file", {"path": "x.txt", "content": "x"})
                first = await session.call_tool("read_project", {})
                second = await session.call_tool("read_project", {})
                await asyncio.sleep(0)
                return refused, first, second
            return await _with_session(bridge, bridge.token, body)
        finally:
            await bridge.close()

    refused, first, second = asyncio.run(scenario())

    assert refused.isError and "没有向本会话开放" in refused.content[0].text
    assert first.isError is False
    # One Harness-native call plus one bridged call fills the budget of 2.
    assert second.isError and "步数上限" in second.content[0].text
    assert bridge.calls == 1 and bridge.stop_code == "STEP_LIMIT"
    assert interrupts


def test_patch_keeps_token_out_of_file():
    text = patch_yaml("http://127.0.0.1:5555/mcp", 600000)
    assert "process.env." + TOKEN_ENV in text
    assert "@deepseek-ai/dsh-mcp-client" in text and "toolCallTimeoutMs: 600000" in text


def test_harness_run_passes_patch_and_token_then_cleans_up(services, monkeypatch):
    service = services(lambda *_: None)
    project = service.storage.create_project("Bridge harness", "web", "2d")
    role, context = _context(service, project, run_id="run_bridge_harness")
    seen = {}
    package = types.ModuleType("deepseek_harness")

    class Config:
        def __init__(self, **kwargs):
            self.__dict__.update(kwargs)

    class Harness:
        def __init__(self, config):
            seen["config"] = config
            patch = config.patches[0]
            seen["patch_text"] = open(patch, encoding="utf-8").read()
            seen["patch_path"] = patch

        def start_session(self):
            return SimpleNamespace(id="root", run=self._run)

        def _run(self, prompt, *, on_notification):
            seen["prompt"] = prompt
            on_notification(SimpleNamespace(method="session.event", payload={"sessionId": "root", "event": {
                "seq": 1, "type": "tool/call", "data": {"callId": "c1", "name": "mcp__ruojing__play_game"}}}))
            on_notification(SimpleNamespace(method="session.event", payload={"sessionId": "root", "event": {
                "seq": 2, "type": "tool/call", "data": {"callId": "c2", "name": "write"}}}))
            return SimpleNamespace(session_id="root", final_response="完成", finish_reason="completed", events=[])

        def close(self):
            pass

    package.DeepSeekHarness, package.DeepSeekHarnessConfig = Harness, Config
    monkeypatch.setitem(sys.modules, "deepseek_harness", package)
    agent = DeepSeekHarnessAgent(context, system="", max_steps=8, tools=registry, role=role)

    result = asyncio.run(agent.run("制作"))

    config = seen["config"]
    assert config.env[TOKEN_ENV] and config.env[TOKEN_ENV] not in seen["patch_text"]
    assert "mcp__ruojing__" in seen["prompt"]
    assert result.status == "completed"
    # The bridged call is the bridge's to count; only the native write is counted from notifications.
    assert result.steps == 1 and "bridged_tools" in result.diagnostics
    assert not __import__("pathlib").Path(seen["patch_path"]).exists()
    started = [e["data"]["tool"] for e in service.bus.history("run_bridge_harness") if e["type"] == "tool.started"]
    assert started == ["write"]


@pytest.mark.parametrize("tools", [None])
def test_harness_without_registry_stays_unbridged(services, monkeypatch, tools):
    service = services(lambda *_: None)
    project = service.storage.create_project("Bridge off", "web", "2d")
    role, context = _context(service, project)
    agent = DeepSeekHarnessAgent(context, system="", max_steps=2, tools=tools, role=role)
    assert asyncio.run(agent._start_bridge(0.0, 60)) is None
    assert "没有桥接到本会话" in agent._prompt_text("x")
