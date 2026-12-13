"""Persisted creation-node data; generated assets remain in the project asset library."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GENERATION_TYPES = {"text", "image", "video", "model3d", "audio"}
AudioKind = Literal["speech", "sfx", "music"]


class GenerationInput(BaseModel):
    """The effective inputs of a result, excluding layout and preview settings."""
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    type: Literal["text", "image", "video", "model3d", "audio"]
    prompt: str = Field(max_length=20000)
    provider: str = Field(default="", max_length=200)
    size: str | None = Field(default=None, max_length=40)
    seconds: float | None = Field(default=None, ge=.25, le=45)
    audio_kind: AudioKind | None = None
    mode: Literal["text", "image"] | None = None
    images: list[str] = Field(default_factory=list, max_length=400)
    reference_url: str | None = Field(default=None, max_length=4096)


class GenerationData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(default="", max_length=4000)
    provider: str = Field(default="", max_length=200)
    asset_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    candidates: list[str] = Field(default_factory=list, max_length=40)
    output_text: str = Field(default="", max_length=20000)
    job_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    applied_job_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    result_input: GenerationInput | None = None


class ImageGenerationData(GenerationData):
    reference_asset_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    size: Literal["1024x1024", "1536x1024", "1024x1536", "1280x720", "720x1280", "512x512"] = "1024x1024"


class AudioGenerationData(GenerationData):
    prompt: str = Field(default="", max_length=10000)
    audio_kind: AudioKind = "sfx"
    seconds: float = Field(4, ge=.25, le=45)


class VideoGenerationData(GenerationData):
    reference_url: str = Field(default="", max_length=4096)
    size: Literal["1280x720", "720x1280"] = "1280x720"
    seconds: Literal[4, 8, 12] = 8
    reference_asset_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")


class WorkbenchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    view: Literal["perspective", "front", "right", "back", "top"] = "perspective"
    wireframe: bool = False
    grid: bool = True
    auto_rotate: bool = False
    exposure: float = Field(default=1, ge=0.2, le=2, allow_inf_nan=False)


class ModelGenerationData(GenerationData):
    mode: Literal["text", "image"] = "image"
    reference_asset_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,120}$")
    workbench: WorkbenchSettings = Field(default_factory=WorkbenchSettings)
