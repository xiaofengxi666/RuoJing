import asyncio

import pytest

from ruojing import godot_staging as stage
from ruojing import storage
from ruojing.storage import FileConflictError, Storage


@pytest.fixture
def project(tmp_path):
    live = tmp_path / "existing"
    live.mkdir()
    (live / "project.godot").write_text("config_version=5")
    store = Storage(tmp_path / "home")
    pid = store.create_project("双脚本", "godot", "2d", source_directory=str(live))["id"]
    for name, data in {"scripts/main.gd": b"old entry", "scripts/ui.gd": b"old UI", "assets/old.bin": b"original",
                       "build/web/index.pck": b"existing export", ".godot/uid_cache.bin": b"cached"}.items():
        store.write_game_bytes(pid, name, data)
    return store, pid, "run_stage", live


def test_staging_retries_a_transient_windows_directory_lock(project, monkeypatch):
    store, pid, rid, _ = project
    original = storage.os.rename
    calls = []

    def rename(source, target):
        calls.append((source, target))
        if len(calls) == 1:
            locked = PermissionError("sharing violation")
            locked.winerror = 32
            raise locked
        return original(source, target)

    monkeypatch.setattr(storage.os, "rename", rename)
    candidate = stage.begin(store, pid, rid)
    assert len(calls) == 2 and calls[0] == calls[1]
    assert (candidate / "scripts/main.gd").read_bytes() == b"old entry"


def test_stage_is_private_durable_and_preserves_export_and_cache(project):
    store, pid, rid, live = project
    (live / ".git").write_text("gitdir: ../metadata")
    candidate = stage.begin(store, pid, rid)
    assert not (candidate / ".git").exists()
    assert not stage.changed(store, pid, rid)
    assert stage.revision(store, pid, rid) == store.source_revision(pid)
    (candidate / "scripts/main.gd").write_bytes(b"new entry")
    (candidate / "assets/old.bin").unlink()
    (candidate / "assets/new.bin").write_bytes(b"\0\xff" * 2000)
    reopened = Storage(store.root.parent)
    assert stage.begin(reopened, pid, rid) == candidate
    assert not (candidate / "build").exists() and not (candidate / ".godot").exists()
    assert (live / "scripts/main.gd").read_bytes() == b"old entry"
    assert stage.changed(reopened, pid, rid)

    validated = stage.revision(reopened, pid, rid)
    with reopened.use_game_dir(pid, candidate):
        result = stage.publish(reopened, pid, rid, expected_revision=validated)
        assert reopened.game_dir(pid) == candidate
    assert set(result) == {"scripts/main.gd", "assets/new.bin", "assets/old.bin"}
    assert reopened.source_revision(pid) == validated
    assert (live / "build/web/index.pck").read_bytes() == b"existing export"
    assert (live / ".git").read_text() == "gitdir: ../metadata"
    assert (live / ".godot/uid_cache.bin").read_bytes() == b"cached"
    assert not (live / "assets/old.bin").exists()
    assert (live / "assets/new.bin").read_bytes() == b"\0\xff" * 2000
    # An idempotent completion retry must not overwrite a later user's save.
    (live / "scripts/main.gd").write_bytes(b"my next game")
    assert stage.publish(reopened, pid, rid, expected_revision=validated) == result
    assert (live / "scripts/main.gd").read_bytes() == b"my next game"


def test_publish_rejects_stale_validation_and_external_edits(project):
    store, pid, rid, live = project
    candidate = stage.begin(store, pid, rid)
    (candidate / "scripts/main.gd").write_bytes(b"new entry")
    validated = stage.revision(store, pid, rid)
    (candidate / "scripts/ui.gd").write_bytes(b"later candidate UI")
    with pytest.raises(FileConflictError, match="验收后"):
        stage.publish(store, pid, rid, expected_revision=validated)
    (live / "scripts/other.gd").write_bytes(b"user change")
    with pytest.raises(FileConflictError, match="other.gd"):
        stage.publish(store, pid, rid, expected_revision=stage.revision(store, pid, rid))
    assert (live / "scripts/main.gd").read_bytes() == b"old entry"
    assert (live / "scripts/other.gd").read_bytes() == b"user change"


def test_retry_recovers_interrupted_source_publish(project, monkeypatch):
    store, pid, rid, live = project
    candidate = stage.begin(store, pid, rid)
    for name in ("scripts/main.gd", "scripts/ui.gd"):
        (candidate / name).write_bytes(b"new")
    validated = stage.revision(store, pid, rid)

    def partial(pid, writes, deletes):
        name, data, digest = writes[0]
        store.write_game_bytes(pid, name, data, expected_revision=digest)
        raise OSError("simulated interruption")

    with monkeypatch.context() as patch:
        patch.setattr(store, "apply_game_changes", partial)
        with pytest.raises(OSError, match="simulated"):
            stage.publish(store, pid, rid, expected_revision=validated)
    # Do not treat an unrelated external change as part of our interrupted write.
    (live / "scripts/ui.gd").write_bytes(b"external UI")
    with pytest.raises(FileConflictError):
        stage.publish(store, pid, rid, expected_revision=validated)
    (live / "scripts/ui.gd").write_bytes(b"old UI")
    stage.publish(Storage(store.root.parent), pid, rid, expected_revision=validated)
    assert (live / "scripts/ui.gd").read_bytes() == (live / "scripts/main.gd").read_bytes() == b"new"


def test_locked_second_file_rolls_back_first(project, monkeypatch):
    store, pid, rid, live = project
    candidate = stage.begin(store, pid, rid)
    for name in ("scripts/main.gd", "scripts/ui.gd"):
        (candidate / name).write_bytes(b"new")
    original = storage._atomic_write

    def write(path, data):
        if path == live / "scripts/ui.gd":
            raise PermissionError("file in use")
        original(path, data)

    monkeypatch.setattr(storage, "_atomic_write", write)
    with pytest.raises(PermissionError):
        stage.publish(store, pid, rid, expected_revision=stage.revision(store, pid, rid))
    assert (live / "scripts/main.gd").read_bytes() == b"old entry"
    assert (live / "scripts/ui.gd").read_bytes() == b"old UI"


def test_export_only_run_publishes_verified_package_and_preserves_unrelated_outputs(project):
    store, pid, rid, live = project
    (live / "build/web/notes.txt").write_bytes(b"owner file")
    candidate = stage.begin(store, pid, rid)
    web = candidate / "build/web"
    web.mkdir(parents=True)
    (web / "index.html").write_bytes(b"web page")
    (web / "index.pck").write_bytes(b"new package")
    other = candidate / "build/windows/game.exe"
    other.parent.mkdir(parents=True)
    other.write_bytes(b"unrecorded")
    with store.use_game_dir(pid, candidate):
        assert not stage.changed(store, pid, rid)
        stage.record_export(store, pid, rid, "web")
        assert stage.changed(store, pid, rid)
        validated = stage.revision(store, pid, rid)
        (web / "index.pck").write_bytes(b"tampered")
        with pytest.raises(FileConflictError, match="重新导出"):
            stage.publish(store, pid, rid, expected_revision=validated)
        (web / "index.pck").write_bytes(b"new package")
        (live / "build/web/index.pck").write_bytes(b"user package")
        with pytest.raises(FileConflictError, match="index.pck"):
            stage.publish(store, pid, rid, expected_revision=validated)
        assert not (live / "build/web/index.html").exists()
        (live / "build/web/index.pck").write_bytes(b"existing export")
        (candidate / "scripts/ui.gd").write_bytes(b"new UI")
        with pytest.raises(FileConflictError, match="重新导出"):
            stage.publish(store, pid, rid, expected_revision=stage.revision(store, pid, rid))
        stage.record_export(store, pid, rid, "web")
        changed = stage.publish(store, pid, rid, expected_revision=stage.revision(store, pid, rid))
    assert set(changed) == {"build/web/index.html", "build/web/index.pck", "scripts/ui.gd"}
    assert (live / "build/web/index.html").read_bytes() == b"web page"
    assert (live / "build/web/index.pck").read_bytes() == b"new package"
    assert (live / "build/web/notes.txt").read_bytes() == b"owner file"
    assert not (live / "build/windows/game.exe").exists()


def test_engine_export_registers_outputs_through_the_expert_workflow(services, tmp_path_factory, monkeypatch):
    from conftest import call, reply, tool_results
    from ruojing.engines.base import BuildResult
    from ruojing.runtime.team import Team

    def engineer(messages, tools):
        if not tool_results(messages):
            return reply("", call("engine_export", target="web"))
        return reply("导出完成")

    live = tmp_path_factory.mktemp("game")
    (live / "project.godot").write_text("config_version=5")
    svc = services(engineer)
    project = svc.storage.create_project("导出", "godot", "2d", source_directory=str(live))

    async def export(game_dir, target):
        assert target == "web" and game_dir != live
        output = game_dir / "build/web"
        output.mkdir(parents=True)
        (output / "index.html").write_bytes(b"entry")
        (output / "index.pck").write_bytes(b"package")
        return BuildResult(True, "export", "导出成功", ["build/web/index.html"])

    async def validate(game_dir):
        assert game_dir != live and not (live / "build").exists()
        return BuildResult(True, "validate", "启动成功", details={"godot_playable": "startup"})

    monkeypatch.setattr(svc.engine_for(project), "availability", lambda: (True, "test adapter"))
    monkeypatch.setattr(svc.engine_for(project), "export", export)
    monkeypatch.setattr(svc.engine_for(project), "validate_playable", validate)

    async def generate():
        team = Team(svc)
        run = team.start(project["id"], "导出网页供试玩", mode="expert", role="godot_engineer",
                         permission_mode="full", full_access_confirmed=True)
        await team.active[run["id"]]
        return run

    run = asyncio.run(generate())
    assert run["status"] == "completed", run["error"]
    assert set(run["godot_publication"]["files"]) == {"build/web/index.html", "build/web/index.pck"}
    assert (live / "build/web/index.pck").read_bytes() == b"package"
    assert not stage.staged_dir(svc.storage, project["id"], run["id"]).parent.exists()
    stage.clear_candidate(svc.storage, project["id"], run["id"])
