"""用户附件：上传进资产库，运行时引用资产与工程文件并写入专家的系统提示。"""
import asyncio
import base64

from test_api import client

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\n" + b"\0" * 32).decode()


def test_upload_stores_asset_and_rejects_unsafe_input(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="附件", engine="web", dimension="2d")).json()["id"]
        url = f"/api/projects/{pid}/uploads"
        asset = http.post(url, json=dict(name="C:\\参考\\主角 草图.PNG", data=PNG)).json()
        assert asset["kind"] == "image" and asset["source"] == "upload" and asset["name"] == "主角 草图.PNG"
        assert asset["path"].startswith("assets/images/") and asset["path"].endswith(".png")
        assert http.get(asset["url"]).content.startswith(b"\x89PNG")
        assert http.get(f"/api/projects/{pid}/assets").json()[0]["id"] == asset["id"]
        assert http.post(url, json=dict(name="page.html", data=PNG)).status_code == 415
        assert http.post(url, json=dict(name="icon.svg", data=PNG)).status_code == 415
        assert http.post(url, json=dict(name="a.png", data="不是 base64")).status_code == 400
        assert http.post(url, json=dict(name="a.png", data=PNG, extra=True)).status_code == 422
        assert http.post("/api/projects/prj_missing/uploads", json=dict(name="a.png", data=PNG)).status_code == 404


def test_run_attachments_are_validated_and_reach_the_expert_prompt(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        seen = []

        async def blocked(messages, *args, **kwargs):
            seen.append(messages[0]["content"])
            await asyncio.Event().wait()
        http.app.state.services.model.chat = blocked
        pid = http.post("/api/projects", json=dict(name="附件运行", engine="web", dimension="2d")).json()["id"]
        asset = http.post(f"/api/projects/{pid}/uploads", json=dict(name="hero.png", data=PNG)).json()
        runs = f"/api/projects/{pid}/runs"
        body = dict(prompt="按参考图做主角", mode="expert", role="designer")
        assert http.post(runs, json={**body, "attachments": [dict(kind="asset", ref="ast_missing")]}).status_code == 400
        assert http.post(runs, json={**body, "attachments": [dict(kind="file", ref="../project.json")]}).status_code == 400
        assert http.post(runs, json={**body, "attachments": [dict(kind="file", ref="nope.js")]}).status_code == 400
        assert http.post(runs, json={**body, "attachments": [dict(kind="link", ref="x")]}).status_code == 422
        refs = [dict(kind="asset", ref=asset["id"]), dict(kind="file", ref="src\\main.js"), dict(kind="asset", ref=asset["id"])]
        run = http.post(runs, json={**body, "attachments": refs}).json()
        assert run["attachments"] == [
            dict(kind="asset", ref=asset["id"], name="hero.png", asset_kind="image", source="upload",
                 url=asset["url"], preview_url=asset["preview_url"]),
            dict(kind="file", ref="src/main.js", name="main.js"),
        ]
        for _ in range(50):
            if seen:
                break
            asyncio.run(asyncio.sleep(0.05))
        assert seen and "# 用户附件" in seen[0] and asset["id"] in seen[0]
        assert "请用 view_image 查看" in seen[0] and "工程文件 src/main.js" in seen[0]
        http.post(f"/api/runs/{run['id']}/cancel")
