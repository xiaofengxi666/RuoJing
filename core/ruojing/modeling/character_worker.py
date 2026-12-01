"""Fixed character editing/inspection operations, executed inside headless Blender."""
import json
import math
from pathlib import Path

import bpy
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree


def _roots(objects):
    chosen = set(objects)
    def nested(ob):
        parent = ob.parent
        while parent:
            if parent in chosen:
                return True
            parent = parent.parent
        return False
    return [ob for ob in objects if not nested(ob)]


def adjust(args, helpers):
    meshes = helpers["load"](args["path"])
    if not meshes:
        raise ValueError("工程中没有可编辑网格")
    if any(ob.type == "ARMATURE" for ob in bpy.context.scene.objects):
        raise ValueError("该工程已经绑定骨架，请回到绑骨前的比例版本调整")
    names = args.get("part_names", [])
    selected = [ob for ob in meshes if ob.name in names] if names else []
    if names and {ob.name for ob in selected} != set(names):
        raise ValueError("预览部件与 Blender 工程名称不一致，请使用同一次导出的模型和工程")
    scale = args.get("scale", 1)
    dx, dy, dz = args.get("offset", [0, 0, 0])  # glTF metres: X right, Y up, Z forward.
    if selected:
        low, high = helpers["bounds"](selected)
        pivot = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
        transform = Matrix.Translation(Vector((dx, -dz, dy))) @ Matrix.Translation(pivot) @ Matrix.Scale(scale, 4) @ Matrix.Translation(-pivot)
        for ob in _roots(selected):
            ob.matrix_world = transform @ ob.matrix_world
    low, high = helpers["bounds"](meshes)
    height = high.z - low.z
    if height <= 0 or not math.isfinite(height):
        raise ValueError("工程高度无效")
    factor = args["height_m"] / height
    pivot = Vector(((low.x + high.x) / 2, (low.y + high.y) / 2, low.z))
    transform = Matrix.Scale(factor, 4) @ Matrix.Translation(-pivot)
    # Apply the same world transform to scene roots so child relationships survive.
    for ob in _roots(list(bpy.context.scene.objects)):
        ob.matrix_world = transform @ ob.matrix_world
    bpy.context.scene.unit_settings.system = "METRIC"
    bpy.context.scene.unit_settings.scale_length = 1
    bpy.context.view_layer.update()
    bpy.ops.file.pack_all()
    Path(args["out_blend"]).parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(args["out_blend"]).resolve()), compress=False)
    helpers["export_glb"](args["out_glb"])
    return dict(blend=args["out_blend"], glb=args["out_glb"],
                validation=validate({"working_file": args["out_blend"], "model": args["out_glb"],
                                     "height_m": args["height_m"], "stage": "proportions"}, helpers))


def validate(args, helpers):
    checks, warnings = [], []

    def check(key, title, passed, detail):
        checks.append(dict(id=key, title=title, status="passed" if passed else "failed", detail=detail))

    meshes = helpers["load"](args["working_file"])
    source = helpers["stats"](meshes)
    check("blend_load", "Blender 工程可打开", bool(meshes), f"实际载入 {len(meshes)} 个可见网格")
    textures, missing, unpacked, uv_missing = [], [], [], []
    images = set()
    for ob in meshes:
        used = [slot.material for slot in ob.material_slots if slot.material and slot.material.use_nodes]
        referenced = {node.image for material in used for node in material.node_tree.nodes
                      if node.type == "TEX_IMAGE" and node.image}
        images.update(referenced)
        if referenced and ob.type == "MESH" and not ob.data.uv_layers:
            uv_missing.append(ob.name)
    for picture in images:
        packed = bool(picture.packed_file or picture.packed_files)
        available = packed or picture.source == "GENERATED" or Path(bpy.path.abspath(picture.filepath)).is_file()
        if not available:
            missing.append(picture.name)
        if not packed and picture.source != "GENERATED":
            unpacked.append(picture.name)
        textures.append(dict(name=picture.name, size=list(picture.size), packed=packed, available=available))
    check("textures", "纹理与 UV", not missing and not uv_missing,
          f"检查 {len(images)} 张贴图；缺失贴图 {len(missing)}，缺少 UV 的贴图网格 {len(uv_missing)}")
    if missing or uv_missing:
        warnings.extend(["缺失贴图：" + name for name in missing] + ["缺少 UV：" + name for name in uv_missing])
    if args["stage"] in {"animation", "avatar"}:
        check("packed_textures", "工程贴图可迁移", not unpacked,
              "贴图已内嵌" if not unpacked else "请在 Blender 打包外部资源后保存：" + "、".join(unpacked))
    elif unpacked:
        warnings.append("最终交付前需将工程的外部贴图打包保存")

    model = helpers["delivery_inspect"](args["model"])
    dimensions = model["dimensions_m"]
    source_dimensions = [source["size"][0], source["size"][2], source["size"][1]]
    matched = all(abs(a - b) <= max(.02, abs(a) * .03) for a, b in zip(dimensions, source_dimensions))
    check("source_model", "工程与导出模型尺度一致", matched,
          "工程与 GLB 三轴尺寸在 3% / 2 cm 容差内" if matched else "工程与 GLB 尺寸不同，请从当前工程重新导出")
    if args["stage"] in {"proportions", "rigging", "animation", "avatar"}:
        wanted = args["height_m"]
        check("height", "目标身高", abs(dimensions[1] - wanted) <= max(.02, wanted * .02),
              f"GLB 实测 {dimensions[1]:.3f} m，目标 {wanted:.3f} m")
        check("ground", "脚底与原点", abs(model["min_m"][1]) <= .025,
              f"GLB 最低点 Y={model['min_m'][1]:.3f} m")
    samples = []
    if args["stage"] in {"rigging", "animation", "avatar"}:
        armatures = [ob for ob in bpy.context.scene.objects if ob.type == "ARMATURE"]
        bone_shapes = {bone.custom_shape for ob in armatures for bone in ob.pose.bones if bone.custom_shape}
        model_meshes = [ob for ob in helpers["visible_meshes"]() if ob not in bone_shapes]
        unweighted, skinned = 0, 0
        for ob in model_meshes:
            if ob.type != "MESH":
                continue
            rigs = [mod.object for mod in ob.modifiers if mod.type == "ARMATURE" and mod.object]
            if not rigs:
                continue
            skinned += 1
            deform = {bone.name for rig in rigs for bone in rig.data.bones if bone.use_deform}
            groups = {group.index for group in ob.vertex_groups if group.name in deform}
            unweighted += sum(not any(g.group in groups and g.weight > 1e-6 for g in vertex.groups) for vertex in ob.data.vertices)
        check("weights", "骨架与顶点权重", bool(armatures) and bool(skinned) and unweighted == 0,
              f"{len(armatures)} 个骨架，{skinned} 个蒙皮网格，{unweighted} 个无有效权重的顶点")
        scene = bpy.context.scene
        for clip in ("idle", "walk"):
            actions = []
            for ob in armatures:
                data = ob.animation_data
                if not data:
                    continue
                data.action = None
                for track in data.nla_tracks:
                    track.mute = track.name != clip
                    if not track.mute:
                        actions.extend(strip.action for strip in track.strips if strip.action)
                if not any(track.name == clip for track in data.nla_tracks):
                    action = next((a for a in bpy.data.actions if a.name in {clip, clip + "_" + ob.name}), None)
                    if action:
                        data.action = action
                        if hasattr(data, "action_slot") and getattr(action, "slots", None):
                            data.action_slot = action.slots[0]
                        actions.append(action)
            if not actions:
                check("motion_" + clip, clip + " 动作采样", False, "Blender 未能载入该动作")
                continue
            start = min(a.frame_range[0] for a in actions)
            end = max(a.frame_range[1] for a in actions)
            positions = []
            for fraction in (0, .25, .5, .75, .99):
                frame = start + (end - start) * fraction
                scene.frame_set(int(frame), subframe=frame % 1)
                low, high = helpers["bounds"](model_meshes)
                # Match the report's glTF +Y-up coordinates and ignore bone display shapes.
                positions.append(dict(frame=round(frame, 3), min=[low.x, low.z, -high.y], max=[high.x, high.z, -low.y]))
            finite = all(math.isfinite(v) for entry in positions for key in ("min", "max") for v in entry[key])
            samples.append(dict(clip=clip, frames=positions))
            check("motion_" + clip, clip + " 动作采样", end > start and finite,
                  "已在 Blender 中采样 5 帧；关节外观与穿插仍需目视确认" if end > start and finite else "动作时间范围或采样坐标无效")
    if model["triangles"] > 60000:
        warnings.append("模型超过 60,000 三角面，移动端使用前建议制作 LOD")
    if any(max(t["size"], default=0) > 4096 for t in textures):
        warnings.append("存在超过 4K 的贴图，建议按目标平台压缩")
    return dict(status="passed" if all(c["status"] == "passed" for c in checks) else "failed", checks=checks,
                warnings=warnings, model=model, source=source, textures=textures, motion_samples=samples,
                scope="实际 Blender 加载、依赖、尺度、权重和动作采样；不替代外观与游戏内验收")


def _part_surface(ob, depsgraph):
    evaluated = ob.evaluated_get(depsgraph)
    mesh = evaluated.to_mesh()
    try:
        mesh.calc_loop_triangles()
        transform = evaluated.matrix_world
        vertices = [transform @ vertex.co for vertex in mesh.vertices]
        triangles = [tuple(face.vertices) for face in mesh.loop_triangles]
        tree = BVHTree.FromPolygons(vertices, triangles, all_triangles=True) if triangles else None
        return tree, vertices, triangles
    finally:
        evaluated.to_mesh_clear()


def check_parts(args, helpers):
    part_pairs = json.loads(Path(args["pairs_file"]).read_text("utf-8"))
    declared = {part for pair in part_pairs for part in pair}
    objects = helpers["load"](args["path"])
    groups = {}
    for ob in objects:
        part_id = ob.get("ruojing_part_id")
        if isinstance(part_id, str) and part_id in declared:
            groups.setdefault(part_id, []).append(ob)
    depsgraph = bpy.context.evaluated_depsgraph_get()
    surfaces = {}
    for part_id, group in groups.items():
        if len(group) == 1:
            surfaces[part_id] = _part_surface(group[0], depsgraph)
    rows = []
    for outer, inner in part_pairs:
        row = dict(outer=outer, inner=inner, status="unknown")
        rows.append(row)
        if outer not in surfaces or inner not in surfaces:
            continue
        a, vertices_a, faces_a = surfaces[outer]
        b, vertices_b, faces_b = surfaces[inner]
        if a is None or b is None:
            continue
        hits = a.overlap(b)
        row.update(status="intersection" if hits else "clear", count=len(hits))
        if hits:
            # Use the common bounds of intersecting faces to localize the visible review.
            low, high = [math.inf]*3, [-math.inf]*3
            for ia, ib in hits[:128]:
                points_a = [vertices_a[i] for i in faces_a[ia]]
                points_b = [vertices_b[i] for i in faces_b[ib]]
                for axis in range(3):
                    low[axis] = min(low[axis], max(min(p[axis] for p in points_a), min(p[axis] for p in points_b)))
                    high[axis] = max(high[axis], min(max(p[axis] for p in points_a), max(p[axis] for p in points_b)))
            row["bounds"] = [[low[0], low[2], -high[1]], [high[0], high[2], -low[1]]]
    return dict(pairs=rows)


def run(args, helpers):
    if args["operation"] == "character_adjust":
        return adjust(args, helpers)
    if args["operation"] == "character_validate":
        return validate(args, helpers)
    if args["operation"] == "character_parts_check":
        return check_parts(args, helpers)
    raise ValueError("unknown character operation")
