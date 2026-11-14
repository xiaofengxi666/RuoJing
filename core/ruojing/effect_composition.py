"""Data-only projects shared by AI drafting, manual editing and baked effect assets."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


CUSTOM_EFFECT_ID = 'custom/composed'


class EffectLayer(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)
    id: str = Field(pattern=r'^[A-Za-z0-9_-]{1,48}$')
    name: str = Field(min_length=1, max_length=40)
    type: Literal['particles', 'ring', 'glow', 'arc', 'lightning']
    enabled: bool = True
    start: float = Field(default=0, ge=0, le=6)
    duration: float = Field(default=1.5, ge=.1, le=6)
    x: float = Field(default=0, ge=-100, le=100)
    y: float = Field(default=0, ge=-100, le=100)
    z: float = Field(default=0, ge=-100, le=100)
    color: str = Field(default='#c69bff', pattern=r'^#[0-9a-fA-F]{6}$')
    end_color: str = Field(default='#ffcde9', pattern=r'^#[0-9a-fA-F]{6}$')
    opacity: float = Field(default=.9, ge=0, le=1)
    blend: Literal['add', 'normal'] = 'add'
    count: int = Field(default=32, ge=1, le=120)
    emission: Literal['burst', 'continuous'] = 'burst'
    size: float = Field(default=5, ge=1, le=64)
    end_size: float = Field(default=0, ge=0, le=128)
    speed: float = Field(default=70, ge=0, le=180)
    direction: float = Field(default=-90, ge=-180, le=180)
    spread: float = Field(default=360, ge=0, le=360)
    gravity: float = Field(default=20, ge=-240, le=240)
    rotation: float = Field(default=0, ge=-720, le=720)

    @field_validator('color', 'end_color')
    @classmethod
    def lowercase_color(cls, value):
        return value.lower()


class EffectComposition(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False, str_strip_whitespace=True)
    version: Literal[1] = 1
    name: str = Field(min_length=1, max_length=60)
    dimension: Literal['2d', '3d'] = '2d'
    style: Literal['pixel', 'smooth'] = 'smooth'
    duration: float = Field(default=2, ge=.5, le=6)
    loop: bool = False
    layers: list[EffectLayer] = Field(default_factory=list, max_length=12)

    @model_validator(mode='after')
    def layout(self):
        if self.dimension == '3d' and self.style != 'smooth':
            raise ValueError('3D 特效工程须使用平滑画风')
        if len({layer.id for layer in self.layers}) != len(self.layers):
            raise ValueError('特效图层 id 重复')
        if any(layer.start + layer.duration > self.duration + .00001 for layer in self.layers):
            raise ValueError('图层时间不能超出特效时长')
        if sum(layer.count for layer in self.layers if layer.type == 'particles') > 640:
            raise ValueError('一个特效工程最多 640 个粒子')
        return self


class EffectDraft(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    composition: EffectComposition
    summary: str = Field(default='', max_length=600)
    prompt: str = Field(default='', max_length=2000)


def effect_creation_prompt(instruction: str, composition: EffectComposition | None) -> str:
    import json
    schema = EffectComposition.model_json_schema()
    current = composition.model_dump() if composition else None
    return f'''你是游戏特效设计师。按用户描述制作一个全新的、可以直接播放和继续编辑的特效工程。
用户描述：{instruction}
当前可编辑工程（为空时从头制作；非空时按要求修改，并保留不需要修改的图层）：
{json.dumps(current, ensure_ascii=False)}

工程 JSON Schema：
{json.dumps(schema, ensure_ascii=False)}

只输出 JSON：{{"summary":"简述层次、动作和节奏", "composition":{{完整特效工程}}}}。
实际制作 particles 粒子、ring 光环、glow 辉光、arc 弧光、lightning 闪电图层，不能只返回预设名称或使用说明。
分辨率固定为 256x256（像素画风为 64x64），锚点位于画面中央。x、y 为相对锚点的像素，y 向下；z 用于 3D 深度。
size/end_size 为始末半径，speed 为像素每秒，direction 为角度（0 向右、-90 向上），spread 为发射角范围，gravity 为像素每秒平方，rotation 为度每秒。
start/duration 决定图层时间区间，不得超出工程 duration（0.5 至 6 秒）。颜色使用 #rrggbb，color 逐渐过渡到 end_color。
particles 支持 burst 爆发或 continuous 连续发射；count 每层最多 120、全工程最多 640。最多 12 层，至少一层启用。
ring/glow/arc 的大小在图层生命周期内变化并淡出。lightning 沿 direction 延伸、长度由 size 到 end_size 控制。
3D 使用真实立体粒子和网格，dimension=3d 时 style 必须为 smooth；像素特效使用 dimension=2d、style=pixel。
安排蓄力、爆发、消散等阶段，使主要视觉落在画幅内。输出纯数据，禁止输出代码、HTML、脚本或外部资源。'''
