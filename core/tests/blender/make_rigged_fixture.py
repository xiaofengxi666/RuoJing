"""测试夹具：在 Blender 里造一个最小的带蒙皮角色，每个动作导出一份 glb（模拟服务商按动作分文件返回）。
用法：blender --background --factory-startup --python make_rigged_fixture.py -- <out_dir> <clip> [<clip> ...]"""
import sys
from pathlib import Path

import bpy

out_dir, clips = Path(sys.argv[sys.argv.index("--") + 1]), sys.argv[sys.argv.index("--") + 2:]
out_dir.mkdir(parents=True, exist_ok=True)


def build():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.object.armature_add(location=(0, 0, 0))
    arm = bpy.context.object
    arm.name = "Armature"
    bpy.ops.object.mode_set(mode="EDIT")
    root = arm.data.edit_bones[0]
    root.name, root.head, root.tail = "hips", (0, 0, 0.5), (0, 0, 1.0)
    spine = arm.data.edit_bones.new("spine")
    spine.head, spine.tail, spine.parent = (0, 0, 1.0), (0, 0, 1.6), root
    bpy.ops.object.mode_set(mode="OBJECT")
    bpy.ops.mesh.primitive_cylinder_add(radius=0.25, depth=1.6, location=(0, 0, 0.8))
    body = bpy.context.object
    body.name = "Body"
    body.parent = arm
    modifier = body.modifiers.new("Armature", "ARMATURE")
    modifier.object = arm
    for bone in ("hips", "spine"):
        group = body.vertex_groups.new(name=bone)
        group.add([v.index for v in body.data.vertices if (v.co.z > 0) == (bone == "spine")], 1.0, "REPLACE")
    return arm


for index, clip in enumerate(clips):
    arm = build()
    bpy.context.scene.frame_start, bpy.context.scene.frame_end = 1, 10 + index * 5
    action = bpy.data.actions.new(clip)
    arm.animation_data_create().action = action
    bone = arm.pose.bones["spine"]
    for frame, angle in ((1, 0.0), (5 + index * 2, 0.4 + index * 0.1), (10 + index * 5, 0.0)):
        bone.rotation_mode = "XYZ"
        bone.rotation_euler = (angle, 0, 0)
        bone.keyframe_insert("rotation_euler", frame=frame)
    if clip == "run":
        # 根运动：髋骨沿正面（-Y）前进 1 米。竖直骨骼的局部 Z 轴对应世界 -Y
        hips = arm.pose.bones["hips"]
        for frame, distance in ((1, 0.0), (10 + index * 5, 1.0)):
            hips.location = (0, 0, distance)
            hips.keyframe_insert("location", frame=frame)
    bpy.ops.export_scene.gltf(filepath=str((out_dir / f"{clip}.glb").resolve()), export_format="GLB",
                              export_animation_mode="ACTIVE_ACTIONS")
print("FIXTURE_OK")
