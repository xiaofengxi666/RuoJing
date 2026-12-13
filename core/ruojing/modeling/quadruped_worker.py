"""Bind a standing quadruped to an in-place walk. Executed in Blender."""
import math

import bpy
from mathutils import Quaternion, Vector


def feet_from_mesh(meshes, forward, right):
    points = {mesh: [mesh.matrix_world @ v.co for v in mesh.data.vertices] for mesh in meshes}
    all_points = [v for vertices in points.values() for v in vertices]
    if not all_points:
        raise ValueError("模型没有网格顶点")
    floor = min(v.z for v in all_points)
    height = max(v.z for v in all_points) - floor
    cutoff = floor + .1 * height
    low = [v for v in all_points if v.z <= cutoff]
    spans = [(min(v.dot(axis) for v in low), max(v.dot(axis) for v in low)) for axis in (forward, right)]
    if min(height, *(b - a for a, b in spans)) < .0001:
        raise ValueError("无法识别四个分开的落脚点")
    centers = [(a + b) / 2 for a, b in spans]

    def quadrant(v):
        return ("fore" if v.dot(forward) > centers[0] else "hind") + (".R" if v.dot(right) > centers[1] else ".L")

    clusters = {}
    for v in low:
        if any(abs(v.dot(axis) - center) < .07 * (hi - lo)
               for axis, center, (lo, hi) in zip((forward, right), centers, spans)):
            raise ValueError("足部间距不足，需站立且四足分开的模型")
        clusters.setdefault(quadrant(v), []).append(v)
    if len(clusters) != 4:
        raise ValueError("无法识别四个分开的落脚点")
    for mesh, vertices in points.items():
        for edge in mesh.data.edges:
            a, b = (vertices[i] for i in edge.vertices)
            if max(a.z, b.z) <= cutoff and quadrant(a) != quadrant(b):
                raise ValueError("足间存在相连的底面，请移除底座或地面")
    feet = {key: sum(vs, Vector()) / len(vs) for key, vs in clusters.items()}
    for foot in feet.values():
        foot.z = floor
    return points, feet, height


def verify_deformation(path, helpers, names, height):
    meshes = helpers["load"](path)
    scene = bpy.context.scene
    arm = next(o for o in scene.objects if o.type == "ARMATURE")
    if not arm.animation_data or not arm.animation_data.action:
        raise ValueError("导出的骨架缺少活动步态")
    start, end = arm.animation_data.action.frame_range
    samples = []
    for fraction in (.25, .75):
        scene.frame_set(round(start + (end - start) * fraction))
        graph = bpy.context.evaluated_depsgraph_get()
        sums, counts = {n: Vector() for n in names}, dict.fromkeys(names, 0)
        for mesh in meshes:
            posed = mesh.evaluated_get(graph)
            for v in mesh.data.vertices:
                for group in v.groups:
                    name = mesh.vertex_groups[group.group].name
                    if name in sums and group.weight > .5:
                        sums[name] += posed.matrix_world @ posed.data.vertices[v.index].co
                        counts[name] += 1
        if not all(counts.values()):
            raise ValueError("导出后有足部没有有效蒙皮权重")
        samples.append({n: sums[n] / counts[n] for n in names})
    travel = {n: round((samples[1][n] - samples[0][n]).length, 6) for n in names}
    if min(travel.values()) < .005 * height:
        raise ValueError("重新载入后有足部未随步态移动")
    return travel


def run(args, helpers):
    meshes = helpers["load"](args["path"])
    if any(o.type == "ARMATURE" for o in bpy.context.scene.objects) or bpy.data.actions:
        raise ValueError("本地四足绑骨需要静态、无骨架的 GLB")
    forward = Vector({"+Z": (0, -1, 0), "-Z": (0, 1, 0), "+X": (1, 0, 0), "-X": (-1, 0, 0)}[args["forward_axis"]])
    up = Vector((0, 0, 1))
    right = up.cross(forward)
    points, feet, height = feet_from_mesh(meshes, forward, right)
    skeleton = bpy.data.armatures.new("Quadruped")
    arm = bpy.data.objects.new("WalkRig", skeleton)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    root = skeleton.edit_bones.new("body")
    root.head = sum(feet.values(), Vector()) / 4 + .59 * height * up
    root.tail = root.head + .25 * height * forward
    for name, toe in feet.items():
        thigh = skeleton.edit_bones.new(name)
        thigh.head = toe + .59 * height * up
        thigh.tail = toe + .29 * height * up
        thigh.parent = root
        shin = skeleton.edit_bones.new(name + "_lower")
        shin.head, shin.tail = thigh.tail.copy(), toe
        shin.parent, shin.use_connect = thigh, True
    bpy.ops.object.mode_set(mode="OBJECT")
    matrices = {mesh: mesh.matrix_world.copy() for mesh in meshes}
    for mesh, vertices in points.items():
        # glTF nodes can instance the same mesh; their legs need distinct vertex weights.
        if mesh.data.users > 1:
            mesh.data = mesh.data.copy()
        mesh.parent, mesh.matrix_world = arm, matrices[mesh]
        groups = {bone.name: mesh.vertex_groups.new(name=bone.name) for bone in skeleton.bones}
        modifier = mesh.modifiers.new("WalkRig", "ARMATURE")
        modifier.object = arm
        for i, point in enumerate(vertices):
            foot = min(feet, key=lambda n: (point.xy - feet[n].xy).length_squared)
            level = (point.z - feet[foot].z) / height
            body = max(0, min(1, (level - .42) / .17))
            lower = (1 - body) * max(0, min(1, (.36 - level) / .14))
            for name, weight in (("body", body), (foot, 1 - body - lower), (foot + "_lower", lower)):
                if weight > 0:
                    groups[name].add([i], weight, "REPLACE")
    scene = bpy.context.scene
    scene.render.fps = 30
    period = round(args["cycle_seconds"] * scene.render.fps)
    scene.frame_start, scene.frame_end = 0, period
    # Offset each touchdown by a quarter cycle for a four-beat walk.
    phases = {"hind.L": 0, "fore.L": .25, "hind.R": .5, "fore.R": .75}
    for i in range(17):
        frame = round(i * period / 16)
        for name, phase in phases.items():
            angle = (i / 16 + phase) * math.tau
            for bone_name, amplitude in ((name, math.sin(angle)), (name + "_lower", max(0, math.cos(angle)) * .75)):
                bone = arm.pose.bones[bone_name]
                local_axis = bone.bone.matrix_local.to_3x3().inverted() @ right
                bone.rotation_quaternion = Quaternion(local_axis, math.radians(args["stride_degrees"]) * amplitude)
                bone.keyframe_insert("rotation_quaternion", frame=frame, group=bone_name)
    arm.animation_data.action.name = "walk"
    scene.frame_set(0)
    bpy.ops.export_scene.gltf(filepath=args["out_glb"], export_format="GLB", export_animations=True,
                              export_skins=True, export_animation_mode="ACTIONS", export_extras=True)
    lower_bones = [name + "_lower" for name in feet]
    travel = verify_deformation(args["out_glb"], helpers, lower_bones, height)
    return {"foot_travel_m": travel, "blender_version": bpy.app.version_string}
