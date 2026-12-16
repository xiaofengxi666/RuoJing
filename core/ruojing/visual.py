"""Shared image evidence and bounded visual-review contracts."""
import copy
import hashlib
import io
from pathlib import Path
from typing import Literal

from PIL import Image, ImageOps
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from .paths import filesystem_path
from .storage import _atomic_write, safe_join

MAX_IMAGE_BYTES = 8 * 1024 * 1024
ROLE_FOCUS = {
    "designer": "重点检查信息层级、目标表达、界面流程与设计规格。",
    "artist": "重点检查轮廓、配色、构图、素材清晰度与风格一致性。",
    "modeler": "重点检查轮廓、比例、材质、穿插和参考图可见的造型细节。",
    "web_engineer": "重点检查布局偏移、缩放、裁切、资源加载和实现与规格的差异。",
    "godot_engineer": "重点检查布局、锚点、缩放、裁切、资源加载和实现与规格的差异。",
    "engine_engineer": "重点检查镜头、裁切、缩放、布局、资源加载和实现与规格的差异。",
    "vfx_engineer": "重点检查反馈时机、特效遮挡、强度与风格一致性；静态图无法判断时序时明确说明。",
    "motion_designer": "重点检查姿态、重心、肢体变形和动作表达；静态图无法判断节奏时明确说明。",
    "qa": "重点检查验收标准、证据覆盖、缺陷复现和修复后回归。",
    "playtester": "重点检查操作引导、可读性、遮挡、反馈和关键状态的变化。",
}


class ImageRegion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    x: float = Field(ge=0, lt=1)
    y: float = Field(ge=0, lt=1)
    width: float = Field(gt=0, le=1)
    height: float = Field(gt=0, le=1)

    @model_validator(mode="after")
    def within_image(self):
        if self.x + self.width > 1.000001 or self.y + self.height > 1.000001:
            raise ValueError("区域必须位于图片内，坐标和尺寸使用 0–1 比例")
        return self


class RubricItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    score: Literal[0, 1, 2] | None
    frame: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=400)
    region: ImageRegion | None = None


class VisualTarget(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    criterion_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    reference_asset_id: str = Field("", max_length=100)
    reference_path: str = Field("", max_length=500)
    purpose: str = Field(min_length=2, max_length=300, description="参考用途：布局、配色、造型、材质或氛围")
    must_match: list[str] = Field(min_length=1, max_length=12)
    allowed_differences: list[str] = Field(default_factory=list, max_length=12)
    frame_labels: list[str] = Field(default_factory=list, max_length=8, description="须评审的截图标签；留空覆盖所选画面")
    reference_sha256: str = Field("", pattern=r"^(?:[a-f0-9]{64})?$", description="运行时记录的参考图哈希，首次规划留空")

    @model_validator(mode="after")
    def source(self):
        if bool(self.reference_asset_id) == bool(self.reference_path):
            raise ValueError("参考图必须且只能提供 reference_asset_id 或 reference_path")
        if any(not text.strip() or len(text) > 500 for text in self.must_match + self.allowed_differences + self.frame_labels):
            raise ValueError("视觉要求须为非空文本，每项不超过 500 字")
        return self


class VisualIssue(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    severity: Literal["blocker", "major", "minor"]
    owner: Literal["designer", "ux_designer", "level_designer", "artist", "modeler", "web_engineer", "vfx_engineer", "motion_designer"] = "web_engineer"
    detail: str = Field(min_length=2, max_length=1000)
    expected: str = Field("", max_length=600)
    fix: str = Field("", max_length=600)
    frame: str = Field("", max_length=120, description="实际查看的截图文件名")
    corroborates_step: int | None = Field(None, strict=True, ge=0, le=63,
                                          description="仅在该帧直接印证同一步断言失败时填写")
    region: ImageRegion | None = None
    criterion_id: str = Field("", max_length=40)
    kind: Literal["defect", "suggestion"] = "defect"
    start_ms: int | None = Field(None, ge=0, le=3600000, description="时序评审专用：问题起始时间（毫秒），据录制帧标签填写")
    end_ms: int | None = Field(None, ge=0, le=3600000, description="时序评审专用：问题结束时间（毫秒）")

    @model_validator(mode="after")
    def suggestions_are_minor(self):
        if self.kind == "suggestion":
            self.severity = "minor"
        if self.start_ms is not None and self.end_ms is not None and self.end_ms < self.start_ms:
            raise ValueError("时间范围的结束不能早于起始")
        return self


class VisualAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    criterion_id: str
    status: Literal["passed", "failed", "unverified"]
    detail: str = Field(min_length=2, max_length=1000)


OBSERVED_STATES = ("still_there", "gone", "not_exercised")
RECHECK_VERDICTS = ("fixed", "failed", "not_attempted", "fixed_incidentally", "unobserved")


class VisualDismissal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    issue_id: str
    frame: str
    reason: str = Field(min_length=10, max_length=1000)


class IssueObservation(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    issue_id: str = Field(min_length=1, max_length=100)
    observed: Literal["still_there", "gone", "not_exercised"]
    frame: str = Field("", max_length=120)
    reason: str = Field(min_length=10, max_length=1000)


class VisualReview(BaseModel):
    observations: str = Field(min_length=1, max_length=2500)
    issues: list[VisualIssue | str] = Field(default_factory=list, max_length=12)
    limitations: str = Field(min_length=1, max_length=1000)
    assessments: list[VisualAssessment] = Field(default_factory=list, max_length=24)
    production_rubric: dict[str, RubricItem] = Field(default_factory=dict, max_length=5)
    dismissals: list[VisualDismissal] = Field(default_factory=list, max_length=12)
    resolutions: list[VisualDismissal] = Field(default_factory=list, max_length=48,
        description="兼容旧版复验：确认消失的历史问题 ID、对应新截图和可见依据")
    issue_observations: list[IssueObservation] = Field(default_factory=list, max_length=48,
        description="盲审三态事实观察：历史问题在当前画面仍存在、已消失或未触达")

    @field_validator("observations", "limitations", mode="before")
    @classmethod
    def join_lines(cls, value):
        # 视觉模型（实测 deepseek-flash）常把逐帧观察写成字符串数组；内容不变，按行合并。
        if isinstance(value, list) and value and all(isinstance(item, str) for item in value):
            return "\n".join(item.strip() for item in value)
        return value


class VisualDecision(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")
    issue_id: str = Field(min_length=1, max_length=100)
    action: Literal["accept_difference", "request_change"]
    reason: str = Field(min_length=2, max_length=1000)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def image_source(storage, pid, *, asset_id="", path="") -> Path:
    if bool(asset_id) == bool(path):
        raise ValueError("必须且只能指定图片资产或工程路径")
    if asset_id:
        try:
            asset = storage.get_asset(pid, asset_id)
        except KeyError:
            raise ValueError("找不到该图片资产") from None
        if asset.get("kind") != "image":
            raise ValueError("该资产不是图片")
        source = storage.asset_path(pid, asset)
    else:
        relative = path.replace("\\", "/")
        root = storage.project_dir(pid) if relative.startswith(("runtime/playtests/", "runtime/visual/")) else storage.game_dir(pid)
        try:
            source = safe_join(root, relative)
            if relative.startswith(("runtime/playtests/", "runtime/visual/")):
                allowed = root / ("runtime/playtests" if relative.startswith("runtime/playtests/") else "runtime/visual")
                if not source.resolve().is_relative_to(allowed.resolve()):
                    raise ValueError()
            if not filesystem_path(source).is_file():
                raise ValueError()
        except (OSError, ValueError):
            raise ValueError("找不到图片文件；请使用工程内图片或运行截图") from None
    if source.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise ValueError("只支持 PNG/JPEG/WebP/GIF 图片")
    return source


def read_image(path: Path) -> tuple[bytes, dict]:
    with filesystem_path(path).open("rb") as handle:
        data = handle.read(MAX_IMAGE_BYTES + 1)
    if len(data) > MAX_IMAGE_BYTES:
        raise ValueError("图片超过 8 MB，请先压缩")
    try:
        with Image.open(io.BytesIO(data)) as im:
            if im.width * im.height > 40_000_000:
                raise ValueError("图片像素超过 4000 万，请先缩小")
            if im.format not in {"PNG", "JPEG", "WEBP", "GIF"}:
                raise ValueError("图片内容格式不受支持")
            width, height = im.size
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            if im.getexif().get(274) in {5, 6, 7, 8}:
                width, height = height, width
        return data, dict(sha256=digest(data), width=width, height=height)
    except (OSError, SyntaxError, Image.DecompressionBombError) as error:
        raise ValueError("图片无法解码") from error


def snapshot_image(storage, pid, path, directory, name, *, region=None):
    data, meta = read_image(path)
    target = directory / (name + path.suffix.lower())
    _atomic_write(target, data)
    relative = target.relative_to(storage.project_dir(pid)).as_posix()
    meta.update(file=target.name, url=f"/files/{pid}/{relative}", path=relative)
    with Image.open(io.BytesIO(data)) as im:
        normalized = ImageOps.exif_transpose(im).convert("RGBA")
        if region:
            w, h = normalized.size
            normalized = normalized.crop((int(region.x * w), int(region.y * h),
                max(int((region.x + region.width) * w), int(region.x * w) + 1),
                max(int((region.y + region.height) * h), int(region.y * h) + 1)))
            meta["region"] = region.model_dump()
        normalized.thumbnail((2048, 2048))
        prepared = directory / (name + "-input.png")
        normalized.save(filesystem_path(prepared))
        meta["input_width"], meta["input_height"] = normalized.size
    return prepared, meta


def bind_visual_targets(storage, pid, contract):
    for target in contract.get("visual_targets", []):
        source = image_source(storage, pid, asset_id=target["reference_asset_id"], path=target["reference_path"])
        _, meta = read_image(source)
        if target.get("reference_sha256") and target["reference_sha256"] != meta["sha256"]:
            raise ValueError("参考图已改变，请由用户补充要求后重新固定视觉验收清单")
        target["reference_sha256"] = meta["sha256"]
    return contract


def active_visual_issues(review):
    for index, item in enumerate((review or {}).get("issues", [])):
        if isinstance(item, str):
            yield dict(id=f"legacy_{index}", severity="major", owner="web_engineer", detail=item, status="open")
        elif item.get("status", "open") == "open" and item.get("kind") != "suggestion":
            yield item


def issue_origin(entry, issue, acceptance_hash="", frames=None):
    pool = frames if frames is not None else entry.get("screenshots", [])
    frame = next((f for f in pool if f["file"] == issue.get("frame")), {})
    return dict(evidence_id=entry["id"], revision=entry["revision"], device=entry["device"],
        scenario=entry.get("scenario"), frame=issue.get("frame", ""), label=frame.get("label", ""),
        step_index=frame.get("step_index"),
        path=f"{entry.get('directory', '')}/{issue.get('frame', '')}", sha256=frame.get("sha256", ""),
        contract_hash=acceptance_hash)


def visual_ledger(entries, inherited=(), acceptance_hash=""):
    """Keep identities across evidence, including findings omitted from later reviews."""
    ledger = {item["id"]: copy.deepcopy(item) for item in inherited}
    for entry in entries:
        for index, item in enumerate((entry.get("visual_review") or {}).get("issues", [])):
            if isinstance(item, str):
                item = dict(id=f"{entry['id']}_legacy_{index}", severity="major", owner="web_engineer", detail=item, status="open")
            if not isinstance(item, dict) or not item.get("id"):
                continue
            item = copy.deepcopy(item)
            item.setdefault("origin", issue_origin(entry, item, acceptance_hash))
            # A later independent review with no explicit recheck cannot undo a
            # resolution on these same bytes. New findings have new identities.
            old = ledger.get(item["id"], {})
            if old.get("resolution") and old.get("status") != "open" and item.get("status", "open") == "open":
                continue
            ledger[item["id"]] = item
    return list(ledger.values())


def pending_visual_obligations(tasks, until):
    ledger = {}
    for task in tasks:
        if task["id"] == until:
            break
        experience = task.get("experience") or {}
        entries = list({entry["id"]: entry for entry in [*task.get("playtests", []), *experience.get("evidence", [])]}.values())
        for item in visual_ledger(entries, experience.get("visual_ledger", task.get("visual_obligations", [])), task.get("acceptance_hash", "")):
            ledger[item["id"]] = item
    return [item for item in ledger.values() if item.get("status", "open") == "open" and item.get("kind") != "suggestion"]


def synthesize_recheck_verdict(observed: str, *, attempted: bool | None = None) -> str:
    """Combine a blind visual observation with harness attempt records.

    The vision model only answers what the frames show (`still_there`, `gone`,
    or `not_exercised`) without knowing whether a repair was attempted.
    The harness computes the 5-state outcome deterministically.
    """
    if observed == "not_exercised":
        return "unobserved"
    if observed == "gone":
        return "fixed_incidentally" if attempted is False else "fixed"
    if observed == "still_there":
        return "not_attempted" if attempted is False else "failed"
    raise ValueError(f"未知的视觉观察状态：{observed}")


def attempted_visual_issues(tasks, obligations, until=None) -> dict[str, bool]:
    """Infer whether each open visual obligation had an actual repair attempt before `until`.

    Returns a mapping `{visual_issue_id: bool}` only when at least one repair
    round has run after the issue was observed. Issues with no preceding repair
    context are omitted (treated as unknown rather than guessed).
    """
    prior = []
    for task in tasks:
        if until is not None and task.get("id") == until:
            break
        prior.append(task)
    repair_tasks = [task for task in prior
                    if str(task.get("recovery_round") or "").startswith("fix:")
                    and task.get("role") not in {"qa", "playtester", "producer"}
                    and not task.get("superseded")]
    if not repair_tasks:
        return {}
    attempted: dict[str, bool] = {}
    for item in obligations:
        issue_id = item.get("id")
        if not issue_id:
            continue
        origin_ev = (item.get("origin") or {}).get("evidence_id")
        origin_index = -1
        if origin_ev:
            for idx, task in enumerate(prior):
                ev_ids = {entry.get("id") for entry in task.get("playtests", [])}
                ev_ids.update(entry.get("id") for entry in (task.get("experience") or {}).get("evidence", []))
                if origin_ev in ev_ids:
                    origin_index = idx
        after_repairs = [task for idx, task in enumerate(prior) if idx > origin_index and task in repair_tasks]
        if not after_repairs:
            continue
        targeted = [task for task in after_repairs if issue_id in (task.get("visual_issue_ids") or [])]
        if not targeted:
            # No repair task in the subsequent round was assigned this visual issue (e.g. deferred).
            attempted[issue_id] = False
        else:
            attempted[issue_id] = any(bool(task.get("changes")) for task in targeted)
    return attempted


def validate_visual_sources(storage, pid, review):
    review = review or {}
    # Both the original inputs and the copies shown in the comparison panel are
    # evidence. A copied image cannot be swapped while retaining a valid verdict.
    example = (review.get("art_reference") or {}).get("snapshot") or {}
    copies = [item for item in [*review.get("frames", []), *review.get("references", []), example,
                               *[c["heatmap"] for c in review.get("pixel_comparisons", []) if c.get("heatmap")]]
              if item.get("path") and item.get("sha256")]
    for source in [*review.get("sources", []), *copies]:
        path = image_source(storage, pid, asset_id=source.get("asset_id", ""), path=source.get("path", ""))
        data, _ = read_image(path)
        if digest(data) != source["sha256"]:
            raise ValueError("图片内容已改变")
