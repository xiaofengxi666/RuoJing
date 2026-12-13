import asyncio
import subprocess
from pathlib import Path

import pytest

from ruojing.modeling import gltf
from ruojing.providers import model3d
from ruojing.storage import content_revision

FIXTURE_SCRIPT = Path(__file__).parent / "blender" / "make_rigged_fixture.py"


def make_glb(animations=(), joints=2):
    """最小 glb：只有 JSON 块里的蒙皮与动画结构，足够验收与改名逻辑使用。"""
    accessors, items = [], []
    for name, duration in animations:
        accessors.append({"count": 2, "type": "SCALAR", "componentType": 5126, "min": [0], "max": [duration]})
        items.append({"name": name, "samplers": [{"input": len(accessors) - 1, "output": 0}],
                      "channels": [{"sampler": 0, "target": {"node": 0, "path": "rotation"}}]})
    document = {"asset": {"version": "2.0"}, "accessors": accessors, "animations": items}
    if joints:
        document["skins"] = [{"joints": list(range(joints))}]
    return gltf.write_glb(document, b"\x00" * 6)


def test_glb_round_trip_rename_and_report():
    data = make_glb([("Animation", 1.25), ("Take 001", 0.5)], joints=24)
    renamed = gltf.rename_animations(data, ["idle", "walk"])
    document, binary = gltf.read_glb(renamed)
    assert binary == b"\x00" * 8  # BIN 块按 4 字节对齐
    assert len(renamed) % 4 == 0 and int.from_bytes(renamed[8:12], "little") == len(renamed)
    assert gltf.animation_names(renamed) == ["idle", "walk"]
    assert gltf.rig_report(renamed) == {"skinned": True, "bones": 24, "clips": [
        {"name": "idle", "duration": 1.25, "channels": 1}, {"name": "walk", "duration": 0.5, "channels": 1}]}
    with pytest.raises(gltf.GLBError, match="2 段动画"):
        gltf.rename_animations(data, ["idle"])
    with pytest.raises(gltf.GLBError, match="不是 glb"):
        gltf.read_glb(b"not a glb at all, really")
    assert gltf.rig_report(make_glb(joints=0)) == {"skinned": False, "bones": 0, "clips": []}


class FakeRigger(model3d.Model3DProvider):
    id = "meshy"
    name = "FakeMeshy"
    rig_types = ("biped",)
    files: list = []
    calls: list = []

    async def animate(self, source, *, rig_type, motions, height=1.7):
        FakeRigger.calls.append(dict(source=source, rig_type=rig_type, motions=motions, height=height))
        return model3d.AnimatedModel(list(self.files), "biped", unsupported=["death"], task_ids=["rig_1", "anim_1"],
                                     credits=14)


@pytest.fixture
def rigging(services, monkeypatch):
    svc = services([])
    pid = svc.storage.create_project("绑骨", "godot", "3d")["id"]
    svc.settings.update({"model3d": {"meshy": {"api_key": "k"}}})
    monkeypatch.setitem(model3d.PROVIDERS, "meshy", FakeRigger)
    FakeRigger.calls = []

    def add_model(source="meshy", meta=None, data=None):
        path = svc.storage.new_asset_path(pid, "model", ".glb", "hero")
        path.write_bytes(data or make_glb())
        return svc.storage.add_asset(pid, "model", path, name="hero", source=source, meta=meta or {})

    return svc, pid, add_model


def test_rig_single_file_renames_clips_and_records_lineage(rigging, monkeypatch):
    svc, pid, add_model = rigging
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    hero = add_model(meta={"provider_task_id": "img_1", "provider_glb_sha256": content_revision(make_glb())})
    FakeRigger.files = [model3d.AnimationFile(make_glb([("Idle_01", 2.0), ("Walking", 1.0)]), ["idle", "walk"])]
    asset = asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle", "walk", "death"], height=1.2))
    call = FakeRigger.calls[0]
    assert call["source"].task_id == "img_1" and call["height"] == 1.2  # 同一服务商：直接引用任务 id
    assert [c["name"] for c in asset["meta"]["clips"]] == ["idle", "walk"]
    assert asset["meta"] | {"clips": None} == {"parent_asset_id": hero["id"], "rig_type": "biped", "bones": 2,
                                               "clips": None, "unsupported_motions": ["death"],
                                               "provider_task_ids": ["rig_1", "anim_1"], "credits": 14,
                                               "rig_input": "upload"}
    assert gltf.animation_names(svc.storage.asset_path(pid, asset).read_bytes()) == ["idle", "walk"]
    with pytest.raises(ValueError, match="已经带动画"):
        asyncio.run(svc.rig_and_animate(pid, asset["id"], motions=["idle"]))


def test_rig_from_other_provider_uploads_the_glb(rigging, monkeypatch):
    svc, pid, add_model = rigging
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    hero = add_model(source="tripo", meta={"provider_task_id": "task_1"})
    FakeRigger.files = [model3d.AnimationFile(make_glb([("a", 1.0)]), ["idle"])]
    asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle"], provider="meshy"))
    source = FakeRigger.calls[0]["source"]
    assert source.task_id is None and source.glb == svc.storage.asset_path(pid, hero)


def test_local_quadruped_reimports_deformed_meshes(services, tmp_path):
    from ruojing.modeling.gait import WalkSettings
    from ruojing.modeling.spec import ModelSpec

    svc = services([])
    if not svc.blender.executable():
        pytest.skip("requires Blender")
    pid = svc.storage.create_project("四足步态", "godot", "3d")["id"]
    parts = [dict(id="body", shape="box", size=[.5, 1.3, .42], position=[0, 0, .73], material="fur")]
    for i, (x, y) in enumerate(((-.21, -.45), (.21, -.45), (-.21, .45), (.21, .45))):
        parts.append(dict(id=f"leg{i}", shape="box", size=[.13, .14, .64], position=[x, y, .32], material="fur"))
    spec = ModelSpec(title="步态测试", description="四足模型", materials=[dict(id="fur", color=[.4, .2, .1])], parts=parts)
    path = svc.storage.new_asset_path(pid, "model", ".glb", "source")
    asyncio.run(svc.blender.call("model", spec=spec.model_dump(), out_blend=str(tmp_path / "raw.blend"), out_glb=str(path)))
    # Instanced geometry is common in mechanical quadrupeds.
    doc, binary = gltf.read_glb(path.read_bytes())
    legs = [node for node in doc["nodes"] if node["name"].startswith("leg")]
    for node in legs:
        node["mesh"] = legs[0]["mesh"]
    path.write_bytes(gltf.write_glb(doc, binary))
    src = svc.storage.add_asset(pid, "model", path, name="四足", source="upload")
    original = path.read_bytes()
    out = asyncio.run(svc.rig_and_animate(pid, src["id"], provider="blender", motions=["walk", "run"],
                      rig_type="quadruped", walk_settings=WalkSettings(forward_axis="+Z", cycle_seconds=1.2)))
    meta = out["meta"]
    assert original == path.read_bytes() and meta["source_sha256"] == content_revision(original)
    assert meta["parent_asset_id"] == src["id"] and out["source"] == "blender" and meta["credits"] == 0
    assert len(meta["foot_travel_m"]) == 4 and min(meta["foot_travel_m"].values()) > .005
    assert meta["bones"] == 9 and meta["unsupported_motions"] == ["run"]
    assert meta["clips"][0]["duration"] == pytest.approx(1.2, abs=.001)
    assert gltf.animation_names(svc.storage.asset_path(pid, out).read_bytes()) == ["walk"]
    from ruojing.modeling.blender import BlenderError
    from ruojing.blockout_api import catalog_model
    _, cube = catalog_model("crate-wood")
    flat = svc.storage.new_asset_path(pid, "model", ".glb", "base")
    flat.write_bytes(cube.read_bytes())
    solid = svc.storage.add_asset(pid, "model", flat, name="底座", source="upload")
    with pytest.raises(BlenderError):
        asyncio.run(svc.rig_and_animate(pid, solid["id"], provider="blender", motions=["walk"],
                    walk_settings=WalkSettings(forward_axis="+Z")))
    assert len(svc.storage.list_assets(pid)) == 3


@pytest.mark.parametrize("meta", [
    {"provider_task_id": "img_1"},  # 记录指纹之前生成的旧资产
    {"provider_task_id": "img_1", "provider_glb_sha256": content_revision(b"original")},  # 生成后本地改过
], ids=["legacy", "edited"])
def test_rig_uploads_when_glb_may_differ_from_provider_copy(rigging, monkeypatch, meta):
    svc, pid, add_model = rigging
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    hero = add_model(meta=meta)
    FakeRigger.files = [model3d.AnimationFile(make_glb([("a", 1.0)]), ["idle"])]
    asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle"]))
    source = FakeRigger.calls[0]["source"]
    assert source.task_id is None and source.glb == svc.storage.asset_path(pid, hero)


@pytest.mark.parametrize("data,message", [(make_glb([("a", 1.0)], joints=0), "没有蒙皮骨架"),
                                          (make_glb([("a", 0.0)]), "时长为 0")])
def test_rig_results_failing_acceptance_are_not_stored(rigging, monkeypatch, data, message):
    svc, pid, add_model = rigging
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    hero = add_model()
    FakeRigger.files = [model3d.AnimationFile(data, ["idle"])]
    before = {p.name for p in svc.storage.asset_path(pid, hero).parent.iterdir()}
    with pytest.raises(model3d.Model3DError, match=message):
        asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle"]))
    assert len(svc.storage.list_assets(pid)) == 1
    assert {p.name for p in svc.storage.asset_path(pid, hero).parent.iterdir()} == before


def test_rig_provider_selection(rigging):
    svc, pid, add_model = rigging
    assert svc._rig_provider({"source": "parametric"}, None) == "meshy"
    with pytest.raises(model3d.Model3DError, match="配置 Tripo 或 Meshy"):
        svc._rig_provider({"source": "meshy"}, "quadruped")  # Meshy 只支持人形，Tripo 未配置
    svc.settings.update({"model3d": {"tripo": {"api_key": "k"}}})
    assert svc._rig_provider({"source": "meshy"}, "quadruped") == "tripo"
    assert svc._rig_provider({"source": "tripo"}, None) == "tripo"
    image = svc.storage.new_asset_path(pid, "image", ".png", "x")
    image.write_bytes(b"x")
    picture = svc.storage.add_asset(pid, "image", image, name="x", source="dashscope")
    with pytest.raises(ValueError, match="3D 模型"):
        asyncio.run(svc.rig_and_animate(pid, picture["id"], motions=["idle"]))


def test_rig_multi_file_merges_clips_in_blender(rigging, tmp_path):
    svc, pid, add_model = rigging
    exe = svc.blender.executable()
    if not exe:
        pytest.skip("Blender not installed")
    out = tmp_path / "fixture"
    log = subprocess.run([exe, "--background", "--factory-startup", "--python", str(FIXTURE_SCRIPT), "--", str(out),
                          "idle", "walk", "attack"], capture_output=True, text=True, timeout=300)
    assert "FIXTURE_OK" in log.stdout, log.stdout[-2000:] + log.stderr[-2000:]
    hero = add_model()
    # 模拟按动作分文件返回，每个文件里的剪辑都叫 “Animation”
    FakeRigger.files = [model3d.AnimationFile((out / f"{m}.glb").read_bytes(), [m]) for m in ("idle", "walk", "attack")]
    asset = asyncio.run(svc.rig_and_animate(pid, hero["id"], motions=["idle", "walk", "attack"]))
    clips = asset["meta"]["clips"]
    assert [c["name"] for c in clips] == ["idle", "walk", "attack"]
    assert all(c["duration"] > 0 for c in clips) and clips[1]["duration"] > clips[0]["duration"]
    assert asset["meta"]["bones"] == 2 and asset["meta"]["stats"]["triangles"] > 0
