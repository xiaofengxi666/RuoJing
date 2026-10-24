import asyncio
import json
import os

import pytest

from conftest import creator_client, reply, call
from ruojing.history import HistoryError
from ruojing.runtime.team import Team
from ruojing.storage import FileConflictError, Storage, _write_json, new_id


@pytest.fixture
def project(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("历史测试", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "before\n")
    return store, pid


def test_exact_binary_add_delete_diff_restore_and_backup(project):
    store, pid = project
    store.write_game_bytes(pid, "media/image.bin", b"\x00\xff\x01")
    first = store.history.capture(pid, kind="run_start", label="初始")
    store.delete_game_file(pid, "media/image.bin", expected_revision=first["files"]["media/image.bin"]["hash"])
    store.write_game_file(pid, "index.html", "after\n")
    store.write_game_file(pid, "src/new.js", "created")
    last = store.history.capture(pid, kind="run_end", label="修改", parent_id=first["id"])
    diff = store.history.diff(pid, last["id"])
    assert {c["path"]: c["status"] for c in diff["changes"]} == {
        "index.html": "modified", "media/image.bin": "deleted", "src/new.js": "added"}
    assert "-before" in diff["changes"][0]["diff"] and "+after" in diff["changes"][0]["diff"]
    assert diff["changes"][1]["binary"]
    result = store.history.restore(pid, first["id"], last["revision"])
    assert store.game_revision(pid) == first["revision"]
    assert store.read_game_bytes_snapshot(pid, "media/image.bin")[0] == b"\x00\xff\x01"
    assert not (store.game_dir(pid) / "src/new.js").exists()
    assert result["version"]["restored_from"] == first["id"]
    assert store.history.get(pid, result["backup_id"])["revision"] == last["revision"]
    store.history.restore(pid, result["backup_id"], first["revision"])
    assert store.game_revision(pid) == last["revision"]


def test_conflict_and_corruption_never_overwrite_current(project):
    store, pid = project
    version = store.history.capture(pid, kind="run_start", label="before")
    store.write_game_file(pid, "index.html", "new edit")
    current = store.game_revision(pid)
    with pytest.raises(FileConflictError):
        store.history.restore(pid, version["id"], version["revision"])
    entry = version["files"]["index.html"]
    (store.history.root(pid) / "objects" / entry["hash"]).write_bytes(b"damaged")
    with pytest.raises(HistoryError, match="损坏"):
        store.history.restore(pid, version["id"], current)
    assert store.read_game_file(pid, "index.html") == "new edit"
    assert not list(store.history.root(pid).glob("stage-*"))


def test_completed_is_not_accepted_without_current_qa_and_experience(project):
    store, pid = project
    revision = store.game_revision(pid)
    run = dict(id="run_test", project_id=pid, status="completed", final_qa_id="qa", final_playtest_id="play", tasks=[
        dict(id="qa", qa=dict(passed=True, checks={action: dict(ok=True, revision=revision) for action in ("validate", "run")})),
        dict(id="play", experience=dict(passed=True, revision="old"))])
    assert not store.history.capture(pid, kind="run_end", label="stale", run=run)["accepted"]
    run["tasks"][1]["experience"]["revision"] = revision
    version = store.history.capture(pid, kind="run_end", label="valid", run=run)
    assert version["accepted"]
    run["tasks"][0]["qa"]["passed"] = False
    assert store.history.get(pid, version["id"])["evidence"]["tasks"][0]["qa"]["passed"]


@pytest.mark.parametrize("after_swap", [False, True])
def test_restart_recovers_interrupted_directory_swap(project, after_swap):
    store, pid = project
    base = store.history.capture(pid, kind="run_start", label="original")
    root = store.history.root(pid)
    stage, backup = root / "stage-test", root / "backup-test"
    stage.mkdir()
    (stage / "index.html").write_bytes(b"restored")
    identity = new_id("ver")
    state = dict(stage=stage.name, backup=backup.name, before_id=base["id"], after_id=identity,
                 target_id=base["id"], label="test")
    _write_json(root / "restore.json", state)
    os.replace(store.game_dir(pid), backup)
    if after_swap:
        os.replace(stage, store.project_dir(pid) / "game")
    restarted = Storage(store.root.parent)
    restarted.history.recover_restore(pid)
    assert restarted.read_game_file(pid, "index.html") == ("restored" if after_swap else "before\n")
    assert not (root / "restore.json").exists() and not backup.exists() and not stage.exists()
    if after_swap:
        assert restarted.history.get(pid, identity)["kind"] == "restore"


def test_failed_directory_swap_preserves_original(project, monkeypatch):
    store, pid = project
    version = store.history.capture(pid, kind="run_start", label="test")
    original = os.replace
    def fail_stage(source, target):
        if str(source).split(os.sep)[-1].startswith("stage-"):
            raise OSError("locked by editor")
        return original(source, target)
    monkeypatch.setattr(os, "replace", fail_stage)
    with pytest.raises(OSError):
        store.history.restore(pid, version["id"], version["revision"])
    assert store.read_game_file(pid, "index.html") == "before\n"
    store.history.recover_restore(pid)
    assert not (store.history.root(pid) / "restore.json").exists()


def test_snapshots_survive_restart_are_idempotent_and_isolated(project):
    store, pid = project
    identity = new_id("ver")
    version = store.history.capture(pid, kind="run_start", label="test", identity=identity)
    store.write_game_file(pid, "index.html", "changed")
    assert store.history.capture(pid, kind="run_start", label="test", identity=identity) == version
    restarted = Storage(store.root.parent)
    assert len(restarted.history.list(pid)) == 1
    other = store.create_project("other", "web", "2d")["id"]
    with pytest.raises(KeyError):
        restarted.history.get(other, identity)
    with pytest.raises(KeyError):
        restarted.history.get(pid, "../../project")


def test_diff_caps_output_and_records_binary_without_decoding(project):
    store, pid = project
    store.write_game_bytes(pid, "large.txt", b"x" * 250000)
    version = store.history.capture(pid, kind="run_start", label="large")
    detail = store.history.diff(pid, version["id"])
    change = next(c for c in detail["changes"] if c["path"] == "large.txt")
    assert change["truncated"] and not change["diff"]


def test_restore_refuses_to_destroy_embedded_repository(project):
    store, pid = project
    version = store.history.capture(pid, kind="run_start", label="clean")
    repo = store.game_dir(pid) / ".git"
    repo.mkdir()
    (repo / "HEAD").write_text("keep my repository", "utf-8")
    with pytest.raises(HistoryError, match="版本库数据"):
        store.history.restore(pid, version["id"], store.game_revision(pid))
    assert (repo / "HEAD").read_text("utf-8") == "keep my repository"


def test_restore_does_not_swap_internal_folder_for_external_workspace(project, tmp_path):
    store, pid = project
    version = store.history.capture(pid, kind="run_start", label="clean")
    external = tmp_path / "external"
    external.mkdir()
    (external / "index.html").write_text("external source", "utf-8")
    store.update_project(pid, workspace_path=str(external))
    with pytest.raises(FileConflictError, match="工程已发生变化"):
        store.history.restore(pid, version["id"], version["revision"])
    assert (external / "index.html").read_text("utf-8") == "external source"


def test_team_captures_each_run_and_diff_against_its_start(services):
    def script(messages, tools):
        if messages[-1]["role"] == "tool":
            return reply("done")
        return reply("", call("write_file", path="note.md", content="new file"))
    service = services(script)
    pid = service.storage.create_project("team", "web", "2d")["id"]
    async def scenario():
        team = Team(service)
        run = team.start(pid, "write a note", mode="expert", role="web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "completed"
        version = service.storage.history.get(pid, run["version_id"])
        assert version["parent_id"] == run["base_version_id"]
        assert not version["accepted"]  # A lone engineer cannot grant acceptance.
        assert any(c["path"] == "note.md" for c in service.storage.history.diff(pid, version["id"])["changes"])
    asyncio.run(scenario())


def test_history_api_checks_busy_revision_auth_and_project_scope(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = client.post("/api/projects", json=dict(name="测试", engine="web", dimension="2d")).json()["id"]
        store.write_game_file(pid, "index.html", "old")
        version = store.history.capture(pid, kind="run_start", label="old")
        store.write_game_file(pid, "index.html", "current")
        url = f"/api/projects/{pid}/versions"
        current = client.get(url).json()["current_revision"]
        assert client.get(url + "/" + version["id"]).status_code == 200
        assert client.get(url, headers={"Authorization": ""}).status_code == 401
        run = dict(id="run_busy", project_id=pid, status="interrupted", created_at="now")
        store.save_run(run)
        target = url + "/" + version["id"] + "/restore"
        assert client.post(target, json=dict(expected_revision=current)).status_code == 409
        run["status"] = "cancelled"
        store.save_run(run)
        assert client.post(target, json=dict(expected_revision=version["revision"])).status_code == 409
        assert client.post(target, json=dict(expected_revision=current)).status_code == 200
        assert store.read_game_file(pid, "index.html") == "old"


def test_run_events_split_jsonl_and_stat_hash_cache(project):
    store, pid = project
    run = dict(
        id="run_split_test",
        project_id=pid,
        status="running",
        created_at="2026-10-17T00:00:00Z",
        events=[dict(seq=1, type="run.status", data={"status": "running"})],
    )
    store.save_run(run)
    run_json_path = store.project_dir(pid) / "runs" / "run_split_test.json"
    events_log_path = store.project_dir(pid) / "runs" / "run_split_test.events.jsonl"
    raw_run = json.loads(run_json_path.read_text("utf-8"))
    assert "events" not in raw_run
    assert events_log_path.is_file()

    # Append a second event incrementally
    run["events"].append(dict(seq=2, type="run.status", data={"status": "completed"}))
    store.save_run(run)
    loaded = store.find_run("run_split_test")
    assert [e["seq"] for e in loaded["events"]] == [1, 2]

    # Verify (mtime_ns, size) stat hash cache is populated and invalidated on modification
    d1, s1 = store.game_file_digest(pid, "index.html")
    assert len(store._stat_hash_cache) >= 1
    store.write_game_file(pid, "index.html", "modified content\n")
    d2, s2 = store.game_file_digest(pid, "index.html")
    assert d1 != d2 and s1 != s2


def test_run_events_log_survives_torn_line_after_restart(project):
    from ruojing.storage import Storage
    store, pid = project
    run = dict(id="run_torn", project_id=pid, status="running", created_at="2026-10-17T00:00:00Z",
               events=[dict(seq=1, type="a"), dict(seq=2, type="b")])
    store.save_run(run)
    log = store.project_dir(pid) / "runs" / "run_torn.events.jsonl"
    with log.open("ab") as stream:
        stream.write(b'{"seq": 3, "type": "half-wri')  # 进程在写一行的中途崩溃
    restarted = Storage(store.root.parent)
    run["events"] += [dict(seq=3, type="c"), dict(seq=4, type="d")]
    restarted.save_run(run)
    assert [e["seq"] for e in restarted.find_run("run_torn")["events"]] == [1, 2, 3, 4]
    # 只看状态的列表不读取事件日志
    listed = next(r for r in restarted.list_runs(pid, include_events=False) if r["id"] == "run_torn")
    assert "events" not in listed
