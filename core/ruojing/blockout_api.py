"""白膜场景：AI 规划灰盒 → Blender 搭建并实测包围盒；替换时 Blender 把内置资产对齐进灰盒并导出。

坐标统一为 glTF / three.js 约定（米，Y 轴向上）；与 Blender Z 轴向上的换算只在 blockout_worker 里做。
画布节点数据由前端写回，这里只负责规划、搭建与对齐，不直接改 canvas.json。
"""
import asyncio
import json
import os
import re
import hashlib
from collections import Counter
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .creator_model import ask_creator_model
from .canvas_api import BlockoutScene
from .llm import LLMError
from .modeling.blender import BlenderError
from .storage import new_id

router = APIRouter(prefix="/api/projects/{pid}/canvas/blockout", tags=["canvas-blockout"])

ASSET_ID = re.compile(r"^[a-z0-9-]{1,48}$")
MAX_OBJECTS = 40
Anchor = Literal["floor", "wall", "ceiling", "free"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PlanIn(Strict):
    prompt: str = Field(min_length=1, max_length=2000)
    previous: BlockoutScene | None = None
    model_policy: Literal["fast", "balanced", "quality"] | None = None


class PlannedObject(BaseModel):
    """模型输出的一项；宽松解析后再夹紧到合理范围。"""
    model_config = ConfigDict(extra="ignore")
    tag: str = Field(default="", max_length=40)
    existing_id: str | None = Field(None, max_length=48)
    role: Literal["scenery", "player", "goal", "hazard", "interactive"] = "scenery"
    label: str = Field(default="", max_length=60)
    size: tuple[float, float, float]
    position: tuple[float, float]
    elevation: float = 0
    anchor: Anchor = "floor"


class FitSlot(Strict):
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")
    check_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$")
    bbox: tuple[tuple[float, float, float], tuple[float, float, float]]
    anchor: Anchor = "floor"
    rotationY: float = Field(default=0, ge=-7, le=7)


class FitIn(Strict):
    slot: FitSlot
    asset_id: str = Field(pattern=ASSET_ID.pattern)


def library_dir() -> Path:
    """Built-in asset library: explicit env, then the dev source tree, then the built web bundle."""
    configured = os.environ.get("RUOJING_ASSET_LIBRARY", "").strip()
    root = Path(__file__).resolve().parents[2] / "web"
    candidates = [Path(configured)] if configured else []
    candidates += [root / "public" / "asset-library", root / "dist" / "asset-library"]
    for candidate in candidates:
        if (candidate / "catalog.json").is_file():
            return candidate
    raise HTTPException(503, "未找到内置资产库，请在 web 目录运行 npm run build:assets")


def load_catalog() -> tuple[Path, list[dict]]:
    folder = library_dir()
    try:
        assets = json.loads((folder / "catalog.json").read_text("utf-8"))["assets"]
    except (OSError, ValueError, KeyError):
        raise HTTPException(500, "内置资产库 catalog.json 已损坏") from None
    return folder, assets


def catalog_model(asset_id: str) -> tuple[dict, Path]:
    folder, assets = load_catalog()
    asset = next((a for a in assets if a.get("id") == asset_id), None)
    if asset is None:
        raise HTTPException(404, f"内置资产库里没有 {asset_id}")
    path = (folder / asset["model"]).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_file():
        raise HTTPException(500, f"资产 {asset_id} 的模型文件缺失")
    return asset, path


PLAN_PROMPT = """你是游戏关卡的白膜（blockout）设计师。根据描述，把场景拆成若干可替换的物体灰盒。

描述：{prompt}

内置资产库可替换的物体标签（优先使用这些英文 tag，便于后续检索替换）：
{tags}

旧场景槽位：{previous}
重新规划时，为仍是同一物体的项填写原 existing_id，新物体省略此字段。
role 取 scenery、player、goal、hazard 或 interactive，根据物体的玩法用途选择。

坐标约定：单位米，Y 轴向上，地面 y=0。position 是物体在地面上的中心 [x, z]；size 是 [宽 x, 高 y, 深 z]；
elevation 是物体底面离地高度（落地物体为 0，吊灯等为离地高度）。anchor 取 floor / wall / ceiling / free。
物体之间不要互相穿插，尺寸符合真实比例，整个场景控制在 30×30 米以内，最多 {limit} 个物体。

只输出 JSON，不要解释：
{{"name": "场景名", "objects": [{{"tag": "chair", "label": "椅子", "size": [0.5, 0.9, 0.5], "position": [1.0, -2.0], "elevation": 0, "anchor": "floor"}}]}}"""


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, float(value)))


def planned_slots(reply: dict, previous: BlockoutScene | None = None) -> tuple[str, list[dict]]:
    raw = reply.get("objects") if isinstance(reply, dict) else None
    if not isinstance(raw, list) or not raw:
        raise ValueError("模型没有给出物体列表")
    slots = []
    for item in raw[:MAX_OBJECTS]:
        try:
            obj = PlannedObject.model_validate(item)
        except ValidationError:
            continue
        index = len(slots)
        tag = re.sub(r"[^a-z0-9_-]", "", obj.tag.lower())[:40]
        slots.append(dict(
            existing_id=obj.existing_id, tag=tag, role=obj.role if "role" in obj.model_fields_set else None,
            label=(obj.label or tag or f"物体 {index + 1}")[:60], anchor=obj.anchor,
            size=[round(_clamp(v, 0.05, 30), 3) for v in obj.size],
            position=[round(_clamp(v, -30, 30), 3) for v in obj.position],
            elevation=round(_clamp(obj.elevation, 0, 30), 3)))
    if not slots:
        raise ValueError("模型给出的物体都无法解析")
    old = {slot.id: slot for slot in previous.slots} if previous else {}
    old_keys = Counter((s.tag, s.label) for s in old.values())
    new_keys = Counter((s["tag"], s["label"]) for s in slots)
    claimed = set()
    for slot in slots:
        identity = slot.pop("existing_id")
        if identity is not None:
            if identity not in old or identity in claimed:
                raise ValueError("规划引用了重复或未知的旧槽位，请重试")
            claimed.add(identity)
        slot["id"] = identity
    for slot in slots:
        if slot["id"] is None:
            key = slot["tag"], slot["label"]
            match = next((s.id for s in old.values() if (s.tag, s.label) == key and s.id not in claimed), None)
            slot["id"] = match if match and old_keys[key] == new_keys[key] == 1 else new_id("slot")
        before = old.get(slot["id"])
        if slot["role"] is None:
            slot["role"] = before.role if before else "scenery"
        if before and before.check_id:
            slot["check_id"] = before.check_id
    name = str(reply.get("name") or "白膜场景")[:60]
    return name, slots


def planned_bbox(slot: dict) -> list[list[float]]:
    w, h, d = slot["size"]
    x, z = slot["position"]
    y = slot["elevation"]
    return [[round(x - w / 2, 4), round(y, 4), round(z - d / 2, 4)], [round(x + w / 2, 4), round(y + h, 4), round(z + d / 2, 4)]]


def scene_from_slots(name: str, slots: list[dict], measured: dict[str, list], previous: BlockoutScene | None = None) -> dict:
    old = {s.id: s for s in previous.slots} if previous else {}
    result = []
    for s in slots:
        before = old.get(s["id"])
        box = measured.get(s["id"]) or planned_bbox(s)
        slot = dict(id=s["id"], label=s["label"], tag=s["tag"], role=s["role"], bbox=box,
                    anchor=s["anchor"], rotationY=before.rotationY if before else 0)
        if before:
            slot.update(replacedWith=before.replacedWith, check_id=before.check_id)
            if before.anchor == slot["anchor"] and before.bbox == tuple(tuple(p) for p in box):
                slot["fittedAssetId"] = before.fittedAssetId
        result.append(slot)
    return dict(version=1, name=name, slots=result)


def _services(request: Request, pid: str):
    svc = request.app.state.services
    try:
        svc.storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return svc


@router.post("/plan")
async def plan_blockout(request: Request, pid: str, body: PlanIn):
    """LLM plans the boxes; Blender builds them and reports measured bounding boxes."""
    svc = _services(request, pid)
    _, catalog = load_catalog()
    tags = "、".join(sorted({a["tags"][0] for a in catalog if a.get("tags")}))
    try:
        previous = [s.model_dump(include={"id", "tag", "label", "role", "bbox"}) for s in body.previous.slots] if body.previous else []
        reply, usage = await ask_creator_model(svc, pid, PLAN_PROMPT.format(prompt=body.prompt, tags=tags, limit=MAX_OBJECTS,
                                                                            previous=json.dumps(previous, ensure_ascii=False)),
                                               purpose="canvas_blockout", model_policy=body.model_policy)
        name, slots = planned_slots(reply, body.previous)
    except LLMError as e:
        raise HTTPException(502, f"AI 暂时无法规划白膜：{e}") from None
    except (TimeoutError, asyncio.TimeoutError):
        raise HTTPException(504, "AI 响应超时，请稍后重试") from None
    except ValueError as e:
        raise HTTPException(502, f"AI 返回的白膜规划无法使用：{e}") from None
    folder = svc.storage.project_dir(pid) / "runtime" / "blockout"
    folder.mkdir(parents=True, exist_ok=True)
    stem = new_id("blockout")
    measured, warning, blender_version = {}, "", None
    try:
        async with svc.lanes.use("blender"):
            result = await svc.blender.call("blockout_build", slots=slots, out_blend=str(folder / f"{stem}.blend"),
                                            out_glb=str(folder / f"{stem}.glb"), timeout=180)
        measured = {o["id"]: o["bbox"] for o in result["objects"]}
        blender_version = result.get("blender_version")
    except BlenderError as e:
        warning = f"Blender 未能搭建白膜，已按 AI 规划的尺寸显示：{e}"
    return dict(scene=scene_from_slots(name, slots, measured, body.previous), measured=bool(measured), warning=warning,
                blender_version=blender_version, blend=svc.storage.url(pid, folder / f"{stem}.blend") if measured else None,
                usage=usage)


@router.post("/fit")
async def fit_replacement(request: Request, pid: str, body: FitIn):
    """Blender imports the library asset, fits it uniformly into the slot box and exports a placed GLB."""
    svc = _services(request, pid)
    asset, source = catalog_model(body.asset_id)
    source_hash = hashlib.sha256(source.read_bytes()).hexdigest()
    out = svc.storage.new_asset_path(pid, "model", ".glb", f"blockout_{body.asset_id}")
    try:
        async with svc.lanes.use("blender"):
            result = await svc.blender.call("blockout_fit", path=str(source), out_glb=str(out), bbox=[list(v) for v in body.slot.bbox],
                                            anchor=body.slot.anchor, rotation_y=body.slot.rotationY, slot_id=body.slot.id,
                                            check_id=body.slot.check_id, library_asset=body.asset_id, timeout=180)
    except BlenderError as e:
        out.unlink(missing_ok=True)
        raise HTTPException(409, f"Blender 对齐失败：{e}") from None
    stored = svc.storage.add_asset(pid, "model", out, name=f"{asset['name']}（白膜替换）", source="blockout",
                                   meta={"blockout": {"slot_id": body.slot.id, "library_asset": body.asset_id,
                                                      "source_sha256": source_hash, "check_id": body.slot.check_id,
                                                      "slot_bbox": [list(v) for v in body.slot.bbox], "anchor": body.slot.anchor,
                                                      "scale": result["scale"], "fitted_bbox": result["fitted_bbox"],
                                                      "blender_version": result.get("blender_version")}})
    return dict(asset=stored, scale=result["scale"], fitted_bbox=result["fitted_bbox"])
