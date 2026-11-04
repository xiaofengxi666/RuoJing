"""Creation contracts and model dependencies, using isolated synthetic project assets."""
import asyncio
import json

import pytest
from pydantic import BaseModel

from conftest import reply
from ruojing import asset_lineage
from ruojing.engines.base import BuildResult
from ruojing.modeling.gltf import write_glb
from ruojing.operations import OperationError
from ruojing.runtime.actions import ActionSpec, AssetResult
from ruojing.runtime.tools import ToolContext, ToolRegistry, registry
from ruojing.storage import FileConflictError, Storage, content_revision


def project(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("合成模型管线测试", "web", "3d")["id"]
    path = svc.storage.new_asset_path(pid, "model", ".glb", "synthetic")
    path.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": "synthetic-v1"}}, None))
    asset = svc.storage.add_asset(pid, "model", path, name="合成夹具", source="test")
    return svc, pid, asset, path


def invoke(ctx, tool_name, **arguments):
    return asyncio.run(registry.call(ctx, tool_name, arguments, [tool_name]))


def test_import_binds_copied_bytes_and_survives_restart(services):
    svc, pid, asset, source = project(services)
    ctx = ToolContext(svc, pid, role="modeler")
    ok, output = invoke(ctx, "import_asset", asset_id=asset["id"], target="assets/model.glb")
    assert ok, output.text
    result = json.loads(output.text)
    assert result["source_sha256"] == content_revision(source.read_bytes())
    assert result["path"] == "assets/model.glb"
    assert asset_lineage.snapshot(Storage(svc.storage.root.parent), pid)[0]["status"] == "current"
    revision = svc.storage.game_revision(pid)
    assert invoke(ctx, "import_asset", asset_id=asset["id"], target="assets/model.glb")[0]
    assert svc.storage.game_revision(pid) == revision


def test_source_edit_invalidates_evidence_even_when_game_files_are_unchanged(services, monkeypatch):
    svc, pid, asset, source = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    revision = svc.storage.game_revision(pid)
    target_bytes = svc.storage.read_game_bytes_snapshot(pid, "assets/model.glb")[0]
    source.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": "synthetic-v2"}}, None))
    assert svc.storage.read_game_bytes_snapshot(pid, "assets/model.glb")[0] == target_bytes
    assert svc.storage.game_revision(pid) != revision
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "stale"
    calls = []

    async def build(*args, **kwargs):
        calls.append(args)
        return BuildResult(True, "run").public()

    monkeypatch.setattr(svc, "_build", build)
    with pytest.raises(OperationError, match="重新 import_asset"):
        asyncio.run(svc.build(pid, "run"))
    ctx = ToolContext(svc, pid, role="qa", state={"engine_checks": {
        name: dict(ok=True, revision=revision) for name in ("run", "validate")}})
    ok, output = invoke(ctx, "report_qa", passed=True, summary="旧证据")
    assert not ok and output.error_code == "ASSET_IMPORT_STALE" and not calls
    ok, output = invoke(ctx, "play_game", name="过期模型的试玩", steps=[dict(action="inspect", label="查看模型")])
    assert not ok and output.error_code == "ASSET_IMPORT_STALE"
    assert invoke(ctx, "read_file", path="assets/model.glb")[0]
    assert invoke(ctx, "import_asset", asset_id=asset["id"], target="assets/model.glb")[0]
    asset_lineage.require_current_imports(svc.storage, pid)
    assert not invoke(ctx, "report_qa", passed=True, summary="仍是旧证据")[0]


def test_target_edit_and_missing_source_are_not_current(services):
    svc, pid, asset, source = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    svc.storage.write_game_bytes(pid, "assets/model.glb", source.read_bytes() + b"fixture-edit")
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "stale"
    source.unlink()
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "unknown"


def test_removed_model_does_not_block_unrelated_project_work(services):
    svc, pid, asset, source = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    svc.storage.delete_game_file(pid, "assets/model.glb", expected_revision=content_revision(source.read_bytes()))
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "removed"
    asset_lineage.require_current_imports(svc.storage, pid)


def test_conflicting_import_preserves_previous_binding(services):
    svc, pid, asset, source = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    previous = asset_lineage.snapshot(svc.storage, pid)
    path = svc.storage.new_asset_path(pid, "model", ".glb", "another")
    path.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": "other"}}, None))
    other = svc.storage.add_asset(pid, "model", path, name="另一合成夹具", source="test")
    with pytest.raises(FileConflictError):
        svc.import_asset(pid, other["id"], "assets/model.glb")
    assert asset_lineage.snapshot(svc.storage, pid) == previous


def test_failed_receipt_finalization_remains_pending(services, monkeypatch):
    svc, pid, asset, source = project(services)
    original = asset_lineage._write

    def fail_final(storage, project_id, rows):
        if any(row["status"] == "copied" for row in rows.values()):
            raise OSError("模拟磁盘写入失败")
        original(storage, project_id, rows)

    monkeypatch.setattr(asset_lineage, "_write", fail_final)
    with pytest.raises(OperationError) as failure:
        svc.import_asset(pid, asset["id"], "assets/model.glb")
    assert failure.value.uncertain
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "pending"
    with pytest.raises(OperationError):
        asset_lineage.require_current_imports(svc.storage, pid)
    monkeypatch.setattr(asset_lineage, "_write", original)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "current"


def test_interrupted_copy_remains_unknown_until_reimport(services, monkeypatch):
    svc, pid, asset, _ = project(services)

    def failed_write(*args, **kwargs):
        raise OSError("模拟文件被占用")

    monkeypatch.setattr(svc.storage, "write_game_files", failed_write)
    with pytest.raises(OperationError) as failure:
        svc.import_asset(pid, asset["id"], "assets/model.glb")
    assert failure.value.uncertain
    assert asset_lineage.snapshot(svc.storage, pid)[0]["status"] == "unknown"
    with pytest.raises(OperationError):
        asset_lineage.require_current_imports(svc.storage, pid)


def test_parallel_imports_preserve_both_targets(services):
    from concurrent.futures import ThreadPoolExecutor
    svc, pid, asset, _ = project(services)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(svc.import_asset, pid, asset["id"], f"assets/model{index}.glb") for index in range(2)]
        assert all(future.result().endswith(".glb") for future in futures)
    rows = asset_lineage.snapshot(svc.storage, pid)
    assert len(rows) == 2 and all(row["status"] == "current" for row in rows)


def test_changed_source_during_build_cannot_report_success(services, monkeypatch):
    svc, pid, asset, source = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")

    async def build(*args, **kwargs):
        source.write_bytes(write_glb({"asset": {"version": "2.0"}, "extras": {"fixture": "edit"}}, None))
        return BuildResult(True, "validate").public()

    monkeypatch.setattr(svc, "_build", build)
    ok, output = invoke(ToolContext(svc, pid, role="qa"), "engine_validate")
    assert not ok and output.error_code == "ASSET_IMPORT_STALE"


def test_capability_gate_filters_schemas_and_rechecks_invocation(services, monkeypatch):
    svc, pid, _, _ = project(services)
    ctx = ToolContext(svc, pid, role="modeler")
    monkeypatch.setattr(svc.blender, "executable", lambda: None)
    assert registry.specs(["build_parametric_model", "read_project"], ctx=ctx)[0]["function"]["name"] == "read_project"
    from test_modeling import CHEST
    ok, output = invoke(ctx, "build_parametric_model", spec=CHEST)
    assert not ok and output.error_code == "NOT_CONFIGURED"
    monkeypatch.setattr(svc.blender, "executable", lambda: "fixture-blender")
    assert registry.specs(["build_parametric_model"], ctx=ctx)
    ctx.state["production_route"] = "html"
    assert not registry.specs(["build_parametric_model"], ctx=ctx)


def test_unimplemented_engine_operation_is_not_exposed(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("合成引擎测试", "unity", "3d")["id"]
    ctx = ToolContext(svc, pid, role="qa")
    assert not registry.specs(["engine_run"], ctx=ctx)
    ok, output = invoke(ctx, "engine_run")
    assert not ok and output.error_code == "UNSUPPORTED_OPERATION"


def test_action_result_contract_does_not_promote_incomplete_output(services):
    svc, pid, _, _ = project(services)
    local = ToolRegistry()

    class NoArgs(BaseModel):
        pass

    @local.register("create", "synthetic result fixture", NoArgs,
                    contract=ActionSpec("create", result=AssetResult))
    async def create(ctx, args):
        return {"message": "finished, but no artifact identity"}

    ok, output = asyncio.run(local.call(ToolContext(svc, pid), "create", {}, ["create"]))
    assert not ok and output.error_code == "ACTION_RESULT_INVALID" and output.uncertain


def test_unknown_contract_conditions_fail_at_definition_time():
    with pytest.raises(ValueError, match="前置条件"):
        ActionSpec("example", requires=("unimplemented.check",))
    with pytest.raises(ValueError, match="动作能力"):
        ActionSpec("example", capability="unimplemented.engine")


def test_project_inspection_exposes_contracts_and_observed_imports(services):
    svc, pid, asset, _ = project(services)
    svc.import_asset(pid, asset["id"], "assets/model.glb")
    ok, output = invoke(ToolContext(svc, pid, role="producer"), "read_project")
    assert ok, output.text
    data = json.loads(output.text)
    actions = {a["name"]: a for a in data["creation_state"]["actions"]}
    assert "project.imports.current" in actions["engine_run"]["requires"]
    assert "asset_id" in actions["import_asset"]["returns"]["required"]
    assert data["creation_state"]["model_imports"][0]["status"] == "current"


def test_legacy_project_version_unchanged_without_import_receipts(services):
    import hashlib
    svc, pid, _, _ = project(services)
    svc.storage.write_game_file(pid, "hello.txt", "legacy")
    digest = hashlib.sha256()
    for relative in svc.storage.list_game_files(pid):
        digest.update(relative.encode() + b"\0")
        digest.update(bytes.fromhex(svc.storage.game_file_digest(pid, relative)[0]))
    assert svc.storage.game_revision(pid) == digest.hexdigest()
