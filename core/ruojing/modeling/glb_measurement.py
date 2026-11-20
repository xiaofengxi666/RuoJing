"""Offline measurements of embedded glTF data. Never trusts accessor bounds or executes tools."""
import base64
import io
import math
import struct

from PIL import Image

from .gltf import read_glb
from .validation import audit_glb

IDENTITY = (1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1., 0., 0., 0., 0., 1.)
COMPONENTS = {5120: ("b", 127), 5121: ("B", 255), 5122: ("h", 32767), 5123: ("H", 65535), 5125: ("I", 4294967295), 5126: ("f", 1)}
WIDTHS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
KNOWN_EXTENSIONS = {"KHR_materials_unlit", "KHR_materials_emissive_strength", "KHR_materials_clearcoat",
    "KHR_materials_ior", "KHR_materials_specular", "KHR_materials_transmission", "KHR_materials_volume",
    "KHR_materials_sheen", "KHR_materials_anisotropy", "KHR_materials_iridescence", "KHR_texture_transform",
    "KHR_mesh_quantization", "KHR_lights_punctual", "EXT_texture_webp", "KHR_texture_basisu",
    "VRMC_vrm", "VRMC_materials_mtoon", "VRMC_springBone", "VRMC_node_constraint"}


class Unmeasurable(ValueError):
    """Valid data needs a decoder that this offline reader does not provide."""


def multiply(a, b):
    return tuple(sum(a[k * 4 + r] * b[c * 4 + k] for k in range(4)) for c in range(4) for r in range(4))


def point(matrix, vertex):
    return tuple(sum(matrix[c * 4 + r] * vertex[c] for c in range(3)) + matrix[12 + r] for r in range(3))


def local_matrix(node):
    if "matrix" in node:
        result = tuple(node["matrix"])
        if len(result) != 16:
            raise ValueError("节点矩阵必须有 16 个数值")
    else:
        x, y, z, w = node.get("rotation", [0, 0, 0, 1])
        if abs(x*x + y*y + z*z + w*w - 1) > .001:
            raise ValueError("节点旋转四元数未归一化")
        sx, sy, sz = node.get("scale", [1, 1, 1])
        tx, ty, tz = node.get("translation", [0, 0, 0])
        result = ((1-2*(y*y+z*z))*sx, 2*(x*y+z*w)*sx, 2*(x*z-y*w)*sx, 0,
                  2*(x*y-z*w)*sy, (1-2*(x*x+z*z))*sy, 2*(y*z+x*w)*sy, 0,
                  2*(x*z+y*w)*sz, 2*(y*z-x*w)*sz, (1-2*(x*x+y*y))*sz, 0, tx, ty, tz, 1)
    if any(not math.isfinite(v) for v in result) or any(abs(result[i]) > 1e-8 for i in (3, 7, 11)) or abs(result[15] - 1) > 1e-8:
        raise ValueError("节点包含无效的仿射变换")
    return result


class Geometry:
    def __init__(self, data):
        self.doc, binary = read_glb(data)
        self.binary = binary
        for field in ("buffers", "bufferViews", "accessors", "nodes", "meshes", "skins", "materials", "textures", "images", "animations", "scenes"):
            entries = self.doc.get(field, [])
            if not isinstance(entries, list) or any(not isinstance(entry, dict) for entry in entries):
                raise ValueError(field + " 必须是对象数组")
        self.buffers = []
        for index, buffer in enumerate(self.doc.get("buffers", [])):
            uri = buffer.get("uri")
            if uri:
                if not uri.startswith("data:") or ";base64," not in uri:
                    raise ValueError("模型依赖外部缓冲区，请导出贴图内嵌的 GLB")
                blob = base64.b64decode(uri.split(",", 1)[1], validate=True)
            else:
                if index != 0 or binary is None:
                    raise ValueError("缺少内嵌缓冲区")
                blob = binary
            size = buffer["byteLength"]
            if not isinstance(size, int) or size < 0 or size > len(blob):
                raise ValueError("缓冲区长度超出文件")
            self.buffers.append(blob[:size])
        self.cache = {}
        self.world, self.parents = {}, {}
        nodes = self.doc.get("nodes", [])
        for parent, node in enumerate(nodes):
            if "mesh" in node:
                self.entry("meshes", node["mesh"])
            if "skin" in node:
                self.entry("skins", node["skin"])
            for child in node.get("children", []):
                if not isinstance(child, int) or not 0 <= child < len(nodes) or child in self.parents:
                    raise ValueError("节点层级包含无效子节点或多个父节点")
                self.parents[child] = parent
        for index in range(len(nodes)):
            self.world_matrix(index, set())

    def entry(self, field, index):
        entries = self.doc.get(field, [])
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(entries):
            raise ValueError(field + " 包含越界或无效索引")
        return entries[index]

    def world_matrix(self, index, visiting):
        if index in visiting:
            raise ValueError("节点层级存在循环")
        if index not in self.world:
            parent = self.parents.get(index)
            self.world[index] = multiply(self.world_matrix(parent, visiting | {index}) if parent is not None else IDENTITY,
                                         local_matrix(self.doc["nodes"][index]))
        return self.world[index]

    def view(self, index):
        if not isinstance(index, int) or index < 0:
            raise ValueError("无效 bufferView 索引")
        view = self.entry("bufferViews", index)
        if "EXT_meshopt_compression" in view.get("extensions", {}):
            raise Unmeasurable("Meshopt 数据需要 three.js 或 Blender 解码后测量")
        buffer_id = view.get("buffer", 0)
        self.entry("buffers", buffer_id)
        blob = self.buffers[buffer_id]
        start, size = view.get("byteOffset", 0), view["byteLength"]
        if start < 0 or size < 0 or start + size > len(blob):
            raise ValueError("bufferView 超出缓冲区边界")
        return blob[start:start + size], view

    def rows(self, view_id, offset, count, component, width, *, packed=False):
        blob, view = self.view(view_id)
        fmt = "<" + COMPONENTS[component][0] * width
        size = struct.calcsize(fmt)
        stride = size if packed else view.get("byteStride", size)
        if count < 0 or offset < 0 or stride < size or offset + max(0, count-1)*stride + (size if count else 0) > len(blob):
            raise ValueError("accessor 超出 bufferView 边界")
        return [struct.unpack_from(fmt, blob, offset + i*stride) for i in range(count)]

    def accessor(self, index):
        if not isinstance(index, int) or index < 0:
            raise ValueError("无效 accessor 索引")
        if index in self.cache:
            return self.cache[index]
        a = self.entry("accessors", index)
        count, component, width = a["count"], a["componentType"], WIDTHS[a["type"]]
        if count < 0 or count > 10_000_000:
            raise ValueError("accessor 顶点或关键帧数量超出检查上限")
        rows = self.rows(a["bufferView"], a.get("byteOffset", 0), count, component, width) if "bufferView" in a else [(0,)*width] * count
        if sparse := a.get("sparse"):
            n, indices, values = sparse["count"], sparse["indices"], sparse["values"]
            if n < 1 or n > count or indices["componentType"] not in {5121, 5123, 5125}:
                raise ValueError("无效 sparse accessor")
            ids = self.rows(indices["bufferView"], indices.get("byteOffset", 0), n, indices["componentType"], 1, packed=True)
            replacements = self.rows(values["bufferView"], values.get("byteOffset", 0), n, component, width, packed=True)
            previous = -1
            for (i,), row in zip(ids, replacements):
                if not previous < i < count:
                    raise ValueError("sparse 索引越界或没有严格递增")
                rows[i] = row
                previous = i
        if a.get("normalized") and component != 5126:
            maximum = COMPONENTS[component][1]
            rows = [tuple(max(-1, v / maximum) for v in row) for row in rows]
        if any(not math.isfinite(v) for row in rows for v in row):
            raise ValueError("模型顶点、权重或关键帧包含非有限数值")
        self.cache[index] = rows
        return rows

    def active_nodes(self):
        nodes = self.doc.get("nodes", [])
        scenes = self.doc.get("scenes", [])
        roots = self.entry("scenes", self.doc.get("scene", 0)).get("nodes", []) if scenes else [i for i in range(len(nodes)) if i not in self.parents]
        pending, active = list(roots), set()
        while pending:
            index = pending.pop()
            if not isinstance(index, int) or not 0 <= index < len(nodes) or index in active:
                raise ValueError("场景包含重复或无效节点")
            active.add(index)
            pending.extend(nodes[index].get("children", []))
        return sorted(active)

    def measure(self, node_indices=None):
        low, high = [math.inf]*3, [-math.inf]*3
        vertices = triangles = skinned = unweighted = 0
        materials, uv_missing = set(), []
        for index in self.active_nodes() if node_indices is None else node_indices:
            node = self.doc["nodes"][index]
            if "mesh" not in node:
                continue
            mesh = self.doc["meshes"][node["mesh"]]
            skin = self.doc["skins"][node["skin"]] if "skin" in node else None
            joints = skin["joints"] if skin else []
            for joint in joints:
                self.entry("nodes", joint)
            if skin and not joints:
                raise ValueError("蒙皮没有关节")
            ibms = self.accessor(skin["inverseBindMatrices"]) if skin and "inverseBindMatrices" in skin else [IDENTITY]*len(joints)
            if len(ibms) != len(joints) or any(len(m) != 16 for m in ibms):
                raise ValueError("逆绑定矩阵数量或类型与骨架不一致")
            joint_matrices = [multiply(self.world[j], matrix) for j, matrix in zip(joints, ibms)]
            for primitive in mesh["primitives"]:
                if not isinstance(primitive, dict):
                    raise ValueError("网格 primitives 必须包含对象")
                if "KHR_draco_mesh_compression" in primitive.get("extensions", {}):
                    raise Unmeasurable("Draco 压缩顶点无法由纯 Python 读取，请交给 three.js / Blender 解码后测量")
                attrs = primitive["attributes"]
                positions = self.accessor(attrs["POSITION"])
                if not positions or any(len(row) != 3 for row in positions):
                    raise ValueError("缺少有效的三维网格顶点")
                vertices += len(positions)
                ids = self.accessor(primitive["indices"]) if "indices" in primitive else [(i,) for i in range(len(positions))]
                if any(len(row) != 1 or int(row[0]) != row[0] or not 0 <= row[0] < len(positions) for row in ids):
                    raise ValueError("网格索引超出顶点范围")
                mode = primitive.get("mode", 4)
                if mode not in {4, 5, 6}:
                    raise ValueError("角色网格必须包含三角面")
                if mode == 4 and len(ids) % 3:
                    raise ValueError("三角面索引数不是 3 的倍数")
                triangles += len(ids)//3 if mode == 4 else max(0, len(ids)-2)
                morph_weights = node.get("weights", mesh.get("weights", []))
                for weight, target in zip(morph_weights, primitive.get("targets", [])):
                    if weight and "POSITION" in target:
                        deltas = self.accessor(target["POSITION"])
                        if len(deltas) != len(positions):
                            raise ValueError("形态键顶点数不一致")
                        positions = [tuple(v + weight*d for v, d in zip(p, delta)) for p, delta in zip(positions, deltas)]
                if "material" in primitive:
                    material_id = primitive["material"]
                    material = self.entry("materials", material_id)
                    materials.add(material_id)
                    pending = [material]
                    while pending:
                        value = pending.pop()
                        if isinstance(value, dict):
                            for key, item in value.items():
                                if key.endswith("Texture") and isinstance(item, dict) and "index" in item:
                                    texture = self.entry("textures", item["index"])
                                    image = texture.get("extensions", {}).get("KHR_texture_basisu", {}).get("source", texture.get("extensions", {}).get("EXT_texture_webp", {}).get("source", texture.get("source")))
                                    self.entry("images", image)
                                    coord = item.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord", item.get("texCoord", 0))
                                    if "TEXCOORD_" + str(coord) not in attrs:
                                        uv_missing.append(node.get("name", str(index)))
                                    elif len(self.accessor(attrs["TEXCOORD_" + str(coord)])) != len(positions):
                                        raise ValueError("UV 与网格顶点数不一致")
                                pending.append(item)
                sets = []
                if skin:
                    skinned += 1
                    for key in sorted(attrs):
                        if key.startswith("JOINTS_"):
                            js = self.accessor(attrs[key])
                            ws = self.accessor(attrs["WEIGHTS_" + key[7:]])
                            if len(js) != len(positions) or len(ws) != len(positions) or any(len(j) != 4 or len(w) != 4 for j, w in zip(js, ws)):
                                raise ValueError("蒙皮权重与顶点数量或类型不匹配")
                            sets.append((js, ws))
                for vertex, position in enumerate(positions):
                    if skin:
                        influences = [(j, w) for js, ws in sets for j, w in zip(js[vertex], ws[vertex])]
                        if any(w < 0 or int(j) != j or not 0 <= j < len(joints) for j, w in influences):
                            raise ValueError("蒙皮包含负权重或越界关节")
                        total = sum(w for _, w in influences)
                        if total <= 1e-6:
                            unweighted += 1
                            transformed = point(self.world[index], position)
                        else:
                            if abs(total - 1) > .02:
                                raise ValueError("蒙皮权重未归一化")
                            transformed = tuple(sum(point(joint_matrices[int(j)], position)[axis]*w/total for j, w in influences if w) for axis in range(3))
                    else:
                        transformed = point(self.world[index], position)
                    if any(not math.isfinite(v) for v in transformed):
                        raise ValueError("变换后的顶点坐标无效")
                    for axis, value in enumerate(transformed):
                        low[axis], high[axis] = min(low[axis], value), max(high[axis], value)
        if not vertices or not triangles:
            raise ValueError("当前场景没有可显示的三角网格")
        return dict(min_m=low, max_m=high, dimensions_m=[b-a for a, b in zip(low, high)], vertices=vertices,
                    triangles=triangles, materials=len(materials), skinned_meshes=skinned, unweighted_vertices=unweighted, uv_missing=uv_missing)

    def textures(self):
        result = []
        for image in self.doc.get("images", []):
            if "bufferView" in image:
                blob = self.view(image["bufferView"])[0]
            elif image.get("uri", "").startswith("data:") and ";base64," in image["uri"]:
                blob = base64.b64decode(image["uri"].split(",", 1)[1], validate=True)
            else:
                raise ValueError("贴图未内嵌或缺少图片数据")
            if image.get("mimeType") == "image/ktx2":
                if blob[:12] != b"\xabKTX 20\xbb\r\n\x1a\n" or len(blob) < 80:
                    raise ValueError("KTX2 贴图头无效")
                width, height = struct.unpack_from("<II", blob, 20)
                if not width or not height:
                    raise ValueError("KTX2 贴图尺寸无效")
            else:
                with Image.open(io.BytesIO(blob)) as picture:
                    width, height = picture.size
                    picture.verify()
            result.append(dict(name=image.get("name", ""), size=[width, height], packed=True, available=True))
        return result

    def clips(self):
        clips = []
        for animation in self.doc.get("animations", []):
            samplers, channels = animation.get("samplers", []), animation.get("channels", [])
            if any(not isinstance(items, list) or any(not isinstance(item, dict) for item in items)
                   for items in (samplers, channels)):
                raise ValueError("动作 samplers / channels 必须是对象数组")
            duration = 0.
            for channel in channels:
                index = channel["sampler"]
                if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(samplers):
                    raise ValueError("动作 sampler 索引无效")
                sampler = samplers[index]
                times, values = self.accessor(sampler["input"]), self.accessor(sampler["output"])
                target = channel["target"]
                node = self.entry("nodes", target["node"])
                if target["path"] not in {"translation", "rotation", "scale", "weights"}:
                    raise ValueError("动作包含无效通道")
                if not times or any(len(t) != 1 or t[0] < 0 for t in times) or any(a[0] >= b[0] for a, b in zip(times, times[1:])):
                    raise ValueError("动作关键帧时间为空、为负或未严格递增")
                interpolation = sampler.get("interpolation", "LINEAR")
                if interpolation not in {"LINEAR", "STEP", "CUBICSPLINE"}:
                    raise ValueError("动作插值类型无效")
                width = len(self.doc["meshes"][node["mesh"]]["primitives"][0].get("targets", [])) if target["path"] == "weights" else 1
                if not width or len(values) != len(times)*(3 if interpolation == "CUBICSPLINE" else 1)*width:
                    raise ValueError("动作关键帧输出数量不匹配")
                expected = {"translation": 3, "scale": 3, "rotation": 4, "weights": 1}[target["path"]]
                if any(len(row) != expected for row in values):
                    raise ValueError("动作关键帧输出类型不匹配")
                if target["path"] == "rotation":
                    quaternions = values[1::3] if interpolation == "CUBICSPLINE" else values
                    if any(abs(sum(v*v for v in row)-1) > .02 for row in quaternions):
                        raise ValueError("动作旋转包含未归一化四元数")
                duration = max(duration, times[-1][0])
            clips.append(dict(name=animation.get("name", ""), duration=duration, channels=len(animation.get("channels", []))))
        return clips


def validate_glb(path, height_m, stage):
    checks, warnings = [], []
    layers = dict(visual=dict(status="manual", scope="需在工作台播放动作、检查外观并逐项人工确认"),
                  tool=dict(status="not_applicable", scope="此来源不要求 Blender 工程深检查"))
    def check(key, title, passed, detail, layer):
        checks.append(dict(id=key, title=title, status="passed" if passed else "failed", detail=detail, layer=layer))
    audit = audit_glb(path)
    container = audit["checks"]["glb_container"]["status"] == "passed"
    check("glb_container", "GLB 文件结构", container, "已核对 GLB 2.0 容器及长度" if container else str(audit["errors"]), "structure")
    unknown_extensions = set(audit.get("unverified_extensions", [])) - KNOWN_EXTENSIONS - {"KHR_draco_mesh_compression", "EXT_meshopt_compression"}
    dependencies = audit["checks"]["external_assets"]
    check("external_assets", "内嵌资源", dependencies["status"] != "failed" and not audit["errors"] and not unknown_extensions and container,
          "不访问外部地址；已检查标准 buffer / image 引用及已知扩展" if not unknown_extensions else "无法核对自定义扩展依赖：" + ", ".join(sorted(unknown_extensions)), "structure")
    result = dict(checks=checks, warnings=warnings, layers=layers, scope="纯 Python 读取真实顶点和权重，米制、Y 向上；蒙皮按静止姿态测量，不采样动态画面，不替代外观与引擎验收")
    if container:
        try:
            geometry = Geometry(path.read_bytes())
            model = geometry.measure()
            result["model"], result["textures"] = model, geometry.textures()
            check("mesh", "实际网格", True, f"{model['vertices']} 顶点，{model['triangles']} 三角面，{model['materials']} 材质", "measurement")
            check("textures", "贴图与 UV", not model["uv_missing"], f"{len(result['textures'])} 张内嵌贴图；缺少 UV 的网格 {len(model['uv_missing'])}", "measurement")
            if stage in {"proportions", "rigging", "animation", "avatar"}:
                height = model["dimensions_m"][1]
                check("height", "目标身高", abs(height-height_m) <= max(.02, height_m*.02), f"实测 {height:.3f} m，目标 {height_m:.3f} m；请核对米制与 Y 向上（常见错误为 100 倍尺寸或 Z 向上）", "measurement")
                check("ground", "脚底与原点", abs(model["min_m"][1]) <= .025, f"静止姿态最低点 Y={model['min_m'][1]:.3f} m，容差 0.025 m", "measurement")
            if stage in {"rigging", "animation", "avatar"}:
                clips = geometry.clips()
                result["model"]["clips"] = clips
                check("weights", "骨架与顶点权重", model["skinned_meshes"] > 0 and model["unweighted_vertices"] == 0,
                      f"{model['skinned_meshes']} 个蒙皮网格，{model['unweighted_vertices']} 个无有效权重顶点", "measurement")
                for name in ("idle", "walk"):
                    matches = [c for c in clips if c["name"] == name and c["duration"] > 0 and c["channels"]]
                    check("motion_" + name, name + " 动作数据", len(matches) == 1, "实际读取时间和通道数据；播放与关节外观仍需人工检查" if len(matches) == 1 else "需要唯一、有效的 " + name + " 剪辑", "structure")
            if model["triangles"] > 60000:
                warnings.append("模型超过 60,000 三角面，移动端使用前建议制作 LOD")
            if any(max(t["size"]) > 4096 for t in result["textures"]):
                warnings.append("存在超过 4K 的贴图，建议按目标平台压缩")
        except (Unmeasurable, RecursionError) as error:
            checks.append(dict(id="geometry", title="几何测量", status="unknown", detail=str(error), layer="measurement"))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError, OSError, struct.error, OverflowError) as error:
            check("geometry", "几何与动作数据", False, str(error)[:500], "measurement")
    for layer, scope in (("structure", "容器、内嵌资源、实际动作采样器"), ("measurement", "实际顶点、静止姿态蒙皮、身高、脚底、三角面、贴图与 UV")):
        states = [c["status"] for c in checks if c.get("layer") == layer]
        layers[layer] = dict(status="failed" if "failed" in states else "unknown" if not states or "unknown" in states else "passed", scope=scope)
    states = [layers[key]["status"] for key in ("structure", "measurement")]
    result["status"] = "failed" if "failed" in states else "unknown" if "unknown" in states else "passed"
    return result
