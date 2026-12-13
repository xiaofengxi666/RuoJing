import asyncio
import copy
import json

from conftest import call, reply
from test_canvas import creator, node, remix
from test_canvas_runtime import runtime_doc
from test_canvas_tool import _sample_doc, _save_canvas
from test_canvas_workbench import save

from ruojing.canvas_context import CATALOG_CHARS, canvas_catalog, canvas_neighbors
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.tools.canvas import MAX_OUTPUT_CHARS, canvas_catalog_prompt, parse_canvas_snapshot


def _busy_doc():
    doc = _sample_doc()
    doc["nodes"].extend(node(f"shop_{index}", "params", f"商店商品价格配置{index}", {"items": [
        {"id": "cost", "label": "价格", "value": index}]}) for index in range(100))
    return doc


def _graph(doc):
    return parse_canvas_snapshot(json.dumps(doc).encode())


def test_catalog_selects_fields_not_the_first_forty_nodes_and_keeps_roles_separate():
    graph = _graph(_busy_doc())
    original = copy.deepcopy(graph)
    query = "把玩家生命改成 5，保留其他配置"
    code, receipt = canvas_catalog(graph, role="web_engineer", query=query)
    review, checks = canvas_catalog(graph, role="qa", query=query)
    assert receipt["node_ids"] == checks["node_ids"] == ["player"]
    assert set(receipt["related_ids"]) == {"stats", "alarm"}
    assert checks["related_ids"][0] == "alarm"
    assert receipt["revision"] == graph["revision"] and receipt["chars"] == len(code) < 500
    assert "生命=3" in code and "src/player.js" in code and "const HP = 3" in code
    assert "src/player.js" not in review and "临界" in review
    for text in (code, review):
        assert "玩家 / 生命 < 2" in text and "引用 player/hp" in text
        assert "商店" not in text and "激活=" not in text
    assert canvas_catalog(graph, role="web_engineer", query=query) == (code, receipt)
    assert graph == original


def test_implicit_bindings_are_bidirectional_field_specific_and_one_hop():
    doc = _sample_doc()
    doc["edges"] = []
    doc["nodes"].extend([
        node("hud", "component", "血条", {"params": {"life": {"$ref": {"node_id": "player", "item_id": "hp"}}}}),
        node("badge", "component", "状态标签", {"params": {"on": {"$ref": {"node_id": "player", "item_id": "active"}}}}),
        node("notify", "component", "警报按钮", {"params": {"onClick": {"$rule": "alarm"}}}),
    ])
    graph = _graph(doc)
    text, receipt = canvas_catalog(graph, role="ux_designer", query="调整玩家生命")
    assert receipt["related_ids"] == ["hud", "alarm"]
    assert "状态标签" not in text and "警报按钮" not in text
    linked, _ = canvas_neighbors(graph["nodes"], [], {"player"})
    assert set(linked) == {"hud", "badge", "alarm"}
    code, receipt = canvas_catalog(graph, role="web_engineer", query="修改血条")
    assert receipt["related_ids"] == ["player"] and "生命=3" in code and "激活=" not in code
    assert "alarm" not in code


def test_input_and_rule_chain_neighbors_do_not_expand_recursively():
    doc = runtime_doc()
    doc["nodes"].extend([
        node("prize", "rule", "得奖", {"enabled": False, "structure": {"event": {"kind": "custom"},
            "else_actions": [{"id": "chain", "kind": "chain", "rule_id": "scoreRule"}]}}),
        node("motion", "animation", "起跳动画", {"states": [{"id": "still", "name": "待机"}, {"id": "jump", "name": "跃起"}],
             "transitions": [{"from_state": "still", "to_state": "jump", "input_ref": {"node_id": "controls", "item_id": "jump"}}]}),
    ])
    graph = _graph(doc)
    text, receipt = canvas_catalog(graph, role="motion_designer", query="调整 controls/jump")
    assert receipt["node_ids"] == ["controls"] and receipt["related_ids"] == ["motion", "scoreRule"]
    assert "跳跃 (Space)" in text and "prize" not in text and "`stats`" not in text
    text, receipt = canvas_catalog(graph, role="qa", query="scoreRule")
    assert set(receipt["related_ids"]) == {"controls", "stats", "prize"}
    assert "得奖（已停用）" in text and "得分=0" in text


def test_qualified_reference_disambiguates_identical_labels_and_bounds():
    doc = _sample_doc()
    doc["nodes"][1]["data"]["items"][0].update(min=0, max=5)
    doc["nodes"].append(node("rival", "entity", "对手", {"items": [{"id": "hp", "label": "生命", "value": 30}]}))
    text, receipt = canvas_catalog(_graph(doc), role="systems_designer", query="核对 player/hp")
    assert receipt["node_ids"] == ["player"] and "生命=3（范围 0~5）" in text and "对手" not in text


def test_assigned_nodes_override_text_and_do_not_repeat_the_compiled_brief(creator):
    pid = remix(creator)
    doc = _sample_doc()
    doc["nodes"].append(node("unrelated", "params", "无关商店价格"))
    save(creator, pid, doc)
    compiled = creator.post(f"/api/projects/{pid}/canvas/compile").json()
    task = next(task for task in compiled["tasks"] if "player" in task["canvas_node_ids"])
    assert "无关商店价格" not in task["instructions"] and "const HP = 3" in task["instructions"]
    text, receipt = canvas_catalog(_graph(doc), role="web_engineer", query="无关商店价格", node_ids=task["canvas_node_ids"])
    assert receipt["mode"] == "assigned" and receipt["node_ids"] == task["canvas_node_ids"]
    assert "无关商店价格" not in text and "const HP = 3" not in text and "生命=3" not in text


def test_paths_tuning_targets_fallback_and_budget():
    doc = _sample_doc()
    doc["nodes"].append(node("settings", "params", "玩法参数", {"items": [
        {"id": "grace", "label": "宽限", "value": 2, "binding": {"file": "tuning.json", "parameter": "grace_period", "expected": 2}}]}))
    graph = _graph(doc)
    for query, expected in [(r"核对 src\config.js", "stats"), ("改 moveSpeed", "stats"), ("调整 Player.limit", "stats"),
                            ("grace_period", "settings"), ("Player", "player")]:
        text, receipt = canvas_catalog(graph, role="web_engineer", query=query)
        assert expected in receipt["node_ids"] and receipt["mode"] == "matched"
        if expected == "settings":
            assert "tuning.json · grace_period" in text
    _, fallback = canvas_catalog(graph, role="producer", query="继续完成", fallback="低血量警报")
    assert fallback["node_ids"] == ["alarm"]
    text, overview = canvas_catalog(graph, role="qa", query="100")
    assert overview["mode"] == "overview" and "未定位" in text and not overview["related_ids"]
    assert canvas_catalog_prompt(None) == ""
    huge = _graph({"nodes": [node("goal", "game", data={"summary": "甲" * 2000, "goal": "乙" * 1000}),
                             *(node(f"rule_{index}", "rule", "回合触发" + "长" * 34, {"when": "甲" * 600, "then": "乙" * 1200})
                               for index in range(24))]})
    text, receipt = canvas_catalog(huge, role="qa", query="回合触发")
    assert len(text) <= CATALOG_CHARS and "未列出" in text and "read_canvas" in text
    assert all(f"`{key}`" in text for key in receipt["node_ids"])


def test_live_team_records_only_the_context_sent_and_keeps_full_graph_searchable(services):
    def script(messages, tools):
        if any(tool["function"]["name"] == "submit_plan" for tool in tools):
            return reply("", call("submit_plan", summary="分别核对两组参数", tasks=[
                dict(id="adjust", role="web_engineer", title="核对移速", instructions="查看 moveSpeed 的实现"),
                dict(id="design", role="designer", title="低血量警报", instructions="核对触发条件"),
            ]))
        return reply("已核对设计，未修改工程。")

    async def scenario():
        svc = services(script)
        project = svc.storage.create_project("分工", "web", "2d")
        _save_canvas(svc.storage, project["id"], _busy_doc())
        team = Team(svc)
        run = team.start(project["id"], "把玩家生命改成 5", expert_roles=["web_engineer", "designer"])
        _save_canvas(svc.storage, project["id"], {"nodes": []})
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        saved = svc.storage.find_run(run["id"])
        calls = saved["session_model_calls"]
        for session, expected in (("plan", "player"), ("task:adjust", "stats"), ("task:design", "alarm")):
            receipt = calls[session][0]["canvas_input"]
            assert receipt["revision"] == run["context"]["canvas_graph"]["revision"]
            assert receipt["node_ids"] == [expected] and receipt["mode"] == "matched"
            assert "text" not in receipt
        impact = calls["plan"][0]["canvas_input"]["impact"]
        assert impact["links"] == [{"source": "player/hp", "target": "alarm", "reason": "条件"}]
        assert impact["checks"][0]["target"] == "alarm"
        assert calls["task:adjust"][0]["canvas_input"]["impact"]["links"] == []
        assert not run.get("canvas_reads")
        ctx = team._ctx(run, "adjust", "web_engineer")
        ok, result = await registry.call(ctx, "read_canvas", json.dumps({"query": "shop_99"}), ["read_canvas"])
        assert ok and "商店商品价格配置99" in result.text
        ctx.tool_ceiling = frozenset({"read_file"})
        assert "规则画布目录" not in team._system(svc.roles["web_engineer"], project, run, ctx=ctx)
        ctx.tool_ceiling = None
        ctx.state["peer_review_target"] = {"task_id": "design"}
        assert "规则画布目录" not in team._system(svc.roles["web_engineer"], project, run, ctx=ctx)
        await team.shutdown()

    asyncio.run(scenario())


def test_large_node_is_bounded_and_omitted_nodes_are_not_recorded_as_read(services):
    async def scenario():
        svc = services(lambda messages, tools: reply("完成"))
        project = svc.storage.create_project("大表", "web", "2d")
        rows = [{"id": f"skill_{index}", "label": f"招式{index}", "kind": "text", "value": "长" * 450}
                for index in range(60)]
        _save_canvas(svc.storage, project["id"], {"nodes": [node("moves", "params", "招式", {"items": rows}),
                                                              node("next", "params", "另一组")]})
        team = Team(svc)
        run = team.start(project["id"], "看招式", mode="expert", role="web_engineer")
        await team.shutdown()
        ctx = team._ctx(run, "task", "web_engineer")
        for args in ({"node_ids": ["moves", "next", "absent"]}, {"query": "skill_59"}):
            ok, result = await registry.call(ctx, "read_canvas", json.dumps(args), ["read_canvas"])
            assert ok and len(result.text) <= MAX_OUTPUT_CHARS and "内容不完整" in result.text
            assert run["canvas_reads"][-1]["node_ids"] == ["moves"]
            if "query" in args:
                assert "moves/skill_59" in result.text
            else:
                assert "另一组" not in result.text and "省略 1 个节点" in result.text and "absent" in result.text

    asyncio.run(scenario())
