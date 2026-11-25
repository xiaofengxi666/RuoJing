"""Project locations exercise real files, authenticated APIs and restart-safe source restores."""
import io
import asyncio
import json
import zipfile
from pathlib import Path
from urllib.request import urlopen

import pytest

from conftest import creator_client, FakeModel, reply, call
from ruojing.config import Settings
from ruojing.storage import FileConflictError, PathError, Storage
from test_storage_api import directory_link


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "app-data"))
    with creator_client(monkeypatch) as client:
        yield client


def create(http, **extra):
    response = http.post("/api/projects", json={"name": "我的游戏", "engine": "web", "dimension": "2d", **extra})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("external", [False, True])
def test_creator_archive_restores_source_assets_and_history(http, tmp_path, external):
    project = create(http, parent_directory=str(tmp_path / "external") if external else "")
    store = http.app.state.services.storage
    pid = project["id"]
    store.write_game_file(pid, "notes.txt", "版本一")
    version = store.history.capture(pid, kind="manual", label="第一版")
    store.write_game_file(pid, "notes.txt", "版本二")
    file = store.new_asset_path(pid, "file", ".txt")
    file.write_text("未导入工程的素材", encoding="utf-8")
    asset = store.add_asset(pid, "file", file, name="素材", source="upload")
    store.update_project(pid, expert_roles=["producer"])
    downloaded = http.get(f"/api/projects/{pid}/transfer")
    downloaded.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as package:
        assert "workspace.json" in package.namelist() and "game/notes.txt" in package.namelist()
        assert json.loads(package.read("project.json"))["workspace_path"] is None
    def restore(data):
        return http.post("/api/projects/transfer", content=data, headers={"Content-Type": "application/zip"})
    assert restore(downloaded.content).status_code == 409
    assert store.read_game_file(pid, "notes.txt") == "版本二"
    http.delete(f"/api/projects/{pid}").raise_for_status()
    damaged = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(downloaded.content)) as original, zipfile.ZipFile(damaged, "w") as changed:
        for name in original.namelist():
            changed.writestr(name, b"wrong data" if name == "game/notes.txt" else original.read(name))
    assert restore(damaged.getvalue()).status_code == 422
    assert not store.project_dir(pid).exists()
    restored = restore(downloaded.content)
    assert restored.status_code == 201, restored.text
    assert restored.json()["id"] == pid and restored.json()["workspace_path"] is None
    assert restored.json()["expert_roles"] == ["producer"] and restored.json()["preview_url"] == project["preview_url"]
    assert store.game_dir(pid) == store.project_dir(pid) / "game"
    assert store.asset_path(pid, store.get_asset(pid, asset["id"])).read_text("utf-8") == "未导入工程的素材"
    assert store.read_game_file(pid, "notes.txt") == "版本二"
    store.history.restore(pid, version["id"], store.game_revision(pid))
    assert store.read_game_file(pid, "notes.txt") == "版本一"
    if external:
        assert (Path(project["directory"]) / "notes.txt").read_text("utf-8") == "版本二"


def test_empty_creator_archive(http, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    (empty / "index.html").write_text("", encoding="utf-8")
    opened = http.post("/api/projects/open", json=dict(name="空工程", engine="web", dimension="2d", directory=str(empty)))
    opened.raise_for_status()
    pid = opened.json()["id"]
    (empty / "index.html").unlink()
    package = http.get(f"/api/projects/{pid}/transfer")
    package.raise_for_status()
    http.delete(f"/api/projects/{pid}").raise_for_status()
    restored = http.post("/api/projects/transfer", content=package.content)
    assert restored.status_code == 201, restored.text
    assert restored.json()["preview_url"] is None and Path(restored.json()["directory"]).is_dir()


def test_opened_project_rules_are_local_versioned_and_use_the_knowledge_budget(http, tmp_path):
    from ruojing.library import context_prompt

    game = tmp_path / "existing-web"
    game.mkdir()
    (game / "index.html").write_text("<canvas></canvas>", "utf-8")
    (tmp_path / "AGENTS.md").write_text("PARENT-RULE", "utf-8")
    (game / "AGENTS.md").write_text("RULE-V1", "utf-8-sig")
    opened = http.post("/api/projects/open", json=dict(name="existing", directory=str(game), engine="web", dimension="2d"))
    opened.raise_for_status()
    pid = opened.json()["id"]

    def preview(**kwargs):
        response = http.post("/api/context/preview", json=dict(project_id=pid, prompt="检查规则", **kwargs))
        response.raise_for_status()
        return response.json()

    first = preview()
    rule = first["knowledge"][0]
    assert rule["content"] == "RULE-V1" and rule["source_revision"] in rule["source"]
    assert "RULE-V1" in context_prompt(first, "web_engineer")
    assert not preview(knowledge_enabled=False)["knowledge"]
    (game / "AGENTS.md").write_text("RULE-V2\n" * 2100, "utf-8")
    changed = preview()["knowledge_catalog"][0]
    assert changed["source_revision"] != rule["source_revision"] and len(changed["content"]) == 16000
    assert "前 16000 字" in changed["source"]
    assert "RULE-V1" in context_prompt(first, "web_engineer")
    (game / "AGENTS.md").write_bytes(b"valid prefix\n" * 6000 + b"\xff")
    assert not preview()["knowledge_catalog"]
    (game / "AGENTS.md").unlink()
    assert "PARENT-RULE" not in context_prompt(preview(), "web_engineer")


def test_rules_freeze_by_task_path_and_restore_the_saved_directory_versions(http):
    from ruojing.runtime.team import Team

    project = create(http)
    services = http.app.state.services
    root = services.storage.game_dir(project["id"])
    plugin_dir = root / "addons" / "menu kit"
    plugin_dir.mkdir(parents=True)
    dotted_dir = root / "plugins" / "ui.v2"
    dotted_dir.mkdir(parents=True)
    (root / "levels").mkdir()
    (root / "AGENTS.md").write_text("ROOT-RULE", encoding="utf-8")
    (root / "addons" / "AGENTS.md").write_text("PLUGIN-V1", encoding="utf-8")
    (plugin_dir / "AGENTS.md").write_text("MENU-KIT", encoding="utf-8")
    (dotted_dir / "AGENTS.md").write_text("DOTTED-RULE", encoding="utf-8")
    (root / "levels" / "AGENTS.md").write_text("LEVEL-V1", encoding="utf-8")
    team = http.app.state.team
    role = services.roles["web_engineer"]
    tasks = [team._task("plugin", role.id, "插件", "修改「`addons/menu kit`」，忽略口号「只需完整交付」中的伪路径。",
                        required_artifacts=["addons/menu.js"]),
             team._task("level", role.id, "关卡", "修改 levels/room.js"),
             team._task("directory", role.id, "核对规则", "检查 `addons` 和 `plugins/ui.v2`。")]
    context = services.context_snapshot(project, "制作", [])
    context["task_rules"] = {}
    run = dict(id="run_scoped_rules", project_id=project["id"], context=context, created_at="2026-11-25",
               prompt="制作", status="interrupted", tasks=tasks)
    team._emit(run, "plan.created", {"tasks": tasks})
    services.storage.save_run(run)
    plugin, level = (run["context"]["task_rules"][key] for key in ("plugin", "level"))
    assert [item["title"] for item in plugin["knowledge"]] == ["addons/AGENTS.md", "addons/menu kit/AGENTS.md"]
    assert [item["title"] for item in level["knowledge"]] == ["levels/AGENTS.md"]
    plugin_prompt, level_prompt, directory_prompt = [team._system(role, project, run, task=task) for task in tasks]
    assert "ROOT-RULE" in plugin_prompt and "PLUGIN-V1" in plugin_prompt and "LEVEL-V1" not in plugin_prompt
    assert "ROOT-RULE" in level_prompt and "LEVEL-V1" in level_prompt and "PLUGIN-V1" not in level_prompt
    assert "MENU-KIT" in plugin_prompt and "MENU-KIT" not in level_prompt
    assert "PLUGIN-V1" in directory_prompt and "DOTTED-RULE" in directory_prompt
    assert "LEVEL-V1" not in directory_prompt and "MENU-KIT" not in directory_prompt
    assert plugin_prompt.count("ROOT-RULE") == level_prompt.count("ROOT-RULE") == 1
    (root / "addons" / "AGENTS.md").write_text("PLUGIN-V2", encoding="utf-8")
    restarted = Team(services)
    saved = restarted.get(run["id"])
    restarted._emit(saved, "plan.created", {"tasks": saved["tasks"]})
    restored = restarted._system(role, project, saved, task=saved["tasks"][0])
    assert "PLUGIN-V1" in restored and "PLUGIN-V2" not in restored
    assert plugin["knowledge"][0]["source_revision"] in plugin["knowledge"][0]["source"]


def test_directory_rules_share_knowledge_budgets_and_remain_task_local(http, monkeypatch):
    from ruojing.library import PINNED_KNOWLEDGE_BUDGET
    from ruojing.project_rules import freeze_task_rules
    from ruojing.tools.knowledge import ReadKnowledgeArgs, ToolFailure, read_knowledge

    services, team = http.app.state.services, http.app.state.team
    project = create(http)
    root = services.storage.game_dir(project["id"])
    (root / "AGENTS.md").write_text("R" * PINNED_KNOWLEDGE_BUDGET, "utf-8")
    for directory in ["addons", "addons/ui", "levels"]:
        (root / directory).mkdir()
        (root / directory / "AGENTS.md").write_text(f"saved rules for {directory}", "utf-8")
    role = "web_engineer"
    tasks = [team._task("menu", role, "插件", "修改菜单"), team._task("room", role, "关卡", "修改 levels/")]
    tasks[0]["owned_files"] = ["res://addons/ui/menu.js"]
    context = services.context_snapshot(project, "制作", [])
    run = dict(id="run_directory_budget", project_id=project["id"], tasks=tasks, context=context)
    freeze_task_rules(services, run, tasks)
    assert "task_rules" not in context  # Pre-feature runs keep their original snapshot.
    context.update(task_rules={}, knowledge_enabled=False)
    freeze_task_rules(services, run, tasks)
    assert context["task_rules"] == {}
    context["knowledge_enabled"] = True
    monkeypatch.setattr("ruojing.project_rules.MAX_CATALOG_KNOWLEDGE", 1)
    freeze_task_rules(services, run, tasks)
    menu = context["task_rules"]["menu"]
    assert not menu["knowledge"] and menu["knowledge_catalog"][0]["title"] == "addons/AGENTS.md"
    indexed, = menu["knowledge_index"]
    assert indexed["title"] == "addons/ui/AGENTS.md" and "content" not in indexed
    (root / indexed["title"]).unlink()
    args = ReadKnowledgeArgs(knowledge_id=indexed["id"])
    assert "saved rules for addons/ui" in asyncio.run(read_knowledge(team._ctx(run, "menu", role), args))
    with pytest.raises(ToolFailure):
        asyncio.run(read_knowledge(team._ctx(run, "room", role), args))


def test_default_parent_per_project_override_and_legacy_location(http, tmp_path):
    default = tmp_path / "默认工程"
    result = http.put("/api/settings", json={"creation": {"project_directory": str(default)}})
    assert result.status_code == 200, result.text
    first = create(http)
    assert Path(first["directory"]) == default / "我的游戏"
    assert (default / "我的游戏/index.html").is_file()
    second = create(http)
    assert second["directory"] != first["directory"]
    override = create(http, parent_directory=str(tmp_path / "other"))
    assert Path(override["directory"]).parent == tmp_path / "other"
    managed = create(http, parent_directory="")
    store = http.app.state.services.storage
    assert Path(managed["directory"]) == store.project_dir(managed["id"]) / "game"
    assert not managed["workspace_path"]
    restarted = Storage(store.root.parent)
    assert restarted.game_dir(first["id"]) == Path(first["directory"])
    assert len(restarted.list_projects()) == 4
    # Old metadata without any location fields continues to resolve normally.
    metadata = store.project_dir(managed["id"]) / "project.json"
    old = json.loads(metadata.read_text("utf-8"))
    for key in ("workspace_path", "directory", "source"):
        old.pop(key, None)
    metadata.write_text(json.dumps(old), "utf-8")
    assert restarted.game_dir(managed["id"]) == Path(managed["directory"])


def test_open_existing_never_scaffolds_and_rejects_overlaps(http, tmp_path):
    folder = tmp_path / "existing"
    folder.mkdir()
    (folder / "index.html").write_text("<h1>original game</h1>", "utf-8")
    body = dict(name="原有工程", engine="web", dimension="2d", directory=str(folder))
    opened = http.post("/api/projects/open", json=body)
    assert opened.status_code == 200, opened.text
    project = opened.json()
    http.app.state.services.ensure_scaffold(project["id"])
    assert sorted(path.name for path in folder.iterdir()) == ["index.html"]
    assert (folder / "index.html").read_text("utf-8") == "<h1>original game</h1>"
    assert http.post("/api/projects/open", json=body).status_code == 400
    assert http.post("/api/projects", json={"name": "nested", "engine": "web", "dimension": "2d",
                                          "parent_directory": str(folder)}).status_code == 400
    assert not (folder / "nested").exists()
    assert http.post("/api/projects/open", json={**body, "engine": "godot", "directory": str(tmp_path)}).status_code == 400
    assert http.post("/api/projects/open", json=body, headers={"Authorization": ""}).status_code == 401


@pytest.mark.parametrize("layout", ["empty", "nested", "directory.rj", "directory.rj.ts"])
def test_open_dsl_requires_a_root_source_before_registering(http, tmp_path, layout):
    folder = tmp_path / "existing"
    folder.mkdir()
    if layout == "nested":
        nested = folder / "src"
        nested.mkdir()
        (nested / "main.rj").write_text("game original 2d", encoding="utf-8")
    elif layout != "empty":
        (folder / layout).mkdir()
    before = sorted(folder.rglob("*"))
    response = http.post("/api/projects/open", json=dict(name="Existing DSL", engine="dsl", dimension="2d", directory=str(folder)))
    assert response.status_code == 400 and ".rj.ts" in response.json()["detail"]
    store = http.app.state.services.storage
    assert store.list_projects() == [] and not list(store.root.glob("prj_*"))
    assert sorted(folder.rglob("*")) == before


@pytest.mark.parametrize("filename", ["level.rj", "level.rj.ts"])
def test_open_dsl_leaves_the_existing_source_untouched(http, tmp_path, filename):
    folder = tmp_path / "existing"
    folder.mkdir()
    source = folder / filename
    source.write_bytes(b"original authoring bytes")
    opened = http.post("/api/projects/open", json=dict(name="Existing DSL", engine="dsl", dimension="2d", directory=str(folder)))
    assert opened.status_code == 200, opened.text
    assert Path(opened.json()["directory"]) == folder
    http.app.state.services.ensure_scaffold(opened.json()["id"])
    assert list(folder.iterdir()) == [source] and source.read_bytes() == b"original authoring bytes"


def test_external_preview_download_edit_import_and_removal(http, tmp_path):
    project = create(http, parent_directory=str(tmp_path / "source"))
    pid = project["id"]
    store = http.app.state.services.storage
    root = store.game_dir(pid)
    original = http.get(f"/api/projects/{pid}/file", params={"path": "index.html"}).json()
    result = http.put(f"/api/projects/{pid}/file?path=index.html", json={
        "content": "<h1>external playable</h1>", "expected_revision": original["revision"]})
    assert result.status_code == 200
    download = http.get(f"/files/{pid}/game/index.html?download=true")
    assert download.status_code == 200 and "external playable" in download.text
    assert store.url(pid, root / "index.html") == f"/files/{pid}/game/index.html"
    asset_path = store.new_asset_path(pid, "image", ".png")
    asset_path.write_bytes(b"image bytes")
    asset = store.add_asset(pid, "image", asset_path, name="image", source="test")
    http.app.state.services.import_asset(pid, asset["id"], "assets/imported.png")
    assert (root / "assets/imported.png").read_bytes() == b"image bytes"
    with zipfile.ZipFile(io.BytesIO(http.get(f"/api/projects/{pid}/download").content)) as archive:
        assert "external playable" in archive.read("index.html").decode()
        assert "assets/imported.png" in archive.namelist()
        assert "project.json" not in archive.namelist()
    preview = http.get(f"/api/projects/{pid}/preview").json()["url"]
    with urlopen(preview, timeout=5) as response:
        assert "external playable" in response.read().decode()
    assert http.delete(f"/api/projects/{pid}").status_code == 200
    assert (root / "index.html").is_file() and (root / "assets/imported.png").is_file()
    assert not store.project_dir(pid).exists()


def test_invalid_paths_links_and_missing_external_directory(http, tmp_path):
    store = http.app.state.services.storage
    for location in ("relative/path", str(store.root), str(tmp_path / "app-data/nested")):
        assert http.post("/api/projects", json=dict(name="test", engine="web", dimension="2d",
                                                  parent_directory=location)).status_code == 400
    outside = tmp_path / "ordinary"
    outside.mkdir()
    link = tmp_path / "linked"
    directory_link(link, outside)
    try:
        assert http.post("/api/projects", json=dict(name="test", engine="web", dimension="2d",
                                                  parent_directory=str(link))).status_code == 400
    finally:
        link.unlink() if link.is_symlink() else link.rmdir()
    project = create(http, parent_directory=str(tmp_path / "source"))
    original = Path(project["directory"])
    moved = original.with_name("moved")
    original.rename(moved)
    with pytest.raises(PathError, match="不存在"):
        store.game_dir(project["id"])
    assert not original.exists()
    assert http.get("/api/projects").status_code == 200
    assert http.delete(f"/api/projects/{project['id']}").status_code == 200
    assert (moved / "index.html").exists()


@pytest.mark.parametrize("git_file", [False, True])
def test_external_restore_retains_repository_cache_and_can_undo(http, tmp_path, git_file):
    project = create(http, parent_directory=str(tmp_path / "source"))
    pid = project["id"]
    store = http.app.state.services.storage
    root = store.game_dir(pid)
    git = root / ".git"
    if git_file:
        git.write_text("gitdir: ../main/.git/worktrees/game", "utf-8")
    else:
        git.mkdir()
        (git / "HEAD").write_text("keep repository", "utf-8")
    cache = root / "node_modules/cache.bin"
    cache.parent.mkdir()
    cache.write_bytes(b"keep cache")
    first = store.history.capture(pid, kind="run_start", label="first")
    assert not any(name.startswith((".git", "node_modules")) for name in first["files"])
    store.write_game_file(pid, "index.html", "modified")
    store.write_game_file(pid, "extra.js", "added")
    current = store.game_revision(pid)
    response = http.post(f"/api/projects/{pid}/versions/{first['id']}/restore", json={"expected_revision": current})
    assert response.status_code == 200, response.text
    assert store.game_revision(pid) == first["revision"]
    assert git.exists() and cache.read_bytes() == b"keep cache"
    assert not (root / "extra.js").exists()
    store.history.restore(pid, response.json()["backup_id"], first["revision"])
    assert store.read_game_file(pid, "index.html") == "modified"
    assert store.read_game_file(pid, "extra.js") == "added"


def test_external_restore_recovers_after_partial_write_without_directory_swap(http, tmp_path, monkeypatch):
    project = create(http, parent_directory=str(tmp_path / "source"))
    store = http.app.state.services.storage
    pid = project["id"]
    store.write_game_file(pid, "a.txt", "old a")
    store.write_game_file(pid, "b.txt", "old b")
    version = store.history.capture(pid, kind="run_start", label="original")
    store.write_game_file(pid, "a.txt", "new a")
    store.write_game_file(pid, "b.txt", "new b")
    write = store.write_game_bytes
    def interrupted(project_id, name, content, **kwargs):
        if name == "b.txt":
            raise OSError("interrupted file write")
        return write(project_id, name, content, **kwargs)
    monkeypatch.setattr(store, "write_game_bytes", interrupted)
    with pytest.raises(OSError):
        store.history.restore(pid, version["id"], store.game_revision(pid))
    assert (store.history.root(pid) / "restore.json").exists()
    assert store.read_game_file(pid, "a.txt") == "old a"
    restarted = Storage(store.root.parent)
    restarted.history.recover_restore(pid)
    assert restarted.game_revision(pid) == version["revision"]
    assert not (restarted.history.root(pid) / "restore.json").exists()


def test_default_directory_settings_validate_and_round_trip(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert settings.get("creation.project_directory") == ""
    with pytest.raises(ValueError):
        settings.update({"creation": {"project_directory": "relative"}})
    selected = str(tmp_path / "my projects")
    settings.update({"creation": {"project_directory": f'"{selected}"'}})
    assert Settings(settings.path).get("creation.project_directory") == selected


def test_agent_run_writes_and_snapshots_the_existing_external_source(tmp_path):
    from ruojing.runtime.team import Team
    from ruojing.services import Services
    root = tmp_path / "existing"
    root.mkdir()
    (root / "index.html").write_text("<h1>existing game</h1>", "utf-8")
    def script(messages, tools):
        return reply("done") if messages[-1]["role"] == "tool" else reply("", call("write_file", path="note.md", content="new task output"))
    service = Services.create(tmp_path / "app-data", model=FakeModel(script))
    project = service.storage.create_project("existing", "web", "2d", source_directory=str(root))
    async def run():
        team = Team(service)
        result = team.start(project["id"], "write a note", mode="expert", role="web_engineer")
        await team.active[result["id"]]
        assert result["status"] == "completed", result.get("error")
        before = service.storage.history.get(project["id"], result["base_version_id"])
        assert set(before["files"]) == {"index.html"}
        after = service.storage.history.get(project["id"], result["version_id"])
        assert set(after["files"]) == {"index.html", "note.md"}
    try:
        asyncio.run(run())
        assert (root / "note.md").read_text("utf-8") == "new task output"
        assert (root / "index.html").read_text("utf-8") == "<h1>existing game</h1>"
    finally:
        service.preview.close()


def test_interrupted_restore_preserves_new_external_edits_and_does_not_block_startup(http, tmp_path, monkeypatch):
    from ruojing.services import Services
    project = create(http, parent_directory=str(tmp_path / "source"))
    store = http.app.state.services.storage
    pid = project["id"]
    original = store.history.capture(pid, kind="run_start", label="original")
    store.write_game_file(pid, "index.html", "current")
    write = store.write_game_bytes
    def fail(*args, **kwargs):
        raise OSError("drive unavailable")
    monkeypatch.setattr(store, "write_game_bytes", fail)
    with pytest.raises(OSError):
        store.history.restore(pid, original["id"], store.game_revision(pid))
    monkeypatch.setattr(store, "write_game_bytes", write)
    store.write_game_file(pid, "index.html", "new external edit")
    with pytest.raises(FileConflictError):
        store.history.recover_restore(pid)
    restarted = Services.create(store.root.parent, model=FakeModel(lambda *_: reply("unused")))
    try:
        assert restarted.storage.get_project(pid)["history_error"]
        assert restarted.storage.read_game_file(pid, "index.html") == "new external edit"
        assert restarted.storage.create_project("other", "web", "2d")["id"]
    finally:
        restarted.preview.close()
