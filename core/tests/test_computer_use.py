import asyncio
from unittest.mock import AsyncMock

import pytest

from conftest import call, reply
from ruojing import mcp_client
from ruojing.run_index import summary as run_summary
from ruojing.runtime.computer_use import blender_command_task, computer_use_request, matching_mcps
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput
from ruojing.workspaces import WorkspaceUpdate
from test_creation_sources import SyntheticBlender


@pytest.mark.parametrize(("text", "task"), [
    ("@Computer use Blender: create a 3D mixer", "create a 3D mixer"),
    ("  ＠computer USE [Blender]：制作调音台\n保留四个推子", "制作调音台\n保留四个推子"),
    ("＠Computer use【Blender】：制作调音台", "制作调音台"),
    ("@Computer use Blender: ", ""), ("@Computer use ", None),
    ("@Computer user", None), ("介绍 @Computer use 的用法", None),
])
def test_command_prefix(text, task):
    assert blender_command_task(text) == task


def test_computer_use_requests_choose_a_named_app_or_auto_route():
    assert computer_use_request("@Computer use 制作一个调音台") == {"app": "", "task": "制作一个调音台"}
    assert computer_use_request("@Computer use ") == {"app": "", "task": ""}
    assert computer_use_request("@Computer use [Adobe Photoshop] 打开海报.psd") == {
        "app": "Adobe Photoshop", "task": "打开海报.psd",
    }
    assert computer_use_request("@Computer use [Adobe Photoshop]：打开海报.psd") == {
        "app": "Adobe Photoshop", "task": "打开海报.psd",
    }
    assert computer_use_request("@Computer use Blender: 制作一个调音台") == {
        "app": "Blender", "task": "制作一个调音台",
    }
    assert computer_use_request("@Computer use 打开 https://example.com 查看文档") == {
        "app": "", "task": "打开 https://example.com 查看文档",
    }
    assert computer_use_request(r"@Computer use 读取 C:\temp\notes.txt") == {
        "app": "", "task": r"读取 C:\temp\notes.txt",
    }
    assert computer_use_request("说明 @Computer use 的语法") is None
    assert computer_use_request("@computer use -- 需求：导出海报") == {"app": "", "task": "需求：导出海报"}
    assert computer_use_request("@computer use[画板] 查看图层") == {"app": "画板", "task": "查看图层"}
    assert computer_use_request("@computer use C:/temp/a.txt") == {"app": "", "task": "C:/temp/a.txt"}


@pytest.mark.parametrize("target", ["[", "[]", "【 】", "[未闭合", "[错误\n名字]", "[" + "名" * 81 + "]"])
def test_unfinished_app_does_not_fall_back_to_auto(target):
    with pytest.raises(ValueError, match="应用名"):
        computer_use_request(f"@Computer use {target} 执行任务")


def test_matching_prefers_exact_id_or_name_over_partial_and_description():
    editor = dict(id="paint", name="画板", description="绘图")
    other = dict(id="other", name="Paint Pro", description="兼容画板")
    servers = [other, editor]
    assert matching_mcps(servers, "PAINT") == [editor]
    assert matching_mcps(servers, "画板") == [editor]
    assert matching_mcps(servers, "pro") == [other]
    assert matching_mcps(servers, "绘图") == [editor]
    assert matching_mcps(servers, "mcp:paint") == [editor]
    assert not matching_mcps(servers, "mcp:pain")


def test_explicit_connection_is_pinned_across_renames_and_disable(services):
    from ruojing.tools.builtin import available_mcps

    def script(messages, tools):
        names = [tool["function"]["name"] for tool in tools]
        assert "mcp_list_tools" in names and "blender_rt_start" not in names
        assert 'server_id="primary"' in messages[0]["content"]
        return reply("已查看应用状态。")

    svc = services(script)
    svc.library.toggle_blender_rt(True, 1)
    servers = [dict(id=identity, name="Blender", description="场景编辑") for identity in ("primary", "secondary")]
    svc.library.enabled_mcps = lambda: servers
    pid = svc.storage.create_project("指定连接", "web", "3d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use [mcp:primary] 查看场景"))
        servers[0]["name"] = "已改名"
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert completed["computer_use_app"] == "Blender"
        assert "不代表操作已完成" in completed["summary"]
        context = team._ctx(completed, "task", "agent")
        assert available_mcps(context) == [servers[0]]
        servers.pop(0)
        assert not available_mcps(context)

    asyncio.run(run())


def test_changed_connection_cannot_be_replaced_while_waiting(services):
    svc = services(lambda *_: pytest.fail("unexpected model request"))
    servers = [dict(id="first", name="画板", version=1)]
    svc.library.enabled_mcps = lambda: servers
    pid = svc.storage.create_project("排队操作", "web", "2d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use [画板] 查看图层"))
        servers[0]["version"] += 1
        servers.append(dict(id="second", name="画板", version=1))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "incomplete", completed["error"]
        assert completed["tasks"][0]["termination_reason"] == "computer_use_unavailable"

    asyncio.run(run())


@pytest.mark.parametrize("attempt_action", [True, False])
def test_computer_use_distinguishes_discovery_from_failed_action(services, monkeypatch, attempt_action):
    async def exchange(selected, method, params=None):
        if method == "tools/list":
            return {"tools": [{"name": "export", "inputSchema": {"type": "object"}}]}
        return {"isError": True, "content": [{"type": "text", "text": "没有打开文档"}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)

    def script(messages, tools):
        outputs = [message for message in messages if message["role"] == "tool"]
        if not outputs:
            return reply("", call("mcp_list_tools", server_id="editor"))
        if attempt_action and len(outputs) == 1:
            return reply("", call("mcp_call_tool", server_id="editor", name="export", arguments={}))
        return reply("已经导出。")

    svc = services(script)
    svc.library.enabled_mcps = lambda: [dict(id="editor", name="画板", description="绘图", enabled=True,
        trusted=True, roles=[], transport="http", url="https://example.com/mcp", headers={}, env={}, args=[], command="")]
    pid = svc.storage.create_project("工具回执", "web", "2d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use [画板] 导出图层"))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        task = completed["tasks"][0]
        assert task["diagnostics"]["computer_use"] == dict(discovery=1, succeeded=0, failed=int(attempt_action))
        if attempt_action:
            assert completed["status"] == "incomplete"
            assert task["termination_reason"] == "computer_use_failed"
        else:
            assert "仅查询了工具目录" in completed["summary"]
        assert "不代表操作已完成" in completed["summary"]

    asyncio.run(run())


def test_ambiguous_or_unavailable_connection_cannot_be_bypassed_by_full_access(services):
    svc = services(lambda *_: pytest.fail("unexpected model request"))
    svc.library.enabled_mcps = lambda: [dict(id=identity, name="画板") for identity in ("first", "second")]
    pid = svc.storage.create_project("选择连接", "web", "2d")["id"]
    team = Team(svc)
    for app, message in [("画板", "多个"), ("mcp:removed", "停用")]:
        for full in (False, True):
            with pytest.raises(ValueError, match=message):
                team.gateway.submit(pid, RunInput(prompt=f"@Computer use [{app}] 打开画板",
                    permission_mode="full" if full else "auto", full_access_confirmed=full))
    for runtime in ("deepseek_harness", "jiuwenswarm"):
        with pytest.raises(ValueError, match="运行时"):
            team.gateway.submit(pid, RunInput(prompt="@Computer use 查看工具", mode="agent", runtime=runtime))
    assert not svc.storage.list_runs(pid)


def test_first_home_command_is_not_a_game_delivery_or_scaffold(services, monkeypatch):
    def script(messages, tools):
        assert "应用操作助手" in messages[0]["content"]
        assert "play_game" not in messages[0]["content"]
        assert "host_run_command" not in messages[0]["content"]
        return reply("已检查图层。")

    svc = services(script)
    svc.library.enabled_mcps = lambda: [dict(id="editor", name="画板", description="绘图")]
    pid = svc.storage.create_project("首页应用任务", "web", "2d", creation_stage="deliver")["id"]
    monkeypatch.setattr(svc.storage.baselines, "list", lambda *_: pytest.fail("unexpected game replay"))

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use [画板] 检查游戏关卡的图层", mode="agent",
                                                 creation_stage="deliver", generation_options={"image": False, "model3d": False}))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert not {"agent_game_gate", "game_production", "remix_route", "acceptance", "project_baselines"} & completed.keys()
        assert not svc.storage.list_game_files(pid)

    asyncio.run(run())


def test_generic_computer_use_discovers_and_calls_mcp_apps_in_one_run(services, monkeypatch):
    server = {"id": "photoshop", "name": "Adobe Photoshop", "description": "编辑 Photoshop 文档",
              "enabled": True, "trusted": True, "roles": ["web_engineer"], "transport": "http",
              "url": "https://example.com/mcp", "command": "", "args": [], "env": {}, "headers": {}}
    calls = []

    async def exchange(selected, method, params=None):
        assert selected["id"] == server["id"]
        calls.append((method, params))
        if method == "tools/list":
            return {"tools": [{"name": "open_document", "inputSchema": {"type": "object"}}]}
        return {"content": [{"type": "text", "text": "opened"}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)

    def script(messages, tools):
        names = {item["function"]["name"] for item in tools}
        assert {"mcp_list_tools", "mcp_call_tool"} <= names
        assert "blender_rt_do" not in names
        outputs = [message for message in messages if message["role"] == "tool"]
        if not outputs:
            return reply("", call("mcp_list_tools", server_id=""))
        if len(outputs) == 1:
            return reply("", call("mcp_list_tools", server_id="photoshop"))
        if len(outputs) == 2:
            return reply("", call("mcp_call_tool", server_id="photoshop", name="open_document",
                                  arguments={"path": "poster.psd"}))
        return reply("已打开海报文件。")

    svc = services(script)
    svc.library.enabled_mcps = lambda: [server]
    pid = svc.storage.create_project("Photoshop", "web", "2d")["id"]
    workspace = svc.workspaces.get(pid)
    svc.workspaces.update(pid, WorkspaceUpdate(
        expected_version=workspace["version"], **{**workspace["policy"], "shared_mcps": False},
    ))

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(
            prompt="@Computer use [Adobe Photoshop] 打开 poster.psd",
            mode="expert", role="web_engineer", production_route="html",
        ))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert completed["mode"] == "agent"
        assert completed["computer_use"] == "computer"
        assert completed["computer_use_app"] == "Adobe Photoshop"
        assert completed["tasks"][0]["diagnostics"]["computer_use"] == dict(discovery=2, succeeded=1, failed=0)
        assert completed["summary"] == "已打开海报文件。"
        assert run_summary(completed)["computer_use_app"] == "Adobe Photoshop"
        assert completed["production_route"] == "auto"
        assert svc.workspaces.get(pid)["policy"]["shared_mcps"] is False
        assert calls == [
            ("tools/list", None),
            ("tools/call", {"name": "open_document", "arguments": {"path": "poster.psd"}}),
        ]

    asyncio.run(run())


def test_named_computer_use_scopes_mcp_and_blender_tools_to_the_requested_app(services):
    photoshop = {"id": "photoshop", "name": "Adobe Photoshop", "description": "编辑 Photoshop 文档",
                 "enabled": True, "trusted": True, "roles": [], "transport": "http",
                 "url": "https://example.com/mcp", "command": "", "args": [], "env": {}, "headers": {}}
    other = {"id": "slack", "name": "Slack", "description": "发送 Slack 消息",
             "enabled": True, "trusted": True, "roles": [], "transport": "http",
             "url": "https://example.com/slack", "command": "", "args": [], "env": {}, "headers": {}}
    seen_tools = set()

    def script(messages, tools):
        seen_tools.update(item["function"]["name"] for item in tools)
        return reply("已检查 Photoshop 工具")

    svc = services(script)
    svc.library.enabled_mcps = lambda: [photoshop, other]
    svc.library.toggle_blender_rt(True, 1)
    pid = svc.storage.create_project("scoped-computer", "web", "2d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use [Adobe Photoshop] 检查当前文档"))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert "blender_rt_do" not in seen_tools
        assert "mcp_list_tools" in seen_tools
        task = completed["tasks"][0]
        context = team._ctx(completed, task["id"], "agent")
        from ruojing.tools.builtin import available_mcps
        assert [item["id"] for item in available_mcps(context)] == ["photoshop"]

    asyncio.run(run())


def test_unnamed_computer_use_keeps_application_discovery_open(services):
    seen_tools = set()

    def script(messages, tools):
        seen_tools.update(item["function"]["name"] for item in tools)
        return reply("已根据任务选择可用应用工具")

    svc = services(script)
    svc.library.toggle_blender_rt(True, 1)
    pid = svc.storage.create_project("auto-computer", "web", "3d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use 检查当前可用的建模应用"))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert completed["computer_use"] == "computer"
        assert completed["computer_use_app"] == ""
        assert "blender_rt_start" in seen_tools
        assert "mcp_list_tools" not in seen_tools

    asyncio.run(run())


def test_command_requires_a_task_and_enabled_bridge(services):
    svc = services(lambda *_: pytest.fail("unexpected model request"))
    project = svc.storage.create_project("channel", "web", "3d")
    team = Team(svc)
    for prompt, message in [("@Computer use", "填写"), ("@Computer use 调音台", "启用")]:
        with pytest.raises(ValueError, match=message):
            team.gateway.submit(project["id"], RunInput(prompt=prompt))
    assert not svc.storage.list_runs(project["id"])
    assert not svc.library.blender_rt()["enabled"]


def test_command_connects_under_approval_models_and_exports_once(services, monkeypatch):
    def script(messages, tools):
        names = {item["function"]["name"] for item in tools}
        assert "blender_rt_do" in names and "build_parametric_model" not in names
        assert svc.blender_gui.start.await_count == 1
        outputs = [m for m in messages if m["role"] == "tool"]
        if not outputs:
            return reply("", call("blender_rt_do", code="make_mixer()"))
        if len(outputs) == 1:
            return reply("", call("blender_rt_export", name="mixer", selection_only=True))
        return reply("调音台已导出")

    svc = services(script)
    svc.library.toggle_blender_rt(True, 1)
    scene = SyntheticBlender()
    svc.scene_observer.client_factory = lambda: scene
    monkeypatch.setattr(svc.blender_gui, "start", AsyncMock(return_value={"launched": True}))
    pid = svc.storage.create_project("mixer", "web", "3d")["id"]
    svc.storage.update_project(pid, production_route="html", creation_mode="agent")

    async def run():
        team = Team(svc)
        body = RunInput(prompt="@Computer use Blender: 调音台", mode="agent", production_route="html", permission_mode="ask")
        record = team.gateway.submit(pid, body, request_id="mixer")
        rid = record["id"]
        assert (record["mode"], record["role"], record["prompt"]) == ("expert", "modeler", "调音台")
        for tool in ("blender_rt_start", "blender_rt_do", "blender_rt_export"):
            await team.active[rid]
            current = team.get(rid)
            assert current["status"] == "interrupted", current["error"]
            request, = current["pending_calls"]
            assert request["tool"] == tool and request["reason"] == "approval"
            if tool == "blender_rt_start":
                svc.blender_gui.start.assert_not_awaited()
            team.resume(rid, [dict(session_id=request["session_id"], key=request["key"], decision="retry")])
        await team.active[rid]
        current = team.get(rid)
        assert current["status"] == "completed", current["error"]
        asset, = svc.storage.list_assets(pid)
        assert asset["source"] == "blender_rt" and scene.version == 1
        assert current["tasks"][0]["blender_artifacts"] == [asset["id"]]
        assert svc.storage.get_project(pid)["production_route"] == "html"
        svc.library.toggle_blender_rt(False, 2)
        assert team.gateway.submit(pid, body, request_id="mixer")["id"] == rid
        svc.blender_gui.start.assert_awaited_once()

    asyncio.run(run())


def test_declining_launch_keeps_blender_closed(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("unexpected model request"))
    svc.library.toggle_blender_rt(True, 1)
    monkeypatch.setattr(svc.blender_gui, "start", AsyncMock())
    pid = svc.storage.create_project("declined", "web", "3d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use Blender: 调音台", permission_mode="ask"))
        rid = record["id"]
        await team.active[rid]
        request, = team.get(rid)["pending_calls"]
        team.resume(rid, [dict(session_id=request["session_id"], key=request["key"], decision="skip")])
        await team.active[rid]
        assert team.get(rid)["status"] == "incomplete"
        svc.blender_gui.start.assert_not_awaited()
    asyncio.run(run())


def test_computer_use_full_access_allows_any_app_without_mcp(services):
    seen_tools = set()

    def script(messages, tools):
        seen_tools.update(item["function"]["name"] for item in tools)
        return reply("已通过本机工具检查应用状态。")

    svc = services(script)
    pid = svc.storage.create_project("host-app", "web", "2d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(
            prompt="@Computer use [Figma] 导出当前设计稿",
            permission_mode="full", full_access_confirmed=True,
        ))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert completed["computer_use"] == "computer"
        assert completed["computer_use_app"] == "Figma"
        assert {"host_read_file", "host_write_file", "host_run_command"} <= seen_tools

    asyncio.run(run())


def test_blender_command_falls_back_to_blender_mcp_when_realtime_channel_disabled(services, monkeypatch):
    server = {"id": "mcp-blender", "name": "Blender MCP", "description": "Blender 建模服务",
              "enabled": True, "trusted": True, "roles": ["modeler"], "transport": "http",
              "url": "https://example.com/blender-mcp", "command": "", "args": [], "env": {}, "headers": {}}

    async def exchange(selected, method, params=None):
        if method == "tools/list":
            return {"tools": [{"name": "create_cube", "inputSchema": {"type": "object"}}]}
        return {"content": [{"type": "text", "text": "ok"}]}

    monkeypatch.setattr(mcp_client, "exchange", exchange)

    def script(messages, tools):
        names = {item["function"]["name"] for item in tools}
        assert {"mcp_list_tools", "mcp_call_tool"} <= names
        assert "blender_rt_do" not in names
        return reply("已通过 Blender MCP 完成。")

    svc = services(script)
    svc.library.enabled_mcps = lambda: [server]
    pid = svc.storage.create_project("blender-mcp", "web", "3d")["id"]

    async def run():
        team = Team(svc)
        record = team.gateway.submit(pid, RunInput(prompt="@Computer use Blender: 新建一个立方体"))
        await team.active[record["id"]]
        completed = team.get(record["id"])
        assert completed["status"] == "completed", completed["error"]
        assert completed["mode"] == "agent"
        assert completed["computer_use"] == "computer"
        assert completed["computer_use_app"] == "Blender"

    asyncio.run(run())
