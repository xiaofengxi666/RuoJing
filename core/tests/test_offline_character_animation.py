import asyncio
import copy
import io
import json
import struct

import pytest
from PIL import Image

from ruojing.modeling import gltf, web_capture
from ruojing.modeling.clip_merge import merge_clips
from ruojing.modeling.glb_measurement import Geometry
from ruojing.providers import model3d
from test_character_routes import character_glb
from test_rigging import FakeRigger, rigging


def clip_file(name, *, reorder=False):
    doc, raw = gltf.read_glb(character_glb())
    binary = bytearray(raw)
    def append(data):
        binary.extend(bytes(-len(binary) % 4))
        doc["bufferViews"].append(dict(buffer=0, byteOffset=len(binary), byteLength=len(data)))
        binary.extend(data)
        return len(doc["bufferViews"]) - 1

    points = [-.3, 0, -.2, .25, .1, .08, -.05, 1.7, .25]
    struct.pack_into("<9f", binary, 0, *points)
    doc["accessors"][0].update(min=[-.3, 0, -.2], max=[.25, 1.7, .25])
    doc["animations"] = doc["animations"][:1]
    anim = doc["animations"][0]
    anim["name"] = name
    sampler = anim["samplers"][0]
    pose_view = doc["bufferViews"][doc["accessors"][sampler["output"]]["bufferView"]]
    struct.pack_into("<8f", binary, pose_view["byteOffset"], 0, 0, 0, 1, .6, 0, 0, .8)
    if name != "idle":
        output = len(doc["accessors"])
        doc["accessors"].append(dict(bufferView=append(struct.pack("<6f", 0, 0, 0, 0, 0, 1)),
                                     componentType=5126, count=2, type="VEC3"))
        anim["samplers"].append(dict(input=sampler["input"], output=output))
        anim["channels"].append(dict(sampler=1, target=dict(node=0, path="translation")))
    texture = io.BytesIO()
    Image.new("RGB", (4, 4), (255, 96, 32)).save(texture, "PNG")
    doc["images"] = [dict(bufferView=append(texture.getvalue()), mimeType="image/png")]
    doc["textures"] = [dict(source=0)]
    doc["materials"] = [dict(doubleSided=True, pbrMetallicRoughness=dict(baseColorTexture=dict(index=0), metallicFactor=0))]
    primitive = doc["meshes"][0]["primitives"][0]
    primitive["material"] = 0
    primitive["attributes"]["TEXCOORD_0"] = len(doc["accessors"])
    doc["accessors"].append(dict(bufferView=append(bytes(24)), componentType=5126, count=3, type="VEC2"))
    if reorder:
        doc["nodes"].reverse()
        doc["skins"][0]["joints"] = [1]
        for channel in anim["channels"]:
            channel["target"]["node"] = 1
    doc["buffers"][0]["byteLength"] = len(binary)
    return gltf.write_glb(doc, bytes(binary))


def test_merge_aligns_reordered_nodes_preserves_mesh_texture_and_shared_samplers():
    idle, walk = clip_file("idle"), clip_file("walk", reorder=True)
    merged = Geometry(merge_clips([idle, walk]))
    base = Geometry(idle)
    assert merged.buffers[0].startswith(base.buffers[0])
    for field in ("nodes", "skins", "meshes", "materials", "images"):
        assert merged.doc[field] == base.doc[field]
    assert merged.clips() == [dict(name="idle", channels=1, duration=1), dict(name="walk", channels=2, duration=1)]
    assert merged.textures() == base.textures()
    walk = merged.doc["animations"][1]
    assert all(channel["target"]["node"] == 0 for channel in walk["channels"])
    first, second = walk["samplers"]
    assert first["input"] == second["input"] != base.doc["animations"][0]["samplers"][0]["input"]
    assert merged.accessor(second["output"])[-1] == (0, 0, 1)


@pytest.mark.parametrize(("mutation", "message"), [("name", "骨骼名称"), ("parent", "层级"), ("rest", "静止"),
    ("duplicate", "重复"), ("channel", "非骨架"), ("buffer", "边界"), ("joint", "唯一")])
def test_invalid_second_clip_cannot_register_model(rigging, monkeypatch, mutation, message):
    svc, pid, add_model = rigging
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    hero = add_model()
    doc, raw = gltf.read_glb(clip_file("walk"))
    if mutation == "name":
        doc["nodes"][0]["name"] = "unrelated"
    elif mutation == "parent":
        doc["nodes"].append(dict(children=[0]))
        doc["scenes"][0]["nodes"] = [1, 2]
    elif mutation == "rest":
        doc["nodes"][0]["translation"] = [1, 0, 0]
    elif mutation == "channel":
        doc["animations"][0]["channels"][0]["target"]["node"] = 1
    elif mutation == "buffer":
        doc["bufferViews"][3]["byteLength"] += 900
    elif mutation == "joint":
        doc["skins"][0]["joints"].append(0)
    second = "idle" if mutation == "duplicate" else "walk"
    FakeRigger.files = [model3d.AnimationFile(clip_file("idle"), ["idle"]), model3d.AnimationFile(gltf.write_glb(doc, raw), [second])]
    folder = svc.storage.asset_path(pid, hero).parent
    before = set(folder.iterdir())
    with pytest.raises(model3d.Model3DError, match=message):
        asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle", "walk"]))
    assert set(folder.iterdir()) == before and len(svc.storage.list_assets(pid)) == 1


def test_sparse_animation_accessors_are_relocated():
    doc, raw = gltf.read_glb(clip_file("walk"))
    binary = bytearray(raw)
    src_accessor = doc["animations"][0]["samplers"][1]["output"]
    sparse = copy.deepcopy(doc["accessors"][src_accessor])
    view = sparse.pop("bufferView")
    doc["bufferViews"].append(dict(buffer=0, byteOffset=len(binary), byteLength=1))
    sparse["sparse"] = dict(count=1, indices=dict(componentType=5121, bufferView=len(doc["bufferViews"])-1),
                            values=dict(bufferView=view, byteOffset=12))
    binary.append(1)
    doc["buffers"][0]["byteLength"] = len(binary)
    doc["accessors"][src_accessor] = sparse
    merged = Geometry(merge_clips([clip_file("idle"), gltf.write_glb(doc, bytes(binary))]))
    index = merged.doc["animations"][1]["samplers"][1]["output"]
    assert merged.accessor(index) == [(0, 0, 0), (0, 0, 1)]


def test_real_browser_renders_merged_clips_and_embedded_material_without_blender(rigging, monkeypatch, tmp_path):
    svc, pid, add_model = rigging
    browser = svc.engines["web"].browser()
    if not browser:
        pytest.skip("local Chromium not installed")
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    monkeypatch.setattr(svc.blender, "call", lambda *args, **kwargs: pytest.fail("unexpected Blender call"))
    FakeRigger.files = [model3d.AnimationFile(clip_file(name, reorder=index > 0), [name]) for index, name in enumerate(("idle", "walk", "death"))]
    asset = asyncio.run(svc.rig_and_animate(pid, add_model()["id"], motions=["idle", "walk", "death"]))
    model = svc.storage.asset_path(pid, asset)
    rendered = asyncio.run(svc._model_render("views", path=model, out_dir=tmp_path / "views", px=96))
    assert set(rendered["render_manifest"]["views"]) == set(web_capture.VIEWS)
    for name in web_capture.VIEWS:
        with Image.open(rendered["views"][name]) as image:
            assert image.size == (96, 96) and len(image.getcolors(96*96)) > 1
    imported = add_model(data=model.read_bytes())
    sprites = asyncio.run(svc.render_sprites(pid, imported["id"], view="side", frame_height=64, fps=4, style="pixel"))
    assert sprites["source"] == "threejs" and not sprites["meta"]["issues"]
    sheet = sprites["meta"]["sheet"]
    idle, walk, death = sheet["animations"]
    assert idle["frames"] == walk["frames"] == 4 and death["frames"] == 5
    assert walk["advance_px"] == pytest.approx(sheet["pixels_per_meter"], abs=.1)
    assert len(sheet["render_manifest"]["frames"]) == 13 and death["loop"] is False
    checks = sheet["render_manifest"]["motion_checks"]
    assert [(check["row"], check["samples"], check["edges"]) for check in checks] == [(0, 4, 3), (1, 4, 3), (2, 5, 3)]
    assert all(signal["kind"] == "floor" for check in checks for peak in check["peaks"] for signal in peak["signals"])
    assert 0 < sheet["anchor"][0] < sheet["frame_width"] and 0 < sheet["anchor"][1] <= 64
    png = svc.storage.asset_path(pid, sprites)
    assert json.loads(png.with_suffix(".json").read_bytes()) == sheet
    with Image.open(png) as image:
        width = sheet["frame_width"]
        assert image.size == (5 * width, 192)
        assert set(image.getchannel("A").tobytes()) == {0, 255}
        assert image.crop((0, 0, width, 64)).tobytes() != image.crop((3*width, 0, 4*width, 64)).tobytes()
        assert image.crop((4*width, 0, 5*width, 64)).getbbox() is None


def test_browser_motion_check_keeps_exaggerated_end_pose_reviewable(rigging, monkeypatch):
    svc, pid, add_model = rigging
    if not svc.engines["web"].browser():
        pytest.skip("local Chromium not installed")
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    doc, raw = gltf.read_glb(clip_file("death"))
    animation = doc["animations"][0]
    animation["channels"][1]["target"]["path"] = "scale"
    output = doc["accessors"][animation["samplers"][1]["output"]]
    binary = bytearray(raw)
    struct.pack_into("<6f", binary, doc["bufferViews"][output["bufferView"]]["byteOffset"], 1, 1, 1, 2, 2, 2)
    source = gltf.write_glb(doc, bytes(binary))
    model = add_model(data=source)
    sprites = asyncio.run(svc.render_sprites(pid, model["id"], view="front", frame_height=64, fps=4))
    sheet = sprites["meta"]["sheet"]
    check, = sheet["render_manifest"]["motion_checks"]
    peak = next(item for item in check["peaks"] if {"kind": "stretch", "bone": "hips"} in item["signals"])
    assert (peak["column"], peak["time_seconds"], peak["stretched"], peak["p99"]) == (4, 1, 3, 2)
    assert "第 1 行第 5 格" in web_capture.motion_review_hints(sheet)
    assert not any(issue["hard"] for issue in sprites["meta"]["issues"])
    assert svc.storage.asset_path(pid, model).read_bytes() == source


def test_render_rejects_external_dependencies_before_starting_browser(tmp_path):
    doc, raw = gltf.read_glb(clip_file("idle"))
    doc["images"] = [dict(uri="external.png")]
    model = tmp_path / "input.glb"
    model.write_bytes(gltf.write_glb(doc, raw))
    with pytest.raises(ValueError, match="外部资源"):
        asyncio.run(web_capture.render("not-a-browser", "views", path=model, out_dir=tmp_path / "views"))
    assert not (tmp_path / "views").exists()
