"""Parametric model contract: the modeler expert chooses primitive parts, Blender executes the data.

Adapted from RuoLing (若灵) `modeling.py`, Apache-2.0, Copyright 2026 RuoLing contributors.
Changes: trimmed to game-asset needs (no labels/texture refs, adds emission) and a game-ready origin."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Number = Annotated[float, Field(allow_inf_nan=False)]
Size = Annotated[float, Field(gt=0.0001, allow_inf_nan=False)]
Unit = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Identifier = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,47}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelMaterial(StrictModel):
    id: Identifier
    color: tuple[Unit, Unit, Unit] = Field(description="sRGB 0-1（十六进制 / 255）")
    roughness: Unit = 0.5
    metallic: Unit = 0
    emission: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False)] = Field(0, description="自发光强度，0 为不发光")
    alpha: Unit = 1


class PartArray(StrictModel):
    """Linear repetition along an offset in the part's local axes (fence posts, windows, teeth)."""
    count: int = Field(ge=2, le=64)
    offset: tuple[Number, Number, Number]


class ModelPart(StrictModel):
    id: Identifier
    shape: Literal["box", "cylinder", "sphere", "torus", "cone", "capsule", "hemisphere", "tube"]
    size: tuple[Size, Size, Size] = Field(description="包围盒尺寸 (x, y, z)，单位米")
    position: tuple[Number, Number, Number] = Field(description="中心位置，Z 轴向上，-Y 为正面")
    rotation: tuple[Number, Number, Number] = Field((0, 0, 0), description="欧拉角（弧度）")
    material: Identifier | None = None
    bevel: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 0
    segments: int = Field(default=32, ge=3, le=128)
    wall: Annotated[float, Field(gt=0, allow_inf_nan=False)] | None = Field(None, description="仅 tube：壁厚")
    array: PartArray | None = None
    cutter: bool = Field(False, description="切割体：不渲染，只用于在 cut_by 它的零件上挖孔")
    cut_by: list[Identifier] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def check(self):
        if self.bevel > min(self.size) / 2:
            raise ValueError("bevel 不能超过最小尺寸的一半")
        if self.shape == "tube":
            if self.wall is None or self.wall >= min(self.size[:2]) / 2:
                raise ValueError("tube 需要 wall，且小于 x/y 较小尺寸的一半")
        elif self.wall is not None:
            raise ValueError("wall 只适用于 tube")
        if self.material is None and not self.cutter:
            raise ValueError("可见零件必须指定 material；只有 cutter 可以省略")
        if self.cutter and self.cut_by:
            raise ValueError("切割体本身不能再被切割")
        if self.id in self.cut_by:
            raise ValueError("零件不能切割自己")
        return self


class ModelSpec(StrictModel):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=2000)
    materials: list[ModelMaterial] = Field(min_length=1, max_length=24)
    parts: list[ModelPart] = Field(min_length=1, max_length=128)
    origin: Literal["ground_center", "center"] = Field("ground_center", description="导出时的原点：底面中心（角色/道具）或几何中心")

    @model_validator(mode="after")
    def references(self):
        material_ids = {m.id for m in self.materials}
        if len(material_ids) != len(self.materials) or len({p.id for p in self.parts}) != len(self.parts):
            raise ValueError("material 与 part 的 id 必须唯一")
        missing = [p.id for p in self.parts if p.material is not None and p.material not in material_ids]
        if missing:
            raise ValueError(f"这些零件引用了不存在的材质：{', '.join(missing)}")
        cutters = {p.id for p in self.parts if p.cutter}
        for part in self.parts:
            unknown = [ref for ref in part.cut_by if ref not in cutters]
            if unknown:
                raise ValueError(f"{part.id} 的 cut_by 必须引用 cutter 零件：{', '.join(unknown)}")
        if sum(p.array.count if p.array else 1 for p in self.parts) > 512:
            raise ValueError("阵列展开后最多 512 个零件实例")
        if not any(not p.cutter for p in self.parts):
            raise ValueError("模型至少需要一个可见零件")
        return self
