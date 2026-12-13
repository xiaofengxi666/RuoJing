import copy
from types import SimpleNamespace

from test_canvas import node
from test_canvas_context import _graph
from test_canvas_runtime import edge, field, runtime_doc
from test_canvas_tool import _sample_doc

from ruojing.acceptance import contract_hash, normalize_contract
from ruojing.canvas_context import CATALOG_CHARS, canvas_catalog
from ruojing.canvas_impact import MAX_CHECKS, MAX_LINKS, canvas_impact
from ruojing.tools.canvas import canvas_catalog_prompt


def _targets(receipt):
    return {row["target"]: row["reason"] for row in receipt["impact"]["links"]}


def _rule(key, **structure):
    return node(key, "rule", key, {"structure": {"event": {"kind": "custom"}, **structure}})


def test_changes_flow_from_inputs_through_writes_to_displays_and_animation_not_backwards():
    doc = runtime_doc()
    doc["edges"] = []
    doc["nodes"][3]["data"]["items"].append({"id": "other", "label": "金币", "value": 3})
    doc["nodes"].extend([
        node("hud", "component", "计分板", {"params": {"points": {"$ref": field("stats", "score")},
                                                     "onClick": {"$rule": "click"}}}),
        node("coins", "component", "钱包", {"params": {"coins": {"$ref": field("stats", "other")}}}),
        node("page", "page", "得分页", {"slots": [{"id": "slot", "component_id": "points", "name": "积分",
             "width": 50, "height": 50, "x": 0, "y": 0, "params": {"value": {"$ref": field("stats", "score")}}}]}),
        node("motion", "animation", "庆祝", {"states": [{"id": "idle", "name": "待机"}, {"id": "win", "name": "获胜"}],
             "transitions": [{"from_state": "idle", "to_state": "win", "condition": {
                 "field_ref": field("stats", "score"), "operator": ">=", "value": "10"}}]}),
        _rule("click"),
    ])
    graph = _graph(doc)
    original = copy.deepcopy(graph)
    text, receipt = canvas_catalog(graph, query="调整 controls/jump")
    assert _targets(receipt) == {"scoreRule": "输入", "stats/score": "增减", "hud": "界面绑定",
                                  "page": "界面绑定", "motion": "动画切换"}
    assert receipt["related_ids"] == ["scoreRule"]
    assert "controls/jump → scoreRule" in text and "stats/score → hud" in text
    assert "变化量为 1" in text and "界面绑定 · 计分板" in text
    assert "click" not in text and "coins" not in text
    _, score = canvas_catalog(graph, query="stats/score")
    assert set(_targets(score)) == {"hud", "page", "motion"}
    _, display = canvas_catalog(graph, node_ids=["hud"])
    assert _targets(display) == {"click": "界面回调"}
    assert graph == original


def test_field_precision_survives_redundant_edges_and_never_follows_scheduling_or_old_links():
    doc = _sample_doc()
    doc["nodes"].append(node("badge", "component", "激活标记", {"params": {"on": {"$ref": field("player", "active")}}}))
    doc["edges"].append({**edge("player", "stats"), "kind": "dependency"})
    doc["nodes"][1]["data"]["items"][1]["binding"] = {"file": "src/player.js", "anchor": "isActive = true"}
    graph = _graph(doc)
    text, receipt = canvas_catalog(graph, query="改 src/player.js 的 player/hp")
    assert _targets(receipt) == {"alarm": "条件"} and "badge" not in text
    assert "临界值" in text and "等值时该条件不成立" in text and "未执行" in text and "player/hp → alarm" in text
    _, active = canvas_catalog(graph, query="player/active")
    assert _targets(active) == {"badge": "界面绑定"}
    _, speed = canvas_catalog(graph, query="stats/speed")
    assert _targets(speed) == {}
    _, both = canvas_catalog(graph, node_ids=["player", "alarm"])
    assert _targets(both)["alarm"] == "条件"


def test_boolean_checks_isolate_any_branch_and_ambiguous_writes_do_not_claim_a_delta():
    doc = _sample_doc()
    structure = doc["nodes"][3]["data"]["structure"]
    structure["match"] = "any"
    structure["conditions"].append({"id": "enabled", "field": "激活", "field_ref": field("player", "active"),
                                    "operator": "==", "value": "true"})
    structure["else_actions"] = [{"id": "heal", "kind": "add", "target_ref": field("player", "hp"), "value": "1"}]
    text, receipt = canvas_catalog(_graph(doc), query="player/active")
    assert "其余条件均不成立，测相等和不等（等值时该条件成立）" in text
    assert "两支动作" in text and "变化量为" not in text
    assert _targets(receipt) == {"alarm": "条件", "player/hp": "增减"}


def test_else_chain_tracks_two_fields_on_one_owner_and_stops_at_cycles_disabled_and_missing_targets():
    doc = _sample_doc()
    doc["edges"] = []
    doc["nodes"][3]["data"]["structure"]["else_actions"] = [
        {"id": "zero", "kind": "set", "target_ref": field("player", "active"), "value": "false"},
        {"id": "next", "kind": "chain", "rule_id": "reward", "delay_ms": 5},
        {"id": "gone", "kind": "chain", "rule_id": "missing"},
        {"id": "bad", "kind": "set", "target_ref": field("player", "retired"), "value": "0"},
        {"id": "off", "kind": "chain", "rule_id": "disabled"},
    ]
    disabled = _rule("disabled")
    disabled["data"]["enabled"] = False
    doc["nodes"].extend([disabled, _rule("reward", actions=[{"id": "loop", "kind": "chain", "rule_id": "alarm"}]),
                         node("badge", "component", "标记", {"params": {"on": {"$ref": field("player", "active")}}})])
    graph = _graph(doc)
    text, receipt = canvas_catalog(graph, query="alarm")
    assert _targets(receipt) == {"player/hp": "增减", "player/active": "否则设置", "reward": "否则规则链", "badge": "界面绑定"}
    assert len(receipt["impact"]["links"]) == 4 and "两支动作" in text
    for options in ({"node_ids": ["disabled"]}, {"query": "100"}):
        text, receipt = canvas_catalog(graph, **options)
        assert "impact" not in receipt and "建议复验" not in text and "可能影响" not in text


def test_frozen_acceptance_ids_must_match_whole_references_or_unambiguous_names():
    graph = _graph(_sample_doc())
    contract = normalize_contract({"goal": "核对警报", "scope": "asset", "criteria": [
        {"id": "other", "description": "alarm_detail 与 player/hp_max", "method": "source_review", "procedure": "核对上限"},
        {"id": "warn", "description": "低血量警报显示正确", "method": "source_review", "procedure": "按条件核对分支"},
        {"id": "health", "description": "核对初值", "method": "source_review", "procedure": "检查 player/hp 配置"},
    ]}, "web")
    revision = contract_hash(contract)
    ctx = SimpleNamespace(state={"acceptance": contract}, tool_ceiling=None, task_id="test")
    text = canvas_catalog_prompt(graph, role="qa", query="player/hp", ctx=ctx)
    sent, receipt = ctx.state["canvas_catalog"]
    assert sent == text and "[warn]" in text and "[health]" in text and "[other]" not in text
    assert {row["criterion_id"] for row in receipt["impact"]["checks"]} == {"warn", "health"}
    assert contract_hash(contract) == revision and set(ctx.state) == {"canvas_catalog", "acceptance"}
    graph["nodes"].append({**graph["nodes"][3], "id": "unrelated", "data": {}})
    _, duplicate = canvas_catalog(graph, query="player/hp", acceptance=contract)
    assert all(row.get("criterion_id") != "warn" for row in duplicate["impact"]["checks"])
    _, planner = canvas_catalog(graph, query="player/hp")
    assert all("criterion_id" not in row for row in planner["impact"]["checks"])


def test_bounded_paths_and_receipts_only_include_delivered_steps_and_suggestions():
    chain = [_rule(f"step{index}") for index in range(7)]
    graph = _graph({"nodes": chain, "edges": [edge(left["id"], right["id"]) for left, right in zip(chain, chain[1:])]})
    text, receipt = canvas_catalog(graph, node_ids=["step0"])
    assert set(_targets(receipt)) == {"step1", "step2", "step3"}
    assert receipt["impact"]["truncated"] and "仅列部分" in text
    doc = _sample_doc()
    for index in range(MAX_LINKS + 4):
        key = f"panel_{index}_" + "x" * 35
        doc["nodes"].append(node(key, "component", "长名称" * 10, {"params": {"life": {"$ref": field("player", "hp")}}}))
    graph = _graph(doc)
    text, receipt = canvas_catalog(graph, query="player/hp")
    impact = receipt["impact"]
    assert len(text) == receipt["chars"] <= CATALOG_CHARS
    assert 0 < len(impact["links"]) <= MAX_LINKS and 0 < len(impact["checks"]) <= MAX_CHECKS
    assert impact["truncated"] and "仅列部分" in text
    for row in impact["checks"]:
        assert row["check"] in text and (row["target"] in _targets(receipt) or row["target"] == "player/hp")
    hints, limited = canvas_impact(graph, ["player"], {"player": ["hp"]}, None, 150)
    assert limited["truncated"] and sum(len(line) + 1 for line in hints) <= 150
    assert limited["links"] == [{"source": "player/hp", "target": "alarm", "reason": "条件"}]
    assert "panel_" not in "".join(hints) and all(row["target"] == "alarm" for row in limited["checks"])
