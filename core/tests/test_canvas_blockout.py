import json

import pytest

from conftest import FakeModel, reply


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as client:
        yield client


@pytest.fixture
def pid(creator):
    return creator.app.state.services.storage.create_project("白膜测试", "web", "3d")["id"]


PLAN = {"name": "客厅", "objects": [
    {"tag": "chair", "label": "椅子", "size": [0.5, 0.9, 0.5], "position": [1.0, -2.0], "elevation": 0, "anchor": "floor"},
    {"tag": "lamp", "label": "吊灯", "size": [0.6, 0.5, 0.6], "position": [0, 0], "elevation": 2.0, "anchor": "ceiling"},
    {"tag": "junk", "size": "not-a-size", "position": [0, 0]},
]}


class FakeBlender:
    def __init__(self, fail=False):
        self.calls, self.fail = [], fail

    async def call(self, operation, timeout=600, **arguments):
        from ruojing.modeling.blender import BlenderError
        self.calls.append((operation, arguments))
        if self.fail:
            raise BlenderError("未找到 Blender", error_code="NOT_CONFIGURED")
        if operation == "blockout_build":
            return {"objects": [{"id": s["id"], "bbox": [[9, 9, 9], [10, 10, 10]]} for s in arguments["slots"]],
                    "blender_version": "test"}
        if operation == "blockout_fit":
            from pathlib import Path
            Path(arguments["out_glb"]).write_bytes(b"glTF-fixture")
            return {"glb": arguments["out_glb"], "scale": 0.5, "fitted_bbox": arguments["bbox"], "blender_version": "test"}
        raise AssertionError(operation)


def test_plan_builds_in_blender_and_uses_measured_boxes(creator, pid):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply(json.dumps(PLAN, ensure_ascii=False)))
    svc.blender = FakeBlender()
    response = creator.post(f"/api/projects/{pid}/canvas/blockout/plan", json={"prompt": "一间客厅"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["measured"] is True and body["warning"] == ""
    scene = body["scene"]
    assert [s["tag"] for s in scene["slots"]] == ["chair", "lamp"], "unparseable objects are dropped"
    assert scene["slots"][0]["bbox"] == [[9, 9, 9], [10, 10, 10]], "Blender-measured box wins over the plan"
    assert scene["slots"][1]["anchor"] == "ceiling"
    (operation, args), = svc.blender.calls
    assert operation == "blockout_build" and args["slots"][1]["elevation"] == 2.0
    prompt = svc.model.requests[0]["messages"][0]["content"]
    assert "chair" in prompt and "一间客厅" in prompt, "library tags and the user prompt reach the model"


def test_plan_falls_back_to_planned_boxes_without_blender(creator, pid):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply(json.dumps(PLAN, ensure_ascii=False)))
    svc.blender = FakeBlender(fail=True)
    body = creator.post(f"/api/projects/{pid}/canvas/blockout/plan", json={"prompt": "一间客厅"}).json()
    assert body["measured"] is False and "Blender" in body["warning"]
    assert body["scene"]["slots"][0]["bbox"] == [[0.75, 0, -2.25], [1.25, 0.9, -1.75]]
    assert body["scene"]["slots"][1]["bbox"] == [[-0.3, 2.0, -0.3], [0.3, 2.5, 0.3]]


def test_plan_rejects_a_reply_without_objects(creator, pid):
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply("{}"))
    response = creator.post(f"/api/projects/{pid}/canvas/blockout/plan", json={"prompt": "一间客厅"})
    assert response.status_code == 502


def test_replan_preserves_identity_and_rejects_duplicate_claims(creator, pid):
    svc = creator.app.state.services
    svc.blender = FakeBlender(fail=True)
    route = f"/api/projects/{pid}/canvas/blockout/plan"
    def plan(objects, previous=None):
        svc.model = FakeModel(lambda messages, tools: reply(json.dumps({"objects": objects})))
        return creator.post(route, json={"prompt": "重排", "previous": previous})
    chair, lamp = PLAN["objects"][:2]
    scene = plan([chair, lamp]).json()["scene"]
    a, b = scene["slots"]
    a.update(id="slot-0", check_id="seat", replacedWith="chair-wood", fittedAssetId="ast_fit")
    result = plan([lamp, {**chair, "existing_id": "slot-0", "label": "左椅", "role": "goal"},
                   {**chair, "label": "新椅"}], scene).json()["scene"]
    first, moved, new = result["slots"]
    assert first["id"] == b["id"] and new["id"] not in (a["id"], b["id"])
    assert [moved[k] for k in ("id", "check_id", "role", "replacedWith", "fittedAssetId")] == [
        "slot-0", "seat", "goal", "chair-wood", "ast_fit"]
    from ruojing.canvas_api import _node_brief
    brief = _node_brief({"type": "blockout", "data": {"scene": result}})
    assert all(value in brief for value in ("slot-0", "goal", "ast_fit", "check_id=seat"))
    resized = plan([{**chair, "existing_id": "slot-0", "size": [2, 2, 2]}], result).json()["scene"]["slots"][0]
    assert resized["replacedWith"] == "chair-wood" and not resized.get("fittedAssetId")
    assert plan([{**chair, "existing_id": "slot-0"}] * 2, scene).status_code == 502
    assert plan([{**chair, "existing_id": "removed"}], scene).status_code == 502
    assert plan([chair], {**scene, "slots": [a, a]}).status_code == 422


def test_planned_scene_saves_into_a_blockout_node(creator, pid):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply(json.dumps(PLAN, ensure_ascii=False)))
    svc.blender = FakeBlender(fail=True)
    scene = creator.post(f"/api/projects/{pid}/canvas/blockout/plan", json={"prompt": "客厅"}).json()["scene"]
    scene["slots"][0]["replacedWith"] = "chair-wood"
    doc = {"nodes": [{"id": "b1", "type": "blockout", "name": "客厅", "x": 0, "y": 0,
                      "data": {"prompt": "客厅", "scene": scene, "library": "/asset-library/catalog.json", "selected_slot": "slot-0"}}],
           "edges": []}
    saved = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc})
    assert saved.status_code == 200, saved.text
    loaded = creator.get(f"/api/projects/{pid}/canvas").json()["doc"]["nodes"][0]
    assert loaded["data"]["scene"]["slots"][0]["replacedWith"] == "chair-wood"


def test_fit_registers_a_placed_project_asset(creator, pid):
    svc = creator.app.state.services
    svc.blender = FakeBlender()
    slot = {"id": "slot-0", "bbox": [[0.75, 0, -2.25], [1.25, 0.9, -1.75]], "anchor": "floor", "rotationY": 0}
    response = creator.post(f"/api/projects/{pid}/canvas/blockout/fit", json={"slot": slot, "asset_id": "chair-wood"})
    assert response.status_code == 200, response.text
    asset = response.json()["asset"]
    assert asset["kind"] == "model" and asset["source"] == "blockout"
    assert asset["meta"]["blockout"]["library_asset"] == "chair-wood"
    (operation, args), = svc.blender.calls
    assert operation == "blockout_fit" and args["path"].endswith("chair-wood.glb")
    assert any(a["id"] == asset["id"] for a in svc.storage.list_assets(pid))


def test_fit_rejects_unknown_and_malformed_asset_ids(creator, pid):
    creator.app.state.services.blender = FakeBlender()
    slot = {"id": "slot-0", "bbox": [[0, 0, 0], [1, 1, 1]]}
    assert creator.post(f"/api/projects/{pid}/canvas/blockout/fit", json={"slot": slot, "asset_id": "no-such-asset"}).status_code == 404
    assert creator.post(f"/api/projects/{pid}/canvas/blockout/fit", json={"slot": slot, "asset_id": "../../etc"}).status_code == 422


def test_fit_reports_blender_failure_without_registering_an_asset(creator, pid):
    svc = creator.app.state.services
    svc.blender = FakeBlender(fail=True)
    slot = {"id": "slot-0", "bbox": [[0, 0, 0], [1, 1, 1]]}
    assert creator.post(f"/api/projects/{pid}/canvas/blockout/fit", json={"slot": slot, "asset_id": "chair-wood"}).status_code == 409
    assert svc.storage.list_assets(pid) == []


def test_real_blender_fits_the_chair_into_its_slot(tmp_path):
    """End-to-end through headless Blender; skipped where Blender isn't installed."""
    import asyncio
    from ruojing.blockout_api import catalog_model
    from ruojing.config import Settings
    from ruojing.modeling.blender import Blender
    blender = Blender(Settings())
    if not blender.executable():
        pytest.skip("Blender not installed")
    _, source = catalog_model("chair-wood")
    box = [[0.75, 0, -2.25], [1.25, 0.9, -1.75]]
    result = asyncio.run(blender.call("blockout_fit", path=str(source), out_glb=str(tmp_path / "fit.glb"), bbox=box,
                                      anchor="floor", rotation_y=0, slot_id="slot-0", check_id="seat",
                                      library_asset="chair-wood", timeout=180))
    from ruojing.modeling.gltf import read_glb
    nodes = read_glb((tmp_path / "fit.glb").read_bytes())[0]["nodes"]
    assert any(node.get("extras", {}).get("ruojing_slot_id") == "slot-0"
               and node["extras"].get("ruojing_check_id") == "seat" for node in nodes)
    lo, hi = result["fitted_bbox"]
    assert abs(lo[1]) < 1e-3, "lands on the slot floor"
    for axis in range(3):
        assert lo[axis] >= box[0][axis] - 1e-3 and hi[axis] <= box[1][axis] + 1e-3, f"stays inside the slot on axis {axis}"
    assert abs((lo[0] + hi[0]) / 2 - 1.0) < 1e-3 and abs((lo[2] + hi[2]) / 2 + 2.0) < 1e-3, "centred on the slot"
