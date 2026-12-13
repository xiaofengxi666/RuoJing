import asyncio
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing import mcp_client
from ruojing.library import context_prompt
from ruojing.model_policy import estimate_tokens
from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import RecoveryRequired, saved_state
from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools import builtin


def definition(name, description):
    return dict(name=name, description=description, inputSchema={
        "type": "object", "properties": {"scene": {"type": "string", "description": "要读取的场景标识"}},
        "required": ["scene"]}, annotations={"readOnlyHint": True})


@pytest.fixture
def mcp(services, monkeypatch):
    service = services(lambda *_: pytest.fail("unexpected model call"))
    project = service.storage.create_project("MCP 工具目录", "web", "2d")
    server = dict(id="studio", name="Studio", description="显示场景信息", trusted=True,
                  transport="http", url="https://example.invalid/mcp", headers={"test": "private-config-marker"})
    fixture = SimpleNamespace(service=service, project=project, server=server, servers=[server], calls=[], lists=[],
                              tools=[definition("inspect", "查看场景"), definition("render", "导出场景预览")])

    async def exchange(config, method, params=None):
        if method == "tools/list":
            fixture.lists.append(config["id"])
            return {"tools": fixture.tools, "truncated": False}
        assert method == "tools/call"
        fixture.calls.append((config["id"], params["name"], params["arguments"]))
        return {"content": [{"type": "text", "text": "完成"}]}

    monkeypatch.setattr(builtin, "available_mcps", lambda ctx: fixture.servers)
    monkeypatch.setattr(mcp_client, "exchange", exchange)
    return fixture


def make_agent(mcp, *, enabled=True, optional=False, **kwargs):
    settings = {"deferred_mcp_tools": enabled, "on_demand_tools": optional}
    ctx = ToolContext(mcp.service, mcp.project["id"], role="web_engineer", state={"runtime_settings": settings}, **kwargs)
    return Agent(mcp.service.roles[ctx.role], mcp.service.model, registry, ctx, system="按要求使用场景扩展。")


def lookup(ctx, query="", **kwargs):
    ok, output = asyncio.run(registry.call(ctx, "mcp_list_tools", {"server_id": "studio", "query": query, **kwargs},
                                           ["mcp_list_tools"]))
    assert ok, output.text
    return json.loads(output.text)


def invoke(ctx, name="inspect", server="studio"):
    return asyncio.run(registry.call(ctx, "mcp_call_tool", {"server_id": server, "name": name}, ["mcp_call_tool"]))


def test_legacy_run_and_skill_hints_use_their_own_frozen_contract(mcp):
    mcp.service.settings.update({"agent": {"deferred_mcp_tools": True}})
    ctx = make_agent(mcp).ctx
    ctx.state["runtime_settings"] = {}
    spec, = registry.specs(["mcp_list_tools"], ctx=ctx)
    assert list(spec["function"]["parameters"]["properties"]) == ["server_id"]
    assert lookup(ctx)["tools"] == mcp.tools
    skill = dict(id="skill_scene", name="场景", roles=[], instructions="查看场景。", version=1,
                 capabilities=[{"id": "mcp:studio/inspect"}])
    assert "query=" not in context_prompt({"skills": [skill]}, ctx.role)
    text = context_prompt({"skills": [skill]}, ctx.role, deferred_mcp_tools=True)
    assert 'mcp_list_tools(server_id="studio", query="inspect")' in text


def test_ask_mode_still_requires_individual_approval_for_a_loaded_trusted_tool(mcp):
    ctx = make_agent(mcp).ctx
    ctx.state["mcp_allowlist"] = {"studio": {"inspect"}}
    lookup(ctx, "inspect")
    ctx.permission_mode = "ask"
    ctx.active_call_key = "1:0"
    with pytest.raises(RecoveryRequired) as approval:
        invoke(ctx)
    assert not mcp.calls
    ctx.approval_target = approval.value.approval_target
    assert invoke(ctx)[0]
    ctx.active_call_key = "2:0"
    with pytest.raises(RecoveryRequired):
        invoke(ctx)
    assert len(mcp.calls) == 1


def test_timeout_while_rechecking_catalog_has_not_started_call(mcp, monkeypatch):
    ctx = make_agent(mcp).ctx
    lookup(ctx, "inspect")

    async def timeout(server, method, params=None):
        assert method == "tools/list"
        raise mcp_client.MCPTimeout("catalog timeout")

    monkeypatch.setattr(mcp_client, "exchange", timeout)
    ok, output = invoke(ctx)
    assert not ok and output.timed_out and not output.uncertain and "未执行" in output.text


def test_optional_tool_catalog_change_invalidates_existing_schema_loads(mcp, monkeypatch):
    agent = make_agent(mcp, optional=True)
    agent._tool_specs()
    assert asyncio.run(registry.call(agent.ctx, "discover_tools", {"query": "import_asset"}, agent.allowed_tools))[0]
    assert "import_asset" in {spec["function"]["name"] for spec in agent._tool_specs()}
    monkeypatch.setattr(registry._tools["import_asset"], "description", "导入素材的新约定")
    assert "import_asset" not in {spec["function"]["name"] for spec in agent._tool_specs()}


def test_catalog_is_scoped_paged_and_only_narrow_queries_load_schemas(mcp):
    mcp.servers.append({**mcp.server, "id": "outside"})
    mcp.tools.extend(definition(f"render_{index}", "渲染另一个视角") for index in range(15))
    mcp.tools.extend([definition("hidden", "未授权"), {"name": "panel", "_meta": {"ui": {"visibility": ["app"]}}}])
    ctx = make_agent(mcp).ctx
    ctx.state["mcp_allowlist"] = {"studio": {item["name"] for item in mcp.tools} - {"hidden"}}
    assert [item["id"] for item in lookup(ctx, server_id="")["servers"]] == ["studio"]
    ok, output = asyncio.run(registry.call(ctx, "mcp_list_tools", {"server_id": "outside"}, ["mcp_list_tools"]))
    assert not ok and output.error_code == "PERMISSION_DENIED" and not mcp.lists
    first = lookup(ctx)
    last = lookup(ctx, offset=first["next_offset"])
    assert first["total"] == 17 and len(first["tools"]) == 12 and len(last["tools"]) == 5
    assert "next_offset" not in last
    for page in (first, last, lookup(ctx, "渲染"), lookup(ctx, "hidden"), lookup(ctx, "panel")):
        assert not any(key in json.dumps(page) for key in ("hidden", "panel", "inputSchema"))
    assert not invoke(ctx)[0] and not mcp.calls
    assert lookup(ctx, "render")["tools"] == [mcp.tools[1]]
    assert lookup(ctx, "查看 场景")["tools"] == [mcp.tools[0]]
    assert ctx.state["mcp_promotions"]["studio"]["names"] == ["inspect", "render"]
    assert invoke(ctx)[0] and not invoke(ctx, "hidden")[0]
    assert "private-config-marker" not in json.dumps(saved_state(ctx))
    assert "inputSchema" not in json.dumps(saved_state(ctx))


@pytest.mark.parametrize("change", ["schema", "connection", "scope", "another_server", "visibility", "refresh"])
def test_stale_or_cross_server_selection_cannot_execute(mcp, change):
    agent = make_agent(mcp)
    ctx = agent.ctx
    lookup(ctx, "inspect")
    target = "studio"
    if change == "schema":
        mcp.tools[0]["inputSchema"]["required"].append("version")
    elif change == "connection":
        mcp.server["headers"]["test"] = "new-connection"
    elif change == "scope":
        ctx.state["mcp_allowlist"] = {"studio": {"inspect"}}
    elif change == "another_server":
        target = "elsewhere"
        mcp.servers.append({**mcp.server, "id": target})
    elif change == "visibility":
        mcp.tools[0]["_meta"] = {"ui": {"visibility": ["app"]}}
    elif change == "refresh":
        mcp.tools.append(definition("preview", "查看预览"))
        lookup(ctx, "render")
    ok, output = invoke(ctx, server=target)
    assert not ok and "mcp_list_tools" in output.text and not mcp.calls
    if change not in {"another_server", "refresh"}:
        assert "mcp_call_tool" not in {spec["function"]["name"] for spec in agent._tool_specs()}


@pytest.mark.parametrize("optional", [False, True])
def test_remote_name_must_have_been_loaded_before_this_batch(mcp, optional):
    agent = make_agent(mcp, optional=optional)
    decisions = []

    def choose(messages, tools):
        names = {spec["function"]["name"] for spec in tools}
        decisions.append(names)
        if optional and len(decisions) == 1:
            assert "mcp_list_tools" not in names and "mcp_call_tool" not in names
            return reply("", call("discover_tools", query="mcp"))
        step = len(decisions) - int(optional)
        assert "mcp_list_tools" in names and ("mcp_call_tool" in names) == (step > 1)
        if step <= 2:
            name = "inspect" if step == 1 else "render"
            return reply("", call("mcp_list_tools", server_id="studio", query=name),
                         call("mcp_call_tool", server_id="studio", name=name))
        if step == 3:
            assert "本轮未载入" in tool_results(messages)[-1] and not mcp.calls
            return reply("", call("mcp_call_tool", server_id="studio", name="render"))
        return reply("已完成")

    mcp.service.model.script = choose
    result = asyncio.run(agent.run("渲染预览"))
    assert result.status == "completed" and len(result.tool_errors) == 2
    assert mcp.calls == [("studio", "render", {})]


@pytest.mark.parametrize("synthetic", [False, True])
def test_only_real_steering_resets_both_catalogs(mcp, synthetic):
    queue = []
    agent = make_agent(mcp, optional=True, steering=lambda: queue)
    decisions = []

    def choose(messages, tools):
        names = {spec["function"]["name"] for spec in tools}
        decisions.append(names)
        if len(decisions) == 1:
            return reply("", call("discover_tools", query="mcp"))
        if len(decisions) == 2:
            return reply("", call("mcp_list_tools", server_id="studio", query="inspect"))
        if not queue:
            assert "mcp_call_tool" in names
            queue.append(dict(id="edit", seq=1, text="改查场景结构", synthetic=synthetic))
        return reply("完成")

    mcp.service.model.script = choose
    result = asyncio.run(agent.run("查场景"))
    assert result.status == "completed" and queue[0]["received"]
    assert decisions[-1].intersection({"mcp_list_tools", "mcp_call_tool"}) == (
        {"mcp_list_tools", "mcp_call_tool"} if synthetic else set())


@pytest.mark.parametrize("question", [False, True])
def test_approval_resume_preserves_promotion_but_answer_starts_new_turn(mcp, question):
    mcp.server["trusted"] = False

    def choose(messages, tools):
        count = len(tool_results(messages))
        if count == 0:
            return reply("", call("mcp_list_tools", server_id="studio", query="inspect"))
        if count == 1 and question:
            return reply("", call("ask_user", question="查看哪个场景？"))
        if count < 3 and not question:
            return reply("", call("mcp_call_tool", server_id="studio", name="inspect"))
        assert ("mcp_call_tool" in {spec["function"]["name"] for spec in tools}) != question
        return reply("完成")

    def fresh():
        return make_agent(mcp, run_id="run_mcp", session_id="task:scene")

    mcp.service.model.script = choose
    agent = fresh()
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("查看场景"))
    pending, = agent.journal.pending(registry)
    assert pending["reason"] == ("question" if question else "approval") and not mcp.calls
    agent.journal.resolve(pending["key"], "answer" if question else "retry", "大厅" if question else "")
    resumed = fresh()
    if not question:
        with pytest.raises(RecoveryRequired):
            asyncio.run(resumed.run("查看场景"))
        second, = resumed.journal.pending(registry)
        assert second["reason"] == "approval" and second["key"] != pending["key"]
        resumed.journal.resolve(second["key"], "skip")
        resumed = fresh()
    assert asyncio.run(resumed.run("查看场景")).status == "completed"
    assert len(mcp.calls) == int(not question) and len(mcp.lists) == 1 + int(not question)


@pytest.mark.parametrize("size,browse", [(2, False), (24, False), (24, True)])
def test_controlled_mcp_pair(mcp, size, browse):
    """Compare the same scripted scene request, measuring provider inputs locally, not billed usage."""
    mcp.tools.extend(definition(f"inspect_{index:02}", f"读取场景的第 {index} 个视角") for index in range(size - 2))
    rows = []
    for enabled in (False, True):
        agent = make_agent(mcp, enabled=enabled)
        prompts, catalog_sizes = [], []
        mcp.calls.clear()
        mcp.lists.clear()

        def choose(messages, tools):
            specs = {spec["function"]["name"]: spec["function"]["parameters"] for spec in tools}
            prompts.append(estimate_tokens(messages, tools))
            outputs = tool_results(messages)
            if not outputs:
                assert ("mcp_call_tool" in specs) != enabled
                assert ("query" in specs["mcp_list_tools"]["properties"]) == enabled
                query = {"query": "导出 预览"} if enabled and not browse else {}
                return reply("", call("mcp_list_tools", server_id="studio", **query))
            if mcp.calls:
                return reply("已导出")
            catalog_sizes.append(len(outputs[-1]))
            candidates = [item for item in json.loads(outputs[-1])["tools"] if "导出" in item["description"]]
            selected, = candidates
            if "inputSchema" not in selected:
                assert enabled and browse and len(catalog_sizes) == 1
                return reply("", call("mcp_list_tools", server_id="studio", query=selected["name"]))
            field, = selected["inputSchema"]["required"]
            return reply("", call("mcp_call_tool", server_id="studio", name=selected["name"], arguments={field: "大厅"}))

        mcp.service.model.script = choose
        result = asyncio.run(agent.run("请用 studio 导出大厅场景预览"))
        assert result.status == "completed" and not result.tool_errors
        assert mcp.calls == [("studio", "render", {"scene": "大厅"})]
        rows.append(dict(enabled=enabled, first_input=prompts[0], total_input=sum(prompts),
                         catalog_chars=sum(catalog_sizes), remote_lists=len(mcp.lists),
                         discovery_rounds=sum(bool(item.get("mcp_discovery_round")) for item in result.model_calls)))
    assert rows[1]["first_input"] < rows[0]["first_input"]
    assert rows[1]["discovery_rounds"] == rows[0]["discovery_rounds"] + int(browse)
    assert rows[1]["catalog_chars"] < rows[0]["catalog_chars"]
    if size > 2 and not browse:
        assert rows[1]["total_input"] < rows[0]["total_input"]
    print("controlled-mcp-estimate", size, browse, json.dumps(rows))
