"""Source snapshots and live evidence use separate identities in isolated projects.

Model bytes and acceptance records here are synthetic; no Blender, browser automation,
remote model, or user project is used.
"""
import copy
import hashlib
import io
import json
import zipfile

import pytest

from conftest import creator_client, reply
from ruojing import asset_lineage
from ruojing.acceptance import contract_hash, normalize_contract
from ruojing.events import now
from ruojing.game_templates import TemplateCreate, TemplateRemix
from ruojing.history import HistoryError, evidence_revision, manifest_revision
from ruojing.iteration import FeedbackIn, feedback_items, resolve_feedback, save_feedback
from ruojing.library import LibraryConflict
from ruojing.modeling.gltf import write_glb
from ruojing.runtime.team import Team
from ruojing.storage import FileConflictError, Storage, _write_json, new_id


def model_bytes(version):
    return write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": version}}, None)


def import_model(store, pid):
    source = store.new_asset_path(pid, "model", ".glb", "synthetic")
    data = model_bytes("synthetic-v1")
    source.write_bytes(data)
    asset = store.add_asset(pid, "model", source, name="Synthetic model", source="isolated-test")
    asset_lineage.import_model(store, pid, asset, "assets/model.glb", data, [("assets/model.glb", data, None)])
    return source


def model_project(tmp_path, *, external=False):
    store = Storage(tmp_path / "metadata")
    fields = {}
    if external:
        game = tmp_path / "external-game"
        game.mkdir()
        (game / "index.html").write_text("<title>before</title>", encoding="utf-8")
        fields["source_directory"] = str(game)
    pid = store.create_project("Isolated model project", "web", "3d", **fields)["id"]
    store.write_game_file(pid, "index.html", "<title>before</title>")
    return store, pid, import_model(store, pid)


def synthetic_acceptance(store, pid):
    """A stored acceptance fixture, explicitly distinct from a real playtest result."""
    revision = store.game_revision(pid)
    return dict(id=new_id("run"), project_id=pid, status="completed", mode="team", prompt="Synthetic acceptance",
        created_at=now(), summary="Synthetic fixture; no real game quality is asserted", error="", events=[],
        final_qa_id="qa", final_playtest_id="play", tasks=[
            dict(id="qa", role="qa", title="Synthetic QA", status="completed", qa=dict(passed=True,
                checks={action: dict(ok=True, revision=revision) for action in ("validate", "run")})),
            dict(id="play", role="playtester", title="Synthetic playtest", status="completed",
                experience=dict(passed=True, revision=revision))])


def feedback(revision, request_id="synthetic-feedback"):
    return FeedbackIn(request_id=request_id, expected_revision=revision, reviewer="Isolated reviewer", player="self",
        observations="The resource indicator needs clearer feedback", decision="adjust", reason="Clarify input feedback",
        next_change="Show resource cost before confirming the action", confirmed=True)


def test_model_import_history_acceptance_and_restart_use_the_correct_identities(tmp_path):
    store, pid, _ = model_project(tmp_path)
    source_revision, checked_revision = store.source_revision(pid), store.game_revision(pid)
    assert source_revision != checked_revision
    run = synthetic_acceptance(store, pid)
    version = store.history.capture(pid, kind="run_end", label="Synthetic accepted version", run=run)
    assert version["accepted"]
    assert version["revision"] == source_revision == manifest_revision(version["files"])
    assert version["evidence_revision"] == checked_revision
    stale = copy.deepcopy(run)
    for check in stale["tasks"][0]["qa"]["checks"].values():
        check["revision"] = source_revision
    assert not store.history.capture(pid, kind="run_end", label="Wrong evidence identity", run=stale)["accepted"]
    restarted = Storage(store.root.parent)
    assert restarted.history.get(pid, version["id"]) == version
    assert restarted.source_revision(pid) == source_revision
    assert restarted.game_revision(pid) == checked_revision
    assert restarted.history.diff(pid, version["id"])["evidence_revision"] == checked_revision


def test_source_asset_change_invalidates_evidence_without_breaking_source_history(tmp_path):
    store, pid, source = model_project(tmp_path)
    accepted = store.history.capture(pid, kind="run_end", label="Before source change", run=synthetic_acceptance(store, pid))
    source.write_bytes(model_bytes("synthetic-v2"))
    assert store.source_revision(pid) == accepted["revision"]
    assert store.game_revision(pid) != accepted["evidence_revision"]
    assert asset_lineage.snapshot(store, pid)[0]["status"] == "stale"
    changed = store.history.capture(pid, kind="manual", label="Same source bytes, changed model origin")
    assert changed["revision"] == accepted["revision"]
    assert changed["evidence_revision"] != accepted["evidence_revision"]
    assert not changed["accepted"]
    assert store.history.get(pid, accepted["id"])["accepted"]  # Historical evidence is immutable.


@pytest.mark.parametrize("change", ["game", "source_asset", "after_evaluation"])
def test_capture_rejects_changes_during_file_copy_or_evidence_evaluation(tmp_path, monkeypatch, change):
    store, pid, source = model_project(tmp_path)
    changed = False
    if change == "after_evaluation":
        original = store.history._evidence

        def evaluate(run, revision):
            result = original(run, revision)
            source.write_bytes(model_bytes("changed-during-evaluation"))
            return result

        monkeypatch.setattr(store.history, "_evidence", evaluate)
    else:
        original = store.read_game_bytes_snapshot

        def read(project_id, name):
            nonlocal changed
            result = original(project_id, name)
            if name == "index.html" and not changed:
                changed = True
                if change == "game":
                    store.write_game_file(pid, name, "<title>external edit</title>")
                else:
                    source.write_bytes(model_bytes("changed-during-copy"))
            return result

        monkeypatch.setattr(store, "read_game_bytes_snapshot", read)
    run = synthetic_acceptance(store, pid)
    with pytest.raises(FileConflictError, match="快照期间"):
        store.history.capture(pid, kind="run_end", label="Unstable snapshot", run=run)
    assert not list((store.history.root(pid) / "versions").glob("ver_*.json"))


@pytest.mark.parametrize("external", [False, True])
def test_restore_model_project_uses_evidence_lock_and_verifies_source_bytes(tmp_path, external):
    store, pid, _ = model_project(tmp_path, external=external)
    original = store.history.capture(pid, kind="manual", label="Before edit")
    store.write_game_file(pid, "index.html", "<title>after</title>")
    edited = store.history.capture(pid, kind="manual", label="After edit")
    with pytest.raises(FileConflictError):
        store.history.restore(pid, original["id"], edited["revision"])
    assert store.read_game_file(pid, "index.html") == "<title>after</title>"
    result = store.history.restore(pid, original["id"], edited["evidence_revision"])
    restored = store.history.get(pid, result["version"]["id"])
    assert store.source_revision(pid) == original["revision"] == restored["revision"]
    assert store.game_revision(pid) == original["evidence_revision"] == restored["evidence_revision"]
    assert not restored["accepted"]
    assert store.history.get(pid, result["backup_id"])["revision"] == edited["revision"]
    assert store.read_game_file(pid, "index.html") == "<title>before</title>"
    assert not (store.history.root(pid) / "restore.json").exists()
    assert Storage(store.root.parent).history.get(pid, restored["id"]) == restored


def test_model_feedback_binds_both_identities_and_does_not_reuse_stale_origin(tmp_path):
    store, pid, source = model_project(tmp_path)
    version = store.history.capture(pid, kind="manual", label="Feedback source")
    first_body = feedback(version["evidence_revision"])
    saved = save_feedback(store, pid, first_body)
    assert saved["version_id"] == version["id"]
    assert saved["revision"] == version["evidence_revision"]
    assert saved["source_revision"] == version["revision"]
    assert len(store.history.list(pid)) == 1
    assert resolve_feedback(store, pid, saved["id"])["id"] == saved["id"]
    source.write_bytes(model_bytes("new-source-for-same-game-files"))
    with pytest.raises(LibraryConflict):
        resolve_feedback(store, pid, saved["id"])
    assert save_feedback(store, pid, first_body)["id"] == saved["id"]  # Safe retry, no duplicate observation.
    later = save_feedback(store, pid, feedback(store.game_revision(pid), request_id="new-origin-feedback"))
    assert later["source_revision"] == saved["source_revision"]
    assert later["revision"] != saved["revision"] and later["version_id"] != saved["version_id"]
    assert evidence_revision(store.history.get(pid, later["version_id"])) == later["revision"]
    assert len(feedback_items(store, pid)) == 2


def test_legacy_history_and_feedback_remain_readable_without_a_migration(tmp_path):
    store = Storage(tmp_path / "legacy-metadata")
    pid = store.create_project("Legacy fixture", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<title>legacy</title>")
    version = store.history.capture(pid, kind="manual", label="Legacy record")
    version.pop("evidence_revision")
    path = store.history.root(pid) / "versions" / f"{version['id']}.json"
    _write_json(path, version)
    before = path.read_bytes()
    assert store.source_revision(pid) == store.game_revision(pid) == version["revision"]
    assert evidence_revision(store.history.get(pid, version["id"])) == version["revision"]
    assert path.read_bytes() == before
    saved = save_feedback(store, pid, feedback(version["revision"]))
    assert saved["version_id"] == version["id"] and len(store.history.list(pid)) == 1
    saved.pop("source_revision")
    _write_json(store.project_dir(pid) / "iterations.json", [saved])
    assert resolve_feedback(store, pid, saved["id"])["id"] == saved["id"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("invalid", ["invalid", None, True])
def test_new_history_rejects_malformed_evidence_identity(tmp_path, invalid):
    store, pid, _ = model_project(tmp_path)
    version = store.history.capture(pid, kind="manual", label="Integrity fixture")
    version["evidence_revision"] = invalid
    _write_json(store.history.root(pid) / "versions" / f"{version['id']}.json", version)
    with pytest.raises(HistoryError, match="验收校验值"):
        store.history.get(pid, version["id"])


def test_model_template_round_trip_preserves_the_file_manifest_hash(services):
    svc = services(lambda *_: pytest.fail("Template round trip must not call a remote model"))
    store = svc.storage
    pid = store.create_project("Synthetic model template", "web", "3d")["id"]
    store.write_game_file(pid, "index.html", "<title>template</title>")
    import_model(store, pid)
    run = synthetic_acceptance(store, pid)
    store.save_run(run)
    version = store.history.capture(pid, kind="run_end", label="Synthetic template acceptance", run=run)
    body = TemplateCreate(source_version_id=version["id"], expected_revision=version["revision"],
        name="Model fixture template", description="Preserve imported model bytes")
    template = svc.templates.create(pid, body)
    assert template["source"]["revision"] == version["revision"] != version["evidence_revision"]
    remixed = svc.templates.remix(template["id"], TemplateRemix(name="Remixed fixture"))["project"]["id"]
    assert store.source_revision(remixed) == store.game_revision(remixed) == version["revision"]
    copied = store.read_game_bytes_snapshot(remixed, "assets/model.glb")[0]
    assert hashlib.sha256(copied).hexdigest() == version["files"]["assets/model.glb"]["hash"]
    assert not store.history.list(remixed)[0]["accepted"]


def test_new_agent_run_after_model_import_reaches_the_worker(services):
    import asyncio

    svc = services(lambda *_: reply("Synthetic run finished; no real gameplay validation asserted."))
    store = svc.storage
    pid = store.create_project("Second run after model import", "web", "3d")["id"]
    svc.ensure_scaffold(pid)
    import_model(store, pid)

    async def run_once():
        team = Team(svc)
        run = team.start(pid, "Inspect the existing model project", mode="agent")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_once())
    assert svc.model.requests  # Previously capture failed before any worker/model request.
    assert run.get("base_version_id") and run.get("version_id")
    assert not run.get("history_error")
    assert store.history.get(pid, run["version_id"])["revision"] == store.source_revision(pid)
    assert all(not version["accepted"] for version in store.history.list(pid))


@pytest.fixture
def published_model(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "isolated-publication"))
    with creator_client(monkeypatch) as creator:
        store = creator.app.state.services.storage
        pid = store.create_project("Synthetic public model project", "web", "3d")["id"]
        store.write_game_file(pid, "index.html", "<title>Synthetic publication fixture</title>")
        source = import_model(store, pid)
        run = synthetic_acceptance(store, pid)
        run["prompt"] = "PRIVATE_GOAL_SENTINEL"
        contract = normalize_contract(dict(scope="asset", goal="PRIVATE_GOAL_SENTINEL", criteria=[dict(
            id="structure", description="PRIVATE_DESCRIPTION_SENTINEL", method="engine_validate",
            procedure="PRIVATE_PROCEDURE_SENTINEL")]), "web")
        run.update(acceptance=contract, acceptance_version=1)
        run["tasks"][0]["qa"].update(contract_hash=contract_hash(contract), acceptance_results=[{
            **contract["criteria"][0], "status": "passed", "revision": store.game_revision(pid)}])
        version = store.history.capture(pid, kind="run_end", label="Synthetic public acceptance", run=run)
        assert version["accepted"]
        run["version_id"] = version["id"]
        store.save_run(run)
        yield creator, store, pid, source, version


def download(creator, pid, revision, kind):
    if kind == "publication":
        return creator.post(f"/api/projects/{pid}/publication/download", json=dict(
            scope="full", expected_revision=revision, public_content_confirmed=True))
    return creator.post("/api/publications/gallery/download", json=dict(
        title="Synthetic model collection", public_content_confirmed=True,
        games=[dict(project_id=pid, expected_revision=revision, scope="full")]))


def test_preview_and_publication_use_current_evidence_and_do_not_revive_an_old_pass(published_model):
    creator, store, pid, _, version = published_model
    first = creator.get(f"/api/projects/{pid}/preview?snapshot=true")
    assert first.status_code == 200, first.text
    assert first.json()["accepted"]
    assert first.json()["revision"] == version["evidence_revision"]
    assert first.json()["source_revision"] == version["revision"]
    assert creator.get(f"/api/projects/{pid}/publication").json()["accepted"]
    newer = dict(id=new_id("run"), project_id=pid, status="failed", mode="agent", tasks=[],
                 prompt="Synthetic newer failed attempt", error="Synthetic failure, no validation report",
                 created_at="2099-01-01T00:00:00Z", events=[])
    store.save_run(newer)
    assert not creator.get(f"/api/projects/{pid}/preview?snapshot=true").json()["accepted"]
    state = creator.get(f"/api/projects/{pid}/publication").json()
    assert not state["accepted"] and state["current_source_revision"] == version["revision"]
    assert store.history.get(pid, version["id"])["accepted"]


@pytest.mark.parametrize("kind", ["publication", "gallery"])
def test_model_exports_keep_both_identities_and_a_public_validation_scope(published_model, kind):
    creator, _, pid, _, version = published_model
    response = download(creator, pid, version["evidence_revision"], kind)
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        release = json.loads(archive.read("release.json"))
        item = release if kind == "publication" else release["games"][0]
        assert item["revision"] == version["evidence_revision"]
        assert item["source_revision"] == version["revision"]
        assert item["delivery"] == dict(accepted=True, state="passed", checked_revision=version["evidence_revision"],
            scope=dict(methods=["engine_validate"], devices=[], areas=[]))
        assert "PRIVATE_" not in json.dumps(release)
        path = "site/play/assets/model.glb" if kind == "publication" else f"site/games/{pid}/play/assets/model.glb"
        assert hashlib.sha256(archive.read(path)).hexdigest() == version["files"]["assets/model.glb"]["hash"]


@pytest.mark.parametrize("kind", ["publication", "gallery"])
def test_model_origin_change_blocks_stale_export_token_and_preserves_unverified_export(published_model, kind):
    creator, store, pid, source, version = published_model
    source.write_bytes(model_bytes("new-origin-before-export"))
    assert store.source_revision(pid) == version["revision"]
    assert download(creator, pid, version["evidence_revision"], kind).status_code == 409
    current = store.game_revision(pid)
    state = creator.get(f"/api/projects/{pid}/publication").json()
    assert not state["accepted"] and state["current_revision"] == current
    response = download(creator, pid, current, kind)
    assert response.status_code == 200, response.text
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        release = json.loads(archive.read("release.json"))
        item = release if kind == "publication" else release["games"][0]
        assert release["status"] == "exported"
        assert item["source_revision"] == version["revision"] and item["revision"] == current
        assert not item["delivery"]["accepted"] and item["delivery"]["state"] == "stale"
        assert item["delivery"]["checked_revision"] == version["evidence_revision"]
