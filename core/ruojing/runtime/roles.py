"""Experts are Markdown files with a small front matter block; the body is the role's system prompt."""
import re
from dataclasses import dataclass, field
from pathlib import Path

from ..capabilities import ENGINEER_ROLES, engineer_for

ROLES_DIR = Path(__file__).resolve().parents[1] / "roles"


@dataclass
class Role:
    id: str
    name: str
    title: str
    description: str
    tools: list[str]
    lane: str = "llm"
    color: str = "#8b9bb4"
    engines: list[str] = field(default_factory=list)  # empty = every engine
    prompt: str = ""

    def id_for_engine(self, engine: str) -> str:
        if not self.engines or engine in self.engines:
            return self.id
        if self.id in ENGINEER_ROLES:
            return engineer_for(engine)
        raise ValueError(f"{self.name} 暂不支持当前项目引擎")

    def public(self) -> dict:
        return dict(id=self.id, name=self.name, title=self.title, description=self.description, lane=self.lane,
                    tools=self.tools, color=self.color, engines=self.engines)


class RoleFileError(ValueError):
    pass


# 字段 → 是否为列表。`color: #fff` 这类写法不是合法 YAML，所以保留这个小解析器并严格校验。
FIELDS = {"id": False, "name": False, "title": False, "description": False, "tools": True, "lane": False,
          "color": False, "engines": True}
REQUIRED = ("id", "name", "tools")
ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,31}$")


def _scalar(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _parse(text: str) -> tuple[dict, str]:
    text = text.lstrip("﻿").replace("\r\n", "\n")
    if not text.startswith("---\n") or "\n---" not in text[3:]:
        raise RoleFileError("缺少以 --- 包围的 front matter")
    head, body = text[4:].split("\n---", 1)
    meta: dict = {}
    for number, line in enumerate(head.splitlines(), start=2):
        if not line.strip() or line.lstrip().startswith("# "):
            continue
        key, colon, value = line.partition(":")
        key, value = key.strip(), value.strip()
        if not colon or not key:
            raise RoleFileError(f"第 {number} 行应为 key: value")
        if key not in FIELDS:
            raise RoleFileError(f"第 {number} 行：未知字段 {key}（可用：{', '.join(FIELDS)}）")
        if key in meta:
            raise RoleFileError(f"第 {number} 行：字段 {key} 重复")
        if FIELDS[key]:
            if not (value.startswith("[") and value.endswith("]")):
                raise RoleFileError(f"第 {number} 行：{key} 应写成 [a, b] 列表")
            value = [_scalar(v.strip()) for v in value[1:-1].split(",") if v.strip()]
        else:
            value = _scalar(value)
        meta[key] = value
    missing = [key for key in REQUIRED if not meta.get(key)]
    if missing:
        raise RoleFileError("缺少必填字段：" + ", ".join(missing))
    if not ID_PATTERN.match(meta["id"]):
        raise RoleFileError(f"id {meta['id']!r} 只能包含小写字母、数字和下划线，并以字母开头")
    return meta, body.strip()


def load_roles(directory: Path = ROLES_DIR) -> dict[str, Role]:
    roles = {}
    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("_"):
            continue
        try:
            meta, body = _parse(path.read_text("utf-8"))
            if meta["id"] != path.stem:
                raise RoleFileError(f"id {meta['id']} 与文件名不一致")
            if not body:
                raise RoleFileError("缺少角色提示词正文")
        except RoleFileError as error:
            raise RoleFileError(f"角色文件 {path.name}：{error}") from None
        # Asking the user and inspecting images are cross-role primitives, not craft-specific permissions.
        tools = list(dict.fromkeys([*meta["tools"], "ask_user", "view_image"]))
        roles[meta["id"]] = Role(id=meta["id"], name=meta["name"], title=meta.get("title", meta["name"]),
                                 description=meta.get("description", ""), tools=tools,
                                 lane=meta.get("lane", "llm"), color=meta.get("color", "#8b9bb4"),
                                 engines=meta.get("engines", []), prompt=body)
    return roles


def shared_prompt(directory: Path = ROLES_DIR) -> str:
    path = directory / "_shared.md"
    return path.read_text("utf-8").strip() if path.is_file() else ""
