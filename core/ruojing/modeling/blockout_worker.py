"""Blockout scene operations. Runs inside Blender's Python only, dispatched from blender_worker.main.

Coordinates crossing this boundary are glTF / three.js style: metres, Y up. Blender is Z up, and its
glTF exporter maps Blender (x, y, z) to glTF (x, z, -y), so a Y-up point (X, Y, Z) lives at Blender
(X, -Z, Y). Every bounding box returned here is measured from evaluated Blender geometry and converted
back to Y up, so the browser renders exactly what Blender built.
"""
import bpy
from mathutils import Matrix, Vector


def to_blender(point):
    x, y, z = point
    return Vector((x, -z, y))


def to_y_up(lo, hi):
    """Blender Z-up AABB corners -> Y-up AABB [lo, hi]."""
    return ([round(lo.x, 4), round(lo.z, 4), round(-hi.y, 4)],
            [round(hi.x, 4), round(hi.z, 4), round(-lo.y, 4)])


def blockout_material(role):
    colors = {"scenery": (0.26, 0.29, 0.38), "player": (0.038, 0.25, 0.64), "goal": (0.12, 0.43, 0.12),
              "hazard": (0.73, 0.13, 0.11), "interactive": (0.75, 0.37, 0.08)}
    name = "blockout_" + role
    if existing := bpy.data.materials.get(name):
        return existing
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*colors[role], 1)
        bsdf.inputs["Roughness"].default_value = 0.9
    return mat


def build(args, helpers):
    """One cube per planned object; returns each object's measured Y-up bounding box."""
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.scene.unit_settings.system = "METRIC"
    built = []
    for slot in args["slots"]:
        w, h, d = slot["size"]
        x, z = slot["position"]
        bottom = slot.get("elevation", 0.0)
        bpy.ops.mesh.primitive_cube_add(size=1)
        obj = bpy.context.object
        obj.name = slot["id"]
        obj.data.name = slot["id"] + "_mesh"
        obj.scale = (w, d, h)  # Blender X = width, Y = depth, Z = height
        bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
        obj.location = to_blender((x, bottom + h / 2, z))
        role = slot.get("role", "scenery")
        obj.data.materials.append(blockout_material(role))
        obj["ruojing_slot_id"] = slot["id"]
        obj["ruojing_role"] = role
        obj["ruojing_tag"] = slot.get("tag", "")
        obj["ruojing_label"] = slot.get("label", "")
        if slot.get("check_id"):
            obj["ruojing_check_id"] = slot["check_id"]
        built.append((slot, obj))
    measured = []
    for slot, obj in built:
        lo, hi = helpers["bounds"]([obj])
        measured.append(dict(id=slot["id"], bbox=to_y_up(lo, hi)))
    helpers["save"](args["out_blend"])
    bpy.ops.export_scene.gltf(filepath=args["out_glb"], export_format="GLB", export_extras=True)
    return dict(objects=measured, blend=args["out_blend"], glb=args["out_glb"],
                blender_version=bpy.app.version_string)


def fit(args, helpers):
    """Import a library asset, scale it uniformly into the slot box, land it by anchor, export in place."""
    meshes = helpers["load"](args["path"])
    if not meshes:
        raise ValueError("资产没有可渲染的几何体")
    lo, hi = helpers["bounds"](meshes)
    size = hi - lo  # Blender axes: x width, y depth, z height
    (tlo, thi) = args["bbox"]
    target_w, target_h, target_d = thi[0] - tlo[0], thi[1] - tlo[1], thi[2] - tlo[2]
    eps = 1e-6
    scale = min(target_w / max(size.x, eps), target_d / max(size.y, eps), target_h / max(size.z, eps))
    height = size.z * scale
    anchor = args.get("anchor", "floor")
    if anchor == "ceiling":
        bottom = thi[1] - height
    elif anchor == "free":
        bottom = (tlo[1] + thi[1]) / 2 - height / 2
    else:
        bottom = tlo[1]
    target = to_blender(((tlo[0] + thi[0]) / 2, bottom, (tlo[2] + thi[2]) / 2))
    base = Vector(((lo.x + hi.x) / 2, (lo.y + hi.y) / 2, lo.z))
    rotation = Matrix.Rotation(float(args.get("rotation_y", 0.0)), 4, "Z")
    placement = Matrix.Translation(target) @ rotation @ Matrix.Scale(scale, 4) @ Matrix.Translation(-base)
    for ob in [o for o in bpy.context.scene.objects if o.parent is None]:
        ob.matrix_world = placement @ ob.matrix_world
        for key in ("slot_id", "library_asset", "check_id"):
            if args.get(key):
                ob["ruojing_" + key] = args[key]
    bpy.context.view_layer.update()
    flo, fhi = helpers["bounds"](helpers["visible_meshes"]())
    bpy.ops.export_scene.gltf(filepath=args["out_glb"], export_format="GLB", export_apply=True, export_extras=True,
                              export_cameras=False, export_lights=False, use_visible=True)
    return dict(glb=args["out_glb"], scale=round(scale, 5), fitted_bbox=to_y_up(flo, fhi),
                blender_version=bpy.app.version_string)


def run(args, helpers):
    if args["operation"] == "blockout_build":
        return build(args, helpers)
    if args["operation"] == "blockout_fit":
        return fit(args, helpers)
    raise ValueError("unknown blockout operation")
