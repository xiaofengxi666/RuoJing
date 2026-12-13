"""Isolated synthetic model/worker/browser facts. Real execution has its own script."""
import asyncio
import json
from copy import deepcopy
from pathlib import Path

import pytest

from conftest import reply
from ruojing import asset_delivery as delivery
from ruojing.modeling.gltf import write_glb
from ruojing.operations import OperationError
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import content_revision


FACTS = dict(triangles=12, dimensions_m=[2.0, 1.0, 3.0], min_m=[-1, 0, -1.5],
             materials=["wood"], nodes=[dict(name="Collider", triangles=12, position_m=[0, 0, 0]),
                                        dict(name="Front", triangles=0, position_m=[0, 0, 1])],
             animations=[dict(name="Open", duration=1.0)])


def setup(services, monkeypatch, **spec):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("合成模型交付单元测试", "web", "3d")["id"]
    path = svc.storage.new_asset_path(pid, "model", ".glb", "synthetic")
    path.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"scope": "synthetic-test-only"},
                               "scenes": [{"nodes": [0]}], "nodes": [{"name": "synthetic"}]}, None))
    asset = svc.storage.add_asset(pid, "model", path, name="合成测试模型", source="test")
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    manifest = dict(schema=1, models=[dict(target="assets/model.glb", **spec)])
    svc.storage.write_game_file(pid, delivery.MANIFEST, json.dumps(manifest))
    monkeypatch.setattr(svc.blender, "executable", lambda: "synthetic-worker")

    async def measure(operation, **kwargs):
        assert operation == "delivery_inspect"
        assert content_revision(Path(kwargs["path"]).read_bytes()) == content_revision(path.read_bytes())
        return deepcopy(FACTS)

    monkeypatch.setattr(svc.blender, "call", measure)
    return svc, pid, asset, path


def runtime(svc, pid, **changes):
    target = svc.storage.game_dir(pid) / "assets/model.glb"
    row = dict(target="assets/model.glb", sha256=content_revision(target.read_bytes()), attached=True, rendered=True)
    row.update(changes)
    # This is explicitly a synthetic adapter result, not a browser execution record.
    result = dict(id="synthetic-test-only", ok=True, model_observations=[dict(schema=1, models=[row])])
    return delivery.record_runtime(svc.storage, pid, svc.storage.game_revision(pid), result)


def invoke(svc, pid, tool, **args):
    return asyncio.run(registry.call(ToolContext(svc, pid, role="qa"), tool, args, [tool]))


def test_full_contract_requires_measured_geometry_and_runtime(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch, dimensions_m=[2, 1, 3], ground_origin=True,
        max_triangles=12, max_materials=1, required_materials=["wood"], collision_nodes=["Collider"],
        animations=["Open"], forward_axis="+Z", forward_marker="Front")
    initial = asyncio.run(delivery.inspect_models(svc, pid))
    assert initial["status"] == "unknown"
    assert initial["models"][0]["checks"]["dimensions"]["status"] == "passed"
    assert runtime(svc, pid)["status"] == "passed"
    delivery.require_passed(svc.storage, pid)
    ok, output = invoke(svc, pid, "read_project")
    assert ok and json.loads(output.text)["creation_state"]["model_delivery"]["status"] == "passed"


@pytest.mark.parametrize("spec,check", [
    ({"dimensions_m": [1, 1, 3]}, "dimensions"),
    ({"required_materials": ["gold"]}, "materials"),
    ({"max_triangles": 11}, "triangle_budget"),
    ({"collision_nodes": ["MissingCollider"]}, "collision_proxies"),
    ({"animations": ["Walk"]}, "animation_clips"),
    ({"forward_axis": "-Z", "forward_marker": "Front"}, "forward"),
])
def test_reports_specific_requirement_failure(services, monkeypatch, spec, check):
    svc, pid, _, _ = setup(services, monkeypatch, require_runtime=False, **spec)
    result = asyncio.run(delivery.inspect_models(svc, pid))
    assert result["status"] == "failed"
    assert result["models"][0]["checks"][check]["status"] == "failed"
    with pytest.raises(OperationError, match="assets/model.glb") as failure:
        delivery.require_passed(svc.storage, pid)
    assert failure.value.error_code == "ASSET_DELIVERY_UNVERIFIED"


def test_unknown_facing_and_unavailable_measurement_do_not_pass(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch, forward_axis="+Z", require_runtime=False)
    result = asyncio.run(delivery.inspect_models(svc, pid))
    assert result["models"][0]["checks"]["forward"]["status"] == "unknown"
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    result = asyncio.run(delivery.inspect_models(svc, pid))
    assert result["status"] == "unknown"
    assert result["models"][0]["checks"]["measurement"]["status"] == "not_run"


@pytest.mark.parametrize("role", ["character", "vehicle", "weapon"])
def test_directional_role_requires_axis_and_matching_review(services, monkeypatch, role):
    with pytest.raises(ValueError, match="forward_axis"):
        delivery.ModelRequirement(target="assets/model.glb", role=role)
    svc, pid, asset, path = setup(services, monkeypatch, role=role, forward_axis="-Z", require_runtime=False)
    for digest, axis, expected in (("0" * 64, "-Z", "unknown"), (content_revision(path.read_bytes()), "+Z", "failed"),
                                   (content_revision(path.read_bytes()), "-Z", "passed")):
        svc.storage.update_asset_meta(pid, asset["id"], {"orientation_review": {"sha256": digest, "forward_axis": axis}})
        result = asyncio.run(delivery.inspect_models(svc, pid))
        assert result["models"][0]["checks"]["forward"]["status"] == expected


@pytest.mark.parametrize("changes", [{"attached": False}, {"rendered": False}, {"sha256": "old-file"}])
def test_loaded_unused_or_different_bytes_do_not_pass(services, monkeypatch, changes):
    svc, pid, _, _ = setup(services, monkeypatch)
    asyncio.run(delivery.inspect_models(svc, pid))
    assert runtime(svc, pid, **changes)["status"] == "failed"


def test_missing_runtime_hook_and_failed_browser_are_not_evidence(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch)
    asyncio.run(delivery.inspect_models(svc, pid))
    version = svc.storage.game_revision(pid)
    result = delivery.record_runtime(svc.storage, pid, version, dict(ok=True))
    assert result["status"] == "unknown"
    runtime(svc, pid)
    report = delivery._load(svc.storage, pid, "runtime")
    report["scenario_ok"] = False  # isolated stored failure fixture
    delivery._save(svc.storage, pid, "runtime", report)
    assert delivery.snapshot(svc.storage, pid)["status"] == "failed"


@pytest.mark.parametrize("change", ["requirements", "game", "source", "target_removed", "manifest_removed"])
def test_version_changes_invalidate_all_evidence(services, monkeypatch, change):
    svc, pid, _, path = setup(services, monkeypatch)
    asyncio.run(delivery.inspect_models(svc, pid))
    assert runtime(svc, pid)["status"] == "passed"
    if change == "requirements":
        svc.storage.write_game_file(pid, delivery.MANIFEST, json.dumps(dict(schema=1,
            models=[dict(target="assets/model.glb", max_triangles=8)])))
    elif change == "game":
        svc.storage.write_game_file(pid, "src/new.js", "// synthetic changed game\n")
    elif change == "source":
        path.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": "changed"}}, None))
    elif change == "target_removed":
        (svc.storage.game_dir(pid) / "assets/model.glb").unlink()
    else:
        (svc.storage.game_dir(pid) / delivery.MANIFEST).unlink()
    with pytest.raises(OperationError):
        delivery.require_passed(svc.storage, pid)


def test_measurement_in_flight_change_is_not_published_as_current(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch, require_runtime=False)

    async def change_while_measuring(*args, **kwargs):
        svc.storage.write_game_file(pid, "changed.txt", "synthetic concurrent edit")
        return deepcopy(FACTS)

    monkeypatch.setattr(svc.blender, "call", change_while_measuring)
    assert asyncio.run(delivery.inspect_models(svc, pid))["status"] == "unknown"
    assert delivery._load(svc.storage, pid, "static")["stable"] is False


def test_rejected_requirements_remain_visible_and_block_final_gates(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch)
    svc.storage.write_game_file(pid, delivery.MANIFEST, '{"schema":1,"models":[]}')
    ok, output = invoke(svc, pid, "read_project")
    assert ok and json.loads(output.text)["creation_state"]["model_delivery"]["status"] == "unknown"
    for tool in ("report_qa", "engine_export"):
        args = dict(passed=True, summary="synthetic gate check") if tool != "engine_export" else {}
        ok, output = invoke(svc, pid, tool, **args)
        assert not ok and output.error_code == "DELIVERY_CONTRACT_INVALID"


def test_direct_service_export_requires_delivery_evidence(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch)
    with pytest.raises(OperationError) as failure:
        asyncio.run(svc.build(pid, "export"))
    assert failure.value.error_code == "ASSET_DELIVERY_UNVERIFIED"


def test_legacy_project_and_runtime_installer(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("合成旧工程", "web", "3d")["id"]
    assert delivery.snapshot(svc.storage, pid)["configured"] is False
    delivery.require_passed(svc.storage, pid)
    ok, output = invoke(svc, pid, "install_model_delivery_runtime")
    assert ok, output.text
    path = svc.storage.game_dir(pid) / "vendor/ruojing-models.js"
    assert "loadModel" in path.read_text("utf-8")
    assert invoke(svc, pid, "install_model_delivery_runtime")[0]
    svc.storage.write_game_file(pid, "vendor/ruojing-models.js", "// isolated user-edited module")
    assert not invoke(svc, pid, "install_model_delivery_runtime")[0]


def test_measured_bounds_check_not_rounded_into_tolerance():
    spec = delivery.ModelRequirement(target="model.glb", dimensions_m=[2, 1, 3], tolerance_m=0.001)
    facts = {**FACTS, "dimensions_m": [2.002, 1, 3]}
    assert delivery.measured_checks(spec, facts)["dimensions"]["status"] == "failed"


def test_worker_failure_is_recorded_and_not_promoted(services, monkeypatch):
    svc, pid, _, _ = setup(services, monkeypatch, require_runtime=False)

    async def failed_worker(*args, **kwargs):
        raise OperationError("合成导入器失败夹具", error_code="BLENDER_EXECUTION_FAILED")

    monkeypatch.setattr(svc.blender, "call", failed_worker)
    report = asyncio.run(delivery.inspect_models(svc, pid))
    assert report["status"] == "failed"
    assert "合成导入器失败夹具" in report["models"][0]["checks"]["measurement"]["detail"]


@pytest.mark.parametrize("scenes,nodes,expected", [
    ([{"nodes": [0]}], [{"children": [1]}, {}], "passed"),
    ([{"nodes": [0]}], [{}, {}], "unknown"),
    ([{"nodes": [0]}, {"nodes": [1]}], [{}, {}], "unknown"),
])
def test_measurement_scope_excludes_other_scenes_and_orphan_nodes(scenes, nodes, expected):
    data = write_glb(dict(asset={"version": "2.0"}, scenes=scenes, nodes=nodes), None)
    assert delivery.measurement_scope(data)["status"] == expected


def test_planar_asset_can_declare_zero_thickness():
    assert delivery.ModelRequirement(target="floor.glb", dimensions_m=[3, 0, 3]).dimensions_m == (3, 0, 3)
