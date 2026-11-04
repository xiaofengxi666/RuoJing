"""Real isolated GLB measurement and Web model-use verification, without model/API calls.

Run from core/: python scripts/verify_model_delivery.py --output ../.validation/model-delivery
The generated geometry and game are test fixtures, never customer acceptance evidence.
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import tools  # noqa: E402,F401
from ruojing import asset_delivery  # noqa: E402
from ruojing.engines.base import run_process  # noqa: E402
from ruojing.runtime.tools import ToolContext, registry  # noqa: E402
from ruojing.services import Services  # noqa: E402
from verify_creation_pipeline import HTML, STYLE, JS, NoModel  # noqa: E402


FIXTURE = '''import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
material=bpy.data.materials.new('wood')
material.diffuse_color=(0.35,0.15,0.05,1)
material.use_nodes=True
bsdf=next(n for n in material.node_tree.nodes if n.type=='BSDF_PRINCIPLED')
bsdf.inputs['Base Color'].default_value=(0.35,0.15,0.05,1)
bsdf.inputs['Roughness'].default_value=0.8
bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,0.5))
body=bpy.context.object
body.name='Body'
body.dimensions=(2,3,1)
body.data.materials.append(material)
bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
body.keyframe_insert(data_path='location',frame=0)
body.location.z=0.75
body.keyframe_insert(data_path='location',frame=24)
body.animation_data.action.name='Open'
bpy.context.scene.frame_set(0)
bpy.ops.mesh.primitive_cube_add(size=1,location=(0,0,0.5))
collider=bpy.context.object
collider.name='Collider'
collider.dimensions=(1.9,2.9,0.9)
collider.data.materials.append(material)
bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
front=bpy.data.objects.new('Front',None)
bpy.context.scene.collection.objects.link(front)
front.location=(0,-2,0)
bpy.context.scene.frame_start=0
bpy.context.scene.frame_end=24
bpy.ops.export_scene.gltf(filepath=sys.argv[-1],export_format='GLB',export_yup=True,
    export_animation_mode='ACTIONS',export_cameras=False,export_lights=False)
'''

MODEL_JS = JS.replace("import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';",
                     "import { loadModel } from '../vendor/ruojing-models.js';").replace(
    "new GLTFLoader().load('./assets/models/chest.glb', gltf=>{",
    "loadModel('./assets/models/chest.glb', scene).then(gltf=>{").replace(
    "},undefined,error=>{window.__ruojingReady=true;console.error(error);});",
    "}).catch(error=>{window.__ruojingReady=true;console.error(error);});")


async def verify(output, blender=None):
    output.mkdir(parents=True, exist_ok=True)
    svc = Services.create(output / "state", model=NoModel())
    result = dict(scope="真实 Blender/浏览器处理隔离测试模型；不代表生产模型外观、碰撞行为或动画表现通过", steps=[])
    try:
        if blender:
            svc.settings.update({"engines": {"blender_path": str(Path(blender).resolve())}})
        exe = svc.blender.executable()
        if not exe:
            raise RuntimeError("Blender is required")
        pid = svc.storage.create_project("模型交付隔离验证", "web", "3d")["id"]
        svc.ensure_scaffold(pid)
        result.update(project_id=pid, blender=exe)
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

        source = svc.storage.new_asset_path(pid, "model", ".glb", "delivery-fixture")
        script = output / "make_fixture.py"
        script.write_text(FIXTURE, "utf-8")
        code, log = await run_process([exe, "--background", "--factory-startup", "--disable-autoexec",
            "--python-exit-code", "1", "--python", str(script), "--", str(source)], timeout=180)
        (output / "fixture.log").write_text(log, "utf-8")
        if code or not source.is_file():
            raise RuntimeError("Blender test fixture export failed: " + log[-2000:])
        asset = svc.storage.add_asset(pid, "model", source, name="隔离验证模型", source="integration-test")
        await call("import_asset", asset_id=asset["id"], target="assets/models/chest.glb")
        for path, text in (("index.html", HTML), ("style.css", STYLE), ("src/main.js", MODEL_JS)):
            svc.storage.write_game_file(pid, path, text)
        spec = dict(target="assets/models/chest.glb", dimensions_m=[2, 1, 3], tolerance_m=0.005,
                    ground_origin=True, required_materials=["wood"], max_materials=1, max_triangles=24,
                    collision_nodes=["Collider"], animations=["Open"], forward_axis="+Z", forward_marker="Front")
        svc.storage.write_game_file(pid, asset_delivery.MANIFEST, json.dumps(dict(schema=1, models=[spec])))
        result["static"] = await call("check_model_delivery")
        static = result["static"]["models"][0]["checks"]
        if any(check["status"] != "passed" for name, check in static.items() if name != "runtime"):
            raise RuntimeError("Real measurements failed: " + json.dumps(static, ensure_ascii=False))
        ctx.role = "qa"
        await call("engine_validate")
        await call("engine_run")
        scenario = dict(name="隔离模型实际绘制与点击", steps=[
            dict(action="inspect", label="真实模型已加载", expect=dict(area="start", path="loaded", value=True)),
            dict(action="click", selector="#turn", label="旋转模型", capture=True, expect=dict(area="controls", path="turns", value=1))])
        ctx.role = "playtester"
        result["playtest"] = await call("play_game", **scenario)
        if not result["playtest"]["ok"] or result["playtest"]["model_delivery"]["status"] != "passed":
            raise RuntimeError("Real model use did not pass")
        ctx.role = "qa"
        await call("report_qa", passed=True, summary="仅隔离工程的尺寸、导入剪辑、场景引用及点击检查通过")
        # A real model that loads but is removed before drawing must not pass.
        detached = MODEL_JS.replace("window.__ruojingReady=true;", "scene.remove(model); window.__ruojingReady=true;", 1)
        svc.storage.write_game_file(pid, "src/main.js", detached)
        if asset_delivery.snapshot(svc.storage, pid)["status"] == "passed":
            raise RuntimeError("Source edit failed to invalidate evidence")
        await call("check_model_delivery")
        ctx.role = "playtester"
        result["detached_playtest"] = await call("play_game", **scenario)
        if result["detached_playtest"]["ok"] or result["detached_playtest"]["model_delivery"]["status"] != "failed":
            raise RuntimeError("Loaded but detached model was incorrectly accepted")
        # Restore normal gameplay and remeasure; the last result is a fresh pass.
        svc.storage.write_game_file(pid, "src/main.js", MODEL_JS)
        await call("check_model_delivery")
        result["recovered_playtest"] = await call("play_game", **scenario)
        if not result["recovered_playtest"]["ok"]:
            raise RuntimeError("Restored model did not recover")
        # Wrong dimensions produce a path-specific failure from real vertices.
        svc.storage.write_game_file(pid, asset_delivery.MANIFEST,
            json.dumps(dict(schema=1, models=[{**spec, "dimensions_m": [1, 1, 3]}])))
        result["wrong_dimensions"] = await call("check_model_delivery")
        if result["wrong_dimensions"]["models"][0]["checks"]["dimensions"]["status"] != "failed":
            raise RuntimeError("Wrong dimensions were not detected")
        svc.storage.write_game_file(pid, asset_delivery.MANIFEST, json.dumps(dict(schema=1, models=[spec])))
        result["final"] = await call("check_model_delivery")
        result["ok"] = result["final"]["status"] == "passed"
    except Exception as error:
        import traceback
        result.update(ok=False, error=str(error), traceback=traceback.format_exc())
    finally:
        svc.preview.close()
        (output / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(dict(ok=result["ok"], report=str(output / "result.json"), error=result.get("error")), ensure_ascii=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blender")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(verify(args.output.resolve(), args.blender)))
