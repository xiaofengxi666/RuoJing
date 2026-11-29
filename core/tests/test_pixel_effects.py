import asyncio
import base64
import io
import json

import pytest
from PIL import Image
from test_api import client
from ruojing.runtime.tools import ToolContext
from ruojing.tools.builtin import ImportAssetArgs, ListAssetsArgs, import_asset, list_assets


def atlas(mode="RGBA", size=(8, 6)):
    image = Image.new(mode, size, (180, 100, 220, 80) if mode == "RGBA" else (180, 100, 220))
    output = io.BytesIO()
    image.save(output, format="PNG")
    return base64.b64encode(output.getvalue()).decode()


SHEET = dict(format="pixelfx-spritesheet", version=1, effect_id="arcane/portal", name="星环传送门",
             frame_width=4, frame_height=3, frames=3, columns=2, fps=30, loop=True, origin=[2, 3],
             options=dict(palette="violet", speed=2, mirror=True, seed=12))


def test_pixel_effect_asset_preserves_atlas_parameters_preview_and_game_sidecar(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="特效", engine="web", dimension="2d")).json()["id"]
        response = http.post(f"/api/projects/{pid}/uploads", json=dict(name="portal.png", data=atlas(), pixel_effect=SHEET))
        assert response.status_code == 200, response.text
        asset = response.json()
        assert asset["source"] == "pixelfx" and asset["kind"] == "image"
        assert asset["meta"]["pixel_effect"]["options"] == SHEET["options"]
        assert "sheet" not in asset["meta"]  # Row-major atlases are not Blender's one-row-per-clip sprites.
        with Image.open(io.BytesIO(http.get(asset["preview_url"]).content)) as preview:
            assert preview.size == (4, 3) and preview.mode == "RGBA"
            assert preview.getpixel((0, 0))[3] == 80
        svc = http.app.state.services
        ctx = ToolContext(svc, pid, role="web_engineer")
        listed = json.loads(asyncio.run(list_assets(ctx, ListAssetsArgs(kind="image"))))
        assert listed[0]["pixel_effect"]["options"] == SHEET["options"]
        receipt = asyncio.run(import_asset(ctx, ImportAssetArgs(asset_id=asset["id"], target="assets/fx/portal.png")))
        assert receipt["path"].endswith("assets/fx/portal.png") and receipt["sidecar"].endswith("assets/fx/portal.json")
        metadata = json.loads((svc.storage.game_dir(pid) / "assets/fx/portal.json").read_text("utf-8"))
        assert metadata["image"] == "portal.png" and metadata["license"] == "MIT"
        assert metadata["frames"] == 3 and metadata["columns"] == 2 and metadata["origin"] == [2, 3]
        assert (svc.storage.game_dir(pid) / "assets/fx/portal.png").read_bytes() == base64.b64decode(atlas())


def test_pixel_effect_rejects_mismatched_frame_layout_without_storing_asset(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="特效", engine="web", dimension="2d")).json()["id"]
        url = f"/api/projects/{pid}/uploads"
        for data in [atlas(size=(8, 3)), atlas(mode="RGB"), base64.b64encode(b"not a PNG").decode()]:
            assert http.post(url, json=dict(name="portal.png", data=data, pixel_effect=SHEET)).status_code == 400
        assert http.post(url, json=dict(name="portal.png", data=atlas(), pixel_effect={**SHEET, "origin": [5, 3]})).status_code == 422
        assert http.post(url, json=dict(name="portal.jpg", data=atlas(), pixel_effect=SHEET)).status_code == 415
        assert http.get(f"/api/projects/{pid}/assets").json() == []


def test_smooth_2d_effect_is_stored_as_own_asset_without_pixelfx_attribution(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="特效", engine="web", dimension="2d")).json()["id"]
        sheet = {**SHEET, "effect_id": "ruojing/star-bloom", "name": "星芒绽放", "style": "smooth"}
        response = http.post(f"/api/projects/{pid}/uploads", json=dict(name="bloom.png", data=atlas(), pixel_effect=sheet))
        assert response.status_code == 200, response.text
        asset = response.json()
        assert asset["source"] == "effect_2d" and asset["meta"]["purpose"] == "pixel_effect"
        saved = asset["meta"]["pixel_effect"]
        assert saved["style"] == "smooth" and saved["source"] == "若境自制"
        assert "license" not in saved and "attribution" not in saved and "license" not in asset["meta"]
        svc = http.app.state.services
        ctx = ToolContext(svc, pid, role="web_engineer")
        receipt = asyncio.run(import_asset(ctx, ImportAssetArgs(asset_id=asset["id"], target="assets/fx/bloom.png")))
        metadata = json.loads((svc.storage.game_dir(pid) / "assets/fx/bloom.json").read_text("utf-8"))
        assert receipt["sidecar"].endswith("assets/fx/bloom.json") and metadata["style"] == "smooth" and metadata["image"] == "bloom.png"
        # 旧资产没有 style 字段，按像素特效处理并保留 pixelfx 署名
        legacy = http.post(f"/api/projects/{pid}/uploads", json=dict(name="portal.png", data=atlas(), pixel_effect=SHEET)).json()
        assert legacy["source"] == "pixelfx" and legacy["meta"]["pixel_effect"]["style"] == "pixel"
        assert legacy["meta"]["pixel_effect"]["license"] == "MIT"
        assert http.post(f"/api/projects/{pid}/uploads", json=dict(name="x.png", data=atlas(),
                                                                    pixel_effect={**SHEET, "style": "vector"})).status_code == 422


@pytest.mark.parametrize(("key", "name", "references_small_magic"), [
    ("fire", "蓄焰火球", True),
    ("singularity", "引力奇点", False),
    ("frost", "寒霜喷流", False),
    ("cleave", "断界斩", False),
])
def test_spell_source_survives_project_save_and_game_import(tmp_path, monkeypatch, key, name, references_small_magic):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name=name, engine="web", dimension="3d")).json()["id"]
        sheet = {**SHEET, "effect_id": f"small-magic/{key}", "name": name, "style": "smooth", "dimension": "3d"}
        response = http.post(f"/api/projects/{pid}/uploads", json=dict(name="spell.png", data=atlas(), pixel_effect=sheet))
        assert response.status_code == 200, response.text
        asset = response.json()
        assert asset["source"] == "effect_3d"
        svc = http.app.state.services
        asyncio.run(import_asset(ToolContext(svc, pid, role="web_engineer"), ImportAssetArgs(asset_id=asset["id"], target="assets/spell.png")))
        sidecar = json.loads((svc.storage.game_dir(pid) / "assets/spell.json").read_text("utf-8"))
        for record in (asset["meta"]["pixel_effect"], sidecar):
            assert record["effect_id"] == sheet["effect_id"]
            if references_small_magic:
                assert record["source"] == asset["meta"]["source_url"] == "https://patch.gg/play/blendi/small-magic"
                assert record["reference_version"] == "2.2.1" and "blendi" in record["attribution"]
            else:
                assert record["source"] == "若境自制" and "source_url" not in asset["meta"]
                assert "reference_version" not in record and "attribution" not in record


def test_effect_preview_frame_indexes_the_atlas_across_rows():
    from pydantic import ValidationError
    from ruojing.pixel_effects import PixelEffectSheet

    image = Image.new("RGBA", (8, 6))
    image.putpixel((0, 3), (25, 68, 103, 255))
    data = io.BytesIO()
    image.save(data, format="PNG")
    sheet = PixelEffectSheet(**SHEET, preview_frame=2)
    with Image.open(io.BytesIO(sheet.inspect(data.getvalue()))) as cover:
        assert cover.getpixel((0, 0)) == (25, 68, 103, 255)
    with pytest.raises(ValidationError):
        PixelEffectSheet(**SHEET, preview_frame=3)


def test_3d_effect_atlas_is_stored_as_own_3d_asset_and_requires_smooth_style(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="特效", engine="web", dimension="2d")).json()["id"]
        url = f"/api/projects/{pid}/uploads"
        sheet = {**SHEET, "effect_id": "ruojing/frost-spikes", "name": "霜晶突刺", "style": "smooth", "dimension": "3d"}
        response = http.post(url, json=dict(name="spikes.png", data=atlas(), pixel_effect=sheet))
        assert response.status_code == 200, response.text
        asset = response.json()
        assert asset["source"] == "effect_3d"
        saved = asset["meta"]["pixel_effect"]
        assert saved["dimension"] == "3d" and saved["style"] == "smooth" and saved["source"] == "若境自制"
        assert "license" not in saved and "license" not in asset["meta"]
        svc = http.app.state.services
        ctx = ToolContext(svc, pid, role="web_engineer")
        asyncio.run(import_asset(ctx, ImportAssetArgs(asset_id=asset["id"], target="assets/fx/spikes.png")))
        metadata = json.loads((svc.storage.game_dir(pid) / "assets/fx/spikes.json").read_text("utf-8"))
        assert metadata["dimension"] == "3d" and metadata["image"] == "spikes.png"
        # 2D 特效与旧资产缺省为 2d；3D 图集不能声明为像素画风
        flat = http.post(url, json=dict(name="bloom.png", data=atlas(), pixel_effect={**SHEET, "style": "smooth"})).json()
        assert flat["source"] == "effect_2d" and flat["meta"]["pixel_effect"]["dimension"] == "2d"
        assert http.post(url, json=dict(name="x.png", data=atlas(), pixel_effect={**sheet, "style": "pixel"})).status_code == 422
        assert http.post(url, json=dict(name="x.png", data=atlas(), pixel_effect={**sheet, "dimension": "4d"})).status_code == 422
