"""Pixel effect atlases use row-major frames and retain their rendering parameters."""
import io
import math
from typing import Literal

from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, ConfigDict, Field, model_validator


class EffectOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    palette: Literal["original", "violet", "frost", "gold"] = "original"
    speed: Literal[0.5, 1, 1.5, 2] = 1
    mirror: bool = False
    seed: int = Field(default=4, ge=0, le=2147483647)


class PixelEffectSheet(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    format: Literal["pixelfx-spritesheet"] = "pixelfx-spritesheet"
    version: Literal[1] = 1
    effect_id: str = Field(pattern=r"^[a-z-]+/[a-z-]+$", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    frame_width: int = Field(ge=1, le=512)
    frame_height: int = Field(ge=1, le=512)
    frames: int = Field(ge=1, le=720)
    columns: int = Field(ge=1, le=64)
    fps: Literal[30] = 30
    loop: bool
    origin: tuple[int, int]
    options: EffectOptions = Field(default_factory=EffectOptions)

    @model_validator(mode="after")
    def layout(self):
        if self.columns > self.frames or not (0 <= self.origin[0] <= self.frame_width and 0 <= self.origin[1] <= self.frame_height):
            raise ValueError("特效帧布局或原点无效")
        if max(self.frame_width * self.columns, self.frame_height * math.ceil(self.frames / self.columns)) > 8192:
            raise ValueError("特效精灵图边长不能超过 8192 像素")
        return self

    def inspect(self, content: bytes):
        try:
            with Image.open(io.BytesIO(content)) as image:
                expected = (self.frame_width * self.columns, self.frame_height * math.ceil(self.frames / self.columns))
                if image.format != "PNG" or image.size != expected or image.mode != "RGBA":
                    raise ValueError("特效 PNG 的尺寸或透明通道与帧信息不一致")
                image.load()
                index = min(self.frames - 1, self.frames // 3)
                x, y = index % self.columns * self.frame_width, index // self.columns * self.frame_height
                preview = io.BytesIO()
                image.crop((x, y, x + self.frame_width, y + self.frame_height)).save(preview, format="PNG")
                return preview.getvalue()
        except (UnidentifiedImageError, OSError) as error:
            raise ValueError("无法读取特效 PNG") from error
