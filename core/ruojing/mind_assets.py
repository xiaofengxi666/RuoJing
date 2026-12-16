"""Read-only, bounded asset and animation projections for GameMind."""
import json
import posixpath
import re
import struct
from pathlib import PurePosixPath
from typing import Literal
from urllib.parse import unquote, urlsplit

from pydantic import BaseModel, Field

from . import asset_delivery, asset_lineage
from .game_production import ASSETS, AssetManifest, data_file
from .modeling.glb_measurement import Geometry
from .modeling.validation import _document
from .operations import OperationError
from .paths import portable_path_parts, sensitive_project_file
from .storage import FileConflictError
from .tools.canvas import EXCLUDED_TYPES

MAX_ASSETS = 128
MAX_MODEL_BYTES = 64 * 1024 * 1024
MAX_ANIMATION_ROWS = 300_000
ASSET_TYPES = {
    "model": (".glb",),
    "image": (".png", ".webp", ".jpg", ".jpeg", ".svg", ".avif", ".gif"),
    "audio": (".mp3", ".ogg", ".wav", ".m4a", ".flac"),
    "video": (".webm", ".mp4"),
}
SOURCE_TYPES = (".js", ".mjs", ".ts", ".tsx", ".jsx", ".html", ".css", ".gd", ".tscn", ".tres")
ASSET_LITERAL = re.compile(r"""["'\x60(]([^"'$\x60()\r\n?#]{1,240}\.\w{2,5})(?=["'\x60)?#])""")


class AssetReference(BaseModel):
    file: str
    line: int


class AnimationMarker(BaseModel):
    event: str = Field(min_length=1, max_length=100)
    time_ms: float = Field(ge=0, allow_inf_nan=False, strict=True)


class MotionClip(BaseModel):
    name: str
    duration_ms: float
    keyframes_ms: list[float]
    keyframe_count: int
    nodes: list[str]
    markers: list[AnimationMarker]


class AssetBudget(BaseModel):
    metric: Literal["triangles", "materials"]
    maximum: int
    measured: int | None
    status: Literal["within", "over", "unmeasured"]


class MindAsset(BaseModel):
    path: str
    kind: Literal["model", "image", "audio", "video"]
    sha256: str | None = None
    size: int | None = None
    asset_id: str | None = None
    source_sha256: str | None = None
    imported_sha256: str | None = None
    origin: str = "untracked"
    slots: list[str] = []
    references: list[AssetReference] = []
    dependencies: list[str] = []
    clips: list[MotionClip] = []
    required_clips: list[str] = []
    budgets: list[AssetBudget] = []
    measurement_url: str | None = None
    warnings: list[str] = []


class MotionBinding(BaseModel):
    canvas_id: str
    machine: str
    state: str
    clip: str
    source_id: str | None
    source_type: Literal["model3d", "image"] | None
    asset_id: str | None
    clip_index: int
    first_frame: int
    frames: int
    fps: int
    triggers: list[str]


def media_canvas(store, pid):
    # The ordinary frozen graph excludes images and models. Keep only their IDs
    # and direct animation connections, never generation prompts or note text.
    from .canvas_api import _read
    doc, revision = _read(store, pid)
    if not doc or not any(n["type"] not in EXCLUDED_TYPES for n in doc["nodes"]):
        return None
    nodes = {node["id"]: node for node in doc["nodes"]}
    incoming = {}
    for edge in doc["edges"]:
        if edge.get("kind") != "dependency":
            incoming.setdefault(edge["to"], []).append(nodes.get(edge["from"]))
    animations = []
    for node in nodes.values():
        if node["type"] != "animation" or not node["data"].get("enabled", True):
            continue
        sources = incoming.get(node["id"], [])
        source = sources[0] if len(sources) == 1 else None
        kind = source["type"] if source and source["type"] in ("model3d", "image") else None
        animations.append(dict(id=node["id"], name=node["name"], data=node["data"],
                               source_type=kind, source_id=source["data"].get("asset_id") if kind else None))
    return dict(revision=revision, animations=animations)


def canvas_motions(canvas, warnings):
    result = []
    for node in (canvas or {}).get("animations", []):
        data = node["data"]
        if not node["source_id"]:
            warnings.append("部分画布动画缺少唯一的模型或精灵图来源。")
        states = {row["id"]: row for row in data["states"]}
        for state in states.values():
            if len(result) >= 128:
                warnings.append("只展示前 128 个启用的画布动画状态。")
                return result
            triggers = []
            for edge in data["transitions"]:
                if edge["to_state"] != state["id"]:
                    continue
                condition = edge.get("condition")
                ref = condition["field_ref"] if condition else edge["input_ref"]
                trigger = f"{ref['node_id']}/{ref['item_id']}"
                if condition:
                    trigger += f" {condition['operator']} {condition['value']}"
                triggers.append(f"{states[edge['from_state']]['name']} → {trigger}")
            if len(triggers) > 12:
                warnings.append("每个动画状态最多列出 12 个触发条件。")
            result.append(MotionBinding(canvas_id=node["id"], machine=node["name"], state=state["name"],
                clip=state.get("clip", ""), source_id=node["source_id"], source_type=node["source_type"],
                asset_id=state.get("motion_asset_id"),
                clip_index=state.get("motion_clip_index", 0), first_frame=state.get("first_frame", 0),
                frames=state.get("frames", 1), fps=state.get("fps", 12), triggers=triggers[:12]))
    return result


def _kind(name):
    return next((kind for kind, suffixes in ASSET_TYPES.items() if name.lower().endswith(suffixes)), None)


def _local(owner, uri):
    """Resolve a reference lexically. Never open the referenced location."""
    try:
        parsed = urlsplit(uri)
    except ValueError:
        return None
    if parsed.scheme or parsed.netloc:
        return None
    name = unquote(parsed.path).replace("\\", "/")
    if not name or ":" in name or "\0" in name:
        return None
    path = posixpath.normpath(posixpath.join(posixpath.dirname(owner), name)).lstrip("/")
    try:
        parts = portable_path_parts(path)
    except ValueError:
        return None
    return None if any(part.startswith(".") for part in parts) or sensitive_project_file(path) else path


def _references(root, files, assets, warnings):
    remaining = 2_000_000
    paths = sorted(p for p in files if p.endswith(SOURCE_TYPES) and "vendor" not in PurePosixPath(p).parts
                   and not sensitive_project_file(p))
    if len(paths) > 200:
        warnings.append("源码引用只扫描前 200 个文件。")
    for owner in paths[:200]:
        try:
            data = data_file(root, owner, min(remaining, 512_000))
            remaining -= len(data)
            for line, text in enumerate(data.decode("utf-8-sig").splitlines(), 1):
                for match in ASSET_LITERAL.finditer(text):
                    uri = match[1]
                    if not _kind(uri):
                        continue
                    if owner.endswith((".gd", ".tscn", ".tres")) and uri.startswith("res://"):
                        uri = "/" + uri.removeprefix("res://")
                    local = _local(owner, uri)
                    # fetch/loadModel strings commonly resolve against the document, unlike CSS URLs.
                    target = _local("", uri) if owner.endswith((".js", ".ts", ".mjs", ".jsx", ".tsx")) else local
                    if target in assets:
                        yield target, AssetReference(file=owner, line=line)
                    if local in assets and local != target:
                        yield local, AssetReference(file=owner, line=line)
        except (OSError, ValueError):
            warnings.append("部分源码不可读或超出扫描范围，引用可能不完整。")


def _clips(data, doc, warnings):
    animations = doc.get("animations", [])
    if not animations:
        return []
    if len(animations) > 64 or len(doc.get("nodes", [])) > 10_000:
        raise ValueError("动画数量超过读取上限")
    geometry = Geometry(data)
    # Limit expanded rows as well as file size; accessors can be sparse or reused.
    rows = 0
    for animation in animations:
        for channel in animation["channels"]:
            index = channel["sampler"]
            if type(index) is not int or index < 0:
                raise ValueError("动作通道无效")
            sampler = animation["samplers"][index]
            for key in ("input", "output"):
                accessor = geometry.entry("accessors", sampler[key])
                count = accessor["count"]
                if type(count) is not int or not 0 < count <= MAX_ANIMATION_ROWS - rows:
                    raise ValueError("关键帧数量超限")
                if key == "input" and (accessor["type"] != "SCALAR" or accessor["componentType"] != 5126):
                    raise ValueError("无效的时间轴")
                rows += count
    result = []
    for animation, measured in zip(animations, geometry.clips(), strict=True):
        times, targets = set(), set()
        for channel in animation["channels"]:
            ref = animation["samplers"][channel["sampler"]]
            times.update(round(row[0] * 1000, 3) for row in geometry.accessor(ref["input"]))
            index = channel["target"]["node"]
            targets.add(str(geometry.entry("nodes", index).get("name") or f"node {index}")[:100])
        ordered = sorted(times)
        duration = round(measured["duration"] * 1000, 3)
        extras = animation.get("extras")
        items = extras.get("events", []) if isinstance(extras, dict) else []
        markers = []
        if not isinstance(items, list) or len(items) > 64:
            warnings.append("动作事件列表无效或超过 64 项，未采用。")
        else:
            for item in items:
                try:
                    marker = AnimationMarker.model_validate(item)
                    if not ordered or marker.time_ms > duration:
                        raise ValueError
                    markers.append(marker)
                except ValueError:
                    warnings.append("有动作事件格式错误或超出片段时长，未采用。")
        name = measured["name"]
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            name = ""
            warnings.append("部分片段名称无效或过长，未关联实测事件。")
        result.append(MotionClip(name=name, duration_ms=duration,
            keyframes_ms=ordered if len(ordered) <= 64 else [*ordered[:63], ordered[-1]],
            keyframe_count=len(ordered), nodes=sorted(targets)[:16], markers=sorted(markers, key=lambda m: m.time_ms)))
    return result


def _model(asset, data, files):
    try:
        doc = _document(data)
        for entry in [*doc.get("buffers", []), *doc.get("images", [])]:
            uri = entry.get("uri")
            if uri is None or uri.lower().startswith("data:"):
                continue
            path = _local(asset.path, uri)
            if not path or len(path) > 240:
                asset.warnings.append("存在外部或不可解析的依赖，未访问外部地址。")
            elif path not in asset.dependencies:
                if len(asset.dependencies) >= 64:
                    asset.warnings.append("仅列出前 64 条资源依赖。")
                    break
                asset.dependencies.append(path)
                if path not in files:
                    asset.warnings.append(f"缺少依赖 {path}")
        if doc.get("extensionsUsed") or doc.get("extensionsRequired"):
            asset.warnings.append("自定义扩展依赖未核对。")
        asset.clips = _clips(data, doc, asset.warnings)
        missing = set(asset.required_clips) - {clip.name for clip in asset.clips if clip.duration_ms > 0}
        if missing:
            asset.warnings.append("缺少有效片段 " + "、".join(sorted(missing)))
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError, RecursionError, struct.error):
        asset.warnings.append("无法完整解析 GLB 或动画，需核对文件、内嵌数据及采样规模。")


def _measurements(store, pid, revision, warnings):
    """Only show measurements backed by the matching archived delivery report."""
    try:
        root = store.project_dir(pid)
        latest = "runtime/model_delivery/static.json"
        if not (root / latest).is_file():
            return {}, None
        raw = data_file(root, latest, 8_000_000)
        report = json.loads(raw)
        if report.get("schema") != 1 or not isinstance(report.get("models"), list):
            raise ValueError
        if report.get("revision") != revision or report.get("stable") is not True:
            return {}, None
        url = report.get("report_url", "")
        if not re.fullmatch(rf"/files/{re.escape(pid)}/runtime/model_delivery/static_[a-f0-9]{{32}}\.json", url):
            raise ValueError
        archive = data_file(root, url.removeprefix(f"/files/{pid}/"), 8_000_000)
        if archive != raw:
            raise ValueError
        models = {row["target"]: row for row in report["models"]}
        if len(models) != len(report["models"]):
            raise ValueError
        return models, url
    except (KeyError, ValueError, TypeError, OSError, AttributeError):
        warnings.append("模型测量报告与归档不一致，请重新检查模型交付。")
        return {}, None


def _budgets(asset, spec, row, url):
    facts = {}
    if (asset.origin == "current" and asset.sha256 and row.get("asset_sha256") == asset.sha256
            and isinstance(row.get("facts"), dict)):
        facts = row["facts"]
        asset.measurement_url = url if facts else None
    materials = facts.get("materials")
    if not isinstance(materials, list) or any(not isinstance(m, str) for m in materials):
        materials = None
    for key, maximum, value in (("triangles", spec.max_triangles, facts.get("triangles")),
                                ("materials", spec.max_materials, len(materials) if materials is not None else None)):
        if maximum is None:
            continue
        actual = value if type(value) is int and value >= 0 else None
        status = "unmeasured" if actual is None else "over" if actual > maximum else "within"
        asset.budgets.append(AssetBudget(metric=key, maximum=maximum, measured=actual, status=status))


def asset_catalog(store, pid, revision, warnings):
    root = store.game_dir(pid)
    files = set(store.revision_files(pid, authoring_only=False))
    imports = {r["target"]: r for r in asset_lineage.snapshot(store, pid)}
    try:
        specs = {s.target: s for s in asset_delivery.requirements(store, pid)}
    except OperationError:
        specs = {}
        warnings.append("模型交付清单缺失或无效，无法核对要求。")
    slots = {}
    if ASSETS in files:
        try:
            for slot in AssetManifest.model_validate_json(data_file(root, ASSETS, 32768)).slots:
                slots.setdefault(slot.path, []).append(f"{slot.priority} · {slot.id}")
        except (ValueError, OSError):
            warnings.append("game-assets.json 无法核对，未采用素材槽。")
    measurements, url = _measurements(store, pid, revision, warnings) if specs else ({}, None)
    candidates = sorted(set(imports) | set(specs) | set(slots) | {p for p in files if _kind(p)},
                        key=lambda p: (p not in specs, p not in imports, p not in slots, _kind(p) != "model", p))
    if len(candidates) > MAX_ASSETS:
        warnings.append(f"只展示前 {MAX_ASSETS} 项资产，优先展示交付清单与导入模型。")
    assets = {}
    remaining = 128 * 1024 * 1024
    for path in candidates[:MAX_ASSETS]:
        kind = _kind(path)
        if not kind or _local("", path) != path:
            warnings.append("部分资源路径不受支持，已跳过。")
            continue
        asset = assets[path] = MindAsset(path=path, kind=kind, slots=slots.get(path, []))
        if receipt := imports.get(path):
            asset.origin = receipt["status"]
            asset.asset_id = receipt["asset_id"]
            asset.imported_sha256 = receipt["sha256"]
            asset.source_sha256 = receipt["source_sha256"]
        if spec := specs.get(path):
            asset.required_clips = spec.animations
        if path not in files:
            asset.warnings.append("目标文件缺失。")
        else:
            asset.sha256, asset.size = store.game_file_digest(pid, path)
            if receipt and receipt["target_sha256"] != asset.sha256:
                raise FileConflictError("模型文件发生变化，请刷新后重试。")
            if kind == "model":
                if asset.size > min(remaining, MAX_MODEL_BYTES):
                    asset.warnings.append("模型超出本次元数据读取上限，未展开片段。")
                else:
                    remaining -= asset.size
                    data, digest = store.read_game_bytes_snapshot(pid, path)
                    if digest != asset.sha256:
                        raise FileConflictError("读取时模型已改变，请重新预查。")
                    _model(asset, data, files)
        if spec:
            _budgets(asset, spec, measurements.get(path, {}), url)
        asset.warnings = list(dict.fromkeys(asset.warnings))
    for target, reference in _references(root, files, assets, warnings):
        asset = assets[target]
        if reference not in asset.references:
            if len(asset.references) < 12:
                asset.references.append(reference)
            elif "只列出前 12 处源码引用。" not in asset.warnings:
                asset.warnings.append("只列出前 12 处源码引用。")
    return assets
