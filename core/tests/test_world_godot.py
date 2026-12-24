import json

import pytest

from ruojing.delivery import current_delivery
from ruojing.world_godot import PLAN, _plan
from ruojing.world_model import world_focus, world_model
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
            _plan(store, pid)
    for timing in [dict(hold_frames=True), dict(wait_frames="1"), dict(wait_frames=301), dict(hold_frames=0)]:
        store.write_game_file(pid, PLAN, json.dumps(dict(steps=[dict(key="Enter", **timing,
                                                                     expect=dict(property="score", equals=1))])))
        with pytest.raises(ValueError, match="帧"):
            _plan(store, pid)
    web = store.create_project("非原生", "web", "2d")["id"]
    assert creator.post(base.replace(pid, web), json=dict(expected_revision=store.game_revision(web))).status_code == 400
