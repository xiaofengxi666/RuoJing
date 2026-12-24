import asyncio
import hashlib
import json
import re
import shutil
import zipfile
from concurrent.futures import ThreadPoolExecutor

import pytest

from ruojing import codex_market
from ruojing.capabilities import MCPInput
from ruojing.library import Library
from ruojing.mcp_client import exchange
from ruojing.skill_market import read_market_reference


def test_catalog_installs_every_portable_package(tmp_path):
    catalog = codex_market.catalog()
    for slug, plugin in catalog.items():
        lib = Library(tmp_path / slug)
        if not plugin["sha256"]:
            assert not plugin["skills"] and not plugin["servers"] and plugin["notes"]
            with pytest.raises(ValueError):
                codex_market.install(lib, slug)
            continue
        pack = codex_market.install(lib, slug)
        assert pack["enabled"] and len(pack["skills"]) == len(plugin["skills"])
        assert len(pack.get("mcp_server_ids", [])) == len(plugin["servers"])
        assert all(s["activation"] == "on_demand" and s["enabled"] for s in pack["skills"])
        assert all(not c["enabled"] and not c["trusted"] for c in lib.entries("mcps") if c.get("plugin_id") == pack["id"])
    assert len(catalog["twilio-developer-kit"]["skills"]) > 20


def test_individual_nested_skill_and_frozen_long_reference(tmp_path):
    lib = Library(tmp_path)
    key = "build-report/report-to-pdf"
    skill = codex_market.install(lib, "data-analytics", key)
    assert skill["enabled"] and not lib.entries("plugins")
    assert Library(tmp_path).select_skills("web", [skill["id"]])[0]["marketplace"]["asset_id"] == "data-analytics/" + key
    assert codex_market.install(lib, "data-analytics", key)["id"] == skill["id"]
    large = codex_market.install(lib, "shopify", "shopify-hydrogen")
    assert len(large["instructions"]) <= 8000 and "SKILL.md" in large["references"]
    lib.delete("skills", large["id"], large["version"])
    assert len(read_market_reference(tmp_path, large, "SKILL.md")) > 100000
    with pytest.raises(ValueError):
        read_market_reference(tmp_path, large, "../SKILL.md")


def test_game_studio_scopes_and_offline_reading(services):
    from conftest import reply
    from ruojing.library import catalog_for
    from ruojing.runtime.tools import ToolContext, registry
    from ruojing.workspaces import WorkspaceUpdate

    svc = services(lambda *_: reply("已完成"))
    root = svc.library.path.parent
    pack = codex_market.install(svc.library, "game-studio")
    by_key = {s["marketplace"]["skill_path"].split("/")[1]: s for s in pack["skills"]}
    dimensions = {"phaser-2d-game": "2d", "three-webgl-game": "3d", "react-three-fiber-game": "3d",
                  "web-3d-asset-pipeline": "3d"}
    for key, member in by_key.items():
        single = codex_market.install(svc.library, "game-studio", key)
        for skill in (member, single):
            assert skill["marketplace"].get("suggested_dimension") == dimensions.get(key)
        for field in ("name", "description", "roles", "engines", "instructions", "references"):
            assert member[field] == single[field]
        assert member["roles"] and member["engines"] and "若境" in member["instructions"]
        upstream = read_market_reference(root, member, "upstream.md")
        cited = set(re.findall(r"\.\./\.\./(references/[\w-]+\.md)", upstream))
        assert cited and cited <= set(member["references"])
        for path in set(member["references"]) - {"upstream.md"}:
            sheet = read_market_reference(root, member, path)
            companions = re.findall(r"`([\w-]+\.md)`", sheet)
            assert sheet.strip() and all(f"references/{name}" in member["references"] for name in companions)
        svc.library.toggle_skill(single["id"], False)

    project = svc.storage.create_project("灯塔试玩", "dsl", "2d")
    ws = svc.workspaces.get(project["id"])
    svc.workspaces.update(project["id"], WorkspaceUpdate(expected_version=ws["version"], shared_skills=True))
    snapshot = svc.context_snapshot(project, "检查触屏、暂停和重开")
    playtest = by_key["game-playtest"]
    assert playtest["id"] in {s["id"] for s in catalog_for(snapshot, "playtester")}
    assert playtest["id"] not in {s["id"] for s in catalog_for(snapshot, "modeler")}
    assert by_key["three-webgl-game"]["id"] not in {s["id"] for s in snapshot["skill_catalog"]}
    with pytest.raises(ValueError, match="不适用于当前引擎"):
        svc.library.select_skills("godot", [playtest["id"]])
    svc.library.toggle_plugin(pack["id"], False, pack["version"])

    ctx = ToolContext(svc, project["id"], run_id=None, task_id="walk", role="playtester", session_id="walk")
    ctx.state.update(snapshot)
    async def load(**args):
        return await registry.call(ctx, "use_skill", dict(skill_id=playtest["id"], **args), ["use_skill"])

    ok, result = asyncio.run(load())
    assert ok and "report_experience" in result.text
    ok, result = asyncio.run(load(reference="references/playtest-checklist.md"))
    assert ok and "# Playtest Checklist" in result.text
    ok, _ = asyncio.run(load(reference="../../references/playtest-checklist.md"))
    assert not ok


@pytest.mark.parametrize("as_plugin", [False, True])
def test_update_game_studio_keeps_identity_activation_and_frozen_resources(tmp_path, monkeypatch, as_plugin):
    from test_api import client

    key = "game-playtest"
    current = codex_market.catalog()["game-studio"]
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    path = legacy / "game-studio.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"skills/{key}/SKILL.md", "Legacy instructions")
        archive.writestr(f"skills/{key}/references/legacy.md", "Legacy sheet")
    old_catalog = {**current, "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                   "skills": [dict(key=key, name="旧版试玩", description="旧版方法", prompts=[])]}
    with client(tmp_path, monkeypatch) as http:
        library = http.app.state.services.library
        url = "/api/extensions/catalog/game-studio/install"
        params = {} if as_plugin else {"skill": key}
        with monkeypatch.context() as patch:
            patch.setattr(codex_market, "DATA", legacy)
            patch.setattr(codex_market, "catalog", lambda: {"game-studio": old_catalog})
            old = http.post(url, params=params).json()
        frozen = old["skills"][0] if as_plugin else old
        disabled = library.toggle_skill(frozen["id"], False)
        if as_plugin:
            disabled = library.toggle_plugin(old["id"], False, disabled["version"])
        assert http.post(url, params=params).status_code == 409
        assert http.post(url, params={**params, "expected_version": old["version"]}).status_code == 409
        response = http.post(url, params={**params, "expected_version": disabled["version"]})
        response.raise_for_status()
        updated = response.json()
        assert updated["id"] == old["id"] and not updated["enabled"]
        method = next(s for s in library.skills() if s["id"] == frozen["id"])
        assert not method["enabled"] and "playtester" in method["roles"]
        assert "references/playtest-checklist.md" in method["references"]
        assert read_market_reference(library.path.parent, frozen, "references/legacy.md") == "Legacy sheet"


def test_mcp_ownership_retries_and_masking(tmp_path):
    from ruojing.capability_api import masked

    lib = Library(tmp_path)
    with ThreadPoolExecutor(max_workers=3) as pool:
        calls = [pool.submit(codex_market.install_connection, lib, "github", "github") for _ in range(3)]
    server = calls[0].result()
    assert all(call.result()["id"] == server["id"] for call in calls)
    assert server["headers"] == {} and not server["enabled"]
    updated = MCPInput(**{k: server[k] for k in MCPInput.model_fields if k in server}).model_copy(
        update={"name": "工作仓库", "headers": {"Authorization": "fixture-only"}, "expected_version": 1})
    lib.save("mcps", updated, server["id"])
    pack = codex_market.install(lib, "github")
    assert codex_market.install(lib, "github")["id"] == pack["id"]
    assert pack["mcp_server_ids"] == [server["id"]]
    assert masked(codex_market.install_connection(lib, "github", "github"))["headers"] == {"Authorization": "***"}
    lib.delete("plugins", pack["id"], pack["version"])
    assert any(m["name"] == "工作仓库" for m in lib.entries("mcps"))
    pack = codex_market.install(lib, "figma")
    owned = codex_market.install_connection(lib, "figma", "figma")
    assert owned["plugin_id"] == pack["id"]
    lib.delete("mcps", owned["id"], owned["version"])
    restored = codex_market.install_connection(lib, "figma", "figma")
    pack = next(p for p in lib.entries("plugins") if p["id"] == pack["id"])
    assert pack["mcp_server_ids"] == [restored["id"]]
    lib.delete("plugins", pack["id"], pack["version"])
    assert not any(m["id"] == restored["id"] for m in lib.entries("mcps"))


@pytest.mark.usefixtures("restricted_child_workspace")
@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is required for the packaged stdio servers")
@pytest.mark.parametrize(("slug", "key", "tool"), [
    ("data-analytics", "dataAnalyticsWidgets", "render_chart"),
    ("creative-production", "creative_production_mcp", "creative_production_board"),
])
def test_packaged_stdio_discovers_real_tools(tmp_path, slug, key, tool):
    cfg = codex_market.install_connection(Library(tmp_path), slug, key)
    reply = asyncio.run(exchange(cfg, "tools/list", timeout=15))
    assert tool in {t["name"] for t in reply["tools"]}


def test_catalog_routes_and_bad_selection(tmp_path, monkeypatch):
    from conftest import creator_client

    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        base = "/api/extensions/catalog"
        result = client.get(base)
        assert result.is_success and not any("client_secret" in json.dumps(row) for row in result.json())
        assert client.post(base + "/github/install", params={"skill": "imaginary"}).status_code == 404
        assert client.post(base + "/unknown/install").status_code == 404
        assert client.post(base + "/teams/install").status_code == 422
        assert client.post(base + "/github/mcp/missing").status_code == 404
        assert client.post(base + "/github/mcp/github").json()["enabled"] is False
