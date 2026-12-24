"""Checks for information loss between raw observations, the graph and replay."""
from ruojing.playtest_branches import _compare, _trace
from ruojing.world_model import WorldGraph, world_focus
from ruojing.world_state import read_state, state_signature
from test_play_lab import key, trial


def test_deep_resources_and_pinned_paths_survive_extra_field_limits_and_reordering():
    extras = {f"item{i:02}": i for i in range(60)}
    nested = dict(scene=dict(team=dict(leader=dict(stats=dict(hp=4, note="seen")))))
    state = dict(**extras, **nested, phase="playing", level=2, time=100)
    required = {"item59", "scene.team.leader.stats.note"}
    first = read_state(dict(state=state), required)
    second = read_state(dict(state=dict(reversed(list(state.items())))), required)
    assert first == second
    assert first.fields["scene.team.leader.stats.hp"] == 4
    assert first.fields["scene.team.leader.stats.note"] == "seen"
    assert first.fields["item59"] == 59 and first.fields["phase"] == "playing"
    assert first.truncated and "item58" in first.dropped_paths
    assert "item59" not in first.dropped_paths and "time" not in first.fields


def test_hidden_collection_change_is_neither_idle_nor_a_repeatable_replay():
    start = dict(phase="playing", bullets=[dict(x=index, y=2) for index in range(60)])
    end = dict(start, bullets=[*start["bullets"][:-1], dict(x=62, y=2)])
    left = trial(1, [key("Space")], [start, start])
    right = trial(2, [key("Space")], [start, end])
    assert left.states == right.states and left.state_keys != right.state_keys
    assert left.signals() and not right.signals()
    reports = [dict(t.report, name="发射", screenshots=[]) for t in (left, right)]
    traces = [_trace(report, [0], 0) for report in reports]
    assert _compare(reports, traces, 0, 0)[:2] == ("changed", 0)
    graph = WorldGraph()
    for report in reports:
        graph.observe("task", report)
    model = graph.finish("rev", None)
    assert model.action_stats["key:Space"].outcome_counts == {"no_op": 1, "changed": 1}
    assert not model.links
    assert all(o.truncated and "bullets.*" in o.dropped_paths for route in model.routes for o in route.observations)
    view = world_focus(model, "key:Space")
    assert view["truncated"] and view["clipped_steps"] == 4
    assert view["clipping_examples"][0]["dropped_paths"] == ["bullets.*"]
    assert [s["outcome_type"] for s in view["action_stats"]["key:Space"]["representatives"]] == ["no_op", "changed"]


def test_branch_compares_null_and_missing_alongside_an_observable_field():
    opening = dict(phase="playing")
    final = dict(phase="won")
    reports = [dict(trial(i, [key("Space")], [opening, state]).report, screenshots=[])
               for i, state in enumerate([final, dict(final, target=None)])]
    traces = [_trace(report, [0], 0) for report in reports]
    assert _compare(reports, traces, 0, 0)[:2] == ("changed", 0)


def test_uncertain_inputs_never_count_as_no_ops_and_idle_waits_are_excluded():
    start = dict(phase="playing", hp=4)
    report = dict(trial(3, [key("Space")] * 5, [start] * 6).report, name="按键")
    report["steps"][0]["reloaded"] = True
    report["steps"][1]["observation"] = dict(state=None, stateError="观测状态超过 8000 字符")
    report["steps"][3]["action"] = dict(action="wait")
    report["steps"][4]["action"] = dict(action="wait", hold=["KeyA"])
    graph = WorldGraph()
    graph.observe("task", report)
    model = graph.finish("rev", None)
    assert model.action_stats["key:Space"].outcome_counts == {"unknown": 3}
    assert model.action_stats["key:Space"].numeric_deltas == {}
    assert model.action_stats["hold:KeyA"].outcome_counts == {"no_op": 1}
    assert world_focus(model, "hold:KeyA")["action_stats"]["hold:KeyA"]["attempt_count"] == 1
    clipped, = model.routes[0].observations
    assert clipped.step == 2 and clipped.truncated and clipped.dropped_paths == ["$"]


def test_asserting_one_event_field_does_not_turn_unrelated_clock_noise_into_a_change():
    first = dict(state=dict(phase="playing", events=[dict(type="hit", time=1)]))
    second = dict(state=dict(phase="playing", events=[dict(type="hit", time=2)]))
    assert state_signature(first, {"events.0.type"}) == state_signature(second, {"events.0.type"})
    assert state_signature(first, {"events.0.time"}) != state_signature(second, {"events.0.time"})


def test_dsl_player_stays_selectable_in_a_summarized_scene_and_anchors_distances():
    player = dict(type="Player", id="runner", pos=dict(x=3, y=4, z=0), hp=5)
    coins = [dict(type="Coin", pos=dict(x=3, y=5+i)) for i in range(12)]
    start = dict(entities=[*coins, player], **{f"a{i}": i for i in range(60)})
    end = dict(start, entities=[*coins, dict(player, pos=dict(x=4, y=4, z=0))])
    reading = read_state(dict(state=start))
    assert reading.fields["entities.12.type"] == "Player"
    assert reading.fields["entities.12.id"] == "runner"
    assert reading.fields["entities.12.hp"] == 5
    assert reading.collections["entities"].count == 13
    assert [p.distance for p in reading.collections["entities"].nearest] == [1, 2, 3]
    graph = WorldGraph()
    graph.observe("recorded", dict(trial(4, [key("ArrowRight")], [start, end]).report, name="移动"))
    model = graph.finish("rev", None)
    assert any(link.source == "entity:Player" and link.target == "state:entities.12.pos.x" for link in model.links)
    assert any(link.source == "key:ArrowRight" and link.target == "state:entities.12.pos.x" for link in model.links)


def test_idless_dsl_player_type_is_navigable_without_inferring_instance_deltas():
    coins = [dict(type="Coin", pos=dict(x=i, y=0)) for i in range(6)]
    states = [dict(entities=[*coins, dict(type="Player", hp=5-i, pos=dict(x=i, y=1))]) for i in range(2)]
    graph = WorldGraph()
    graph.observe("recorded", dict(trial(4, [key("ArrowRight")], states).report, name="移动"))
    model = graph.finish("rev", None)
    links = [link for link in model.links if link.target == "state:entities.6.pos.x"]
    assert {link.source for link in links} == {"entity:Player", "key:ArrowRight"}
    assert all("身份未核对" in link.label for link in links)
    assert model.action_stats["key:ArrowRight"].numeric_deltas == {}


def test_resource_distribution_does_not_infer_hits_from_animation_or_entity_replacement():
    states = [dict(swing=i, entities=[dict(type="Enemy", id=1, hp=10-i//5)]) for i in range(11)]
    states.append(dict(swing=11, entities=[dict(type="Enemy", id=2, hp=100)]))
    report = dict(trial(5, [key("Space")] * 11, states).report, name="攻击")
    graph = WorldGraph()
    graph.observe("task", report)
    stats = graph.finish("rev", None).action_stats["key:Space"]
    assert stats.attempt_count == 11 and stats.no_op_count == 0
    assert stats.outcome_counts == {"changed": 10, "boundary": 1}
    assert stats.numeric_deltas["entities.0.hp"] == {"0": 8, "-1": 2}


def test_ambiguous_or_replaced_entities_cannot_be_credited_with_damage():
    for ids in [({}, {}), ({"id": 1}, {"id": 1}), ({"id": 0}, {"id": False}), ({"id": "1"}, {"id": 1})]:
        enemies = [dict(type="Enemy", hp=hp, **identity) for hp, identity in zip([10, 5], ids)]
        initial, end = dict(entities=enemies), dict(entities=enemies[::-1])
        graph = WorldGraph()
        graph.observe("task", dict(trial(6, [key("Space")], [initial, end]).report, name="换位"))
        model = graph.finish("rev", None)
        assert not model.action_stats["key:Space"].numeric_deltas
        assert not any(link.kind == "observed" and link.target.endswith(".hp") for link in model.links)


def test_duplicate_identity_outside_projected_collection_blocks_attribution():
    enemy = dict(type="Enemy", id="same", hp=10)
    opening = dict(entities=[enemy, *[dict(type="Coin") for _ in range(5)], enemy])
    end = dict(entities=[dict(enemy, hp=9), *opening["entities"][1:]])
    graph = WorldGraph()
    graph.required.add("entities.0.hp")
    graph.observe("task", dict(trial(7, [key("Space")], [opening, end]).report, name="同名"))
    assert not graph.finish("rev", None).action_stats["key:Space"].numeric_deltas


def test_conflicting_endings_are_unknown_and_legacy_locks_remain_unchanged():
    graph = WorldGraph()
    expected = dict(area="ending", path="result", value="win")
    scenario = dict(name="结局", device="desktop", steps=[dict(action="inspect", expect=expected)])
    graph.requirements([dict(id="lock", revision=1, scenario=scenario)])
    states = [dict(phase="playing"), dict(phase="won", outcome="lost")]
    graph.observe("task", dict(trial(8, [key("Space")], states).report, name="相反结局"))
    model = graph.finish("rev", None)
    assert model.action_stats["key:Space"].outcome_counts == {"unknown": 1}
    assert any("复核结算阶段" in warning for warning in model.warnings)
    assert expected == dict(area="ending", path="result", value="win")


def test_replay_checks_asserted_clock_but_not_sibling_timestamps():
    from ruojing.playtesting import Expectation

    step = key("Space")
    step.expect = Expectation(area="progress", path="events.0.tick", value=1)
    start = dict(phase="playing")
    def signature(tick, clock):
        state = dict(phase="won", events=[dict(tick=tick, time=clock)])
        return trial(9, [step], [start, state]).state_key(1)

    assert signature(1, 2) == signature(1, 3) != signature(2, 3)
