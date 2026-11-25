"""Creation/upload retries use durable reservations, including interrupted effects."""
from concurrent.futures import ThreadPoolExecutor
import base64
import json
from pathlib import Path

import pytest

from conftest import FakeModel, reply
from ruojing import creation_requests
from ruojing.services import Services
from ruojing.storage import Storage
from test_api import client


PROJECT = dict(name="可恢复项目", engine="web", dimension="2d", description="合成测试", quality=None,
               parent_directory="", creation_stage="prototype", validation_brief=None)


def service(root):
    return Services.create(root, model=FakeModel(lambda *_: reply("unused")))


def upload(store, pid, request_id="attachment_one", **extra):
    return creation_requests.upload_asset(store, pid, request_id, **{
        "name": "参考.txt", "kind": "file", "content": b"synthetic local attachment",
        "source": "upload", "metadata": {"bytes": 26}, **extra})[0]


def test_project_retry_after_restart_preserves_id_defaults_and_deleted_tombstone(tmp_path, monkeypatch):
    body = {**PROJECT, "request_id": "creation_one"}
    with client(tmp_path, monkeypatch) as http:
        first = http.post("/api/projects", json=body)
        assert first.status_code == 200, first.text
        original = first.json()
        http.put("/api/settings", json={"creation": {"quality": "low", "project_directory": str(tmp_path / "another-parent")}})
        http.patch(f"/api/projects/{original['id']}", json=dict(name="用户已重命名", description="保留修改"))
    with client(tmp_path, monkeypatch) as restarted:
        replay = restarted.post("/api/projects", json=body)
        assert replay.status_code == 200, replay.text
        assert replay.json()["id"] == original["id"]
        assert replay.json()["name"] == "用户已重命名"
        assert replay.json()["directory"] == original["directory"]
        assert len(restarted.get("/api/projects").json()) == 1
        assert restarted.post("/api/projects", json={**body, "name": "不同内容"}).status_code == 409
        restarted.delete(f"/api/projects/{original['id']}")
        assert restarted.post("/api/projects", json=body).status_code == 409
        assert restarted.get("/api/projects").json() == []


def test_parallel_project_retries_share_one_resource(tmp_path):
    svc = service(tmp_path)
    try:
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: creation_requests.create_project(svc, PROJECT, "same-request"), range(4)))
        assert len({item["id"] for item in results}) == 1
        assert len(svc.storage.list_projects()) == 1
    finally:
        svc.preview.close()


def test_project_recovers_partial_initialization_in_reserved_external_directory(tmp_path, monkeypatch):
    import ruojing.storage as persistence
    root, parent = tmp_path / "data", tmp_path / "工程位置"
    svc = service(root)
    write = persistence._write_json

    def interrupted(path, data):
        if path.name == "project.json":
            raise OSError("模拟初始化中断")
        return write(path, data)

    monkeypatch.setattr(persistence, "_write_json", interrupted)
    payload = {**PROJECT, "parent_directory": str(parent)}
    with pytest.raises(OSError, match="模拟初始化中断"):
        creation_requests.create_project(svc, payload, "partial-project")
    directories = list(parent.iterdir())
    assert len(directories) == 1
    (directories[0] / "kept.txt").write_text("external user file", "utf-8")
    monkeypatch.setattr(persistence, "_write_json", write)
    restarted = service(root)
    try:
        project = creation_requests.create_project(restarted, payload, "partial-project")
        assert Path(project["directory"]) == directories[0]
        assert (directories[0] / "kept.txt").read_text("utf-8") == "external user file"
        assert len(list(parent.iterdir())) == 1
        assert len(restarted.storage.list_projects()) == 1
    finally:
        svc.preview.close()
        restarted.preview.close()


def test_ambiguous_external_directory_is_not_adopted_or_replaced(tmp_path, monkeypatch):
    import ruojing.storage as persistence
    svc = service(tmp_path / "data")
    parent = tmp_path / "external"
    write = persistence._write_json

    def fail_ownership(path, data):
        if path.name == ".creation-request.json" and data.get("workspace_ready"):
            raise OSError("模拟目录所有权确认失败")
        return write(path, data)

    monkeypatch.setattr(persistence, "_write_json", fail_ownership)
    payload = {**PROJECT, "parent_directory": str(parent)}
    with pytest.raises(OSError):
        creation_requests.create_project(svc, payload, "uncertain-project")
    workspace = next(parent.iterdir())
    (workspace / "index.html").write_text("do not overwrite", "utf-8")
    monkeypatch.setattr(persistence, "_write_json", write)
    try:
        with pytest.raises(creation_requests.CreationConflict, match="无法确认创建结果"):
            creation_requests.create_project(svc, payload, "uncertain-project")
        assert (workspace / "index.html").read_text("utf-8") == "do not overwrite"
        assert len(list(parent.iterdir())) == 1
        assert not svc.storage.list_projects()
    finally:
        svc.preview.close()


def test_project_keeps_registered_identity_if_final_receipt_is_lost(tmp_path, monkeypatch):
    svc = service(tmp_path)
    write = creation_requests._write_json

    def fail_done(path, record):
        if record.get("phase") == "done":
            raise OSError("模拟响应前中断")
        return write(path, record)

    monkeypatch.setattr(creation_requests, "_write_json", fail_done)
    with pytest.raises(OSError):
        creation_requests.create_project(svc, PROJECT, "lost-project-response")
    first = svc.storage.list_projects()[0]
    monkeypatch.setattr(creation_requests, "_write_json", write)
    monkeypatch.setattr(svc, "ensure_scaffold", lambda _: (_ for _ in ()).throw(AssertionError("must not scaffold a completed project twice")))
    try:
        assert creation_requests.create_project(svc, PROJECT, "lost-project-response")["id"] == first["id"]
        assert len(svc.storage.list_projects()) == 1
    finally:
        svc.preview.close()


def test_unconfirmed_scaffold_is_not_repeated_over_user_source(tmp_path, monkeypatch):
    svc = service(tmp_path)

    def interrupt(pid):
        (svc.storage.game_dir(pid) / "custom.js").write_text("user code", "utf-8")
        raise OSError("模拟脚手架中断")

    monkeypatch.setattr(svc, "ensure_scaffold", interrupt)
    with pytest.raises(OSError):
        creation_requests.create_project(svc, PROJECT, "uncertain-scaffold")
    project = svc.storage.list_projects()[0]
    try:
        with pytest.raises(creation_requests.CreationConflict, match="初始化结果尚不明确"):
            creation_requests.create_project(svc, PROJECT, "uncertain-scaffold")
        assert (svc.storage.game_dir(project["id"]) / "custom.js").read_text("utf-8") == "user code"
        assert len(svc.storage.list_projects()) == 1
    finally:
        svc.preview.close()


@pytest.mark.parametrize("edit_entry", [False, True], ids=["resume", "preserve-user-edit"])
def test_plugin_starter_retry_after_partial_write(tmp_path, monkeypatch, edit_entry):
    files = {"already.txt": "first", "remaining.txt": "second", "index.html": "<p>插件入口</p>"}
    kind = dict(key="demo", name="示例", engine="web", files=files)
    with client(tmp_path, monkeypatch) as http:
        plugin = http.post("/api/extensions/plugins", json={
            "name": "示例插件", "description": "初始化项目", "project_types": [kind],
        }).json()
        body = {**PROJECT, "plugin_type": plugin["id"] + "/demo", "request_id": "starter-retry"}
        store = http.app.state.services.storage
        write = store.write_game_files

        def interrupt(pid, writes, **kwargs):
            # Simulate a process stopping after its first atomic file replacement.
            write(pid, [item for item in writes if item[0] == "already.txt"], **kwargs)
            raise OSError("模拟安装中断")

        monkeypatch.setattr(store, "write_game_files", interrupt)
        assert http.post("/api/projects", json=body).status_code == 400
        project, = http.get("/api/projects").json()
        game = store.game_dir(project["id"])
        assert (game / "already.txt").read_text("utf-8") == "first"
        assert not (game / "remaining.txt").exists()
        if edit_entry:
            (game / "index.html").write_text("用户编辑的入口", "utf-8")
        (game / "notes.txt").write_text("用户笔记", "utf-8")
        http.delete("/api/extensions/plugins/" + plugin["id"], params={"version": plugin["version"]}).raise_for_status()

    with client(tmp_path, monkeypatch) as restarted:
        retry = restarted.post("/api/projects", json=body)
        if edit_entry:
            assert retry.status_code == 409 and "index.html" in retry.text
            assert (game / "index.html").read_text("utf-8") == "用户编辑的入口"
            assert not (game / "remaining.txt").exists()
        else:
            retry.raise_for_status()
            assert retry.json()["plugin_type_ready"]
            assert {name: (game / name).read_text("utf-8") for name in files} == files
            assert restarted.post("/api/projects", json=body).json()["id"] == project["id"]
        assert [p["id"] for p in restarted.get("/api/projects").json()] == [project["id"]]
        assert (game / "notes.txt").read_text("utf-8") == "用户笔记"


def test_upload_api_retries_conflicts_and_deleted_bytes(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=PROJECT).json()["id"]
        url = f"/api/projects/{pid}/uploads"
        body = dict(name="参考.txt", data=base64.b64encode(b"same bytes").decode(), request_id="upload-one")
        first = http.post(url, json=body)
        assert first.status_code == 200, first.text
        asset = first.json()
        assert http.post(url, json=body).json()["id"] == asset["id"]
        for patch in ({"name": "其他.txt"}, {"data": base64.b64encode(b"different").decode()}):
            assert http.post(url, json={**body, **patch}).status_code == 409
        store = http.app.state.services.storage
        store.asset_path(pid, asset).unlink()
        assert http.post(url, json=body).status_code == 409
        assert not store.asset_path(pid, asset).exists()
        assert len(store.list_assets(pid)) == 1


def test_parallel_uploads_and_restart_keep_one_asset_and_metadata_fingerprint(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("上传测试", "web", "2d")["id"]
    with ThreadPoolExecutor(max_workers=4) as pool:
        assets = list(pool.map(lambda _: upload(store, pid), range(4)))
    assert len({item["id"] for item in assets}) == 1
    assert len(store.list_assets(pid)) == 1
    restarted = Storage(tmp_path)
    assert upload(restarted, pid)["id"] == assets[0]["id"]
    with pytest.raises(creation_requests.CreationConflict):
        upload(restarted, pid, metadata={"bytes": 26, "purpose": "different meaning"})
    (store.project_dir(pid) / "assets.json").write_text("[]", "utf-8")
    with pytest.raises(creation_requests.CreationConflict):
        upload(restarted, pid)
    assert restarted.list_assets(pid) == []


def test_upload_reuses_reserved_path_after_bytes_written_but_before_registration(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    pid = store.create_project("半完成上传", "web", "2d")["id"]
    write = creation_requests._atomic_write

    def interrupt_after_file(path, data):
        write(path, data)
        raise OSError("模拟文件写入后崩溃")

    monkeypatch.setattr(creation_requests, "_atomic_write", interrupt_after_file)
    with pytest.raises(OSError):
        upload(store, pid)
    paths = list((store.project_dir(pid) / "assets/files").iterdir())
    assert len(paths) == 1 and store.list_assets(pid) == []
    monkeypatch.setattr(creation_requests, "_atomic_write", write)
    restarted = Storage(tmp_path)
    asset = upload(restarted, pid)
    assert restarted.asset_path(pid, asset) == paths[0]
    assert len(restarted.list_assets(pid)) == 1
    assert len(list(paths[0].parent.iterdir())) == 1


def test_upload_recovers_index_publication_when_completion_receipt_is_lost(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    pid = store.create_project("回执丢失", "web", "2d")["id"]
    write = creation_requests._write_json

    def fail_done(path, record):
        if record.get("phase") == "done":
            raise OSError("模拟最终回执丢失")
        return write(path, record)

    monkeypatch.setattr(creation_requests, "_write_json", fail_done)
    with pytest.raises(OSError):
        upload(store, pid)
    first = store.list_assets(pid)[0]
    monkeypatch.setattr(creation_requests, "_write_json", write)
    assert upload(Storage(tmp_path), pid)["id"] == first["id"]
    assert len(store.list_assets(pid)) == 1


def test_ambiguous_upload_registration_does_not_resurrect_a_missing_index_entry(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    pid = store.create_project("登记中断", "web", "2d")["id"]
    original = store.add_asset
    monkeypatch.setattr(store, "add_asset", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("模拟登记失败")))
    with pytest.raises(OSError):
        upload(store, pid)
    monkeypatch.setattr(store, "add_asset", original)
    with pytest.raises(creation_requests.CreationConflict, match="已删除或改变"):
        upload(Storage(tmp_path), pid)
    assert store.list_assets(pid) == []


def test_missing_or_corrupt_creation_reservation_is_not_silently_replaced(tmp_path, monkeypatch):
    svc = service(tmp_path)
    monkeypatch.setattr(svc.storage, "materialize_project", lambda *args, **kwargs: (_ for _ in ()).throw(OSError("模拟创建前崩溃")))
    with pytest.raises(OSError):
        creation_requests.create_project(svc, PROJECT, "uncertain-missing-directory")
    try:
        with pytest.raises(creation_requests.CreationConflict, match="无法确认"):
            creation_requests.create_project(svc, PROJECT, "uncertain-missing-directory")
        receipt = next((tmp_path / "runtime/creation_requests").glob("*.json"))
        receipt.write_text("{broken", "utf-8")
        with pytest.raises(creation_requests.CreationConflict, match="记录无法读取"):
            creation_requests.create_project(svc, PROJECT, "uncertain-missing-directory")
        assert svc.storage.list_projects() == []
    finally:
        svc.preview.close()


@pytest.mark.parametrize("operation,changes", [
    ("project", None), ("project", {"engine": None}), ("project", {"workspace_path": []}),
    ("upload", None), ("upload", {"path": None}), ("upload", {"path": "assets/files/unrelated.txt"}),
])
def test_structurally_damaged_receipt_returns_409_and_preserves_original_resources(tmp_path, monkeypatch, operation, changes):
    with client(tmp_path, monkeypatch) as http:
        project_body = {**PROJECT, "request_id": "resource-shape-project"}
        project = http.post("/api/projects", json=project_body).json()
        pid = project["id"]
        upload_body = dict(name="kept.txt", data=base64.b64encode(b"original asset bytes").decode(),
                           request_id="resource-shape-upload")
        asset = http.post(f"/api/projects/{pid}/uploads", json=upload_body).json()
        store = http.app.state.services.storage
        source_path = store.game_dir(pid) / "index.html"
        original_source = source_path.read_bytes()
        asset_path = store.asset_path(pid, asset)
        original_asset = asset_path.read_bytes()
        receipts = tmp_path / "runtime/creation_requests"
        receipt = next(path for path in receipts.glob("*.json")
                       if json.loads(path.read_text("utf-8"))["operation"] == operation)
        record = json.loads(receipt.read_text("utf-8"))
        record["resource"] = {} if changes is None else {**record["resource"], **changes}
        receipt.write_text(json.dumps(record), "utf-8")
        damaged = receipt.read_bytes()
        result = (http.post("/api/projects", json=project_body) if operation == "project" else
                  http.post(f"/api/projects/{pid}/uploads", json=upload_body))
        assert result.status_code == 409, result.text
        assert "请求记录无法读取" in result.json()["detail"]
        assert receipt.read_bytes() == damaged
        assert len(store.list_projects()) == len(store.list_assets(pid)) == 1
        assert source_path.read_bytes() == original_source and asset_path.read_bytes() == original_asset
