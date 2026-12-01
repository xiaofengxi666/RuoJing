"""Editable mesh parts in a static GLB, with IDs that travel with the file."""
import math
import re

from .glb_measurement import Geometry, local_matrix, multiply
from .gltf import GLBError, write_glb

PART_ID = "ruojing_part_id"
PART_ROLE = "ruojing_part_role"
PART_COVERS = "ruojing_part_covers"
ROLES = ("unassigned", "body", "head", "hair", "inner", "outer", "socks", "shoes", "accessory")
PART_PATTERN = r"^node:[0-9]{1,15}$"


def _mesh_nodes(model):
    doc = model.doc
    if doc.get("skins") or doc.get("animations") or any("skin" in node for node in doc.get("nodes", [])):
        raise GLBError("分件装配需要绑骨和添加动作之前的静态 GLB")
    if any(image.get("uri") and not image["uri"].startswith("data:") for image in doc.get("images", [])):
        raise GLBError("请导出贴图内嵌的 GLB")
    nodes = doc.get("nodes", [])
    active = model.active_nodes()
    if any("EXT_mesh_gpu_instancing" in nodes[i].get("extensions", {}) for i in active):
        raise GLBError("请先在建模工具中展开网格实例")
    indices = [i for i in active if "mesh" in nodes[i]]
    if len(indices) < 2:
        raise GLBError("模型至少需要两个独立网格节点，请先在建模工具中分件")
    return indices


def _extras(node):
    value = node.get("extras")
    return value if isinstance(value, dict) else {}


def _part_rows(nodes, indices):
    return [dict(id=nodes[i]["extras"][PART_ID], node=i, name=str(nodes[i].get("name") or f"部件 {i + 1}")[:120],
                 role=nodes[i]["extras"][PART_ROLE], covers=nodes[i]["extras"].get(PART_COVERS)) for i in indices]


def _check_layers(parts):
    links = {p["id"]: p["covers"] for p in parts}
    checked = set()
    for start in links:
        seen, edge = set(), start
        while edge is not None and edge not in checked:
            if edge in seen or edge not in links:
                raise GLBError("覆盖部件必须存在，且覆盖关系不能形成循环")
            seen.add(edge)
            edge = links[edge]
        checked.update(seen)


def _existing_id(node):
    value = _extras(node).get(PART_ID)
    return value if isinstance(value, str) and re.fullmatch(PART_PATTERN, value) else None


def prepare_parts(data):
    model = Geometry(data)
    indices = _mesh_nodes(model)
    nodes = model.doc["nodes"]
    reserved = {part_id for i in indices if (part_id := _existing_id(nodes[i]))}
    seen, next_id = set(), len(nodes)
    prepared = []
    for i in indices:
        node = nodes[i]
        extras = _extras(node).copy()
        part_id = _existing_id(node)
        if part_id in seen or part_id is None:
            part_id = f"node:{i}"
            while part_id in reserved or part_id in seen:
                part_id = f"node:{next_id}"
                next_id += 1
        seen.add(part_id)
        extras[PART_ID] = part_id
        if extras.get(PART_ROLE) not in ROLES:
            extras[PART_ROLE] = "unassigned"
        if node.get("children"):
            # Move the mesh payload to a leaf so dressing an outer part can't move a nested inner part.
            part = {key: node.pop(key) for key in ("mesh", "weights") if key in node}
            part["name"] = node.get("name") or f"部件 {i + 1}"
            leaf = len(nodes)
            node["children"].append(leaf)
            for key in (PART_ID, PART_ROLE, PART_COVERS):
                _extras(node).pop(key, None)
            nodes.append(part)
            node, i = part, leaf
        node["extras"] = extras
        prepared.append(i)
    for i in prepared:
        extras = nodes[i]["extras"]
        if not isinstance(extras.get(PART_COVERS), str) or extras[PART_COVERS] not in seen:
            extras.pop(PART_COVERS, None)
    parts = _part_rows(nodes, prepared)
    _check_layers(parts)
    return write_glb(model.doc, model.binary), parts


def _rotation(degrees):
    x, y, z = (math.radians(value) / 2 for value in degrees)
    cx, cy, cz = (math.cos(value) for value in (x, y, z))
    sx, sy, sz = (math.sin(value) for value in (x, y, z))
    return [sx*cy*cz + cx*sy*sz, cx*sy*cz - sx*cy*sz, cx*cy*sz + sx*sy*cz, cx*cy*cz - sx*sy*sz]


def update_parts(data, changes):
    model = Geometry(data)
    indices = _mesh_nodes(model)
    nodes = model.doc["nodes"]
    parts = {part["id"]: part for part in _part_rows(nodes, indices)}
    if len(parts) != len(indices) or len(set(c.id for c in changes)) != len(changes):
        raise GLBError("部件记录有重复，请重新打开装配")
    for change in changes:
        part = parts.get(change.id)
        if part is None:
            raise GLBError("部件与当前 GLB 不匹配，请重新打开装配")
        node = nodes[part["node"]]
        node["extras"][PART_ROLE] = change.role
        if change.covers is None:
            node["extras"].pop(PART_COVERS, None)
        else:
            node["extras"][PART_COVERS] = change.covers
        edit = change.transform
        if edit is None:
            continue
        if "body" in (part["role"], change.role) or node.get("children"):
            raise GLBError("素体和带子节点的部件不能在本次装配中变换")
        original = local_matrix(node)
        delta = local_matrix(dict(rotation=_rotation(edit.rotation), scale=[edit.scale]*3))
        result = list(multiply(delta, original))
        result[12:15] = [position + shift for position, shift in zip(original[12:15], edit.offset)]
        for key in ("translation", "rotation", "scale"):
            node.pop(key, None)
        node["matrix"] = result
    rows = _part_rows(nodes, indices)
    _check_layers(rows)
    return write_glb(model.doc, model.binary), rows
