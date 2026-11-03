"""Storage accounting and destructive cleanup must stay inside the dedicated cache."""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import creator_client

from ruojing import storage_api


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    # These fixtures lay out exact byte counts, including intentionally malformed
    # projects. Resident scheduling has its own lifecycle tests and stays idle here.
    from ruojing.always_on import AlwaysOn
    monkeypatch.setattr(AlwaysOn, "start", lambda self: None)
    # A source checkout with the bundled Blender launcher seeds library.json at
    # startup. These exact-byte fixtures model an installation without that bundle.
    from ruojing import library
    monkeypatch.setattr(library, "mcp_for_blender", lambda: None)
    with creator_client(monkeypatch) as client:
        yield client


@pytest.fixture
def index_bytes(http, tmp_path):
    # Startup recovery creates the SQLite index even before the first project.
    # It is real storage, belongs to other_bytes, and must survive cache cleanup.
    index = tmp_path / "run-index.sqlite3"
    assert index.read_bytes().startswith(b"SQLite format 3\x00")
    return index.stat().st_size


def write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def directory_link(link, target):
    try:
        link.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            pytest.skip("Directory symlinks unavailable")
        import _winapi
        _winapi.CreateJunction(str(target), str(link))


def test_empty_projects_include_runtime_index(http, tmp_path, index_bytes):
    response = http.get("/api/storage")
    assert response.status_code == 200
    info = response.json()
    assert info["total_bytes"] > 0
    assert 0 <= info["available_bytes"] <= info["total_bytes"]
    assert info["used_bytes"] == info["other_bytes"] == index_bytes
    for field in ("project_bytes", "asset_bytes", "cache_bytes", "skipped_entries"):
        assert info[field] == 0
    assert info["usage_by_project"] == []
    assert Path(info["data_path"]) == tmp_path.resolve()


def test_accounting_has_no_overlap_and_keeps_orphan_projects(http, tmp_path, monkeypatch, index_bytes):
    metadata = json.dumps({"name": "示例项目"}, ensure_ascii=False).encode("utf-8")
    files = {
        "projects/prj_first/project.json": metadata,
        "projects/prj_first/game/index.html": b"game",
        "projects/prj_first/game/.godot/imported.bin": b"engine cache",
        "projects/prj_first/runs/run.json": b"{}",
        "projects/prj_first/assets/images/preview.png": b"image data",
        "projects/prj_orphan/assets/models/a.glb": b"model",
        "projects/prj_broken/project.json": b"invalid JSON",
        "cache/nested/download.bin": b"temporary cache",
        "library.json": b"{}",
        "usage.jsonl": b"usage",
        "settings.json": b"{}",
    }
    for relative, data in files.items():
        write(tmp_path, relative, data)
    monkeypatch.setattr(storage_api.shutil, "disk_usage", lambda _: SimpleNamespace(total=10000, free=6000))

    info = http.get("/api/storage").json()
    assert info["total_bytes"] == 10000 and info["available_bytes"] == 6000
    assert info["used_bytes"] == sum(map(len, files.values())) + index_bytes
    assert info["asset_bytes"] == len(b"image data") + len(b"model")
    assert info["cache_bytes"] == len(b"temporary cache")
    assert info["other_bytes"] == len(b"{}usage{}") + index_bytes
    assert info["project_bytes"] == len(metadata) + len(b"gameengine cache{}invalid JSON")
    assert info["used_bytes"] == sum(info[key] for key in ("project_bytes", "asset_bytes", "cache_bytes", "other_bytes"))
    assert info["usage_by_project"] == [
        {"project_id": "prj_first", "name": "示例项目", "bytes": len(metadata) + len(b"gameengine cache{}image data")},
        {"project_id": "prj_broken", "name": "prj_broken", "bytes": len(b"invalid JSON")},
        {"project_id": "prj_orphan", "name": "prj_orphan", "bytes": len(b"model")},
    ]


def test_cleanup_only_deletes_dedicated_cache(http, tmp_path, index_bytes):
    kept = {
        "projects/prj_first/project.json": b"{}",
        "projects/prj_first/game/.godot/engine.tmp": b"engine",
        "projects/prj_first/game/node_modules/a.js": b"dependency",
        "projects/prj_first/game/Temp/scene.tmp": b"engine temp",
        "projects/prj_first/assets/images/a.png": b"image",
        "projects/prj_first/runs/run.json": b"history",
        "projects/prj_first/.project.json.tmp": b"pending write",
        "library.json": b"{}",
        "settings.json": b"{}",
        ".settings.json.tmp": b"pending settings",
        "usage.jsonl": b"usage",
        "run-index.sqlite3": (tmp_path / "run-index.sqlite3").read_bytes(),
    }
    for relative, data in kept.items():
        write(tmp_path, relative, data)
    write(tmp_path, "cache/a.tmp", b"123")
    write(tmp_path, "cache/sub/download.bin", b"4567")
    response = http.post("/api/storage/clean")
    assert response.status_code == 200
    assert response.json() == {"cleaned_bytes": 7, "skipped_entries": 0, "failed_entries": 0}
    assert not (tmp_path / "cache/a.tmp").exists()
    assert not (tmp_path / "cache/sub/download.bin").exists()
    assert all((tmp_path / relative).read_bytes() == data for relative, data in kept.items())
    info = http.get("/api/storage").json()
    assert info["cache_bytes"] == 0
    assert info["used_bytes"] == sum(map(len, kept.values()))
    assert http.post("/api/storage/clean").json()["cleaned_bytes"] == 0


def test_missing_cache_is_idempotent(http, tmp_path):
    assert not (tmp_path / "cache").exists()
    for _ in range(2):
        assert http.post("/api/storage/clean").json() == {
            "cleaned_bytes": 0, "skipped_entries": 0, "failed_entries": 0,
        }
    assert not (tmp_path / "cache").exists()


@pytest.mark.parametrize("relative", ["cache", "cache/linked", "projects/linked"])
def test_linked_directories_are_neither_counted_nor_cleaned(tmp_path, relative):
    root = tmp_path / "data"
    root.mkdir()
    outside = tmp_path / "outside"
    original = write(outside, "keep.bin", b"preserve external data")
    link = root / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    directory_link(link, outside)
    try:
        info = storage_api.storage_info(root)
        assert info["used_bytes"] == 0 and info["skipped_entries"] == 1
        result = storage_api.clean_cache(root)
        assert result["cleaned_bytes"] == 0
        assert original.read_bytes() == b"preserve external data"
    finally:
        if os.name == "nt":
            os.rmdir(link)
        else:
            link.unlink()


def test_internal_cache_link_cannot_delete_project_data(tmp_path):
    asset = write(tmp_path, "projects/prj_first/assets/a.bin", b"preserve asset")
    link = tmp_path / "cache"
    directory_link(link, asset.parent)
    try:
        assert storage_api.clean_cache(tmp_path) == {"cleaned_bytes": 0, "skipped_entries": 1, "failed_entries": 0}
        info = storage_api.storage_info(tmp_path)
        assert info["used_bytes"] == info["asset_bytes"] == len(b"preserve asset")
        assert asset.read_bytes() == b"preserve asset"
    finally:
        if os.name == "nt":
            os.rmdir(link)
        else:
            link.unlink()


def test_locked_cache_file_reports_failure_without_claiming_reclaimed_bytes(http, tmp_path, monkeypatch):
    locked = write(tmp_path, "cache/locked.bin", b"locked")
    write(tmp_path, "cache/free.bin", b"free")
    unlink = Path.unlink

    def unlink_unless_locked(path, *args, **kwargs):
        if path == locked:
            raise PermissionError("locked")
        return unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink_unless_locked)
    result = http.post("/api/storage/clean").json()
    assert result == {"cleaned_bytes": 4, "skipped_entries": 0, "failed_entries": 1}
    assert locked.read_bytes() == b"locked"
    assert http.get("/api/storage").json()["cache_bytes"] == 6


def test_unreadable_directory_reports_partial_statistics(http, tmp_path, monkeypatch, index_bytes):
    write(tmp_path, "cache/private/secret.bin", b"unreadable")
    write(tmp_path, "cache/public.bin", b"public")
    scandir = os.scandir

    def scan_readable(path):
        if Path(path) == tmp_path / "cache/private":
            raise PermissionError("denied")
        return scandir(path)

    monkeypatch.setattr(storage_api.os, "scandir", scan_readable)
    info = http.get("/api/storage").json()
    assert info["cache_bytes"] == 6
    assert info["other_bytes"] == index_bytes
    assert info["used_bytes"] == 6 + index_bytes
    assert info["skipped_entries"] == 1
    result = http.post("/api/storage/clean").json()
    assert result == {"cleaned_bytes": 6, "skipped_entries": 1, "failed_entries": 0}


def test_active_run_blocks_cleanup(http, tmp_path):
    cached = write(tmp_path, "cache/in-progress.bin", b"working")
    http.app.state.team.active["running"] = SimpleNamespace(done=lambda: False)
    try:
        response = http.post("/api/storage/clean")
        assert response.status_code == 409 and "任务结束" in response.json()["detail"]
        assert cached.read_bytes() == b"working"
    finally:
        http.app.state.team.active.clear()
    assert http.post("/api/storage/clean").json()["cleaned_bytes"] == 7


def test_disk_failure_returns_actionable_error(http, monkeypatch):
    def unavailable(_):
        raise PermissionError("denied")
    monkeypatch.setattr(storage_api.shutil, "disk_usage", unavailable)
    response = http.get("/api/storage")
    assert response.status_code == 503
    assert "访问权限" in response.json()["detail"]


def test_regular_file_named_cache_is_not_cleanable(http, tmp_path, index_bytes):
    cached = write(tmp_path, "cache", b"regular file")
    info = http.get("/api/storage").json()
    assert info["cache_bytes"] == 0 and info["other_bytes"] == 12 + index_bytes
    assert http.post("/api/storage/clean").json()["cleaned_bytes"] == 0
    assert cached.read_bytes() == b"regular file"
