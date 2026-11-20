import asyncio
import json
import struct
import subprocess
import zlib

import pytest

from pathlib import Path

from ruojing.providers import model3d
from ruojing.storage import FileConflictError
from test_rigging import FIXTURE_SCRIPT, FakeRigger, make_glb, rigging  # noqa: F401 — rigging 是夹具

SHEET = {"format": "ruojing-spritesheet", "version": 1, "image": "hero.png", "frame_width": 48, "frame_height": 96,
         "columns": 4, "anchor": [17.0, 92.0], "pixels_per_meter": 53.9, "view": "side", "style": "pixel",
         "animations": [{"name": "idle", "row": 0, "frames": 4, "duration": 0.375, "loop": True, "advance_px": 0.0,
                         "fps": 12}]}


def png_size(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def png_alpha(path):
    """解出 8 位 RGBA PNG 的 alpha 通道（只为测试，支持五种行过滤器）。"""
    data = path.read_bytes()
    width, height = struct.unpack(">II", data[16:24])
    assert data[24:26] == bytes([8, 6]), "需要 8 位 RGBA"
    raw, offset = b"", 8
    while offset < len(data):
        length, kind = struct.unpack(">I4s", data[offset:offset + 8])
        if kind == b"IDAT":
            raw += data[offset + 8:offset + 8 + length]
        offset += 12 + length
    raw, stride, rows, previous = zlib.decompress(raw), width * 4, [], bytearray(width * 4)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            left = line[i - 4] if i >= 4 else 0
            up, corner = previous[i], previous[i - 4] if i >= 4 else 0
            if kind == 1:
                line[i] = (line[i] + left) & 255
            elif kind == 2:
                line[i] = (line[i] + up) & 255
            elif kind == 3:
                line[i] = (line[i] + (left + up) // 2) & 255
            elif kind == 4:
                p = left + up - corner
                pa, pb, pc = abs(p - left), abs(p - up), abs(p - corner)
                line[i] = (line[i] + (left if pa <= pb and pa <= pc else up if pb <= pc else corner)) & 255
        rows.append(line[3::4])
        previous = line
    return rows


def animated_model(svc, pid, add_model):
    return add_model(meta={"parent_asset_id": "ast_x", "clips": [{"name": "idle", "duration": 1.0, "channels": 3},
                                                                 {"name": "walk", "duration": 1.0, "channels": 3}]})


def test_render_sprites_rejects_models_without_requested_clips(rigging):
    svc, pid, add_model = rigging
    with pytest.raises(ValueError, match="先用 rig_and_animate"):
        asyncio.run(svc.render_sprites(pid, add_model()["id"]))
    with pytest.raises(ValueError, match="没有这些动作：run"):
        asyncio.run(svc.render_sprites(pid, animated_model(svc, pid, add_model)["id"], clips=["idle", "run"]))


def test_render_sprites_with_empty_frames_is_not_stored(rigging, monkeypatch):
    svc, pid, add_model = rigging
    model = animated_model(svc, pid, add_model)
    written = []

    async def fake_call(operation, timeout=600, **arguments):
        written.append(arguments["out_png"])
        open(arguments["out_png"], "wb").write(b"png")
        return {"issues": [{"kind": "empty", "hard": True, "detail": "idle 第 0 帧是空白"}]}

    monkeypatch.setattr(svc.blender, "call", fake_call)
    monkeypatch.setattr(svc.blender, "executable", lambda: "test-blender")
    with pytest.raises(ValueError, match="第 0 帧是空白"):
        asyncio.run(svc.render_sprites(pid, model["id"]))
    assert written and not any(Path(p).exists() for p in written)
    assert len(svc.storage.list_assets(pid)) == 1


def test_spritesheet_import_writes_json_sidecar_as_a_group(rigging):
    svc, pid, _ = rigging
    png = svc.storage.new_asset_path(pid, "image", ".png", "hero")
    png.write_bytes(b"\x89PNG fake")
    asset = svc.storage.add_asset(pid, "image", png, name="hero", source="blender",
                                  meta={"purpose": "spritesheet", "sheet": SHEET})
    reference, revision, sidecar = svc.import_asset_snapshot(pid, asset["id"], "assets/sprites/hero_side.png")
    assert reference.endswith("assets/sprites/hero_side.png") and sidecar[0] == "assets/sprites/hero_side.json"
    written = json.loads((svc.storage.game_dir(pid) / sidecar[0]).read_text("utf-8"))
    assert written == {**SHEET, "image": "hero_side.png"}  # 指向工程内的实际文件名
    # 重复导入相同内容不需要版本
    assert svc.import_asset_snapshot(pid, asset["id"], "assets/sprites/hero_side.png")[2] == sidecar
    # json 被改过而调用方没有读取：整组拒绝，图片也不写
    (svc.storage.game_dir(pid) / sidecar[0]).write_text("{}", "utf-8")
    png.write_bytes(b"\x89PNG changed")
    with pytest.raises(FileConflictError, match="hero_side.json"):
        svc.import_asset_snapshot(pid, asset["id"], "assets/sprites/hero_side.png", expected_revision=revision)
    assert (svc.storage.game_dir(pid) / "assets/sprites/hero_side.png").read_bytes() == b"\x89PNG fake"


def test_rig_then_render_sprites_in_blender(rigging, tmp_path):
    svc, pid, add_model = rigging
    exe = svc.blender.executable()
    if not exe:
        pytest.skip("Blender not installed")
    out = tmp_path / "fixture"
    log = subprocess.run([exe, "--background", "--factory-startup", "--python", str(FIXTURE_SCRIPT), "--", str(out),
                          "idle", "run", "death"], capture_output=True, text=True, timeout=300)
    assert "FIXTURE_OK" in log.stdout, log.stdout[-2000:] + log.stderr[-2000:]
    FakeRigger.files = [model3d.AnimationFile((out / f"{m}.glb").read_bytes(), [m]) for m in ("idle", "run", "death")]
    rigged = asyncio.run(svc.rig_and_animate(pid, add_model()["id"], motions=["idle", "run", "death"]))

    asset = asyncio.run(svc.render_sprites(pid, rigged["id"], view="side", frame_height=64, fps=12, style="pixel"))
    sheet = asset["meta"]["sheet"]
    png = svc.storage.asset_path(pid, asset)
    width, height = png_size(png)
    assert (width, height) == (sheet["frame_width"] * sheet["columns"], 64 * 3)
    assert json.loads(png.with_suffix(".json").read_text("utf-8")) == sheet
    animations = {a["name"]: a for a in sheet["animations"]}
    assert [a["row"] for a in sheet["animations"]] == [0, 1, 2]
    assert animations["idle"]["loop"] and not animations["death"]["loop"]
    # 非循环动作保留最后一帧，所以比同时长的循环动作多一帧
    assert animations["death"]["frames"] == round(animations["death"]["duration"] * 12) + 1
    # 根运动被去除：角色原地奔跑，单帧仍是瘦高的；前进 1 米折算为 advance_px（朝右为正）
    assert sheet["frame_width"] <= 0.6 * sheet["frame_height"]
    assert animations["run"]["advance_px"] == pytest.approx(sheet["pixels_per_meter"], rel=0.02)
    assert animations["idle"]["advance_px"] == 0
    assert 0 < sheet["anchor"][0] < sheet["frame_width"] and sheet["frame_height"] * 0.8 < sheet["anchor"][1] <= 64
    alpha = {value for row in png_alpha(png) for value in row}
    assert alpha == {0, 255}  # pixel 风格：硬边透明度，没有半透明的抗锯齿边
    # 评审总览图：铺灰底后不再透明，64 像素高的帧放大 2 倍到 128
    contact = tmp_path / "contact.png"
    result = asyncio.run(svc.blender.call("contact_sheet", png=str(png), out_png=str(contact),
                                          frame_width=sheet["frame_width"], frame_height=64, rows=3,
                                          columns=sheet["columns"]))
    assert result["scale"] == 2 and png_size(contact) == (width * 2, height * 2)
    assert {value for row in png_alpha(contact) for value in row} == {255}
    assert asset["meta"]["parent_asset_id"] == rigged["id"] and not any(i["hard"] for i in asset["meta"]["issues"])
