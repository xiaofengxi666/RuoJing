"""Experts are Markdown files with a small front matter block; the body is the role's system prompt."""
from dataclasses import dataclass, field
from pathlib import Path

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

    def public(self) -> dict:
        return dict(id=self.id, name=self.name, title=self.title, description=self.description, lane=self.lane,
                    tools=self.tools, color=self.color, engines=self.engines)


def _parse(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise ValueError("角色文件缺少 front matter")
    head, body = text[3:].split("\n---", 1)
    meta = {}
    for line in head.strip().splitlines():
        key, _, value = line.partition(":")
        value = value.strip()
        if value.startswith("[") and value.endswith("]"):
            value = [v.strip() for v in value[1:-1].split(",") if v.strip()]
        meta[key.strip()] = value
    return meta, body.strip()


def load_roles(directory: Path = ROLES_DIR) -> dict[str, Role]:
    roles = {}
    for path in sorted(directory.glob("*.md")):
        if path.name.startswith("_"):
            continue
        meta, body = _parse(path.read_text("utf-8"))
        roles[meta["id"]] = Role(id=meta["id"], name=meta["name"], title=meta.get("title", meta["name"]),
                                 description=meta.get("description", ""), tools=meta.get("tools", []),
                                 lane=meta.get("lane", "llm"), color=meta.get("color", "#8b9bb4"),
                                 engines=meta.get("engines", []), prompt=body)
    return roles


def shared_prompt(directory: Path = ROLES_DIR) -> str:
    path = directory / "_shared.md"
    return path.read_text("utf-8").strip() if path.is_file() else ""
