"""Opt-in, version-bound model requirements and measured delivery evidence.

MODEL_DELIVERY.json lives in the game, so changing requirements invalidates QA.
Reports live outside the game and cannot change the version they measure.
"""
import json
import math
import tempfile
import uuid
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import asset_lineage
from .modeling.gltf import read_glb
from .modeling.validation import audit_glb
from .operations import OperationError
from .storage import _atomic_write, content_revision, safe_join

MANIFEST = "MODEL_DELIVERY.json"
Extent = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=120)]


class ModelRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    target: str = Field(min_length=1, max_length=240)
    role: Literal["character", "vehicle", "weapon", "prop", "scenery"] | None = None
    unit: Literal["meter"] = "meter"
    up_axis: Literal["+Y"] = "+Y"
    dimensions_m: tuple[Extent, Extent, Extent] | None = None
    tolerance_m: float = Field(0.02, ge=0, le=1, allow_inf_nan=False)
    ground_origin: bool = False
    forward_axis: Literal["+X", "-X", "+Z", "-Z"] | None = None
    forward_marker: Name | None = None
    required_materials: list[Name] = Field(default_factory=list, max_length=64)
    max_materials: int | None = Field(None, ge=1, le=4096)
    max_triangles: int | None = Field(None, ge=1, le=100_000_000)
    collision_nodes: list[Name] = Field(default_factory=list, max_length=64)
    animations: list[Name] = Field(default_factory=list, max_length=64)
    require_runtime: bool = True

    @model_validator(mode="after")
    def valid_target(self):
        if ("\\" in self.target or self.target.startswith("/") or ":" in self.target
                or any(part in {"", ".", ".."} for part in self.target.split("/"))
                or not self.target.lower().endswith(".glb")):
            raise ValueError("target 须为规范化的工程相对 .glb 路径")
        if self.role in {"character", "vehicle", "weapon"} and not self.forward_axis:
            raise ValueError(f"{self.role} 模型需要声明 forward_axis")
        if self.forward_marker and not self.forward_axis:
            raise ValueError("forward_marker 需要同时声明 forward_axis")
        if self.dimensions_m is not None and not any(self.dimensions_m):
            raise ValueError("dimensions_m 至少一轴须大于零")
        return self


class DeliveryManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1] = Field(1, alias="schema")
    models: list[ModelRequirement] = Field(min_length=1, max_length=32)


def requirements(storage, pid):
    path = safe_join(storage.game_dir(pid), MANIFEST)
    if not path.exists():
        if any(_report_path(storage, pid, kind).exists() for kind in ("static", "runtime")):
            raise OperationError(f"已启用模型交付的工程缺少 {MANIFEST}，请恢复清单后重新验证。",
                                 error_code="DELIVERY_CONTRACT_MISSING")
        return []
    try:
        manifest = DeliveryManifest.model_validate_json(path.read_bytes())
        keys = [storage.game_file_key(pid, row.target) for row in manifest.models]
        if len(set(keys)) != len(keys):
            raise ValueError("模型目标路径重复")
        for row in manifest.models:
            safe_join(storage.game_dir(pid), row.target)
        return manifest.models
    except (OSError, ValueError) as error:
        raise OperationError(f"{MANIFEST} 无法解析：{error}", error_code="DELIVERY_CONTRACT_INVALID") from error


def _report_path(storage, pid, kind):
    return storage.project_dir(pid) / "runtime" / "model_delivery" / f"{kind}.json"


def _load(storage, pid, kind):
    try:
        value = json.loads(_report_path(storage, pid, kind).read_text("utf-8"))
        return value if (isinstance(value, dict) and value.get("schema") == 1
                         and isinstance(value.get("models"), list)) else {}
    except (OSError, ValueError):
        return {}


def _save(storage, pid, kind, report):
    path = _report_path(storage, pid, kind)
    archive = path.parent / f"{kind}_{uuid.uuid4().hex}.json"
    report["report_url"] = storage.url(pid, archive)
    _atomic_write(archive, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode())
    _atomic_write(path, json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False).encode())
    return report["report_url"]


def _check(passed, detail, **facts):
    return dict(status="passed" if passed else "failed", detail=detail, **facts)


def status(checks):
    values = [item.get("status", "unknown") for item in checks.values()]
    return "failed" if "failed" in values else "passed" if values and all(v == "passed" for v in values) else "unknown"


def measured_checks(spec, facts):
    """Checks of imported GLB geometry; no appearance or gameplay verdicts."""
    checks = {"geometry": _check(facts["triangles"] > 0, "默认场景中的实际网格", triangles=facts["triangles"]),
              "coordinates": dict(status="passed", detail="按 glTF 2.0 米 / +Y 约定读取；不证明物体的真实物理尺度")}
    if spec.dimensions_m:
        checks["dimensions"] = _check(all(abs(a - b) <= spec.tolerance_m + 1e-6
            for a, b in zip(facts["dimensions_m"], spec.dimensions_m)),
            "导入第 0 帧的实际顶点世界轴包围盒，顺序 X/Y/Z（米）", actual=facts["dimensions_m"],
            expected=list(spec.dimensions_m), tolerance=spec.tolerance_m)
    if spec.ground_origin:
        checks["ground_origin"] = _check(abs(facts["min_m"][1]) <= spec.tolerance_m + 1e-6,
            "几何底部是否位于原点高度 Y=0", actual=facts["min_m"][1], tolerance=spec.tolerance_m)
    if spec.max_triangles is not None:
        checks["triangle_budget"] = _check(facts["triangles"] <= spec.max_triangles,
            "默认场景实例的三角形数量", actual=facts["triangles"], maximum=spec.max_triangles)
    materials = facts["materials"]
    if spec.required_materials:
        missing = sorted(set(spec.required_materials) - set(materials))
        checks["materials"] = _check(not missing, "默认场景网格实际使用的材质名称", missing=missing, actual=materials)
    if spec.max_materials is not None:
        checks["material_budget"] = _check(len(materials) <= spec.max_materials,
            "默认场景使用的不同材质数量", actual=len(materials), maximum=spec.max_materials)
    if spec.collision_nodes:
        missing = [name for name in spec.collision_nodes if not any(
            node["name"] == name and node["triangles"] > 0 for node in facts["nodes"])]
        checks["collision_proxies"] = _check(not missing,
            "仅检查指定碰撞代理包含网格；物理引擎接入和碰撞行为须另行试玩", missing=missing)
    if spec.animations:
        missing = [name for name in spec.animations if not any(
            clip["name"] == name and clip["duration"] > 0 for clip in facts["animations"])]
        checks["animation_clips"] = _check(not missing,
            "检查导入的剪辑及非零时长；播放、循环和变形质量须另行验证", missing=missing,
            actual=facts["animations"])
    if spec.forward_axis:
        markers = [node for node in facts["nodes"] if node["name"] == spec.forward_marker]
        if not spec.forward_marker:
            checks["forward"] = dict(status="unknown", detail="无法由网格推断视觉正面；需提供指向正面的 forward_marker 节点")
        elif len(markers) != 1:
            checks["forward"] = _check(False, "正面标记必须唯一存在于默认场景", marker=spec.forward_marker)
        else:
            vector = markers[0]["position_m"]
            length = math.sqrt(sum(v * v for v in vector))
            axis = {"X": 0, "Z": 2}[spec.forward_axis[1]]
            aligned = length > 1e-8 and vector[axis] / length * (1 if spec.forward_axis[0] == "+" else -1) >= 0.999
            checks["forward"] = _check(aligned, "从导出原点到命名标记的方向；不自动判定视觉正面",
                marker=spec.forward_marker, position_m=vector, expected=spec.forward_axis)
    return checks


def measurement_scope(data):
    """Do not silently measure Blender's union of scenes/orphan collections."""
    document, _ = read_glb(data)
    scenes, nodes = document.get("scenes", []), document.get("nodes", [])
    if not isinstance(scenes, list) or not isinstance(nodes, list) or any(not isinstance(node, dict) for node in nodes):
        return dict(status="failed", detail="场景或节点结构无法读取")
    if len(scenes) != 1 or document.get("scene", 0) != 0:
        return dict(status="unknown", detail="当前测量要求单场景 GLB；请单独导出交付场景")
    if not isinstance(scenes[0], dict) or not isinstance(scenes[0].get("nodes", []), list):
        return dict(status="failed", detail="场景根节点列表无效")
    reachable, pending = set(), list(scenes[0].get("nodes", []))
    while pending:
        index = pending.pop()
        if type(index) is not int or index < 0 or index >= len(nodes):
            return dict(status="failed", detail="场景节点引用无效")
        if index in reachable:
            continue
        reachable.add(index)
        children = nodes[index].get("children", [])
        if not isinstance(children, list):
            return dict(status="failed", detail="场景子节点列表无效")
        pending.extend(children)
    if len(reachable) != len(nodes):
        return dict(status="unknown", detail="GLB 存在未接入交付场景的节点；请清理导出范围后再测量")
    return dict(status="passed", detail="单场景，所有导出节点均属于该场景")


async def inspect_models(services, pid):
    storage = services.storage
    specs = requirements(storage, pid)
    if not specs:
        return dict(configured=False, status="not_configured", models=[],
                    manifest=MANIFEST, manifest_schema=DeliveryManifest.model_json_schema())
    await services.scene_observer.refresh_imports(pid, required=False)
    revision = storage.game_revision(pid)
    imports = {storage.game_file_key(pid, row["target"]): row for row in asset_lineage.snapshot(storage, pid)}
    rows = []
    for spec in specs:
        receipt = imports.get(storage.game_file_key(pid, spec.target))
        checks = {"source_binding": _check(bool(receipt and receipt["status"] == "current"),
            "必须通过 import_asset 导入当前模型", observed=receipt["status"] if receipt else "not_imported")}
        row = dict(target=spec.target, checks=checks)
        rows.append(row)
        try:
            data = safe_join(storage.game_dir(pid), spec.target).read_bytes()
            row["asset_sha256"] = content_revision(data)
            # The worker receives exactly the bytes audited here, even during edits.
            with tempfile.TemporaryDirectory(prefix="ruojing-model-delivery-") as directory:
                path = Path(directory) / "model.glb"
                path.write_bytes(data)
                audit = audit_glb(path)
                checks.update(audit["checks"])
                if status(checks) != "passed":
                    row["issues"] = audit["errors"] + audit["warnings"]
                    continue
                checks["scene_scope"] = measurement_scope(data)
                if checks["scene_scope"]["status"] != "passed":
                    continue
                if not services.blender.executable():
                    checks["measurement"] = dict(status="not_run", detail="需要配置 Blender 才能测量实际几何")
                    continue
                async with services.lanes.use("blender"):
                    facts = await services.blender.call("delivery_inspect", path=str(path))
                row["facts"] = facts
                checks.update(measured_checks(spec, facts))
                if spec.forward_axis and not spec.forward_marker and receipt:
                    asset = storage.get_asset(pid, receipt["asset_id"])
                    meta = asset["meta"]
                    review = meta.get("orientation_review") or {}
                    if asset["source"] == "builtin" and meta.get("orientation_views"):
                        review = meta
                    if review.get("sha256") == row["asset_sha256"] and review.get("forward_axis") in {"+X", "-X", "+Z", "-Z"}:
                        checks["forward"] = _check(review["forward_axis"] == spec.forward_axis,
                            "按当前 GLB 指纹核对已评审的正面轴", expected=spec.forward_axis, actual=review["forward_axis"])
        except (OSError, ValueError, OperationError) as error:
            checks["measurement"] = dict(status="failed", detail=str(error))
    await services.scene_observer.refresh_imports(pid, required=False)
    with storage._lock:
        current = storage.game_revision(pid) == revision
        report = dict(schema=1, revision=revision, models=rows, stable=current)
        url = _save(storage, pid, "static", report)
    result = snapshot(storage, pid)
    result["report_url"] = url
    return result


def record_runtime(storage, pid, revision, result):
    specs = requirements(storage, pid)
    if not specs:
        return None
    samples = result.get("model_observations", [])
    rows = []
    for spec in specs:
        if not spec.require_runtime:
            continue
        path = safe_join(storage.game_dir(pid), spec.target)
        expected = content_revision(path.read_bytes()) if path.is_file() else None
        if result.get("engine") == "godot":
            observed = [row for row in samples if isinstance(row, dict) and row.get("target") == spec.target]
            check = _check(bool(expected and observed) and all(
                row.get("ok") is True and row.get("sha256") == expected for row in observed),
                "Godot 槽位实例、源文件指纹与可见网格检查，按步骤采样所要求的骨骼动作",
                steps=observed)
            rows.append(dict(target=spec.target, checks={"runtime_use": check}, asset_sha256=expected))
            continue
        candidates = [(index, row) for index, sample in enumerate(samples) if isinstance(sample, dict)
                      and sample.get("schema") == 1 and isinstance(sample.get("models"), list)
                      for row in sample["models"] if isinstance(row, dict) and row.get("target") == spec.target]
        match = next(((index, row) for index, row in candidates
                      if expected and row.get("sha256") == expected and row.get("attached") is True
                      and row.get("rendered") is True), None)
        check = (_check(bool(match), "至少一次采样中：加载字节一致、仍在场景树中、网格在该场景完成过绘制",
                         samples=len(candidates), sample=match[0] if match else None)
                 if candidates else dict(status="unknown", detail="未取得模型运行观测；请使用 vendor/ruojing-models.js 加载模型"))
        rows.append(dict(target=spec.target, checks={"runtime_use": check}, asset_sha256=expected))
    report = dict(schema=1, revision=revision, models=rows, scenario_ok=result["ok"],
                  evidence_id=result.get("id"), stable=storage.game_revision(pid) == revision)
    _save(storage, pid, "runtime", report)
    return snapshot(storage, pid)


def snapshot(storage, pid):
    specs = requirements(storage, pid)
    if not specs:
        return dict(configured=False, status="not_configured", models=[])
    revision = storage.game_revision(pid)
    static = _load(storage, pid, "static")
    runtime = _load(storage, pid, "runtime")
    rows = []
    for spec in specs:
        checks = {}
        for kind, report, required in (("static", static, True), ("runtime", runtime, spec.require_runtime)):
            if not required:
                continue
            valid = report.get("revision") == revision and report.get("stable") is True
            observed = next((row for row in report.get("models", []) if isinstance(row, dict)
                             and row.get("target") == spec.target), {}) if valid else {}
            if observed and isinstance(observed.get("checks"), dict) and observed["checks"]:
                checks.update(observed["checks"])
                if kind == "runtime" and report.get("scenario_ok") is not True:
                    checks["playtest"] = dict(status="failed", detail="提供运行观测的试玩未成功完成")
            else:
                checks[kind] = dict(status="not_run", detail="缺少当前工程版本的检查；请" +
                                    ("调用 check_model_delivery" if kind == "static" else
                                     "运行 Godot 工程校验" if storage.get_project(pid)["engine"] == "godot" else "调用 play_game"))
        rows.append(dict(target=spec.target, requirements=spec.model_dump(), status=status(checks), checks=checks))
    return dict(configured=True, revision=revision, status=status({row["target"]: row for row in rows}), models=rows,
                reports={kind: report.get("report_url") for kind, report in (("static", static), ("runtime", runtime))
                         if report.get("revision") == revision and report.get("stable") is True},
                scope="实际 GLB 几何和协作式运行观测；不替代外观、碰撞行为、动画表现或玩法验收")


def require_passed(storage, pid):
    result = snapshot(storage, pid)
    if result["configured"] and result["status"] != "passed":
        problems = [f"{row['target']} / {name}：{check.get('detail', '')}" for row in result["models"]
                    for name, check in row["checks"].items() if check.get("status") != "passed"]
        raise OperationError("模型交付尚未通过：" + "；".join(problems[:8]), error_code="ASSET_DELIVERY_UNVERIFIED")
