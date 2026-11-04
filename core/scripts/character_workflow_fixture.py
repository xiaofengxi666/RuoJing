"""Explicitly synthetic files for isolated workflow tests, not production character assets."""
import copy
import struct

from ruojing.modeling.gltf import read_glb, write_glb
from scripts.serve_canvas_creation_acceptance import fixture_glb


def skinned_fixture():
    doc, raw = read_glb(fixture_glb())
    binary = bytearray(raw)

    def accessor(values, fmt, component, shape):
        binary.extend(b"\0" * (-len(binary) % 4))
        start = len(binary)
        binary.extend(struct.pack("<" + fmt * len(values), *values))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=start, byteLength=len(binary) - start))
        doc["accessors"].append(dict(bufferView=len(doc["bufferViews"]) - 1, componentType=component, count=24, type=shape))
        return len(doc["accessors"]) - 1

    joints = accessor([0, 0, 0, 0] * 24, "H", 5123, "VEC4")
    weights = accessor([1., 0., 0., 0.] * 24, "f", 5126, "VEC4")
    joint = len(doc["nodes"])
    meshes = []
    for node in doc["nodes"]:
        if "mesh" in node:
            mesh = copy.deepcopy(doc["meshes"][node["mesh"]])
            attributes = mesh["primitives"][0]["attributes"]
            positions = doc["accessors"][attributes["POSITION"]]
            offset = doc["bufferViews"][positions["bufferView"]].get("byteOffset", 0)
            values = struct.unpack_from("<72f", raw, offset)
            translation, scale = node.pop("translation"), node.pop("scale")
            values = [value * scale[i % 3] + translation[i % 3] for i, value in enumerate(values)]
            position = accessor(values, "f", 5126, "VEC3")
            doc["accessors"][position].update(min=[min(values[i::3]) for i in range(3)], max=[max(values[i::3]) for i in range(3)])
            attributes.update(POSITION=position, JOINTS_0=joints, WEIGHTS_0=weights)
            node["mesh"] = len(meshes)
            meshes.append(mesh)
            node["skin"] = 0
    doc["meshes"] = meshes
    doc["nodes"].append(dict(name="Synthetic test joint"))
    doc["nodes"][0]["children"].append(joint)
    doc["skins"] = [dict(joints=[joint], skeleton=joint)]
    doc["animations"] = [copy.deepcopy(doc["animations"][0]) for _ in range(2)]
    for animation, name in zip(doc["animations"], ("idle", "walk")):
        animation["name"] = name
        animation["channels"][0]["target"]["node"] = joint
    doc["buffers"][0]["byteLength"] = len(binary)
    return write_glb(doc, bytes(binary))
