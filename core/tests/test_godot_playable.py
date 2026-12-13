import asyncio
import json
from pathlib import Path

import pytest

from ruojing.engines.godot import GodotEngine
from ruojing.skillpacks import pack_skills, read_reference


def test_publication_runs_input_and_rejects_script_errors_after_state_changes(tmp_path):
    engine = GodotEngine({})
    if not engine.executable():
        pytest.skip("requires the Godot 4 executable")
    engine.scaffold(tmp_path, {"name": "Playable check", "dimension": "2d"})
    (tmp_path / "scripts/main.gd").write_text(
        '''extends Node2D
var mode := "title"
func _unhandled_key_input(event: InputEvent) -> void:
    if event is InputEventKey and event.pressed and event.keycode == KEY_ENTER:
        mode = "crew" if mode == "title" else "play"
        var interface: Node = get_node("Interface")
        interface.reset_touch()
''', encoding="utf-8")
    (tmp_path / "scenes/main.tscn").write_text(
        '''[gd_scene load_steps=3 format=3]
[ext_resource type="Script" path="res://scripts/main.gd" id="1"]
[ext_resource type="Script" path="res://scripts/interface.gd" id="2"]
[node name="Main" type="Node2D"]
script = ExtResource("1")
[node name="Interface" type="Node" parent="."]
script = ExtResource("2")
''', encoding="utf-8")
    interface = tmp_path / "scripts/interface.gd"
    interface.write_text("extends Node\n", encoding="utf-8")
    # The missing method cannot be observed before the first player input.
    assert asyncio.run(engine.validate_playable(tmp_path)).ok
    steps = [{"expect": {"property": "mode", "equals": mode}} for mode in ("title", "crew", "play")]
    for step in steps[1:]:
        step["key"] = "Enter"
    (tmp_path / "ruojing-playtest.json").write_text(json.dumps({"steps": steps}), encoding="utf-8")
    bad = asyncio.run(engine.validate_playable(tmp_path))
    assert not bad.ok and "reset_touch" in bad.log
    interface.write_text("extends Node\nfunc reset_touch() -> void:\n    pass\n", encoding="utf-8")
    good = asyncio.run(engine.validate_playable(tmp_path))
    assert good.ok and "mode = play" in good.log


def test_failed_import_blocks_launch_and_uses_a_temporary_player_profile(monkeypatch, tmp_path):
    engine = GodotEngine({"engines.godot_path": __file__})
    (tmp_path / "project.godot").touch()
    profiles = []

    async def failed(command, *, env, timeout):
        assert "--import" in command
        profile = Path(env["APPDATA"])
        assert profile.is_dir() and profile != tmp_path
        profiles.append(profile)
        return 19, "failed reading resource"

    monkeypatch.setattr("ruojing.engines.godot.run_process", failed)
    result = asyncio.run(engine.validate_playable(tmp_path))
    assert not result.ok and "failed reading resource" in result.log
    assert len(profiles) == 1 and not profiles[0].exists()


def test_multiplayer_skill_replays_pickup_and_reconnect(tmp_path):
    engine = GodotEngine({})
    if not engine.executable():
        pytest.skip("requires the Godot 4 executable")
    skill = next(item for item in pack_skills() if item["id"] == "gamedev-godot-multiplayer")
    for reference in skill["references"]:
        if reference.startswith("examples/godot-multiplayer/"):
            (tmp_path / Path(reference).name).write_text(read_reference(skill, reference), encoding="utf-8")

    result = asyncio.run(engine.validate(tmp_path))
    assert result.ok, result.log
    assert result.details["route_check"] == {"passed": 13, "total": 13}
