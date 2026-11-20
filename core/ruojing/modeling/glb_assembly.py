"""Compose two static, embedded glTF scenes without re-encoding meshes or images."""
from .glb_measurement import Geometry, validate_glb
from .gltf import GLBError, write_glb
from .validation import audit_glb

TABLES = ("nodes", "meshes", "cameras", "accessors", "bufferViews", "materials", "textures", "images", "samplers")
EXTENSIONS = {"KHR_mesh_quantization", "KHR_texture_transform", "EXT_texture_webp", "KHR_texture_basisu",
              "KHR_materials_unlit", "KHR_materials_emissive_strength", "KHR_materials_clearcoat", "KHR_materials_ior",
              "KHR_materials_specular", "KHR_materials_transmission", "KHR_materials_volume", "KHR_materials_sheen",
              "KHR_materials_anisotropy", "KHR_materials_iridescence"}


def _append_part(output, binary, path, label, height, origin):
    audit = audit_glb(path)
    if audit["errors"]:
        raise GLBError(audit["errors"][0]["detail"])
    unsupported = set(audit.get("unverified_extensions", [])) - EXTENSIONS
    if unsupported:
        raise GLBError("请将候选导出为标准静态 GLB，暂不能拼装的扩展有 " + ", ".join(sorted(unsupported)))
    geometry = Geometry(path.read_bytes())
    doc = geometry.doc
    if doc.get("skins") or doc.get("animations"):
        raise GLBError("拼装需要绑骨和添加动作前的静态候选")
    bounds = geometry.measure()
    if bounds["dimensions_m"][1] <= 0:
        raise GLBError("候选高度为零，请检查 Y 向上和实际顶点")
    offsets = {key: len(output[key]) for key in TABLES}
    def index(table, value):
        geometry.entry(table, value)
        return offsets[table] + value
    def remap(entry, field, table):
        if field in entry:
            entry[field] = index(table, entry[field])

    buffer_starts = []
    for blob in geometry.buffers:
        binary.extend(bytes(-len(binary) % 4))
        buffer_starts.append(len(binary))
        binary.extend(blob)
    if len(binary) > 200 * 1024 * 1024:
        raise GLBError("拼装模型超过工作流的 200 MB 上限")
    roots = [index("nodes", value) for value in geometry.active_nodes() if value not in geometry.parents]
    for node in doc.get("nodes", []):
        remap(node, "mesh", "meshes")
        remap(node, "camera", "cameras")
        if "children" in node:
            node["children"] = [index("nodes", value) for value in node["children"]]
    for mesh in doc.get("meshes", []):
        for primitive in mesh["primitives"]:
            remap(primitive, "indices", "accessors")
            remap(primitive, "material", "materials")
            for attrs in [primitive["attributes"], *primitive.get("targets", [])]:
                for field in attrs:
                    remap(attrs, field, "accessors")
    for accessor in doc.get("accessors", []):
        remap(accessor, "bufferView", "bufferViews")
        if sparse := accessor.get("sparse"):
            for field in ("indices", "values"):
                remap(sparse[field], "bufferView", "bufferViews")
    for view in doc.get("bufferViews", []):
        geometry.entry("buffers", view["buffer"])
        view["byteOffset"] = buffer_starts[view["buffer"]] + view.get("byteOffset", 0)
        view["buffer"] = 0
    for picture in doc.get("images", []):
        remap(picture, "bufferView", "bufferViews")
    for texture in doc.get("textures", []):
        remap(texture, "source", "images")
        remap(texture, "sampler", "samplers")
        for extension in texture.get("extensions", {}).values():
            remap(extension, "source", "images")
    pending = list(doc.get("materials", []))
    while pending:
        value = pending.pop()
        for key, child in value.items():
            if key != "extras" and isinstance(child, dict):
                if key.endswith("Texture"):
                    remap(child, "index", "textures")
                pending.append(child)
    for key in TABLES:
        output[key].extend(doc.get(key, []))
    for field in ("extensionsUsed", "extensionsRequired"):
        output[field] = sorted(set(output[field]) | set(doc.get(field, [])))
    scale = height / bounds["dimensions_m"][1]
    low, high = bounds["min_m"], bounds["max_m"]
    pivot = [(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2]
    output["scenes"][0]["nodes"].append(len(output["nodes"]))
    output["nodes"].append(dict(name=label, children=roots, extras={"ruojing_part": label}, scale=[scale]*3,
                                translation=[value - scale*center for value, center in zip(origin, pivot)]))


def assemble_glb(parts, target, *, height_m, head_fraction, offset):
    output = {key: [] for key in (*TABLES, "extensionsUsed", "extensionsRequired")}
    output.update(asset={"version": "2.0", "generator": "RuoJing"}, scene=0, scenes=[dict(nodes=[])])
    binary = bytearray()
    body_height = height_m * (1 - head_fraction)
    _append_part(output, binary, parts["body"], "Body", body_height, [0, 0, 0])
    _append_part(output, binary, parts["head"], "Head", height_m * head_fraction, [offset[0], body_height + offset[1], offset[2]])
    output["buffers"] = [dict(byteLength=len(binary))]
    data = write_glb({key: value for key, value in output.items() if value or key == "scene"}, bytes(binary))
    if len(data) > 200 * 1024 * 1024:
        raise GLBError("拼装模型超过工作流的 200 MB 上限")
    target.write_bytes(data)
    report = validate_glb(target, height_m, "materials")
    if report["status"] != "passed":
        raise GLBError("拼装产物检查未通过：" + "；".join(c["detail"] for c in report["checks"] if c["status"] != "passed"))
    return report
