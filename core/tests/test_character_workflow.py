"""Stage gates and durable handoffs using isolated, explicitly synthetic artifacts only."""
import base64
import time

import pytest
from fastapi import HTTPException

from conftest import FakeModel, call, reply
from test_canvas_generation import creator, node, project, PNG  # noqa: F401
from ruojing.character_stages import STAGES
from ruojing.character_workflow import CharacterWorkflows, StageResult
from scripts.character_workflow_fixture import skinned_fixture
from scripts.serve_canvas_creation_acceptance import fixture_glb


def setup(client, count=2):
    pid, revision = project(client, [node("character", "model3d", prompt="Isolated synthetic character fixture")])
    reference = client.post(f"/api/projects/{pid}/uploads", json={"name": "fixture-reference.png", "data": base64.b64encode(PNG).decode()}).json()
    endpoint = f"/api/projects/{pid}/canvas/character/character-workflow"
    body = dict(request_id="create-fixture", expected_canvas_revision=revision, reference_asset_id=reference["id"], brief="Isolated synthetic test character", candidate_count=count)
    created = client.post(endpoint, json=body)
    assert created.status_code == 200, created.text
    return pid, endpoint, body


def get(client, endpoint):
    response = client.get(endpoint)
    assert response.status_code == 200, response.text
    return response.json()


def change(client, endpoint, stage, request="change"):
    state = get(client, endpoint)["workflow"]
    return dict(request_id=request, expected_revision=state["revision"], version_id=state["active_version_id"], stage=stage)


def artifacts(client, pid, index, count=2, skinned=True):
    svc = client.app.state.services
    spec = STAGES[index]
    outputs = []
    for slot in spec["slots"]:
        for i in range(count if slot["select"] else 1):
            path = svc.storage.new_asset_path(pid, slot["kind"], ".png" if slot["kind"] == "image" else ".glb", "synthetic_fixture")
            path.write_bytes(PNG if slot["kind"] == "image" else skinned_fixture() if index >= 4 and skinned else fixture_glb())
            asset = svc.storage.add_asset(pid, slot["kind"], path, name=f"Synthetic {slot['id']} {i}", source="isolated_test_fixture")
            outputs.append(dict(slot=slot["id"], asset_id=asset["id"]))
    working = ""
    if index >= 2:
        working = f"character-studio/fixture/{spec['id']}.blend"
        path = svc.storage.game_dir(pid) / working
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"BLENDER-v420" + b"ISOLATED HEADER FIXTURE ONLY; NOT A PRODUCTION BLEND")
    return dict(outputs=outputs, summary="Explicitly synthetic workflow test artifacts", working_file=working, limitations=["Synthetic fixture; no production modeling quality assessed"])


def external(client, endpoint, stage, result, request=None):
    body = {**change(client, endpoint, stage, request or "external-" + stage), "result": result}
    response = client.post(endpoint + "/external", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def approve(client, endpoint, index, selections=None):
    data = get(client, endpoint)
    phase = data["workflow"]["versions"][-1]["stages"][index]
    if index == 5 and not phase["attempts"][-1].get("validation"):
        validate_fixture(client, endpoint)
        data = get(client, endpoint)
        phase = data["workflow"]["versions"][-1]["stages"][index]
    body = {**change(client, endpoint, STAGES[index]["id"], f"approve-{index}"), "attempt_id": phase["attempts"][-1]["id"], "checks": STAGES[index]["checks"], "selections": selections or {}}
    response = client.post(endpoint + "/approve", json=body)
    assert response.status_code == 200, response.text
    return response.json(), body


def validate_fixture(client, endpoint):
    """Only state-machine tests use this explicitly synthetic Blender result."""
    svc = client.app.state.services
    original_call, original_executable = svc.blender.call, svc.blender.executable
    async def synthetic_check(*args, **kwargs):
        return dict(status="passed", checks=[dict(id="isolated_fixture", title="Synthetic Blender adapter", status="passed",
            detail="State-machine fixture only; real Blender validation is tested separately")], warnings=[], scope="Isolated synthetic adapter")
    svc.blender.call, svc.blender.executable = synthetic_check, lambda: "isolated-test-blender"
    try:
        phase = get(client, endpoint)["workflow"]["versions"][-1]["stages"][5]
        response = client.post(endpoint + "/validate", json={**change(client, endpoint, "animation", "validate-fixture-" + phase["attempts"][-1]["id"]),
            "attempt_id": phase["attempts"][-1]["id"]})
        assert response.status_code == 200, response.text
        return response.json()
    finally:
        svc.blender.call, svc.blender.executable = original_call, original_executable


def test_create_idempotency_revision_and_missing_project(creator):
    pid, endpoint, body = setup(creator)
    assert creator.post(endpoint, json=body).status_code == 200
    assert len(get(creator, endpoint)["workflow"]["versions"]) == 1
    assert creator.post(endpoint, json={**body, "brief": "Different request"}).status_code == 409
    assert creator.get("/api/projects/missing/canvas/character/character-workflow").status_code == 404
    assert creator.post(endpoint + "/start", json=change(creator, endpoint, "candidates")).status_code == 409
    fork = change(creator, endpoint, "references", "distinct-operation")
    assert creator.post(endpoint + "/fork", json=fork).status_code == 200
    assert creator.post(endpoint + "/start", json=fork).status_code == 409


def test_artifact_submission_requires_all_slots_and_explicit_human_acceptance(creator):
    pid, endpoint, _ = setup(creator)
    result = artifacts(creator, pid, 0)
    bad = {**change(creator, endpoint, "references"), "result": {**result, "outputs": result["outputs"][:-1]}}
    assert creator.post(endpoint + "/external", json=bad).status_code == 400
    data = external(creator, endpoint, "references", result)
    assert data["workflow"]["versions"][0]["stages"][0]["approval"] is None
    assert creator.post(endpoint + "/start", json=change(creator, endpoint, "candidates")).status_code == 409
    phase = data["workflow"]["versions"][0]["stages"][0]
    partial = {**change(creator, endpoint, "references"), "attempt_id": phase["attempts"][-1]["id"], "checks": [STAGES[0]["checks"][0]]}
    assert creator.post(endpoint + "/approve", json=partial).status_code == 400
    approved, body = approve(creator, endpoint, 0)
    revision = approved["workflow"]["revision"]
    assert creator.post(endpoint + "/approve", json=body).json()["workflow"]["revision"] == revision
    candidates = artifacts(creator, pid, 1)
    data = external(creator, endpoint, "candidates", candidates)
    phase = data["workflow"]["versions"][0]["stages"][1]
    body = {**change(creator, endpoint, "candidates", "select"), "attempt_id": phase["attempts"][-1]["id"], "checks": STAGES[1]["checks"]}
    assert creator.post(endpoint + "/approve", json=body).status_code == 400
    selections = {"head": candidates["outputs"][1]["asset_id"], "body": candidates["outputs"][2]["asset_id"]}
    data, _ = approve(creator, endpoint, 1, selections)
    assert data["workflow"]["versions"][0]["stages"][1]["approval"]["selections"] == selections
    assert len(data["workflow"]["versions"][0]["stages"][1]["approval"]["outputs"]) == 2


def test_full_external_flow_snapshots_fork_and_no_automatic_canvas_write(creator):
    pid, endpoint, _ = setup(creator, 1)
    initial_canvas = creator.get(f"/api/projects/{pid}/canvas").json()
    svc = creator.app.state.services
    for i, spec in enumerate(STAGES):
        result = artifacts(creator, pid, i, count=1)
        if i == 4:
            wrong = artifacts(creator, pid, i, count=1, skinned=False)
            assert creator.post(endpoint + "/external", json={**change(creator, endpoint, spec["id"]), "result": wrong}).status_code == 400
        external(creator, endpoint, spec["id"], result)
        selections = {o["slot"]: o["asset_id"] for o in result["outputs"]} if i == 1 else {}
        data, _ = approve(creator, endpoint, i, selections)
        approved = data["workflow"]["versions"][0]["stages"][i]["approval"]
        original = svc.storage.asset_path(pid, svc.storage.get_asset(pid, result["outputs"][0]["asset_id"]))
        frozen = svc.storage.asset_path(pid, svc.storage.get_asset(pid, approved["outputs"][0]["asset_id"]))
        assert original != frozen and original.read_bytes() == frozen.read_bytes()
        original.write_bytes(b"Changed working asset after approval")
        assert frozen.read_bytes() != original.read_bytes()
    assert data["workflow"]["versions"][0]["final_asset_id"]
    assert creator.get(f"/api/projects/{pid}/canvas").json() == initial_canvas
    body = {**change(creator, endpoint, "proportions", "fork"), "feedback": "Adjust scale"}
    forked = creator.post(endpoint + "/fork", json=body)
    assert forked.status_code == 200, forked.text
    first, second = forked.json()["workflow"]["versions"]
    assert first["final_asset_id"] and "final_asset_id" not in second
    assert second["parent_id"] == first["id"] and second["stages"][:3] == first["stages"][:3]
    assert all(not s["attempts"] and not s["approval"] for s in second["stages"][3:])
    assert creator.post(endpoint + "/fork", json=body).json()["workflow"]["versions"] == [first, second]
    handoff = creator.get(endpoint + f"/handoff?version_id={second['id']}&stage=proportions")
    assert handoff.status_code == 200 and "外部 Agent" in handoff.json()["prompt"] and "working.blend" in handoff.json()["prompt"]


def test_source_changed_between_submission_and_approval_is_not_accepted(creator):
    pid, endpoint, _ = setup(creator)
    result = artifacts(creator, pid, 0)
    data = external(creator, endpoint, "references", result)
    svc = creator.app.state.services
    svc.storage.asset_path(pid, svc.storage.get_asset(pid, result["outputs"][0]["asset_id"])).write_bytes(b"Updated artist output")
    phase = data["workflow"]["versions"][0]["stages"][0]
    body = {**change(creator, endpoint, "references"), "attempt_id": phase["attempts"][-1]["id"], "checks": STAGES[0]["checks"]}
    assert creator.post(endpoint + "/approve", json=body).status_code == 409


def wait_phase(client, endpoint):
    for _ in range(120):
        data = get(client, endpoint)
        attempt = data["workflow"]["versions"][0]["stages"][0]["attempts"][-1]
        if attempt["status"] not in {"running", "prepared"}:
            return attempt
        time.sleep(.03)
    raise AssertionError("Scripted Agent did not terminate")


def test_real_team_agent_registers_outputs_with_scoped_tool_and_idempotent_run(creator):
    pid, endpoint, _ = setup(creator)
    svc, team = creator.app.state.services, creator.app.state.team
    result = artifacts(creator, pid, 0)
    model = FakeModel(lambda messages, tools: reply("", call("submit_character_stage", **result)))
    svc.model = team._task_worker.model = model
    svc.settings.update({"image": {"openai": {"api_key": "isolated-fixture-only"}}})
    svc.storage.update_project(pid, production_route="html", creation_stage="prototype")
    selected = creator.post(f"/api/projects/{pid}/conversations", json={}).json()["active_id"]
    body = change(creator, endpoint, "references", "agent-start")
    started = creator.post(endpoint + "/start", json=body)
    assert started.status_code == 200, started.text
    final = wait_phase(creator, endpoint)
    assert final["status"] == "review", final
    assert team.get(final["run_id"])["conversation_id"] == selected
    assert "submit_character_stage" in model.requests[0]["tools"] and "view_image" in model.requests[0]["tools"]
    assert svc.storage.get_project(pid)["production_route"] == "html"
    assert svc.storage.get_project(pid)["creation_stage"] == "prototype"
    assert not team.get(final["run_id"]).get("creation_stage")
    assert "# 本次网页游戏制作质量" not in model.requests[0]["messages"][0]["content"]
    assert team.get(final["run_id"])["character_stage"]["node_id"] == "character"
    assert creator.post(endpoint + "/start", json=body).status_code == 200
    assert len(model.requests) == 1
    assert len(get(creator, endpoint)["workflow"]["versions"][0]["stages"][0]["attempts"]) == 1


def test_completion_without_registered_artifacts_stays_blocked(creator):
    pid, endpoint, _ = setup(creator)
    svc, team = creator.app.state.services, creator.app.state.team
    svc.model = team._task_worker.model = FakeModel(lambda messages, tools: reply("Nothing was produced in this isolated test"))
    svc.settings.update({"image": {"openai": {"api_key": "isolated-fixture-only"}}})
    started = creator.post(endpoint + "/start", json=change(creator, endpoint, "references"))
    assert started.status_code == 200, started.text
    final = wait_phase(creator, endpoint)
    assert final["status"] == "blocked" and not final.get("result")


def test_prepared_admission_retries_same_run_after_launch_error(creator, monkeypatch):
    pid, endpoint, _ = setup(creator)
    svc, team = creator.app.state.services, creator.app.state.team
    result = artifacts(creator, pid, 0)
    svc.model = team._task_worker.model = FakeModel(lambda messages, tools: reply("", call("submit_character_stage", **result)))
    svc.settings.update({"image": {"openai": {"api_key": "isolated-fixture-only"}}})
    original = team.start
    def unavailable(*args, **kwargs):
        raise OSError("Isolated launch interruption")
    monkeypatch.setattr(team, "start", unavailable)
    body = change(creator, endpoint, "references", "durable-start")
    assert creator.post(endpoint + "/start", json=body).status_code == 409
    prepared = get(creator, endpoint)["workflow"]["versions"][0]["stages"][0]["attempts"][0]
    assert prepared["status"] == "prepared"
    monkeypatch.setattr(team, "start", original)
    assert creator.post(endpoint + "/start", json=body).status_code == 200
    final = wait_phase(creator, endpoint)
    assert final["id"] == prepared["id"] and final["run_id"] == prepared["run_id"] and final["status"] == "review"


def test_paused_task_cannot_be_replaced_or_forked(creator):
    pid, endpoint, _ = setup(creator)
    svc, team = creator.app.state.services, creator.app.state.team
    workflow = CharacterWorkflows(svc, team)
    state = workflow.read(pid, "character")
    state["versions"][0]["stages"][0]["attempts"].append(dict(id="fixture-attempt", request_id="fixture", run_id="fixture-run", status="running", run_status="running"))
    team.runs["fixture-run"] = dict(id="fixture-run", project_id=pid, status="awaiting_approval")
    workflow.save(state)
    assert get(creator, endpoint)["workflow"]["versions"][0]["stages"][0]["attempts"][0]["status"] == "paused"
    assert creator.post(endpoint + "/fork", json=change(creator, endpoint, "references")).status_code == 409
    assert creator.post(endpoint + "/external", json={**change(creator, endpoint, "references"), "result": artifacts(creator, pid, 0)}).status_code == 409
    team.runs.pop("fixture-run")


def test_result_registration_is_unavailable_to_general_runs(creator):
    pid, _, _ = setup(creator)
    manager = CharacterWorkflows(creator.app.state.services)
    with pytest.raises(HTTPException, match="400"):
        manager.publish(pid, "non-workflow-run", StageResult.model_validate(artifacts(creator, pid, 0)))


def test_stale_revision_cannot_replace_newer_review_and_reference_is_frozen(creator):
    pid, endpoint, created = setup(creator)
    svc = creator.app.state.services
    state = get(creator, endpoint)["workflow"]
    reference_id = state["versions"][0]["reference_asset_id"]
    assert reference_id != created["reference_asset_id"]
    original = svc.storage.asset_path(pid, svc.storage.get_asset(pid, created["reference_asset_id"]))
    original.write_bytes(b"Original upload edited after workflow creation")
    stale = change(creator, endpoint, "references", "stale-review")
    result = artifacts(creator, pid, 0)
    external(creator, endpoint, "references", result)
    assert creator.post(endpoint + "/external", json={**stale, "result": result}).status_code == 409
    assert svc.storage.asset_path(pid, svc.storage.get_asset(pid, reference_id)).read_bytes() == PNG
