from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class WalkSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    forward_axis: Literal["+X", "-X", "+Z", "-Z"] = Field(description="原始 GLB 在站姿下的正面轴")
    cycle_seconds: float = Field(1.0, ge=.6, le=3, description="整轮四拍步态的秒数")
    stride_degrees: float = Field(20, ge=5, le=35, description="腿部摆动的最大角度")
