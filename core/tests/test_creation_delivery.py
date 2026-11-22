"""Functional creation flow tests using isolated example projects; no model calls."""
import hashlib
import io
import json
import urllib.request
import zipfile

import pytest

from conftest import creator_client


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    with creator_client(monkeypatch) as client:
        yield client


def read_url(url):
    with urllib.request.urlopen(url, timeout=5) as response:
        return response.read()


def test_example_preview_does_not_create_a_project(creator):
    before = creator.app.state.services.storage.list_projects()
    response = creator.get("/api/examples/meteor-dodge/preview")
    assert response.status_code == 200
    url = response.json()["url"]
    assert b"<html" in read_url(url)
    assert b"TRIAL = false" in read_url(url.replace("index.html", "src/config.js"))
    assert creator.app.state.services.storage.list_projects() == before
    assert creator.get("/api/examples/meteor-dodge/preview").json()["url"] == url


def test_loaded_snapshot_keeps_its_assets_after_source_edit(creator):
    pid = creator.post("/api/examples/memory-match/remix").json()["id"]
    store = creator.app.state.services.storage
    store.write_game_file(pid, ".gitignore", "local-only")
    first = creator.get(f"/api/projects/{pid}/preview?snapshot=true").json()
    assert first["snapshot"] and not first["accepted"]
    assert first["revision"] == store.game_revision(pid)
    original = read_url(first["url"].replace("index.html", "src/config.js"))
    store.write_game_file(pid, "src/config.js", "export const TRIAL = false; // new edition\n")
    assert read_url(first["url"].replace("index.html", "src/config.js")) == original
    second = creator.get(f"/api/projects/{pid}/preview?snapshot=true").json()
    assert second["revision"] != first["revision"] and second["url"] != first["url"]
    assert b"new edition" in read_url(second["url"].replace("index.html", "src/config.js"))
    assert len(store.history.list(pid)) == 1  # Previews do not add source-history entries.


@pytest.mark.parametrize(("engine", "folder"), [
    ("godot", "web"), ("aot", "web"), ("unity", "web"), ("cocos", "web-desktop")
])
def test_play_panel_freezes_only_the_browser_export_and_refreshes_after_rebuild(creator, engine, folder):
    svc = creator.app.state.services
    store = svc.storage
    pid = store.create_project("试玩导出", engine, "2d")["id"]
    store.write_game_file(pid, ".gitignore", "build/")
    store.write_game_file(pid, "build/windows/readme.txt", "desktop release")
    export = f"build/{folder}"
    store.write_game_file(pid, f"{export}/index.html", "<html>expedition</html>")
    store.write_game_bytes(pid, f"{export}/data/game.pck", b"first pack")
    store.write_game_bytes(pid, f"{export}/game.wasm", b"wasm")
    store.write_game_file(pid, f"{export}/.metadata", "local-only")

    def snapshot():
        response = creator.get(f"/api/projects/{pid}/preview?snapshot=true")
        assert response.status_code == 200, response.text
        return response.json()

    first = snapshot()
    assert first["snapshot"] and first["revision"] == store.game_revision(pid)
    assert b"expedition" in read_url(first["url"])
    assert read_url(first["url"].replace("index.html", "game.wasm")) == b"wasm"
    frozen_files = next(iter(svc.preview.frozen.values()))[1]
    assert set(frozen_files) == {f"{export}/{name}" for name in ("index.html", "data/game.pck", "game.wasm")}
    assert snapshot()["url"] == first["url"]
    store.write_game_bytes(pid, f"{export}/data/game.pck", b"second pack")
    second = snapshot()
    assert first["revision"] == second["revision"] and first["url"] != second["url"]
    assert read_url(first["url"].replace("index.html", "data/game.pck")) == b"first pack"
    assert read_url(second["url"].replace("index.html", "data/game.pck")) == b"second pack"


@pytest.mark.parametrize("scope", ["trial", "full"])
def test_publication_contains_selected_build_and_deployment_instructions(creator, scope):
    pid = creator.post("/api/examples/neon-breakout/remix").json()["id"]
    state = creator.get(f"/api/projects/{pid}/publication").json()
    assert state["trial"] and not state["issues"] and not state["accepted"]
    response = creator.post(f"/api/projects/{pid}/publication/download", json=dict(
        scope=scope, expected_revision=state["current_revision"], public_content_confirmed=True))
    assert response.status_code == 200, response.text
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    assert {"README.md", "Dockerfile", "release.json", "site/index.html", "site/play/index.html"} <= set(archive.namelist())
    expected = b"TRIAL = true" if scope == "trial" else b"TRIAL = false"
    assert expected in archive.read("site/play/src/config.js")
    assert not any("/trial/" in name for name in archive.namelist())
    release = json.loads(archive.read("release.json"))
    assert release["revision"] == state["current_revision"] and release["status"] == "exported"
    for item in release["files"]:
        data = archive.read("site/" + item["path"])
        assert len(data) == item["size"] and hashlib.sha256(data).hexdigest() == item["sha256"]
    assert b"./play/index.html" in archive.read("site/index.html")
    assert creator.app.state.services.storage.game_revision(pid) == state["current_revision"]


def test_publication_requires_refresh_after_a_later_edit(creator):
    pid = creator.post("/api/examples/meteor-dodge/remix").json()["id"]
    state = creator.get(f"/api/projects/{pid}/publication").json()
    creator.app.state.services.storage.write_game_file(pid, "src/config.js", "export const TRIAL = false; // later edit")
    response = creator.post(f"/api/projects/{pid}/publication/download", json=dict(
        scope="full", expected_revision=state["current_revision"], public_content_confirmed=True))
    assert response.status_code == 409
    assert "版本已改变" in response.json()["detail"]
