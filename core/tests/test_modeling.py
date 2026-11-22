import asyncio
import json
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from ruojing.modeling.spec import ModelSpec
from ruojing.modeling.gltf import write_glb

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
    glb_path = svc.storage.asset_path(project["id"], asset)
    assert asset["url"].endswith(".glb") and glb_path.read_bytes()[:4] == b"glTF"
    assert asset["preview_url"].endswith("perspective.png")
    assert asset["meta"]["stats"]["triangles"] > 0
    view_dir = glb_path.with_name(glb_path.stem + "_views")
    assert (view_dir / "perspective.png").is_file()
    assert {path.name for path in view_dir.glob("*.png")} == {"perspective.png"}
    with Image.open(view_dir / "perspective.png") as preview:
        assert preview.format == "PNG" and preview.size == (384, 384)
    validation = json.loads(glb_path.with_name(glb_path.stem + "_validation.json").read_text("utf-8"))
    assert validation["source"] == "parametric" and validation["deterministic"] is True
    assert validation["external_assets"] in (0, None) and validation["seed"] is None
    assert validation["external_asset_uris"] == []
    assert validation["checks"]["geometry"]["status"] == "failed"
    assert validation["checks"]["preview"]["status"] == "passed"
    assert validation["checks"]["glb_container"]["status"] == "passed"
    if validation["external_assets"] is None:
        assert validation["unverified_extensions"]
        assert validation["checks"]["external_assets"]["status"] == "unknown"
    assert [issue["kind"] for issue in validation["errors"]] == ["floating"]
    assert int(validation["stats"]["blender_version"].split(".")[0]) >= 4
    assert asset["meta"]["validation_report"]["url"].endswith("_validation.json")
    reference = svc.import_asset(project["id"], asset["id"])
    assert reference.startswith("res://assets/") and reference.endswith(".glb")
    # The default worker operation still renders all review angles after a quick preview.
    reviewed = asyncio.run(svc.blender.call("views", path=str(glb_path),
                                            out_dir=str(view_dir / "review"), px=128))
    assert set(reviewed["views"]) == {"front", "side", "top", "perspective"}
    for name, path in reviewed["views"].items():
        with Image.open(path) as rendered:
            assert rendered.format == "PNG" and rendered.size == (128, 128)
        assert reviewed["render_manifest"]["views"][name]["resolution"] == [128, 128]


@pytest.mark.parametrize("preview_outcome", ["ready", "render_failed", "missing_file"])
def test_parametric_tool_returns_fast_preview_and_defaults_name(services, monkeypatch, preview_outcome):
    from ruojing.modeling.blender import BlenderError
    from ruojing.runtime.tools import ToolContext, registry

    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("未命名模型", "web", "3d")["id"]
    calls = []

    async def render(operation, **arguments):
        calls.append((operation, arguments))
        if operation == "model":
            Path(arguments["out_glb"]).write_bytes(write_glb({"asset": {"version": "2.0"}}, None))
            Path(arguments["out_blend"]).write_bytes(b"BLENDER")
            return {"geometry_report": {"hard": False, "issues": []}, "stats": {"triangles": 12}}
        assert operation == "views"
        if preview_outcome == "render_failed":
            raise BlenderError("受控预览渲染失败")
        if preview_outcome == "missing_file":
            return {"views": {}}
        out_dir = Path(arguments["out_dir"])
        out_dir.mkdir(parents=True, exist_ok=True)
        Image.new("RGB", (384, 384), "blue").save(out_dir / "perspective.png")
        return {"views": {"perspective": str(out_dir / "perspective.png")}}

    monkeypatch.setattr(svc.blender, "executable", lambda: "fixture-blender")
    monkeypatch.setattr(svc.blender, "call", render)
    ctx = ToolContext(svc, pid, role="modeler")
    ok, output = asyncio.run(registry.call(ctx, "build_parametric_model", {"spec": CHEST},
                                           ["build_parametric_model"]))
    assert ok, output.text
    payload = json.loads(output.text)
    if preview_outcome == "ready":
        assert payload["preview_url"].endswith("perspective.png")
        assert payload["preview_url"] in output.artifacts
        assert "preview_warning" not in payload
    else:
        assert payload["preview_url"] is None
        assert "尚未完成视觉评审" in payload["preview_warning"]
        assert output.artifacts == [payload["asset_id"]]
    assert payload["validation_report_url"].endswith("_validation.json")
    asset = svc.storage.get_asset(pid, payload["asset_id"])
    assert asset["name"] == CHEST["title"]
    assert asset["preview_url"] == payload["preview_url"]
    assert ctx.state["blender_artifacts"] == [asset["id"]]
    assert output.usage == {"models": 1}
    glb_path = svc.storage.asset_path(pid, asset)
    validation = json.loads(glb_path.with_name(glb_path.stem + "_validation.json").read_text("utf-8"))
    assert validation["errors"] == [] and validation["external_assets"] == 0
    assert validation["checks"]["preview"]["status"] == ("passed" if preview_outcome == "ready" else "failed")
    assert validation["checks"]["geometry"]["status"] == "passed"
    assert [operation for operation, _ in calls] == ["model", "views"]
    assert calls[1][1]["px"] == 384
    assert calls[1][1]["names"] == ["perspective"]


def test_parametric_build_failure_does_not_publish_a_preview(services, monkeypatch):
    from ruojing.modeling.blender import BlenderError
    from ruojing.runtime.tools import ToolContext, registry

    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("构建失败", "web", "3d")["id"]
    calls = []

    async def fail(operation, **arguments):
        calls.append(operation)
        raise BlenderError("受控模型构建失败", error_code="BLENDER_EXECUTION_FAILED")

    monkeypatch.setattr(svc.blender, "executable", lambda: "fixture-blender")
    monkeypatch.setattr(svc.blender, "call", fail)
    ctx = ToolContext(svc, pid, role="modeler")
    ok, output = asyncio.run(registry.call(ctx, "build_parametric_model", {"spec": CHEST},
                                           ["build_parametric_model"]))
    assert not ok and "受控模型构建失败" in output.text
    assert calls == ["model"]
    assert not svc.storage.list_assets(pid)
    assert not output.artifacts and not ctx.state.get("blender_artifacts")
