"""Real offline compiler checks; no model or external generation requests."""
import asyncio
import base64
import hashlib
import json
import re
import struct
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


@pytest.mark.parametrize("device,fault,expected", [
    ("desktop", "", None), ("mobile", "", None),
    ("desktop", "mute-leaks", "muted_core"), ("mobile", "no-restored-sfx", "restored_core"),
])
def test_production_kit_and_audio_check_in_browser(compiler, tmp_path, device, fault, expected):
    from ruojing.engines.web import PRODUCTION_KIT
    from ruojing.game_production import _audio_route_issue, production_results
    from ruojing.playtesting import PlayScenario, run_scenario
    svc, project, node, module = compiler
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("needs Chromium")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    game = svc.storage.game_dir(pid)
    root = Path(__file__).resolve().parents[1] / "ruojing"
    tune = root / "game_starters/tpl_00000000100e/game/tuning.json"
    fixture = Path(__file__).with_name("fixtures") / "web_production_kit.js"
    source = fixture.read_text("utf-8").replace('const fault = "";', f"const fault = {json.dumps(fault)};")
    html = ('<!doctype html><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">'
            '<link rel=stylesheet href="vendor/ruojing-ui.css"><canvas width=160 height=100></canvas>'
            '<script type=module src="src/main.js"></script>')
    files = {"vendor/" + asset: (game / "vendor" / asset).read_bytes() for asset in PRODUCTION_KIT}
    files.update({"index.html": html.encode(), "src/main.js": source.encode(), "tuning.json": tune.read_bytes()})
    for path, data in files.items():
        svc.storage.write_game_bytes(pid, path, data)
    pointer = "touch" if device == "mobile" else "click"
    def control(name, key, label, **extra):
        action = dict(action="touch", selector="#" + name) if device == "mobile" else dict(action="key", key=key)
        return dict(action, label=label, **extra)
    route = PlayScenario(name="收取与送达", device=device, steps=[
        dict(action=pointer, selector="#start", label="开始", duration_ms=350),
        control("collect", "KeyC", "拾取", purpose="core", duration_ms=300,
                expect=dict(area="progress", path="parcels", value=1)),
        dict(action="inspect", label="布局", expect=dict(area="layout", path="css", value="absolute")),
        control("deliver", "KeyD", "送达", expect=dict(area="ending", path="phase", value="won")),
        dict(action=pointer, selector="#restart", label="重开", expect=dict(area="restart", path="parcels", value=0)),
    ])
    async def run():
        report = await run_scenario(browser, game, tmp_path / "game", route, production=True,
                                    require_audio=True, require_performance=False)
        assert report["ok"], report["errors"]
        assert len(report["steps"]) == len(route.steps) and report["checks"][0]["actual"] == 1
        assert report["performance"]["bootstrap_ready_ms"] > 0
        assert report["performance"]["first_contentful_paint_ms"] > 0
        assert "start_response_ms" not in report["performance"]
        trial = report["audio_trial"]
        assert trial["mode"] == "detected" and report["browser_runs"] == 2
        assert report["steps"][trial["source_step"]]["mute_selector"] == "[data-rj-mute]"
        assert trial["ok"] == (expected is None), trial
        issue = _audio_route_issue(trial["steps"])
        assert (issue["stage"] if issue else None) == expected, issue
        gate, = production_results(game, dict(gates=["audio"], silent=False), [report], "r")
        assert gate["device_issues"].get(device, {}).get("stage") == expected
        if not fault:
            content, _ = await bundle_html("index.html", files, node, module)
            (game / "standalone.html").write_text(content, "utf-8")
            _, cycle = route.audio_route()
            bundled = route.model_copy(update=dict(entry="standalone.html", standalone=True, audio_check=None,
                steps=[*cycle.steps, *route.steps[2:]]))
            isolated = await run_scenario(browser, game, tmp_path / "bundle", bundled, production=True, require_performance=False)
            assert isolated["ok"], isolated["errors"]
            assert not isolated["blocked_requests"] and not _audio_route_issue(isolated["steps"])
    asyncio.run(run())


def test_bootstrap_measures_overflow_without_mutating_game_state(services):
    from ruojing.playtesting import game_server, probe_page

    svc = services(lambda *_: pytest.fail("bootstrap checks need no model"))
    project = svc.storage.create_project("检查页面宽度", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("needs Chromium")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "index.html", "<!doctype html><canvas width=160 height=100></canvas>")
    svc.storage.write_game_file(pid, "tuning.json", '{"version":1,"parameters":[]}')

    async def check(url):
        async with probe_page(browser, url, local_only=True) as page:
            for _ in range(100):
                if await page.evaluate("location.href !== 'about:blank' && document.readyState === 'complete'"):
                    break
                await asyncio.sleep(.05)
            observed = await page.evaluate("""import('./vendor/ruojing-bootstrap.js').then(async ({bootstrapGame}) => {
                const state = Object.freeze({phase:'playing'});
                const first = await bootstrapGame({inspect: () => state, init() {}});
                const normal = window.__ruojingInspect();
                const board = document.querySelector('canvas');
                board.style.width = '200vw';
                const wide = window.__ruojingInspect();
                board.style.width = '50vw';
                const fit = window.__ruojingInspect();
                first.dispose();
                const second = await bootstrapGame({inspect: () => ({overflow:'custom'}), init() {}});
                const explicit = window.__ruojingInspect();
                second.dispose();
                return [normal, wide, fit, explicit, state, window.__ruojingReady, typeof window.__ruojingInspect];
            })""", await_promise=True)
            assert observed == [dict(phase="playing", overflow=False), dict(phase="playing", overflow=True),
                                dict(phase="playing", overflow=False), dict(overflow="custom"),
                                dict(phase="playing"), False, "undefined"]

    with game_server(svc.storage.game_dir(pid)) as url:
        asyncio.run(check(url))


def test_mobile_kit_hud_multitouch_and_focus(services):
    from ruojing.playtesting import OBSERVE, game_server, probe_page

    svc = services(lambda *_: pytest.fail("UI checks need no model"))
    project = svc.storage.create_project("手机触控", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("needs Chromium")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "index.html", """<!doctype html><meta charset="utf-8">
        <meta name="viewport" content="width=device-width,initial-scale=1">
        <link rel="stylesheet" href="vendor/ruojing-ui.css"><body></body>""")

    async def check(url):
        async with probe_page(browser, url, local_only=True) as page:
            await page.send("Emulation.setDeviceMetricsOverride", dict(width=390, height=844, deviceScaleFactor=1, mobile=True))
            await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=True, maxTouchPoints=2))
            for _ in range(100):
                if await page.evaluate("location.href !== 'about:blank' && document.readyState === 'complete'"):
                    break
                await asyncio.sleep(.05)
            await page.evaluate("""import('./vendor/ruojing-ui.js').then(({createGameUI}) => {
                window.ui = createGameUI({title:'冰湖', controls:'joystick', hint:'滑向冰岸', onPause() {}, onMuteToggle: v => v,
                    hud:[{id:'cargo', label:'UninterruptedLabel'.repeat(7)}],
                    actions:[{id:'jump', label:'跳跃', key:'KeyJ'}]});
                document.querySelector('#start').click();
                ui.setHud({cargo:'9'.repeat(48)});
            })""", await_promise=True)
            sizes = await page.evaluate("""(() => {
                const meter = document.querySelector('.rj-meter');
                for (const animation of meter.querySelector('strong').getAnimations()) {
                    animation.pause();
                    animation.currentTime = 0;
                }
                return [innerWidth, document.documentElement.scrollWidth, meter.scrollWidth, meter.clientWidth,
                        meter.getBoundingClientRect().right, document.querySelector('.rj-options').getBoundingClientRect().left];
            })()""")
            assert sizes[:2] == [390, 390] and sizes[2] <= sizes[3] and sizes[4] <= sizes[5], sizes
            typography = (await page.evaluate(OBSERVE))["mobile_type"]
            assert typography["primary"]["px"] >= 16 and typography["auxiliary"]["px"] >= 14, typography
            await page.send("Emulation.setDeviceMetricsOverride", dict(width=320, height=640, deviceScaleFactor=1, mobile=True))
            await page.evaluate("ui.setMuted(true); ui.setHud({cargo:9999999999})")
            narrow = await page.evaluate(OBSERVE)
            assert not narrow["overflow"] and not narrow["ui_overlaps"] and not narrow["hud"][0]["clipped"]
            assert all(min(item["width"], item["height"]) >= 44 for item in narrow["controls"] if item["visible"])
            await page.send("Emulation.setDeviceMetricsOverride", dict(width=390, height=844, deviceScaleFactor=1, mobile=True))
            points = await page.evaluate("""['joystick','jump'].map((id,i) => {
                const r = document.getElementById(id).getBoundingClientRect();
                return {id:i+1, x:r.left+r.width*(i === 0 ? .8 : .5), y:r.top+r.height*.5};
            })""")

            async def touch(kind, points):
                await page.send("Input.dispatchTouchEvent", dict(type=kind, touchPoints=points))

            await touch("touchStart", points[:1])
            await touch("touchStart", points)
            state = await page.evaluate("ui.getInput()")
            assert state["x"] > .4 and state["buttons"].get("jump"), state
            assert await page.evaluate("!!document.querySelector('#jump[data-rj-held]')")
            await touch("touchCancel", [])
            assert await page.evaluate("ui.getInput()") == dict(x=0, y=0, buttons={})
            assert not await page.evaluate("!!document.querySelector('[data-rj-held]')")
            await touch("touchStart", points[1:])
            assert await page.evaluate("ui.getInput().buttons.jump")
            assert await page.evaluate("ui.setCooldown('jump', 1.3); document.querySelector('#jump').disabled && !ui.getInput().buttons.jump")
            assert not await page.evaluate("!!document.querySelector('[data-rj-held]')")
            assert await page.evaluate("ui.setCooldown('jump', 0); !document.querySelector('#jump').disabled")
            await touch("touchEnd", [])
            await page.send("Input.dispatchKeyEvent", dict(type="keyDown", code="KeyJ", key="j"))
            assert await page.evaluate("!!document.querySelector('#jump[data-rj-held]')")
            await page.send("Input.dispatchKeyEvent", dict(type="keyUp", code="KeyJ", key="j"))
            assert not await page.evaluate("!!document.querySelector('[data-rj-held]')")
            await touch("touchStart", points[:1])
            assert await page.evaluate("ui.getInput().x") > .4
            assert await page.evaluate("window.dispatchEvent(new Event('blur')); ui.getInput().x") == 0
            await touch("touchEnd", [])
            assert await page.evaluate("ui.showResult({won:true}); document.activeElement.id") == "restart"
            assert await page.evaluate("ui.destroy(); !document.querySelector('.rj-game-ui')")
            await page.evaluate("""document.body.innerHTML = `<canvas></canvas><button style='font-size:8px' aria-label='声音'>♫</button>
                <aside data-rj-hud style='font-size:22px'><span hidden>隐藏</span><small style='font-size:12px'>回合</small>
                <strong id='count' style='font-size:clamp(13px,2vw,18px)'>99</strong><span style='opacity:0;font-size:6px'>占位</span>
                <span style='position:fixed;left:-100px;font-size:5px'>越界</span></aside>`""")
            measured = (await page.evaluate(OBSERVE))["mobile_type"]
            assert measured == dict(sampled=2, primary=dict(px=13, id="count", text="99"),
                                    auxiliary=dict(px=12, id="", text="回合"))
            await page.evaluate("document.querySelector('aside').remove()")
            assert (await page.evaluate(OBSERVE))["mobile_type"] == {"sampled": 0}
            assert not page.errors

    with game_server(svc.storage.game_dir(pid)) as url:
        asyncio.run(check(url + "/index.html"))


def test_mobile_kit_requires_a_separate_touch_to_restart(services, tmp_path):
    from ruojing.playtesting import PlayScenario, run_scenario

    svc = services(lambda *_: pytest.fail("touch test needs no model"))
    project = svc.storage.create_project("触屏结算", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("needs Chromium")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "index.html", """<!doctype html><meta charset=utf-8>
        <meta name=viewport content="width=device-width,initial-scale=1">
        <link rel=stylesheet href="vendor/ruojing-ui.css">
        <style>#up,#restart{position:fixed;left:60px;top:400px;width:120px;height:60px}</style>
        <body><script type=module>
        import {createGameUI} from './vendor/ruojing-ui.js';
        let phase = 'playing', restarts = 0;
        const ui = createGameUI({controls:'dpad', onControlChange(input) {
          if (input.buttons.up) setTimeout(() => { phase = 'won'; ui.showResult({won:true}); }, 40);
        }, onRestart() { restarts++; phase = 'playing'; }});
        ui.setPhase('playing');
        window.__ruojingInspect = () => ({phase, restarts});
        </script>""")
    route = PlayScenario(name="结算后另按重开", device="mobile", steps=[
        dict(action="touch", selector="#up", label="滑动", duration_ms=220, expect=dict(area="ending", value="won")),
        dict(action="touch", selector="#restart", label="重开", expect=dict(area="restart", path="restarts", value=1))])
    report = asyncio.run(run_scenario(browser, svc.storage.game_dir(pid), tmp_path / "play", route, production=True))
    assert report["ok"], (report["checks"], report["errors"])
    assert all("touch_click" not in step["runtime"] for step in report["steps"])
    assert report["steps"][-1]["observation"]["state"] == {"phase": "playing", "restarts": 1}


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


def test_inline_svg_keeps_its_sibling_layers_and_visible_pixels_in_the_bundle(compiler, tmp_path):
    from ruojing.playtesting import PlayScenario, run_scenario
    from PIL import Image

    svc, project, node, module = compiler
    html = b"""<!doctype html><meta name="viewport" content="width=device-width">
    <body style="margin:0"><svg width="180" height="100" viewBox="0 0 180 100">
      <defs><g id="leaf"><rect width="40" height="50" fill="#00a060"/></g></defs>
      <path d="M0 0h180v100H0Z" fill="#fff"/>
      <use href="#leaf" x="10" y="10"/><use href="#leaf" x="90" y="10"/>
      <circle cx="160" cy="40" r="15" fill="#e07020"/>
    </svg></body>"""
    packed, _ = asyncio.run(bundle_html("index.html", {"index.html": html}, node, module))
    assert packed.count('href="#leaf"') == 2 and packed.count(" />") == 5
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    for name, body in (("original", html), ("bundle", packed.encode())):
        (game / "index.html").write_bytes(body)
        scenario = PlayScenario(name="观察叶片", steps=[dict(action="inspect", label="查看")])
        report = asyncio.run(run_scenario(browser, game, tmp_path / name, scenario))
        assert report["ok"], report["errors"]
        with Image.open(tmp_path / name / report["screenshots"][0]["file"]) as frame:
            view = frame.convert("RGB")
            assert view.getpixel((30, 30)) == view.getpixel((110, 30)) == (0, 160, 96)
            assert view.getpixel((160, 40)) == (224, 112, 32)
            if name == "original":
                reference = view.tobytes()
            else:
                assert view.tobytes() == reference


def test_stylesheet_imports_and_assets_resolve_relative_to_css_without_importmap(compiler):
    _, _, node, module = compiler
    files = {
        'index.html': b'<script type="importmap">{"imports":{"assets/":"./wrong/"}}</script>'
                      b'<link rel="stylesheet" href="ui/style.css">',
        'ui/style.css': b'@import "theme/colors.css"; body { background: url(assets/valley.svg) }',
        'ui/theme/colors.css': b'.bank { background: url("assets/snow%20bank.svg") }',
        'ui/assets/valley.svg': b'<svg xmlns="http://www.w3.org/2000/svg"><path/></svg>',
        'ui/theme/assets/snow bank.svg': b'<svg xmlns="http://www.w3.org/2000/svg"><circle/></svg>',
    }
    content, report = asyncio.run(bundle_html('index.html', files, node, module))
    assert content.count('data:image/svg+xml') == 2
    assert set(report['inputs']) == set(files)


def test_bare_module_still_requires_importmap_even_when_a_local_file_exists(compiler):
    _, _, node, module = compiler
    files = {'index.html': b'<script type="module">import "assets/bank.svg";</script>', 'assets/bank.svg': b'<svg/>'}
    with pytest.raises(ValueError, match='缺少本地 importmap 映射'):
        asyncio.run(bundle_html('index.html', files, node, module))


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


def test_literal_asset_lists_are_packaged_in_order_and_keep_url_objects(compiler):
    _, _, node, module = compiler
    source = (
        b"const icons = ['full','empty','full'].map(n => new URL(`../icons/${n}.svg`, import.meta.url).href);"
        b"const one = ['full'].map(part => new URL(`../icons/${part}.svg`, import.meta.url));"
        b"globalThis.output = [one[0] instanceof URL, one[0].href === icons[0], ...icons];")
    files = {"index.html": b'<script type="module" src="src/main.js"></script>', "src/main.js": source,
             "icons/full.svg": b"<svg><circle/></svg>", "icons/empty.svg": b"<svg/>"}
    content, report = asyncio.run(bundle_html("index.html", files, node, module))
    assert set(report["inputs"]) == set(files) and files["src/main.js"] == source
    code = re.search(r'<script type="module">\n(.*?)\n</script>', content, re.S)[1]
    status, output = asyncio.run(run_process([node, "--input-type=module", "-"],
        input=(code + "\nconsole.log(JSON.stringify(globalThis.output));").encode()))
    expected = ["data:image/svg+xml;base64," + base64.b64encode(files[f"icons/{n}.svg"]).decode()
                for n in ("full", "empty", "full")]
    assert status == 0 and json.loads(output) == [True, True, *expected]


@pytest.mark.parametrize("expression,reason", [
    ("['ok','missing'].map(n => new URL(`./${n}.svg`, import.meta.url).href)", "依赖不存在"),
    ("['ok', name].map(n => new URL(`./${n}.svg`, import.meta.url).href)", "需要固定路径"),
    ("['ok'].map(n => new URL(`./${name}.svg`, import.meta.url).href)", "需要固定路径"),
    ("['ok'].map(n => new URL(`./${n.trim()}.svg`, import.meta.url))", "需要固定路径"),
    ("['ok'].map(n => new URL(`https://example.test/${n}.svg`, import.meta.url))", "本地路径"),
])
def test_asset_list_requires_only_literal_local_files(compiler, expression, reason):
    _, _, node, module = compiler
    files = {"index.html": f'<script type="module">globalThis.images={expression}</script>'.encode(),
             "ok.svg": b"<svg/>"}
    with pytest.raises(ValueError, match=reason):
        asyncio.run(bundle_html("index.html", files, node, module))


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
        page = client.get(origin + "/standalone.html")
        assert page.text == "<p>packed</p>"
        assert "connect-src 'self' blob: data:;" in page.headers["Content-Security-Policy"]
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


def split_model_files():
    payload = struct.pack('<23f', -0.8, -0.8, 0, 0.8, -0.8, 0, 0, 0.8, 0,
                          0, 0, 1, 0, 0.5, 1, 0, 1, 0, 0, 0, 0.5, 0, 0)
    model = {
        'asset': {'version': '2.0'}, 'scene': 0, 'scenes': [{'nodes': [0]}],
        'nodes': [{'mesh': 0, 'name': 'Marker'}], 'extensionsUsed': ['KHR_materials_unlit'],
        'buffers': [{'uri': 'mesh%20data.bin', 'byteLength': len(payload)}],
        'bufferViews': [{'buffer': 0, 'byteOffset': offset, 'byteLength': length}
                        for offset, length in [(0, 36), (36, 24), (60, 8), (68, 24)]],
        'accessors': [dict(bufferView=0, componentType=5126, count=3, type='VEC3', min=[-0.8, -0.8, 0], max=[0.8, 0.8, 0]),
                      dict(bufferView=1, componentType=5126, count=3, type='VEC2'),
                      dict(bufferView=2, componentType=5126, count=2, type='SCALAR', min=[0], max=[1]),
                      dict(bufferView=3, componentType=5126, count=2, type='VEC3')],
        'images': [{'uri': '../textures/red.png'}], 'textures': [{'source': 0}],
        'materials': [{'pbrMetallicRoughness': {'baseColorTexture': {'index': 0}}, 'extensions': {'KHR_materials_unlit': {}}}],
        'meshes': [{'primitives': [{'attributes': {'POSITION': 0, 'TEXCOORD_0': 1}, 'material': 0}]}],
        'animations': [{'name': 'Slide', 'samplers': [{'input': 2, 'output': 3}],
                        'channels': [{'sampler': 0, 'target': {'node': 0, 'path': 'translation'}}]}],
    }
    return {'assets/models/marker.gltf': json.dumps(model).encode(), 'assets/models/mesh data.bin': payload,
            'assets/textures/red.png': base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC')}


def test_model_urls_and_imports_share_one_embedded_copy_and_track_sidecars(compiler):
    _, _, node, module = compiler
    files = {**split_model_files(), 'unused.gltf': b'unused invalid model',
             'index.html': b'<script type="importmap">{"imports":{"model":"./assets/models/test marker.gltf",'
                           b'"/assets/":"./decoy/"}}</script><script type="module" src="src/main.js"></script>',
             'src/main.js': b"import model from 'model'; import {url} from './other.js';"
                            b"const __rjModel0 = 7; globalThis.result = [model === url, __rjModel0, "
                            b"new URL('/assets/models/test%20marker.gltf', import.meta.url).href === url];",
             'src/other.js': b"export const url = new URL('../assets/models/test marker.gltf', import.meta.url).href;"}
    files['assets/models/test marker.gltf'] = files.pop('assets/models/marker.gltf')
    content, report = asyncio.run(bundle_html('index.html', files, node, module))
    assert set(report['inputs']) == set(files) - {'unused.gltf'}
    packed, = re.findall(r'data:model/gltf\+json;base64,([A-Za-z0-9+/=]+)', content)
    model = json.loads(base64.b64decode(packed))
    original = json.loads(files['assets/models/test marker.gltf'])
    for field, mime, filename in [('buffers', 'application/octet-stream', 'assets/models/mesh data.bin'),
                                  ('images', 'image/png', 'assets/textures/red.png')]:
        prefix, data = model[field][0]['uri'].split(',', 1)
        assert prefix == f'data:{mime};base64' and base64.b64decode(data) == files[filename]
        model[field][0]['uri'] = original[field][0]['uri']
    assert model == original
    code = re.search(r'<script type="module">\n(.*?)\n</script>', content, re.S)[1]
    status, output = asyncio.run(run_process([node, '--input-type=module', '-'],
        input=(code + '\nconsole.log(JSON.stringify(globalThis.result))').encode()))
    assert status == 0 and json.loads(output) == [True, 7, True]


@pytest.mark.parametrize('external', [False, True])
def test_glb_preserves_binary_and_unknown_chunks(compiler, external):
    from ruojing.modeling.gltf import read_glb, write_glb
    _, _, node, module = compiler
    sources = split_model_files()
    model = json.loads(sources['assets/models/marker.gltf'])
    del model['buffers'][0]['uri']
    texture = sources['assets/textures/red.png']
    texture_url = 'data:image/png;base64,' + base64.b64encode(texture).decode()
    if not external:
        model['images'][0]['uri'] = texture_url
    binary = sources['assets/models/mesh data.bin']
    extra_chunk = struct.pack('<II4s', 4, 1234, b'test')
    original = bytearray(write_glb(model, binary) + extra_chunk)
    struct.pack_into('<I', original, 8, len(original))
    files = {'index.html': b'<script type="module">globalThis.url = new URL("./assets/models/marker.glb", import.meta.url).href;</script>',
             'assets/models/marker.glb': bytes(original), 'assets/textures/red.png': texture}
    content, report = asyncio.run(bundle_html('index.html', files, node, module))
    packed = base64.b64decode(re.search(r'data:model/gltf-binary;base64,([A-Za-z0-9+/=]+)', content)[1])
    doc, mesh = read_glb(packed)
    assert mesh == binary and packed.endswith(extra_chunk) and struct.unpack_from('<I', packed, 8)[0] == len(packed)
    assert doc['images'][0]['uri'] == texture_url
    assert ('assets/textures/red.png' in report['inputs']) is external
    if not external:
        assert packed == original


def test_incomplete_glb_is_reported_at_build_time(compiler):
    from ruojing.modeling.gltf import write_glb
    _, _, node, module = compiler
    truncated = bytearray(write_glb({'asset': {'version': '2.0'}}, bytes(12))[:-4])
    struct.pack_into('<I', truncated, 8, len(truncated))
    files = {'index.html': b'<script type="module">import url from "./incomplete.glb"; globalThis.url=url;</script>',
             'incomplete.glb': bytes(truncated)}
    with pytest.raises(ValueError, match='incomplete.glb.*完整的 GLB'):
        asyncio.run(bundle_html('index.html', files, node, module))


@pytest.mark.parametrize('uri, message', [('missing.bin', '缺少本地资源'), ('https://example.invalid/mesh.bin', '相对资源路径'),
    ('../../../mesh.bin', '相对资源路径'), ('//example.invalid/x', '相对资源路径'), ('mesh.bin?v=1', '相对资源路径'),
    ('%2fmesh.bin', '相对资源路径'), ('%GG', '路径编码无效')])
def test_model_rejects_unavailable_sidecar_with_context(compiler, uri, message):
    _, _, node, module = compiler
    files = {'index.html': b'<script type="module">import model from "./models/marker.gltf"; globalThis.result=model;</script>',
             'models/marker.gltf': json.dumps({'buffers': [{'uri': uri}]}).encode()}
    with pytest.raises(ValueError) as failure:
        asyncio.run(bundle_html('index.html', files, node, module))
    assert 'models/marker.gltf' in str(failure.value) and message in str(failure.value) and uri in str(failure.value)


def test_repeated_model_dependencies_respect_output_budget(compiler, monkeypatch):
    from ruojing.engines import web_bundle
    _, _, node, module = compiler
    monkeypatch.setattr(web_bundle, 'MAX_BUNDLE_BYTES', 2048)
    files = {'index.html': b'<script type="module">import url from "./model.gltf"; globalThis.url=url;</script>',
             'model.gltf': json.dumps({'buffers': [{'uri': 'mesh.bin'}] * 12}).encode(), 'mesh.bin': bytes(256)}
    with pytest.raises(ValueError, match='model.gltf.*体积上限'):
        asyncio.run(bundle_html('index.html', files, node, module))


def test_changed_texture_keeps_previous_standalone_artifact(compiler, monkeypatch):
    from ruojing.tools import web_bundle
    svc, project, _, _ = compiler
    pid = project['id']
    for name, data in split_model_files().items():
        svc.storage.write_game_bytes(pid, name, data)
    svc.storage.write_game_file(pid, 'index.html', '<script type="module">globalThis.model = new URL("./assets/models/marker.gltf", import.meta.url).href;</script>')
    svc.storage.write_game_file(pid, 'standalone.html', 'previous artifact')

    async def change_texture(*args):
        result = await bundle_html(*args)
        svc.storage.write_game_bytes(pid, 'assets/textures/red.png', b'replaced during build')
        return result

    monkeypatch.setattr(web_bundle, 'bundle_html', change_texture)
    ok, result = asyncio.run(registry.call(ToolContext(svc, pid), 'bundle_web_game', {}, ['bundle_web_game']))
    assert not ok and '打包期间 assets/textures/red.png 已变化' in result.text
    assert svc.storage.read_game_file(pid, 'standalone.html') == 'previous artifact'


@pytest.mark.parametrize('model_format', ['gltf', 'glb'])
def test_textured_animated_model_runs_from_one_html_in_browser(compiler, tmp_path, model_format):
    from ruojing.modeling.gltf import write_glb
    from ruojing.playtesting import PlayScenario, perform, probe_page, run_scenario
    svc, project, node, module = compiler
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip('needs an installed Chromium/Edge/Chrome')
    files = split_model_files()
    if model_format == 'glb':
        model = json.loads(files.pop('assets/models/marker.gltf'))
        del model['buffers'][0]['uri']
        files['assets/models/marker.glb'] = write_glb(model, files.pop('assets/models/mesh data.bin'))
    vendor = Path(__file__).resolve().parents[1] / 'ruojing/engines/vendor/three'
    for name in ['three.module.js', 'three.core.js', 'addons/loaders/GLTFLoader.js', 'addons/utils/BufferGeometryUtils.js', 'LICENSE']:
        files['vendor/' + name] = (vendor / name).read_bytes()
    files['vendor/ruojing-models.js'] = (vendor.parent / 'ruojing-models.js').read_bytes()
    files['index.html'] = b'''<!doctype html><html><head><meta name="viewport" content="width=device-width, initial-scale=1"><link rel="icon" href="data:,">
        <script type="importmap">{"imports":{"three":"./vendor/three.module.js","three/addons/":"./vendor/addons/"}}</script>
        </head><body><button>Advance</button><canvas></canvas><script type="module" src="main.js"></script></body></html>'''
    fixture = Path(__file__).with_name('fixtures') / 'web_bundle_model.js'
    files['main.js'] = fixture.read_bytes()
    files['model-url.js'] = (f"export const modelUrl = new URL('./assets/models/marker.{model_format}', import.meta.url).href;"
                             f"export const observe = {json.dumps(model_format == 'glb')};").encode()
    html, inputs = asyncio.run(bundle_html('index.html', files, node, module))
    assert set(inputs['inputs']) == set(files)
    isolated = tmp_path / 'isolated'
    isolated.mkdir()
    artifact = isolated / 'offline model.html'
    artifact.write_text(html, encoding='utf-8')
    expected = dict(vertices=3, textureWidth=1, redPixel=True, position=0.25, fileRequests=0)
    mobile = model_format == 'glb'
    scenario = PlayScenario(name='Offline model', standalone=True, entry=artifact.name, device='mobile' if mobile else 'desktop', steps=[
        dict(action='touch' if mobile else 'click', selector='button', label='Advance', duration_ms=0),
        *(dict(action='inspect', label=key, duration_ms=0, expect=dict(path=key, value=value, area='feedback'))
          for key, value in expected.items())])
    report = asyncio.run(run_scenario(browser, isolated, tmp_path / 'evidence', scenario))
    assert report['ok'] and not report['blocked_requests'], (report['errors'], report['checks'], report['blocked_requests'])
    if model_format == 'glb':
        packed = base64.b64decode(re.search(r'data:model/gltf-binary;base64,([A-Za-z0-9+/=]+)', html)[1])
        assert packed != files['assets/models/marker.glb']
        assert report['model_observations'][-1]['models'] == [dict(target='assets/models/marker.glb',
            sha256=hashlib.sha256(packed).hexdigest(), attached=True, rendered=True)]

    async def inspect_artifact(url, protocol):
        async with probe_page(browser, url, local_only=True) as cdp:
            for _ in range(100):
                if cdp.errors or await cdp.evaluate('window.__ruojingReady === true'):
                    break
                await asyncio.sleep(0.1)
            else:
                pytest.fail('isolated artifact did not finish loading')
            assert not cdp.errors, cdp.errors
            assert await cdp.evaluate('location.protocol') == protocol
            assert await perform(cdp, scenario.steps[0].model_copy(update={'action': 'click'})) is None
            assert await cdp.evaluate('window.__ruojingInspect()') == expected
            assert not cdp.errors and not cdp.blocked

    asyncio.run(inspect_artifact(artifact.as_uri(), 'file:'))
    if model_format == 'glb':
        preview = svc.preview.grant_files('offline-model', {artifact.name: html.encode()}, artifact.name, 'http://localhost')
        asyncio.run(inspect_artifact(preview, 'http:'))
