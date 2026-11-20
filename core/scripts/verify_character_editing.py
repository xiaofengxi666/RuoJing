"""Real Blender verification with isolated calibration geometry; no image/3D service calls."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process
from ruojing.modeling.glb_measurement import Geometry
from ruojing.modeling.glb_proportions import adjust_static_glb
from ruojing.modeling.glb_repair import repair_glb
from ruojing.modeling.gltf import read_glb, write_glb
from ruojing.services import Services


FIXTURE = '''import bpy, sys
bpy.ops.wm.read_factory_settings(use_empty=True)
material = bpy.data.materials.new('Calibration blue')
material.diffuse_color = (.12, .35, .65, 1)
for name, location, size in [('Body', (0,0,.7), (.6,.3,1.4)), ('Head', (0,0,1.6), (.4,.4,.4))]:
    bpy.ops.mesh.primitive_cube_add(size=1, location=location)
    mesh = bpy.context.object
    mesh.name = name
    mesh.dimensions = size
    mesh.data.materials.append(material)
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True)
bpy.context.scene.unit_settings.system = 'METRIC'
bpy.context.scene.unit_settings.scale_length = 1
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-2], compress=False)
bpy.ops.export_scene.gltf(filepath=sys.argv[-1], export_format='GLB', export_cameras=False, export_lights=False)
'''

RIG = '''import bpy, sys
bpy.ops.wm.open_mainfile(filepath=sys.argv[-3], load_ui=False, use_scripts=False)
bpy.ops.object.armature_add(enter_editmode=True)
arm = bpy.context.object
arm.name = 'CalibrationRig'
root = arm.data.edit_bones[0]
root.name = 'root'
root.head = (0,0,0)
root.tail = (0,0,.8)
head = arm.data.edit_bones.new('head')
head.head = (0,0,1.4)
head.tail = (0,0,1.8)
head.parent = root
bpy.ops.object.mode_set(mode='OBJECT')
for name, bone in [('Body','root'), ('Head','head')]:
    mesh = bpy.data.objects[name]
    group = mesh.vertex_groups.new(name=bone)
    group.add(list(range(len(mesh.data.vertices))), 1, 'REPLACE')
    modifier = mesh.modifiers.new('Armature', 'ARMATURE')
    modifier.object = arm
for clip in ['idle','walk']:
    if arm.animation_data:
        arm.animation_data.action = None
    pose = arm.pose.bones['head']
    pose.rotation_mode = 'XYZ'
    for frame, angle in [(0,0), (12,.02 if clip=='idle' else .08), (24,0)]:
        pose.rotation_euler = (0,0,angle)
        pose.keyframe_insert(data_path='rotation_euler', frame=frame)
    action = arm.animation_data.action
    action.name = clip
    track = arm.animation_data.nla_tracks.new()
    track.name = clip
    track.strips.new(clip, 0, action)
    arm.animation_data.action = None
bpy.context.scene.frame_set(0)
bpy.context.scene.frame_end = 24
bpy.ops.wm.save_as_mainfile(filepath=sys.argv[-2], compress=False)
bpy.ops.export_scene.gltf(filepath=sys.argv[-1], export_format='GLB', export_animation_mode='NLA_TRACKS', export_cameras=False, export_lights=False)
'''


async def verify(output, blender):
    output.mkdir(parents=True, exist_ok=True)
    svc = Services.create(output / "state")
    svc.settings.update({"engines": {"blender_path": str(blender)}})
    async def fixture(name, script, *paths):
        source = output / (name + ".py")
        source.write_text(script, "utf-8")
        code, log = await run_process([str(blender), "--background", "--factory-startup", "--disable-autoexec", "--python-exit-code", "1",
                                      "--python", str(source), "--", *map(str, paths)], timeout=120)
        (output / (name + ".log")).write_text(log, "utf-8")
        if code:
            raise RuntimeError(log[-4000:])
    original = output / "calibration.blend"
    await fixture("make_calibration", FIXTURE, original, output / "calibration.glb")
    before = hashlib.sha256(original.read_bytes()).hexdigest()
    adjusted = await svc.blender.call("character_adjust", path=str(original), out_blend=str(output / "adjusted.blend"),
        out_glb=str(output / "adjusted.glb"), part_names=["Head"], scale=.8, offset=[.03, .02, 0], height_m=1.85)
    assert adjusted["validation"]["status"] == "passed", adjusted["validation"]
    assert hashlib.sha256(original.read_bytes()).hexdigest() == before
    calibration = output / "calibration.glb"
    geometry = Geometry(calibration.read_bytes())
    head = next(index for index in geometry.active_nodes() if geometry.doc['nodes'][index].get('name') == 'Head')
    web_model = output / "adjusted-web.glb"
    portable = adjust_static_glb(calibration, web_model, part_names=[f"node:{head}"], scale=.8, offset=[.03, .02, 0], height_m=1.85)
    measured = portable["validation"]["model"]
    inspected = await svc.blender.call("delivery_inspect", path=str(web_model))
    bounds = ("min_m", "max_m", "dimensions_m")
    difference = max(abs(value - other) for key in bounds for value, other in zip(measured[key], inspected[key], strict=True))
    assert difference <= .01 and measured["triangles"] == inspected["triangles"]
    assert measured["materials"] == len(inspected["materials"])
    parity = dict(model_sha256=hashlib.sha256(web_model.read_bytes()).hexdigest(), max_error_m=difference,
                  python={key: measured[key] for key in bounds}, blender={key: inspected[key] for key in bounds},
                  triangles=measured["triangles"], materials=measured["materials"], blender_version=inspected["blender_version"])
    await fixture("make_rig", RIG, output / "adjusted.blend", output / "rigged.blend", output / "rigged.glb")
    rigged = await svc.blender.call("character_validate", working_file=str(output / "rigged.blend"), model=str(output / "rigged.glb"),
                                   stage="animation", height_m=1.85)
    assert rigged["status"] == "passed", rigged
    assert {sample["clip"] for sample in rigged["motion_samples"]} == {"idle", "walk"}
    for sample in rigged["motion_samples"]:
        assert len(sample["frames"]) == 5
        for frame in sample["frames"]:
            assert abs(frame["min"][1]) < .001, "motion samples must use glTF +Y-up coordinates"
            assert 1.8 < frame["max"][1] < 2.0
            assert frame["max"][0] - frame["min"][0] < .8, "bone display shapes must not affect model bounds"
    # 导入修复：把 Blender 导出的真实绑骨 GLB 改成厘米、Z 向上、抬高、动作名不标准，修复后再交给 Blender 导入并逐帧采样
    doc, binary = read_glb((output / "rigged.glb").read_bytes())
    names = {animation["name"]: label for animation, label in zip(doc["animations"], ("Take 001", "Walking"))}
    for animation in doc["animations"]:
        animation["name"] = names[animation["name"]]
    doc["nodes"].append(dict(name="EngineExportRoot", children=list(doc["scenes"][0]["nodes"]), scale=[100]*3,
                             rotation=[2**-.5, 0, 0, 2**-.5], translation=[0, 0, 37]))
    doc["scenes"][0]["nodes"] = [len(doc["nodes"]) - 1]
    broken, fixed = output / "engine-export.glb", output / "engine-export-repaired.glb"
    broken.write_bytes(write_glb(doc, binary))
    broken_hash = hashlib.sha256(broken.read_bytes()).hexdigest()
    clips = {standard: index for index, animation in enumerate(doc["animations"]) for standard, label in names.items() if animation["name"] == label}
    outcome = repair_glb(broken, fixed, height_m=1.85, stage="animation", clips={"idle": clips["idle"]}, expected_sha256=broken_hash)
    assert outcome["validation"]["status"] == "passed", outcome["validation"]
    assert [item["id"] for item in outcome["applied"]] == ["clip_names", "clip_names", "units", "up_axis", "ground"]
    assert hashlib.sha256(broken.read_bytes()).hexdigest() == broken_hash
    reloaded = await svc.blender.call("character_validate", working_file=str(output / "rigged.blend"), model=str(fixed), stage="animation", height_m=1.85)
    assert reloaded["status"] == "passed", reloaded
    static_error = max(abs(value - other) for key in bounds for value, other in zip(outcome["validation"]["model"][key], reloaded["model"][key], strict=True))
    motion_error = max(abs(value - other) for before_clip, after_clip in zip(rigged["motion_samples"], reloaded["motion_samples"], strict=True)
                       for first, second in zip(before_clip["frames"], after_clip["frames"], strict=True)
                       for key in ("min", "max") for value, other in zip(first[key], second[key], strict=True))
    assert [sample["clip"] for sample in reloaded["motion_samples"]] == [sample["clip"] for sample in rigged["motion_samples"]]
    assert static_error <= .001 and motion_error <= .001, (static_error, motion_error)
    repair = dict(applied=outcome["applied"], source_sha256=broken_hash, repaired_sha256=hashlib.sha256(fixed.read_bytes()).hexdigest(),
                  python_vs_blender_static_max_error_m=static_error, original_vs_repaired_motion_frames_max_error_m=motion_error,
                  python=outcome["validation"]["model"], blender=reloaded["model"], motion_samples=reloaded["motion_samples"])
    report = dict(scope="Real Blender execution on explicitly synthetic calibration geometry; no character generation quality assessed",
                  paid_provider_calls=0, source_preserved=True, static_glb_parity=parity, proportions=adjusted["validation"], rigging=rigged, import_repair=repair)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(dict(status="passed", source_preserved=True, static_bounds_max_error_m=difference, measured_height=rigged["model"]["dimensions_m"][1],
                         repair_static_max_error_m=static_error, repair_motion_max_error_m=motion_error,
                         sampled_clips=[s["clip"] for s in rigged["motion_samples"]], report=str(output / "report.json")), ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blender", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(verify(args.output.resolve(), args.blender.resolve()))
