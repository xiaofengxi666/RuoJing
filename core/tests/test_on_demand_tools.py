import asyncio
import json

import pytest
from PIL import Image

from conftest import call, reply
from ruojing.model_policy import estimate_text_tokens, estimate_tokens
from ruojing.runtime.agent import Agent
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.tools import ToolContext, registry


@pytest.mark.parametrize("needs_image", [False, True], ids=["ordinary-write", "import-image"])
def test_controlled_tool_discovery_pair(services, needs_image):
    """Same deterministic decisions and real file oracle; counts are local token estimates."""
    rows = []
    for enabled in (False, True):
        first_inputs = []

        def choose(messages, tools):
            names = {spec["function"]["name"] for spec in tools}
            assert {"write_file", "play_game", "review_playtest", "engine_validate"} <= names
            if not first_inputs:
                assert ("import_asset" in names) != enabled
            prompt = estimate_tokens(messages, tools)
            first_inputs.append(prompt)
            calls = [entry["function"]["name"] for msg in messages for entry in msg.get("tool_calls", [])]
            if needs_image and "import_asset" not in names:
                response = reply("", call("discover_tools", query="import_asset"))
            elif needs_image and "import_asset" not in calls:
                schema = next(tool["function"]["parameters"] for tool in tools if tool["function"]["name"] == "import_asset")
                assert "asset_id" in schema["required"]
                response = reply("", call("import_asset", asset_id="ast_sample", target="icon.png"))
            elif "write_file" not in calls:
                response = reply("", call("write_file", path="about.html", content=content))
            else:
                response = reply("已交付")
            output = response.content + "".join(tc.name + tc.arguments for tc in response.tool_calls)
            response.usage = dict(prompt_tokens=prompt, completion_tokens=estimate_text_tokens(output))
            return response

        svc = services(choose)
        project = svc.storage.create_project("工具对照", "web", "2d")
        pid = project["id"]
        img = svc.storage.new_asset_path(pid, "image", ".png")
        Image.new("RGB", (3, 2), "orange").save(img)
        svc.storage.add_asset(pid, "image", img, name="icon.png", source="upload", identity="ast_sample")
        content = '<img src="icon.png" alt="橙色图标">' if needs_image else '<p>操作说明</p>'
        ctx = ToolContext(svc, pid, state={"runtime_settings": {"on_demand_tools": enabled}})
        role = creator_role(svc.roles, "web")
        agent = Agent(role, svc.model, registry, ctx, system="按要求制作一个页面。")
        result = asyncio.run(agent.run("创建 about.html" + (" 并导入图标 ast_sample" if needs_image else " 显示操作说明")))
        assert result.status == "completed"
        root = svc.storage.game_dir(pid)
        assert (root / "about.html").read_text("utf-8") == content
        if needs_image:
            assert (root / "icon.png").read_bytes() == img.read_bytes()
        rows.append(dict(enabled=enabled, first_input=first_inputs[0], input=result.usage["prompt_tokens"],
                         total=sum(result.usage.values()), rounds=len(first_inputs),
                         discovery=sum(bool(record.get("discovery_round")) for record in result.model_calls),
                         delivered=True))
    assert rows[1]["first_input"] < rows[0]["first_input"]
    assert rows[0]["discovery"] == 0 and rows[1]["discovery"] == int(needs_image)
    print("controlled-estimate", json.dumps(rows))


def test_web_engineer_can_read_sprite_example_from_guide(services):
    svc = services(lambda *_: pytest.fail("Local reference lookup should not invoke a model"))
    project = svc.storage.create_project("图集接入", "web", "2d")
    guide = svc.engine_for(project).guide("2d")
    assert 'lookup_api(query="drawSprite")' in guide and "function drawSprite" not in guide
    ctx = ToolContext(svc, project["id"])
    ok, result = asyncio.run(registry.call(ctx, "lookup_api", {"query": "drawSprite"}, svc.roles["web_engineer"].tools))
    assert ok and "function drawSprite" in result.text and "ctx.drawImage" in result.text


def test_tool_discovery_recovers_after_receipt_and_enforces_scopes(services):
    changed = []
    svc = services(lambda m, t: reply())
    pid = svc.storage.create_project("恢复已加载工具", "web", "2d")["id"]
    role = svc.roles["web_engineer"]
    def make():
        ctx = ToolContext(svc, pid, run_id="run_discover", session_id="task:web", permission_mode="ask",
                          state={"runtime_settings": {"on_demand_tools": True}})
        return Agent(role, svc.model, registry, ctx, system="s")

    async def scenario():
        shown = asyncio.Event()
        async def first(messages, tools=None, **kwargs):
            if len(messages) == 2:
                return reply("", call("discover_tools", query="import_asset"))
            shown.set()
            await asyncio.Event().wait()
        svc.model.chat = first
        task = asyncio.create_task(make().run("读取工具参数"))
        await asyncio.wait_for(shown.wait(), 5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

        async def resumed(messages, tools=None, **kwargs):
            assert "import_asset" in {spec["function"]["name"] for spec in tools}
            changed.append(True)
            return reply("已取得参数")
        svc.model.chat = resumed
        assert (await make().run("读取工具参数")).status == "completed"
    asyncio.run(scenario())
    journal = SessionJournal.existing(next(rollout_dir(svc.storage, pid, "run_discover").glob("*.jsonl")))
    loads = [event for event in journal.events if event["type"] == "tool.completed"
             and event["data"]["call"]["name"] == "discover_tools"]
    assert changed and len(loads) == 1 and loads[0]["data"]["state"]["loaded_tools"] == ["import_asset"]
    agent = make()
    agent.ctx.tool_ceiling = frozenset({"read_project"})
    restricted = Agent(role, svc.model, registry, agent.ctx, system="s")
    assert [s["function"]["name"] for s in restricted._tool_specs()] == ["read_project"]


def test_unloaded_guesses_cannot_execute_and_legacy_settings_stay_full(services):
    responses = []
    def script(messages, tools):
        if not responses:
            responses.append(True)
            return reply("", call("discover_tools", query="host_run_command"), call("import_asset", asset_id="missing"))
        return reply("done")
    svc = services(script)
    svc.settings.update({"agent": {"on_demand_tools": True}})
    pid = svc.storage.create_project("权限", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, state={"runtime_settings": {"max_steps": 24}})
    def make():
        return Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s")
    assert "discover_tools" not in make().allowed_tools
    assert "import_asset" in {s["function"]["name"] for s in make()._tool_specs()}
    ctx.state["runtime_settings"]["on_demand_tools"] = True
    agent = make()
    asyncio.run(agent.run("check"))
    outputs = [msg["content"] for msg in agent.messages if msg["role"] == "tool"]
    assert "找不到匹配项" in outputs[0] and "host_run_command" not in outputs[0]
    assert "不能使用工具 import_asset" in outputs[1]
    assert not ctx.state.get("loaded_tools")


def test_discovery_recognizes_resident_names_without_promoting_other_guesses(services):
    def script(messages, tools):
        if len(svc.model.requests) == 1:
            return reply("", call("discover_tools", query="play_game"),
                         call("discover_tools", query="read_file、play_game, import_asset"),
                         call("import_asset", asset_id="absent"))
        return reply("done")

    svc = services(script)
    pid = svc.storage.create_project("工具", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, state={"runtime_settings": {"on_demand_tools": True}})
    agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s")
    asyncio.run(agent.run("查询试玩和导入工具"))
    first, second = svc.model.requests[:2]
    assert "import_asset" not in first["tools"] and "import_asset" in second["tools"]
    outputs = [m["content"] for m in second["messages"] if m["role"] == "tool"]
    assert "可直接调用" in outputs[0] and "play_game" in outputs[0]
    assert "read_file" in outputs[1] and "下一轮" in outputs[1] and "import_asset" in outputs[1]
    assert "不能使用工具 import_asset" in outputs[2]
    assert ctx.state["loaded_tools"] == ["import_asset"]


def test_tool_search_index_supports_multi_token_ranking_and_exact_match():
    from ruojing.tools.discovery import search_tool_catalog

    catalog = {
        "blender_rt_export": "导出 Blender 实时场景模型为 GLB",
        "blender_rt_start": "启动 Blender 实时建模会话",
        "engine_export": "导出工程为目标平台安装包",
        "import_asset": "从资产库导入图片或音频到工程",
        "prepare_sprite": "裁切并规整精灵图序列",
    }
    assert search_tool_catalog(catalog, "import_asset") == ["import_asset"]
    assert search_tool_catalog(catalog, "blender export") == ["blender_rt_export"]
    assert search_tool_catalog(catalog, "导出 GLB") == ["blender_rt_export"]
    assert search_tool_catalog(catalog, "export")[0] in {"blender_rt_export", "engine_export"}
    assert search_tool_catalog(catalog, "nonexistent xyz") == []
