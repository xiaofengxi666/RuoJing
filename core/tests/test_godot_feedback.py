import base64
import json
import subprocess
import shutil
from pathlib import Path

import pytest

from conftest import creator_client
from ruojing.engines.godot import GodotEngine

TEMPLATE = "tpl_00000000a31e"
PROBE = Path(__file__).with_name("fixtures") / "godot_shield_probe.gd"


def test_gameplay_feedback_across_frame_rates(tmp_path):
    exe = GodotEngine({}).executable()
    if not exe:
        pytest.skip("requires Godot")
    source = Path(__file__).parents[1] / "ruojing/game_starters" / TEMPLATE / "game"
    game = tmp_path / "game"
    shutil.copytree(source, game)
    args = [exe, "--headless", "--path", str(game)]
    subprocess.run([*args, "--import"], check=True, capture_output=True, timeout=60)
    for hz in (30, 60, 120):
        result = subprocess.run([*args, "--fixed-fps", str(hz), "--script", str(PROBE.with_name("godot_feel_probe.gd")),
                                 "--quit-after", "400"], capture_output=True, encoding="utf-8", errors="replace", timeout=45)
        assert result.returncode == 0 and "FEEL_PROBE=" in result.stdout, result.stdout + result.stderr
        print(hz, next(line for line in result.stdout.splitlines() if line.startswith("FEEL_PROBE=")))


def test_author_apply_swap_and_replay(tmp_path, monkeypatch):
    exe = GodotEngine({}).executable()
    if not exe:
        pytest.skip("requires Godot")
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        remix = client.post(f"/api/templates/{TEMPLATE}/remix", json={"name": "护盾试装"})
        assert remix.status_code == 201, remix.text
        pid = remix.json()["project"]["id"]
        root = f"/api/projects/{pid}"
        store = client.app.state.services.storage
        game = store.game_dir(pid)
        sheet = json.loads((game / "feedback/shield.json").read_bytes())
        for field in ("source", "image"):
            sheet.pop(field)
        png = base64.b64encode((game / "feedback/shield.png").read_bytes()).decode()
        slot = client.get(root + "/godot-feedback").json()
        assert slot["available"]
        legacy = {key: value for key, value in sheet.items() if key != "feedback"}
        previous = client.post(root + "/uploads", json=dict(name="old.png", data=png, pixel_effect=legacy))
        assert previous.status_code == 200 and "feedback" not in previous.json()["meta"]["pixel_effect"]
        for invalid in (previous.json()["id"], "removed"):
            response = client.post(root + "/godot-feedback", json=dict(expected_revision=slot["revision"], asset_id=invalid))
            assert response.status_code == 409 and store.game_revision(pid) == slot["revision"]
        swap = client.post(root + "/godot-slots", json=dict(expected_revision=slot["revision"],
                           slot="scout", asset_id="kaykit-mage")).json()
        assert swap["ok"], swap["log"]
        for sound, shake in (("metal", 0.21), ("silent", 0)):
            sheet["feedback"].update(event="wave_blocked", attachment="ShieldHand", sound=sound,
                                     volume_db=-14, camera_shake=shake)
            asset = client.post(root + "/uploads", json=dict(name="shield.png", data=png, pixel_effect=sheet))
            assert asset.status_code == 200, asset.text
            body = dict(expected_revision=slot["revision"], asset_id=asset.json()["id"])
            if sound == "metal":
                assert client.post(root + "/godot-feedback", json=body).status_code == 409
                body["expected_revision"] = swap["revision"]
            applied = client.post(root + "/godot-feedback", json=body)
            assert applied.status_code == 200, applied.text
            slot = applied.json()
            assert json.loads((game / "feedback/shield.json").read_bytes())["feedback"] == sheet["feedback"]
            for flags in (["--import"], ["--max-fps", "60", "--script", str(PROBE), "--quit-after", "900"]):
                result = subprocess.run([exe, "--headless", "--path", str(game), *flags], capture_output=True,
                                        text=True, encoding="utf-8", errors="replace", timeout=60)
                assert result.returncode == 0, result.stdout + result.stderr
            observation = json.loads(next(v.removeprefix("SHIELD_PROBE=") for v in result.stdout.splitlines()
                                          if v.startswith("SHIELD_PROBE=")))
            assert observation["model_sha256"] == swap["sha256"]
            assert observation["failures"] == [] and observation["hits"] == 3
            assert observation["single_hit_voices"] == int(sound != "silent")
            slot = client.get(root + "/godot-feedback").json()
