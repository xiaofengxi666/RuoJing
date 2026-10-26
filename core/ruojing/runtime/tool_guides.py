"""Editable tool prose with atomic version history; schemas and handlers stay in code."""
import copy
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..storage import _atomic_write
from .rollout import RecoveryRequired, RunLease

DEFAULT_BOOK = Path(__file__).resolve().parents[1] / "tool-guides.json"


class ToolGuide(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: int = Field(1, strict=True, ge=1)
    enabled: bool = True
    instructions: str = Field(min_length=1, max_length=6000)


class GuideBook(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1] = 1
    guides: dict[str, ToolGuide] = Field(default_factory=dict)
    history: dict[str, list[ToolGuide]] = Field(default_factory=dict)

    @model_validator(mode="after")
    def ordered_history(self):
        for name, entries in self.history.items():
            versions = [item.version for item in entries]
            if name not in self.guides or versions != sorted(set(versions)) or any(
                    version >= self.guides[name].version for version in versions):
                raise ValueError(f"工具 {name} 的历史版本无效")
        return self


def read_book(path=DEFAULT_BOOK):
    return GuideBook.model_validate_json(Path(path).read_text("utf-8-sig"))


def save_guide(directory, name, *, expected_version, instructions=None, enabled=True, restore_version=None):
    from ..tools import builtin, playtest  # noqa: F401
    from .tools import registry
    if name not in registry.names():
        raise ValueError("未注册工具：" + name)
    directory = Path(directory)
    if not (directory / "harness.json").is_file():
        raise ValueError("请先导出完整 Harness 配置")
    try:
        lease = RunLease(directory / ".guide-transaction")
    except RecoveryRequired:
        raise ValueError("工具指南正由另一进程更新，请稍后重试") from None
    try:
        book = read_book(directory / "tool-guides.json")
        current = book.guides.get(name)
        if (current.version if current else 0) != expected_version:
            raise ValueError("工具指南已变化，请刷新版本后重试")
        if restore_version is not None:
            source = next((item for item in [*book.history.get(name, []), *([current] if current else [])]
                           if item.version == restore_version), None)
            if source is None:
                raise ValueError("工具指南历史版本不存在")
            instructions, enabled = source.instructions, source.enabled
        updated = ToolGuide(version=expected_version + 1, instructions=instructions, enabled=enabled)
        if current:
            book.history.setdefault(name, []).append(current)
        book.guides[name] = updated
        _atomic_write(directory / "tool-guides.json", (book.model_dump_json(indent=2) + "\n").encode("utf-8"))
        return updated.model_dump()
    finally:
        lease.close()


def guide_history(directory, name):
    book = read_book(Path(directory) / "tool-guides.json")
    return [item.model_dump() for item in [*book.history.get(name, []), *([book.guides[name]] if name in book.guides else [])]]


def apply_guides(specs, guides):
    result = copy.deepcopy(specs)
    for item in result:
        function = item["function"]
        guide = guides.get(function["name"])
        if guide and guide.get("enabled", True):
            function["description"] += f"\n\n操作指南 v{guide['version']}：\n{guide['instructions']}"
    return result
