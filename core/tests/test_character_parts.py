"""Disjoint edits and real intersection checks for imported static character parts."""
import base64
from pathlib import Path

import pytest

from ruojing.character_stages import stage_spec
from ruojing.character_workflow import CharacterWorkflows
from ruojing.modeling.glb_measurement import Geometry
from ruojing.modeling.glb_parts import prepare_parts
from scripts.character_workflow_fixture import layered_fixture, skinned_fixture
from test_canvas_generation import PNG, creator, node, project  # noqa: F401
from test_character_routes import register_model
from test_character_workflow import change, get


def start(client):
    pid, revision = project(client, [node("character", "model3d", prompt="分件装配样例")])
    source = register_model(client, pid, layered_fixture())["id"]
    endpoint = f"/api/projects/{pid}/canvas/character/character-workflow"
    body = dict(request_id="create-parts", expected_canvas_revision=revision, source_model_id=source, brief="分件装配样例")
    response = client.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    assert client.post(endpoint, json=body).json() == response.json()
    return pid, endpoint, source


def latest_model(data):
    version = next(v for v in data["workflow"]["versions"] if v["id"] == data["workflow"]["active_version_id"])
    phase = version["stages"][0]
    attempt = phase["attempts"][-1]
    output = attempt["result"]["outputs"][0]
    return version, attempt, next(a for a in data["assets"] if a["id"] == output["asset_id"])


def payload(client, endpoint, asset, request, **updates):
    rows = {part["name"]: part for part in asset["meta"]["character_parts"]}
    records = [{**{key: rows[name][key] for key in ("id", "role", "covers")}, **values} for name, values in updates.items()]
    return {**change(client, endpoint, "materials", request), "source_asset_id": asset["id"], "parts": records}


def test_parts_edit_preserves_nested_body_and_supports_approval_and_fork(creator):
    pid, endpoint, source = start(creator)
    version, original, asset = latest_model(get(creator, endpoint))
    assert [phase["id"] for phase in version["stages"]] == ["materials", "proportions", "rigging", "animation"]
    assert version["route"] == "free" and version["reference_asset_id"] is None
    parts = {part["name"]: part for part in asset["meta"]["character_parts"]}
    assert parts["Coat"]["id"] == "node:1" and parts["Coat"]["node"] != 1
    transform = dict(offset=[.1, .02, -.05], rotation=[20, -30, 40], scale=1.12)
    data = payload(creator, endpoint, asset, "adjust-parts", Base=dict(role="body"),
                   Coat=dict(role="outer", covers=parts["Base"]["id"], transform=transform))
    response = creator.post(endpoint + "/parts", json=data)
    assert response.status_code == 200, response.text
    assert creator.post(endpoint + "/parts", json=data).json() == response.json()
    _, saved, changed = latest_model(response.json())
    assert saved["comparison_asset_id"] == original["result"]["outputs"][0]["asset_id"]
    storage = creator.app.state.services.storage
    source_path = storage.asset_path(pid, storage.get_asset(pid, source))
    assert source_path.read_bytes() == layered_fixture()
    before = Geometry(storage.asset_path(pid, asset).read_bytes())
    after_data = storage.asset_path(pid, changed).read_bytes()
    after = Geometry(after_data)
    body = parts["Base"]["node"]
    coat = parts["Coat"]["node"]
    assert before.world[body] == after.world[body]
    assert before.world[coat] != after.world[coat]
    assert after.binary == before.binary and after.doc["materials"] == before.doc["materials"]
    _, reopened = prepare_parts(after_data)
    assert {p["id"]: p["role"] for p in reopened}[parts["Base"]["id"]] == "body"
    locked = payload(creator, endpoint, changed, "edit-base", Base=dict(transform=transform))
    assert creator.post(endpoint + "/parts", json=locked).status_code == 400
    cycle = payload(creator, endpoint, changed, "invalid-layer", Base=dict(covers=parts["Coat"]["id"]))
    assert creator.post(endpoint + "/parts", json=cycle).status_code == 400
    approval = {**change(creator, endpoint, "materials", "approve-parts"), "attempt_id": saved["id"],
                "checks": stage_spec("materials", imported_parts=True)["checks"]}
    response = creator.post(endpoint + "/approve", json=approval)
    assert response.status_code == 200, response.text
    approved = response.json()["workflow"]["versions"][0]["stages"][0]["approval"]["outputs"][0]
    fork = creator.post(endpoint + "/fork", json=change(creator, endpoint, "materials", "fork-parts"))
    assert fork.status_code == 200, fork.text
    assert [p["id"] for p in fork.json()["workflow"]["versions"][-1]["stages"]] == ["materials", "proportions", "rigging", "animation"]
    frozen = storage.get_asset(pid, approved["asset_id"])
    response = creator.post(endpoint + "/parts", json=payload(creator, endpoint, frozen, "edit-fork", Coat=dict(transform=transform)))
    assert response.status_code == 200, response.text


def test_blender_localizes_an_actual_intersection_and_retests_saved_geometry(creator):
    if not creator.app.state.services.blender.executable():
        pytest.skip("Blender required for the static part geometry check")
    _, endpoint, _ = start(creator)
    version, _, initial = latest_model(get(creator, endpoint))
    sock = next(p for p in initial["meta"]["character_parts"] if p["name"] == "Sock")
    marked = creator.post(endpoint + "/parts", json=payload(creator, endpoint, initial, "mark-shoe",
                         Shoe=dict(role="shoes", covers=sock["id"]), Sock=dict(role="socks")))
    assert marked.status_code == 200, marked.text
    _, _, model = latest_model(marked.json())
    def report(asset):
        result = creator.get(endpoint + "/parts-check", params={"version_id": version["id"], "asset_id": asset["id"]})
        assert result.status_code == 200, result.text
        return result.json()["pairs"][0]
    row = report(model)
    assert row["status"] == "intersection" and row["count"] > 0
    low, high = row["bounds"]
    assert low[1] <= .23 <= high[1] + 1e-6
    edited = creator.post(endpoint + "/parts", json=payload(creator, endpoint, model, "move-sock",
        Sock=dict(transform=dict(offset=[1, 0, 0], rotation=[0, 0, 0], scale=1))))
    assert edited.status_code == 200, edited.text
    _, _, newest = latest_model(edited.json())
    assert report(newest)["status"] == "clear"


def test_part_repair_carries_an_independent_glb_and_the_inspection_image(creator, monkeypatch):
    pid, endpoint, original_id = start(creator)
    _, initial, model = latest_model(get(creator, endpoint))
    upload = creator.post(f"/api/projects/{pid}/uploads", json={"name": "inspection.png", "data": base64.b64encode(PNG).decode()})
    assert upload.status_code == 200, upload.text
    evidence_id = upload.json()["id"]
    services = creator.app.state.services
    services.library.toggle_blender_rt(True, services.library.blender_rt()["version"])
    monkeypatch.setattr(services.blender, "executable", lambda: "synthetic-blender-path")
    launched = []
    monkeypatch.setattr(CharacterWorkflows, "launch", lambda self, state, version, phase, attempt: launched.append(attempt["id"]))
    body = dict(**change(creator, endpoint, "materials", "prepare-part-repair"), intent="edit", feedback="仅移动鞋面")
    assert creator.post(endpoint + "/start", json={**body, "evidence_asset_id": original_id}).status_code == 400
    response = creator.post(endpoint + "/start", json={**body, "evidence_asset_id": evidence_id})
    assert response.status_code == 200, response.text
    version = response.json()["workflow"]["versions"][0]
    attempt = version["stages"][0]["attempts"][-1]
    assert launched == [attempt["id"]]
    assert attempt["previous_outputs"] == initial["result"]["outputs"]
    assert attempt["submission"]["attachments"] == [dict(kind="asset", ref=evidence_id)]
    assert "禁止生成替换网格" in attempt["submission"]["prompt"]
    copy = services.storage.game_dir(pid) / "character-studio" / version["id"] / "materials" / attempt["id"] / "input.glb"
    source = services.storage.asset_path(pid, model)
    assert copy != source and copy.read_bytes() == source.read_bytes()


def test_rejects_skinned_assembly_sources(creator):
    pid, revision = project(creator, [node("character", "model3d", prompt="角色")])
    source = register_model(creator, pid, skinned_fixture())["id"]
    endpoint = f"/api/projects/{pid}/canvas/character/character-workflow"
    response = creator.post(endpoint, json=dict(request_id="rigged", expected_canvas_revision=revision, source_model_id=source, brief="角色"))
    assert response.status_code == 400 and "静态 GLB" in response.text
    assert get(creator, endpoint)["workflow"] is None
