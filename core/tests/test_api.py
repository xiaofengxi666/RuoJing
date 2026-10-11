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
        assert {p["id"] for p in providers["image"]} == {"dashscope", "openai", "comfyui"}
        assert providers["model3d"][0]["id"] == "parametric"
