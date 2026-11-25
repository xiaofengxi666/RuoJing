"""Portable contributions in a locally installed studio plugin."""
from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .capabilities import MCPInput
from .engines import ENGINE_TYPES
from .paths import sensitive_project_file


class PluginPanel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    html: str = Field(min_length=1, max_length=120_000)


class PluginToolServer(MCPInput):
    """Connections require the creator to enable them in the existing MCP settings."""
    trusted: Literal[False] = False
    enabled: Literal[False] = False

    @model_validator(mode="after")
    def portable(self):
        if self.env or self.headers or self.expected_version is not None:
            raise ValueError("请在本机 MCP 设置中填写环境变量和请求头")
        return self


class PluginProjectType(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,39}$")
    name: str = Field(min_length=1, max_length=80)
    engine: str
    dimension: Literal["2d", "3d"] = "2d"
    files: dict[str, str] = Field(min_length=1, max_length=80)

    @model_validator(mode="after")
    def known_engine(self):
        if self.engine not in ENGINE_TYPES or self.dimension not in ENGINE_TYPES[self.engine].dimensions:
            raise ValueError("项目类型须指定若境支持的基础引擎")
        if self.engine == "dsl" and any(name.split("/")[0].lower() == "export" for name in self.files):
            raise ValueError("DSL 项目类型应提供源文件，export 目录由编译器生成")
        return self

    @field_validator("files")
    @classmethod
    def portable_files(cls, files):
        from .project_transfer import check_path

        names = {name.casefold() for name in files}
        if len(names) != len(files):
            raise ValueError("项目类型的文件名不能仅大小写不同")
        for name in files:
            parts = check_path(name)
            if (any(part.startswith(".") for part in parts) or sensitive_project_file(name)
                    or any(str(parent).casefold() in names for parent in PurePosixPath(name).parents)):
                raise ValueError("项目类型包含无效或冲突的工程路径")
        return files
