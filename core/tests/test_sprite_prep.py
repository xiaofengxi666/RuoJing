import asyncio
import io
import json

import pytest
from PIL import Image, ImageDraw, ImageFilter

from conftest import reply
from ruojing.runtime.tools import ToolContext, registry
from ruojing.sprite_prep import SpriteOptions, SpritePrepError, prepare

BACKGROUND = (238, 240, 236)


def figure(size=200, background=BACKGROUND, blur=True):
    """纯色背景上的角色：身体中间有一块与背景同色的“眼白”，模拟生成图的抗锯齿边缘。"""
    image = Image.new("RGB", (size, size), background)
    draw = ImageDraw.Draw(image)
    draw.ellipse((60, 30, 140, 170), fill=(200, 60, 70))
    draw.ellipse((88, 60, 112, 84), fill=background)
    draw.rectangle((95, 165, 105, 185), fill=(40, 40, 60))
    return image.filter(ImageFilter.GaussianBlur(1.2)) if blur else image


def test_removes_only_border_connected_background_and_reports_anchor():
    image, report = prepare(figure(), SpriteOptions(padding=2))
    assert report["mode"] == "keyed" and report["background"] == "#eef0ec"
    assert 0.6 < report["removed_ratio"] < 0.8 and report["soft_edge_pixels"] > 0
    assert report["edge_contact"] == []
    # 裁到主体外框：椭圆 60..140 加脚 165..185，四周各留 2 像素。
    width, height = report["size"]
    assert abs(width - 84) <= 3 and abs(height - 159) <= 3
    assert image.getpixel((0, 0))[3] == 0
    eye = (100 - report["crop_offset"][0], 72 - report["crop_offset"][1])
    assert image.getpixel(eye)[3] == 255, "主体内部与背景同色的区域必须保留"
    # 脚底锚点在脚的底边中点附近。
    foot_x, foot_y = report["foot_anchor"]
    assert abs(foot_x + report["crop_offset"][0] - 100) <= 2 and abs(foot_y + report["crop_offset"][1] - 185) <= 2


def test_soft_edges_drop_the_background_tint():
    image, _ = prepare(figure(), SpriteOptions(trim=False))
    data = image.tobytes()
    fringe = [data[i:i + 4] for i in range(0, len(data), 4) if 0 < data[i + 3] < 255]
    assert fringe
    # 去掉背景成分后，半透明边缘应接近主体红色，而不是偏向浅灰背景。
    assert sum(pixel[0] - pixel[1] for pixel in fringe) / len(fringe) > 60


def test_pixel_art_keeps_hard_edges_and_nearest_scaling():
    image, report = prepare(figure(blur=False), SpriteOptions(pixel_art=True, max_edge=40))
    assert report["soft_edge_pixels"] == 0 and max(report["size"]) == 40 and report["scale"] < 1
    assert set(image.getchannel("A").tobytes()) <= {0, 255}


def test_rejects_images_without_a_solid_border():
    noisy = Image.effect_noise((120, 120), 90).convert("RGB")
    with pytest.raises(SpritePrepError, match="不是纯色背景"):
        prepare(noisy, SpriteOptions())
    with pytest.raises(SpritePrepError, match="没有找到"):
        prepare(figure(), SpriteOptions(background="#000000"))
    with pytest.raises(SpritePrepError, match="几乎没有可见主体"):
        prepare(Image.new("RGB", (80, 80), BACKGROUND), SpriteOptions())


def test_existing_alpha_is_trimmed_without_keying_and_edge_contact_is_reported():
    image = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((20, 20, 60, 60), fill=(10, 200, 10, 255))
    result, report = prepare(image, SpriteOptions(padding=0))
    assert report["mode"] == "existing_alpha" and report["size"] == [41, 41]
    clipped = figure()
    ImageDraw.Draw(clipped).rectangle((0, 90, 30, 110), fill=(30, 30, 200))
    _, report = prepare(clipped, SpriteOptions())
    assert report["edge_contact"] == ["left"]


def png(image):
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()


def test_prepare_sprite_tool_registers_a_new_asset_and_reuses_identical_requests(services):
    svc = services(lambda messages, tools: reply("unused"))
    pid = svc.storage.create_project("去底", "web", "2d")["id"]
    path = svc.storage.new_asset_path(pid, "image", ".png", "hero")
    path.write_bytes(png(figure()))
    source = svc.storage.add_asset(pid, "image", path, name="hero", source="dashscope", meta={"purpose": "sprite"})
    ctx = ToolContext(svc, pid, role="artist")

    async def call(arguments):
        return await registry.call(ctx, "prepare_sprite", arguments, ["prepare_sprite"])

    ok, output = asyncio.run(call({"asset_id": source["id"], "max_edge": 64}))
    assert ok, output.text
    result = json.loads(output.text)
    created = svc.storage.get_asset(pid, result["asset_id"])
    assert created["source"] == "sprite_cleanup" and created["meta"]["derived_from"] == source["id"]
    assert created["meta"]["purpose"] == "sprite" and created["meta"]["sprite"]["foot_anchor"] == result["foot_anchor"]
    with Image.open(svc.storage.asset_path(pid, created)) as cleaned:
        assert cleaned.mode == "RGBA" and max(cleaned.size) == 64 and cleaned.getpixel((0, 0))[3] == 0
    assert path.read_bytes() == png(figure()), "原图保持不变"

    ok, again = asyncio.run(call({"asset_id": source["id"], "max_edge": 64}))
    assert ok and "直接复用" in again.text and again.artifacts == [created["id"]]
    assert len(svc.storage.list_assets(pid)) == 2

    ok, listed = asyncio.run(registry.call(ctx, "list_assets", {}, ["list_assets"]))
    brief = next(item for item in json.loads(listed.text) if item["id"] == created["id"])
    assert brief["derived_from"] == source["id"] and brief["sprite"]["mode"] == "keyed"

    model = svc.storage.new_asset_path(pid, "model", ".glb", "box")
    model.write_bytes(b"glTF")
    box = svc.storage.add_asset(pid, "model", model, name="box", source="test")
    for arguments, message in (({"asset_id": "ast_missing"}, "找不到该图片资产"), ({"asset_id": box["id"]}, "不是图片"),
                               ({"asset_id": source["id"], "background": "#000000"}, "没有找到")):
        ok, output = asyncio.run(call(arguments))
        assert not ok and message in output.text


def test_parallel_sprite_cleanup_preserves_each_source_asset(services):
    svc = services(lambda messages, tools: reply("unused"))
    storage = svc.storage
    pid = storage.create_project("素材复用", "web", "2d")["id"]
    data = png(figure())
    sources = []
    for purpose in ("sprite", "icon"):
        path = storage.new_asset_path(pid, "image", ".png", purpose)
        path.write_bytes(data)
        sources.append(storage.add_asset(pid, "image", path, name=purpose, source="test", meta={"purpose": purpose}))

    async def clean(source):
        ctx = ToolContext(svc, pid, role="artist")
        ok, output = await registry.call(ctx, "prepare_sprite", {"asset_id": source["id"]}, ["prepare_sprite"])
        assert ok, output.text
        return storage.get_asset(pid, output.artifacts[0])

    async def run():
        first, retry = await asyncio.gather(clean(sources[0]), clean(sources[0]))
        assert first["id"] == retry["id"]
        second = await clean(sources[1])
        for original, derived in zip(sources, (first, second)):
            assert derived["meta"]["derived_from"] == original["id"]
            assert derived["meta"]["purpose"] == original["meta"]["purpose"]

    asyncio.run(run())
    assert len(storage.list_assets(pid)) == 4
