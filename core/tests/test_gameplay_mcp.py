"""Test the public connector from its ZIP, with a real MCP client and an isolated Core."""
import asyncio
import base64
import io
import json
import os
import re
import runpy
import sys
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import pytest
import yaml

from conftest import TEST_AUTH_TOKEN
from ruojing.run_status import EXECUTING
from ruojing.services import Services
from scripts.build_gameplay_mcp import PACKAGE, SLUG, VERSION, build_package
from test_game_authoring_mcp import CONTRACT, HTML, MAIN, RULES, author, puzzle_scenario
from test_workspace_transports import live_core

mcp = pytest.importorskip("mcp")

EXPECTED = {"game_preview", "game_use", "game_frame", "game_check_rules", "game_delivery", "verify_game", "get_run"}


@pytest.fixture(scope="module")
def package(tmp_path_factory):
    folder = tmp_path_factory.mktemp("connector")
    with zipfile.ZipFile(io.BytesIO(build_package())) as archive:
        archive.extractall(folder)
    return folder / PACKAGE / SLUG


def config(package):
    return json.loads((package / "mcp.json").read_text("utf-8"))["mcpServers"][SLUG]


def test_public_package(package, tmp_path, monkeypatch):
    raw = build_package()
    assert raw == build_package()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        members = {f"{PACKAGE}/{SLUG}/{name}" for name in (
            "README.md", "LICENSE", "NOTICE", "manifest.json", "token-schema.json", "mcp.json",
            "requirements.txt", "server.py", "tools.json", "icon.png")}
        assert sorted(archive.namelist()) == sorted(members | {f"{PACKAGE}/plugin.yaml"})
        for entry in archive.infolist():
            assert entry.file_size <= entry.compress_size * 50
            assert TEST_AUTH_TOKEN.encode() not in archive.read(entry)

    hub = yaml.safe_load((package.parent / "plugin.yaml").read_bytes())
    manifest = json.loads((package / "manifest.json").read_bytes())
    assert hub["runtime"] == {"type": "agent-mcp"} and manifest["package_type"] == "mcp"
    assert manifest["id"] == hub["name"] == SLUG and manifest["version"] == hub["version"] == VERSION
    assert manifest["integration"] == {"type": "stdio-mcp", "file": "mcp.json"}
    fields = json.loads((package / "token-schema.json").read_bytes())["fields"]
    assert [f["key"] for f in fields if f.get("secret")] == ["RUOJING_AUTH_TOKEN"]
    assert config(package)["env"] == {
        "RUOJING_CORE_URL": "${RUOJING_CORE_URL}", "RUOJING_AUTH_TOKEN": "${RUOJING_AUTH_TOKEN}"}
    tools = {spec["name"]: spec for spec in json.loads((package / "tools.json").read_bytes())}
    assert tools.keys() == EXPECTED
    assert all(not spec["inputSchema"]["additionalProperties"] for spec in tools.values())
    assert not tools["verify_game"]["annotations"]["readOnlyHint"]
    assert tools["game_delivery"]["annotations"]["readOnlyHint"]

    if checkout := os.getenv("RUOJING_TEST_SKILLHUB"):
        monkeypatch.syspath_prepend(str(Path(checkout) / "marketplace"))
        monkeypatch.syspath_prepend(str(Path(checkout) / "cli"))
        from cli_core.plugin import plugin_pack, plugin_validate
        from plugins_market.validation import extract_plugin_metadata

        assert plugin_validate(package.parent).ok
        for payload in (raw, plugin_pack(package.parent, tmp_path / "cli").read_bytes()):
            metadata = extract_plugin_metadata(payload)
            assert metadata["plugin_type"] == "agent-mcp" and metadata["icon_bytes"]
            assert metadata["name"] == SLUG and metadata["version"] == VERSION


def test_quickstart_examples(package):
    from jsonschema import validate

    examples = re.findall(r"```json\n(.*?)\n```", (package / "README.md").read_text("utf-8"), re.S)
    preview, verify = map(json.loads, examples)
    verify["verification"]["expected_revision"] = "a" * 64
    schemas = {item["name"]: item["inputSchema"] for item in json.loads((package / "tools.json").read_bytes())}
    validate(preview, schemas["game_use"])
    validate(verify, schemas["verify_game"])
    assert verify["verification"]["acceptance"] == CONTRACT


def test_settings_and_run_scope(package, monkeypatch):
    module = runpy.run_path(str(package / "server.py"))
    monkeypatch.delenv("RUOJING_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("RUOJING_CORE_URL", raising=False)
    with pytest.raises(ValueError, match="RUOJING_AUTH_TOKEN"):
        module["settings"]()
    monkeypatch.setenv("RUOJING_AUTH_TOKEN", TEST_AUTH_TOKEN)
    for url in ("http://example.org:8765", "http://localhost:0", "http://127.0.0.1:8765/api"):
        monkeypatch.setenv("RUOJING_CORE_URL", url)
        with pytest.raises(ValueError, match="RUOJING_CORE_URL"):
            module["settings"]()
    monkeypatch.setenv("RUOJING_CORE_URL", "http://127.0.0.1:8765/")
    assert module["settings"]() == ("http://127.0.0.1:8765", TEST_AUTH_TOKEN)
    assert "RUOJING_AUTH_TOKEN" not in os.environ
    with pytest.raises(ValueError, match="验收任务"):
        module["verification_status"]({"purpose": "creation", "prompt": "fixture"})


@asynccontextmanager
async def connect(package, url, token=TEST_AUTH_TOKEN):
    from mcp.client.stdio import stdio_client

    launch = config(package)
    assert launch["command"] == "python"
    params = mcp.StdioServerParameters(command=launch["command"], args=launch["args"], cwd=str(package),
        env={"RUOJING_CORE_URL": url, "RUOJING_AUTH_TOKEN": token})
    async with stdio_client(params) as streams, mcp.ClientSession(*streams) as session:
        result = await session.initialize()
        assert result.serverInfo.name == SLUG and result.serverInfo.version == VERSION
        assert {tool.name for tool in (await session.list_tools()).tools} == EXPECTED
        yield session


@pytest.fixture
def core_service(services, monkeypatch):
    svc = services(author)
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent), prepend=os.pathsep)
    monkeypatch.setenv("RUOJING_HOME", str(svc.storage.root.parent))
    monkeypatch.setattr(Services, "create", lambda: svc)
    return svc


@pytest.fixture
def puzzle(core_service):
    svc = core_service
    pid = svc.storage.create_project("Two doors", "web", "2d")["id"]
    for file, content in (("index.html", HTML), ("src/main.js", MAIN), ("src/rules.js", RULES)):
        svc.storage.write_game_file(pid, file, content)
    return svc, pid


def test_stdio_authentication_and_arguments(package, puzzle, monkeypatch):
    _, pid = puzzle

    async def exercise(url):
        async with connect(package, url, "x" * 40) as session:
            denied = await session.call_tool("game_delivery", {"project_id": pid})
            assert denied.isError and "401" in denied.content[0].text
            assert "x" * 40 not in denied.content[0].text
            for name, args in (
                ("create_workspace", {}),
                ("game_preview", {"project_id": "bad"}),
                ("game_delivery", {"project_id": pid, "extra": "invalid"}),
                ("game_frame", {"project_id": pid, "evidence_id": "pt_" + "a" * 32, "frame": 8}),
                ("game_use", {"project_id": pid, "scenario": {"steps": []}}),
                ("get_run", {"run_id": "bad"}),
            ):
                error = await session.call_tool(name, args)
                assert error.isError and "Core" not in error.content[0].text, error.content

    with live_core(monkeypatch) as url:
        asyncio.run(exercise(url))


def test_gameplay_and_verification_over_stdio(package, puzzle, monkeypatch):
    svc, pid = puzzle
    if not svc.engines["web"].browser():
        pytest.skip("需要 Edge 或 Chrome")

    async def exercise(url):
        async with connect(package, url) as session:
            async def invoke(name, **args):
                if name != "get_run":
                    args["project_id"] = pid
                result = await session.call_tool(name, args)
                assert not result.isError, result.content
                return result.structuredContent or json.loads(result.content[0].text)

            preview = await invoke("game_preview")
            async with httpx.AsyncClient(trust_env=False) as browser:
                assert "Two doors" in (await browser.get(preview["url"])).text
            revision = (await invoke("game_delivery"))["current_revision"]
            routes = [dict(name="solve", actions=["left", "right"], expect={"phase": "won"})]
            rules = await invoke("game_check_rules", suite=dict(seed=0, routes=routes))
            assert rules["ok"] and rules["routes"][0]["repeatable"] and rules["revision"] == revision
            wrong = await invoke("game_check_rules", suite=dict(seed=1, routes=routes))
            assert not wrong["ok"] and wrong["routes"][0]["checks"][0]["actual"] == "lost"
            for device in ("desktop", "mobile"):
                play = await invoke("game_use", scenario=puzzle_scenario(device))
                assert play["ok"] and play["revision"] == revision
                image = await session.call_tool("game_frame", dict(project_id=pid, evidence_id=play["id"], frame=0))
                assert not image.isError and image.content[0].mimeType == "image/png"
                assert base64.b64decode(image.content[0].data, validate=True).startswith(b"\x89PNG\r\n\x1a\n")

            request = dict(request_id="test-verify", expected_revision=revision, acceptance=CONTRACT)
            run = await invoke("verify_game", verification=request)
            assert run["expected_revision"] == revision and run["project_id"] == pid
            assert (await invoke("verify_game", verification=request))["id"] == run["id"]
            async with asyncio.timeout(150):
                while True:
                    status = await invoke("get_run", run_id=run["id"])
                    if status["status"] not in EXECUTING:
                        break
                    await asyncio.sleep(.2)
            assert status["status"] == "completed", status
            assert not ({"events", "prompt", "context", "harness"} & status.keys())
            assert status["tasks"] and all("prompt" not in task for task in status["tasks"])
            verdict = await invoke("game_delivery")
            assert verdict["accepted"] and verdict["run_id"] == run["id"] and verdict["current_revision"] == revision
            stale = await session.call_tool("verify_game", dict(project_id=pid, verification={
                **request, "request_id": "stale", "expected_revision": "0" * 64}))
            assert stale.isError and "409" in stale.content[0].text
            assert len(svc.storage.list_runs(pid)) == 1

    with live_core(monkeypatch) as url:
        asyncio.run(exercise(url))


def test_compiled_dsl_browser_game(package, core_service, tmp_path_factory, monkeypatch):
    from ruojing.dsl_benchmark import CASES, scenarios
    from test_dsl_web_delivery import open_existing, prepare

    engine = core_service.engines["dsl"]
    if not engine.browser() or not engine.compiler_cmd():
        pytest.skip("需要浏览器与若境 DSL 编译器")

    async def exercise(url, pid, revision):
        async with connect(package, url) as session:
            result = await session.call_tool("game_delivery", {"project_id": pid})
            assert not result.isError and result.structuredContent["target"] == "web"
            assert result.structuredContent["current_revision"] == revision
            scenario = scenarios(CASES[0], "desktop")[0].model_dump(exclude_defaults=True)
            result = await session.call_tool("game_use", {"project_id": pid, "scenario": scenario})
            assert not result.isError, result.content
            assert result.structuredContent["ok"] and result.structuredContent["revision"] == revision

    with live_core(monkeypatch) as url:
        with httpx.Client(base_url=url, headers={"Authorization": "Bearer " + TEST_AUTH_TOKEN},
                          trust_env=False, timeout=60) as http:
            pid = open_existing(http, tmp_path_factory.mktemp("external") / "coins", CASES[0])
            revision = prepare(http, pid)
        asyncio.run(exercise(url, pid, revision))
