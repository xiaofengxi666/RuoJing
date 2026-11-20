import hashlib
import io
import json
import zipfile

import pytest
from PIL import Image

from ruojing import character_renders
from ruojing.character_workflow import CharacterWorkflows, digest
from test_canvas_generation import creator
from test_character_routes import character_glb, register_model, route_setup
from test_character_workflow import change, get


def picture(size=(4, 5), color=(90, 50, 10, 128), position=(1, 3), background=(0, 0, 0, 0), fmt="PNG"):
    image = Image.new("RGBA", size, background)
    image.putpixel(position, color)
    stream = io.BytesIO()
    image.save(stream, format=fmt)
    return stream.getvalue()


@pytest.fixture
def studio(creator):
    pid, endpoint = route_setup(creator, "quick")
    svc = creator.app.state.services
    manager = CharacterWorkflows(svc)
    model = register_model(creator, pid, character_glb())
    state = manager.read(pid, "character")
    version = state["versions"][0]
    sha = digest(svc.storage.asset_path(pid, model))
    version["final_asset_id"] = model["id"]
    for phase in version["stages"][:-1]:
        phase["approval"] = dict(outputs=[], tool="other")
    version["stages"][-1]["approval"] = dict(outputs=[dict(slot="model", asset_id=model["id"], sha256=sha)],
        tool="other", validation=dict(status="passed", fingerprints=dict(model=sha, working=None)))
    manager.save(state)

    def add(data):
        path = svc.storage.new_asset_path(pid, "image", ".png", "returned")
        path.write_bytes(data)
        return svc.storage.add_asset(pid, "image", path, name="render.png", source="upload")["id"]

    def request(frames, **options):
        return {**change(creator, endpoint, "animation", "return-frames"), "renderer": "unity", "view": "front", "fps": 12,
            "animations": [dict(name="idle", loop=True, frames=frames)], **options}

    return creator, svc, pid, endpoint, model, add, request


def test_pack_import_zip_and_history(studio):
    client, svc, pid, endpoint, model, add, request = studio
    original = picture()
    first = add(original)
    second = add(picture(color=(17, 33, 55, 255)))
    def export(request_id):
        reply = client.post(endpoint + "/export", json=change(client, endpoint, "animation", request_id))
        assert reply.status_code == 200, reply.text
        package = reply.json()["workflow"]["versions"][0]["delivery_package"]
        return svc.storage.asset_path(pid, svc.storage.get_asset(pid, package["asset_id"]))

    previous = export("before-frames")
    before = get(client, endpoint)["workflow"]["versions"][0]
    body = request([first, second], anchor=[.25, .8])
    body["animations"].append(dict(name="pose", loop=False, frames=[second]))
    path = endpoint + "/render-sequence"
    registered = client.post(path, json=body)
    assert registered.status_code == 200, registered.text
    response = registered.json()
    version = response["workflow"]["versions"][0]
    assert "delivery_package" not in version and version["stages"] == before["stages"]
    assert version["final_asset_id"] == before["final_asset_id"]
    assert client.post(path, json=body).json()["workflow"]["revision"] == response["workflow"]["revision"]
    assert client.post(path, json={**body, "renderer": "ue"}).status_code == 409
    assert client.post(path, json={**body, "request_id": "stale"}).status_code == 409
    record, = version["render_sheets"]
    asset = next(item for item in response["assets"] if item["id"] == record["asset_id"])
    assert asset["source"] == "external_render" and asset["meta"]["parent_asset_id"] == model["id"]
    png = svc.storage.asset_path(pid, asset)
    sheet = json.loads(png.with_suffix(".json").read_bytes())
    assert digest(png) == record["sha256"] and sheet == asset["meta"]["sheet"]
    assert sheet["format"] == "ruojing-spritesheet" and sheet["anchor"] == [1., 4.]
    assert [(row["row"], row["frames"], row["loop"], row["fps"]) for row in sheet["animations"]] == [(0, 2, True, 12), (1, 1, False, 12)]
    manifest = sheet["render_manifest"]
    assert manifest["renderer"] == "unity" and manifest["model_sha256"] == digest(svc.storage.asset_path(pid, model))
    assert [frame["asset_id"] for frame in manifest["frames"]] == [first, second, second]
    assert manifest["frames"][0]["sha256"] == hashlib.sha256(original).hexdigest()
    with Image.open(png) as atlas:
        assert atlas.size == (8, 10) and atlas.getpixel((1, 3)) == (90, 50, 10, 128)
        assert atlas.getpixel((5, 3)) == atlas.getpixel((1, 8)) == (17, 33, 55, 255)
        assert not atlas.crop((4, 5, 8, 10)).getbbox()
    _, _, sidecar = svc.import_asset_snapshot(pid, asset["id"], "assets/hero.png")
    assert json.loads((svc.storage.game_dir(pid) / sidecar[0]).read_bytes()) == {**sheet, "image": "hero.png"}
    with zipfile.ZipFile(export("with-frames")) as archive, zipfile.ZipFile(previous) as old:
        entry, = json.loads(archive.read("character.json"))["spritesheets"]
        assert archive.read(entry["image"]) == png.read_bytes()
        assert hashlib.sha256(archive.read(entry["sheet"])).hexdigest() == record["json_sha256"]
        assert not any(name.startswith("sprites/") for name in old.namelist())
    for filename in (png, png.with_suffix(".json")):
        content = filename.read_bytes()
        filename.write_bytes(b"changed")
        assert client.post(endpoint + "/export", json=change(client, endpoint, "animation", "corrupt")).status_code == 409
        filename.write_bytes(content)
    fork = client.post(endpoint + "/fork", json=change(client, endpoint, "references", "fork")).json()["workflow"]
    assert fork["versions"][0]["render_sheets"] == [record] and "render_sheets" not in fork["versions"][1]
    assert client.post(path, json={**body, "request_id": "historical", "expected_revision": fork["revision"]}).status_code == 409
    assert client.post(path, json=request([first])).status_code == 409


@pytest.mark.parametrize("bad,reason", [(b"not PNG", "PNG"), (picture(fmt="WEBP"), "PNG"),
    (picture(size=(4, 6)), "尺寸不一致"), (picture(background=(5, 6, 7, 255)), "透明背景"),
    (picture(color=(0, 0, 0, 0)), "没有可见内容")])
def test_invalid_frame_creates_no_sheet_or_receipt(studio, bad, reason):
    client, svc, pid, endpoint, _, add, request = studio
    body = request([add(picture()), add(bad)])
    before = svc.storage.list_assets(pid)
    reply = client.post(endpoint + "/render-sequence", json=body)
    assert reply.status_code == 400 and reason in reply.json()["detail"]
    assert svc.storage.list_assets(pid) == before and get(client, endpoint)["workflow"]["revision"] == body["expected_revision"]


def test_guards_before_publishing(studio, monkeypatch):
    client, svc, pid, endpoint, model, add, request = studio
    first = add(picture())
    path = endpoint + "/render-sequence"
    assert client.post(path, json=request([model["id"]])).status_code == 400
    other_pid, _ = route_setup(client, "free")
    foreign = svc.storage.list_assets(other_pid)[0]
    assert client.post(path, json=request([foreign["id"]])).status_code == 400
    row = dict(name="idle", frames=[first])
    assert client.post(path, json=request([], animations=[row, row])).status_code == 400
    assert client.post(path, json=request([first] * 65)).status_code == 422
    assert client.post(path, json=request([], animations=[dict(name=name, frames=[first] * 43) for name in ("idle", "walk", "run")])).status_code == 400
    assert client.post(path, json=request([first], anchor=[2, 0])).status_code == 422
    monkeypatch.setattr(character_renders, "MAX_PIXELS", 19)
    assert client.post(path, json=request([first])).status_code == 413
    source = svc.storage.asset_path(pid, model)
    source.write_bytes(b"changed")
    assert client.post(path, json=request([first])).status_code == 409


def test_concurrent_revision_change_discards_packed_files(studio, monkeypatch):
    client, svc, pid, endpoint, _, add, request = studio
    body = request([add(picture())])
    manager = CharacterWorkflows(svc)
    original = character_renders.pack_frames
    def changed(*args):
        result = original(*args)
        manager.save(manager.read(pid, "character"))
        return result
    monkeypatch.setattr(character_renders, "pack_frames", changed)
    before = svc.storage.list_assets(pid)
    assert client.post(endpoint + "/render-sequence", json=body).status_code == 409
    assert svc.storage.list_assets(pid) == before
    assert not list((svc.storage.project_dir(pid) / "assets/images").rglob("character_sprites*"))
