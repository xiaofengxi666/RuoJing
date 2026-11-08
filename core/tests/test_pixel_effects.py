import asyncio
import base64
import io
import json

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
