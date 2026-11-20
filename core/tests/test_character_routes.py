"""Tool-independent contracts exercised with real, deliberately simple GLB vertex data."""
import asyncio
import base64
import copy
import json
import struct
import zipfile
from pathlib import Path

import pytest
from fastapi import HTTPException

from test_canvas_generation import creator, node, project, PNG  # noqa: F401
from test_character_workflow import setup, get, change, external, artifacts
from ruojing.character_stages import STAGES, stage_spec
from ruojing.character_workflow import CharacterWorkflows
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.modeling.glb_measurement import Geometry, validate_glb


def character_glb(*, scale=1, rotation=None, weights=True):
    doc = dict(asset=dict(version="2.0"), buffers=[], bufferViews=[], accessors=[],
        scenes=[dict(nodes=[0, 1])], scene=0, nodes=[dict(name="hips"), dict(name="body", mesh=0, skin=0)],
        meshes=[dict(primitives=[dict(attributes={}, mode=4)])], skins=[dict(joints=[0])], animations=[])
    binary = bytearray()
    def accessor(values, shape, width, component=5126):
        binary.extend(b"\0" * (-len(binary) % 4))
        start = len(binary)
        binary.extend(struct.pack("<" + ("f" if component == 5126 else "H")*len(values), *values))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=start, byteLength=len(binary)-start))
        doc["accessors"].append(dict(bufferView=len(doc["bufferViews"])-1, componentType=component, count=len(values)//width, type=shape))
        return len(doc["accessors"])-1
    attrs = doc["meshes"][0]["primitives"][0]["attributes"]
    attrs["POSITION"] = accessor([-.2, 0, 0, .2, 0, 0, 0, 1.7, 0], "VEC3", 3)
    attrs["JOINTS_0"] = accessor([0]*12, "VEC4", 4, 5123)
    attrs["WEIGHTS_0"] = accessor(([1, 0, 0, 0] if weights else [0, 0, 0, 0])*3, "VEC4", 4)
    times = accessor([0, 1], "SCALAR", 1)
    doc["accessors"][times].update(min=[0], max=[1])
    doc["accessors"][attrs["POSITION"]].update(min=[-.2, 0, 0], max=[.2, 1.7, 0])
    poses = accessor([0, 0, 0, 1, 0, .1, 0, (1-.1**2)**.5], "VEC4", 4)
    for name in ("idle", "walk"):
        doc["animations"].append(dict(name=name, samplers=[dict(input=times, output=poses)], channels=[dict(sampler=0, target=dict(node=0, path="rotation"))]))
    if scale != 1 or rotation:
        doc["nodes"].append(dict(name="root", children=[0, 1], scale=[scale]*3, rotation=rotation or [0, 0, 0, 1]))
        doc["scenes"][0]["nodes"] = [2]
    doc["buffers"] = [dict(byteLength=len(binary))]
    return write_glb(doc, bytes(binary))


def route_setup(client, route):
    pid, revision = project(client, [node("character", "model3d", prompt="Tool-independent synthetic character")])
    reference = client.post(f"/api/projects/{pid}/uploads", json=dict(name="reference.png", data=base64.b64encode(PNG).decode())).json()
    endpoint = f"/api/projects/{pid}/canvas/character/character-workflow"
    body = dict(request_id="create-route", expected_canvas_revision=revision, reference_asset_id=reference["id"],
                brief="Tool-independent synthetic character", route=route, candidate_count=1)
    response = client.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    assert client.post(endpoint, json=body).json()["workflow"]["versions"][0]["route"] == route
    return pid, endpoint


def register_model(client, pid, data):
    storage = client.app.state.services.storage
    path = storage.new_asset_path(pid, "model", ".glb", "measured_character")
    path.write_bytes(data)
    return storage.add_asset(pid, "model", path, name="Synthetic measured character", source="isolated_test")


@pytest.mark.parametrize("route", ["quick", "free"])
def test_six_stages_and_zip_without_blender(creator, route, monkeypatch):
    pid, endpoint = route_setup(creator, route)
    svc = creator.app.state.services
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    async def forbidden(*args, **kwargs):
        raise AssertionError("Non-Blender delivery must not invoke Blender")
    monkeypatch.setattr(svc.blender, "call", forbidden)
    model = register_model(creator, pid, character_glb())
    for index, stage in enumerate(STAGES):
        result = artifacts(creator, pid, index, 1)
        result["working_file"] = ""
        result["tool"] = "other"
        if index:
            if index == 1:
                # Candidate slots require two independent assets, even when byte-identical.
                result["outputs"] = [dict(slot=slot, asset_id=register_model(creator, pid, character_glb())["id"]) for slot in ("head", "body")]
            else:
                result["outputs"] = [dict(slot="model", asset_id=model["id"])]
        registered = creator.post(endpoint + "/external", json={**change(creator, endpoint, stage["id"], "external-" + stage["id"]), "result": result})
        assert registered.status_code == 200, stage["id"] + ": " + registered.text
        data = registered.json()
        phase = data["workflow"]["versions"][0]["stages"][index]
        attempt = phase["attempts"][-1]
        assert attempt["tool"] == "other" and attempt["result"]["project_file"] is None
        if index == 5:
            rejected = creator.post(endpoint + "/approve", json={**change(creator, endpoint, stage["id"], "no-check"), "attempt_id": attempt["id"], "checks": stage_spec(stage["id"], route)["checks"]})
            assert rejected.status_code == 409
            checked = creator.post(endpoint + "/validate", json={**change(creator, endpoint, stage["id"], "actual-check"), "attempt_id": attempt["id"]})
            assert checked.status_code == 200, checked.text
            report = checked.json()["workflow"]["versions"][0]["stages"][index]["attempts"][-1]["validation"]
            assert report["status"] == "passed" and report["layers"]["measurement"]["status"] == "passed"
            assert report["layers"]["visual"]["status"] == "manual"
        approved = creator.post(endpoint + "/approve", json={**change(creator, endpoint, stage["id"], "approve-" + stage["id"]),
            "attempt_id": attempt["id"], "checks": stage_spec(stage["id"], route)["checks"],
            "selections": {o["slot"]: o["asset_id"] for o in result["outputs"]} if index == 1 else {}})
        assert approved.status_code == 200, approved.text
    exported = creator.post(endpoint + "/export", json=change(creator, endpoint, "animation", "portable-zip"))
    assert exported.status_code == 200, exported.text
    version = exported.json()["workflow"]["versions"][0]
    path = svc.storage.asset_path(pid, svc.storage.get_asset(pid, version["delivery_package"]["asset_id"]))
    with zipfile.ZipFile(path) as archive:
        assert "character.glb" in archive.namelist() and "character.blend" not in archive.namelist()
        manifest = json.loads(archive.read("character.json"))
        assert manifest["source"] is None and manifest["project_file"] is None
        assert manifest["route"] == route and len(manifest["provenance"]["stages"]) == 6


@pytest.mark.parametrize("scale,rotation,check_id", [(100, None, "height"), (1, [2**-.5, 0, 0, 2**-.5], "height")])
def test_wrong_units_or_up_axis_do_not_pass(tmp_path, scale, rotation, check_id):
    path = tmp_path / "model.glb"
    path.write_bytes(character_glb(scale=scale, rotation=rotation))
    report = validate_glb(path, 1.7, "animation")
    assert report["status"] == "failed"
    assert next(c for c in report["checks"] if c["id"] == check_id)["status"] == "failed"


def test_bounds_are_measured_with_hierarchy_and_skin_and_not_accessor_metadata(tmp_path):
    data = character_glb()
    doc, binary = read_glb(data)
    doc["accessors"][0].update(min=[-999]*3, max=[999]*3)
    doc["nodes"].append(dict(children=[0, 1], translation=[1, .25, 0], scale=[2, 2, 2]))
    doc["scenes"][0]["nodes"] = [2]
    model = Geometry(write_glb(doc, binary)).measure()
    assert model["dimensions_m"][1] == pytest.approx(3.4)
    assert model["min_m"][1] == pytest.approx(.25)


def test_compression_is_unknown_and_zero_weights_and_missing_clips_fail(tmp_path):
    doc, binary = read_glb(character_glb())
    doc["meshes"][0]["primitives"][0]["extensions"] = {"KHR_draco_mesh_compression": {"bufferView": 0, "attributes": {"POSITION": 0}}}
    doc["extensionsUsed"] = ["KHR_draco_mesh_compression"]
    path = tmp_path / "compressed.glb"
    path.write_bytes(write_glb(doc, binary))
    report = validate_glb(path, 1.7, "animation")
    assert report["status"] == "unknown" and report["layers"]["measurement"]["status"] == "unknown"
    path.write_bytes(character_glb(weights=False))
    assert validate_glb(path, 1.7, "animation")["status"] == "failed"
    doc, binary = read_glb(character_glb())
    doc["animations"][1]["name"] = "not-walk"
    path.write_bytes(write_glb(doc, binary))
    report = validate_glb(path, 1.7, "animation")
    assert next(c for c in report["checks"] if c["id"] == "motion_walk")["status"] == "failed"


def test_method_registry_and_local_model_import_are_scoped_and_idempotent(creator, tmp_path):
    pid, endpoint = route_setup(creator, "free")
    response = get(creator, endpoint)
    assert not {"ue", "unity"} & {m["tool"] for m in response["methods"]["rigging"]}
    assert all(m["availability"]["external"]["available"] for m in response["methods"]["materials"] if "external" in m["modes"])
    path = tmp_path / "character.glb"
    path.write_bytes(character_glb())
    url = f"/api/projects/{pid}/imports/local-model"
    body = dict(path=str(path), request_id="local-model")
    first = creator.post(url, json=body)
    assert first.status_code == 200, first.text
    assert creator.post(url, json=body).json()["id"] == first.json()["id"]
    imported_path = creator.app.state.services.storage.asset_path(pid, first.json())
    assert imported_path != path and imported_path.read_bytes() == path.read_bytes()
    path.write_bytes(character_glb(scale=100))
    assert creator.post(url, json=body).status_code == 409
    assert creator.post(url, json={**body, "path": "relative.glb"}).status_code == 400
    text_path = tmp_path / "not-a-model.glb"
    text_path.write_text("arbitrary local content")
    assert creator.post(url, json={**body, "path": str(text_path), "request_id": "bad-file"}).status_code == 400


@pytest.mark.parametrize("malformed", ["primitive", "samplers", "negative_sampler", "target"])
def test_malformed_nested_model_data_returns_failed_report(tmp_path, malformed):
    doc, binary = read_glb(character_glb())
    animation = doc["animations"][0]
    if malformed == "primitive":
        doc["meshes"][0]["primitives"] = ["invalid"]
    elif malformed == "samplers":
        animation["samplers"] = {"0": animation["samplers"][0]}
    elif malformed == "negative_sampler":
        animation["channels"][0]["sampler"] = -1
    else:
        animation["channels"][0]["target"] = None
    path = tmp_path / "malformed.glb"
    path.write_bytes(write_glb(doc, binary))
    assert validate_glb(path, 1.7, "animation")["status"] == "failed"


def test_local_model_import_supports_more_than_the_base64_upload_limit(creator, tmp_path):
    pid, _ = route_setup(creator, "free")
    doc, binary = read_glb(character_glb())
    doc["extras"] = dict(synthetic_padding="x"*(20*1024*1024))
    path = tmp_path / "large.glb"
    path.write_bytes(write_glb(doc, binary))
    response = creator.post(f"/api/projects/{pid}/imports/local-model", json=dict(path=str(path), request_id="large-model"))
    assert response.status_code == 200, response.text
    assert response.json()["meta"]["bytes"] > 20*1024*1024


def test_switching_tools_uses_glb_and_preserves_optional_project(creator):
    from test_character_studio import materials
    pid, endpoint, initial = materials(creator)
    svc = creator.app.state.services
    manager = CharacterWorkflows(svc)
    state = manager.read(pid, "character")
    state["versions"][0]["route"] = "free"
    manager.save(state)
    original = (svc.storage.game_dir(pid) / initial["working_file"]).read_bytes()

    response = creator.post(endpoint + "/edit-copy", json={**change(creator, endpoint, "materials", "other-copy"), "tool": "other"})
    assert response.status_code == 200, response.text
    edit = response.json()["workflow"]["versions"][0]["stages"][2]["edits"][-1]
    assert Path(edit["absolute_path"]).read_bytes()[:4] == b"glTF"
    project = str(Path(edit["input_file"]).with_suffix(".zip")).replace("\\", "/")
    project_path = svc.storage.game_dir(pid) / project
    with zipfile.ZipFile(project_path, "w") as archive:
        archive.writestr("project.txt", "Synthetic external source project")
    result = {**initial, "working_file": "", "tool": "other", "project_file": dict(tool="other", path=project)}
    response = creator.post(endpoint + "/external", json={**change(creator, endpoint, "materials", "other-return"), "method": "other", "edit_id": edit["id"], "result": result})
    assert response.status_code == 200, response.text
    registered = response.json()["workflow"]["versions"][0]["stages"][2]["attempts"][-1]["result"]
    assert registered["project_file"]["tool"] == "other" and not registered["working_file"]

    response = creator.post(endpoint + "/edit-copy", json={**change(creator, endpoint, "materials", "same-tool"), "tool": "other"})
    same = response.json()["workflow"]["versions"][0]["stages"][2]["edits"][-1]
    assert Path(same["absolute_path"]).read_bytes() == project_path.read_bytes()
    response = creator.post(endpoint + "/edit-copy", json={**change(creator, endpoint, "materials", "switch-blender"), "tool": "blender"})
    assert response.status_code == 200, response.text
    blend = response.json()["workflow"]["versions"][0]["stages"][2]["edits"][-1]
    assert Path(blend["absolute_path"]).read_bytes()[:4] == b"glTF"
    assert blend["working_file"].endswith(".blend")
    (svc.storage.game_dir(pid) / blend["working_file"]).write_bytes(original)
    response = creator.post(endpoint + "/external", json={**change(creator, endpoint, "materials", "blend-return"), "method": "blender", "edit_id": blend["id"],
        "result": {**initial, "tool": "blender", "working_file": blend["working_file"]}})
    assert response.status_code == 200, response.text
    assert (svc.storage.game_dir(pid) / initial["working_file"]).read_bytes() == original


def test_direct_vrm_source_is_a_confirmed_glb_and_never_invokes_blender(creator, monkeypatch):
    from test_character_avatar import setup_avatar
    from scripts.avatar_fixture import avatar_fixture
    from ruojing.runtime.tools import ToolContext, ToolFailure
    from ruojing.tools.character_avatar import InspectAvatar, ExportAvatar, inspect_character_avatar, export_character_avatar
    svc = creator.app.state.services
    pid, _ = setup_avatar(creator)
    source, config = avatar_fixture()
    manager = CharacterWorkflows(svc)
    state = manager.read(pid, "character")
    version = state["versions"][0]
    version["route"] = "free"
    asset = register_model(creator, pid, source)
    from ruojing.character_workflow import digest
    frozen = manager.freeze_asset(pid, dict(slot="model", asset_id=asset["id"], sha256=digest(svc.storage.asset_path(pid, asset))), "Confirmed synthetic avatar source")
    phase = next(s for s in version["stages"] if s["id"] == "animation")
    phase["approval"]["outputs"] = [frozen]
    for key in ("working_asset_id", "working_sha256", "project_file"):
        phase["approval"].pop(key, None)
    phase = version["stages"][-1]
    phase["attempts"].append(dict(id="direct-avatar", run_id="direct-run", status="running"))
    manager.save(state)
    meta = dict(node_id="character", version_id=version["id"], stage="avatar", attempt_id="direct-avatar")
    ctx = ToolContext(services=svc, project_id=pid, run_id="direct-run", state=dict(character_stage=meta))
    async def forbidden(*args, **kwargs):
        raise AssertionError("Direct GLB export must not call Blender")
    monkeypatch.setattr(svc.blender, "call", forbidden)
    with pytest.raises(ToolFailure, match="已确认"):
        asyncio.run(inspect_character_avatar(ctx, InspectAvatar(source_asset_id=asset["id"])))
    inspection = asyncio.run(inspect_character_avatar(ctx, InspectAvatar(source_asset_id=frozen["asset_id"])))
    output = asyncio.run(export_character_avatar(ctx, ExportAvatar(source_asset_id=inspection["source_asset_id"], config=config)))
    assert output["working_file"] == "" and output["report"]["expressions"] == ["blink", "aa"]
    origin = svc.storage.asset_path(pid, svc.storage.get_asset(pid, frozen["asset_id"]))
    origin.write_bytes(source + b"changed")
    with pytest.raises(HTTPException) as changed:
        asyncio.run(export_character_avatar(ctx, ExportAvatar(source_asset_id=inspection["source_asset_id"], config=config)))
    assert changed.value.status_code == 409
