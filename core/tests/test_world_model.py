import asyncio
import json

from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools.canvas import freeze_canvas_snapshot
from ruojing.world_model import MAX_NODES, WorldGraph, world_focus
from test_canvas import creator, node
from test_canvas_runtime import edge, runtime_doc
from test_canvas_workbench import save


def _report(identity, initial, *states):
    steps = [dict(action=dict(action="key", key="Space", duration_ms=90), observation=dict(state=state))
             for state in states]
    return dict(id=identity, name="攻击", device="desktop", scenario=dict(seed=7, steps=[s["action"] for s in steps]),
                report_url="/report", initial=dict(state=initial), steps=steps)


def test_single_loss_survives_ninety_nine_wins_in_both_graph_and_expert_examples():
    graph = WorldGraph()
    for batch in range(10):
        report = _report(f"r{batch}", dict(phase="playing", x=0))
        for offset in range(10):
            index = batch * 10 + offset
            if offset:
                report["steps"].append(dict(action=dict(action="wait"), observation=dict(state=dict(phase="playing", x=index))))
            report["steps"].append(dict(action=dict(action="key", key="Space", duration_ms=90),
                                        observation=dict(state=dict(phase="lost" if index == 3 else "won", x=index))))
        graph.observe("recorded", report)
    model = graph.finish("revision", None)
    phase = next(link for link in model.links if link.target == "state:phase")
    assert phase.count == 100
    assert {s.after for s in phase.samples} == {"won", "lost"}
    stats = model.action_stats["key:Space"]
    assert stats.attempt_count == 100 and stats.outcome_counts == {"win": 99, "loss": 1}
    loss = next(s for s in stats.samples if s.outcome_type == "loss")
    assert (loss.route, loss.step, loss.duration_ms, loss.context["x"]) == ("r0", 7, 90, 3)
    view = world_focus(model, "state:phase")
    assert {s["after"] for s in view["links"][0]["examples"]} == {"won", "lost"}
    assert view["action_stats"]["key:Space"]["outcome_counts"]["loss"] == 1


def test_large_arrays_do_not_hide_phase_resources_or_asserted_fields():
    from ruojing.world_evidence import state_fields

    enemies = [dict(x=55-i, y=4, hp=1, status="idle") for i in range(53)]
    initial = dict(enemies=enemies, **{f"v{i:02}": i for i in range(57)}, player=dict(x=0, y=0, hp=4),
                   phase="playing", score=0, levelId=1, z=dict(shield=3))
    final = dict(initial, phase="won", score=5, z=dict(shield=2), enemies=[*enemies[:-1], dict(enemies[-1], hp=0)])
    fields = state_fields(dict(state=final))
    assert fields.get("phase") == "won" and fields.get("score") == 5
    assert fields["player.hp"] == 4 and fields["levelId"] == 1
    assert not any(key.startswith("enemies.") for key in fields)
    graph = WorldGraph()
    graph.requirements([dict(id="lock", revision="1", scenario=dict(name="护盾", device="desktop",
                        steps=[dict(action="inspect", expect=dict(path="z.shield", value=2))]))])
    report = _report("battle", initial, final)
    report["scenario"]["steps"][0]["expect"] = dict(path="enemies.52.hp", value=0)
    graph.observe("task", report)
    model = graph.finish("revision", None)
    targets = {edge.target for edge in model.links if edge.kind == "observed"}
    assert targets == {"state:phase", "state:score", "state:z.shield", "state:enemies.52.hp"}
    before, after = model.routes[0].observations
    assert before.step == 0 and after.step == 1 and before.truncated and after.truncated
    assert "v56" in after.dropped_paths and "z.shield" not in after.dropped_paths
    summary = before.collections["enemies"]
    assert summary.count == 53 and summary.states == {"idle": 53}
    assert summary.nearest[0].index == 52 and summary.nearest[0].distance == 5
    assert any("裁剪" in warning for warning in model.warnings)


def test_attempts_include_eight_no_ops_and_two_changes_even_when_multiple_fields_change():
    graph = WorldGraph()
    states = [dict(hp=10-i//5, score=i//5, time=i) for i in range(11)]
    graph.observe("task", _report("attack", *states))
    model = graph.finish("revision", None)
    stats = model.action_stats["key:Space"]
    assert stats.attempt_count == 10 and stats.no_op_count == 8
    assert stats.outcome_counts == {"no_op": 8, "changed": 2}
    assert stats.numeric_deltas["hp"] == {"0": 8, "-1": 2}
    assert {s.outcome_type for s in stats.samples} == {"no_op", "changed"}
    assert [(l.target, l.count) for l in model.links] == [("state:hp", 2), ("state:score", 2)]
    assert not model.routes[0].observations
    assert world_focus(model, "*")["action_stats"]["key:Space"]["no_op_count"] == 8


def test_declared_world_crosses_inputs_rules_parameters_and_tuning_but_not_scheduling(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("世界模型", "web", "2d")["id"]
    url = f"/api/projects/{pid}/world-model"
    assert creator.get(url, headers={"Authorization": ""}).status_code == 401
    assert creator.get(url).json()["nodes"] == []
    params = [dict(id=key, name=key, value=2, min=0, max=4, step=1) for key in ("speed", "reach", "gravity", "delay")]
    store.write_game_file(pid, "tuning.json", json.dumps(dict(version=1, parameters=params)))
    doc = runtime_doc()
    doc["nodes"].extend([
        node("runner", "entity", "跑者", dict(items=[dict(id="pace", label="速度", value=2,
             binding=dict(file="tuning.json", parameter="speed", expected=2))])),
        node("forest", "level", "森林"), node("old", "rule", "停用", dict(enabled=False)),
    ])
    doc["edges"] += [edge("forest", "runner"), edge("runner", "old"), {**edge("runner", "stats"), "kind": "dependency"}]
    canvas_revision = save(creator, pid, doc)
    revision = store.game_revision(pid)
    response = creator.get(url)
    assert response.status_code == 200, response.text
    world = response.json()
    assert world["revision"] == revision == store.game_revision(pid) and world["canvas_revision"] == canvas_revision
    assert not world["routes"] and world["decision"] is None
    assert not any(item["name"] == "停用" for item in world["nodes"])
    links = {(link["source"], link["target"]): link["label"] for link in world["links"]}
    assert links["canvas:forest", "canvas:runner"] == "玩法连线"
    assert links["tuning:speed", "canvas:runner/pace"] == "参数绑定"
    assert links["canvas:controls/jump", "canvas:scoreRule"] == "输入"
    assert links["canvas:scoreRule", "canvas:stats/score"] == "增减"
    assert ("canvas:runner", "canvas:stats") not in links
    assert all(link["count"] == 0 for link in world["links"])


def test_expert_world_focus_uses_frozen_canvas_and_no_extra_read_by_default(creator):
    services = creator.app.state.services
    pid = services.storage.create_project("工具读取", "web", "2d")["id"]
    save(creator, pid, runtime_doc())
    snapshot = freeze_canvas_snapshot(services.storage, pid)
    save(creator, pid, {"nodes": [node("other", "level", "另一张图")]})
    context = ToolContext(services, pid, run_id="run_world", role="designer", state={"canvas_graph": snapshot})

    def read(**args):
        ok, output = asyncio.run(registry.call(context, "read_project", args, ["read_project"]))
        assert ok, output.text
        return json.loads(output.text)

    assert "world_model" not in read()
    result = read(world_focus="跳跃")["world_model"]
    assert result["canvas_revision"] == snapshot["revision"] and result["focus"] == ["canvas:controls/jump"]
    assert any(link["target"] == "canvas:stats/score" for link in result["links"])
    assert all(item["id"] != "canvas:other" for item in result["nodes"])
    assert not read(world_focus="无此字段")["world_model"]["focus"]


def test_transitions_do_not_credit_idle_ticks_reloads_or_different_entities():
    def state(value, actor="Player"):
        return dict(state=dict(level=1, time=value, active=value, entities=[dict(type=actor, pos=dict(x=value))]))

    def row(kind, value, actor="Player", **extra):
        return dict(action=dict(action=kind, key="Space"), observation=state(value, actor), **extra)

    report = dict(id="route", name="移动", device="desktop", scenario={}, report_url="/report", initial=state(5),
                  steps=[row("wait", 0), row("key", False), row("key", 3, "Coin"), row("key", 10, reloaded=True)])
    graph = WorldGraph()
    graph.observe("task", report)
    result = graph.finish("revision", None)
    moves = [link for link in result.links if link.target == "state:entities.0.pos.x" and link.kind == "observed"]
    assert len(moves) == 1 and moves[0].count == 1
    assert moves[0].samples[0].step == 2 and moves[0].samples[0].after is False
    assert not any(item.id == "state:time" for item in result.nodes)
    assert any(item.kind == "level" for item in result.nodes)
    assert world_focus(result, "*")["focus"] == ["key:Space"]


def test_revision_change_during_graph_read_returns_conflict(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("变化的世界", "web", "2d")["id"]

    def change(*args, **kwargs):
        store.write_game_file(pid, "index.html", "<p>新版本</p>")
        return []

    monkeypatch.setattr("ruojing.world_model.world_reports", change)
    response = creator.get(f"/api/projects/{pid}/world-model")
    assert response.status_code == 409 and "已变化" in response.json()["detail"]


def test_one_input_with_two_outcomes_surfaces_only_different_starting_fields():
    graph = WorldGraph()
    for position, outcome in ((1, "lost"), (2, "won")):
        initial = dict(phase="playing", x=position, stage=1, time=position, player="same")
        graph.observe("task", dict(id=outcome, name=outcome, scenario={}, device="desktop", report_url="/report",
            initial=dict(state=initial), steps=[dict(action=dict(action="key", key="ArrowDown", duration_ms=120),
                observation=dict(state={**initial, "phase": outcome}))]))
    result = world_focus(graph.finish("revision", None), "state:phase")
    samples = result["links"][0]["examples"]
    assert [(item["context"], item["after"]) for item in samples] == [({"x": 1}, "lost"), ({"x": 2}, "won")]
    assert all(item["duration_ms"] == 120 for item in samples)


def test_world_limit_never_emits_dangling_links():
    graph = WorldGraph()
    for index in range(MAX_NODES + 50):
        graph.link(graph.state("root"), graph.state(str(index)), "design", "包含")
    model = graph.finish("revision", None)
    assert len(model.nodes) == MAX_NODES and len(model.links) == MAX_NODES - 1
    assert any("上限" in message for message in model.warnings)
