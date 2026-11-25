"""End-to-end creator archive checks using separate Core data directories."""
import base64
import hashlib
import io
import json
import threading
import zipfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

import pytest

from conftest import FakeModel, creator_client, reply
from ruojing import project_transfer
from ruojing.character_stages import stage_spec
from ruojing.project_transfer import KNOWLEDGE, MANIFEST, PENDING_PROJECT
from ruojing.storage import FileConflictError
from scripts.character_workflow_fixture import static_part_fixture
from test_canvas_generation import PNG, node, project
from test_canvas_workflows import chain, configure, start, wait_workflow
from test_character_routes import route_setup
from test_character_workflow import change, external


@contextmanager
def core_at(directory):
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("RUOJING_HOME", str(directory))
        with creator_client(patch) as client:
            yield client


def result(response):
    response.raise_for_status()
    return response.json()


def new_project(client, name):
    return result(client.post("/api/projects", json={"name": name, "engine": "web", "dimension": "2d"}))["id"]


def upload(client, pid, name, data):
    return result(client.post(f"/api/projects/{pid}/uploads", json={
        "name": name, "data": base64.b64encode(data).decode("ascii"),
    }))


def archive(client, pid):
    response = client.get(f"/api/projects/{pid}/transfer")
    response.raise_for_status()
    return response.content


def restore(client, payload):
    response = client.post("/api/projects/transfer", content=payload, headers={"Content-Type": "application/zip"})
    assert response.status_code == 201, response.text
    return response.json()


def rewrite_archive(payload, edit, version=2):
    with zipfile.ZipFile(io.BytesIO(payload)) as source:
        files = {name: source.read(name) for name in source.namelist() if name != MANIFEST}
        manifest = json.loads(source.read(MANIFEST))
    edit(files)
    manifest.update(version=version, files={name: hashlib.sha256(value).hexdigest() for name, value in files.items()})
    result = io.BytesIO()
    with zipfile.ZipFile(result, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
        archive.writestr(MANIFEST, json.dumps(manifest))
    return result.getvalue()


def approve(client, endpoint, stage, response, selections=None):
    phase = next(p for p in response["workflow"]["versions"][0]["stages"] if p["id"] == stage)
    attempt = phase["attempts"][-1]
    assert attempt["status"] == "review", attempt.get("error")
    return result(client.post(endpoint + "/approve", json={
        **change(client, endpoint, stage, "accept-" + stage),
        "attempt_id": attempt["id"], "checks": stage_spec(stage, "quick")["checks"],
        "selections": selections or {},
    }))


def test_ordinary_uploaded_asset_survives_fresh_profile(tmp_path):
    with core_at(tmp_path / "source") as source:
        pid = new_project(source, "Control")
        item = upload(source, pid, "reference.png", PNG)
        payload = archive(source, pid)
    with core_at(tmp_path / "target") as target:
        restore(target, payload)
        storage = target.app.state.services.storage
        assert storage.asset_path(pid, storage.get_asset(pid, item["id"])).read_bytes() == PNG


@pytest.mark.parametrize(("external_directory", "legacy"), [(False, False), (True, False), (False, True)],
                         ids=["managed-directory", "user-directory", "legacy-v1"])
def test_ratio_edit_can_be_approved_and_restored(tmp_path, external_directory, legacy):
    with core_at(tmp_path / "source") as source:
        if external_directory:
            location = tmp_path / "user-games"
            location.mkdir()
            result(source.put("/api/settings", json={"creation": {"project_directory": str(location)}}))
        pid, endpoint = route_setup(source, "quick")
        images = []
        for slot in stage_spec("references", "quick")["slots"]:
            asset = upload(source, pid, slot["id"] + ".png", PNG)
            images.append({"slot": slot["id"], "asset_id": asset["id"]})
        references = external(source, endpoint, "references", {"outputs": images, "summary": "Synthetic views"})
        approve(source, endpoint, "references", references)
        parts = {slot: upload(source, pid, slot + ".glb", static_part_fixture(slot))["id"]
                 for slot in ("head", "body")}
        candidates = external(source, endpoint, "candidates", {
            "outputs": [{"slot": slot, "asset_id": aid} for slot, aid in parts.items()],
            "tool": "other", "summary": "Synthetic head and body",
        })
        approve(source, endpoint, "candidates", candidates, parts)
        assembled = result(source.post(endpoint + "/assemble", json={
            **change(source, endpoint, "materials", "assemble"), "head_fraction": .23, "offset": [0, 0, 0],
        }))
        current = approve(source, endpoint, "materials", assembled)
        source_id = current["workflow"]["versions"][0]["stages"][2]["approval"]["outputs"][0]["asset_id"]
        edit = result(source.post(endpoint + "/proportions", json={
            **change(source, endpoint, "proportions", "adjust"),
            "source_asset_id": source_id, "tool": "web", "height_m": 1.85,
        }))
        approval = approve(source, endpoint, "proportions", edit)["workflow"]["versions"][0]["stages"][3]["approval"]
        model_id = edit["workflow"]["versions"][0]["stages"][3]["attempts"][-1]["result"]["outputs"][0]["asset_id"]
        storage = source.app.state.services.storage
        asset = storage.get_asset(pid, model_id)
        assert asset["path"].startswith("assets/models/")
        expected_model = storage.asset_path(pid, asset).read_bytes()
        version = edit["workflow"]["versions"][0]
        attempt = version["stages"][3]["attempts"][-1]
        game_file = f"game/character-studio/{version['id']}/proportions/{attempt['id']}/model.glb"
        payload = archive(source, pid)
        if legacy:
            def use_old_path(files):
                rows = json.loads(files["assets.json"])
                row = next(item for item in rows if item["id"] == model_id)
                del files[row["path"]]
                row.update(path=game_file, url=f"/files/{pid}/{game_file}")
                files["assets.json"] = json.dumps(rows).encode()
            payload = rewrite_archive(payload, use_old_path, version=1)
    with core_at(tmp_path / "target") as target:
        restore(target, payload)
        version = result(target.get(endpoint))["workflow"]["versions"][0]
        assert version["height_m"] == pytest.approx(1.85)
        assert version["stages"][3]["approval"] == approval
        storage = target.app.state.services.storage
        asset = storage.get_asset(pid, model_id)
        editable = storage.project_dir(pid) / game_file
        assert editable.read_bytes() == expected_model
        editable.write_bytes(b"later game edit")
        assert asset["url"] == f"/files/{pid}/{asset['path']}" and asset["path"].startswith("assets/models/")
        assert storage.asset_path(pid, asset).read_bytes() == expected_model


def test_completed_canvas_text_and_workflow_survive_without_model_calls(tmp_path):
    with core_at(tmp_path / "source") as source:
        services = source.app.state.services
        services.settings.update({"llm": {"api_key": "isolated-fixture-key"}})
        services.model = FakeModel(lambda *_: reply("offline archive result"))
        pid, revision = project(source, [node("text", "text", prompt="Synthetic text job")])
        job = result(start(source, pid, revision, ["text"], "migration-acceptance"))
        assert wait_workflow(source, pid, job["id"])["status"] == "completed"
        prior = result(source.get(f"/api/projects/{pid}/canvas/generations"))
        assert [row["text"] for row in prior] == ["offline archive result"]
        assert len(services.model.requests) == 1
        payload = archive(source, pid)
    with core_at(tmp_path / "target") as target:
        def unexpected_call(*_):
            raise AssertionError("Restoring a completed result must not call the provider")
        target.app.state.services.model = FakeModel(unexpected_call)
        restore(target, payload)
        generations = result(target.get(f"/api/projects/{pid}/canvas/generations"))
        workflows = result(target.get(f"/api/projects/{pid}/canvas/workflows"))
        assert [row["text"] for row in generations] == ["offline archive result"]
        assert [(row["id"], row["status"]) for row in workflows] == [(job["id"], "completed")]
        assert not target.app.state.services.model.requests


def test_project_knowledge_is_available_to_the_next_task_after_restore(tmp_path):
    def project_knowledge(client, pid):
        services = client.app.state.services
        record = result(client.get(f"/api/projects/{pid}"))
        return {item["id"] for item in services.context_snapshot(record, "layout")["knowledge"]}

    with core_at(tmp_path / "source") as source:
        pid, other = new_project(source, "Design"), new_project(source, "Other")
        ids = []
        for owner in (pid, other):
            item = result(source.post("/api/knowledge", json={
                "project_id": owner, "title": "Layout", "content": "Use a 24 px grid.",
                "source": "Design document", "status": "published",
            }))
            ids.append(item["id"])
        own_rule, other_rule = ids
        assert own_rule in project_knowledge(source, pid)
        assert other_rule not in project_knowledge(source, pid)
        payload = archive(source, pid)
    with core_at(tmp_path / "target") as target:
        restore(target, payload)
        assert own_rule in project_knowledge(target, pid)
        assert other_rule not in {item["id"] for item in result(target.get("/api/knowledge"))}


def test_canvas_media_keeps_asset_and_step_ids_and_ignores_unfinished_jobs(tmp_path, monkeypatch):
    with core_at(tmp_path / "source") as source:
        svc, calls = configure(source, monkeypatch)
        svc.settings.update({"llm": {"api_key": "fixture-only"}})
        pid, revision = project(source, *chain())
        workflow = result(start(source, pid, revision, ["text", "image", "model"]))
        completed = wait_workflow(source, pid, workflow["id"])
        assert completed["status"] == "completed" and len(calls) == 2
        folder = svc.storage.project_dir(pid) / "canvas-generations"
        (folder / "gen_unfinished.json").write_text(json.dumps({"status": "running"}), encoding="utf-8")
        payload = archive(source, pid)
        with zipfile.ZipFile(io.BytesIO(payload)) as package:
            assert "canvas-generations/gen_unfinished.json" not in package.namelist()
    with core_at(tmp_path / "target") as target:
        endpoint = f"/api/projects/{pid}/canvas"
        def break_link(files):
            files.pop("canvas-generations/" + completed["nodes"][0]["job_id"] + ".json")
        assert target.post("/api/projects/transfer", content=rewrite_archive(payload, break_link)).status_code == 422
        assert not target.app.state.services.storage.project_dir(pid).exists()
        restore(target, payload)
        assert result(target.get(endpoint + "/workflows")) == [completed]
        assert result(target.get(endpoint + "/generations/state"))["active"] is False
        for step in completed["nodes"]:
            job = result(target.get(endpoint + "/generations/" + step["job_id"]))
            assert job["node_id"] == step["node_id"] and job["workflow_id"] == completed["id"]
            for asset in job["assets"]:
                store = target.app.state.services.storage
                assert store.get_asset(pid, asset["id"]) == asset
                assert store.asset_path(pid, asset).is_file()
        retried = result(target.post(endpoint + "/workflows/" + completed["id"] + "/retry", json={"request_id": "receipt"}))
        assert retried == completed


def test_frozen_knowledge_and_versions_survive_conflict_and_import_retry(tmp_path, monkeypatch):
    with core_at(tmp_path / "source") as source:
        pid = new_project(source, "Design")
        library = source.app.state.services.library
        base = dict(project_id=pid, title="Grid", content="24 px", source="Art bible", status="published")
        rule = result(source.post("/api/knowledge", json=base))
        frozen = library.freeze_knowledge(rule)
        result(source.put("/api/knowledge/" + rule["id"], json={**base, "content": "32 px", "expected_version": 1}))
        source.app.state.services.storage.save_run(dict(id="run_migration", project_id=pid, status="completed",
            prompt="grid", created_at=rule["updated_at"], tasks=[], context={"knowledge_index": [frozen]}))
        payload = archive(source, pid)
    with core_at(tmp_path / "target") as target:
        svc = target.app.state.services
        other = result(target.post("/api/knowledge", json={**base, "project_id": None, "content": "8 px"}))
        def collide(files):
            rows = json.loads(files[KNOWLEDGE])
            for row in [rows[0], *rows[0]["history"]]:
                row["id"] = other["id"]
            files[KNOWLEDGE] = json.dumps(rows).encode()
        assert target.post("/api/projects/transfer", content=rewrite_archive(payload, collide)).status_code == 409
        def fail_commit(data):
            assert svc.storage.list_projects() == []
            raise OSError("disk full")
        with monkeypatch.context() as patch:
            patch.setattr(svc.library, "_commit", fail_commit)
            assert target.post("/api/projects/transfer", content=payload).status_code == 422
        assert not svc.storage.project_dir(pid).exists() and svc.library.knowledge() == [other]
        restore(target, payload)
        assert svc.library.knowledge_version(rule["id"], 1)["content"] == "24 px"
        assert svc.library.knowledge_version(rule["id"], 2)["content"] == "32 px"
        assert svc.library.frozen_content(frozen, project_dir=svc.storage.project_dir(pid)) == "24 px"
        with zipfile.ZipFile(io.BytesIO(archive(target, pid))) as exported:
            assert exported.read(f"knowledge-versions/{frozen['content_hash']}.txt") == b"24 px"


@pytest.mark.parametrize("library_committed", [False, True])
def test_restart_publishes_pending_project_once(tmp_path, library_committed):
    with core_at(tmp_path) as http:
        pid = new_project(http, "Pending")
        svc = http.app.state.services
        row = result(http.post("/api/knowledge", json={"project_id": pid, "title": "Rule", "content": "Text"}))
        directory = svc.storage.project_dir(pid)
        (directory / KNOWLEDGE).write_text(json.dumps(svc.library.project_knowledge(pid)), encoding="utf-8")
        (directory / "project.json").rename(directory / PENDING_PROJECT)
        if not library_committed:
            svc.library.delete("knowledge", row["id"], row["version"])
        assert svc.storage.list_projects() == []
    with core_at(tmp_path) as restarted:
        assert result(restarted.get(f"/api/projects/{pid}"))["name"] == "Pending"
        assert [doc["id"] for doc in result(restarted.get("/api/knowledge"))] == [row["id"]]
        assert not (directory / KNOWLEDGE).exists() and not (directory / PENDING_PROJECT).exists()


@pytest.mark.parametrize("edit_exported_project", [False, True])
def test_zip_copy_allows_other_projects_to_save_and_detects_source_changes(tmp_path, monkeypatch, edit_exported_project):
    with core_at(tmp_path / "profile") as client:
        svc = client.app.state.services
        store = svc.storage
        first, other = new_project(client, "Export"), new_project(client, "Editing")
        store.write_game_bytes(first, "image.png", PNG)
        copying, release = threading.Event(), threading.Event()
        original = project_transfer.copy_bytes
        def copy(reader, writer, size):
            if reader.name.endswith("image.png"):
                copying.set()
                assert release.wait(10)
            return original(reader, writer, size)
        monkeypatch.setattr(project_transfer, "copy_bytes", copy)
        output = tmp_path / "archive.zip"
        with ThreadPoolExecutor(max_workers=2) as pool:
            exporting = pool.submit(project_transfer.write_archive, svc, first, output)
            try:
                assert copying.wait(10)
                pool.submit(store.write_game_file, other, "README.md", "my edit").result(timeout=5)
                if edit_exported_project:
                    store.write_game_file(first, "notes.txt", "new during export")
            finally:
                release.set()
            if edit_exported_project:
                with pytest.raises(FileConflictError, match="导出期间"):
                    exporting.result()
            else:
                exporting.result()
                with zipfile.ZipFile(output) as archive_file:
                    assert archive_file.getinfo("game/image.png").compress_type == zipfile.ZIP_STORED
                    assert archive_file.read("game/image.png") == PNG
