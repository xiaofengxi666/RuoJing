"""VRM 1.0 export from real skinned GLB data; preserve geometry, UVs and embedded textures."""
import copy
import math
import struct
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .gltf import read_glb, write_glb

REQUIRED_BONES = ["hips", "spine", "head", "leftUpperLeg", "leftLowerLeg", "leftFoot",
                  "rightUpperLeg", "rightLowerLeg", "rightFoot", "leftUpperArm", "leftLowerArm",
                  "leftHand", "rightUpperArm", "rightLowerArm", "rightHand"]
BONES = REQUIRED_BONES + ["chest", "upperChest", "neck", "leftShoulder", "rightShoulder", "leftToes", "rightToes", "leftEye", "rightEye", "jaw"] + [
    f"{side}{finger}{segment}" for side in ("left", "right") for finger in ("Thumb", "Index", "Middle", "Ring", "Little")
    for segment in (("Metacarpal", "Proximal", "Distal") if finger == "Thumb" else ("Proximal", "Intermediate", "Distal"))]
PRESETS = {"happy", "angry", "sad", "relaxed", "surprised", "aa", "ih", "ou", "ee", "oh", "blink", "blinkLeft", "blinkRight", "lookUp", "lookDown", "lookLeft", "lookRight"}


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, allow_inf_nan=False)


class AvatarMeta(Strict):
    name: str = Field(min_length=1, max_length=100)
    authors: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(min_length=1, max_length=10)
    avatar_permission: Literal["onlyAuthor", "onlySeparatelyLicensedPerson", "everyone"] = "onlyAuthor"
    commercial_usage: Literal["personalNonProfit", "personalProfit", "corporation"] = "personalNonProfit"
    allow_redistribution: bool = False
    modification: Literal["prohibited", "allowModification", "allowModificationRedistribution"] = "prohibited"
    copyright_information: str = Field(default="", max_length=2000)
    third_party_licenses: str = Field(default="", max_length=4000)


class ExpressionBind(Strict):
    preset: str = Field(min_length=1, max_length=40)
    node: str = Field(min_length=1, max_length=200)
    target: str = Field(min_length=1, max_length=200)
    weight: float = Field(default=1, gt=0, le=1)


class Collider(Strict):
    node: str = Field(min_length=1, max_length=200)
    offset: tuple[float, float, float] = (0, 0, 0)
    radius: float = Field(gt=0, le=2)


class Spring(Strict):
    name: str = Field(min_length=1, max_length=100)
    joints: list[str] = Field(min_length=2, max_length=32)
    stiffness: float = Field(default=1, ge=0, le=10)
    gravity_power: float = Field(default=.2, ge=0, le=10)
    drag_force: float = Field(default=.4, ge=0, le=1)
    hit_radius: float = Field(default=.015, ge=0, le=.5)
    colliders: list[int] = Field(default_factory=list, max_length=32)


class LookAtRange(Strict):
    input_max: float = Field(default=90, gt=0, le=180)
    output_scale: float = Field(default=10, ge=0, le=180)


class LookAtConfig(Strict):
    type: Literal['bone', 'expression'] = 'bone'
    offset_from_head: tuple[float, float, float] = (0, 0, 0)
    horizontal_inner: LookAtRange = Field(default_factory=LookAtRange)
    horizontal_outer: LookAtRange = Field(default_factory=LookAtRange)
    vertical_down: LookAtRange = Field(default_factory=LookAtRange)
    vertical_up: LookAtRange = Field(default_factory=LookAtRange)


LOOK_RANGES = dict(horizontal_inner='rangeMapHorizontalInner', horizontal_outer='rangeMapHorizontalOuter',
                   vertical_down='rangeMapVerticalDown', vertical_up='rangeMapVerticalUp')


class AvatarConfig(Strict):
    humanoid: dict[str, str] = Field(min_length=15, max_length=55)
    expressions: list[ExpressionBind] = Field(min_length=2, max_length=100)
    springs: list[Spring] = Field(default_factory=list, max_length=64)
    colliders: list[Collider] = Field(default_factory=list, max_length=64)
    physics_required: bool = True
    toon_shading: float = Field(default=.9, ge=0, le=1)
    outline_width: float = Field(default=.002, ge=0, le=.02)
    look_at: LookAtConfig | None = None


def meta_document(meta: AvatarMeta):
    return dict(name=meta.name, version="1.0", authors=meta.authors, licenseUrl="https://vrm.dev/licenses/1.0/",
        avatarPermission=meta.avatar_permission, commercialUsage=meta.commercial_usage,
        allowRedistribution=meta.allow_redistribution, modification=meta.modification,
        copyrightInformation=meta.copyright_information, thirdPartyLicenses=meta.third_party_licenses, creditNotation="required")


def accessor_values(doc, binary, index):
    """Read standard embedded accessors. Compressed/sparse data must first be exported by Blender."""
    a = doc["accessors"][index]
    if "sparse" in a or "bufferView" not in a:
        raise ValueError("请从 Blender 导出未压缩、非稀疏 GLB 后再检查")
    v = doc["bufferViews"][a["bufferView"]]
    kinds = {5120: "b", 5121: "B", 5122: "h", 5123: "H", 5125: "I", 5126: "f"}
    widths = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}
    fmt = "<" + kinds[a["componentType"]] * widths[a["type"]]
    size = struct.calcsize(fmt)
    start, stride = v.get("byteOffset", 0) + a.get("byteOffset", 0), v.get("byteStride", size)
    if v.get("buffer", 0) != 0 or not binary or stride < size or start + max(0, a["count"] - 1) * stride + size > len(binary):
        raise ValueError("GLB 的内嵌数据不完整")
    values = [struct.unpack_from(fmt, binary, start + i * stride) for i in range(a["count"])]
    if a.get("normalized") and a["componentType"] in {5121, 5123}:
        maximum = 255 if a["componentType"] == 5121 else 65535
        values = [tuple(n / maximum for n in row) for row in values]
    if any(not math.isfinite(n) for row in values for n in row):
        raise ValueError("模型数据含有无效数值")
    return values


def inspect_avatar(data):
    doc, binary = read_glb(data)
    nodes, meshes = doc.get("nodes", []), doc.get("meshes", [])
    names = [n.get("name", "") for n in nodes]
    if any(not name or names.count(name) > 1 for name in names):
        raise ValueError("请在 Blender 为所有导出节点设置唯一名称，再导出 GLB")
    if not meshes or any(b.get("uri") for b in doc.get("buffers", [])) or any(i.get("uri") for i in doc.get("images", [])):
        raise ValueError("VRM 需要包含网格和全部内嵌贴图的 GLB")
    joints = {j for s in doc.get("skins", []) for j in s["joints"]}
    weighted, morphs, vertices = set(), [], 0
    for ni, node in enumerate(nodes):
        if "mesh" not in node:
            continue
        mesh = meshes[node["mesh"]]
        targets = mesh.get("extras", {}).get("targetNames", [])
        skin = doc["skins"][node["skin"]] if "skin" in node else None
        effective = set()
        for primitive in mesh["primitives"]:
            attrs = primitive["attributes"]
            count = len(accessor_values(doc, binary, attrs["POSITION"]))
            vertices += count
            if skin:
                if not {"JOINTS_0", "WEIGHTS_0"} <= attrs.keys():
                    raise ValueError(f"{names[ni]} 缺少蒙皮权重")
                js = accessor_values(doc, binary, attrs["JOINTS_0"])
                ws = accessor_values(doc, binary, attrs["WEIGHTS_0"])
                if len(js) != count or len(ws) != count:
                    raise ValueError("骨骼索引与权重数量不一致")
                for jrow, wrow in zip(js, ws):
                    if not .98 <= sum(wrow) <= 1.02 or any(w < 0 for w in wrow):
                        raise ValueError("模型有未归一化的蒙皮权重，请先修正")
                    for j, w in zip(jrow, wrow):
                        if w > 1e-5:
                            weighted.add(skin["joints"][j])
            for ti, target in enumerate(primitive.get("targets", [])):
                if "POSITION" in target:
                    deltas = accessor_values(doc, binary, target["POSITION"])
                    if len(deltas) != count:
                        raise ValueError("形态键与原网格顶点数量不一致")
                    if any(abs(n) > 1e-7 for row in deltas for n in row):
                        effective.add(ti)
        morphs.extend(dict(node=names[ni], target=target, index=i, effective=i in effective) for i, target in enumerate(targets))
    if not weighted:
        raise ValueError("需要已有真实蒙皮权重的角色模型")
    return dict(nodes=names, bones=[names[j] for j in sorted(joints)], weighted_bones=[names[j] for j in sorted(weighted)],
                suggested_humanoid={b: b for b in BONES if b in names and names.index(b) in joints},
                morphs=morphs, materials=[m.get("name", f"材质 {i + 1}") for i, m in enumerate(doc.get("materials", []))],
                vertices=vertices, textures=len(doc.get("images", [])))


def export_avatar(data, meta: AvatarMeta, config: AvatarConfig):
    report = inspect_avatar(data)
    doc, binary = read_glb(data)
    doc = copy.deepcopy(doc)
    nodes, names = doc["nodes"], report["nodes"]
    lookup = {name: i for i, name in enumerate(names)}
    parents = {child: i for i, n in enumerate(nodes) for child in n.get("children", [])}
    def descendant(child, ancestor):
        visited = set()
        while child in parents and child not in visited:
            visited.add(child); child = parents[child]
            if child == ancestor:
                return True
        return False
    def node_id(name):
        if name not in lookup:
            raise ValueError("找不到节点：" + name)
        return lookup[name]
    if not all(a.strip() and len(a) <= 100 for a in meta.authors):
        raise ValueError("请填写实际作者名称")
    if set(config.humanoid) - set(BONES) or set(REQUIRED_BONES) - set(config.humanoid):
        raise ValueError("人形骨架映射缺少必需骨骼或包含未知部位")
    if len(set(config.humanoid.values())) != len(config.humanoid):
        raise ValueError("每个人形部位必须对应不同骨骼")
    human = {bone: {"node": node_id(name)} for bone, name in config.humanoid.items()}
    if any(name not in report["bones"] for name in config.humanoid.values()):
        raise ValueError("人形映射必须指向模型的真实蒙皮骨骼")
    ancestry = {"spine": "hips", "head": "spine", **{f"{s}{c}": f"{s}{p}" for s in ("left", "right") for c, p in
        (("LowerArm", "UpperArm"), ("Hand", "LowerArm"), ("LowerLeg", "UpperLeg"), ("Foot", "LowerLeg"))},
        "leftUpperLeg": "hips", "rightUpperLeg": "hips", "leftUpperArm": "spine", "rightUpperArm": "spine"}
    if any(not descendant(human[c]["node"], human[p]["node"]) for c, p in ancestry.items()):
        raise ValueError("人形骨架的父子关系不符合 VRM 要求")
    expressions = {}
    for bind in config.expressions:
        match = next((m for m in report["morphs"] if m["node"] == bind.node and m["target"] == bind.target and m["effective"]), None)
        if bind.preset not in PRESETS or not match:
            raise ValueError(f"表情 {bind.preset} 必须绑定真实且有顶点变化的形态键：{bind.node}/{bind.target}")
        expressions.setdefault(bind.preset, {"morphTargetBinds": [], "isBinary": False})["morphTargetBinds"].append(
            dict(node=node_id(bind.node), index=match["index"], weight=bind.weight))
    if not {"blink", "aa"} <= expressions.keys():
        raise ValueError("至少需要 blink（眨眼）和 aa（张嘴）两个可用表情")
    if config.look_at:
        if config.look_at.type == 'bone' and not {'leftEye', 'rightEye'} <= human.keys():
            raise ValueError('骨骼视线需要真实的 leftEye / rightEye 眼部骨骼映射')
        if config.look_at.type == 'expression' and not {'lookUp', 'lookDown', 'lookLeft', 'lookRight'} <= expressions.keys():
            raise ValueError('表情视线需要 lookUp / lookDown / lookLeft / lookRight 四个实际形态键绑定')
    if config.physics_required and not config.springs:
        raise ValueError("已要求摆动物理，请先创建实际摆动骨骼、权重并配置链条")
    colliders = [dict(node=node_id(c.node), shape=dict(sphere=dict(offset=list(c.offset), radius=c.radius))) for c in config.colliders]
    springs, used = [], set()
    for spring in config.springs:
        chain = [node_id(n) for n in spring.joints]
        if len(set(chain)) != len(chain) or used.intersection(chain[:-1]) or any(i in {h["node"] for h in human.values()} for i in chain):
            raise ValueError("摆动链不能重复或覆盖人形主骨架")
        if any(parents.get(c) != p for p, c in zip(chain, chain[1:])):
            raise ValueError("摆动链必须按直接父骨骼到子骨骼排列")
        for child in chain[1:]:
            offset = nodes[child].get("matrix", [])[12:15] if "matrix" in nodes[child] else nodes[child].get("translation", [0, 0, 0])
            if len(offset) != 3 or not all(math.isfinite(v) for v in offset) or math.dist(offset, [0, 0, 0]) < 1e-5:
                raise ValueError("摆动链相邻关节必须有非零距离")
        if not any(n in report["weighted_bones"] for n in spring.joints[:-1]):
            raise ValueError("摆动骨骼尚未对任何顶点赋予有效权重")
        if any(i < 0 or i >= len(colliders) for i in spring.colliders):
            raise ValueError("摆动链引用的碰撞体不存在")
        used.update(chain[:-1])
        springs.append(dict(name=spring.name, joints=[dict(node=i, stiffness=spring.stiffness,
            gravityPower=spring.gravity_power, gravityDir=[0, -1, 0], dragForce=spring.drag_force,
            hitRadius=spring.hit_radius) for i in chain], colliderGroups=spring.colliders))
    materials = doc.get("materials", [])
    if not materials:
        raise ValueError("请先设置角色材质")
    for material in materials:
        pbr = material.get("pbrMetallicRoughness", {})
        toon = dict(specVersion="1.0", shadeColorFactor=pbr.get("baseColorFactor", [1, 1, 1, 1])[:3],
                    shadingToonyFactor=config.toon_shading, giEqualizationFactor=.9,
                    outlineWidthMode="worldCoordinates" if config.outline_width else "none",
                    outlineWidthFactor=config.outline_width, outlineColorFactor=[.05, .04, .06])
        if "baseColorTexture" in pbr:
            toon["shadeMultiplyTexture"] = copy.deepcopy(pbr["baseColorTexture"])
        material.setdefault("extensions", {}).update(VRMC_materials_mtoon=toon, KHR_materials_unlit={})
    extensions = doc.setdefault("extensions", {})
    extensions["VRMC_vrm"] = dict(specVersion="1.0", meta=meta_document(meta), humanoid=dict(humanBones=human), expressions=dict(preset=expressions))
    if config.look_at:
        extensions['VRMC_vrm']['lookAt'] = dict(type=config.look_at.type, offsetFromHeadBone=list(config.look_at.offset_from_head),
            **{schema: dict(inputMaxValue=getattr(config.look_at, key).input_max, outputScale=getattr(config.look_at, key).output_scale)
               for key, schema in LOOK_RANGES.items()})
    extensions["VRMC_springBone"] = dict(specVersion="1.0", colliders=colliders,
        colliderGroups=[dict(name=f"碰撞体 {i + 1}", colliders=[i]) for i in range(len(colliders))], springs=springs)
    doc["extensionsUsed"] = list(dict.fromkeys([*doc.get("extensionsUsed", []), "VRMC_vrm", "VRMC_springBone", "VRMC_materials_mtoon", "KHR_materials_unlit"]))
    report.update(humanoid_bones=len(human), expressions=list(expressions), spring_chains=len(springs), colliders=len(colliders),
                  mtoon_materials=len(materials), physics_required=config.physics_required, look_at=bool(config.look_at),
                  limits=["结构检查不替代外观、表情与物理实际播放验收", "导出 VRM 1.0、球形碰撞体和形态键表情；VRMA 动作由动作库单独管理"])
    return write_glb(doc, binary), report


def validate_avatar(data):
    """Revalidate imported VRM semantics through the same exporter, using its actual bindings."""
    doc, _ = read_glb(data)
    vrm = doc.get("extensions", {}).get("VRMC_vrm", {})
    if vrm.get("specVersion") != "1.0":
        raise ValueError("需要 VRM 1.0 文件")
    names = [n.get("name", "") for n in doc.get("nodes", [])]
    meta = vrm.get("meta", {})
    skin = doc.get("extensions", {}).get("VRMC_springBone", {})
    colliders = skin.get("colliders", [])
    groups = skin.get("colliderGroups", [])
    if skin and skin.get("specVersion") != "1.0":
        raise ValueError("需要 VRMC_springBone 1.0 设置")
    # Inspect every imported joint, not just the values copied into the export profile.
    # Validation never rewrites the imported artifact or treats regenerated defaults as evidence.
    for spring in skin.get("springs", []):
        for joint in spring["joints"]:
            Spring(name="检查关节", joints=["parent", "child"], stiffness=joint.get("stiffness", 1),
                gravity_power=joint.get("gravityPower", 0), drag_force=joint.get("dragForce", .5), hit_radius=joint.get("hitRadius", 0))
            direction = joint.get("gravityDir", [0, -1, 0])
            if len(direction) != 3 or not all(math.isfinite(v) for v in direction) or abs(math.dist(direction, [0, 0, 0]) - 1) > .001:
                raise ValueError("摆动关节的重力方向必须为单位向量")
        if "center" in spring and not 0 <= spring["center"] < len(names):
            raise ValueError("摆动链的中心节点不存在")
    binds = []
    for preset, expression in vrm.get("expressions", {}).get("preset", {}).items():
        for bind in expression.get("morphTargetBinds", []):
            node = doc["nodes"][bind["node"]]
            target = doc["meshes"][node["mesh"]]["extras"]["targetNames"][bind["index"]]
            binds.append(dict(preset=preset, node=names[bind["node"]], target=target, weight=bind["weight"]))
    look = vrm.get('lookAt')
    look_at = LookAtConfig(type=look['type'], offset_from_head=look.get('offsetFromHeadBone', [0, 0, 0]),
        **{key: dict(input_max=look[schema]['inputMaxValue'], output_scale=look[schema]['outputScale']) for key, schema in LOOK_RANGES.items()}) if look else None
    config = AvatarConfig(humanoid={b: names[v["node"]] for b, v in vrm.get("humanoid", {}).get("humanBones", {}).items()}, look_at=look_at,
        expressions=binds, physics_required=bool(skin.get("springs")),
        colliders=[dict(node=names[c["node"]], **c["shape"]["sphere"]) for c in colliders],
        springs=[dict(name=s.get("name") or f"摆动链 {i + 1}", joints=[names[j["node"]] for j in s["joints"]],
            stiffness=s["joints"][0].get("stiffness", 1), gravity_power=s["joints"][0].get("gravityPower", 0),
            drag_force=s["joints"][0].get("dragForce", .5), hit_radius=s["joints"][0].get("hitRadius", 0),
            colliders=list({c for gi in s.get("colliderGroups", []) for c in groups[gi]["colliders"]})) for i, s in enumerate(skin.get("springs", []))])
    for material in doc.get("materials", []):
        extensions = material.get("extensions", {})
        toon = extensions.get("VRMC_materials_mtoon", {})
        if toon.get("specVersion") != "1.0" or "KHR_materials_unlit" not in extensions:
            raise ValueError("全部交付材质必须包含 MToon 1.0 与 unlit 设置")
        for key in ("shadingToonyFactor", "giEqualizationFactor"):
            value = toon.get(key, .9)
            if not math.isfinite(value) or not 0 <= value <= 1:
                raise ValueError("MToon 材质参数超出有效范围")
        width = toon.get("outlineWidthFactor", 0)
        if not math.isfinite(width) or width < 0:
            raise ValueError("MToon 轮廓宽度无效")
    _, report = export_avatar(data, AvatarMeta(name=meta.get("name", ""), authors=meta.get("authors", [])), config)
    return report
