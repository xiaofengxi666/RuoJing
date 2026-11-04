"""Real Blender verification with isolated calibration geometry; no image/3D service calls."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ruojing.engines.base import run_process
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
    report = dict(scope="Real Blender execution on explicitly synthetic calibration geometry; no character generation quality assessed",
                  paid_provider_calls=0, source_preserved=True, proportions=adjusted["validation"], rigging=rigged)
    (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps(dict(status="passed", source_preserved=True, measured_height=rigged["model"]["dimensions_m"][1],
                         sampled_clips=[s["clip"] for s in rigged["motion_samples"]], report=str(output / "report.json")), ensure_ascii=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--blender", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(verify(args.output.resolve(), args.blender.resolve()))
