"""Real, isolated Blender -> GLB -> Web verification. No model/API calls.

Run from core/: python scripts/verify_creation_pipeline.py --output ../.validation/creation-pipeline
The output is a disposable integration project, not a customer acceptance report.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import tools  # noqa: E402,F401
from ruojing.asset_lineage import snapshot  # noqa: E402
from ruojing.modeling.gltf import read_glb, write_glb  # noqa: E402
from ruojing.runtime.tools import ToolContext, registry  # noqa: E402
from ruojing.services import Services  # noqa: E402


class NoModel:
    async def chat(self, *args, **kwargs):
        raise RuntimeError("This integration verification does not call a model.")


MODEL = dict(title="管线验证宝箱", description="仅用于隔离集成验证的木质宝箱", materials=[dict(id="wood", color=[0.38, 0.18, 0.08]),
    dict(id="gold", color=[0.95, 0.65, 0.16], metallic=0.65, roughness=0.3)], parts=[
    dict(id="body", shape="box", size=[1.8, 1.1, 1], position=[0, 0, 0.5], material="wood"),
    dict(id="lid", shape="box", size=[1.9, 1.2, 0.18], position=[0, 0, 1.09], material="wood"),
    dict(id="lock", shape="box", size=[0.24, 0.08, 0.36], position=[0, -0.59, 0.91], material="gold")])

HTML = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>创作管线集成验证</title>
<link rel="stylesheet" href="style.css">
<script type="importmap">{"imports":{"three":"./vendor/three/three.module.js","three/addons/":"./vendor/three/addons/"}}</script>
<header><small>若境 · 集成验证工程</small><h1>从 Blender 到可交互场景</h1><p>本机建模 → GLB → Web</p></header>
<button id="turn">旋转宝箱</button><script type="module" src="src/main.js"></script></html>'''
STYLE = '''body{margin:0;background:#111925;color:#eef4ff;font-family:system-ui,sans-serif;overflow:hidden}
canvas{display:block}header{position:absolute;top:32px;left:36px;pointer-events:none}
small{color:#87a4c9;letter-spacing:2px}h1{font-size:28px}p{color:#aabbd4}
button{position:absolute;left:36px;bottom:32px;border:1px solid #8fb7e8;border-radius:12px;
padding:14px 24px;background:#244a79;color:white;font-size:16px;cursor:pointer}'''
JS = '''import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
window.__ruojingReady = false;
const scene = new THREE.Scene(); scene.background = new THREE.Color('#111925');
const camera = new THREE.PerspectiveCamera(40, innerWidth/innerHeight, 0.1, 100);
camera.position.set(3, 2.5, 4.5); camera.lookAt(0, 0.7, 0);
const renderer = new THREE.WebGLRenderer({antialias:true});
renderer.setPixelRatio(Math.min(devicePixelRatio,2)); renderer.setSize(innerWidth,innerHeight);
document.body.appendChild(renderer.domElement);
scene.add(new THREE.HemisphereLight(0xdbeaff,0x57483c,2.4));
const light=new THREE.DirectionalLight(0xffe4c4,3.5); light.position.set(3,5,3); scene.add(light);
const floor=new THREE.Mesh(new THREE.PlaneGeometry(16,16),new THREE.MeshStandardMaterial({color:0x1e2b3c,roughness:1}));
floor.rotation.x=-Math.PI/2; floor.position.y=-0.01; scene.add(floor);
let model, meshCount=0, turns=0;
window.__ruojingInspect=()=>({loaded:!!model,meshCount,turns,attached:!!model&&model.parent===scene});
new GLTFLoader().load('./assets/models/chest.glb', gltf=>{
  model=gltf.scene; model.traverse(node=>{if(node.isMesh)meshCount++;}); scene.add(model);
  window.__ruojingReady=true;
},undefined,error=>{window.__ruojingReady=true;console.error(error);});
document.querySelector('#turn').addEventListener('click',()=>{if(model){model.rotation.y+=Math.PI/4;turns++;}});
addEventListener('resize',()=>{camera.aspect=innerWidth/innerHeight;camera.updateProjectionMatrix();renderer.setSize(innerWidth,innerHeight);});
renderer.setAnimationLoop(()=>renderer.render(scene,camera));'''


async def verify(output):
    output.mkdir(parents=True, exist_ok=True)
    svc = Services.create(output / "state", model=NoModel())
    result = dict(scope="真实本机集成验证：模型导出、加载、鼠标交互与证据失效；不代表视觉质量或完整玩法验收", steps=[])
    try:
        if not svc.blender.executable():
            raise RuntimeError("Blender is required")
        pid = svc.storage.create_project("创作管线集成验证", "web", "3d")["id"]
        svc.ensure_scaffold(pid)
        result.update(project_id=pid, project_dir=str(svc.storage.game_dir(pid)), blender=svc.blender.executable(),
                      browser=svc.engine_for(svc.storage.get_project(pid)).browser())
        ctx = ToolContext(svc, pid, role="modeler")

        async def call(tool_name, **arguments):
            ok, value = await registry.call(ctx, tool_name, arguments, [tool_name])
            result["steps"].append(dict(tool=tool_name, ok=ok, error_code=value.error_code))
            if not ok:
                raise RuntimeError(value.text)
            try:
                return json.loads(value.text)
            except json.JSONDecodeError:
                return value.text

        model = await call("build_parametric_model", spec=MODEL)
        imported = await call("import_asset", asset_id=model["asset_id"], target="assets/models/chest.glb")
        for path, text in (("index.html", HTML), ("style.css", STYLE), ("src/main.js", JS)):
            svc.storage.write_game_file(pid, path, text)
        ctx.role = "qa"
        await call("engine_validate")
        await call("engine_run")
        ctx.role = "playtester"
        evidence = await call("play_game", name="真实 GLB 加载与旋转", steps=[
            dict(action="inspect", label="模型加载完成", expect=dict(area="start", path="loaded", value=True)),
            dict(action="inspect", label="GLB 包含实际网格", expect=dict(area="start", path="meshCount", operator="greater_than", value=0)),
            dict(action="click", selector="#turn", label="点击旋转模型", capture=True,
                 expect=dict(area="controls", path="turns", value=1)),
            dict(action="inspect", label="模型已接入场景", expect=dict(area="layout", path="attached", value=True))])
        result["playtest"] = evidence
        if not evidence["ok"]:
            raise RuntimeError("真实浏览器检查未通过：" + json.dumps(evidence.get("errors"), ensure_ascii=False))
        ctx.role = "qa"
        await call("report_qa", passed=True, summary="隔离集成工程的加载、运行和按钮交互检查通过")
        source = svc.storage.asset_path(pid, svc.storage.get_asset(pid, model["asset_id"]))
        original = source.read_bytes()
        revision = svc.storage.game_revision(pid)
        document, binary = read_glb(original)
        document.setdefault("extras", {})["integration_revision"] = "modified-source"
        try:
            source.write_bytes(write_glb(document, binary))
            ok, rejection = await registry.call(ctx, "engine_run", {}, ["engine_run"])
            result["source_change"] = dict(revision_changed=svc.storage.game_revision(pid) != revision,
                run_rejected=not ok, error_code=rejection.error_code)
            if ok or rejection.error_code != "ASSET_IMPORT_STALE" or not result["source_change"]["revision_changed"]:
                raise RuntimeError("源模型修改未使旧依赖失效")
        finally:
            source.write_bytes(original)
        result.update(ok=True, imported=imported, model=model, imports=snapshot(svc.storage, pid))
    except Exception as error:
        result.update(ok=False, error=str(error))
    finally:
        svc.preview.close()
        (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(dict(ok=result["ok"], report=str(output / "result.json"), error=result.get("error")), ensure_ascii=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    raise SystemExit(asyncio.run(verify(parser.parse_args().output.resolve())))
