"""Agentic Hub compatibility. The optional upstream validators are local Python sources."""
import hashlib
import io
import os
import zipfile
from pathlib import Path

import pytest
import yaml

from conftest import creator_client
from ruojing import skill_market
from test_evolution import project_for


def asset(revision, kind="app"):
    return dict(slug="ruojing-light", display_name="星灯接力", description="本地导出验证", author="测试作者",
                version="1.2.3", kind=kind, expected_revision=revision)


@pytest.mark.parametrize("kind", ["app", "swarmskill"])
def test_project_packages_and_publish_confirmation(tmp_path, monkeypatch, kind):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, _ = project_for(services)
        store = services.storage
        for name in ("settings.json", "tests/demo.js", "notes.md", "server/draft.js", "credentials.json"):
            store.write_game_file(pid, name, "private-data")
        level = "[" + "0," * 10000 + "0]"
        store.write_game_file(pid, "levels/level.json", level)
        revision = store.game_revision(pid)
        spec = asset(revision, kind)
        url = base + "/agentic-hub"
        assert client.post(url + "/export", json=spec, headers={"Authorization": ""}).status_code == 401
        exported = client.post(url + "/export", json=spec)
        assert exported.status_code == 200, exported.text[:200]
        raw = exported.content
        assert raw == client.post(url + "/export", json=spec).content
        checksum = hashlib.sha256(raw).hexdigest()
        assert checksum == exported.headers["X-Checksum-SHA256"]
        with zipfile.ZipFile(io.BytesIO(raw)) as package:
            manifest = yaml.safe_load(package.read("ruojing-light/plugin.yaml"))
            assert manifest["version"] == "1.2.3"
            prefix = "ruojing-light/ruojing-light/"
            if kind == "app":
                assert manifest["runtime"]["type"] == "app"
                assert manifest["metadata"]["app"] == dict(requires_project=False, permissions=[])
                assert set(package.namelist()) == {"ruojing-light/plugin.yaml", prefix + "index.html",
                                                  prefix + "tuning.json", prefix + "levels/level.json"}
                entry = package.getinfo(prefix + "levels/level.json")
                assert entry.compress_type == zipfile.ZIP_STORED and package.read(entry) == level.encode()
            else:
                assert manifest["runtime"]["type"] == "skill"
                assert len(package.namelist()) == 2
                header = yaml.safe_load(package.read(prefix + "SKILL.md").decode().split("---\n")[1])
                assert header["kind"] == "swarm-skill" and len(header["roles"]) == 2
            if source := os.getenv("RUOJING_TEST_SKILLHUB"):
                monkeypatch.syspath_prepend(str(Path(source) / "marketplace"))
                monkeypatch.syspath_prepend(str(Path(source) / "cli"))
                from plugins_market.validation import extract_plugin_metadata
                from cli_core.plugin import plugin_validate, teamskill_validate_directory

                assert extract_plugin_metadata(raw)["plugin_type"] == kind
                package.extractall(tmp_path / "package")
                root = tmp_path / "package/ruojing-light"
                if kind == "app":
                    assert not plugin_validate(root).errors
                else:
                    assert not teamskill_validate_directory(root / "ruojing-light")[0]
        market_url = "https://market.example"
        sent = []

        async def fake_request(self, method, route, **kwargs):
            sent.append((method, route, kwargs))
            return dict(version="1.2.3", status="submitted")

        monkeypatch.setattr(skill_market.SkillMarket, "request", fake_request)
        client.put("/api/skill-market/config", json=dict(base_url=market_url, api_key="test-local"))
        body = dict(**spec, sha256=checksum, market_url=market_url, visibility="private", confirm=True)
        for change in (dict(market_url="https://elsewhere.example"), dict(sha256="0" * 64), dict(version="1.2.4")):
            assert client.post(url + "/publish", json={**body, **change}).status_code == 409
        assert client.post(url + "/publish", json={**body, "confirm": False}).status_code == 422
        assert not sent
        result = client.post(url + "/publish", json=body)
        assert result.status_code == 200, result.text
        assert len(sent) == 1 and sent[0][:2] == ("POST", "/plugins")
        assert sent[0][2]["files"]["file"][1] == raw and sent[0][2]["data"]["visibility"] == "private"
        assert sent[0][2]["headers"]["X-Checksum-SHA256"] == checksum
        assert store.game_revision(pid) == revision
        store.write_game_file(pid, "index.html", "<p>changed</p>")
        assert client.post(url + "/publish", json=body).status_code == 409
        assert len(sent) == 1


def test_app_reserved_names_and_version(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, revision = project_for(services)
        url = base + "/agentic-hub/export"
        for slug in ["bad/path", "con", "1start", "Uppercase"]:
            assert client.post(url, json={**asset(revision), "slug": slug}).status_code == 422
        store = services.storage
        store.write_game_file(pid, "index.html", '<head><meta content="2.0.0" name="application-version"></head>')
        assert client.post(url, json=asset(store.game_revision(pid))).status_code == 422
        store.write_game_file(pid, "index.html", "<p>OK</p>")
        store.write_game_file(pid, "data/progress.json", "{}")
        assert client.post(url, json=asset(store.game_revision(pid))).status_code == 422
