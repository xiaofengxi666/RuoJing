"""Pixel effect atlases use row-major frames and retain their rendering parameters."""
import io
import math
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .effect_composition import CUSTOM_EFFECT_ID, EffectComposition


# These original spells retain their published IDs so existing projects can reopen them.
_ORIGINAL_SPELL_IDS = {"small-magic/frost", "small-magic/singularity", "small-magic/cleave"}


class EffectOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    palette: Literal["original", "violet", "frost", "gold"] = "original"
    speed: Literal[0.5, 1, 1.5, 2] = 1
    mirror: bool = False
    seed: int = Field(default=4, ge=0, le=2147483647)


class ShieldFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    version: Literal[1] = 1
    event: Literal["shield_hit", "wave_blocked"]
    attachment: Literal["Chest", "ShieldHand"]
    sound: Literal["crystal", "metal", "silent"]
    volume_db: float = Field(ge=-40, le=0)
    camera_shake: float = Field(ge=0, le=0.25)


class PixelEffectSheet(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    format: Literal["pixelfx-spritesheet"] = "pixelfx-spritesheet"
    version: Literal[1] = 1
    effect_id: str = Field(pattern=r"^[a-z-]+/[a-z-]+$", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    # pixel：pixelfx 像素特效，游戏内用 nearest 过滤；smooth：若境自制的 2D／3D 特效，平滑边缘，用线性过滤
    style: Literal["pixel", "smooth"] = "pixel"
    # 3d：three.js 立体场景按固定俯角烘焙成的图集，帧布局与 2D 图集相同；旧资产缺省为 2d
    dimension: Literal["2d", "3d"] = "2d"
    frame_width: int = Field(ge=1, le=512)
    frame_height: int = Field(ge=1, le=512)
    frames: int = Field(ge=1, le=720)
    preview_frame: int | None = Field(None, ge=0)
    columns: int = Field(ge=1, le=64)
    fps: Literal[30] = 30
    loop: bool
    origin: tuple[int, int]
    options: EffectOptions = Field(default_factory=EffectOptions)
    composition: EffectComposition | None = None
    feedback: ShieldFeedback | None = None
    reference_effect_id: str | None = Field(None, pattern=r"^[a-z-]+/[a-z-]+$", max_length=80)

    @property
    def is_small_magic_preset(self) -> bool:
        return (self.dimension == "3d" and self.effect_id.startswith("small-magic/")
                and self.effect_id not in _ORIGINAL_SPELL_IDS)

    @model_validator(mode="after")
    def layout(self):
        if self.feedback and (self.effect_id != "ruojing/shield-hit" or self.loop
                              or self.style != "smooth" or self.dimension != "2d"):
            raise ValueError("护盾反馈绑定需要单次播放的 2D 护盾受击图集")
        if self.preview_frame is not None and self.preview_frame >= self.frames:
            raise ValueError("特效预览帧超出图集范围")
        if (self.effect_id == CUSTOM_EFFECT_ID) != (self.composition is not None):
            raise ValueError('自制特效必须附带可编辑工程，预设特效不接收自制工程')
        if self.reference_effect_id and (not self.composition or self.reference_effect_id == CUSTOM_EFFECT_ID):
            raise ValueError('改作特效须保存可编辑工程及原预设 ID')
        if self.composition:
            c = self.composition
            size = 64 if c.style == 'pixel' else 256
            if (self.dimension != c.dimension or self.style != c.style or self.name != c.name
                    or (self.frame_width, self.frame_height) != (size, size)
                    or self.frames != math.ceil(c.duration * 30 / self.options.speed) or self.loop != c.loop
                    or self.origin != (size // 2, size // 2)):
                raise ValueError('自制特效工程与烘焙帧信息不一致')
        if self.columns > self.frames or not (0 <= self.origin[0] <= self.frame_width and 0 <= self.origin[1] <= self.frame_height):
            raise ValueError("特效帧布局或原点无效")
        if max(self.frame_width * self.columns, self.frame_height * math.ceil(self.frames / self.columns)) > 8192:
            raise ValueError("特效精灵图边长不能超过 8192 像素")
        if self.dimension == "3d" and self.style != "smooth":
            raise ValueError("3D 特效图集须为平滑画风")
        return self

    def inspect(self, content: bytes):
        try:
            with Image.open(io.BytesIO(content)) as image:
                expected = (self.frame_width * self.columns, self.frame_height * math.ceil(self.frames / self.columns))
                if image.format != "PNG" or image.size != expected or image.mode != "RGBA":
                    raise ValueError("特效 PNG 的尺寸或透明通道与帧信息不一致")
                image.load()
                index = self.preview_frame if self.preview_frame is not None else self.frames // 3
                x, y = index % self.columns * self.frame_width, index // self.columns * self.frame_height
                preview = io.BytesIO()
                image.crop((x, y, x + self.frame_width, y + self.frame_height)).save(preview, format="PNG")
                return preview.getvalue()
        except (UnidentifiedImageError, OSError) as error:
            raise ValueError("无法读取特效 PNG") from error
