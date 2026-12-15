"""Evidence for art direction, scored separately from functional Web acceptance."""
import base64
import hashlib
import io
import json
from functools import lru_cache
from pathlib import Path

from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from .storage import _atomic_write
from .visual import ImageRegion


ART_RUBRIC = {
    "composition": "构图。第一眼落在哪里，主体和目标的大小、视线走向、运动前方留白、界面负空间如何配合",
    "materials": "材质。表面能否靠边缘、纹理尺度、反射或笔触区分，角色和环境接触是否可信",
    "lighting": "光影。主光方向、明暗分组、投影与反光是否一致，光色是否引导注意力",
    "depth": "空间层次。前中远景能否靠遮挡、尺度、透视或色阶分开，主要行动层是否突出",
    "finish": "视觉完成度。局部造型、轮廓收边、接缝、细节密度和交互状态是否连贯，是否有本作独有的细节",
}
ART_SCALE = (
    "每项用整数 0–4。0 缺失或明显破坏画面，1 仅有粗糙示意，2 基本成立但局部单薄，"
    "3 细节与整体一致，4 有可指认的独特设计且在复杂局面仍有说服力。"
    "按题材和风格判断，平面、极简或像素风可用色块关系和轮廓获得高分。不要按复杂度、写实度或特效数量加分。"
)

ART_STANDARD = (
    "以《潮痕防线》的场景和《灯港》的角色、界面、特效为完成度参照。"
    "地形靠材质、厚度、接触阴影和遮挡分层，低对比环境托住高辨识度的行动轮廓。"
    "角色、头像与手绘图标共享造型细节。用留白、明暗和边缘光区分主次、选中与冷却，技能从作用点展开并留下可读后果。"
    "按本作题材和用户指定的画风转化，不照搬角色、海港主题、配色或界面。"
)
BOARD = ("美术标杆图，左上《潮痕防线》战场，右上《灯港》角色档案，左下《灯港》祝福选中态，右下《灯港》跃潮技能。"
         "选可比的局部，静帧不证明时序。参考图不属于当前游戏，禁止用它作实机证据或验收目标。")


@lru_cache(maxsize=1)
def _reference_jpeg():
    with Image.open(Path(__file__).with_name("art_references.webp")) as image:
        out = io.BytesIO()
        image.convert("RGB").save(out, "JPEG", quality=90)
        return out.getvalue(), image.size


def save_reference(example, storage, pid, review_dir):
    """Preserve exactly what the reviewer saw, separately from the acceptance targets."""
    data, (width, height) = _reference_jpeg()
    path = review_dir / "art-reference.jpg"
    _atomic_write(path, data)
    relative = path.relative_to(storage.project_dir(pid)).as_posix()
    example["snapshot"] = dict(file=path.name, path=relative, url=f"/files/{pid}/{relative}",
                               width=width, height=height, sha256=example["sha256"])


def add_reference(content):
    """One packaged board, independent of dist/, user assets and current playtest evidence."""
    try:
        data, _ = _reference_jpeg()
    except (ValueError, OSError):
        return None
    url = "data:image/jpeg;base64," + base64.b64encode(data).decode()
    content.extend([dict(type="text", text=BOARD), dict(type="image_url", image_url={"url": url})])
    return dict(titles=["潮痕防线", "灯港"], sha256=hashlib.sha256(data).hexdigest())


def add_art_prompt(content, eligible, *, compare=True):
    if not eligible:
        return None
    content[0]["text"] += (
        "\n单列美术评审 art_rubric，不并入 production_rubric 或缺陷。只用下列局内原帧，证据不足时该项填 null。"
        "每项填 {score,frame,reason:具体可见依据,region}，低于4分要标原图问题区域并在 reason 说明怎样局部改进。"
        + ART_SCALE + json.dumps(ART_RUBRIC, ensure_ascii=False)
        + "\n可引用局内帧 " + json.dumps(sorted(eligible), ensure_ascii=False))
    if not compare:
        return None
    meta = add_reference(content)
    if meta:
        content[0]["text"] += (
            "\n" + ART_STANDARD + "3分须在该项达到标杆的细节控制，4分须说明独到之处。"
            "另给 art_gap={aspect:美术项英文名,frame:该项引用的本次帧,contrast:两图具体差异并指明参考作品,fix:针对本作的一处绘制改法}。"
            "优先选最低分项。若没有可比之处则填 null。不要因题材、视角或画风不同直接扣分。")
    return meta


class ArtItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    score: int = Field(strict=True, ge=0, le=4)
    frame: str = Field(min_length=1, max_length=120)
    reason: str = Field(min_length=3, max_length=300)
    region: ImageRegion | None = None


class ArtGap(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    aspect: str
    frame: str
    contrast: str = Field(min_length=3, max_length=220)
    fix: str = Field(min_length=3, max_length=220)


def art_evidence(response, eligible, example):
    """Never turn an incomplete optional review into scores or a failed delivery."""
    raw = response.get("art_rubric")
    if not isinstance(raw, dict) or set(raw) != set(ART_RUBRIC):
        return {}
    try:
        items = {key: ArtItem.model_validate(raw[key]) for key in ART_RUBRIC}
    except ValueError:
        return {}
    if any(item.frame not in eligible or item.score < 4 and not item.region for item in items.values()):
        return {}
    result = dict(art_rubric={key: item.model_dump() for key, item in items.items()})
    if example:
        result["art_reference"] = example
        try:
            gap = ArtGap.model_validate(response.get("art_gap"))
            if gap.aspect in items and gap.frame == items[gap.aspect].frame:
                result["art_gap"] = gap.model_dump()
        except ValueError:
            pass
    return result


def art_focus(review):
    scores = review.get("art_rubric") or {}
    if set(scores) != set(ART_RUBRIC):
        return None
    gap = review.get("art_gap") or {}
    aspect = min(ART_RUBRIC, key=lambda key: (scores[key]["score"], key != gap.get("aspect")))
    item = scores[aspect]
    if item["score"] == 4:
        return None
    focus = dict(aspect=aspect, frame=item["frame"], score=item["score"], advice=item["reason"])
    if gap.get("aspect") == aspect and gap.get("frame") == item["frame"]:
        focus.update(advice=gap["fix"], contrast=gap["contrast"])
    return focus
