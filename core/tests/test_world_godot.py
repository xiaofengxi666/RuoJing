import json

import pytest

from ruojing.delivery import current_delivery
from ruojing.world.godot import PLAN, GodotRoute, GodotStep, _comparison, _routes, _seal
from ruojing.world.model import world_focus, world_model
from test_canvas import creator


def _project(creator):
    svc = creator.app.state.services
    store = svc.storage
    pid = store.create_project("原生测试", "godot", "2d")["id"]
    svc.ensure_scaffold(pid)
    store.write_game_file(pid, "scripts/main.gd", """extends Node2D
var score := 0
func _unhandled_key_input(event: InputEvent) -> void:
    if event is InputEventKey and event.pressed and event.keycode == KEY_ENTER:
        score += 1
""")
    steps = [dict(expect=dict(property="score", equals=0)),
             dict(key="Enter", hold_frames=2, wait_frames=1, expect=dict(property="score", equals=1))]
    store.write_game_file(pid, PLAN, json.dumps(dict(steps=steps)))
    return svc, store, pid


def test_native_logic_is_a_separate_revision_bound_observation(creator):
    svc, store, pid = _project(creator)
    if not svc.engines["godot"].executable():
        pytest.skip("requires Godot 4")
    base = f"/api/projects/{pid}/world-model"
    rev = store.game_revision(pid, verify_content=True)
    delivery = current_delivery(store, pid)
    assert creator.get(base).json()["native_available"]
    response = creator.post(base + "/godot", json=dict(expected_revision=rev))
    assert response.status_code == 200, response.text
    native = response.json()
    assert native["scope"] == "native_logic" and native["engine_version"].startswith("4.")
    assert native["alternatives"] == []
    assert native["fps"] == 60 and len(native["report_sha"]) == 64
    row = native["steps"][1]
    assert (row["step"], row["before"], row["after"]) == (2, 0, 1)
    assert row["end_frame"] > row["start_frame"] >= native["steps"][0]["end_frame"]
    model = world_model(store, pid)
    assert not model.routes and not model.action_stats and model.native.report_sha == native["report_sha"]
    assert any(link.target == "godot:state:.:score" for link in model.links)
    assert world_focus(model, "*")["native_logic"]["steps"] == 2
    assert not store.baselines.regression_items(pid) and current_delivery(store, pid) == delivery
    assert store.game_revision(pid, verify_content=True) == rev
    path = store.project_dir(pid) / "runtime/world-godot.json"
    raw = path.read_bytes()
    path.write_bytes(raw.replace(b'"report_sha": "', b'"report_sha": "7'))
    assert creator.get(base).json()["native"] is None
    path.write_bytes(raw)
    store.write_game_file(pid, "scripts/main.gd", "extends Node2D\n")
    assert creator.get(base).json()["native"] is None
    assert creator.post(base + "/godot", json=dict(expected_revision=rev)).status_code == 409


def test_arbitrary_property_paths_cannot_be_requested(creator):
    _, store, pid = _project(creator)
    rev = store.game_revision(pid)
    base = f"/api/projects/{pid}/world-model/godot"
    assert creator.post(base, json=dict(expected_revision=rev, property="score")).status_code == 422
    assert creator.post(base, json=dict(expected_revision=rev), headers={"Authorization": ""}).status_code == 401
    for node, prop in [("../Hidden", "hp"), ("/root", "hp"), (".", "_private"), (".", "script"), (".", "a.b")]:
        store.write_game_file(pid, PLAN, json.dumps(dict(steps=[dict(expect=dict(node=node, property=prop, equals=1))])))
        with pytest.raises(ValueError):
            _routes(store, pid)
    for timing in [dict(hold_frames=True), dict(wait_frames="1"), dict(wait_frames=301), dict(hold_frames=0)]:
        store.write_game_file(pid, PLAN, json.dumps(dict(steps=[dict(key="Enter", **timing,
                                                                     expect=dict(property="score", equals=1))])))
        with pytest.raises(ValueError, match="帧"):
            _routes(store, pid)
    web = store.create_project("非原生", "web", "2d")["id"]
    assert creator.post(base.replace(pid, web), json=dict(expected_revision=store.game_revision(web))).status_code == 400


def _routes_project(creator):
    svc, store, pid = _project(creator)
    read = dict(expect=dict(property="score", equals=0))
    press = dict(key="Enter", hold_frames=2, wait_frames=1, expect=dict(property="score", equals=1))
    plan = dict(steps=[read, press], alternatives=[
        dict(name="等待", steps=[read, dict(wait_frames=3, **read)]),
        dict(name="按键后停留", steps=[read, press, dict(wait_frames=2, expect=press["expect"])]),
    ])
    store.write_game_file(pid, PLAN, json.dumps(plan))
    return svc, store, pid, plan


def test_native_comparison_requires_matching_targets_and_distinguishes_booleans():
    step = GodotStep(step=1, action="等待", node=".", property="score", before=0, after=1,
                     start_frame=0, end_frame=1)
    route = GodotRoute(revision="r", engine_version="4", build_sha="build", scenario_sha="scenario",
                       runner_sha="runner", report_sha="report", scene="main", steps=[step])
    for changes in ({"property": "time"}, {"node": "Other"}):
        other = route.model_copy(update={"steps": [step.model_copy(update=changes)]})
        comparison = _comparison(route, other, "等待")
        assert comparison.comparable_steps == 0 and comparison.first_difference is None
    boolean = route.model_copy(update={"steps": [step.model_copy(update={"after": True})]})
    assert _comparison(route, boolean, "等待").first_difference == 1
    for change in ({"scene": "other"}, {"engine_version": "different"}):
        with pytest.raises(ValueError):
            _comparison(route, route.model_copy(update=change), "等待")


def test_compare_native_routes_in_independent_scenes_and_verify_all_receipts(creator):
    svc, store, pid, plan = _routes_project(creator)
    if not svc.engines["godot"].executable():
        pytest.skip("requires Godot 4")
    revision = store.game_revision(pid, verify_content=True)
    base = f"/api/projects/{pid}/world-model"
    response = creator.post(base + "/godot", json=dict(expected_revision=revision))
    assert response.status_code == 200, response.text
    result = response.json()
    wait, press = result["alternatives"]
    assert (wait["name"], wait["comparable_steps"], wait["first_difference"]) == ("等待", 2, 2)
    assert wait["steps"][1]["after"] == 0 and result["steps"][1]["after"] == 1
    assert press["first_difference"] is None and press["comparable_steps"] == 2
    assert press["steps"][2]["after"] == 1
    assert len({r["scenario_sha"] for r in (result, wait, press)}) == 3
    assert json.loads(store.read_game_bytes_snapshot(pid, PLAN)[0]) == plan
    assert store.game_revision(pid, verify_content=True) == revision
    graph = creator.get(base).json()
    assert graph["native"] == result and graph["routes"] == [] and graph["action_stats"] == {}
    assert any(edge["source"] == "godot:alt:1:step:2" for edge in graph["links"])
    assert not store.baselines.regression_items(pid)
    path = store.project_dir(pid) / "runtime/world-godot.json"
    receipt = json.loads(path.read_bytes())
    receipt.pop("checksum")
    receipt["alternatives"].reverse()
    path.write_text(json.dumps(dict(receipt, checksum=_seal(receipt))), encoding="utf-8")
    assert creator.get(base).json()["native"] is None


def test_native_route_failure_never_publishes_partial_results(creator):
    svc, store, pid, plan = _routes_project(creator)
    if not svc.engines["godot"].executable():
        pytest.skip("requires Godot 4")
    plan["alternatives"][0]["steps"][1]["expect"] = dict(property="score", equals=42)
    store.write_game_file(pid, PLAN, json.dumps(plan))
    rev = store.game_revision(pid)
    response = creator.post(f"/api/projects/{pid}/world-model/godot", json=dict(expected_revision=rev))
    assert response.status_code == 400 and "等待" in response.text
    assert not (store.project_dir(pid) / "runtime/world-godot.json").exists()
    assert store.game_revision(pid, verify_content=True) == rev


def test_alternatives_are_bounded_and_checked_before_start(creator):
    _, store, pid, plan = _routes_project(creator)
    valid = plan["alternatives"][0]
    for bad in [None, {}, [valid] * 3, [valid, valid], [dict(valid, name=" 主路线 ")],
                [dict(valid, name="")], [dict(valid, steps=[])], [dict(valid, steps=valid["steps"] * 33)],
                [dict(valid, steps=[dict(expect=dict(node="../Outside", property="score", equals=0))])]]:
        store.write_game_file(pid, PLAN, json.dumps(dict(plan, alternatives=bad)))
        with pytest.raises(ValueError):
            _routes(store, pid)
