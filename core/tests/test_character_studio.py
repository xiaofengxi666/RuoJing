"""Integrated studio actions with isolated files and scripted Agent/Blender adapters."""
from pathlib import Path

from conftest import FakeModel, call, reply
from test_canvas_generation import creator, PNG  # noqa: F401
from test_character_workflow import setup, artifacts, external, approve, change, get


def materials(client):
    pid, endpoint, _ = setup(client, 1)
    for i, stage in enumerate(("references", "candidates", "materials")):
        result = artifacts(client, pid, i, 1)
        external(client, endpoint, stage, result)
        if i < 2:
            approve(client, endpoint, i, {o["slot"]: o["asset_id"] for o in result["outputs"]} if i else {})
    return pid, endpoint, result


def test_manual_blender_edit_copies_source_and_registers_new_attempt(creator):
    pid, endpoint, source = materials(creator)
    storage = creator.app.state.services.storage
    original = storage.game_dir(pid) / source["working_file"]
    original_bytes = original.read_bytes()
    body = change(creator, endpoint, "materials", "copy")
    response = creator.post(endpoint + "/edit-copy", json=body)
    assert response.status_code == 200, response.text
    phase = response.json()["workflow"]["versions"][0]["stages"][2]
    edit = phase["edits"][0]
    assert Path(edit["absolute_path"]).read_bytes() == original_bytes
    assert creator.post(endpoint + "/edit-copy", json=body).json()["workflow"]["versions"][0]["stages"][2]["edits"] == [edit]
    Path(edit["absolute_path"]).write_bytes(original_bytes + b"isolated manual edit")
    result = {**artifacts(creator, pid, 2, 1), "working_file": edit["working_file"]}
    returned = creator.post(endpoint + "/external", json={**change(creator, endpoint, "materials", "return"), "edit_id": edit["id"], "result": result})
    assert returned.status_code == 200, returned.text
    phase = returned.json()["workflow"]["versions"][0]["stages"][2]
    assert phase["attempts"][-1]["source"] == "blender" and phase["attempts"][-1]["status"] == "review"
    assert phase["approval"] is None and phase["edits"][0]["submitted_at"]
    assert original.read_bytes() == original_bytes


def test_stale_manual_copy_does_not_replace_new_stage_result(creator):
    pid, endpoint, result = materials(creator)
    body = change(creator, endpoint, "materials", "copy")
    response = creator.post(endpoint + "/edit-copy", json=body)
    edit = response.json()["workflow"]["versions"][0]["stages"][2]["edits"][0]
    external(creator, endpoint, "materials", result, request="new-result")
    rejected = creator.post(endpoint + "/external", json={**change(creator, endpoint, "materials", "old-copy"), "edit_id": edit["id"], "result": {**result, "working_file": edit["working_file"]}})
    assert rejected.status_code == 409


def test_restore_preserves_both_versions_and_effect_notes(creator):
    _, endpoint, _ = materials(creator)
    data = get(creator, endpoint)
    phase = data["workflow"]["versions"][0]["stages"][2]
    body = {**change(creator, endpoint, "materials", "confirm-effect"), "attempt_id": phase["attempts"][-1]["id"], "checks": data["stages"][2]["checks"], "notes": "Checked front and side; retain this material."}
    approved = creator.post(endpoint + "/approve", json=body)
    assert approved.status_code == 200, approved.text
    old = approved.json()["workflow"]["active_version_id"]
    forked = creator.post(endpoint + "/fork", json=change(creator, endpoint, "materials", "branch"))
    assert forked.status_code == 200, forked.text
    state = forked.json()["workflow"]
    assert state["versions"][1]["stages"][2]["seed"]["working_asset_id"]
    restored = creator.post(endpoint + "/restore", json={**change(creator, endpoint, "materials", "restore"), "version_id": old})
    assert restored.status_code == 200, restored.text
    state = restored.json()["workflow"]
    assert state["active_version_id"] == old and len(state["versions"]) == 2
    assert state["versions"][0]["stages"][2]["approval"]["notes"] == body["notes"]
    assert state["restorations"][0]["to_version_id"] == old


def test_branch_can_prepare_edit_from_its_confirmed_source(creator):
    pid, endpoint, result = materials(creator)
    approve(creator, endpoint, 2)
    forked = creator.post(endpoint + "/fork", json=change(creator, endpoint, "materials", "branch"))
    assert forked.status_code == 200
    # The original working copy may change; the branch uses the confirmed snapshot.
    (creator.app.state.services.storage.game_dir(pid) / result["working_file"]).write_bytes(b"Later manual change")
    response = creator.post(endpoint + "/edit-copy", json=change(creator, endpoint, "materials", "branch-edit"))
    assert response.status_code == 200, response.text
    edit = response.json()["workflow"]["versions"][-1]["stages"][2]["edits"][0]
    assert Path(edit["absolute_path"]).read_bytes().startswith(b"BLENDER")


def test_edit_agent_receives_separate_blender_source_and_keeps_stage_gate(creator, monkeypatch):
    import time
    pid, endpoint, result = materials(creator)
    svc, team = creator.app.state.services, creator.app.state.team
    config = svc.library.blender_rt()
    svc.library.toggle_blender_rt(True, config["version"])
    monkeypatch.setattr(svc.blender, "executable", lambda: "synthetic-blender-path")
    model = FakeModel(lambda messages, tools: reply("", call("submit_character_stage", **result)))
    svc.model = team._task_worker.model = model
    response = creator.post(endpoint + "/start", json={**change(creator, endpoint, "materials", "edit-agent"), "intent": "edit", "feedback": "Adjust head proportions, retain textures"})
    assert response.status_code == 200, response.text
    attempt = response.json()["workflow"]["versions"][0]["stages"][2]["attempts"][-1]
    for _ in range(150):
        latest = get(creator, endpoint)["workflow"]["versions"][0]["stages"][2]["attempts"][-1]
        if latest["status"] == "review":
            break
        time.sleep(.03)
    assert latest["status"] == "review", latest
    assert attempt["intent"] == "edit" and "current_edit" in attempt["submission"]["prompt"]
    assert "不重新生成替代角色" in attempt["submission"]["prompt"]
    copies = list(svc.storage.game_dir(pid).glob("character-studio/*/materials/*/input.blend"))
    assert len(copies) == 1 and copies[0].read_bytes().startswith(b"BLENDER")
    assert "blender_rt_do" in model.requests[0]["tools"]


class FrameFixture:
    base_url = "http://isolated-frame-fixture"
    revision = 0
    async def scene_state(self):
        return dict(schema=1, session="synthetic", scene="fixture", revision=self.revision, file_generation=0, mode="OBJECT", scope="local_gui_events")
    async def capture_evidence(self, **kwargs):
        return PNG, {"available": True, "synthetic": True}


def test_live_frame_is_read_only_and_requires_enabled_channel(creator):
    _, endpoint, _ = materials(creator)
    svc = creator.app.state.services
    svc.scene_observer.client_factory = FrameFixture
    assert creator.post(endpoint + "/blender-frame").status_code == 400
    svc.library.toggle_blender_rt(True, svc.library.blender_rt()["version"])
    captured = creator.post(endpoint + "/blender-frame")
    assert captured.status_code == 200, captured.text
    assert captured.json()["scene"]["revision"] == 0
    assert captured.json()["url"].endswith(".png")


def test_frame_changed_during_capture_is_not_reported_as_current(creator):
    _, endpoint, _ = materials(creator)
    svc = creator.app.state.services
    class Moving(FrameFixture):
        async def capture_evidence(self, **kwargs):
            self.revision += 1
            return await super().capture_evidence(**kwargs)
    svc.scene_observer.client_factory = Moving
    svc.library.toggle_blender_rt(True, svc.library.blender_rt()["version"])
    assert creator.post(endpoint + "/blender-frame").status_code == 409
