"""Apply the workbench's world-space part and height edits to a static GLB."""
import hashlib
import math

from .glb_measurement import Geometry, IDENTITY, local_matrix, multiply, validate_glb
from .gltf import GLBError, write_glb


def _pivot(bounds):
    low, high = bounds["min_m"], bounds["max_m"]
    return [(low[0] + high[0]) / 2, low[1], (low[2] + high[2]) / 2]


def _cross(left, right):
    return [left[1]*right[2] - left[2]*right[1], left[2]*right[0] - left[0]*right[2], left[0]*right[1] - left[1]*right[0]]


def _dot(left, right):
    return sum(value * other for value, other in zip(left, right))


def _transform(node, parent, factor, shift):
    axes = [parent[start:start+3] for start in (0, 4, 8)]
    dual = [_cross(axes[1], axes[2]), _cross(axes[2], axes[0]), _cross(axes[0], axes[1])]
    determinant = _dot(axes[0], dual[0])
    if not determinant:
        raise GLBError("所选部件的父节点具有不可逆的缩放")
    delta = [shift[axis] + (factor - 1) * parent[12 + axis] for axis in range(3)]
    translation = [_dot(normal, delta) / determinant for normal in dual]
    transform = (factor, 0, 0, 0, 0, factor, 0, 0, 0, 0, factor, 0, *translation, 1)
    matrix = multiply(transform, local_matrix(node))
    for field in ("translation", "rotation", "scale"):
        node.pop(field, None)
    node["matrix"] = matrix


def adjust_static_glb(source, target, *, part_names, scale, offset, height_m, expected_sha256=None):
    snapshot = source.read_bytes()
    if expected_sha256 is not None and hashlib.sha256(snapshot).hexdigest() != expected_sha256:
        raise GLBError("编辑来源在读取期间已改变，请重新登记")
    geometry = Geometry(snapshot)
    del snapshot
    doc = geometry.doc
    if doc.get("skins") or doc.get("animations"):
        raise GLBError("网页比例写回需要静态 GLB，请回到绑骨或添加动作前的产物")
    active = geometry.active_nodes()
    nodes = doc["nodes"]
    if any("EXT_mesh_gpu_instancing" in nodes[index].get("extensions", {}) for index in active):
        raise GLBError("请先展开网格实例再调整比例")
    parts = {f"node:{index}": index for index in active if "mesh" in nodes[index]
             or isinstance(nodes[index].get("extras"), dict) and nodes[index]["extras"].get("ruojing_part") in ("Head", "Body")}
    if not set(part_names) <= parts.keys():
        raise GLBError("预览部件与当前 GLB 不一致，请重新打开比例编辑")
    if part_names:
        selected = {parts[name] for name in part_names}
        descendants, pending = set(), list(selected)
        while pending:
            index = pending.pop()
            if index not in descendants:
                descendants.add(index)
                pending.extend(nodes[index].get("children", []))
        pivot = _pivot(geometry.measure(descendants))
        shift = [move + (1 - scale) * center for center, move in zip(pivot, offset)]
        for index in selected:
            parent = geometry.parents.get(index)
            if parent not in descendants:
                _transform(nodes[index], geometry.world.get(parent, IDENTITY), scale, shift)
        geometry.world.clear()
        for index in active:
            geometry.world_matrix(index, set())
    bounds = geometry.measure(active)
    height = bounds["dimensions_m"][1]
    if height <= 0 or not math.isfinite(height):
        raise GLBError("模型高度无效，请检查 Y 向上与实际顶点")
    factor = height_m / height
    shift = [-factor * center for center in _pivot(bounds)]
    for index in active:
        if index not in geometry.parents:
            _transform(nodes[index], IDENTITY, factor, shift)
    target.write_bytes(write_glb(doc, geometry.binary))
    report = validate_glb(target, height_m, "proportions")
    if report["status"] != "passed":
        raise GLBError("比例产物检查未通过：" + "；".join(c["detail"] for c in report["checks"] if c["status"] != "passed"))
    return dict(validation=report)
