"""用户附件：上传进资产库，运行时引用资产与工程文件并写入专家的系统提示。"""
import asyncio
import base64
import hashlib
import json
from pathlib import Path

from test_api import client
from test_pixel_effects import SHEET, atlas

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


def test_word_attachment_keeps_original_file(tmp_path, monkeypatch):
    data = (Path(__file__).parents[1] / "scripts/fixtures/harbor-design.docx").read_bytes()
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="文档", engine="web", dimension="2d")).json()["id"]
        url = f"/api/projects/{pid}/uploads"
        body = dict(name="港口 策划案.DOCX", data=base64.b64encode(data).decode(), request_id="design-doc")
        asset = http.post(url, json=body).raise_for_status().json()
        assert asset["kind"] == "file" and asset["name"] == body["name"]
        assert asset["path"].endswith(".docx") and http.get(asset["url"]).content == data
        assert http.post(url, json=body).json()["id"] == asset["id"]
        assert http.post(url, json={**body, "name": "macro.docm"}).status_code == 415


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


def test_submitted_effect_preserves_its_playback_trigger_and_legacy_attachment_identity(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        seen = []

        async def hold(messages, *args, **kwargs):
            seen.append(messages[0]['content'])
            await asyncio.Event().wait()

        http.app.state.services.model.chat = hold
        pid = http.post('/api/projects', json=dict(name='特效关联', engine='web', dimension='3d')).json()['id']
        uploads = f'/api/projects/{pid}/uploads'
        effect = http.post(uploads, json=dict(name='portal.png', data=atlas(), pixel_effect=SHEET)).json()
        image = http.post(uploads, json=dict(name='hero.png', data=PNG)).json()
        url = f'/api/projects/{pid}/runs'
        trigger = '传送门开启后在入口持续播放'
        request = dict(prompt='给遗迹加入入口反馈', mode='expert', role='web_engineer')
        assert http.post(url, json={**request, 'attachments': [dict(kind='asset', ref=image['id'], effect_usage=trigger)]}).status_code == 400
        assert http.post(url, json={**request, 'attachments': [dict(kind='file', ref='src/main.js', effect_usage=trigger)]}).status_code == 400

        ref = dict(kind='asset', ref=effect['id'])
        response = http.post(url, json={**request, 'request_id': 'fx-trigger', 'attachments': [{**ref, 'effect_usage': trigger}]})
        assert response.status_code == 200, response.text
        run = response.json()
        assert run['attachments'][0]['effect_usage'] == trigger
        assert run['attachments'][0]['pixel_effect']['effect_id'] == SHEET['effect_id']
        assert run['attachments'][0]['pixel_effect']['loop'] is True
        assert http.post(url, json={**request, 'request_id': 'fx-trigger', 'attachments': [ref]}).status_code == 409
        for _ in range(50):
            if seen:
                break
            asyncio.run(asyncio.sleep(.05))
        assert seen and all(value in seen[0] for value in (trigger, effect['id'], '同名动画 JSON', '实际玩法事件'))
        http.post(f"/api/runs/{run['id']}/cancel")

        # Historical requests with an attached image stored only kind and ref.
        legacy = {**request, 'team_id': None, 'skill_ids': None, 'quality': None, 'review_plan': False,
                  'goal_mode': False, 'knowledge_enabled': True, 'attachments': [dict(kind='asset', ref=image['id'])],
                  'workflow': 'auto', 'workflow_steps': [], 'production_route': None}
        expected = hashlib.sha256(json.dumps(legacy, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        original = http.post(url, json={**legacy, 'request_id': 'legacy-image'}).json()
        assert original['submission']['fingerprint'] == expected
        assert http.post(url, json={**legacy, 'request_id': 'legacy-image'}).json()['id'] == original['id']
        http.post(f"/api/runs/{original['id']}/cancel")
