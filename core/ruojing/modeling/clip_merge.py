"""Merge embedded animation tracks onto the first GLB without re-exporting its meshes."""
import copy
import math
import struct

from .glb_measurement import Geometry, IDENTITY, local_matrix
from .gltf import GLBError, write_glb


def _rig(geometry):
    active = set(geometry.active_nodes())
    nodes = geometry.doc["nodes"]
    skins = {nodes[index]["skin"] for index in active if "mesh" in nodes[index] and "skin" in nodes[index]}
    if len(skins) != 1:
        raise GLBError("动作合并需要当前场景有且只有一套蒙皮骨架")
    skin = geometry.entry("skins", skins.pop())
    joints = skin["joints"]
    matrices = geometry.accessor(skin["inverseBindMatrices"]) if "inverseBindMatrices" in skin else [IDENTITY] * len(joints)
    if not joints or len(joints) != len(matrices) or any(len(matrix) != 16 for matrix in matrices):
        raise GLBError("骨架缺少关节或逆绑定矩阵不完整")
    names = {}
    for index, matrix in zip(joints, matrices):
        name = geometry.entry("nodes", index).get("name")
        if not isinstance(name, str) or not name.strip() or name in names or index not in active:
            raise GLBError("骨骼必须在当前场景中且名称非空、唯一，无法安全对齐动作")
        names[name] = (index, matrix)
    return names


def _same(left, right):
    return all(math.isclose(a, b, abs_tol=1e-5, rel_tol=1e-5) for a, b in zip(left, right))


def _align(base, base_rig, source):
    rig = _rig(source)
    if rig.keys() != base_rig.keys():
        raise GLBError("骨骼名称不匹配，不能合并不同骨架的动作")
    mapping, reverse = {}, {}
    for name, (src, bind) in rig.items():
        dest, expected = base_rig[name]
        if not _same(bind, expected):
            raise GLBError(f"骨骼 {name} 的逆绑定矩阵不匹配")
        while src is not None and dest is not None:
            if src in mapping or dest in reverse:
                if mapping.get(src) != dest or reverse.get(dest) != src:
                    raise GLBError(f"骨骼 {name} 的父子层级不匹配")
                break
            if not _same(local_matrix(source.doc["nodes"][src]), local_matrix(base.doc["nodes"][dest])):
                raise GLBError(f"骨骼 {name} 的静止变换不匹配")
            mapping[src], reverse[dest] = dest, src
            src, dest = source.parents.get(src), base.parents.get(dest)
        else:
            if src is not None or dest is not None:
                raise GLBError(f"骨骼 {name} 的父子层级不匹配")
    return mapping


def _append_tracks(base, binary, source, mapping, names, *, first):
    accessors, views = {}, {}

    def copy_view(index):
        if index not in views:
            data, view = source.view(index)
            if view.get("extensions"):
                raise GLBError("不支持带扩展的动作缓冲区，请先解压动作数据")
            binary.extend(b"\0" * (-len(binary) % 4))
            views[index] = len(base.doc["bufferViews"])
            base.doc["bufferViews"].append({**view, "buffer": 0, "byteOffset": len(binary)})
            binary.extend(data)
        return views[index]

    def copy_accessor(index):
        if first:
            return index
        if index not in accessors:
            item = copy.deepcopy(source.entry("accessors", index))
            if item.get("extensions"):
                raise GLBError("不支持带扩展的动作 accessor")
            locations = [item]
            if "sparse" in item:
                locations.extend(item["sparse"][key] for key in ("indices", "values"))
            for location in locations:
                if "bufferView" in location:
                    location["bufferView"] = copy_view(location["bufferView"])
            accessors[index] = len(base.doc["accessors"])
            base.doc["accessors"].append(item)
        return accessors[index]

    clips = source.clips()
    if not clips:
        raise GLBError("返回的文件没有动作剪辑")
    for original, clip in zip(source.doc["animations"], clips):
        name = clip["name"]
        if not name or name in names or not clip["channels"] or clip["duration"] <= 0:
            raise GLBError(f"动作名称重复、为空或没有有效关键帧：{name}")
        names.add(name)
        animation = original if first else copy.deepcopy(original)
        targets = set()
        for channel in animation["channels"]:
            target = channel["target"]
            if target.get("extensions") or target["path"] == "weights" or target["node"] not in mapping:
                raise GLBError(f"{name} 包含无法对齐的非骨架动作通道")
            target["node"] = mapping[target["node"]]
            key = (target["node"], target["path"])
            if key in targets:
                raise GLBError(f"{name} 重复驱动同一节点属性")
            targets.add(key)
        for sampler in animation["samplers"]:
            time_id = sampler["input"]
            if source.entry("accessors", time_id)["componentType"] != 5126:
                raise GLBError("动作时间必须是浮点秒数")
            times = source.accessor(time_id)
            sampler["input"], sampler["output"] = copy_accessor(time_id), copy_accessor(sampler["output"])
            base.doc["accessors"][sampler["input"]].update(min=list(times[0]), max=list(times[-1]))
        if not first:
            base.doc["animations"].append(animation)


def merge_clips(files: list[bytes]) -> bytes:
    """Keep the first mesh, materials, textures and skin; align subsequent skeletal clips by name."""
    if len(files) < 2:
        raise GLBError("合并至少需要两份动作文件")
    try:
        base = Geometry(files[0])
        rig = _rig(base)
        binary = bytearray(base.buffers[0])
        base.doc["buffers"][0].pop("uri", None)
        if any(not image.get("uri", "data:").startswith("data:") for image in base.doc.get("images", [])):
            raise GLBError("基础模型包含外部贴图，请先内嵌资源")
        names = set()
        for index, data in enumerate(files):
            source = Geometry(data) if index else base
            _append_tracks(base, binary, source, _align(base, rig, source), names, first=index == 0)
        base.doc["buffers"][0]["byteLength"] = len(binary)
        return write_glb(base.doc, bytes(binary))
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, RecursionError, OverflowError, struct.error) as error:
        raise GLBError(f"合并动作失败：{error}") from error


def replace_clip(model: bytes, donor: bytes, name: str) -> bytes:
    """Replace only the named skeletal animation, preserving its index and the mesh."""
    try:
        base, source = Geometry(model), Geometry(donor)
        matches = [i for i, anim in enumerate(base.doc["animations"]) if anim.get("name") == name]
        clips = [anim for anim in source.doc["animations"] if anim.get("name") == name]
        if len(matches) != 1 or len(clips) != 1:
            raise GLBError(f"两个模型都须有唯一的 {name} 动作")
        source.doc["animations"] = clips
        mapping = _align(base, _rig(base), source)
        binary = bytearray(base.buffers[0])
        _append_tracks(base, binary, source, mapping, set(), first=False)
        base.doc["animations"][matches[0]] = base.doc["animations"].pop()
        base.doc["buffers"][0].pop("uri", None)
        base.doc["buffers"][0]["byteLength"] = len(binary)
        return write_glb(base.doc, bytes(binary))
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, RecursionError, OverflowError, struct.error) as error:
        raise GLBError(f"替换动作失败：{error}") from error
