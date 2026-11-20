"""Reference transport and character editing contracts, using labelled isolated fixtures."""
import asyncio
import base64
import json
import time
import zipfile
from pathlib import Path

import httpx
import pytest

from conftest import FakeModel, call, reply
from test_canvas_generation import creator, PNG  # noqa: F401
from test_character_workflow import setup, artifacts, external, approve, change, get, validate_fixture
from ruojing.providers.image import OpenAIImages
from ruojing.providers.model3d import Meshy
from ruojing.providers.task_receipts import observe, reconnectable
from ruojing.character_workflow import CharacterWorkflows
from scripts.serve_canvas_creation_acceptance import fixture_glb


def test_reference_edit_sends_real_image_bytes_instead_of_only_a_prompt(tmp_path, monkeypatch):
    source = tmp_path / "reference.png"
    source.write_bytes(PNG)
    seen = []
    original = httpx.AsyncClient
    def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(PNG).decode()}]})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    backend = OpenAIImages({"api_key": "isolated-key", "base_url": "https://images.example/v1"})
    result = asyncio.run(backend.generate("keep costume, show the right view", reference=source))
    assert result[0].data == PNG and source.read_bytes() == PNG
    assert seen[0].url.path == "/v1/images/edits"
    assert b'name="image"' in seen[0].content and b"\x89PNG" in seen[0].content
    asyncio.run(backend.generate("new concept"))
    assert seen[1].url.path == "/v1/images/generations"


def test_meshy_multiview_keeps_all_inputs_and_reconnects_without_new_generation(tmp_path, monkeypatch):
    paths = [tmp_path / "front.png", tmp_path / "right.png"]
    for index, path in enumerate(paths):
        path.write_bytes(PNG + bytes([index]))
    requests, receipts = [], []
    original = httpx.AsyncClient
    def handle(request):
        requests.append(request)
        if request.method == "POST":
            assert request.url.path == "/openapi/v1/multi-image-to-3d"
            assert len(json.loads(request.content)["image_urls"]) == 2
            return httpx.Response(200, json={"result": "multiview-fixture"})
        if request.url.host == "cdn.example":
            return httpx.Response(200, content=fixture_glb())
        return httpx.Response(200, json={"status": "SUCCEEDED", "model_urls": {"glb": "https://cdn.example/model.glb"}})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kwargs: original(transport=httpx.MockTransport(handle), **kwargs))
    backend = Meshy({"api_key": "isolated-key"})
    with observe(receipts.append):
        result = asyncio.run(backend.generate(images=paths))
    assert result.data == fixture_glb() and reconnectable(receipts)
    with observe(lambda event: None, history=receipts, reconnect=True):
        asyncio.run(backend.generate(images=paths))
    assert sum(request.method == "POST" for request in requests) == 1


def test_reference_service_records_the_actual_reference_and_selects_an_edit_capable_backend(creator, monkeypatch):
    from ruojing.providers.image import GeneratedImage
    pid, _, body = setup(creator)
    svc = creator.app.state.services
    svc.settings.update({"image": {"default": "dashscope", "dashscope": {"api_key": "synthetic"}, "openai": {"api_key": "synthetic"}}})
    captured = []
    async def edit(self, prompt, **kwargs):
        captured.append(kwargs["reference"].read_bytes())
        return [GeneratedImage(PNG)]
    monkeypatch.setattr(OpenAIImages, "generate", edit)
    result = asyncio.run(svc.generate_image(pid, "same character, right side", reference_asset_id=body["reference_asset_id"]))
    assert captured == [PNG]
    assert result[0]["source"] == "openai"
    assert result[0]["meta"]["generation_mode"] == "reference_edit"
    assert result[0]["meta"]["reference_asset_id"] == body["reference_asset_id"]


def test_partial_reference_repair_only_replaces_the_requested_view(creator):
    pid, endpoint, _ = setup(creator)
    original = external(creator, endpoint, "references", artifacts(creator, pid, 0))
    before = original["workflow"]["versions"][0]["stages"][0]["attempts"][0]["result"]["outputs"]
    replacement = artifacts(creator, pid, 0)["outputs"][1]
    assert replacement["slot"] == "head_left"
    svc, team = creator.app.state.services, creator.app.state.team
    svc.settings.update({"image": {"openai": {"api_key": "isolated-key"}}})
    model = FakeModel(lambda messages, tools: reply("", call("submit_character_stage", outputs=[replacement], summary="Isolated one-view repair")))
    svc.model = team._task_worker.model = model
    response = creator.post(endpoint + "/start", json={**change(creator, endpoint, "references", "repair-left"), "target_slots": ["head_left"]})
    assert response.status_code == 200, response.text
    for _ in range(200):
        attempt = get(creator, endpoint)["workflow"]["versions"][0]["stages"][0]["attempts"][-1]
        if attempt["status"] in {"review", "blocked"}:
            break
        time.sleep(.02)
    assert attempt["status"] == "review", attempt
    after = attempt["result"]["outputs"]
    assert len(after) == 11 and next(o for o in after if o["slot"] == "head_left")["asset_id"] == replacement["asset_id"]
    for output in after:
        if output["slot"] != "head_left":
            previous = next(o for o in before if o["slot"] == output["slot"])
            assert output["sha256"] == previous["sha256"]
            assert output["asset_id"] != previous["asset_id"], "retained inputs must be independent snapshots"


@pytest.mark.parametrize("source_state", ["review", "interrupted", "unmade_branch"])
def test_partial_branch_keeps_complete_inputs_for_external_handoff(creator, source_state):
    pid, endpoint, _ = setup(creator)
    original = external(creator, endpoint, "references", artifacts(creator, pid, 0))
    before = original["workflow"]["versions"][0]["stages"][0]["attempts"][0]["result"]["outputs"]
    if source_state == "interrupted":
        # Explicitly isolated recovery fixture: a later attempt produced no artifacts.
        manager = CharacterWorkflows(creator.app.state.services, creator.app.state.team)
        state = manager.read(pid, "character")
        state["versions"][0]["stages"][0]["attempts"].append(dict(
            id="isolated-interrupted", request_id="interrupted-fixture", source="external",
            run_id=None, status="blocked", run_status=None, error="Synthetic interrupted attempt"))
        manager.save(state)
    if source_state == "unmade_branch":
        first = creator.post(endpoint + "/fork", json={**change(creator, endpoint, "references", "first-branch"), "target_slots": ["head_right"]})
        assert first.status_code == 200, first.text
    forked = creator.post(endpoint + "/fork", json={**change(creator, endpoint, "references", "partial-branch"), "target_slots": ["head_left"]})
    assert forked.status_code == 200, forked.text
    branch = forked.json()["workflow"]["versions"][-1]
    handoff = creator.get(endpoint + "/handoff", params={"version_id": branch["id"], "stage": "references"})
    assert handoff.status_code == 200, handoff.text
    assert '"target_slots": ["head_left"]' in handoff.json()["prompt"]
    svc = creator.app.state.services
    for output in before:
        path = svc.storage.asset_path(pid, svc.storage.get_asset(pid, output["asset_id"]))
        assert json.dumps(str(path), ensure_ascii=False) in handoff.json()["prompt"]
    replacement = artifacts(creator, pid, 0)
    replacement["outputs"] = [o for o in replacement["outputs"] if o["slot"] == "head_left"]
    data = external(creator, endpoint, "references", replacement, "partial-external")
    phase = data["workflow"]["versions"][-1]["stages"][0]
    assert "repair_targets" not in phase and phase["approval"] is None
    after = phase["attempts"][-1]["result"]["outputs"]
    assert len(after) == 11
    assert next(o for o in after if o["slot"] == "head_left")["asset_id"] == replacement["outputs"][0]["asset_id"]
    for output in after:
        if output["slot"] != "head_left":
            previous = next(o for o in before if o["slot"] == output["slot"])
            assert output["sha256"] == previous["sha256"] and output["asset_id"] != previous["asset_id"]
    # The completed partial repair must not constrain a subsequent full replacement.
    full = artifacts(creator, pid, 0)
    complete = external(creator, endpoint, "references", full, "full-external")
    latest = complete["workflow"]["versions"][-1]["stages"][0]["attempts"][-1]
    assert {o["asset_id"] for o in latest["result"]["outputs"]} == {o["asset_id"] for o in full["outputs"]}


def test_proportion_save_creates_a_new_pair_and_preserves_the_approved_source(creator, monkeypatch):
    pid, endpoint, _ = setup(creator, 1)
    for index, stage in enumerate(("references", "candidates", "materials")):
        result = artifacts(creator, pid, index, 1)
        external(creator, endpoint, stage, result)
        approve(creator, endpoint, index, {o["slot"]: o["asset_id"] for o in result["outputs"]} if index == 1 else {})
    svc = creator.app.state.services
    version = get(creator, endpoint)["workflow"]["versions"][0]
    source = version["stages"][2]["approval"]
    working = svc.storage.asset_path(pid, svc.storage.get_asset(pid, source["working_asset_id"]))
    before = working.read_bytes()
    async def fixed_edit(operation, **args):
        assert operation == "character_adjust"
        assert Path(args["path"]) != working and Path(args["path"]).read_bytes() == before
        Path(args["out_blend"]).write_bytes(before + b"isolated-edit")
        Path(args["out_glb"]).write_bytes(fixture_glb())
        return dict(validation=dict(status="passed", checks=[], warnings=["Isolated adapter, not a geometry assessment"], scope="Synthetic fixture"))
    monkeypatch.setattr(svc.blender, "executable", lambda: "synthetic-blender")
    monkeypatch.setattr(svc.blender, "call", fixed_edit)
    body = {**change(creator, endpoint, "proportions", "fixed-edit"), "source_asset_id": source["outputs"][0]["asset_id"], "height_m": 1.8, "part_names": ["Head"], "scale": .8, "offset": [0, .02, 0]}
    assert creator.post(endpoint + "/proportions", json={**body, "tool": "web"}).status_code == 400
    response = creator.post(endpoint + "/proportions", json=body)
    assert response.status_code == 200, response.text
    version = response.json()["workflow"]["versions"][0]
    phase = version["stages"][3]
    assert phase["attempts"][-1]["status"] == "review" and phase["approval"] is None
    assert version["height_m"] == 1.8 and working.read_bytes() == before
    assert creator.post(endpoint + "/proportions", json=body).status_code == 200
    assert len(get(creator, endpoint)["workflow"]["versions"][0]["stages"][3]["attempts"]) == 1


def test_final_delivery_requires_inspection_and_exports_a_complete_package(creator):
    from ruojing.character_stages import STAGES
    pid, endpoint, _ = setup(creator, 1)
    for index, spec in enumerate(STAGES):
        result = artifacts(creator, pid, index, 1)
        external(creator, endpoint, spec["id"], result)
        if index < 5:
            approve(creator, endpoint, index, {o["slot"]: o["asset_id"] for o in result["outputs"]} if index == 1 else {})
    phase = get(creator, endpoint)["workflow"]["versions"][0]["stages"][5]
    rejected = creator.post(endpoint + "/approve", json={**change(creator, endpoint, "animation", "before-check"),
        "attempt_id": phase["attempts"][-1]["id"], "checks": STAGES[5]["checks"]})
    assert rejected.status_code == 409
    validate_fixture(creator, endpoint)
    approve(creator, endpoint, 5)
    exported = creator.post(endpoint + "/export", json=change(creator, endpoint, "animation", "package"))
    assert exported.status_code == 200, exported.text
    version = exported.json()["workflow"]["versions"][0]
    asset = creator.app.state.services.storage.get_asset(pid, version["delivery_package"]["asset_id"])
    with zipfile.ZipFile(creator.app.state.services.storage.asset_path(pid, asset)) as archive:
        assert {"character.glb", "character.blend", "character.json", "validation.json", "web-character.js", "README.txt"} <= set(archive.namelist())
        assert json.loads(archive.read("character.json"))["animations"] == {"idle": "idle", "walk": "walk"}
    forked = creator.post(endpoint + "/fork", json=change(creator, endpoint, "animation", "package-branch"))
    assert forked.status_code == 200, forked.text
    assert forked.json()["workflow"]["versions"][0]["delivery_package"] == version["delivery_package"]
    assert "delivery_package" not in forked.json()["workflow"]["versions"][-1]
    restored = creator.post(endpoint + "/restore", json={**change(creator, endpoint, "animation", "restore-package"), "version_id": version["id"]})
    assert restored.status_code == 200, restored.text
    upgraded = creator.post(endpoint + "/avatar-settings", json={**change(creator, endpoint, "animation", "vrm-branch"),
        "upgrade": True, "avatar_meta": {"name": "Synthetic avatar fixture", "authors": ["Isolated test"]}})
    assert upgraded.status_code == 200, upgraded.text
    assert upgraded.json()["workflow"]["versions"][0]["delivery_package"] == version["delivery_package"]
    assert "delivery_package" not in upgraded.json()["workflow"]["versions"][-1]
    assert creator.post(endpoint + "/export", json=change(creator, endpoint, "animation", "vrm-package")).status_code == 409
