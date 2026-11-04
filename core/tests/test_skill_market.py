"""Isolated synthetic marketplace fixtures; never publish to a real service."""
import hashlib
import io
import json
import zipfile
from email import policy
from email.parser import BytesParser
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx
import pytest
import yaml

from test_api import client
from ruojing import skill_market
from ruojing.skill_market import read_market_reference
from ruojing.skillhub import SkillHubExport

BASE = "https://isolated-market.example"
TOKEN = "isolated-synthetic-user-token"


def package(version):
    output = io.BytesIO()
    metadata = {"name": "game-checklist", "display_name": "隔离测试技能", "description": "仅用于测试的合成游戏验收方法"}
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("game-checklist/SKILL.md", "---\n" + yaml.safe_dump(metadata, allow_unicode=True)
                         + "---\n检查游戏开始与重开。版本 " + version)
        archive.writestr("game-checklist/references/checklist.md", "合成验收资料 " + version)
        archive.writestr("game-checklist/LICENSE", "Isolated synthetic test data, not a published asset.")
    return output.getvalue()


@pytest.fixture
def upstream(monkeypatch):
    state = {"requests": [], "latest": "1.0.0", "publish_status": 200,
             "packages": {version: package(version) for version in ("1.0.0", "2.0.0")}}

    def asset():
        return {"asset_id": "synthetic-asset", "name": "game-checklist", "display_name": "隔离测试技能",
                "short_desc": "仅用于隔离测试", "plugin_type": "skill", "publisher_id": "synthetic-user",
                "publisher_name": "测试发布者", "public_latest_version": state["latest"],
                "latest_version": state["latest"], "all_versions": ["1.0.0", "2.0.0"],
                "moderation_status": "APPROVED"}

    async def handle(request):
        content = await request.aread()
        state["requests"].append((request, content))
        path = request.url.path
        data = None
        if request.url.host == "isolated-storage.example":
            return httpx.Response(200, content=state["packages"][path.strip("/").removesuffix(".zip")])
        if path == "/api/v1/auth/me":
            data = {"id": "synthetic-user", "name": "隔离测试用户"}
        elif path.endswith("/auth/oauth/gitcode/session"):
            data = {"access_token": TOKEN, "provider": "gitcode", "user": {"id": "synthetic-user", "name": "隔离测试用户"}}
        elif path == "/api/v1/plugins" and request.method == "GET":
            data = {"page": 1, "page_size": 12, "total": 1, "items": [asset()]}
        elif path == "/api/v1/plugins" and request.method == "POST":
            if state["publish_status"] != 200:
                return httpx.Response(state["publish_status"], json={"detail": "synthetic upstream unavailable"})
            data = {"plugin_id": "synthetic-published", "version": "1.0.0", "status": "PENDING",
                    "publish_result": "pending_moderation", "visibility": "public"}
        elif path.startswith("/api/v1/artifacts/"):
            version = request.url.params["version"]
            raw = state["packages"][version]
            data = {"asset_id": "synthetic-asset", "name": "game-checklist", "version": version,
                    "plugin_type": state.get("type", "skill"), "file_size": len(raw),
                    "checksum_sha256": hashlib.sha256(raw).hexdigest(),
                    "download_url": "https://isolated-storage.example/" + version + ".zip"}
        elif "/versions/" in path:
            data = {"asset_id": "synthetic-asset", "deleted": True} if request.method == "DELETE" else {**asset(), "version": path.split("/")[-1]}
        assert data is not None, (request.method, str(request.url))
        return httpx.Response(200, json={"code": 200, "message": "ok", "data": data})

    monkeypatch.setattr(skill_market, "http_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handle), trust_env=False))
    return state


def configure(http, **changes):
    response = http.put("/api/skill-market/config", json={"base_url": BASE, "api_key": "", "oauth_provider": "gitcode", **changes})
    assert response.status_code == 200, response.text
    return response.json()


def selection(version="1.0.0"):
    return {"asset_id": "synthetic-asset", "version": version}


def preview(http, version="1.0.0"):
    response = http.post("/api/skill-market/preview", json=selection(version))
    assert response.status_code == 200, response.text
    return response.json()


def install(http, reviewed, expected_version=None):
    return http.post("/api/skill-market/install", json={
        **selection(reviewed["version"]), "market_url": reviewed["market_url"], "sha256": reviewed["sha256"],
        "expected_version": expected_version,
    })


def test_public_browsing_and_account_connection(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http)
        result = http.get("/api/skill-market/assets", params={"keyword": "游戏", "plugin_type": "skill"}).json()
        assert result["total"] == 1 and result["items"][0]["asset_id"] == "synthetic-asset"
        request = upstream["requests"][-1][0]
        assert request.url.params["search_keyword"] == "游戏"
        assert "authorization" not in request.headers
        assert http.post("/api/skill-market/test").json()["account"] is None
        masked = configure(http, api_key=TOKEN)
        assert masked["api_key"] == "***"
        assert http.post("/api/skill-market/test").json()["account"]["id"] == "synthetic-user"
        assert http.get("/api/skill-market/assets?mine=true").status_code == 200
        assert upstream["requests"][-1][0].url.params["publisher_id"] == "synthetic-user"
        exported = http.get("/api/settings/export").json()
        assert TOKEN not in json.dumps(exported)
        assert configure(http, base_url="https://another-isolated-market.example", api_key="***")["api_key"] == ""


def test_install_update_restore_and_frozen_references(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http, api_key=TOKEN)
        reviewed = preview(http)
        assert reviewed["compatible"]
        assert reviewed["references"] == ["references/checklist.md"]
        response = install(http, reviewed)
        assert response.status_code == 200, response.text
        first = response.json()
        assert first["enabled"] is False and first["activation"] == "on_demand"
        assert install(http, reviewed).json()["id"] == first["id"]
        assert read_market_reference(tmp_path, first, "references/checklist.md") == "合成验收资料 1.0.0"
        from ruojing.runtime.tools import ToolContext
        from ruojing.tools.builtin import skill_reference
        context = ToolContext(services=http.app.state.services, project_id="synthetic-project", role="web_engineer", session_id="synthetic-session")
        assert "合成验收资料 1.0.0" in skill_reference(context, first, "references/checklist.md", 0)
        storage_request = next(request for request, _ in upstream["requests"] if request.url.host == "isolated-storage.example")
        assert "authorization" not in storage_request.headers
        body = {key: first[key] for key in ("name", "description", "instructions", "roles", "engines", "enabled", "activation")}
        edited = http.put("/api/skills/" + first["id"], json={**body, "instructions": "保留用户编辑", "expected_version": 1}).json()
        assert edited["marketplace"]["locally_modified"] is True
        upstream["latest"] = "2.0.0"
        updates = http.post("/api/skill-market/updates").json()
        assert updates[0]["changed"] and updates[0]["available_version"] == "2.0.0"
        reviewed_two = preview(http, "2.0.0")
        assert install(http, reviewed_two, expected_version=1).status_code == 409
        updated = install(http, reviewed_two, expected_version=edited["version"]).json()
        assert updated["id"] == first["id"] and updated["marketplace"]["version"] == "2.0.0"
        assert updated["marketplace"]["locally_modified"] is False
        assert read_market_reference(tmp_path, updated, "references/checklist.md").endswith("2.0.0")
        assert read_market_reference(tmp_path, first, "references/checklist.md").endswith("1.0.0")
        restored = http.post("/api/skills/" + first["id"] + "/restore", json={"version": 1, "expected_version": updated["version"]}).json()
        assert restored["marketplace"]["sha256"] == first["marketplace"]["sha256"]
        assert read_market_reference(tmp_path, restored, "references/checklist.md").endswith("1.0.0")


def test_other_asset_protocols_remain_downloadable(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http)
        upstream["type"] = "agent-expert-group"
        reviewed = preview(http)
        assert not reviewed["compatible"] and reviewed["files"]
        assert install(http, reviewed).status_code == 422
        response = http.post("/api/skill-market/download", json=selection())
        assert response.status_code == 200
        assert response.content == upstream["packages"]["1.0.0"]
        assert not [skill for skill in http.get("/api/skills").json() if skill.get("marketplace")]


def publish_body():
    spec = SkillHubExport(slug="synthetic-publication", author="隔离测试作者", version="1.0.0",
                         skill={"name": "合成测试技能", "description": "仅用于本地隔离测试，不会公开发布",
                                "instructions": "检查游戏开始和重开。"})
    return {**spec.model_dump(), "market_url": BASE, "asset_id": "", "visibility": "public", "version_desc": "隔离测试"}


def test_publish_sends_upstream_manifest_and_reports_pending_status(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http, api_key=TOKEN)
        response = http.post("/api/skill-market/publish", json=publish_body())
        assert response.status_code == 200, response.text
        assert response.json()["publish_result"] == "pending_moderation"
        request, content = upstream["requests"][-1]
        assert request.headers["authorization"] == "Bearer " + TOKEN
        message = BytesParser(policy=policy.default).parsebytes(
            ("Content-Type: " + request.headers["content-type"] + "\r\nMIME-Version: 1.0\r\n\r\n").encode() + content)
        parts = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True) for part in message.iter_parts()}
        assert parts["force"] == b"false" and parts["plugin_version"] == b"1.0.0"
        assert hashlib.sha256(parts["file"]).hexdigest() == request.headers["x-checksum-sha256"]
        with zipfile.ZipFile(io.BytesIO(parts["file"])) as archive:
            manifest = yaml.safe_load(archive.read("synthetic-publication/plugin.yaml"))
            assert manifest["runtime"] == {"type": "skill"} and manifest["version"] == "1.0.0"
            assert "synthetic-publication/SKILL.md" in archive.namelist()
        assert http.post("/api/skill-market/delete-version", json={**selection(), "market_url": BASE, "confirm": True}).json()["ok"]


def test_failed_publication_is_not_retried_or_reported_as_published(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http, api_key=TOKEN)
        upstream["publish_status"] = 503
        response = http.post("/api/skill-market/publish", json=publish_body())
        assert response.status_code == 502 and "提交结果尚不确定" in response.json()["detail"]
        assert len([request for request, _ in upstream["requests"] if request.method == "POST"]) == 1


def test_loopback_login_saves_token_only_in_core(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http)
        started = http.post("/api/skill-market/login").json()
        redirect = parse_qs(urlsplit(started["url"]).query)["redirect_to"][0]
        url = redirect + "&" + urlencode({"oauth_session": "isolated-synthetic-session", "oauth_provider": "gitcode"})
        with httpx.Client(trust_env=False) as browser:
            response = browser.get(url)
        assert response.status_code == 200 and TOKEN not in response.text
        status = http.get("/api/skill-market/login/" + started["id"]).json()
        assert status["status"] == "complete", status
        assert TOKEN not in json.dumps(status)
        assert http.get("/api/skill-market/config").json()["api_key"] == "***"
        assert http.app.state.services.settings.get("skill_market.api_key") == TOKEN


def test_login_cancellation_closes_pending_flow(tmp_path, monkeypatch, upstream):
    with client(tmp_path, monkeypatch) as http:
        configure(http)
        started = http.post("/api/skill-market/login").json()
        assert http.delete("/api/skill-market/login/" + started["id"]).status_code == 200
        assert http.get("/api/skill-market/login/" + started["id"]).json()["status"] == "cancelled"
        assert http.get("/api/skill-market/config").json()["api_key"] == ""
