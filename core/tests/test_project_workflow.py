"""User-facing delivery and recovery regressions, independent of paid model services."""
import asyncio
import io
import json
import shutil
import zipfile
from types import SimpleNamespace

import pytest
from conftest import creator_client

from conftest import reply
from ruojing.events import EventBus
from ruojing.runtime.team import Team
from test_storage_api import directory_link


@pytest.fixture
def http(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        yield client


def project(http):
    response = http.post("/api/projects", json={"name": " 测试工程 ", "engine": "web", "dimension": "2d"})
    assert response.status_code == 200
    return response.json()["id"]


def test_project_details_validate_names_without_changing_engine(http):
    pid = project(http)
    assert http.get(f"/api/projects/{pid}").json()["name"] == "测试工程"
    result = http.patch(f"/api/projects/{pid}", json={"name": " 重命名 ", "description": " 最新说明 "})
    assert result.status_code == 200
    assert result.json()["name"] == "重命名"
    assert result.json()["description"] == "最新说明"
    renamed = http.patch(f"/api/projects/{pid}", json={"name": "仅改名"}).json()
    assert renamed["description"] == "最新说明"
    for body in ({"name": "   "}, {"name": "有效", "engine": "unity"}):
        assert http.patch(f"/api/projects/{pid}", json=body).status_code == 422
    assert http.get(f"/api/projects/{pid}").json()["engine"] == "web"
    assert http.post("/api/projects", json={"name": " ", "engine": "web", "dimension": "2d"}).status_code == 422
    assert http.post(f"/api/projects/{pid}/runs", json={"prompt": "  "}).status_code == 422


def test_editor_saves_atomically_and_rejects_stale_or_missing_revisions(http):
    pid = project(http)
    url = f"/api/projects/{pid}/file?path=src/main.js"
    initial = http.get(url).json()
    download = http.get(f"/files/{pid}/game/src/main.js?download=true")
    assert "attachment" in download.headers["content-disposition"]
    assert download.text == initial["content"]
    assert not initial["truncated"] and len(initial["revision"]) == 64
    response = http.put(url, json={"content": "const changed = true;", "expected_revision": initial["revision"]})
    assert response.status_code == 200
    saved = response.json()
    assert saved["revision"] != initial["revision"]
    assert saved["content"] == "const changed = true;"
    assert http.put(url, json={"content": "stale edit", "expected_revision": initial["revision"]}).status_code == 409
    assert http.put(url, json={"content": "blind edit"}).status_code == 422
    assert http.get(url).json()["content"] == saved["content"]
    storage = http.app.state.services.storage
    storage.write_game_file(pid, "src/main.js", "// changed by expert")
    assert http.put(url, json={"content": "overwrite expert", "expected_revision": saved["revision"]}).status_code == 409
    assert storage.read_game_file(pid, "src/main.js") == "// changed by expert"


def test_editor_rejects_binary_traversal_and_truncated_overwrites(http):
    pid = project(http)
    storage = http.app.state.services.storage
    storage.write_game_file(pid, "large.txt", "x" * 200001)
    large = http.get(f"/api/projects/{pid}/file", params={"path": "large.txt"}).json()
    assert large["truncated"] and len(large["content"]) == 200000
    response = http.put(f"/api/projects/{pid}/file?path=large.txt", json={"content": "truncated", "expected_revision": large["revision"]})
    assert response.status_code == 413
    assert len((storage.game_dir(pid) / "large.txt").read_text()) == 200001
    storage.write_game_bytes(pid, "binary.txt", b"\xff\xfe")
    storage.write_game_bytes(pid, "image.png", b"png")
    for path in ("binary.txt", "image.png"):
        assert http.get(f"/api/projects/{pid}/file", params={"path": path}).status_code == 415
    assert http.get(f"/api/projects/{pid}/file", params={"path": "../../settings.json"}).status_code == 400
    assert http.get(f"/api/projects/{pid}/file", params={"path": "missing.txt"}).status_code == 404


def test_source_download_contains_deliverables_without_caches_or_external_links(http, tmp_path):
    pid = project(http)
    storage = http.app.state.services.storage
    storage.write_game_file(pid, "assets/readme.txt", "asset included")
    storage.write_game_file(pid, "node_modules/dependency.js", "omit")
    storage.write_game_file(pid, "build/old.zip", "omit")
    outside = tmp_path / "external"
    outside.mkdir()
    (outside / "private.txt").write_text("do not export")
    directory_link(storage.game_dir(pid) / "linked", outside)
    response = http.get(f"/api/projects/{pid}/download")
    assert response.status_code == 200
    assert "attachment" in response.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert set(archive.namelist()) == {
            "index.html", "style.css", "src/main.js", "vendor/ruojing-movement.js", "assets/readme.txt",
            "vendor/ruojing-production.js", "vendor/ruojing-bootstrap.js", "vendor/ruojing-juice.js",
            "vendor/ruojing-synth.js", "vendor/ruojing-ui.js", "vendor/ruojing-ui.css", "vendor/ruojing-coplay.js",
        }
        assert archive.read("assets/readme.txt") == b"asset included"
    assert "linked" not in [node["path"] for node in http.get(f"/api/projects/{pid}/files").json()]


def test_source_download_refuses_an_active_project(http):
    pid = project(http)
    team = http.app.state.team
    team.runs["run_busy"] = {"project_id": pid}
    team.active["run_busy"] = SimpleNamespace(done=lambda: False)
    try:
        assert http.get(f"/api/projects/{pid}/download").status_code == 409
    finally:
        team.active.clear()
        team.runs.clear()


def test_artifact_download_bundles_html_dependencies_and_native_directories(http):
    pid = project(http)
    storage = http.app.state.services.storage
    storage.write_game_file(pid, "build/web/index.html", "<script src='game.js'></script>")
    storage.write_game_file(pid, "build/web/game.js", "// game")
    storage.write_game_bytes(pid, "build/web/game.wasm", b"wasm")
    for path in ("build/web/index.html", "build/web"):
        response = http.get(f"/api/projects/{pid}/artifact", params={"path": path})
        assert response.status_code == 200
        with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
            assert set(archive.namelist()) == {"index.html", "game.js", "game.wasm"}
    assert http.get(f"/api/projects/{pid}/artifact", params={"path": "../../settings.json"}).status_code == 400
    assert http.get(f"/api/projects/{pid}/artifact", params={"path": "missing.zip"}).status_code == 404


def test_history_survives_backend_restart(http):
    pid = project(http)
    saved = dict(id="run_old", project_id=pid, status="completed", created_at="2026-01-01",
                 events=[{"seq": 1, "type": "agent.message", "data": {"text": "历史交付说明"}}])
    http.app.state.services.storage.save_run(saved)
    assert http.get("/api/runs/run_old").json()["events"] == saved["events"]
    assert "events" not in http.get(f"/api/projects/{pid}/runs").json()[0]
    assert http.post("/api/runs/run_unknown/cancel").status_code == 404
    assert http.post("/api/projects/prj_unknown/console", json={"message": "error"}).status_code == 404


@pytest.mark.parametrize("status", ["queued", "planning", "running"])
def test_recovery_marks_interrupted_runs_and_preserves_finished_work(services, status):
    svc = services(lambda m, t: reply("完成"))
    pid = svc.storage.create_project("中断", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "delivered.txt", "keep")
    saved = dict(id="run_interrupted", project_id=pid, status=status, created_at="2026-01-01",
                 tasks=[{"id": "a", "status": "completed", "result": "已交付"},
                        {"id": "b", "status": "running"}, {"id": "c", "status": "pending"}],
                 events=[{"seq": 7, "type": "agent.message", "data": {"text": "保留历史"}}])
    svc.storage.save_run(saved)
    team = Team(svc)
    recovered = team.get(saved["id"])
    assert recovered["status"] == "incomplete" and recovered["finished_at"]
    assert [t["status"] for t in recovered["tasks"]] == ["completed", "incomplete", "skipped"]
    assert recovered["tasks"][0]["result"] == "已交付"
    assert recovered["events"][0]["data"]["text"] == "保留历史"
    assert recovered["events"][-1]["seq"] == 8
    assert not team.active and not svc.model.requests
    assert svc.storage.read_game_file(pid, "delivered.txt") == "keep"
    Team(svc)
    assert svc.storage.find_run(saved["id"]) == recovered  # repeated startup is idempotent


def test_team_checkpoints_recent_activity_and_events_are_immutable(services):
    svc = services(lambda m, t: reply("设计交付"))
    pid = svc.storage.create_project("历史", "web", "2d")["id"]

    async def execute():
        team = Team(svc)
        run = team.start(pid, "写设计", "expert", "designer")
        await asyncio.gather(*list(team.active.values()))
        return svc.storage.find_run(run["id"])

    saved = asyncio.run(execute())
    assert saved["status"] == "completed"
    assert any(e["type"] == "agent.message" for e in saved["events"])
    assert saved["events"][-1]["data"]["status"] == "completed"
    plan = next(e for e in saved["events"] if e["type"] == "plan.created")
    assert plan["data"]["tasks"][0]["status"] == "pending"
    bus = EventBus(history=2)
    for i in range(3):
        bus.publish("log", pid, {"message": str(i)}, run_id="run_bounded")
    assert len(bus.history("run_bounded")) == 2


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_quoted_project_names_produce_valid_web_javascript(services):
    svc = services(lambda m, t: reply())
    name = "小猫's \\ 家\n<冒险>"
    pid = svc.storage.create_project(name, "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    result = asyncio.run(svc.engines["web"].validate(svc.storage.game_dir(pid)))
    assert result.ok, result.log
    assert "&lt;冒险&gt;" in svc.storage.read_game_file(pid, "index.html")


def test_godot_and_cocos_names_are_escaped_as_string_literals(services):
    svc = services(lambda m, t: reply())
    name = '猫 "家" \\ 新\n世界'
    for engine in ("godot", "cocos"):
        pid = svc.storage.create_project(name, engine, "2d")["id"]
        svc.ensure_scaffold(pid)
        if engine == "godot":
            text = svc.storage.read_game_file(pid, "project.godot")
            encoded = next(line.split("=", 1)[1] for line in text.splitlines() if line.startswith("config/name="))
            assert json.loads(encoded) == name
        else:
            text = svc.storage.read_game_file(pid, "assets/scripts/GameRoot.ts")
            encoded = text.split("console.log(", 1)[1].split(");", 1)[0]
            assert json.loads(encoded) == f"[若境] {name} 启动"
