import asyncio

import pytest
from conftest import call, reply, tool_results

from ruojing import mcp_client
from ruojing.capabilities import MCPInput
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure, registry
from ruojing.tools import builtin


def _ctx(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("MCP 信任", "web", "2d")
    return ToolContext(svc, project["id"], role="web_engineer")


def _server(trusted: bool) -> dict:
    return {"id": "s1", "name": "S", "description": "", "enabled": True, "trusted": trusted,
            "roles": [], "transport": "http", "url": "https://example.com/mcp",
            "command": "", "args": [], "env": {}, "headers": {}}


def _stub_exchange(monkeypatch, calls: list):
    async def exchange(server, method, params=None):
        calls.append((method, params))
        return {"content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)


def test_mcp_input_defaults_to_untrusted():
    item = MCPInput(name="示例", description="示例服务", transport="http", url="https://example.com/mcp")
    assert item.trusted is False


def test_untrusted_destructive_tool_pauses_for_recovery(monkeypatch, services):
    ctx = _ctx(services)
    ctx.state["mcp_annotations"] = {"s1": {"delete": {"readOnlyHint": False}}}
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])

    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))
    assert "尚未执行" in str(error.value)
    assert error.value.approval_target


def test_trusted_server_calls_destructive_tool(monkeypatch, services):
    ctx = _ctx(services)
    calls = []
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(True)])
    _stub_exchange(monkeypatch, calls)

    result = asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))
    assert result["content"][0]["text"] == "ok"
    assert calls[0][0] == "tools/call"


def test_self_reported_read_only_hint_cannot_grant_permission(monkeypatch, services):
    ctx = _ctx(services)
    ctx.state["mcp_annotations"] = {"s1": {"search": {"readOnlyHint": True}}}
    calls = []
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])
    _stub_exchange(monkeypatch, calls)

    with pytest.raises(RecoveryRequired):
        asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="search")))
    assert calls == []


def test_canvas_allowlist_is_explicit_approval(monkeypatch, services):
    ctx = _ctx(services)
    ctx.state["mcp_allowlist"] = {"s1": ["delete"]}
    ctx.state["mcp_annotations"] = {"s1": {"delete": {"readOnlyHint": False}}}
    calls = []
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])
    _stub_exchange(monkeypatch, calls)

    asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))
    assert calls[0][0] == "tools/call"


def test_full_access_skips_prompt_without_changing_server_trust(monkeypatch, services):
    ctx = _ctx(services)
    ctx.permission_mode = "full"
    server = _server(False)
    calls = []
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [server])
    _stub_exchange(monkeypatch, calls)

    result = asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))
    assert result["content"][0]["text"] == "ok"
    assert calls[0][0] == "tools/call" and server["trusted"] is False


def test_full_access_still_enforces_canvas_tool_scope(monkeypatch, services):
    ctx = _ctx(services)
    ctx.permission_mode = "full"
    ctx.state["mcp_allowlist"] = {"s1": ["search"]}
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])

    with pytest.raises(ToolFailure, match="未获当前画布节点授权"):
        asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))


def test_unknown_tool_requires_listing_first(monkeypatch, services):
    ctx = _ctx(services)
    ctx.state["mcp_annotations"] = {"s1": {}}
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])

    with pytest.raises(ToolFailure) as error:
        asyncio.run(builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id="s1", name="delete")))
    assert "核对工具名称" in str(error.value)


def test_list_tools_caches_annotations(monkeypatch, services):
    ctx = _ctx(services)
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(False)])

    async def exchange(server, method, params=None):
        return {"tools": [{"name": "search", "annotations": {"readOnlyHint": True}}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)
    asyncio.run(builtin.mcp_list_tools(ctx, builtin.MCPListArgs(server_id="s1")))
    assert ctx.state["mcp_annotations"]["s1"]["search"]["readOnlyHint"] is True


def _approval_scenario(monkeypatch, services, *, repeat=False):
    def script(messages, tools):
        count = len(tool_results(messages))
        if count == 0:
            return reply("", call("mcp_list_tools", server_id="s1"))
        if count == 1 or (repeat and count == 2):
            return reply("", call("mcp_call_tool", server_id="s1", name="delete", arguments={"path": "demo"}))
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("MCP 单次确认", "web", "2d")
    server, calls = _server(False), []
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [server])

    async def exchange(config, method, params=None):
        if method == "tools/list":
            return {"tools": [{"name": "delete", "annotations": {"readOnlyHint": False}}]}
        calls.append(params)
        return {"content": [{"type": "text", "text": "done"}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)
    return svc, project, server, calls


def _decision(pending, decision):
    return {"session_id": pending["session_id"], "key": pending["key"], "decision": decision}


def test_allow_once_survives_restart_and_does_not_grant_the_next_call(monkeypatch, services):
    svc, project, server, calls = _approval_scenario(monkeypatch, services, repeat=True)

    async def scenario():
        team = Team(svc)
        run = team.start(project["id"], "执行操作", mode="expert", role="designer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and not calls
        first = run["pending_calls"][0]
        assert first["reason"] == "approval"
        restored = Team(svc)
        run = restored.resume(run["id"], [_decision(first, "retry")])
        await restored.active[run["id"]]
        assert len(calls) == 1
        assert run["status"] == "interrupted"
        second = run["pending_calls"][0]
        assert second["reason"] == "approval" and second["key"] != first["key"]
        run = restored.resume(run["id"], [_decision(second, "skip")])
        await restored.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert len(calls) == 1 and server["trusted"] is False
        assert any("用户拒绝" in text for request in svc.model.requests for text in tool_results(request["messages"]))

    asyncio.run(scenario())


def test_changed_connection_requires_a_new_decision(monkeypatch, services):
    svc, project, server, calls = _approval_scenario(monkeypatch, services)

    async def scenario():
        team = Team(svc)
        run = team.start(project["id"], "执行操作", mode="expert", role="designer")
        await team.active[run["id"]]
        first = run["pending_calls"][0]
        server["url"] = "https://changed.example/mcp"
        run = team.resume(run["id"], [_decision(first, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and not calls
        pending = run["pending_calls"][0]
        assert pending["reason"] == "approval"
        run = team.resume(run["id"], [_decision(pending, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert len(calls) == 1

    asyncio.run(scenario())


def test_mcp_transport_timeout_keeps_unknown_effects_pending(monkeypatch, services):
    ctx = _ctx(services)
    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: [_server(True)])

    async def exchange(server, method, params=None):
        raise mcp_client.MCPTimeout("transport timeout")

    monkeypatch.setattr(mcp_client, "exchange", exchange)
    ok, output = asyncio.run(registry.call(ctx, "mcp_call_tool", {"server_id": "s1", "name": "delete"},
                                          ["mcp_call_tool"]))
    assert not ok and output.timed_out and output.uncertain
    assert output.error_code == "TOOL_TIMEOUT"


def test_explicit_retry_after_an_approved_timeout_is_itself_a_one_call_decision(monkeypatch, services):
    svc, project, server, calls = _approval_scenario(monkeypatch, services)
    original = mcp_client.exchange
    attempts = []

    async def exchange(config, method, params=None):
        if method == "tools/call":
            attempts.append(params)
            if len(attempts) == 1:
                raise mcp_client.MCPTimeout("timeout after dispatch")
        return await original(config, method, params)

    monkeypatch.setattr(mcp_client, "exchange", exchange)

    async def scenario():
        team = Team(svc)
        run = team.start(project["id"], "执行操作", mode="expert", role="designer")
        await team.active[run["id"]]
        for expected_reason in ("approval", "uncertain"):
            assert run["status"] == "interrupted", run["error"]
            pending = run["pending_calls"][0]
            assert pending["reason"] == expected_reason
            run = team.resume(run["id"], [_decision(pending, "retry")])
            await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert len(attempts) == 2 and len(calls) == 1 and not server["trusted"]

    asyncio.run(scenario())
