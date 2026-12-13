import httpx
from conftest import creator_client


def client(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    return creator_client(monkeypatch)


def test_project_lifecycle_and_play_hook(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        assert http.get("/api/health").json()["ok"]
        engines = {e["id"]: e for e in http.get("/api/engines").json()}
        assert engines["web"]["available"] and engines["web"]["dimensions"] == ["2d", "3d"]
        assert {r["id"] for r in http.get("/api/roles").json()} >= {"producer", "artist", "modeler", "web_engineer", "qa"}
        project = http.post("/api/projects", json={"name": "跑酷", "engine": "web", "dimension": "2d"}).json()
        pid = project["id"]
        assert project["preview_url"] == f"/play/{pid}/index.html"
        tree = http.get(f"/api/projects/{pid}/files").json()
        assert any(node["name"] == "index.html" for node in tree)
        assert "canvas" in http.get(f"/api/projects/{pid}/file", params={"path": "index.html"}).json()["content"]
        preview = http.get(project["preview_url"], follow_redirects=False)
        assert preview.status_code == 307
        with httpx.Client(trust_env=False) as browser:
            page = browser.get(preview.headers["location"]).text
        assert 'ruojing.preview.console' in page and page.index("<script>") < page.index("<title>")
        assert http.get(f"/play/{pid}/src/main.js", follow_redirects=False).status_code == 307
        assert http.get(f"/play/{pid}/%2e%2e/%2e%2e/settings.json").status_code in (400, 404)
        http.post(f"/api/projects/{pid}/console", json={"level": "error", "message": "boom"})
        assert http.app.state.services.console[pid][0]["message"] == "boom"
        assert http.post("/api/projects", json={"name": "x", "engine": "godot", "dimension": "4d"}).status_code == 422
        assert http.delete(f"/api/projects/{pid}").json()["ok"]
        assert http.get(f"/api/projects/{pid}").status_code == 404


def test_settings_mask_secrets(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        http.put("/api/settings", json={"llm": {"api_key": "sk-secret", "model": "qwen-max"}})
        masked = http.get("/api/settings").json()
        assert masked["llm"]["api_key"] == "***" and masked["llm"]["model"] == "qwen-max"
        http.put("/api/settings", json={"llm": {"api_key": "***", "model": "deepseek-chat"}})
        assert http.app.state.services.settings.get("llm.api_key") == "sk-secret"
        providers = http.get("/api/providers").json()
        assert {p["id"] for p in providers["image"]} == {"dashscope", "openai", "comfyui", "kling", "qwen_maas"}
        assert {p["id"] for p in providers["video"]} == {"openai", "kling", "vidu", "pixverse"}
        assert providers["model3d"][0]["id"] == "parametric"


def test_engine_listing_reuses_probe_until_settings_change(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        first = http.get("/api/engines").json()
        probes = []
        for engine in svc.engines.values():
            monkeypatch.setattr(engine, "public", lambda: probes.append(1) or {})
        assert http.get("/api/engines").json() == first and not probes
        godot = tmp_path / "godot.exe"
        godot.touch()
        assert http.put("/api/settings", json={"engines": {"godot_path": str(godot)}}).status_code == 200
        engines = {e["id"]: e for e in http.get("/api/engines").json()}
        assert engines["godot"]["available"] and engines["godot"]["detail"] == str(godot)


def test_engine_paths_detect_save_and_prefer_configured_paths(tmp_path, monkeypatch):
    from ruojing.config import Settings

    expected = {}
    for key, env in {"godot_path": "GODOT", "blender_path": "BLENDER_EXE", "cocos_creator_path": "COCOS_CREATOR",
                     "unity_path": "UNITY_EDITOR", "unreal_path": "UE_EDITOR_CMD", "browser_path": "RUOJING_BROWSER",
                     "node_path": "NODE", "ffmpeg_path": "RUOJING_FFMPEG", "ffprobe_path": "RUOJING_FFPROBE"}.items():
        executable = tmp_path / "本机工具" / f"{key}.exe"
        executable.parent.mkdir(exist_ok=True)
        executable.touch()
        monkeypatch.setenv(env, str(executable))
        expected[key] = str(executable.resolve())

    with client(tmp_path, monkeypatch) as http:
        before = http.get("/api/settings").json()
        response = http.get("/api/engines/paths")
        assert response.status_code == 200 and response.json() == expected
        assert http.get("/api/settings").json() == before
        assert not (tmp_path / "settings.json").exists()
        assert http.get("/api/engines/paths", headers={"Authorization": ""}).status_code == 401

        saved = http.put("/api/settings", json={"engines": response.json()})
        assert saved.status_code == 200
        assert all(Settings(tmp_path / "settings.json").get(f"engines.{key}") == path for key, path in expected.items())

        custom = tmp_path / "another blender.exe"
        custom.touch()
        http.put("/api/settings", json={"engines": {"blender_path": str(custom)}})
        assert http.get("/api/engines/paths").json() == {**expected, "blender_path": str(custom.resolve())}


def test_engine_paths_return_null_for_missing_tools(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        for engine in svc.engines.values():
            monkeypatch.setattr(engine, "executable", lambda: None)
        monkeypatch.setattr(svc.blender, "executable", lambda: None)
        monkeypatch.setattr(svc.engines["web"], "browser", lambda: None)
        monkeypatch.setattr(svc.engines["web"], "node", lambda: None)
        monkeypatch.setattr("ruojing.trailer.media_tools", lambda _: (None, None))
        assert http.get("/api/engines/paths").json() == dict.fromkeys([
            "godot_path", "blender_path", "cocos_creator_path", "unity_path", "unreal_path", "browser_path", "node_path",
            "ffmpeg_path", "ffprobe_path"])
