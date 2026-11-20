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
