"""Real offline compiler checks; no model or external generation requests."""
import asyncio
import base64
import json
import re
from pathlib import Path

import pytest

from ruojing.engines.base import run_process
from ruojing.engines.web_bundle import bundle_html, esbuild_module
from ruojing.runtime.tools import ToolContext, registry


@pytest.fixture
def compiler(services):
    svc = services(lambda *_: pytest.fail("packaging must not call the model"))
    project = svc.storage.create_project("offline bundle fixture", "web", "2d")
    node = svc.engine_for(project).node()
    module = esbuild_module(node) if node else None
    if not node or not module:
        pytest.skip("needs local Node.js and the pinned web esbuild dependency")
    return svc, project, node, module


def test_single_artifact_bundles_modules_styles_importmap_and_asset(compiler):
    svc, project, node, module = compiler
    files = {
        "index.html": b'''<!doctype html><html><head><link rel="stylesheet" href="style.css">
          <script type="importmap">{"imports":{"math":"./src/math.js"}}</script></head>
          <body><img src="assets/pixel.png"><script type="module" src="src/main.js"></script></body></html>''',
        "style.css": b"body { background-image: url('./assets/pixel.png'); color: red; }",
        "assets/pixel.png": base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"),
        "src/math.js": b"export const score = 7;",
        "src/main.js": b"import {score} from 'math'; import sprite from '../assets/pixel.png'; globalThis.result = [score, sprite.startsWith('data:')];",
        "vendor/LICENSE": b"Fixture license text",
    }
    content, report = asyncio.run(bundle_html("index.html", files, node, module))
    assert "type=\"importmap\"" not in content and "src=\"src/main.js\"" not in content
    assert 'src="data:image/png;base64,' in content and "<style>" in content and "color: red" in content
    assert "Fixture license text" in content and set(files) <= set(report["inputs"])
    code = re.search(r'<script type="module">\n(.*?)\n</script>', content, re.S)[1]
    status, output = asyncio.run(run_process([node, "--input-type=module", "-"], input=(code + "\nconsole.log(JSON.stringify(globalThis.result));").encode()))
    assert status == 0 and json.loads(output) == [7, True]


def test_shared_module_executes_once_and_inline_entries_keep_order(compiler):
    _, _, node, module = compiler
    files = {"index.html": b'''<html><body><script type="module">import './shared.js'; globalThis.trace.push(1);</script>
             <script type="module">import './shared.js'; globalThis.trace.push(2);</script></body></html>''',
             "shared.js": b"globalThis.trace = (globalThis.trace || []).concat('shared');"}
    content, _ = asyncio.run(bundle_html("index.html", files, node, module))
    code = re.search(r'<script type="module">\n(.*?)\n</script>', content, re.S)[1]
    status, output = asyncio.run(run_process([node, "--input-type=module", "-"], input=(code + "\nconsole.log(JSON.stringify(globalThis.trace));").encode()))
    assert status == 0 and json.loads(output) == ["shared", 1, 2]


def test_native_module_asset_urls_are_inlined_without_rewriting_source(compiler):
    _, _, node, module = compiler
    source = (b"// import(variable) in documentation is not a dynamic import.\n"
              b"const example = \"new URL('not-a-real.png', import.meta.url)\";\n"
              b"globalThis.result = new URL('../assets/message.json', import.meta.url).href;")
    files = {"index.html": b'<script type="module" src="src/main.js"></script>',
             "src/main.js": source, "assets/message.json": b'{"score":7}'}
    content, report = asyncio.run(bundle_html("index.html", files, node, module))
    assert files["src/main.js"] == source and "assets/message.json" in report["inputs"]
    code = re.search(r'<script type="module">\n(.*?)\n</script>', content, re.S)[1]
    status, output = asyncio.run(run_process([node, "--input-type=module", "-"],
        input=(code + "\nconsole.log(JSON.stringify(await (await fetch(globalThis.result)).json()));").encode()))
    assert status == 0 and json.loads(output) == {"score": 7}


def test_real_three_module_is_compiled_locally_and_tool_returns_only_a_receipt(compiler):
    svc, project, _, _ = compiler
    vendor = Path(__file__).resolve().parents[1] / "ruojing/engines/vendor/three"
    if not (vendor / "three.module.js").is_file():
        pytest.skip("requires bundled Three.js")
    sources = {"index.html": '<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js"}}</script>'
               '<script type="module" src="main.js"></script>',
               "main.js": "import {Vector3} from 'three'; globalThis.vector = new Vector3(1,2,3).length();"}
    for path, content in sources.items():
        svc.storage.write_game_file(project["id"], path, content)
    for name in ("three.module.js", "three.core.js", "LICENSE"):
        svc.storage.write_game_bytes(project["id"], "vendor/three/" + name, (vendor / name).read_bytes())
    ctx = ToolContext(svc, project["id"], role="web_engineer")
    ok, result = asyncio.run(registry.call(ctx, "bundle_web_game", {}, ["bundle_web_game"]))
    assert ok, result.text
    assert len(result.text) < 1000 and result.artifacts == ["standalone.html"]
    artifact = svc.storage.read_game_bytes_snapshot(project["id"], "standalone.html")[0].decode("utf-8")
    assert "Vector3" in artifact and len(artifact) > 10000 and "MIT License" in artifact
    assert svc.storage.read_game_file(project["id"], "main.js") == sources["main.js"]
    assert not svc.model.requests


@pytest.mark.parametrize("source,extra,message", [
    ("import {missing} from './missing.js';", {}, "依赖不存在"),
    ("const path='./part.js'; import(path);", {"part.js": b"export const part=1;"}, "动态计算"),
    ("globalThis.picture='./assets/p.png';", {"assets/p.png": b"fixture"}, "静态 import"),
])
def test_incomplete_packaging_reports_the_specific_dependency(compiler, source, extra, message):
    _, _, node, module = compiler
    files = {"index.html": b'<script type="module" src="main.js"></script>', "main.js": source.encode(), **extra}
    with pytest.raises(ValueError, match=message):
        asyncio.run(bundle_html("index.html", files, node, module))


def test_source_change_during_compile_preserves_existing_output(compiler, monkeypatch):
    from ruojing.tools import web_bundle
    svc, project, _, _ = compiler
    svc.storage.write_game_file(project["id"], "index.html", "<p>original</p>")
    svc.storage.write_game_file(project["id"], "standalone.html", "previous artifact")
    async def compile_then_change(entry, snapshot, node, module):
        revision = svc.storage.read_game_bytes_snapshot(project["id"], entry)[1]
        svc.storage.write_game_file(project["id"], entry, "<p>new source</p>", expected_revision=revision)
        return "stale artifact", {"inputs": [entry], "warnings": []}
    monkeypatch.setattr(web_bundle, "bundle_html", compile_then_change)
    ctx = ToolContext(svc, project["id"])
    ok, result = asyncio.run(registry.call(ctx, "bundle_web_game", {}, ["bundle_web_game"]))
    assert not ok and "打包期间" in result.text
    assert svc.storage.read_game_file(project["id"], "standalone.html") == "previous artifact"


def test_playtest_entry_preserves_legacy_scenario_identity():
    from ruojing.playtesting import PlayScenario, scenario_key
    old = dict(name="fixture scenario", steps=[dict(action="inspect", label="ready")])
    scenario = PlayScenario(**old).model_dump()
    legacy = {key: value for key, value in scenario.items() if key not in {"entry", "standalone"}}
    assert scenario_key(scenario) == scenario_key(legacy)
    assert scenario_key({**scenario, "entry": "standalone.html"}) != scenario_key(legacy)
    assert scenario_key({**scenario, "standalone": True}) != scenario_key(legacy)


def test_standalone_playtest_serves_the_artifact_without_source_dependencies(tmp_path):
    import httpx
    from ruojing.playtesting import game_server
    (tmp_path / "standalone.html").write_text("<p>packed</p>", encoding="utf-8")
    (tmp_path / "source.js").write_text("const original = 1;", encoding="utf-8")
    with game_server(tmp_path, only_file="standalone.html") as origin, httpx.Client(trust_env=False) as client:
        assert client.get(origin + "/standalone.html").text == "<p>packed</p>"
        assert client.get(origin + "/source.js").status_code == 404


def test_generated_html_runs_without_source_files_in_real_browser(compiler, tmp_path):
    from ruojing.playtesting import PlayScenario, run_scenario
    svc, project, node, module = compiler
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("needs an installed Chromium/Edge/Chrome")
    files = {"index.html": b'<html><head><link rel="stylesheet" href="style.css"><script src="setup.js"></script></head>'
                          b'<body><button id="start">Start</button><script type="module" src="main.js"></script></body></html>',
             "style.css": b"#start { color: rgb(12, 34, 56); }",
             "setup.js": b"window.initialCount = 0;",
             "assets/pixel.png": base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"),
             "counter.js": b"export function next(n) { return n + 1; }",
             "main.js": b"import {next} from './counter.js'; window.__ruojingReady=false;"
                        b"const sprite=new Image(); sprite.src=new URL('./assets/pixel.png', import.meta.url).href; await sprite.decode();"
                        b"let count=window.initialCount; const button=document.querySelector('#start');"
                        b"button.onclick=()=>count=next(count);"
                        b"window.__ruojingInspect=()=>({count, color:getComputedStyle(button).color, spriteWidth:sprite.naturalWidth});"
                        b"window.__ruojingReady=true;"}
    content, _ = asyncio.run(bundle_html("index.html", files, node, module))
    delivery = tmp_path / "isolated-delivery"
    delivery.mkdir()
    (delivery / "packed game.html").write_text(content, encoding="utf-8")
    scenario = PlayScenario(name="standalone input", entry="packed game.html", standalone=True, steps=[
        dict(action="click", label="start", selector="#start", duration_ms=0),
        dict(action="inspect", label="count", duration_ms=0, expect=dict(path="count", value=1, area="start")),
        dict(action="inspect", label="style", duration_ms=0, expect=dict(path="color", value="rgb(12, 34, 56)", area="layout")),
        dict(action="inspect", label="resource", duration_ms=0, expect=dict(path="spriteWidth", value=1, area="layout"))])
    report = asyncio.run(run_scenario(browser, delivery, tmp_path / "browser-evidence", scenario))
    assert report["ok"], report.get("errors")
    assert all(check["passed"] for check in report["checks"])
