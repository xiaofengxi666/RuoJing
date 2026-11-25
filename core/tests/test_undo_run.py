import pytest

from conftest import creator_client


@pytest.fixture
def completed_run(monkeypatch, tmp_path):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "profile"))
    with creator_client(monkeypatch) as http:
        store = http.app.state.services.storage
        pid = store.create_project("Undo", "web", "2d")["id"]
        store.write_game_file(pid, "player.gd", "before")
        store.write_game_bytes(pid, "deleted.bin", b"\x00\xff")
        base = store.history.capture(pid, kind="run_start", label="Before")
        store.write_game_file(pid, "player.gd", "generated")
        store.write_game_file(pid, "new.txt", "generated")
        store.delete_game_file(pid, "deleted.bin", expected_revision=base["files"]["deleted.bin"]["hash"])
        run = dict(id="run_fixture", project_id=pid, status="completed")
        store.history.capture(pid, kind="run_end", label="After", run=run, parent_id=base["id"])
        yield http, store, pid


def submit(http, endpoint, preview, **decisions):
    return http.post(endpoint, json=dict(version_id=preview["version_id"], expected_revision=preview["revision"],
                                         decisions=decisions))


@pytest.mark.parametrize("decision", ["keep", "restore"])
def test_undo_preserves_unrelated_edits_and_requires_current_conflict_choices(completed_run, decision):
    http, store, pid = completed_run
    endpoint = f"/api/projects/{pid}/undo-run"
    store.write_game_file(pid, "player.gd", "hand edited")
    preview = http.get(endpoint).json()
    assert {row["path"] for row in preview["files"] if row["conflict"]} == {"player.gd"}
    assert submit(http, endpoint, preview).status_code == 409
    store.write_game_file(pid, "player.gd", "another edit")
    choice = {"player.gd": decision}
    assert submit(http, endpoint, preview, **choice).status_code == 409
    assert store.read_game_file(pid, "new.txt") == "generated"
    preview = http.get(endpoint).json()
    store.write_game_file(pid, "README.md", "my notes after preview")
    response = submit(http, endpoint, preview, **choice)
    assert response.status_code == 200, response.text
    assert store.read_game_file(pid, "README.md") == "my notes after preview"
    assert store.read_game_file(pid, "player.gd") == ("another edit" if decision == "keep" else "before")
    assert not (store.game_dir(pid) / "new.txt").exists()
    assert store.read_game_bytes_snapshot(pid, "deleted.bin")[0] == b"\x00\xff"
    backup = store.history.get(pid, response.json()["backup_id"])
    assert store.history.blob(pid, backup["files"]["player.gd"]) == b"another edit"
    assert http.get(endpoint).json() is None
    assert submit(http, endpoint, preview, **choice).status_code == 409


def test_undo_recovers_partial_write_and_keeps_later_edits(completed_run, monkeypatch):
    http, store, pid = completed_run
    endpoint = f"/api/projects/{pid}/undo-run"
    with monkeypatch.context() as patch:
        def interrupted_write(*args, **kwargs):
            raise OSError("write interrupted")
        patch.setattr(store, "write_game_bytes", interrupted_write)
        assert submit(http, endpoint, http.get(endpoint).json()).status_code == 409
    assert not (store.game_dir(pid) / "new.txt").exists()
    store.write_game_file(pid, "README.md", "edited during recovery")
    store.history.recover_restore(pid)
    assert store.read_game_file(pid, "README.md") == "edited during recovery"
    assert store.read_game_file(pid, "player.gd") == "before"
    assert not (store.history.root(pid) / "restore.json").exists()
    assert http.get(endpoint).json() is None


def test_latest_snapshot_must_be_a_run_output(completed_run):
    http, store, pid = completed_run
    store.history.capture(pid, kind="canvas", label="Canvas sync")
    assert http.get(f"/api/projects/{pid}/undo-run").json() is None


def test_undo_resumes_after_deleting_last_file_in_replacement_directory(completed_run, monkeypatch):
    http, store, pid = completed_run
    endpoint = f"/api/projects/{pid}/undo-run"
    store.write_game_file(pid, "level", "original")
    base = store.history.capture(pid, kind="run_start", label="Before layout change")
    store.delete_game_file(pid, "level", expected_revision=base["files"]["level"]["hash"])
    child = "level/parts/scene.txt"
    store.write_game_file(pid, child, "generated")
    run = dict(id="run_layout", project_id=pid, status="completed")
    store.history.capture(pid, kind="run_end", label="After layout change", run=run, parent_id=base["id"])
    preview = http.get(endpoint).json()

    # Keep a user's empty directory too. Catch the conflict before starting the transaction.
    user_dir = store.game_dir(pid) / "level" / "notes"
    user_dir.mkdir()
    assert submit(http, endpoint, preview).status_code == 409
    assert user_dir.is_dir() and store.read_game_file(pid, child) == "generated"
    assert not (store.history.root(pid) / "restore.json").exists()
    user_dir.rmdir()

    delete = store.delete_game_file
    def interrupted_delete(*args, **kwargs):
        delete(*args, **kwargs)
        raise OSError("interrupted before empty directory cleanup")

    with monkeypatch.context() as patch:
        patch.setattr(store, "delete_game_file", interrupted_delete)
        assert submit(http, endpoint, preview).status_code == 409
    assert not (store.game_dir(pid) / child).exists()
    assert (store.game_dir(pid) / "level" / "parts").is_dir()
    store.history.recover_restore(pid)
    assert store.read_game_bytes_snapshot(pid, "level")[0] == b"original"
    assert http.get(endpoint).json() is None
