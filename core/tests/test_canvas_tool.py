import asyncio
import copy
import json

from conftest import call, reply, tool_results
from test_canvas import node
from test_canvas_references import document

from ruojing.harness_check import validate
from ruojing.runtime.agent import Agent
from ruojing.runtime.harness import load_harness
from ruojing.runtime.permissions import evaluate
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry


def _save_canvas(storage, pid: str, doc: dict):
    path = storage.project_dir(pid) / "canvas.json"
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def _sample_doc() -> dict:
    player, base_rule = document()["nodes"]
    player["data"]["items"][0]["binding"] = {"file": "src/player.js", "anchor": "const HP = 3"}
    stats = node("stats", "params", "全局数值", {"items": [
        {"id": "speed", "key": "moveSpeed", "label": "移速", "kind": "number", "value": 240,
         "binding": {"file": "src/config.js", "anchor": "moveSpeed: 240"}},
        {"id": "limit", "label": "上限", "kind": "number", "value": 80,
         "binding": {"file": "world.rj", "target": "Player.limit", "expected": 80}},
    ]})
    alarm = copy.deepcopy(base_rule)
    alarm.update(id="alarm", name="低血量警报")
    alarm["data"]["structure"]["conditions"][0].update(
        field_ref={"node_id": "player", "item_id": "hp"}, operator="<", value="2"
    )
    alarm["data"]["structure"]["actions"][0]["target_ref"] = {"node_id": "player", "item_id": "hp"}
    game = node("g", "game", "地牢逃生", {"summary": "俯视角躲避机关", "goal": "30 秒内到达出口"})
    memo = node("n1", "note", "便签", {"text": "草稿想法"})
    return {
        "nodes": [game, player, stats, alarm, memo],
        "edges": [
            {"id": "e1", "from": "player", "to": "alarm", "kind": "influence"},
            {"id": "e2", "from": "stats", "to": "player", "kind": "legacy"},
            {"id": "e3", "from": "n1", "to": "player", "kind": "legacy"},
        ],
    }


def test_no_canvas_keeps_prompt_and_tools_unchanged(services):
    async def scenario():
        svc = services(lambda messages, tools: reply("完成"))
        project = svc.storage.create_project("无画布工程", "web", "2d")
        team = Team(svc)
        run = team.start(project["id"], "调整主角移速", mode="expert", role="web_engineer")
        await team.shutdown()
        assert "canvas_graph" not in run["context"]
        prompt = team._system(svc.roles["web_engineer"], project, run)
        assert "规则画布目录" not in prompt
        ctx = team._ctx(run, "t1", "web_engineer")
        agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system=prompt)
        assert "read_canvas" not in agent.allowed_tools

    asyncio.run(scenario())


def test_canvas_snapshot_frozen_catalog_and_read_canvas_queries(services):
    async def scenario():
        svc = services(lambda messages, tools: reply("完成"))
        project = svc.storage.create_project("画布查询工程", "web", "2d")
        pid = project["id"]
        _save_canvas(svc.storage, pid, _sample_doc())
        team = Team(svc)
        run = team.start(pid, "把玩家生命改成 5", mode="expert", role="web_engineer", permission_mode="ask")
        await team.shutdown()

        snapshot = run["context"].get("canvas_graph")
        assert snapshot and snapshot["revision"]
        node_ids = {n["id"] for n in snapshot["nodes"]}
        assert {"g", "player", "stats", "alarm"} == node_ids
        assert "n1" not in node_ids

        # 运行开始后修改 canvas.json，不影响本次冻结快照。
        _save_canvas(svc.storage, pid, {"nodes": [node("changed", "params", "已改名", {"items": []})], "edges": []})

        prompt = team._system(svc.roles["web_engineer"], project, run)
        assert "# 规则画布目录（只读参考）" in prompt
        assert "俯视角躲避机关；30 秒内到达出口" in prompt
        assert "`player`" in prompt and "`stats`" in prompt and "`alarm`" in prompt
        assert "`n1`" not in prompt and "`changed`" not in prompt and "已改名" not in prompt

        ctx = team._ctx(run, "t1", "web_engineer")
        assert evaluate(ctx, "read_canvas", {}).action == "allow"
        agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system=prompt)
        assert "read_canvas" in agent.allowed_tools

        ok, overview = await registry.call(ctx, "read_canvas", "{}", agent.allowed_tools)
        assert ok and "规则画布概览" in overview.text and "`player` → `alarm` [influence]" in overview.text

        ok, detail = await registry.call(ctx, "read_canvas", json.dumps({"node_ids": ["player"]}), agent.allowed_tools)
        assert ok
        assert "src/player.js" in detail.text and "const HP = 3" in detail.text
        assert "引用本节点的规则" in detail.text and "低血量警报" in detail.text

        ok, rule_detail = await registry.call(ctx, "read_canvas", json.dumps({"node_ids": ["alarm"]}), agent.allowed_tools)
        assert ok
        assert "规则引用解析" in rule_detail.text and "player/hp" in rule_detail.text and "src/player.js" in rule_detail.text

        ok, by_file = await registry.call(ctx, "read_canvas", json.dumps({"query": "src/config.js"}), agent.allowed_tools)
        assert ok and "全局数值" in by_file.text and "moveSpeed: 240" in by_file.text and "Player.limit" in by_file.text

        ok, missing = await registry.call(ctx, "read_canvas", json.dumps({"node_ids": ["unknown"]}), agent.allowed_tools)
        assert not ok and "未找到节点" in missing.text

    asyncio.run(scenario())


def test_agent_can_invoke_read_canvas_end_to_end(services):
    async def scenario():
        seen = []

        def script(messages, tools):
            outputs = tool_results(messages)
            if not outputs:
                assert any(t["function"]["name"] == "read_canvas" for t in tools)
                return reply("先查画布绑定", call("read_canvas", query="生命"))
            seen.append(outputs[-1])
            return reply("已查到玩家生命值绑定在 src/player.js。")

        svc = services(script)
        project = svc.storage.create_project("端到端画布查询", "web", "2d")
        _save_canvas(svc.storage, project["id"], _sample_doc())
        team = Team(svc)
        run = team.start(project["id"], "调整玩家血量", mode="agent")
        await team.shutdown()
        ctx = team._ctx(run, "task", "agent")
        prompt = team._system(team._roles(run)["agent"], project, run)
        agent = Agent(team._roles(run)["agent"], svc.model, registry, ctx, system=prompt)
        result = await agent.run("请先查看血量配置")
        assert result.status == "completed"
        assert seen and "src/player.js" in seen[0] and "低血量警报" in seen[0]

    asyncio.run(scenario())


def test_read_canvas_include_neighbors_and_read_tracking(services):
    async def scenario():
        events = []
        svc = services(lambda messages, tools: reply("完成"))
        project = svc.storage.create_project("画布增强工程", "web", "2d")
        doc = _sample_doc()
        doc["edges"] = [edge for edge in doc["edges"] if edge["to"] != "alarm"]
        _save_canvas(svc.storage, project["id"], doc)
        team = Team(svc)
        run = team.start(project["id"], "查邻接节点", mode="expert", role="web_engineer")
        await team.shutdown()

        ctx = team._ctx(run, "t1", "web_engineer")
        ctx.emit = lambda kind, data: events.append((kind, data))
        agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="test")

        ok, expanded = await registry.call(
            ctx, "read_canvas", json.dumps({"node_ids": ["player"], "include_neighbors": True}), agent.allowed_tools
        )
        assert ok
        assert "## [角色 / 道具] 玩家 (`player`)" in expanded.text
        assert "## [数值表] 全局数值 (`stats`)" in expanded.text
        assert "## [规则] 低血量警报 (`alarm`)" in expanded.text
        assert len(run["canvas_reads"]) == 1
        record = run["canvas_reads"][0]
        assert record["mode"] == "nodes+neighbors"
        assert set(record["node_ids"]) == {"player", "stats", "alarm"}
        assert len(events) == 1 and events[0][0] == "canvas.read"

        # 同一会话重复相同查询不重复记账。
        ok2, _ = await registry.call(
            ctx, "read_canvas", json.dumps({"node_ids": ["player"], "include_neighbors": True}), agent.allowed_tools
        )
        assert ok2 and len(run["canvas_reads"]) == 1 and len(events) == 1

        # 检查点保存与恢复合并。
        from ruojing.runtime.rollout import restore_state, saved_state
        dumped = saved_state(ctx)
        assert "canvas_reads" in dumped and len(dumped["canvas_reads"]) == 1
        ctx2 = team._ctx(run, "t1", "web_engineer")
        ctx2.state["canvas_reads"] = []
        restore_state(ctx2, dumped)
        assert len(ctx2.state["canvas_reads"]) == 1

    asyncio.run(scenario())


def test_subagent_receives_canvas_catalog_and_read_canvas(services):
    async def scenario():
        from types import SimpleNamespace
        from ruojing.runtime.subagents import _child_agent

        svc = services(lambda messages, tools: reply("完成"))
        project = svc.storage.create_project("子代理画布工程", "web", "2d")
        _save_canvas(svc.storage, project["id"], _sample_doc())
        team = Team(svc)
        run = team.start(project["id"], "调查血量逻辑", mode="expert", role="web_engineer")
        await team.shutdown()

        parent = team._ctx(run, "t1", "web_engineer")
        parent_agent = Agent(svc.roles["web_engineer"], svc.model, registry, parent, system="parent")
        assert "read_canvas" in parent_agent.allowed_tools
        task = {"id": "t1", "skill_ids": []}
        entry = {
            "id": "sub_test",
            "session_id": "subagent:sub_test",
            "limits": {"max_steps": 4, "max_task_output_tokens": 4096, "max_task_seconds": 60},
        }
        args = SimpleNamespace(title="定位移速绑定", instructions="查 moveSpeed 节点的源码绑定")
        child_agent = _child_agent(team, run, parent, task, entry, args)
        assert "read_canvas" in child_agent.allowed_tools
        assert "# 规则画布目录（只读参考）" in child_agent.system
        assert "`stats`" in child_agent.system and "src/config.js" in child_agent.system
        assert "低血量警报" not in child_agent.system

    asyncio.run(scenario())


def test_harness_check_accepts_read_canvas():
    report = validate(load_harness("default"))
    assert report["ok"], report["issues"]
