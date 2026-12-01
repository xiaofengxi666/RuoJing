"""Durable, human-gated character workflows attached to 3D canvas nodes."""
import copy
import hashlib
import json
import re
import shutil
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import unquote, urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from PIL import Image

from .canvas_api import ID, _read, require_canvas_revision
from .character_parts import PartChange
from .character_stages import ALL_STAGES, STAGE_MAP, stage_prompt, stage_spec, workflow_stages
from .character_methods import Tool, Route, METHOD_MAP, default_method, method_options, project_file, approved_project, requires_blender, fingerprints
from .modeling.gltf import read_glb, rig_report
from .modeling.vrm import AvatarMeta, validate_avatar
from .providers import image as image_providers, model3d as model_providers
from .run_status import ACTIVE as LIVE, AWAITING_USER
from .storage import _write_json, now, new_id, safe_join

router = APIRouter(prefix="/api/projects/{pid}/canvas/{nid}/character-workflow", tags=["character-workflow"])
Identifier = Annotated[str, Field(pattern=ID)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CreateIn(Strict):
    request_id: Identifier
    expected_canvas_revision: str | None = None
    reference_asset_id: Identifier | None = None
    source_model_id: Identifier | None = None
    brief: str = Field(min_length=2, max_length=3000)
    provider: Literal["", "tripo", "meshy", "hunyuan3d_local"] = ""
    candidate_count: int = Field(default=2, ge=1, le=4, strict=True)
    height_m: float = Field(default=1.7, ge=0.2, le=5, allow_inf_nan=False)
    delivery: Literal["glb", "vrm"] = "glb"
    avatar_meta: AvatarMeta | None = None
    route: Route = "refined"


class ChangeIn(Strict):
    request_id: Identifier
    expected_revision: int = Field(ge=1)
    version_id: Identifier
    stage: Literal["references", "candidates", "materials", "proportions", "rigging", "animation", "avatar"]


class StartIn(ChangeIn):
    feedback: str = Field(default="", max_length=2000)
    intent: Literal["produce", "edit"] = "produce"
    method: str = Field(default="", max_length=40)
    target_slots: list[Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]] = Field(default_factory=list, max_length=11)
    evidence_asset_id: Identifier | None = None


class ApproveIn(ChangeIn):
    attempt_id: Identifier
    selections: dict[str, Identifier] = Field(default_factory=dict, max_length=2)
    checks: list[str] = Field(min_length=1, max_length=8)
    notes: str = Field(default="", max_length=2000)


class ForkIn(ChangeIn):
    feedback: str = Field(default="", max_length=2000)
    target_slots: list[Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]] = Field(default_factory=list, max_length=11)


class RestoreIn(ChangeIn):
    pass


class EditCopyIn(ChangeIn):
    tool: Tool | None = None


class AvatarSettingsIn(ChangeIn):
    avatar_meta: AvatarMeta
    upgrade: bool = False


class ValidateIn(ChangeIn):
    attempt_id: Identifier


class AssemblyIn(ChangeIn):
    head_fraction: float = Field(default=.18, ge=.08, le=.55, allow_inf_nan=False)
    offset: list[Annotated[float, Field(ge=-2, le=2, allow_inf_nan=False)]] = Field(default_factory=lambda: [0, 0, 0], min_length=3, max_length=3)


class PartsIn(ChangeIn):
    stage: Literal["materials"]
    source_asset_id: Identifier
    parts: list[PartChange] = Field(min_length=1)


class ProportionIn(ChangeIn):
    source_asset_id: Identifier
    tool: Literal["web", "blender"] | None = None
    part_names: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(default_factory=list, max_length=40)
    scale: float = Field(default=1, ge=.2, le=3, allow_inf_nan=False)
    offset: list[Annotated[float, Field(ge=-2, le=2, allow_inf_nan=False)]] = Field(default_factory=lambda: [0, 0, 0], min_length=3, max_length=3)
    height_m: float = Field(ge=.2, le=5, allow_inf_nan=False)


class RepairIn(ChangeIn):
    source_asset_id: Identifier
    tool: Tool | None = None
    # 标准动作名 → 文件内动作序号；不填时只采用唯一、无歧义的同名候选
    clips: dict[Literal["idle", "walk"], Annotated[int, Field(ge=0, le=999, strict=True)]] = Field(default_factory=dict)


class RenderRowIn(Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    frames: list[Identifier] = Field(min_length=1, max_length=64)
    loop: bool = True


class RenderSequenceIn(ChangeIn):
    stage: Literal["animation"]
    renderer: Literal["ue", "unity", "blender", "other"]
    view: Literal["front", "side", "three_quarter", "turntable"]
    fps: int = Field(ge=1, le=60, strict=True)
    anchor: tuple[Annotated[float, Field(ge=0, le=1)], Annotated[float, Field(ge=0, le=1)]] = (.5, 1.)
    animations: list[RenderRowIn] = Field(min_length=1, max_length=9)


class OutputIn(Strict):
    slot: str = Field(pattern=r"^[a-z_]{1,40}$")
    asset_id: Identifier


class ProjectFileIn(Strict):
    tool: Tool
    path: str = Field(min_length=1, max_length=500)


class StageResult(Strict):
    outputs: list[OutputIn] = Field(min_length=1, max_length=24)
    summary: str = Field(min_length=2, max_length=2000)
    working_file: str = Field(default="", max_length=500)
    project_file: ProjectFileIn | None = None
    tool: Tool | None = None
    evidence_urls: list[str] = Field(default_factory=list, max_length=12)
    limitations: list[Annotated[str, Field(max_length=500)]] = Field(default_factory=list, max_length=12)


class ExternalIn(ChangeIn):
    result: StageResult
    edit_id: Identifier | None = None
    method: str = Field(default="", max_length=40)
    target_slots: list[Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]] = Field(default_factory=list, max_length=11)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def active_version(state):
    return next(v for v in state["versions"] if v["id"] == state["active_version_id"])


def next_stage(version):
    return next((s for s in version["stages"] if not s.get("approval")), None)


class CharacterWorkflows:
    def __init__(self, services, team=None):
        self.svc, self.storage, self.team = services, services.storage, team

    def path(self, pid, nid):
        try:
            self.storage.get_project(pid)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
        if not re.fullmatch(ID, nid):
            raise HTTPException(400, "无效的画布节点")
        return self.storage.project_dir(pid) / "character-workflows" / f"{nid}.json"

    def read(self, pid, nid):
        path = self.path(pid, nid)
        return json.loads(path.read_text("utf-8")) if path.is_file() else None

    def save(self, state):
        state["revision"] += 1
        state["updated_at"] = now()
        path = self.path(state["project_id"], state["node_id"])
        path.parent.mkdir(parents=True, exist_ok=True)
        _write_json(path, state)

    def run(self, rid):
        try:
            return self.team.get(rid) if self.team else self.storage.find_run(rid, include_events=False)
        except KeyError:
            return None

    def sync(self, state):
        changed = False
        for version in state["versions"]:
            for phase in version["stages"]:
                for attempt in phase["attempts"]:
                    if attempt.get("source") in {"proportions", "motion_bake"} and attempt["status"] in {"prepared", "running"}:
                        active = self.svc.__dict__.get("_character_operations", {}).get(attempt["id"])
                        if not active or active.done():
                            attempt.update(status="blocked", error="本机编辑已中断，原始工程保留，可以重新保存或应用调整")
                            changed = True
                    if not attempt.get("run_id"):
                        continue
                    run = self.run(attempt["run_id"])
                    if not run:
                        continue
                    status = run["status"]
                    outcome = ("review" if attempt.get("result") else "blocked") if status == "completed" else (
                        "paused" if status in AWAITING_USER else "running" if status in LIVE else "blocked")
                    patch = dict(run_status=status, status=outcome,
                                 error=run.get("error") or ("Agent 已结束，但没有登记完整产物。请查看任务结果后重做本阶段。" if outcome == "blocked" and status == "completed" else ""))
                    if any(attempt.get(k) != v for k, v in patch.items()):
                        attempt.update(patch)
                        changed = True
        if changed:
            self.save(state)

    def capabilities(self, provider=""):
        settings = self.svc.settings
        llm = settings.section("llm")
        local = urlsplit(llm.get("base_url", "")).hostname in {"localhost", "127.0.0.1", "::1"}
        images = [key for key, cls in image_providers.PROVIDERS.items() if cls(settings.get(f"image.{key}", {})).configured()]
        models = [key for key, cls in model_providers.PROVIDERS.items() if cls(settings.get(f"model3d.{key}", {})).configured()]
        return dict(llm=bool(llm.get("base_url") and llm.get("model") and (llm.get("api_key") or local)),
                    image=bool(images), model3d=provider in models if provider else bool(models),
                    image_reference=any(image_providers.PROVIDERS[key].supports_reference for key in images),
                    model_multiview=bool(provider in models and model_providers.PROVIDERS[provider].supports_multiview),
                    blender=bool(self.svc.blender.executable()), blender_live=bool(self.svc.library.blender_rt()["enabled"]),
                    tripo="tripo" in models, meshy="meshy" in models)

    def response(self, pid, nid):
        with self.storage._lock:
            state = self.read(pid, nid)
            if state:
                self.sync(state)
            ids = set()
            for version in (state or {}).get("versions", []):
                if version.get("reference_asset_id"):
                    ids.add(version["reference_asset_id"])
                ids.update(sheet["asset_id"] for sheet in version.get("render_sheets", []))
                for stage in version["stages"]:
                    ids.update(o["asset_id"] for o in stage.get("repair_seed", {}).get("outputs", []))
                    for attempt in stage["attempts"]:
                        ids.update(o["asset_id"] for o in attempt.get("result", {}).get("outputs", []))
                        if attempt.get("comparison_asset_id"):
                            ids.add(attempt["comparison_asset_id"])
                    ids.update(o["asset_id"] for o in (stage.get("approval") or {}).get("outputs", []))
                    if (stage.get("approval") or {}).get("working_asset_id"):
                        ids.add(stage["approval"]["working_asset_id"])
                    if source := approved_project(stage.get("approval") or {}):
                        ids.add(source["asset_id"])
            assets = [asset for asset in self.storage.list_assets(pid) if asset["id"] in ids]
            capabilities = self.capabilities(active_version(state)["provider"] if state else "")
            return dict(workflow=state, stages=ALL_STAGES, assets=assets, capabilities=capabilities,
                        parts_stage=stage_spec("materials", imported_parts=True),
                        route_stages={route: [stage_spec(s["id"], route) for s in ALL_STAGES] for route in ("refined", "quick", "free")},
                        methods={stage["id"]: method_options(stage["id"], capabilities) for stage in ALL_STAGES})

    @staticmethod
    def fingerprint(body):
        value = body.model_dump(exclude={"expected_revision", "expected_canvas_revision"})
        for key, default in (("delivery", "glb"), ("avatar_meta", None), ("route", "refined"), ("method", ""),
                             ("tool", None), ("source_model_id", None), ("evidence_asset_id", None)):
            if value.get(key) == default:
                value.pop(key, None)
        # Preserve receipts created before these optional studio fields existed.
        for key, default in (("intent", "produce"), ("notes", ""), ("edit_id", None), ("target_slots", [])):
            if value.get(key) == default:
                value.pop(key, None)
        if isinstance(value.get("result"), dict):
            for key in ("tool", "project_file"):
                if value["result"].get(key) is None:
                    value["result"].pop(key, None)
        payload = dict(operation=type(body).__name__, body=value)
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    def repeated(self, state, body):
        previous = state.get("receipts", {}).get(body.request_id)
        if previous and previous != self.fingerprint(body):
            raise HTTPException(409, "请求编号已用于其他操作")
        return bool(previous)

    def receipt(self, state, body):
        state.setdefault("receipts", {})[body.request_id] = self.fingerprint(body)

    def change(self, pid, nid, body):
        state = self.read(pid, nid)
        if not state:
            raise HTTPException(404, "请先创建角色工作流")
        self.sync(state)
        if self.repeated(state, body):
            return state, None, None
        if state["revision"] != body.expected_revision:
            raise HTTPException(409, "工作流已更新，请刷新后再操作")
        version = next((v for v in state["versions"] if v["id"] == body.version_id), None)
        if not version:
            raise HTTPException(404, "版本不存在")
        phase = next((s for s in version["stages"] if s["id"] == body.stage), None)
        if phase is None:
            raise HTTPException(404, "该版本没有此制作阶段")
        return state, version, phase

    def asset(self, pid, aid, kind=None):
        try:
            asset = self.storage.get_asset(pid, aid)
            path = self.storage.asset_path(pid, asset)
            if not path.is_file() or not path.stat().st_size or (kind and asset["kind"] != kind):
                raise ValueError()
            return asset, path
        except (KeyError, ValueError, OSError):
            raise HTTPException(400, "产物不存在或类型不匹配：" + aid) from None

    def create(self, pid, nid, body):
        with self.storage._lock:
            state = self.read(pid, nid)
            if state:
                if self.repeated(state, body):
                    return
                raise HTTPException(409, "该节点已经有工作流，请打开已有流程")
            doc, _ = _read(self.storage, pid)
            if not any(n["id"] == nid and n["type"] == "model3d" for n in (doc or {}).get("nodes", [])):
                raise HTTPException(400, "请先保存这个 3D 节点")
            if not body.reference_asset_id and not body.source_model_id:
                raise HTTPException(400, "请选择角色参考图或已有的分件 GLB")
            reference = self.asset(pid, body.reference_asset_id, "image")[1] if body.reference_asset_id else None
            stages = workflow_stages(body.delivery)
            if body.source_model_id:
                from . import character_parts
                imported = character_parts.register(self, pid, body.source_model_id)
                stages = stages[2:]
            version = dict(id=new_id("cv"), name="版本 1", created_at=now(), parent_id=None,
                           **body.model_dump(include={"brief", "reference_asset_id", "provider", "candidate_count", "height_m", "delivery", "avatar_meta", "route"}),
                           stages=[dict(id=s["id"], attempts=[], approval=None) for s in stages])
            if body.source_model_id:
                version.update(source_model_id=body.source_model_id, route="free")
                version["stages"][0]["attempts"].append(character_parts.attempt(imported, body.request_id, "已导入分件 GLB，请核对网格、材质和部件关系。"))
            if not version["provider"]:
                configured = [key for key, cls in model_providers.PROVIDERS.items() if cls(self.svc.settings.get(f"model3d.{key}", {})).configured()]
                default = self.svc.settings.get("model3d.default", "")
                version["provider"] = default if default in configured else next(iter(configured), "tripo")
            if reference:
                version["reference_sha256"] = digest(reference)
                frozen = self.freeze_asset(pid, dict(slot="source", asset_id=body.reference_asset_id, sha256=version["reference_sha256"]), "角色工作流原始参考")
                version["reference_asset_id"] = frozen["asset_id"]
            state = dict(version=1, project_id=pid, node_id=nid, revision=0, active_version_id=version["id"], versions=[version], receipts={})
            self.receipt(state, body)
            self.save(state)

    def verify_inputs(self, pid, version):
        if version.get("reference_asset_id"):
            _, reference = self.asset(pid, version["reference_asset_id"], "image")
            if digest(reference) != version["reference_sha256"]:
                raise HTTPException(409, "原始参考图内容已改变，请从参考阶段创建新版本")
        for phase in version["stages"]:
            approval = phase.get("approval")
            if not approval:
                break
            source = approved_project(approval)
            for output in [*approval["outputs"], *([source] if source else [])]:
                _, path = self.asset(pid, output["asset_id"])
                if digest(path) != output["sha256"]:
                    raise HTTPException(409, f"已确认的「{STAGE_MAP[phase['id']]['title']}」文件已改变，请从该阶段返工")

    def inputs(self, pid, version):
        values = {}
        for phase in version["stages"]:
            if approval := phase.get("approval"):
                values[phase["id"]] = dict(outputs=approval["outputs"])
                if source := approved_project(approval):
                    asset, path = self.asset(pid, source["asset_id"], "file")
                    values[phase["id"]]["project_file"] = dict(tool=source["tool"], path=str(path))
                    if source["tool"] == "blender":
                        values[phase["id"]]["working_file"] = str(path)
                values[phase["id"]]["tool"] = approval.get("tool", "blender" if approval.get("working_asset_id") else "other")
        return values

    def handoff(self, pid, nid, version_id, stage, method=""):
        with self.storage._lock:
            state = self.read(pid, nid)
            if not state:
                raise HTTPException(404, "工作流不存在")
            version = next((v for v in state["versions"] if v["id"] == version_id), None)
            if not version or stage not in STAGE_MAP:
                raise HTTPException(404, "版本或阶段不存在")
            phase = next((s for s in version["stages"] if s["id"] == stage), None)
            if phase is None:
                raise HTTPException(404, "该版本没有此阶段")
            if state["active_version_id"] != version_id or next_stage(version) is not phase:
                raise HTTPException(409, "只能交接当前待完成阶段")
            self.verify_inputs(pid, version)
            inputs = self.inputs(pid, version)
            paths = {version["reference_asset_id"]: str(self.asset(pid, version["reference_asset_id"])[1])} if version.get("reference_asset_id") else {}
            if version.get("source_model_id") and stage == "materials":
                inputs["current_edit"] = self.parts_edit_input(pid, self.source_result(pid, version, phase))
            for group in inputs.values():
                for output in group["outputs"]:
                    paths[output["asset_id"]] = str(self.asset(pid, output["asset_id"])[1])
            repair = self.repair_inputs(pid, version, phase, phase.get("repair_targets", []))
            for output in repair.get("previous_outputs", []):
                paths[output["asset_id"]] = str(self.asset(pid, output["asset_id"])[1])
            chosen = self.resolve_method(version, stage, method, "external")
            prompt = stage_prompt(version, stage, dict(id=new_id("external"), method=chosen["id"], tool=chosen["tool"], feedback=version.get("feedback", ""), **repair), inputs, self.storage.game_dir(pid))
            prompt += ("\n\n外部 Agent 交接说明：以上工具名为工作台内部接口；在外部聊天中使用你实际具备的等效工具，不能声称已经调用工作台。"
                       "完成后返回各槽位的实际文件路径、制作摘要、限制和来源工具；工程文件按所选路线要求提供。用户会导入图片/GLB并手动登记，不需要在外部调用 submit_character_stage。"
                       "下面是本机输入文件路径；如果你的环境不能访问，请先告知用户。\n" + json.dumps(paths, ensure_ascii=False))
            return dict(prompt=prompt)

    @staticmethod
    def resolve_method(version, stage, method="", mode="agent"):
        method = method or default_method(version, stage)
        # Uploading references/candidates is always possible without a generation service.
        if mode != "agent" and method in {"image_agent", "model_agent"}:
            method = "other"
        selected = METHOD_MAP.get(method)
        if not selected or stage not in selected["stages"] or mode not in selected["modes"]:
            raise HTTPException(400, "此做法不适用于当前阶段或执行方式")
        if version.get("route", "refined") == "refined" and stage not in {"references", "candidates"} and selected["tool"] != "blender":
            raise HTTPException(400, "精修路线保留 Blender 工程要求；其他工具请使用快速或自由路线")
        return selected

    def ensure_no_pending(self, phase):
        for attempt in phase["attempts"]:
            run = self.run(attempt["run_id"]) if attempt.get("run_id") else None
            if (run and run["status"] in LIVE) or attempt["status"] == "prepared" or (attempt.get("source") in {"proportions", "motion_bake"} and attempt["status"] == "running"):
                raise HTTPException(409, "本阶段还有执行中或待处理的任务，请先处理已有任务")

    def repair_inputs(self, pid, version, phase, targets, *, freeze=False):
        if not targets:
            return {}
        slots = {s["id"]: s for s in STAGE_MAP[phase["id"]]["slots"]}
        if phase["id"] not in {"references", "candidates"} or len(set(targets)) != len(targets) or not set(targets) <= slots.keys():
            raise HTTPException(400, "请选择本阶段需要重做的参考图或头身部件")
        source = next((a["result"] for a in reversed(phase["attempts"]) if a.get("result")), None) or phase.get("repair_seed")
        if not source:
            raise HTTPException(409, "先完成一次阶段制作，才能保留其他产物并局部返工")
        for key, slot in slots.items():
            if sum(o["slot"] == key for o in source["outputs"]) != (version["candidate_count"] if slot["select"] else 1):
                raise HTTPException(409, "原阶段的产物不完整，请重新制作整个阶段")
        retained = []
        for output in source["outputs"]:
            if digest(self.asset(pid, output["asset_id"])[1]) != output["sha256"]:
                raise HTTPException(409, "局部返工的原产物已改变，请重新登记")
            if output["slot"] not in targets:
                retained.append(self.freeze_asset(pid, output, "局部返工保留") if freeze else copy.deepcopy(output))
        return dict(target_slots=targets, retained_outputs=retained, previous_outputs=copy.deepcopy(source["outputs"]))

    def merge_repair(self, pid, attempt, body):
        targets = attempt.get("target_slots")
        if not targets:
            return body
        if any(o.slot not in targets for o in body.outputs):
            raise HTTPException(400, "局部返工只登记选中的槽位，其他产物由工作台保留")
        kept = attempt["retained_outputs"]
        for output in kept:
            if digest(self.asset(pid, output["asset_id"])[1]) != output["sha256"]:
                raise HTTPException(409, "保留的产物副本已改变，不能合并本次返工")
        return body.model_copy(update={"outputs": [*[OutputIn(slot=o["slot"], asset_id=o["asset_id"]) for o in kept], *body.outputs]})

    def external(self, pid, nid, body):
        with self.storage._lock:
            state, version, phase = self.change(pid, nid, body)
            if version is None:
                return
            if version["id"] != state["active_version_id"] or next_stage(version) is not phase:
                raise HTTPException(409, "只能登记活动版本的当前阶段")
            self.ensure_no_pending(phase)
            self.verify_inputs(pid, version)
            if len(phase["attempts"]) >= 12:
                raise HTTPException(409, "本阶段已保存 12 次尝试，请创建新版本后继续")
            edit = next((e for e in phase.get("edits", []) if e["id"] == body.edit_id), None) if body.edit_id else None
            if body.edit_id:
                latest = phase["attempts"][-1]["id"] if phase["attempts"] else None
                if not edit or edit.get("submitted_at") or edit["base_attempt_id"] != latest or body.result.working_file != edit["working_file"]:
                    raise HTTPException(409, "编辑副本已被使用或阶段产物已更新，请重新准备编辑副本")
            repair = self.repair_inputs(pid, version, phase, body.target_slots or phase.get("repair_targets", []), freeze=True)
            chosen = self.resolve_method(version, phase["id"], body.method or (edit.get("tool", "blender") if edit else ""), "external")
            tool = body.result.tool or ("blender" if body.result.working_file else chosen["tool"])
            result = self.validate_result(pid, version, phase["id"], self.merge_repair(pid, repair, body.result), tool=tool)
            if version.get("source_model_id") and phase["id"] == "materials":
                previous = next((a["result"] for a in reversed(phase["attempts"]) if a.get("result")), phase.get("repair_seed"))
                if previous and previous["outputs"][0]["asset_id"] != result["outputs"][0]["asset_id"]:
                    repair["comparison_asset_id"] = previous["outputs"][0]["asset_id"]
            phase["attempts"].append(dict(id=new_id("ca"), request_id=body.request_id, run_id=None,
                source="blender" if edit and tool == "blender" else "external", tool=tool, method=chosen["id"], status="review", run_status=None, created_at=now(), feedback="", error="", result=result, **repair))
            phase.pop("repair_targets", None)
            if edit:
                edit["submitted_at"] = now()
            self.receipt(state, body)
            self.save(state)

    def source_result(self, pid, version, phase):
        """Resolve the actual local editing source without altering confirmed files."""
        latest = next((a for a in reversed(phase["attempts"]) if a.get("result")), None)
        if latest and latest.get("result"):
            result = latest["result"]
            for output in result["outputs"]:
                if digest(self.asset(pid, output["asset_id"])[1]) != output["sha256"]:
                    raise HTTPException(409, "当前产物已改变，请重新登记后再编辑")
            working = project_file(result)
            if working:
                path = safe_join(self.storage.game_dir(pid), working["path"])
                if not path.is_file() or digest(path) != working["sha256"]:
                    raise HTTPException(409, "当前 Blender 工程已改变，请重新登记后再编辑")
                return dict(outputs=result["outputs"], project_file={**working, "path": str(path)},
                            working_file=str(path) if working["tool"] == "blender" else None, sha256=working["sha256"])
            return dict(outputs=result["outputs"], project_file=None, working_file=None)
        # A branch can continue from the original stage's confirmed result.
        seed = phase.get("seed")
        if version.get("source_model_id") and phase["id"] == "materials":
            repair = phase.get("repair_seed", {})
            seed = seed or (repair if repair.get("attempt_id") else {"outputs": repair.get("outputs", [])})
        candidates = [seed, *[s.get("approval") for s in reversed(version["stages"][:version["stages"].index(phase)])]]
        for approval in candidates:
            if approval and approval.get("outputs"):
                for output in approval["outputs"]:
                    if digest(self.asset(pid, output["asset_id"])[1]) != output["sha256"]:
                        raise HTTPException(409, "编辑来源模型已改变，请重新选择版本")
                source = approved_project(approval)
                if source:
                    _, path = self.asset(pid, source["asset_id"], "file")
                    if digest(path) != source["sha256"]:
                        raise HTTPException(409, "编辑来源工程已改变，请重新选择版本")
                    return dict(outputs=approval["outputs"], project_file={**source, "path": str(path)},
                                working_file=str(path) if source["tool"] == "blender" else None, sha256=source["sha256"])
                return dict(outputs=approval["outputs"], project_file=None, working_file=None)
        return None

    def parts_edit_input(self, pid, source):
        if not source or not source["outputs"]:
            raise HTTPException(409, "还没有已登记的分件模型")
        asset, path = self.asset(pid, source["outputs"][0]["asset_id"], "model")
        return {**source, "model_path": str(path), "parts": asset.get("meta", {}).get("character_parts", [])}

    def edit_copy(self, pid, nid, body):
        with self.storage._lock:
            state, version, phase = self.change(pid, nid, body)
            if version is None:
                return
            if state["active_version_id"] != version["id"] or next_stage(version) is not phase or phase["id"] in {"references", "candidates"}:
                raise HTTPException(409, "请在当前待完成的模型制作阶段准备编辑副本；已确认阶段请先建立新版本")
            self.ensure_no_pending(phase)
            self.verify_inputs(pid, version)
            source = self.source_result(pid, version, phase)
            if not source or (version.get("route", "refined") == "refined" and not source.get("working_file")):
                raise HTTPException(400, "还没有可编辑工程，请先让建模 Agent 完成本阶段并保存 .blend")
            if len(phase.get("edits", [])) >= 12:
                raise HTTPException(409, "本阶段已有 12 个编辑副本，请创建新版本继续")
            eid = new_id("edit")
            project = source.get("project_file")
            if project and body.tool and body.tool != project["tool"]:
                project = None
            if project:
                original = Path(project["path"])
                suffix, expected = original.suffix, project["sha256"]
            else:
                if len(source["outputs"]) != 1:
                    raise HTTPException(400, "头身仍为独立候选，请先在所选工具拼装并导回一个 GLB")
                original = self.asset(pid, source["outputs"][0]["asset_id"], "model")[1]
                suffix, expected = original.suffix, source["outputs"][0]["sha256"]
            relative = f"character-studio/{version['id']}/{phase['id']}/{eid}/working{suffix}"
            target = safe_join(self.storage.game_dir(pid), relative)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(original, target)
            if digest(target) != expected:
                raise HTTPException(409, "复制期间工程已改变，请重新登记最新工程")
            tool = body.tool or (project["tool"] if project else "other")
            working = str(Path(relative).with_suffix(".blend")).replace("\\", "/") if tool == "blender" else ""
            phase.setdefault("edits", []).append(dict(id=eid, created_at=now(), request_id=body.request_id,
                base_attempt_id=phase["attempts"][-1]["id"] if phase["attempts"] else None,
                working_file=working, project_file=dict(tool=project["tool"], path=relative) if project else None,
                input_file=relative, tool=tool, absolute_path=str(target), directory=str(target.parent), source_sha256=expected))
            self.receipt(state, body)
            self.save(state)

    def restore(self, pid, nid, body):
        with self.storage._lock:
            state, version, _ = self.change(pid, nid, body)
            if version is None:
                return
            for candidate in state["versions"]:
                for phase in candidate["stages"]:
                    self.ensure_no_pending(phase)
            self.verify_inputs(pid, version)
            previous = state["active_version_id"]
            state["active_version_id"] = version["id"]
            state.setdefault("restorations", []).append(dict(from_version_id=previous, to_version_id=version["id"], at=now()))
            state["restorations"] = state["restorations"][-100:]
            self.receipt(state, body)
            self.save(state)

    def avatar_settings(self, pid, nid, body):
        with self.storage._lock:
            state, version, _ = self.change(pid, nid, body)
            if version is None:
                return
            if version["id"] != state["active_version_id"]:
                raise HTTPException(409, "请先恢复此版本，再修改交付信息")
            for phase in version["stages"]:
                self.ensure_no_pending(phase)
            if body.upgrade:
                if version.get("delivery") == "vrm" or not all(s.get("approval") for s in version["stages"]):
                    raise HTTPException(409, "完成 GLB 工作流后才能保留原版并扩展为 VRM 版本")
                if len(state["versions"]) >= 20:
                    raise HTTPException(409, "已保留 20 个版本，请创建新的 3D 节点")
                self.verify_inputs(pid, version)
                original = version
                version = copy.deepcopy(original)
                version.update(id=new_id("cv"), name=f"版本 {len(state['versions']) + 1}", parent_id=original["id"],
                    created_at=now(), delivery="vrm", forked_from="avatar")
                version["stages"].append(dict(id="avatar", attempts=[], approval=None))
                version.pop("final_asset_id", None); version.pop("completed_at", None)
                version.pop("delivery_package", None)
                version.pop("render_sheets", None)
                state["versions"].append(version); state["active_version_id"] = version["id"]
            elif version.get("delivery") != "vrm" or any(s["id"] == "avatar" and s["attempts"] for s in version["stages"]):
                raise HTTPException(409, "请在 VRM 阶段开始前保存信息；已开始制作时请从 VRM 阶段建立新版本")
            version["avatar_meta"] = body.avatar_meta.model_dump()
            self.receipt(state, body); self.save(state)

    def launch(self, state, version, phase, attempt):
        pid = state["project_id"]
        metadata = dict(node_id=state["node_id"], version_id=version["id"], stage=phase["id"], attempt_id=attempt["id"])
        payload = attempt["submission"]
        run = self.team.gateway.start_once(pid, payload, channel="character-workflow", request_id=attempt["request_id"],
            start=lambda submission, identity: self.team.start(pid, **payload, character_stage=metadata,
                persist_project_settings=False, submission=submission, identity=identity,
                conversation_id=self.storage.conversations.active_id(pid)))
        attempt.update(run_id=run["id"], run_status=run["status"], status="running", error="")
        self.save(state)

    def start(self, pid, nid, body):
        with self.storage._lock:
            state, version, phase = self.change(pid, nid, body)
            if version is None:
                version = next(v for v in state["versions"] if v["id"] == body.version_id)
                phase = next(s for s in version["stages"] if s["id"] == body.stage)
                attempt = next((a for a in phase["attempts"] if a["request_id"] == body.request_id), None)
                if attempt and attempt["status"] == "prepared" and not self.run(attempt["run_id"]):
                    self.launch(state, version, phase, attempt)
                return
            if version["id"] != state["active_version_id"] or next_stage(version) is not phase:
                raise HTTPException(409, "请先确认前一阶段；修改已确认的阶段需要创建新版本")
            if phase["id"] == "avatar" and not version.get("avatar_meta"):
                raise HTTPException(400, "请先在工作台保存角色名称、作者与使用条件")
            self.verify_inputs(pid, version)
            part_edit = bool(version.get("source_model_id") and phase["id"] == "materials")
            if body.evidence_asset_id:
                if not part_edit or body.intent != "edit":
                    raise HTTPException(400, "检查截图仅用于分件装配的 Blender 编辑任务")
                self.asset(pid, body.evidence_asset_id, "image")
            chosen = self.resolve_method(version, phase["id"], "blender" if body.intent == "edit" else body.method)
            capabilities = self.capabilities(version["provider"])
            labels = dict(llm="大语言模型连接", image="图片生成服务", image_reference="支持参考图编辑的图片服务", model3d="所选 3D 生成服务", blender="Blender 路径", blender_live="扩展中的 Blender 实时通道", tripo="Tripo 绑骨服务", meshy="Meshy 绑骨服务")
            required = STAGE_MAP[phase["id"]]["requires"] if version.get("route", "refined") == "refined" else chosen["requires"]
            missing = [labels[key] for key in required if not capabilities[key]]
            if body.intent == "edit":
                if phase["id"] in {"references", "candidates"}:
                    raise HTTPException(400, "此阶段请先完成图片与候选选择，之后进入 Blender 编辑")
                missing = [labels[key] for key in ("llm", "blender", "blender_live") if not capabilities[key]]
            if missing:
                raise HTTPException(400, "开始本阶段前请配置：" + "、".join(missing))
            if phase["attempts"]:
                previous = phase["attempts"][-1]
                if previous.get("source") in {"proportions", "motion_bake"} and previous["status"] in {"prepared", "running"}:
                    raise HTTPException(409, "比例调整仍在执行，请等待实际文件保存完成")
                run = self.run(previous["run_id"]) if previous.get("run_id") else None
                if run and run["status"] in LIVE:
                    raise HTTPException(409, "当前阶段仍在执行或等待恢复，请先处理已有任务")
                if previous["status"] == "prepared" and not run:
                    self.launch(state, version, phase, previous)
                    return
            if len(phase["attempts"]) >= 12:
                raise HTTPException(409, "本阶段已保存 12 次尝试，请创建新版本后继续")
            attempt = dict(id=new_id("ca"), request_id=body.request_id,
                           run_id=self.team.gateway.identity(pid, "character-workflow", body.request_id),
                           status="prepared", run_status="queued", created_at=now(), feedback=body.feedback or version.get("feedback", ""), error="")
            attempt.update(method=chosen["id"], tool=version["provider"] if chosen["id"] == "model_agent" and version["provider"] in {"tripo", "meshy"} else chosen["tool"])
            targets = body.target_slots or phase.get("repair_targets", [])
            attempt.update(self.repair_inputs(pid, version, phase, targets, freeze=True))
            inputs = self.inputs(pid, version)
            if body.intent == "edit" or part_edit:
                source = self.source_result(pid, version, phase)
                if source and source.get("working_file"):
                    # Give the Agent its own source copy, not a mutable previous attempt.
                    target = safe_join(self.storage.game_dir(pid), f"character-studio/{version['id']}/{phase['id']}/{attempt['id']}/input.blend")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(source["working_file"], target)
                    if digest(target) != source["sha256"]:
                        raise HTTPException(409, "复制期间工程已改变，请重新登记最新工程")
                    inputs["current_edit"] = {**source, "working_file": str(target)}
                if part_edit:
                    current = self.parts_edit_input(pid, source)
                    target = safe_join(self.storage.game_dir(pid), f"character-studio/{version['id']}/{phase['id']}/{attempt['id']}/input.glb")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(current["model_path"], target)
                    if digest(target) != source["outputs"][0]["sha256"]:
                        raise HTTPException(409, "复制期间分件模型已改变，请重新登记最新模型")
                    inputs["current_edit"] = {**current, **inputs.get("current_edit", {}), "model_path": str(target)}
                    attempt.update(previous_outputs=source["outputs"], comparison_asset_id=source["outputs"][0]["asset_id"])
                attempt["intent"] = "edit"
            attachments = [dict(kind="asset", ref=asset_id) for asset_id in
                           dict.fromkeys([version.get("reference_asset_id"), body.evidence_asset_id]) if asset_id]
            attempt["submission"] = dict(prompt=stage_prompt(version, phase["id"], attempt, inputs, self.storage.game_dir(pid)),
                mode="expert", role=STAGE_MAP[phase["id"]]["role"], quality="high", production_route="auto",
                attachments=attachments, goal_mode=False, knowledge_enabled=False)
            if body.intent == "edit":
                source_note = "从 current_edit 的独立工程或 GLB 副本继续。" if part_edit else "优先从 current_edit 的独立工程副本继续；没有本阶段工程时使用已确认的上游输入制作。"
                attempt["submission"]["prompt"] += "\n本次为 Blender 编辑。" + source_note + "按用户反馈修改已有造型，不重新生成替代角色。修改后保存本次 working.blend、导出 GLB、登记产物并停下等待效果确认。"
            phase["attempts"].append(attempt)
            self.receipt(state, body)
            self.save(state)  # Durable admission before any model/provider operation.
            try:
                self.launch(state, version, phase, attempt)
            except (ValueError, OSError) as error:
                attempt["error"] = str(error)[:1000]
                self.save(state)
                raise HTTPException(409, "任务尚未确认启动，可继续提交：" + str(error)[:300]) from None

    def validate_result(self, pid, version, stage, body, tool=None):
        spec = STAGE_MAP[stage]
        tool = body.tool or tool or (body.project_file.tool if body.project_file else "blender" if body.working_file or stage not in {"references", "candidates"} and version.get("route", "refined") == "refined" else "other")
        if not any(method["tool"] == tool and stage in method["stages"] for method in METHOD_MAP.values()):
            raise HTTPException(400, "此工具不适合本阶段的产物契约")
        avatar_report = None
        groups = {slot["id"]: [] for slot in spec["slots"]}
        seen, outputs = set(), []
        for entry in body.outputs:
            slot = next((s for s in spec["slots"] if s["id"] == entry.slot), None)
            if not slot or entry.asset_id in seen:
                raise HTTPException(400, "产物槽位无效或同一个资产被重复登记")
            asset, path = self.asset(pid, entry.asset_id, slot["kind"])
            if slot["kind"] == "image":
                try:
                    with Image.open(path) as picture:
                        picture.verify()
                except (OSError, ValueError):
                    raise HTTPException(400, "参考产物不是可读取的图片") from None
            if slot["kind"] == "model":
                expected_format = ".vrm" if stage == "avatar" else ".glb"
                if path.suffix.lower() != expected_format or path.stat().st_size > 200 * 1024 * 1024:
                    raise HTTPException(400, f"请提交 200 MB 内的 {expected_format} 模型")
                data = path.read_bytes()
                try:
                    gltf, _ = read_glb(data)
                    if not gltf.get("meshes"):
                        raise ValueError("缺少网格")
                    if stage == "avatar":
                        avatar_report = validate_avatar(data)
                        saved_meta = version.get("avatar_meta")
                        if not saved_meta:
                            raise ValueError("请先在工作台保存作者和使用条件")
                        from .modeling.vrm import meta_document
                        actual_meta = gltf["extensions"]["VRMC_vrm"]["meta"]
                        if any(actual_meta.get(k) != v for k, v in meta_document(AvatarMeta(**saved_meta)).items()):
                            raise ValueError("VRM 的作者或使用条件与工作台保存的信息不一致")
                    if stage in {"rigging", "animation", "avatar"}:
                        report = rig_report(data)
                        clips = {clip["name"] for clip in report["clips"] if clip["duration"] > 0 and clip["channels"]}
                        if not report["skinned"] or not {"idle", "walk"} <= clips:
                            raise ValueError("需要真实骨架、蒙皮和 idle / walk 动画")
                        bound = [node for node in gltf.get("nodes", []) if "skin" in node and "mesh" in node]
                        if not any(0 <= node["skin"] < len(gltf.get("skins", [])) and
                                   any({"JOINTS_0", "WEIGHTS_0"} <= set(p.get("attributes", {}))
                                       for p in gltf["meshes"][node["mesh"]].get("primitives", [])) for node in bound):
                            raise ValueError("模型网格尚未绑定蒙皮权重")
                except (ValueError, KeyError, IndexError, TypeError) as error:
                    raise HTTPException(400, "模型尚不能作为本阶段产物：" + str(error)[:200]) from None
            groups[entry.slot].append(entry.asset_id)
            seen.add(entry.asset_id)
            outputs.append(dict(slot=entry.slot, asset_id=entry.asset_id, sha256=digest(path)))
        for slot in spec["slots"]:
            required = version["candidate_count"] if slot["select"] else 1
            if len(groups[slot["id"]]) != required:
                raise HTTPException(400, f"「{slot['label']}」需要 {required} 个真实产物，当前 {len(groups[slot['id']])} 个")
        working = project = None
        requested = body.project_file
        if requested and requested.tool != tool:
            raise HTTPException(400, "工程文件的工具与实际来源不一致")
        if body.working_file and (tool != "blender" or requested and requested.path != body.working_file):
            raise HTTPException(400, "working_file 只用于同一路径的 Blender 工程")
        required = stage in {"materials", "proportions", "rigging", "animation", "avatar"} and (version.get("route", "refined") == "refined" or tool == "blender")
        if required and tool != "blender":
            raise HTTPException(400, "精修路线仍需登记 Blender 产物与工程")
        project_path = requested.path if requested else body.working_file
        if required or project_path:
            try:
                path = safe_join(self.storage.game_dir(pid), project_path)
                with path.open("rb") as source:
                    header = source.read(7)
                    valid = bool(header) and (path.suffix.lower() == ".blend" and header == b"BLENDER" if tool == "blender" else path.suffix.lower() != ".blend")
                if not valid:
                    raise ValueError("工程格式与所选工具不一致")
                project = dict(tool=tool, path=path.relative_to(self.storage.game_dir(pid)).as_posix(), sha256=digest(path), url=self.storage.url(pid, path))
                if tool == "blender":
                    working = {key: value for key, value in project.items() if key != "tool"}
            except (ValueError, OSError):
                raise HTTPException(400, "缺少有效的 .blend 工程，请在当前项目内保存未压缩源文件" if tool == "blender" else "工程文件不存在或不属于当前项目") from None
        evidence = []
        for url in body.evidence_urls:
            parsed = urlsplit(url)
            prefix = f"/files/{pid}/"
            if parsed.scheme or parsed.netloc or not parsed.path.startswith(prefix):
                raise HTTPException(400, "评审证据必须属于当前项目")
            try:
                relative = unquote(parsed.path[len(prefix):])
                path = safe_join(self.storage.game_dir(pid), relative[5:]) if relative.startswith("game/") else safe_join(self.storage.project_dir(pid), relative)
                if not path.is_file():
                    raise ValueError()
            except (ValueError, OSError):
                raise HTTPException(400, "评审证据文件不存在") from None
            evidence.append(self.storage.url(pid, path))
        if version.get("source_model_id") and stage == "materials":
            from . import character_parts
            outputs = [character_parts.register(self, pid, o["asset_id"], o["sha256"]) for o in outputs]
        return dict(outputs=outputs, tool=tool, project_file=project, working_file=working, evidence_urls=evidence, summary=body.summary, limitations=body.limitations,
                    **({"avatar_report": avatar_report} if avatar_report else {}))

    def publish(self, pid, run_id, body):
        with self.storage._lock:
            run = self.run(run_id)
            meta = (run or {}).get("character_stage")
            if not meta or run["project_id"] != pid:
                raise HTTPException(400, "只有角色工作流阶段任务可以登记产物")
            state = self.read(pid, meta["node_id"])
            version = next((v for v in state["versions"] if v["id"] == meta["version_id"]), None) if state else None
            if not version or state["active_version_id"] != version["id"]:
                raise HTTPException(409, "任务所属版本已不再活动")
            phase = next(s for s in version["stages"] if s["id"] == meta["stage"])
            attempt = next((a for a in phase["attempts"] if a["id"] == meta["attempt_id"] and a["run_id"] == run_id), None)
            if not attempt or phase["attempts"][-1] is not attempt or phase.get("approval"):
                raise HTTPException(409, "本次尝试已被替代或已经确认")
            result = self.validate_result(pid, version, phase["id"], self.merge_repair(pid, attempt, body), tool=attempt.get("tool"))
            if attempt.get("result") != result:
                attempt["result"] = result
                attempt["tool"] = result["tool"]
                phase.pop("repair_targets", None)
                self.save(state)
            return dict(registered=True, stage=phase["id"], outputs=result["outputs"], next="等待 Agent 结束，再由用户检查并确认；不能自行进入下一阶段")

    def freeze_asset(self, pid, output, label):
        asset, path = self.asset(pid, output["asset_id"])
        if digest(path) != output["sha256"]:
            raise HTTPException(409, "待确认产物已改变，请重新登记后再确认")
        target = self.storage.new_asset_path(pid, asset["kind"], path.suffix, "character_approved")
        shutil.copyfile(path, target)
        preview = target if asset["kind"] == "image" else None
        prefix = f"/files/{pid}/"
        source_preview = urlsplit(asset.get("preview_url") or "").path
        if not preview and source_preview.startswith(prefix):
            original_preview = safe_join(self.storage.project_dir(pid), unquote(source_preview[len(prefix):]))
            if original_preview.is_file():
                preview = self.storage.new_asset_path(pid, "image", original_preview.suffix, "character_preview")
                shutil.copyfile(original_preview, preview)
        frozen = self.storage.add_asset(pid, asset["kind"], target, name=label + " · " + asset["name"], source="character_workflow",
            preview=preview,
            meta={**copy.deepcopy(asset.get("meta", {})), "source_asset_id": asset["id"], "sha256": output["sha256"]})
        return {**output, "asset_id": frozen["id"], "source_asset_id": asset["id"]}

    def approve(self, pid, nid, body):
        with self.storage._lock:
            state, version, phase = self.change(pid, nid, body)
            if version is None:
                return
            if state["active_version_id"] != version["id"] or next_stage(version) is not phase:
                raise HTTPException(409, "只能确认活动版本的当前阶段")
            attempt = phase["attempts"][-1] if phase["attempts"] else None
            if not attempt or attempt["id"] != body.attempt_id or attempt["status"] != "review":
                raise HTTPException(409, "Agent 尚未结束或尚未提交完整产物")
            spec = stage_spec(phase["id"], version.get("route", "refined"), imported_parts=bool(version.get("source_model_id")))
            result = attempt["result"]
            if phase is version["stages"][-1]:
                report = attempt.get("validation") or {}
                expected = fingerprints(result)
                if report.get("status") != "passed" or report.get("fingerprints") != expected:
                    raise HTTPException(409, "最终交付需要先通过实际 Blender 检查，再确认外观" if requires_blender(version, result) else "最终交付需要结构与测量检查通过，再确认外观")
                if report.get("layers") and any(report["layers"].get(layer, {}).get("status") != "passed" for layer in
                    (["structure", "measurement", "tool"] if requires_blender(version, result) else ["structure", "measurement"])):
                    raise HTTPException(409, "最终交付的必要检查层尚未通过，不能将无法判断记为合格")
            if set(body.checks) != set(spec["checks"]):
                raise HTTPException(400, "请逐项检查并确认本阶段的验收项")
            selected = []
            for slot in spec["slots"]:
                options = [o for o in result["outputs"] if o["slot"] == slot["id"]]
                if slot["select"]:
                    options = [o for o in options if o["asset_id"] == body.selections.get(slot["id"])]
                    if len(options) != 1:
                        raise HTTPException(400, f"请选择一个{slot['label']}")
                selected.extend(options)
            self.verify_inputs(pid, version)
            # Validate all inputs before copying anything. Approved bytes are separate from working assets.
            for output in selected:
                if digest(self.asset(pid, output["asset_id"])[1]) != output["sha256"]:
                    raise HTTPException(409, "产物在登记后被修改，请让 Agent 重新登记")
            working = project_file(result)
            if working:
                try:
                    valid = digest(safe_join(self.storage.game_dir(pid), working["path"])) == working["sha256"]
                except OSError:
                    valid = False
                if not valid:
                    raise HTTPException(409, "Blender 工程在登记后被修改或删除，请重新登记")
            approval = dict(attempt_id=attempt["id"], at=now(), checks=body.checks, selections=body.selections, notes=body.notes,
                            tool=result.get("tool", "blender" if working else "other"), outputs=[self.freeze_asset(pid, o, version["name"] + " / " + spec["short"]) for o in selected])
            if attempt.get("validation"):
                approval["validation"] = copy.deepcopy(attempt["validation"])
            if working:
                suffix = Path(working["path"]).suffix
                target = self.storage.new_asset_path(pid, "file", suffix, "character_approved")
                shutil.copyfile(safe_join(self.storage.game_dir(pid), working["path"]), target)
                asset = self.storage.add_asset(pid, "file", target, name=version["name"] + " / " + spec["short"] + suffix, source="character_workflow")
                approval["project_file"] = dict(tool=working["tool"], asset_id=asset["id"], path=asset["path"], sha256=working["sha256"], url=asset["url"])
                if working["tool"] == "blender":
                    approval.update(working_asset_id=asset["id"], working_sha256=working["sha256"])
            phase["approval"] = approval
            if phase is version["stages"][-1]:
                version.update(final_asset_id=approval["outputs"][0]["asset_id"], completed_at=now())
            self.receipt(state, body)
            self.save(state)

    def fork(self, pid, nid, body):
        with self.storage._lock:
            state, original, _ = self.change(pid, nid, body)
            if original is None:
                return
            if len(state["versions"]) >= 20:
                raise HTTPException(409, "已保留 20 个版本，请在新的 3D 节点中继续")
            for phase in active_version(state)["stages"]:
                for attempt in phase["attempts"]:
                    run = self.run(attempt["run_id"]) if attempt.get("run_id") else None
                    if (run and run["status"] in LIVE) or attempt["status"] == "prepared" or (attempt.get("source") in {"proportions", "motion_bake"} and attempt["status"] == "running"):
                        raise HTTPException(409, "当前版本还有执行中或待处理的任务，请先结束它再返工")
            stages = original["stages"]
            index = next(i for i, stage in enumerate(stages) if stage["id"] == body.stage)
            if any(not s.get("approval") for s in original["stages"][:index]):
                raise HTTPException(409, "返工起点之前的阶段尚未确认")
            if body.target_slots:
                self.repair_inputs(pid, original, original["stages"][index], body.target_slots)
            version = copy.deepcopy(original)
            version.update(id=new_id("cv"), name=f"版本 {len(state['versions']) + 1}", parent_id=original["id"],
                           created_at=now(), feedback=body.feedback, forked_from=body.stage)
            version.pop("final_asset_id", None)
            version.pop("delivery_package", None)
            version.pop("render_sheets", None)
            version.pop("completed_at", None)
            version["stages"][index:] = [dict(id=s["id"], attempts=[], approval=None) for s in stages[index:]]
            original_phase = original["stages"][index]
            repair_seed = next((a["result"] for a in reversed(original_phase["attempts"]) if a.get("result")), None) or original_phase.get("repair_seed")
            if original.get("source_model_id") and body.stage == "materials":
                repair_seed = original_phase.get("approval") or repair_seed
            if repair_seed:
                version["stages"][index]["repair_seed"] = copy.deepcopy(repair_seed)
            if body.target_slots:
                version["stages"][index]["repair_targets"] = body.target_slots
            if source := original["stages"][index].get("approval"):
                version["stages"][index]["seed"] = copy.deepcopy(source)
            state["versions"].append(version)
            state["active_version_id"] = version["id"]
            self.receipt(state, body)
            self.save(state)


def manager(request):
    return CharacterWorkflows(request.app.state.services, request.app.state.team)


@router.get("")
def get_workflow(request: Request, pid: str, nid: str):
    return manager(request).response(pid, nid)


@router.post("")
async def create_workflow(request: Request, pid: str, nid: str, body: CreateIn):
    svc = manager(request)
    if not svc.read(pid, nid):
        require_canvas_revision(request, pid, body.expected_canvas_revision)
    svc.create(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/start")
async def start_stage(request: Request, pid: str, nid: str, body: StartIn):
    svc = manager(request)
    svc.start(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/approve")
async def approve_stage(request: Request, pid: str, nid: str, body: ApproveIn):
    svc = manager(request)
    svc.approve(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/fork")
async def fork_version(request: Request, pid: str, nid: str, body: ForkIn):
    svc = manager(request)
    svc.fork(pid, nid, body)
    return svc.response(pid, nid)


@router.get("/handoff")
def get_handoff(request: Request, pid: str, nid: str, version_id: str, stage: str, method: str = ""):
    return manager(request).handoff(pid, nid, version_id, stage, method)


@router.post("/restore")
async def restore_version(request: Request, pid: str, nid: str, body: RestoreIn):
    svc = manager(request)
    svc.restore(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/edit-copy")
def prepare_edit_copy(request: Request, pid: str, nid: str, body: EditCopyIn):
    svc = manager(request)
    svc.edit_copy(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/avatar-settings")
def save_avatar_settings(request: Request, pid: str, nid: str, body: AvatarSettingsIn):
    svc = manager(request)
    svc.avatar_settings(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/blender-frame")
async def blender_frame(request: Request, pid: str, nid: str):
    """Explicit viewport observation; no arbitrary code or scene writes."""
    from . import creation_sources
    from .modeling.blender_rt import BlenderRTError, backend_url
    from .operations import OperationError
    svc = manager(request)
    if not svc.read(pid, nid):
        raise HTTPException(404, "工作流不存在")
    if not svc.svc.library.blender_rt()["enabled"]:
        raise HTTPException(400, "请先启用 Blender 实时通道")
    rt = svc.svc.scene_observer.client_factory()
    key = creation_sources.channel_id(getattr(rt, "base_url", backend_url()))
    try:
        creation_sources.require_idle(svc.storage, key)
        observed = await svc.svc.scene_observer.refresh(pid, client=rt)
        if not observed:
            raise HTTPException(409, "Blender 正在编辑，请稍后重新获取视口")
        with creation_sources.capturing(svc.storage, pid, key, observe=True):
            data, meta = await rt.capture_evidence(size=768)
            after = await svc.svc.scene_observer.refresh(pid, client=rt)
            if not after or any(observed.get(k) != after.get(k) for k in ("session", "scene", "revision", "file_generation")):
                raise HTTPException(409, "截图期间场景已改变，请重新获取视口")
    except (BlenderRTError, OperationError) as error:
        raise HTTPException(409, str(error)) from None
    folder = svc.storage.project_dir(pid) / "runtime" / "character-frames"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (new_id("frame") + ".png")
    path.write_bytes(data)
    return dict(url=svc.storage.url(pid, path), captured_at=now(), scene=after, view=meta,
                label="Blender 当前视口；是否为本角色请对照工程检查")


@router.post("/external")
async def submit_external(request: Request, pid: str, nid: str, body: ExternalIn):
    svc = manager(request)
    svc.external(pid, nid, body)
    return svc.response(pid, nid)


@router.post("/validate")
async def validate_character(request: Request, pid: str, nid: str, body: ValidateIn):
    from .character_delivery import validate
    svc = manager(request)
    await validate(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.post("/proportions")
async def adjust_proportions(request: Request, pid: str, nid: str, body: ProportionIn):
    from .character_delivery import adjust
    svc = manager(request)
    await adjust(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.post("/assemble")
async def assemble_character(request: Request, pid: str, nid: str, body: AssemblyIn):
    from .character_delivery import assemble
    svc = manager(request)
    await assemble(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.post("/parts")
def save_parts(request: Request, pid: str, nid: str, body: PartsIn):
    from .character_parts import save
    svc = manager(request)
    save(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.get("/parts-check")
async def check_parts(request: Request, pid: str, nid: str, version_id: str, asset_id: str):
    from .character_parts import check
    return await check(manager(request), pid, nid, version_id, asset_id)


@router.get("/import-check")
async def check_import(request: Request, pid: str, nid: str, version_id: str, stage: str, asset_id: str, tool: Tool | None = None):
    """只读：实测一个已导入但尚未登记的模型，返回检查结果与可自动修复的问题。"""
    from .character_delivery import import_check
    return await import_check(manager(request), pid, nid, version_id, stage, asset_id, tool)


@router.post("/repair")
async def repair_import(request: Request, pid: str, nid: str, body: RepairIn):
    from .character_delivery import repair
    svc = manager(request)
    await repair(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.post("/export")
def export_character(request: Request, pid: str, nid: str, body: ChangeIn):
    from .character_delivery import export
    svc = manager(request)
    export(svc, pid, nid, body)
    return svc.response(pid, nid)


@router.post("/render-sequence")
def submit_render_sequence(request: Request, pid: str, nid: str, body: RenderSequenceIn):
    from .character_renders import register_sequence
    svc = manager(request)
    register_sequence(svc, pid, nid, body)
    return svc.response(pid, nid)
