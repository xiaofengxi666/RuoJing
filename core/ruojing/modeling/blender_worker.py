"""Trusted, parameterised Blender operations. Runs inside Blender's Python only (`blender --background`).

Adapted from RuoLing (若灵) `blender_worker.py`, Apache-2.0, Copyright 2026 RuoLing contributors.
Changes: game-asset output (.glb with chosen origin, triangle budget stats), simplified studio setup,
inspection/rendering of externally generated .glb models."""
import json
import math
from pathlib import Path

import bpy
from mathutils import Vector

GEOMETRY = {"MESH", "CURVE", "SURFACE", "FONT"}
SOLID_SHAPES = {"box", "cylinder", "sphere", "cone", "capsule", "hemisphere"}


def emit(payload):
    print("__RJ__" + json.dumps(payload, ensure_ascii=True), flush=True)


def srgb_to_linear(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def visible_meshes():
    return [o for o in bpy.context.scene.objects if o.type in GEOMETRY and not o.hide_render]


def bounds(objects):
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    corners = []
    for ob in objects:
        ev = ob.evaluated_get(dg)
        corners += [ev.matrix_world @ Vector(c) for c in ev.bound_box]
    if not corners:
        raise ValueError("模型没有可渲染的几何体")
    lo = Vector([min(p[i] for p in corners) for i in range(3)])
    hi = Vector([max(p[i] for p in corners) for i in range(3)])
    return lo, hi


def stats(objects):
    dg = bpy.context.evaluated_depsgraph_get()
    triangles = 0
    materials = set()
    for ob in objects:
        if ob.type != "MESH":
            continue
        mesh = ob.evaluated_get(dg).to_mesh()
        triangles += sum(len(p.vertices) - 2 for p in mesh.polygons)
        ob.evaluated_get(dg).to_mesh_clear()
        materials.update(slot.material.name for slot in ob.material_slots if slot.material)
    lo, hi = bounds(objects)
    return dict(objects=len(objects), triangles=triangles, materials=sorted(materials),
                size=[round(v, 4) for v in (hi - lo)], min=[round(v, 4) for v in lo], max=[round(v, 4) for v in hi])


def make_material(spec):
    mat = bpy.data.materials.new(spec["id"])
    mat.use_nodes = True
    # 节点名随界面语言本地化（中文界面是“原理化 BSDF”），只能按 type 查。
    bsdf = next((node for node in mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
    if bsdf is None:
        raise ValueError("材质缺少 Principled BSDF 节点：" + spec["id"])
    color = [srgb_to_linear(c) for c in spec["color"]]
    bsdf.inputs["Base Color"].default_value = (*color, 1)
    bsdf.inputs["Roughness"].default_value = spec.get("roughness", 0.5)
    bsdf.inputs["Metallic"].default_value = spec.get("metallic", 0)
    if spec.get("emission", 0) > 0:
        for name in ("Emission Color", "Emission"):
            if name in bsdf.inputs:
                bsdf.inputs[name].default_value = (*color, 1)
                break
        if "Emission Strength" in bsdf.inputs:
            bsdf.inputs["Emission Strength"].default_value = spec["emission"]
    if spec.get("alpha", 1) < 1:
        bsdf.inputs["Alpha"].default_value = spec["alpha"]
        if hasattr(mat, "surface_render_method"):
            mat.surface_render_method = "BLENDED"
    mat.diffuse_color = (*color, spec.get("alpha", 1))
    return mat


def primitive(part):
    """Create one part's base mesh; returns True when it already has its exact size."""
    shape, segments = part["shape"], part.get("segments", 32)
    if shape == "box":
        bpy.ops.mesh.primitive_cube_add(size=1)
    elif shape in {"cylinder", "tube"}:
        bpy.ops.mesh.primitive_cylinder_add(vertices=segments, radius=0.5, depth=1,
                                            end_fill_type="NOTHING" if shape == "tube" else "NGON")
    elif shape == "sphere":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=max(segments, 16), ring_count=max(segments // 2, 8), radius=0.5)
    elif shape == "torus":
        bpy.ops.mesh.primitive_torus_add(major_segments=max(segments, 12), minor_segments=12, major_radius=0.4, minor_radius=0.1)
    elif shape == "cone":
        bpy.ops.mesh.primitive_cone_add(vertices=segments, radius1=0.5, radius2=0, depth=1)
    elif shape == "hemisphere":
        import bmesh
        bpy.ops.mesh.primitive_uv_sphere_add(segments=max(segments, 16), ring_count=max(segments // 2, 8), radius=0.5)
        mesh = bpy.context.object.data
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.co.z < -1e-6], context="VERTS")
        bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary])
        bmesh.ops.translate(bm, verts=bm.verts, vec=(0, 0, -0.25))
        bm.to_mesh(mesh)
        bm.free()
    elif shape == "capsule":
        sx, sy, sz = part["size"]
        radius = min(sx, sy) / 2
        bpy.ops.mesh.primitive_uv_sphere_add(segments=max(segments, 16), ring_count=max(segments // 2, 8), radius=radius)
        half = max(sz / 2 - radius, 0)
        for vertex in bpy.context.object.data.vertices:
            vertex.co.x *= sx / (2 * radius)
            vertex.co.y *= sy / (2 * radius)
            vertex.co.z += half if vertex.co.z > 1e-9 else -half if vertex.co.z < -1e-9 else 0
        return True
    else:
        raise ValueError("不支持的基础形体：" + shape)
    return False


def build_model(spec, out_blend, out_glb):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    mats = {m["id"]: make_material(m) for m in spec["materials"]}
    objects = {}
    for part in spec["parts"]:
        exact = primitive(part)
        obj = bpy.context.object
        obj.name = part["id"]
        obj.data.name = part["id"] + "_mesh"
        if not exact:
            obj.data.update()
            bpy.context.view_layer.update()
            obj.dimensions = part["size"]
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.location = part["position"]
        obj.rotation_euler = part["rotation"]
        if part.get("material"):
            obj.data.materials.append(mats[part["material"]])
        if part["shape"] != "box":
            for poly in obj.data.polygons:
                poly.use_smooth = True
        if part.get("cutter"):
            obj.hide_render = True
            obj.hide_viewport = True
        objects[part["id"]] = obj
    for part in spec["parts"]:
        obj = objects[part["id"]]
        if part["shape"] == "tube":
            wall = obj.modifiers.new("Wall", "SOLIDIFY")
            wall.thickness, wall.offset, wall.use_even_offset, wall.use_rim = part["wall"], -1, True, True
        for cutter in part.get("cut_by", []):
            cut = obj.modifiers.new("Cut " + cutter, "BOOLEAN")
            cut.operation, cut.object, cut.solver = "DIFFERENCE", objects[cutter], "EXACT"
        if part.get("bevel"):
            bevel = obj.modifiers.new("Bevel", "BEVEL")
            bevel.width, bevel.segments, bevel.limit_method = part["bevel"], 2, "ANGLE"
        if part.get("array"):
            repeat = obj.modifiers.new("Array", "ARRAY")
            repeat.count = part["array"]["count"]
            repeat.use_relative_offset, repeat.use_constant_offset = False, True
            repeat.constant_offset_displace = part["array"]["offset"]
    report = geometry_report(spec)
    recenter(spec.get("origin", "ground_center"))
    bpy.context.scene["ruojing_model_spec"] = json.dumps(spec, ensure_ascii=True)
    save(out_blend)
    export_glb(out_glb)
    return dict(blend=out_blend, glb=out_glb, geometry_report=report, stats=stats(visible_meshes()),
                blender_version=bpy.app.version_string)


def recenter(origin):
    """Game engines expect the asset origin at the ground centre (or the geometric centre)."""
    lo, hi = bounds(visible_meshes())
    shift = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, (lo.z + hi.z) / 2 if origin == "center" else lo.z))
    for ob in bpy.context.scene.objects:
        if ob.parent is None:
            ob.location -= shift


def export_glb(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(Path(path).resolve()), export_format="GLB", export_apply=True,
                              export_cameras=False, export_lights=False, use_visible=True)
    if not Path(path).is_file():
        raise ValueError("glb 导出失败")


def save(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=str(Path(path).resolve()))


def geometry_report(spec):
    """Deterministic gate on the evaluated scene: floating parts and an ungrounded model are hard issues,
    parts fully hidden inside another and sub-millimetre parts are warnings."""
    shapes = {p["id"]: p for p in spec.get("parts", [])}
    dg = bpy.context.evaluated_depsgraph_get()
    boxes = {}
    for ob in visible_meshes():
        if ob.type != "MESH":
            continue
        ev = ob.evaluated_get(dg)
        corners = [ev.matrix_world @ Vector(c) for c in ev.bound_box]
        boxes[ob.name] = (Vector([min(p[i] for p in corners) for i in range(3)]),
                          Vector([max(p[i] for p in corners) for i in range(3)]), ob)
    if not boxes:
        return dict(issues=[], hard=False)
    lo = Vector([min(b[0][i] for b in boxes.values()) for i in range(3)])
    hi = Vector([max(b[1][i] for b in boxes.values()) for i in range(3)])
    size = max(hi - lo)
    tol = max(0.0005, size * 0.003)
    issues = []
    grounded = spec.get("origin", "ground_center") == "ground_center"
    if grounded and abs(lo.z) > tol:
        issues.append(dict(kind="ground", hard=False, parts=[],
                           detail=f"整体最低点 z={lo.z:.4f} 米，导出时已自动平移到 z=0；修改时可把主体 position.z 设为其高度的一半"))
    touch = lambda a, b: all(a[0][i] <= b[1][i] + tol and b[0][i] <= a[1][i] + tol for i in range(3))
    reached = {name for name, b in boxes.items() if b[0].z <= lo.z + tol}
    frontier = list(reached)
    while frontier:
        current = boxes[frontier.pop()]
        for name, b in boxes.items():
            if name not in reached and touch(current, b):
                reached.add(name)
                frontier.append(name)
    floating = sorted(set(boxes) - reached)
    if floating:
        issues.append(dict(kind="floating", hard=True, parts=floating,
                           detail="这些零件悬空，与其他零件和地面都不接触：" + "、".join(floating)
                                  + "；嵌入件埋入约 1/3，贴面件重叠约 0.5 毫米"))
    for name, (a_lo, a_hi, _) in boxes.items():
        if min(a_hi - a_lo) < 0.0005:
            issues.append(dict(kind="tiny", hard=False, parts=[name], detail=f"{name} 最小尺寸不足 0.5 毫米，检查单位"))
        for other, (b_lo, b_hi, container) in boxes.items():
            part = shapes.get(other, {})
            if other == name or part.get("shape") not in SOLID_SHAPES or part.get("cut_by") or part.get("array"):
                continue
            if all(b_lo[i] + tol < a_lo[i] and a_hi[i] < b_hi[i] - tol for i in range(3)) and _inside(
                    container, dg, [a_lo, a_hi, (a_lo + a_hi) / 2]):
                issues.append(dict(kind="hidden", hard=False, parts=[name], detail=f"{name} 被 {other} 完全包住，看不见"))
                break
    return dict(size=round(size, 4), tolerance=round(tol, 5), ground_z=round(lo.z, 5), issues=issues,
                hard=any(i["hard"] for i in issues))


def _inside(ob, dg, points):
    ev = ob.evaluated_get(dg)
    inverse = ev.matrix_world.inverted()
    for point in points:
        local = inverse @ Vector(point)
        found, location, normal, _ = ev.closest_point_on_mesh(local)
        if not found or (local - location).dot(normal) >= 0:
            return False
    return True


def load(path):
    path = Path(path).resolve()
    if path.suffix.lower() == ".blend":
        bpy.ops.wm.open_mainfile(filepath=str(path), load_ui=False, use_scripts=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if path.suffix.lower() in {".glb", ".gltf", ".vrm"}:
            bpy.ops.import_scene.gltf(filepath=str(path))
        elif path.suffix.lower() == ".fbx":
            bpy.ops.import_scene.fbx(filepath=str(path))
        elif path.suffix.lower() == ".obj":
            bpy.ops.wm.obj_import(filepath=str(path))
        else:
            raise ValueError("只支持 .blend/.glb/.gltf/.vrm/.fbx/.obj")
    for ob in [o for o in bpy.context.scene.objects if o.type in {"CAMERA", "LIGHT"}]:
        bpy.data.objects.remove(ob, do_unlink=True)
    return visible_meshes()


def set_engine(scene):
    for engine in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "BLENDER_WORKBENCH"):
        try:
            scene.render.engine = engine
            return engine
        except TypeError:
            continue


def aim(obj, target):
    obj.rotation_euler = (target - obj.location).to_track_quat("-Z", "Y").to_euler()


def studio(scene, samples=16):
    """Neutral world plus key/fill/rim sun lights shared by inspection views and sprite renders."""
    set_engine(scene)
    if hasattr(scene, "eevee") and hasattr(scene.eevee, "taa_render_samples"):
        scene.eevee.taa_render_samples = samples
    world = scene.world or bpy.data.worlds.new("RJ_World")
    scene.world = world
    world.use_nodes = True
    background = next((node for node in world.node_tree.nodes if node.type == "BACKGROUND"), None)
    if background is None:
        raise ValueError("世界环境缺少 Background 节点，无法设置背景色")
    background.inputs["Color"].default_value = (0.2, 0.21, 0.23, 1)
    background.inputs["Strength"].default_value = 0.8
    for name, rotation, energy in (("RJ_Key", (0.9, 0.2, 0.6), 3.5), ("RJ_Fill", (1.1, -0.3, -2.2), 1.2),
                                   ("RJ_Rim", (-0.6, 0, 3.0), 2.0)):
        light = bpy.data.objects.new(name, bpy.data.lights.new(name, "SUN"))
        light.data.energy = energy
        light.rotation_euler = rotation
        scene.collection.objects.link(light)


def render_still(scene, target):
    Path(target).parent.mkdir(parents=True, exist_ok=True)
    scene.render.filepath = str(target)
    try:
        bpy.ops.render.render(write_still=True)
    except RuntimeError:
        scene.render.engine = "BLENDER_WORKBENCH"  # No GPU context for EEVEE: fall back.
        bpy.ops.render.render(write_still=True)


def views(path, out_dir, px=512, names=None):
    """Render selected views; defaults to front (-Y), side (+X), top and three-quarter perspective."""
    objects = load(path)
    lo, hi = bounds(objects)
    center, size = (lo + hi) / 2, max(max(hi - lo), 1e-3)
    scene = bpy.context.scene
    scene.render.resolution_x = scene.render.resolution_y = px
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = False
    studio(scene)
    bpy.ops.mesh.primitive_plane_add(size=size * 8, location=(center.x, center.y, lo.z))
    floor = bpy.context.object
    floor.name = "RJ_Floor"
    floor_mat = bpy.data.materials.new("RJ_Floor")
    floor_mat.use_nodes = True
    floor_bsdf = next((node for node in floor_mat.node_tree.nodes if node.type == "BSDF_PRINCIPLED"), None)
    if floor_bsdf is not None:
        floor_bsdf.inputs["Base Color"].default_value = (0.35, 0.36, 0.38, 1)
    floor.data.materials.append(floor_mat)
    cam = bpy.data.objects.new("RJ_Cam", bpy.data.cameras.new("RJ_Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    out, manifest = {}, {}
    requested = set(names) if names is not None else {"front", "side", "top", "perspective"}
    for name, direction, ortho in (("front", (0, -1, 0), True), ("side", (1, 0, 0), True),
                                   ("back", (0, 1, 0), True), ("left", (-1, 0, 0), True),
                                   ("top", (0, 0, 1), True), ("perspective", (0.85, -1.15, 0.75), False)):
        if name not in requested:
            continue
        cam.data.type = "ORTHO" if ortho else "PERSP"
        cam.data.ortho_scale = size * 1.35
        distance = size * (3.0 if ortho else 2.7)
        cam.data.clip_end = distance * 5
        cam.location = center + Vector(direction).normalized() * distance
        if name == "top":
            cam.rotation_euler = (0, 0, 0)
        else:
            aim(cam, center)
        floor.hide_render = ortho
        target = Path(out_dir) / f"{name}.png"
        render_still(scene, target)
        out[name] = str(target)
        manifest[name] = dict(camera=dict(location=list(cam.location), rotation_euler=list(cam.rotation_euler),
            matrix_world=[list(row) for row in cam.matrix_world], type=cam.data.type, lens=cam.data.lens,
            ortho_scale=cam.data.ortho_scale, clip_start=cam.data.clip_start, clip_end=cam.data.clip_end,
            sensor_width=cam.data.sensor_width, sensor_fit=cam.data.sensor_fit),
            engine=scene.render.engine, resolution=[scene.render.resolution_x, scene.render.resolution_y],
            resolution_percentage=scene.render.resolution_percentage, film_transparent=scene.render.film_transparent,
            color_management=dict(view_transform=scene.view_settings.view_transform, look=scene.view_settings.look,
                exposure=scene.view_settings.exposure, gamma=scene.view_settings.gamma),
            shading=dict(light=scene.display.shading.light, color_type=scene.display.shading.color_type),
            floor_visible=not floor.hide_render,
            lights=[dict(name=o.name, type=o.data.type, energy=o.data.energy, color=list(o.data.color),
                rotation_euler=list(o.rotation_euler)) for o in scene.objects if o.type == "LIGHT"])
    return dict(views=out, render_manifest=dict(blender_version=bpy.app.version_string, views=manifest))


def capture_render_settings(scene, cam):
    return dict(blender_version=bpy.app.version_string,
        camera=dict(location=list(cam.location), rotation_euler=list(cam.rotation_euler),
            matrix_world=[list(row) for row in cam.matrix_world], type=cam.data.type,
            lens=cam.data.lens, ortho_scale=cam.data.ortho_scale,
            clip_start=cam.data.clip_start, clip_end=cam.data.clip_end),
        engine=scene.render.engine, resolution=[scene.render.resolution_x, scene.render.resolution_y],
        resolution_percentage=scene.render.resolution_percentage, film_transparent=scene.render.film_transparent,
        color_management=dict(view_transform=scene.view_settings.view_transform, look=scene.view_settings.look,
            exposure=scene.view_settings.exposure, gamma=scene.view_settings.gamma),
        shading=dict(light=scene.display.shading.light, color_type=scene.display.shading.color_type))


def inspect(path, out_glb=None):
    objects = load(path)
    info = stats(objects)
    info["blender_version"] = bpy.app.version_string
    if out_glb:
        export_glb(out_glb)
        info["glb"] = out_glb
    return info


def delivery_inspect(path):
    """Measure actual imported vertices, preserving the GLB origin and scale.

    Blender's importer converts glTF +Y up to Blender +Z up. Convert measurements
    back to glTF coordinates; do not normalize, centre, or re-export the model.
    """
    import runpy
    read_glb = runpy.run_path(str(Path(__file__).with_name("gltf.py")))["read_glb"]
    document, _ = read_glb(Path(path).read_bytes())
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(Path(path).resolve()))
    scene = bpy.context.scene
    scene.frame_set(0)
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get()
    minimum, maximum = [math.inf] * 3, [-math.inf] * 3
    nodes, materials, triangles, vertices = [], set(), 0, 0
    bone_shapes = {bone.custom_shape for ob in scene.objects if ob.type == "ARMATURE"
                   for bone in ob.pose.bones if bone.custom_shape}

    def gltf_vector(point):
        return [float(point.x), float(point.z), float(-point.y)]

    for ob in scene.objects:
        if ob in bone_shapes:
            continue  # Importer-created bone display shapes are not asset geometry.
        ev = ob.evaluated_get(dg)
        node = dict(name=ob.name, position_m=gltf_vector(ev.matrix_world.translation), triangles=0)
        nodes.append(node)
        if ob.type != "MESH":
            continue
        mesh = ev.to_mesh()
        try:
            node["triangles"] = sum(len(p.vertices) - 2 for p in mesh.polygons)
            triangles += node["triangles"]
            for polygon in mesh.polygons:
                if polygon.material_index < len(mesh.materials) and mesh.materials[polygon.material_index]:
                    materials.add(mesh.materials[polygon.material_index].name)
            for vertex in mesh.vertices:
                point = gltf_vector(ev.matrix_world @ vertex.co)
                if not all(math.isfinite(v) for v in point):
                    raise ValueError("模型顶点包含无法测量的坐标")
                vertices += 1
                for axis in range(3):
                    minimum[axis] = min(minimum[axis], point[axis])
                    maximum[axis] = max(maximum[axis], point[axis])
        finally:
            ev.to_mesh_clear()
    if not vertices:
        raise ValueError("默认场景中没有可测量的网格顶点")
    clips = []
    fps = scene.render.fps / scene.render.fps_base
    for clip in document.get("animations", []):
        name = clip.get("name", "")
        actions = [action for action in bpy.data.actions
                   if action.name == name or (name and action.name.startswith(name + "_"))]
        # NLA track names preserve glTF clip identity when actions use slot names.
        for ob in scene.objects:
            if ob.animation_data:
                actions += [strip.action for track in ob.animation_data.nla_tracks if track.name == name
                            for strip in track.strips if strip.action]
        duration = max(((a.frame_range[1] - a.frame_range[0]) / fps for a in actions if action_fcurves(a)), default=0)
        clips.append(dict(name=name, duration=float(duration)))
    return dict(blender_version=bpy.app.version_string, frame=0, unit="meter", up_axis="+Y",
                dimensions_m=[maximum[i] - minimum[i] for i in range(3)], min_m=minimum, max_m=maximum,
                triangles=triangles, materials=sorted(materials), nodes=nodes, animations=clips)


def action_fcurves(action):
    """Blender 4.4+ 的分层动作没有 action.fcurves，需要从各层的 channelbag 里收集。"""
    if hasattr(action, "fcurves"):
        return list(action.fcurves)
    curves = []
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                curves += list(bag.fcurves)
    return curves


SPRITE_VIEWS = {"side": (-1, 0, 0), "front": (0, -1, 0), "three_quarter": (-1, -1, 0.8)}
LOOPING = {"idle", "walk", "run", "fall"}


def clip_actions(clips):
    """按标准动作名找骨骼动作：导入后的动作名为该名称或“名称_对象名”。"""
    by_length = sorted(clips, key=len, reverse=True)
    found = {}
    for action in bpy.data.actions:
        if not any(c.data_path.startswith("pose.bones") for c in action_fcurves(action)):
            continue
        clip = next((c for c in by_length if action.name == c or action.name.startswith(c + "_")), None)
        if clip and clip not in found:
            found[clip] = action
    missing = [c for c in clips if c not in found]
    if missing:
        raise ValueError("模型里没有这些动作：" + "、".join(missing))
    return found


def merge_clips(paths, clips, out_glb):
    """把同一骨架的多份重定向结果合成一个 glb：第一份提供网格与骨架，其余只取动作，每个动作一条 NLA 轨道。
    各文件的剪辑已在 core 里改成标准动作名，导入后的动作名为该名称或“名称_对象名”。"""
    load(paths[0])
    armatures = [o for o in bpy.context.scene.objects if o.type == "ARMATURE"]
    if not armatures:
        raise ValueError("第一份动画文件里没有骨架")
    arm = armatures[0]
    for path in paths[1:]:
        before = set(bpy.data.objects)
        bpy.ops.import_scene.gltf(filepath=str(Path(path).resolve()))
        for ob in set(bpy.data.objects) - before:
            bpy.data.objects.remove(ob, do_unlink=True)
    actions = clip_actions(clips)
    data = arm.animation_data or arm.animation_data_create()
    data.action = None
    for track in list(data.nla_tracks):
        data.nla_tracks.remove(track)
    for clip in clips:
        action = actions[clip]
        action.name = clip
        track = data.nla_tracks.new()
        track.name = clip
        track.strips.new(clip, int(action.frame_range[0]), action)
    Path(out_glb).parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(Path(out_glb).resolve()), export_format="GLB",
                              export_animation_mode="NLA_TRACKS", export_cameras=False, export_lights=False)
    if not Path(out_glb).is_file():
        raise ValueError("glb 导出失败")
    return dict(glb=out_glb, clips=clips)


def world_vertices(meshes):
    import numpy as np
    dg = bpy.context.evaluated_depsgraph_get()
    chunks = []
    for ob in meshes:
        ev = ob.evaluated_get(dg)
        mesh = ev.to_mesh()
        co = np.empty(len(mesh.vertices) * 3, dtype=np.float64)
        mesh.vertices.foreach_get("co", co)
        matrix = np.array(ev.matrix_world)
        chunks.append(co.reshape(-1, 3) @ matrix[:3, :3].T + matrix[:3, 3])
        ev.to_mesh_clear()
    return np.concatenate(chunks) if chunks else np.zeros((0, 3))


def sprites(path, out_png, clips, view, frame_height, fps, style):
    """把带动画的模型按固定正交机位逐帧渲染成精灵图：每段动作一行。
    相机水平跟随根骨骼（去掉根运动，原地播放，位移另报 advance_px）；所有动作所有帧共用一个包围盒，
    所以每格画面里脚底锚点位置相同。side 视角下模型正面（-Y）朝向画面右侧。"""
    import tempfile
    import numpy as np
    load(path)
    scene = bpy.context.scene
    armatures = [o for o in scene.objects if o.type == "ARMATURE"]
    if not armatures:
        raise ValueError("模型没有骨架，先用 rig_and_animate 绑骨")
    arm = armatures[0]
    for bone in arm.pose.bones:  # 导入器生成的骨骼显示形状不参与渲染
        if bone.custom_shape:
            bone.custom_shape.hide_render = True
    meshes = [o for o in visible_meshes() if o.type == "MESH"]
    actions = clip_actions(clips)
    data = arm.animation_data or arm.animation_data_create()
    for track in data.nla_tracks:
        track.mute = True
    root = next(b.name for b in arm.data.bones if b.parent is None)
    scene_fps = scene.render.fps / scene.render.fps_base

    def use(clip):
        data.action = actions[clip]
        if hasattr(data, "action_slot") and data.action_slot is None and actions[clip].slots:
            data.action_slot = actions[clip].slots[0]

    def goto(frame):
        scene.frame_set(int(frame), subframe=frame - int(frame))
        head = arm.matrix_world @ arm.pose.bones[root].head
        return Vector((head.x, head.y, 0))

    timeline = {}
    for clip in clips:
        start, end = actions[clip].frame_range
        duration = (end - start) / scene_fps
        count = max(1, round(duration * fps))
        frames = [start + i * scene_fps / fps for i in range(count)]
        if clip not in LOOPING and frames[-1] < end - 1e-3:
            frames.append(end)  # 非循环动作保留最后一帧（如倒地）
        timeline[clip] = (frames, duration, start, end)

    cam = bpy.data.objects.new("RJ_Cam", bpy.data.cameras.new("RJ_Cam"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    direction = Vector(SPRITE_VIEWS[view]).normalized()
    cam.data.type = "ORTHO"
    cam.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()
    bpy.context.view_layer.update()
    basis = cam.matrix_world.to_3x3()
    right, up = np.array(basis @ Vector((1, 0, 0))), np.array(basis @ Vector((0, 1, 0)))

    lo_u = lo_v = ground = float("inf")
    hi_u = hi_v = float("-inf")
    for clip in clips:
        use(clip)
        for frame in timeline[clip][0]:
            follow = np.array(goto(frame))
            points = world_vertices(meshes)
            if not len(points):
                continue
            local = points - follow
            u, v = local @ right, local @ up
            lo_u, hi_u = min(lo_u, u.min()), max(hi_u, u.max())
            lo_v, hi_v = min(lo_v, v.min()), max(hi_v, v.max())
            ground = min(ground, points[:, 2].min())
    if lo_u == float("inf"):
        raise ValueError("模型没有可渲染的网格")
    pad = 0.04 * max(hi_u - lo_u, hi_v - lo_v)
    lo_u, hi_u, lo_v, hi_v = lo_u - pad, hi_u + pad, lo_v - pad, hi_v + pad
    height = int(frame_height)
    ppm = height / (hi_v - lo_v)
    width = max(8, math.ceil((hi_u - lo_u) * ppm / 2) * 2)
    center_u, center_v = (lo_u + hi_u) / 2, (lo_v + hi_v) / 2
    rows, cols = len(clips), max(len(timeline[c][0]) for c in clips)
    if width > 1024 or width * cols > 8192 or height * rows > 8192:
        raise ValueError(f"精灵图过大（单帧 {width}x{height}，{rows} 行 {cols} 列），请降低 frame_height 或 fps")
    cam.data.ortho_scale = max(width, height) / ppm
    span = max(hi_u - lo_u, hi_v - lo_v) * 4 + 10
    cam.data.clip_end = span * 2
    ground_point = np.array((0.0, 0.0, ground))
    anchor = [round((ground_point @ right - center_u) * ppm + width / 2, 2),
              round(height / 2 - (ground_point @ up - center_v) * ppm, 2)]

    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = width, height, 100
    scene.render.film_transparent = True
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"
    scene.view_settings.view_transform = "Standard"  # 默认 AgX 会让贴图颜色发灰
    studio(scene)
    if style == "pixel" and hasattr(scene.render, "filter_size"):
        scene.render.filter_size = 0.0  # 关闭抗锯齿，配合下面的 alpha 二值化得到硬边像素
    sheet = np.zeros((rows * height, cols * width, 4), dtype=np.float32)
    report, issues, captured_frames = [], [], []
    with tempfile.TemporaryDirectory() as tmp:
        for row, clip in enumerate(clips):
            use(clip)
            frames, duration, start, end = timeline[clip]
            first, last = goto(start), goto(end)
            for col, frame in enumerate(frames):
                follow = goto(frame)
                cam.location = (follow + Vector(tuple(right * center_u + up * center_v))
                                + direction * span)
                target = Path(tmp) / f"{row}_{col}.png"
                render_still(scene, target)
                captured_frames.append(dict(clip=clip, row=row, column=col, frame=float(frame),
                    time_seconds=float((frame - start) / scene_fps), camera_location=list(cam.location),
                    camera_matrix_world=[list(matrix_row) for matrix_row in cam.matrix_world]))
                image = bpy.data.images.load(str(target), check_existing=False)
                pixels = np.empty(width * height * 4, dtype=np.float32)
                image.pixels.foreach_get(pixels)
                bpy.data.images.remove(image)
                cell = pixels.reshape(height, width, 4)[::-1]  # Blender 像素自下而上
                if style == "pixel":
                    cell[..., 3] = (cell[..., 3] >= 0.5).astype(np.float32)
                alpha = cell[..., 3]
                if alpha.max() <= 0:
                    issues.append(dict(kind="empty", hard=True, clip=clip, frame=col, detail=f"{clip} 第 {col} 帧是空白"))
                elif max(alpha[0].max(), alpha[-1].max(), alpha[:, 0].max(), alpha[:, -1].max()) > 0.02:
                    issues.append(dict(kind="clipped", hard=False, clip=clip, frame=col,
                                       detail=f"{clip} 第 {col} 帧角色碰到画面边缘"))
                sheet[row * height:(row + 1) * height, col * width:(col + 1) * width] = cell
            report.append(dict(name=clip, row=row, frames=len(frames), duration=round(duration, 3),
                               loop=clip in LOOPING, advance_px=round(float((np.array(last) - np.array(first)) @ right) * ppm, 1)))
    out = bpy.data.images.new("RJ_Sheet", width=cols * width, height=rows * height, alpha=True)
    out.alpha_mode = "STRAIGHT"
    out.pixels.foreach_set(sheet[::-1].ravel())
    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    out.filepath_raw = str(Path(out_png).resolve())
    out.file_format = "PNG"
    out.save()
    return dict(png=out_png, frame_width=width, frame_height=height, columns=cols, anchor=anchor,
                pixels_per_meter=round(ppm, 3), clips=report, issues=issues,
                render_manifest={**capture_render_settings(scene, cam), "view": view, "style": style,
                    "sample_fps": fps, "scene_fps": scene_fps, "frames": captured_frames})


def contact_sheet(png, out_png, frame_width, frame_height, rows, columns, min_frame_height=128):
    """给视觉模型看的总览图：铺中灰底（透明区域在很多视觉模型里会变成黑色）、画格线分隔各帧，
    小尺寸（像素风）按整数倍最近邻放大，单帧至少 min_frame_height 像素高。"""
    import numpy as np
    image = bpy.data.images.load(str(Path(png).resolve()), check_existing=False)
    width, height = image.size
    pixels = np.empty(width * height * 4, dtype=np.float32)
    image.pixels.foreach_get(pixels)
    bpy.data.images.remove(image)
    sheet = pixels.reshape(height, width, 4)[::-1]
    if (width, height) != (frame_width * columns, frame_height * rows):
        raise ValueError(f"精灵图尺寸 {width}x{height} 与帧信息不符")
    scale = max(1, math.ceil(min_frame_height / frame_height))
    scale = max(1, min(scale, 2048 // max(width, 1)))
    alpha = sheet[..., 3:4]
    flat = sheet[..., :3] * alpha + 0.5 * (1 - alpha)
    flat = flat.repeat(scale, 0).repeat(scale, 1)
    line = max(1, scale)
    for c in range(1, columns):
        x = c * frame_width * scale
        flat[:, max(0, x - line // 2 - 1):x + line // 2 + 1] = 0.12
    for r in range(1, rows):
        y = r * frame_height * scale
        flat[max(0, y - line // 2 - 1):y + line // 2 + 1, :] = 0.12
    h, w = flat.shape[:2]
    rgba = np.concatenate([flat, np.ones((h, w, 1), dtype=np.float32)], axis=2)
    out = bpy.data.images.new("RJ_Contact", width=w, height=h, alpha=True)
    out.pixels.foreach_set(rgba[::-1].ravel())
    Path(out_png).parent.mkdir(parents=True, exist_ok=True)
    out.filepath_raw = str(Path(out_png).resolve())
    out.file_format = "PNG"
    out.save()
    return dict(png=out_png, width=w, height=h, scale=scale)


def avatar_source(path, out_glb, motion_names=None):
    bpy.ops.wm.open_mainfile(filepath=str(Path(path).resolve()), load_ui=False, use_scripts=False)
    bpy.context.scene.frame_set(0)
    Path(out_glb).parent.mkdir(parents=True, exist_ok=True)
    preserve_keys = bool(motion_names) and all(bpy.data.actions.get(name) and bpy.data.actions[name].get('ruojing_motion_bake') for name in motion_names)
    bpy.ops.export_scene.gltf(filepath=str(Path(out_glb).resolve()), export_format="GLB", export_extras=True,
        export_animations=True, export_skins=True, export_morph=True, export_materials="EXPORT",
        export_force_sampling=not preserve_keys, export_animation_mode="ACTIONS", export_def_bones=False,
        export_optimize_animation_size=False, export_try_sparse_sk=False)
    return dict(glb=out_glb, source=path)


def main(args):
    op = args["operation"]
    if op == "quadruped_walk":
        import runpy
        worker = runpy.run_path(str(Path(__file__).with_name("quadruped_worker.py")))
        emit(worker["run"](args, globals()))
    elif op == "motion_bake":
        import runpy
        worker = runpy.run_path(str(Path(__file__).with_name("motion_worker.py")))
        emit(worker["run"](args, globals()))
    elif op in {"character_adjust", "character_validate", "character_parts_check"}:
        import runpy
        worker = runpy.run_path(str(Path(__file__).with_name("character_worker.py")))
        emit(worker["run"](args, globals()))
    elif op in {"blockout_build", "blockout_fit"}:
        import runpy
        worker = runpy.run_path(str(Path(__file__).with_name("blockout_worker.py")))
        emit(worker["run"](args, globals()))
    elif op == "model":
        emit(build_model(args["spec"], args["out_blend"], args["out_glb"]))
    elif op == "avatar_source":
        emit(avatar_source(args["path"], args["out_glb"], args.get('motion_names')))
    elif op == "views":
        emit(views(args["path"], args["out_dir"], args.get("px", 512), args.get("names")))
    elif op == "inspect":
        emit(inspect(args["path"], args.get("out_glb")))
    elif op == "delivery_inspect":
        emit(delivery_inspect(args["path"]))
    elif op == "merge_clips":
        emit(merge_clips(args["paths"], args["clips"], args["out_glb"]))
    elif op == "sprites":
        emit(sprites(args["path"], args["out_png"], args["clips"], args["view"], args["frame_height"], args["fps"],
                     args["style"]))
    elif op == "contact_sheet":
        emit(contact_sheet(args["png"], args["out_png"], args["frame_width"], args["frame_height"], args["rows"],
                           args["columns"]))
    else:
        raise ValueError("unknown operation " + op)
