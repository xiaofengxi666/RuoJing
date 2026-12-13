import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing import run_staging as stage
from ruojing import storage
from ruojing.engines.base import BuildResult
from ruojing.runtime.team import Team
from ruojing.storage import FileConflictError, Storage
from ruojing.web_artifact import DSL_ENTRY, DSL_WEB, record_web_build, web_build_files


@pytest.fixture
def web_project(tmp_path):
    store = Storage(tmp_path / "home")
    project = store.create_project("网页暂存测试", "web", "2d")
    pid = project["id"]
    store.write_game_bytes(pid, "index.html", b"<!doctype html><html><body><h1>v1</h1></body></html>")
    store.write_game_bytes(pid, "main.js", b"export const SPEED = 1;\n")
    store.write_game_bytes(pid, "old.js", b"export const OLD = true;\n")
    return store, pid, store.published_game_dir(pid)


def test_generic_stage_diff_summary_multi_candidate_and_atomic_publish(web_project):
    store, pid, live = web_project
    (live / ".git").write_text("gitdir: ../meta")

    cand_a = stage.begin(store, pid, "run_a")
    cand_b = stage.begin(store, pid, "run_b")
    assert cand_a != cand_b
    assert not (cand_a / ".git").exists()
    assert not stage.changed(store, pid, "run_a")

    (cand_a / "main.js").write_bytes(b"export const SPEED = 2;\n")
    (cand_a / "new.js").write_bytes(b"export const ADDED = 1;\n")
    (cand_a / "old.js").unlink()

    (cand_b / "main.js").write_bytes(b"export const SPEED = 9;\n")

    diff_a = stage.diff_summary(store, pid, "run_a")
    assert diff_a == {
        "added": ["new.js"],
        "modified": ["main.js"],
        "deleted": ["old.js"],
        "changed": ["main.js", "new.js", "old.js"],
    }
    candidates = stage.list_candidates(store, pid)
    assert [item["candidate_id"] for item in candidates] == ["run_a", "run_b"]
    assert all(item["changed"] and item["status"] == "staged" for item in candidates)

    # Live directory remains untouched while both candidates exist.
    assert (live / "main.js").read_bytes() == b"export const SPEED = 1;\n"
    assert (live / "old.js").is_file()

    rev_a = stage.revision(store, pid, "run_a")
    published = stage.publish(store, pid, "run_a", expected_revision=rev_a)
    assert published == ["main.js", "new.js", "old.js"]
    assert (live / "main.js").read_bytes() == b"export const SPEED = 2;\n"
    assert (live / "new.js").read_bytes() == b"export const ADDED = 1;\n"
    assert not (live / "old.js").exists()
    assert (live / ".git").read_text() == "gitdir: ../meta"

    # Second candidate now detects live moved past its baseline and refuses to clobber.
    with pytest.raises(FileConflictError, match="main.js"):
        stage.publish(store, pid, "run_b", expected_revision=stage.revision(store, pid, "run_b"))

    # Idempotent retry of run_a does not overwrite subsequent live edits.
    (live / "main.js").write_bytes(b"export const SPEED = 42;\n")
    assert stage.publish(store, pid, "run_a", expected_revision=rev_a) == published
    assert (live / "main.js").read_bytes() == b"export const SPEED = 42;\n"

    stage.clear_candidate(store, pid, "run_a")
    stage.clear_candidate(store, pid, "run_b")
    assert stage.list_candidates(store, pid) == []


def test_generic_stage_recovers_interrupted_publish_and_rejects_external_tampering(web_project, monkeypatch):
    store, pid, live = web_project
    candidate = stage.begin(store, pid, "run_retry")
    (candidate / "index.html").write_bytes(b"<!doctype html><html><body><h1>v2</h1></body></html>")
    (candidate / "main.js").write_bytes(b"export const SPEED = 3;\n")
    validated = stage.revision(store, pid, "run_retry")

    def partial(project_id, writes, deletes):
        name, data, digest = writes[0]
        store.write_game_bytes(project_id, name, data, expected_revision=digest)
        raise OSError("simulated crash")

    with monkeypatch.context() as patch:
        patch.setattr(store, "apply_game_changes", partial)
        with pytest.raises(OSError, match="simulated crash"):
            stage.publish(store, pid, "run_retry", expected_revision=validated)

    # Unrelated external modification during recovery must be rejected.
    (live / "main.js").write_bytes(b"export const SPEED = 999;\n")
    with pytest.raises(FileConflictError):
        stage.publish(store, pid, "run_retry", expected_revision=validated)

    # Restoring the unapplied file allows the recorded transaction to complete cleanly.
    (live / "main.js").write_bytes(b"export const SPEED = 1;\n")
    stage.publish(Storage(store.root.parent), pid, "run_retry", expected_revision=validated)
    assert (live / "index.html").read_bytes() == b"<!doctype html><html><body><h1>v2</h1></body></html>"
    assert (live / "main.js").read_bytes() == b"export const SPEED = 3;\n"


def test_dsl_web_receipt_isolated_during_staged_run_and_promoted_on_publish(tmp_path):
    store = Storage(tmp_path / "home")
    project = store.create_project("DSL 暂存", "dsl", "2d")
    pid = project["id"]
    live = store.published_game_dir(pid)
    store.write_game_bytes(pid, "game.rj", b"game v1\n")
    # Simulate rjc compiler outputting export/web/index.html directly on disk.
    (live / DSL_ENTRY).parent.mkdir(parents=True, exist_ok=True)
    (live / DSL_ENTRY).write_bytes(b"<!doctype html><html><body>v1</body></html>")
    live_src = store.source_revision(pid)
    record_web_build(store, pid, live_src, ["index.html"])
    live_rev = store.game_revision(pid)
    assert web_build_files(store, pid, live_rev) == frozenset({"index.html"})

    candidate = stage.begin(store, pid, "run_dsl")
    with store.use_game_dir(pid, candidate):
        # Before rebuilding inside candidate, reading falls back cleanly to live receipt.
        assert web_build_files(store, pid, live_rev) == frozenset({"index.html"})
        store.write_game_bytes(pid, "game.rj", b"game v2\n")
        (candidate / DSL_ENTRY).write_bytes(b"<!doctype html><html><body>v2</body></html>")
        (candidate / DSL_WEB / "app.js").write_bytes(b"console.log('v2');\n")
        staged_src = store.source_revision(pid)
        record_web_build(store, pid, staged_src, ["index.html", "app.js"])
        staged_rev = store.game_revision(pid)
        assert web_build_files(store, pid, staged_rev) == frozenset({"index.html", "app.js"})

    # Outside the staged context, live DSL receipt is still valid and untouched!
    assert web_build_files(store, pid, live_rev) == frozenset({"index.html"})

    # Publishing promotes both the files (including compiled export/web/) and the DSL web build receipt atomically.
    stage.publish(store, pid, "run_dsl", expected_revision=stage.revision(store, pid, "run_dsl"))
    assert store.game_revision(pid) == staged_rev
    assert web_build_files(store, pid, staged_rev) == frozenset({"index.html", "app.js"})


def test_web_team_run_with_staged_workspace_isolates_live_until_publish_and_smokes_candidate(services, monkeypatch):
    live_snapshots = []
    smoked_urls = []

    def model(messages, tools):
        if not tools:
            return reply("已完成暂存修改并发布。")
        results = tool_results(messages)
        if not results:
            return reply("", call("write_file", path="tuning.js", content="export const STAGE_MARKER = 'v2';\n"))
        if len(results) == 1:
            return reply("", call("engine_validate"))
        if len(results) == 2:
            return reply("", call("engine_run"))
        return reply("验证通过")

    svc = services(model)
    svc.settings.update({"agent": {"staged_run_workspace": True}})
    project = svc.storage.create_project("Web 暂存闭环", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    live = svc.storage.published_game_dir(pid)

    original_validate = svc.engines["web"].validate

    async def validate_spy(game_dir):
        assert game_dir != live
        assert (game_dir / "tuning.js").is_file()
        assert not (live / "tuning.js").exists()
        live_snapshots.append((live / "tuning.js").exists())
        return await original_validate(game_dir)

    async def smoke_spy(url):
        # _browser_smoke must serve a frozen snapshot of the staged directory, not live published dir.
        smoked_urls.append(url)
        from urllib.request import urlopen
        staged_tuning_url = url.rsplit("/", 1)[0] + "/tuning.js"
        with urlopen(staged_tuning_url, timeout=5) as response:
            body = response.read().decode("utf-8")
        assert "STAGE_MARKER" in body
        assert not (live / "tuning.js").exists()
        return BuildResult(True, "run", "staged smoke ok")

    monkeypatch.setattr(svc.engines["web"], "validate", validate_spy)
    monkeypatch.setattr(svc.engines["web"], "smoke", smoke_spy)

    async def execute():
        team = Team(svc)
        run = team.start(pid, "新增参数模块并验证", mode="expert", role="web_engineer",
                         permission_mode="full", full_access_confirmed=True)
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed", run["error"]
    assert live_snapshots == [False, False]
    assert len(smoked_urls) == 1
    assert "tuning.js" in run["staged_publication"]["files"]
    assert (live / "tuning.js").read_text("utf-8") == "export const STAGE_MARKER = 'v2';\n"
    assert not run.get("staged_candidate")
    assert not stage.staged_dir(svc.storage, pid, run["id"]).parent.exists()


def test_web_team_run_staged_workspace_preserves_live_on_external_conflict_and_failure(services):
    live_dir_ref = {}

    def model(messages, tools):
        if not tools:
            return reply("总结")
        results = tool_results(messages)
        if not results:
            return reply("", call("write_file", path="feature.js", content="export const FEATURE = 1;\n"))
        if len(results) == 1:
            # Simulate an external edit to the live folder while the staged run is active.
            (live_dir_ref["live"] / "user_edit.txt").write_text("user owns this", encoding="utf-8")
            return reply("", call("engine_validate"))
        return reply("写入完成")

    svc = services(model)
    svc.settings.update({"agent": {"staged_run_workspace": True}})
    project = svc.storage.create_project("Web 外部冲突保护", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    live = svc.storage.published_game_dir(pid)
    live_dir_ref["live"] = live

    async def execute():
        team = Team(svc)
        run = team.start(pid, "增加特性模块", mode="expert", role="web_engineer",
                         permission_mode="full", full_access_confirmed=True)
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "incomplete"
    assert "user_edit.txt" in run["error"]
    assert (live / "user_edit.txt").read_text("utf-8") == "user owns this"
    assert not (live / "feature.js").exists()
    # Staged candidate is preserved on disk for inspection / manual recovery.
    assert (stage.staged_dir(svc.storage, pid, run["id"]) / "feature.js").is_file()


def test_web_team_run_default_off_writes_directly_without_staging(services):
    def model(messages, tools):
        if not tools:
            return reply("完成")
        results = tool_results(messages)
        if not results:
            return reply("", call("write_file", path="direct.js", content="export const DIRECT = true;\n"))
        if len(results) == 1:
            return reply("", call("engine_validate"))
        return reply("完成")

    svc = services(model)
    project = svc.storage.create_project("默认关闭暂存", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    live = svc.storage.published_game_dir(pid)

    async def execute():
        team = Team(svc)
        run = team.start(pid, "直接写入测试", mode="expert", role="web_engineer",
                         permission_mode="full", full_access_confirmed=True)
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed", run["error"]
    assert "staged_publication" not in run
    assert (live / "direct.js").is_file()
    assert not (svc.storage.project_dir(pid) / "runtime" / "run-staging").exists()


def test_large_binary_assets_are_hardlinked_cow_and_isolated_on_atomic_replace(web_project, monkeypatch):
    import os

    store, pid, live = web_project
    big_asset = b"\x89PNG\r\n\x1a\n" + (b"A" * (stage.HARDLINK_MIN_BYTES + 1024))
    small_asset = b"\x89PNG\r\n\x1a\n" + b"small"
    store.write_game_bytes(pid, "assets/hero.png", big_asset)
    store.write_game_bytes(pid, "assets/icon.png", small_asset)

    candidate = stage.begin(store, pid, "run_cow")
    assert os.path.samefile(live / "assets/hero.png", candidate / "assets/hero.png")
    assert not os.path.samefile(live / "assets/icon.png", candidate / "assets/icon.png")
    assert not os.path.samefile(live / "main.js", candidate / "main.js")

    # Replacing via Storage's atomic write breaks the hardlink without mutating live.
    new_asset = b"\x89PNG\r\n\x1a\n" + (b"B" * (stage.HARDLINK_MIN_BYTES + 1024))
    with store.use_game_dir(pid, candidate):
        store.write_game_bytes(pid, "assets/hero.png", new_asset)
    assert (live / "assets/hero.png").read_bytes() == big_asset
    assert (candidate / "assets/hero.png").read_bytes() == new_asset
    assert not os.path.samefile(live / "assets/hero.png", candidate / "assets/hero.png")

    # Cross-volume or unsupported hardlink falls back cleanly to copy.
    def fail_link(src, dst):
        raise OSError("cross-device link")

    monkeypatch.setattr(stage.os, "link", fail_link)
    fallback_candidate = stage.begin(store, pid, "run_fallback")
    assert (fallback_candidate / "assets/hero.png").read_bytes() == big_asset
    assert not os.path.samefile(live / "assets/hero.png", fallback_candidate / "assets/hero.png")

    # Publishing the replaced asset updates live atomically.
    rev = stage.revision(store, pid, "run_cow")
    assert stage.publish(store, pid, "run_cow", expected_revision=rev) == ["assets/hero.png"]
    assert (live / "assets/hero.png").read_bytes() == new_asset

