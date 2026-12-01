"""Explicitly synthetic files for isolated workflow tests, not production character assets."""
import copy
import io
import math
import struct

from PIL import Image

from ruojing.modeling.gltf import read_glb, write_glb
from scripts.serve_canvas_creation_acceptance import fixture_glb


def static_part_fixture(slot, variant=0):
    parts = {"head": [2, 3, 8, 9, 10], "body": [1, 4, 5, 6, 7]}[slot]
    doc, raw = read_glb(fixture_glb())
    nodes = [doc["nodes"][index] for index in parts]
    for node in nodes:
        node["name"] = "Shell" if node is nodes[0] else "Detail"
    angle = .12 + .08 * variant
    doc["nodes"] = [dict(name=slot, children=list(range(1, len(nodes) + 1)), translation=[.3, -.2, .1],
                         rotation=[0, math.sin(angle), 0, math.cos(angle)], scale=[1.2, 1, .9]), *nodes]
    del doc["animations"]
    binary = bytearray(raw)
    def view(data):
        binary.extend(bytes(-len(binary) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(binary), byteLength=len(data)))
        binary.extend(data)
        return len(doc["bufferViews"]) - 1

    coords = [0, 0, 1, 0, 1, 1, 0, 1] * 6
    uv = len(doc["accessors"])
    doc["accessors"].append(dict(bufferView=view(struct.pack("<48f", *coords)), componentType=5126, count=24, type="VEC2"))
    for mesh in doc["meshes"]:
        mesh["primitives"][0]["attributes"]["TEXCOORD_0"] = uv
    picture = io.BytesIO()
    color = (255, 218 - variant * 30, 170) if slot == "head" else (135, 210 + variant * 20, 255)
    with Image.new("RGB", (2, 2), color) as image:
        image.save(picture, format="PNG")
    doc["images"] = [dict(name=slot, mimeType="image/png", bufferView=view(picture.getvalue()))]
    doc["samplers"] = [dict(wrapS=33071, wrapT=33071)]
    doc["textures"] = [dict(source=0, sampler=0)]
    doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"] = dict(index=0)
    doc["buffers"][0]["byteLength"] = len(binary)
    return write_glb(doc, bytes(binary))


def layered_fixture():
    """Simple textured shapes with a nested mesh and a sock crossing the shoe rim."""
    doc, binary = read_glb(static_part_fixture("body"))
    doc["nodes"] = [
        dict(name="Role", children=[1, 3, 4, 5]),
        dict(name="Coat", mesh=0, children=[2], translation=[0, .88, 0], scale=[.8, .9, .6]),
        dict(name="Base", mesh=0, scale=[.85, 1.1, .8]),
        dict(name="Long hair", mesh=0, translation=[0, 1.3, -.38], scale=[.5, .8, .24]),
        dict(name="Shoe", mesh=0, translation=[0, .11, 0], scale=[.28, .24, .45]),
        dict(name="Sock", mesh=0, translation=[0, .24, 0], scale=[.18, .35, .3]),
    ]
    return write_glb(doc, binary)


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
