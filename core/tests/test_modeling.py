import asyncio

import pytest
from pydantic import ValidationError

from ruojing.modeling.spec import ModelSpec

CHEST = {"title": "宝箱", "description": "木质宝箱",
         "materials": [{"id": "wood", "color": [0.55, 0.33, 0.15]}, {"id": "gold", "color": [0.95, 0.75, 0.2], "metallic": 1}],
         "parts": [{"id": "body", "shape": "box", "size": [1, 0.6, 0.5], "position": [0, 0, 0.25], "material": "wood"},
                   {"id": "lock", "shape": "box", "size": [0.12, 0.04, 0.15], "position": [0, -0.31, 0.4], "material": "gold"},
                   {"id": "hole", "shape": "cylinder", "size": [0.04, 0.04, 0.2], "position": [0, -0.33, 0.4],
                    "rotation": [1.5708, 0, 0], "cutter": True}]}


def test_spec_validates_references():
    ModelSpec.model_validate(CHEST)
    with pytest.raises(ValidationError, match="不存在的材质"):
        ModelSpec.model_validate(dict(CHEST, parts=[dict(CHEST["parts"][0], material="steel")]))
    with pytest.raises(ValidationError, match="cutter"):
        ModelSpec.model_validate(dict(CHEST, parts=[dict(CHEST["parts"][0], cut_by=["lock"])] + CHEST["parts"][1:]))


def test_blender_builds_game_ready_glb(services):
    svc = services(lambda m, t: None)
    if not svc.blender.executable():
        pytest.skip("Blender not installed")
    project = svc.storage.create_project("m", "godot", "3d")
    floating = {"id": "orb", "shape": "sphere", "size": [0.2, 0.2, 0.2], "position": [0, 0, 2], "material": "gold"}
    spec = ModelSpec.model_validate(dict(CHEST, parts=[dict(CHEST["parts"][0], cut_by=["hole"]), *CHEST["parts"][1:], floating]))
    asset = asyncio.run(svc.build_parametric(project["id"], spec, "chest"))
    report = asset["meta"]["geometry_report"]
    assert report["hard"] and report["issues"][0]["parts"] == ["orb"]
    assert asset["url"].endswith(".glb") and svc.storage.asset_path(project["id"], asset).read_bytes()[:4] == b"glTF"
    assert asset["preview_url"].endswith("perspective.png")
    assert asset["meta"]["stats"]["triangles"] > 0
    reference = svc.import_asset(project["id"], asset["id"])
    assert reference.startswith("res://assets/") and reference.endswith(".glb")
