"""导入修复：用带真实顶点、蒙皮和动作的合成 GLB 验证诊断、写回与工作流登记。"""
import hashlib
import zipfile

import pytest

from ruojing.character_stages import STAGES, stage_spec
from ruojing.character_workflow import digest
from ruojing.modeling.glb_measurement import Geometry, validate_glb
from ruojing.modeling.glb_repair import plan, repair_glb
from ruojing.modeling.gltf import GLBError, read_glb, write_glb
from test_canvas_generation import creator  # noqa: F401
from test_character_routes import character_glb, register_model, route_setup
from test_character_workflow import artifacts, change, external, get

Z_UP = [2**-.5, 0, 0, 2**-.5]  # 与修复方向相反：让原本 Y 向上的夹具沿 +Z 站立


def exported(*, scale=1, rotation=None, lift=0., names=("idle", "walk")):
    """模拟外部工具的导出结果：整体缩放 / 旋转 / 抬高，动作名可不标准。"""
    doc, binary = read_glb(character_glb(scale=scale, rotation=rotation))
    for animation, name in zip(doc["animations"], names):
        animation["name"] = name
    if lift:
        doc["nodes"].append(dict(name="lift", children=list(doc["scenes"][0]["nodes"]), translation=[0, lift, 0]))
        doc["scenes"][0]["nodes"] = [len(doc["nodes"]) - 1]
    return write_glb(doc, binary)


def fix_ids(path, stage="animation", height=1.7):
    report = validate_glb(path, height, stage)
    return [fix["id"] for fix in plan(report["model"], height, stage)["fixes"]]


@pytest.mark.parametrize("options,expected", [
    (dict(scale=100), ["units"]),
    (dict(scale=.01), ["units"]),
    (dict(rotation=Z_UP), ["up_axis"]),
    (dict(scale=100, rotation=Z_UP), ["units", "up_axis"]),
    (dict(lift=.4), ["ground"]),
    (dict(scale=100, lift=40), ["units", "ground"]),  # 抬高量也是厘米：40 即 0.4 m
])
def test_export_mistakes_are_diagnosed_and_repaired_without_touching_mesh_data(tmp_path, options, expected):
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    source.write_bytes(exported(**options))
    before = digest(source)
    assert validate_glb(source, 1.7, "animation")["status"] == "failed"
    assert fix_ids(source) == expected
    result = repair_glb(source, target, height_m=1.7, stage="animation", expected_sha256=before)
    assert [item["id"] for item in result["applied"]] == expected and not result["remaining"]
    assert result["validation"]["status"] == "passed"
    model = result["validation"]["model"]
    assert model["dimensions_m"][1] == pytest.approx(1.7, abs=1e-5) and model["min_m"][1] == pytest.approx(0, abs=1e-5)
    assert model["dimensions_m"][0] == pytest.approx(.4, abs=1e-5)
    assert digest(source) == before
    original, fixed = Geometry(source.read_bytes()), Geometry(target.read_bytes())
    assert fixed.binary == original.binary
    for field in ("meshes", "skins", "accessors", "bufferViews", "animations"):
        assert fixed.doc[field] == original.doc[field]
    assert fix_ids(target) == []


def test_correct_model_and_unexplained_height_are_not_rewritten(tmp_path):
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    source.write_bytes(character_glb())
    with pytest.raises(GLBError, match="没有可自动修复"):
        repair_glb(source, target, height_m=1.7, stage="animation")
    # 1.7 m 的模型对 2.4 m 的目标：不是单位或轴向问题，不能靠猜测缩放
    report = validate_glb(source, 2.4, "animation")
    found = plan(report["model"], 2.4, "animation")
    assert not found["fixes"] and "不是常见的单位或轴向错误" in found["remaining"][0]
    with pytest.raises(GLBError, match="没有可自动修复"):
        repair_glb(source, target, height_m=2.4, stage="animation")
    with pytest.raises(GLBError, match="读取期间已改变"):
        repair_glb(source, target, height_m=1.7, stage="animation", expected_sha256="0" * 64)
    assert not target.exists()


def test_unit_fix_reports_a_height_that_still_misses_the_target(tmp_path):
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    source.write_bytes(exported(scale=100))
    result = repair_glb(source, target, height_m=1.5, stage="proportions")
    assert [item["id"] for item in result["applied"]] == ["units"]
    assert result["validation"]["model"]["dimensions_m"][1] == pytest.approx(1.7, abs=1e-5)
    assert result["validation"]["status"] == "failed" and "1.700 m" in result["remaining"][0]


def test_clip_names_use_only_unambiguous_matches_or_an_explicit_choice(tmp_path):
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    source.write_bytes(exported(names=("Armature|Idle", "mixamo.com")))
    found = plan(validate_glb(source, 1.7, "rigging")["model"], 1.7, "rigging")
    assert found["needs"] == ["idle", "walk"] and found["suggested"] == {"idle": 0}
    assert [clip["name"] for clip in found["clips"]] == ["Armature|Idle", "mixamo.com"]
    with pytest.raises(GLBError, match="请选择要作为 walk"):
        repair_glb(source, target, height_m=1.7, stage="rigging")
    for invalid in ({"walk": 0}, {"walk": 7}):
        with pytest.raises(GLBError, match="无效或重复"):
            repair_glb(source, target, height_m=1.7, stage="rigging", clips=invalid)
    assert not target.exists()
    result = repair_glb(source, target, height_m=1.7, stage="rigging", clips={"walk": 1})
    assert result["validation"]["status"] == "passed"
    fixed, original = Geometry(target.read_bytes()), Geometry(source.read_bytes())
    assert [clip["name"] for clip in fixed.clips()] == ["idle", "walk"]
    assert [a["channels"] for a in fixed.doc["animations"]] == [a["channels"] for a in original.doc["animations"]]
    assert fixed.binary == original.binary

    source.write_bytes(exported(names=("idle", "idle walk blend")))
    found = plan(validate_glb(source, 1.7, "rigging")["model"], 1.7, "rigging")
    assert found["needs"] == ["walk"] and found["suggested"] == {"walk": 1}
    with pytest.raises(GLBError, match="只能为缺少的"):
        repair_glb(source, target, height_m=1.7, stage="rigging", clips={"idle": 1})


def test_missing_clips_or_skin_cannot_be_invented(tmp_path):
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    doc, binary = read_glb(exported(scale=100))
    doc["animations"].pop()
    source.write_bytes(write_glb(doc, binary))
    found = plan(validate_glb(source, 1.7, "rigging")["model"], 1.7, "rigging")
    assert not found["fixes"] and "没有足够的有效动作" in found["remaining"][0]
    with pytest.raises(GLBError, match="没有足够的有效动作"):
        repair_glb(source, target, height_m=1.7, stage="rigging")
    doc, binary = read_glb(exported(scale=100))
    del doc["skins"], doc["nodes"][1]["skin"]
    source.write_bytes(write_glb(doc, binary))
    with pytest.raises(GLBError, match="没有蒙皮骨架"):
        repair_glb(source, target, height_m=1.7, stage="rigging")
    # 同一个未绑骨文件在比例阶段是合法输入，单位可以修
    assert repair_glb(source, target, height_m=1.7, stage="proportions")["validation"]["status"] == "passed"


def test_joints_outside_the_scene_are_reported_instead_of_returning_an_unfixed_file(tmp_path):
    doc, binary = read_glb(exported(scale=100))
    root = doc["nodes"][doc["scenes"][0]["nodes"][0]]
    root["children"].remove(0)  # 关节脱离场景层级，根变换影响不到蒙皮顶点
    source, target = tmp_path / "source.glb", tmp_path / "fixed.glb"
    source.write_bytes(write_glb(doc, binary))
    with pytest.raises(GLBError):
        repair_glb(source, target, height_m=1.7, stage="animation")
    assert not target.exists()


def advance(client, pid, endpoint, route, upto):
    for index, stage in enumerate(STAGES[:upto]):
        result = {**artifacts(client, pid, index, 1), "working_file": "", "tool": "other"}
        if index == 1:
            result["outputs"] = [dict(slot=slot, asset_id=register_model(client, pid, character_glb())["id"]) for slot in ("head", "body")]
        elif index:
            result["outputs"] = [dict(slot="model", asset_id=register_model(client, pid, character_glb())["id"])]
        state = external(client, endpoint, stage["id"], result)
        attempt = state["workflow"]["versions"][0]["stages"][index]["attempts"][-1]
        approved = client.post(endpoint + "/approve", json={**change(client, endpoint, stage["id"], "approve-" + stage["id"]),
            "attempt_id": attempt["id"], "checks": stage_spec(stage["id"], route)["checks"],
            "selections": {o["slot"]: o["asset_id"] for o in result["outputs"]} if index == 1 else {}})
        assert approved.status_code == 200, approved.text


@pytest.mark.parametrize("route", ["quick", "free"])
def test_rejected_import_is_checked_repaired_as_a_new_attempt_and_delivered(creator, route, monkeypatch):
    pid, endpoint = route_setup(creator, route)
    services = creator.app.state.services
    monkeypatch.setattr(services.blender, "executable", lambda: None)
    advance(creator, pid, endpoint, route, 4)
    version = get(creator, endpoint)["workflow"]["versions"][0]
    imported = register_model(creator, pid, exported(scale=100, rotation=Z_UP, names=("Take 001", "Walking")))
    path = services.storage.asset_path(pid, imported)
    before = digest(path)

    # 动作名不标准的文件登记不了；导入检查说明原因和可修复项，本身不改任何状态
    rejected = creator.post(endpoint + "/external", json={**change(creator, endpoint, "rigging", "raw"),
        "result": dict(outputs=[dict(slot="model", asset_id=imported["id"])], tool="other", summary="Raw engine export")})
    assert rejected.status_code == 400
    query = dict(version_id=version["id"], stage="rigging", asset_id=imported["id"])
    revision = get(creator, endpoint)["workflow"]["revision"]
    checked = creator.get(endpoint + "/import-check", params=query)
    assert checked.status_code == 200, checked.text
    report = checked.json()
    assert report["status"] == "failed"
    assert [fix["id"] for fix in report["repair"]["fixes"]] == ["units", "up_axis", "clip_names"]
    assert report["repair"]["needs"] == ["idle", "walk"] and report["repair"]["suggested"] == {"walk": 1}
    assert creator.get(endpoint + "/import-check", params={**query, "stage": "materials"}).status_code == 400
    assert get(creator, endpoint)["workflow"]["revision"] == revision

    body = {**change(creator, endpoint, "rigging", "repair"), "source_asset_id": imported["id"], "tool": "other"}
    assert creator.post(endpoint + "/repair", json=body).status_code == 400  # idle 没有明确对应，必须由人选择
    assert creator.post(endpoint + "/repair", json={**body, "tool": "blender"}).status_code == 400
    body["clips"] = {"idle": 0}
    repaired = creator.post(endpoint + "/repair", json=body)
    assert repaired.status_code == 200, repaired.text
    state = repaired.json()["workflow"]
    assert creator.post(endpoint + "/repair", json=body).json()["workflow"] == state
    attempt, = state["versions"][0]["stages"][4]["attempts"]
    output = attempt["result"]["outputs"][0]
    assert attempt["source"] == "repair" and attempt["tool"] == "other" and attempt["status"] == "review"
    assert output["asset_id"] != imported["id"] and digest(path) == before
    assert attempt["repair"]["source_sha256"] == before
    assert [item["id"] for item in attempt["repair"]["fixes"]] == ["clip_names", "clip_names", "units", "up_axis"]
    assert attempt["validation"]["status"] == "passed" and "repair" not in attempt["validation"]
    assert attempt["validation"]["fingerprints"]["model"] == output["sha256"]
    assert "朝向" in attempt["result"]["limitations"][0]

    approve = lambda stage, item: creator.post(endpoint + "/approve", json={**change(creator, endpoint, stage, "approve-" + stage),
        "attempt_id": item["id"], "checks": stage_spec(stage, route)["checks"]})
    assert approve("rigging", attempt).status_code == 200
    # 动作阶段：先登记一个抬高的模型，检查失败并给出修复项，再从已登记的尝试修复
    lifted = register_model(creator, pid, exported(lift=.3))
    state = external(creator, endpoint, "animation", dict(outputs=[dict(slot="model", asset_id=lifted["id"])], tool="ue", summary="Returned from engine"))
    first = state["workflow"]["versions"][0]["stages"][5]["attempts"][-1]
    failed = creator.post(endpoint + "/validate", json={**change(creator, endpoint, "animation", "check"), "attempt_id": first["id"]})
    report = failed.json()["workflow"]["versions"][0]["stages"][5]["attempts"][-1]["validation"]
    assert report["status"] == "failed" and [fix["id"] for fix in report["repair"]["fixes"]] == ["ground"]
    assert approve("animation", first).status_code == 409
    fixed = creator.post(endpoint + "/repair", json={**change(creator, endpoint, "animation", "repair-ground"), "source_asset_id": lifted["id"]})
    assert fixed.status_code == 200, fixed.text
    attempts = fixed.json()["workflow"]["versions"][0]["stages"][5]["attempts"]
    assert len(attempts) == 2 and attempts[0]["result"] == first["result"]
    assert attempts[1]["tool"] == "ue" and attempts[1]["method"] == "ue" and attempts[1]["validation"]["status"] == "passed"
    assert approve("animation", attempts[1]).status_code == 200
    packaged = creator.post(endpoint + "/export", json=change(creator, endpoint, "animation", "export"))
    assert packaged.status_code == 200, packaged.text
    package = packaged.json()["workflow"]["versions"][0]["delivery_package"]
    with zipfile.ZipFile(services.storage.asset_path(pid, services.storage.get_asset(pid, package["asset_id"]))) as archive:
        assert hashlib.sha256(archive.read("character.glb")).hexdigest() == attempts[1]["validation"]["fingerprints"]["model"]


def test_refined_route_keeps_blender_as_the_only_way_to_change_the_model(creator):
    from test_character_studio import materials
    from test_character_workflow import approve
    pid, endpoint, _ = materials(creator)
    approve(creator, endpoint, 2)
    model = register_model(creator, pid, exported(scale=100))
    body = change(creator, endpoint, "proportions", "repair")
    check = creator.get(endpoint + "/import-check", params=dict(version_id=body["version_id"], stage=body["stage"], asset_id=model["id"]))
    repair = creator.post(endpoint + "/repair", json={**body, "source_asset_id": model["id"]})
    for response in (check, repair):
        assert response.status_code == 400 and "Blender" in response.json()["detail"]
    assert not get(creator, endpoint)["workflow"]["versions"][0]["stages"][3]["attempts"]


def test_registered_import_keeps_its_tool_project_and_hash_across_attempts(creator):
    pid, endpoint = route_setup(creator, "free")
    advance(creator, pid, endpoint, "free", 5)
    storage = creator.app.state.services.storage
    model = register_model(creator, pid, exported(lift=.3))
    project = "character.unitypackage"
    (storage.game_dir(pid) / project).write_bytes(b"synthetic project")
    external(creator, endpoint, "animation", dict(tool="unity", project_file=dict(tool="unity", path=project),
             outputs=[dict(slot="model", asset_id=model["id"])], summary="Unity return"), "unity-return")
    blender_model = register_model(creator, pid, exported(scale=100))
    external(creator, endpoint, "animation", {**artifacts(creator, pid, 5, 1), "tool": "blender",
             "outputs": [dict(slot="model", asset_id=blender_model["id"])]}, "blender-return")
    body = change(creator, endpoint, "animation", "repair-unity")
    check = creator.get(endpoint + "/import-check", params=dict(version_id=body["version_id"], stage="animation", asset_id=model["id"], tool="ue"))
    repair = creator.post(endpoint + "/repair", json={**body, "source_asset_id": model["id"], "tool": "ue"})
    for response in (check, repair):
        assert response.status_code == 409 and "来源" in response.json()["detail"]
    fixed = creator.post(endpoint + "/repair", json={**body, "source_asset_id": model["id"]})
    assert fixed.status_code == 200, fixed.text
    state = fixed.json()["workflow"]
    latest = state["versions"][0]["stages"][5]["attempts"][-1]
    assert latest["tool"] == "unity" and latest["result"]["project_file"] is None
    assert any("来源工程没有同步" in text for text in latest["result"]["limitations"])

    query = dict(version_id=body["version_id"], stage="animation", asset_id=blender_model["id"])
    body = change(creator, endpoint, "animation", "retry-import")
    checked = creator.get(endpoint + "/import-check", params=query)
    repaired = creator.post(endpoint + "/repair", json={**body, "source_asset_id": blender_model["id"], "tool": "other"})
    for response in (checked, repaired):
        assert response.status_code == 400 and "Blender" in response.json()["detail"]
    storage.asset_path(pid, model).write_bytes(exported(lift=.7))
    checked = creator.get(endpoint + "/import-check", params={**query, "asset_id": model["id"]})
    repaired = creator.post(endpoint + "/repair", json={**body, "source_asset_id": model["id"]})
    for response in (checked, repaired):
        assert response.status_code == 409 and "已改变" in response.json()["detail"]
    assert get(creator, endpoint)["workflow"] == state


def test_handoff_and_method_registry_carry_tool_specific_export_settings(creator):
    pid, endpoint = route_setup(creator, "free")
    advance(creator, pid, endpoint, "free", 5)
    data = get(creator, endpoint)
    notes = {method["id"]: method["export_notes"] for method in data["methods"]["animation"]}
    assert "厘米" in notes["ue"] and "glTFast" in notes["unity"] and "Mixamo" in notes["other"]
    assert notes["blender"] == "" and notes["web"] == ""
    version = data["workflow"]["versions"][0]
    prompts = {method: creator.get(endpoint + "/handoff", params=dict(version_id=version["id"], stage="animation", method=method)).json()["prompt"]
               for method in ("ue", "unity", "other")}
    for method, prompt in prompts.items():
        assert notes[method] in prompt and "另存为新尝试" in prompt and "working.blend" not in prompt
    assert notes["ue"] not in prompts["unity"]
    # 精修路线的交接说明不变：仍按 Blender 工程要求，不带其他工具的导出设置
    from test_character_studio import materials
    _, refined, _ = materials(creator)
    state = get(creator, refined)["workflow"]
    prompt = creator.get(refined + "/handoff", params=dict(version_id=state["active_version_id"], stage="materials")).json()["prompt"]
    assert "working.blend" in prompt and "导出设置" not in prompt


def test_axis_is_only_reinterpreted_when_the_model_is_longer_along_z(tmp_path):
    # 站立的模型偏高、进深恰好等于目标身高（如拖着披风）：Y 向仍是最长的竖直方向，不能当成 Z 向上去旋转
    found = plan(dict(dimensions_m=[.5, 2.0, 1.7], min_m=[0, 0, 0]), 1.7, "proportions")
    assert not found["fixes"] and "2.000 m" in found["remaining"][0]
    assert [fix["id"] for fix in plan(dict(dimensions_m=[.5, .3, 1.7], min_m=[0, 0, 0]), 1.7, "proportions")["fixes"]] == ["up_axis"]
    # 厘米 + Z 向上 + 身高也偏了 20%：单位和轴向能认出来，身高留给比例阶段
    found = plan(dict(dimensions_m=[50, 30, 204], min_m=[0, 0, 0]), 1.7, "proportions")
    assert [fix["id"] for fix in found["fixes"]] == ["units", "up_axis"] and "2.040 m" in found["remaining"][0]
