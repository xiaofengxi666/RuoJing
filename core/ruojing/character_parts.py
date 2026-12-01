"""Register, edit and inspect the static parts of a character workflow."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Annotated, Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from .modeling import glb_parts
from .operations import OperationError
from .storage import new_id, now

PartId = Annotated[str, Field(pattern=glb_parts.PART_PATTERN)]
Offset = Annotated[float, Field(ge=-2, le=2, allow_inf_nan=False)]
Degrees = Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]


class PartTransform(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offset: tuple[Offset, Offset, Offset]
    rotation: tuple[Degrees, Degrees, Degrees]
    scale: float = Field(ge=.2, le=3, allow_inf_nan=False)


class PartChange(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: PartId
    role: Literal["unassigned", "body", "head", "hair", "inner", "outer", "socks", "shoes", "accessory"]
    covers: PartId | None = None
    transform: PartTransform | None = None


def snapshot(path, expected=None):
    if path.suffix.lower() != ".glb" or path.stat().st_size > 200 * 1024 * 1024:
        raise HTTPException(400, "请选择 200 MB 内的分件 GLB")
    data = path.read_bytes()
    if expected and hashlib.sha256(data).hexdigest() != expected:
        raise HTTPException(409, "分件模型已更新，请重新登记后再继续")
    return data


def write_asset(manager, pid, data, parts, source, name, sha=None):
    path = manager.storage.new_asset_path(pid, "model", ".glb", "character_parts")
    sha = sha or hashlib.sha256(data).hexdigest()
    try:
        path.write_bytes(data)
        asset = manager.storage.add_asset(pid, "model", path, name=name, source="character_parts",
            meta=dict(character_parts=parts, source_asset_id=source, sha256=sha))
    except OSError:
        path.unlink(missing_ok=True)
        raise
    return dict(slot="model", asset_id=asset["id"], sha256=sha)


def register(manager, pid, source_id, expected=None):
    source, path = manager.asset(pid, source_id, "model")
    data = snapshot(path, expected)
    if source.get("meta", {}).get("character_parts") and source["meta"].get("sha256") == hashlib.sha256(data).hexdigest():
        return dict(slot="model", asset_id=source_id, sha256=source["meta"]["sha256"])
    try:
        prepared, parts = glb_parts.prepare_parts(data)
    except (ValueError, TypeError, KeyError, IndexError, RecursionError) as error:
        raise HTTPException(400, "无法读取分件模型：" + str(error)[:220]) from None
    sha = hashlib.sha256(prepared).hexdigest()
    for asset in manager.storage.list_assets(pid):
        meta = asset.get("meta", {})
        if asset["source"] != "character_parts" or meta.get("source_asset_id") != source_id or meta.get("sha256") != sha:
            continue
        try:
            existing = manager.storage.asset_path(pid, asset)
            if existing.stat().st_size == len(prepared) and hashlib.sha256(existing.read_bytes()).hexdigest() == sha:
                return dict(slot="model", asset_id=asset["id"], sha256=sha)
        except OSError:
            continue
    return write_asset(manager, pid, prepared, parts, source_id, source["name"], sha)


def attempt(output, request_id, summary, *, previous=None):
    return dict(id=new_id("ca"), request_id=request_id, run_id=None, created_at=now(), source="parts", tool="web",
        method="web", status="review", run_status=None, error="", feedback="", comparison_asset_id=previous,
        result=dict(outputs=[output], summary=summary, tool="web", working_file=None, project_file=None, evidence_urls=[], limitations=[]))


def save(manager, pid, nid, body):
    from .character_workflow import next_stage
    with manager.storage._lock:
        state, version, phase = manager.change(pid, nid, body)
        if version is None:
            return
        if not version.get("source_model_id") or version["id"] != state["active_version_id"] or next_stage(version) is not phase:
            raise HTTPException(409, "请在当前分件角色的部件与纹理阶段保存装配")
        manager.ensure_no_pending(phase)
        manager.verify_inputs(pid, version)
        if len(phase["attempts"]) >= 12:
            raise HTTPException(409, "本阶段已保存 12 次尝试，请创建新版本后继续")
        source = manager.source_result(pid, version, phase)
        output = next((o for o in (source or {}).get("outputs", []) if o["asset_id"] == body.source_asset_id), None)
        if not output:
            raise HTTPException(409, "分件模型已更新，请重新打开装配")
        asset, path = manager.asset(pid, body.source_asset_id, "model")
        if not asset.get("meta", {}).get("character_parts"):
            raise HTTPException(409, "此产物缺少部件清单，请将 GLB 重新登记到分件阶段")
        data = snapshot(path, output["sha256"])
        try:
            updated, parts = glb_parts.update_parts(data, body.parts)
        except (ValueError, TypeError, KeyError, IndexError, RecursionError) as error:
            raise HTTPException(400, str(error)[:300]) from None
        saved = write_asset(manager, pid, updated, parts, body.source_asset_id, "分件装配 · " + version["name"])
        phase["attempts"].append(attempt(saved, body.request_id, f"已保存 {len(body.parts)} 个部件的标记或装配调整。", previous=body.source_asset_id))
        manager.receipt(state, body)
        manager.save(state)


async def check(manager, pid, nid, version_id, asset_id):
    with manager.storage._lock:
        state = manager.read(pid, nid)
        version = next((v for v in (state or {}).get("versions", []) if v["id"] == version_id), None)
        if not version or not version.get("source_model_id"):
            raise HTTPException(404, "分件版本不存在")
        phase = next(s for s in version["stages"] if s["id"] == "materials")
        records = [phase.get("approval"), phase.get("seed"), phase.get("repair_seed"), *(a.get("result") for a in phase["attempts"])]
        output = next((o for entry in records if entry for o in entry["outputs"] if o["asset_id"] == asset_id), None)
        if not output:
            raise HTTPException(404, "该分件版本中没有此模型")
        asset, path = manager.asset(pid, asset_id, "model")
        parts = asset.get("meta", {}).get("character_parts", [])
        pairs = [[part["id"], part["covers"]] for part in parts if part.get("covers")]
        if not pairs:
            raise HTTPException(400, "请先标注并保存至少一组内外层覆盖关系")
        data = snapshot(path, output["sha256"])
    with TemporaryDirectory(prefix="rj-parts-") as directory:
        model = Path(directory) / "parts.glb"
        model.write_bytes(data)
        pair_file = model.with_suffix(".json")
        pair_file.write_text(json.dumps(pairs), encoding="utf-8")
        try:
            report = await manager.svc.blender.call("character_parts_check", path=str(model), pairs_file=str(pair_file), timeout=120)
        except OperationError as error:
            raise HTTPException(409, str(error)[:450]) from None
    return {**report, "asset_id": asset_id, "sha256": output["sha256"]}
