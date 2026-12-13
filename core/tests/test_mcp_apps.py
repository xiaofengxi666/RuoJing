import asyncio
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from conftest import reply
from ruojing import mcp_apps as apps, mcp_client
from ruojing.capabilities import MCPInput
from ruojing.runtime.permissions import read_audit
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolFailure
from ruojing.tools import builtin
from ruojing.workspaces import WorkspaceUpdate


@pytest.fixture
def app_session(services, monkeypatch, request):
    svc = services(lambda messages, tools: reply("done"))
    deferred = getattr(request, "param", False)
    svc.settings.update({"agent": {"deferred_mcp_tools": deferred}})
    pid = svc.storage.create_project("MCP Apps", "web", "2d")["id"]
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=1, shared_mcps=True))
    server = svc.library.save("mcps", MCPInput(name="Viewport", description="Test service", transport="http",
        url="https://example.org/mcp", headers={"Authorization": "secret-test-connection"}, enabled=True, trusted=True, roles=["artist"]))
    sid = server["id"]
    uri = "ui://test/viewport"
    tools = [{"name": "view", "title": "Viewport", "_meta": {"ui": {"resourceUri": uri}}},
             {"name": "capture", "_meta": {"ui": {"visibility": ["app"]}}},
             {"name": "model_only", "_meta": {"ui": {"visibility": ["model"]}}}]
    calls = []
    resource = {"uri": uri, "mimeType": mcp_client.APP_MIME, "text": "<html>Viewport</html>"}

    async def exchange(config, method, params=None):
        assert config["id"] == sid
        if method == "tools/list":
            return {"tools": tools}
        if method == "resources/read":
            assert params == {"uri": uri}
            return {"contents": [resource]}
        assert method == "tools/call"
        calls.append(params)
        await asyncio.sleep(0)
        return {"content": [{"type": "text", "text": params["name"]}], "_meta": {"ui-data": 42}}

    monkeypatch.setattr(mcp_client, "exchange", exchange)
    team = Team(svc)

    async def seed():
        run = team.start(pid, "查看视口", mode="expert", role="artist")
        task = team._task("hero", "artist", "视口", "查看工程角色并提交截图")
        task["review_after"] = True
        task["tools"] = ["mcp:" + sid + "/view", "mcp:" + sid + "/capture"]
        run.update(phase="tasks", tasks=[task])
        team._save(run)
        await team.active[run["id"]]
        assert run["status"] == "interrupted"
        ctx = team._ctx(run, task["id"], "artist")
        ctx.state["mcp_allowlist"] = apps.canvas_allowlist(task["tools"])
        found = await builtin.mcp_list_tools(ctx, builtin.MCPListArgs(server_id=sid, query="view" if deferred else ""))
        assert [tool["name"] for tool in found["tools"]] == (["view"] if deferred else ["view", "model_only"])
        result = await builtin.mcp_call_tool(ctx, builtin.MCPCallArgs(server_id=sid, name="view"))
        assert "_meta" not in result
        return run, ctx

    run, ctx = asyncio.run(seed())
    summary, = apps.list_apps(svc.storage, run)
    route = (SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(team=team))), run["id"], summary["id"])
    return SimpleNamespace(route=route, run=run, ctx=ctx, server=server, calls=calls, team=team, resource=resource,
                           body=apps.AppCall(name="capture", arguments={"frame": 3}))


def test_discovery_restores_model_visibility_and_binds_html(app_session):
    s = app_session
    state = saved_state(s.ctx)
    s.ctx.state.pop("mcp_ui_catalogs")
    restore_state(s.ctx, state)
    with pytest.raises(ToolFailure, match="只允许从 MCP 工具界面"):
        asyncio.run(builtin.mcp_call_tool(s.ctx, builtin.MCPCallArgs(server_id=s.server["id"], name="capture")))
    assert [c["name"] for c in s.calls] == ["view"]
    resource = asyncio.run(apps.resource(*s.route))
    assert resource == {"html": "<html>Viewport</html>", "arguments": {},
                        "result": {"content": [{"type": "text", "text": "view"}], "_meta": {"ui-data": 42}}}
    s.resource["mimeType"] = "text/html"
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(apps.resource(*s.route))
    assert invalid.value.status_code == 422


@pytest.mark.parametrize("app_session", [False, True], indirect=True)
def test_confirmed_app_call_executes_once_and_rejections_are_audited(app_session):
    s = app_session

    async def run():
        denied = await apps.prepare(*s.route, s.body)
        response = await apps.decide(*s.route, denied["id"], apps.AppDecision(approve=False))
        assert response["result"]["isError"] and len(s.calls) == 1
        call = await apps.prepare(*s.route, s.body)
        assert call["arguments"] == {"frame": 3} and len(s.calls) == 1
        answers = await asyncio.gather(*[apps.decide(*s.route, call["id"], apps.AppDecision(approve=True))
                                         for _ in range(2)], return_exceptions=True)
        assert any(isinstance(r, HTTPException) and r.status_code == 409 for r in answers)
        assert any(isinstance(r, dict) and r["result"]["_meta"]["ui-data"] == 42 for r in answers)
        assert s.calls[1:] == [{"name": "capture", "arguments": {"frame": 3}}]
        records = read_audit(s.ctx.services.storage, s.run)["records"]
        assert {r["decision"] for r in records if r["actor"] == "user"} == {"deny", "allow"}
        pending, = s.run["pending_calls"]
        resumed = s.team.resume(s.run["id"], [dict(session_id=pending["session_id"], key=pending["key"], decision="retry")])
        await s.team.active[resumed["id"]]
        assert resumed["status"] == "completed", resumed["error"]

    asyncio.run(run())


@pytest.mark.parametrize("change,expected", [("connection", 409), ("workspace", 403), ("role", 403),
                                               ("node", 403), ("route", 403)])
def test_changed_scope_blocks_previously_prepared_request(app_session, change, expected):
    s = app_session
    call = asyncio.run(apps.prepare(*s.route, s.body))
    svc = s.ctx.services
    if change == "workspace":
        svc.workspaces.update(s.run["project_id"], WorkspaceUpdate(expected_version=2, shared_mcps=False))
    elif change == "route":
        s.run["production_route"] = "blender"
    elif change == "node":
        s.run["tasks"][0]["tools"] = ["mcp:" + s.server["id"] + "/view"]
    else:
        update = MCPInput(name=s.server["name"], description=s.server["description"], url=s.server["url"],
                          enabled=True, trusted=True, expected_version=s.server["version"], headers=s.server["headers"],
                          roles=["designer"] if change == "role" else ["artist"])
        if change == "connection":
            update.headers = {"Authorization": "replacement-test-secret"}
        svc.library.save("mcps", update, s.server["id"])
    with pytest.raises(HTTPException) as error:
        asyncio.run(apps.decide(*s.route, call["id"], apps.AppDecision(approve=True)))
    assert error.value.status_code == expected
    assert [c["name"] for c in s.calls] == ["view"]
