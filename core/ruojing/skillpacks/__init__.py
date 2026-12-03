"""随安装包内置的技能包，区分上游原文、为若境改编的流程与若境原创的方法。"""
import copy
import json
import re
from functools import lru_cache
from pathlib import Path

from ..capabilities import ENGINE_IDS, ROLE_IDS
from ..paths import filesystem_path

ROOT = filesystem_path(Path(__file__).parent)
PACKS = ["awesome_gamedev", "game_studios", "ruojing_craft"]
SKILL_PRESETS = {
    "tower-defense": ("gamedev-tower-defense", "craft-economy-pacing", "craft-first-room", "craft-tower-defense-waves"),
}
# 专家用 use_skill 读取技能资料时每页的字数，以及每个专家会话读取资料的合计上限。
REFERENCE_PAGE = 8000
REFERENCE_BUDGET = 24000


def _body(text: str) -> str:
    # 上游 frontmatter 是英文名称与描述，若境用 pack.json 中的中文名称与描述代替。
    return re.sub(r"\A---\r?\n.*?\r?\n---\r?\n", "", text, count=1, flags=re.S).strip()


def _instructions(pack: dict, entry: dict, skill_id: str, references: list[str], body: str) -> str:
    category = entry["path"].split("/")[1]
    source = entry.get("source", entry["path"] + "/SKILL.md")
    if pack.get("original"):
        # 若境自己写的方法没有上游，不能写成“来自”某个第三方项目。
        origin = f"> 本 Skill 是若境原创的制作方法（{pack['license']}），正文位于 `{source}`。"
    else:
        if entry.get("adapted"):
            edition = "正文为适配若境的英文改编"
        else:
            edition = "正文为适配若境的中文改编" if pack.get("adapted") else "正文保持英文原文，已为若境适配"
        origin = f"> 本 Skill 来自 {pack['name']}（{pack['license']}），来源 `{source}`，{edition}。"
    lines = [origin,
             "> 若境使用约定：",
             "> 1. 当前项目的引擎规范、你的角色职责和用户需求优先；与正文冲突时以若境规范为准。",
             "> 2. 只能使用你被授予的工具，不能运行命令行、安装依赖或访问网络。正文中的命令和编辑器操作改为直接在工程文件中实现；"
             "确实需要创作者手动完成的，写进交付说明。",
             f"> 3. 正文提到的同包技能在若境中的 id 为 `{pack['id_prefix']}` 加原名；"
             "出现在可按需加载目录中且与任务相关时用 use_skill 加载，不在目录中就跳过。"]
    if references:
        lines.append(f"> 4. 正文引用的资料用 use_skill 读取：skill_id 填 `{skill_id}`，reference 填路径（"
                     + "、".join(f"`{path}`" for path in references) + "），只读与当前任务相关的。")
    notes = [note for note in (pack["category_notes"].get(category), entry.get("note")) if note]
    if notes:
        lines.append("> 若境补充：" + " ".join(notes))
    return "\n".join(lines) + "\n\n" + body


@lru_cache(maxsize=None)
def _manifest(name: str) -> dict:
    return json.loads((ROOT / name / "pack.json").read_text("utf-8"))


@lru_cache(maxsize=None)
def _load(name: str) -> tuple[dict, ...]:
    directory = ROOT / name
    pack = _manifest(name)
    info = {key: pack[key] for key in ("id", "name", "label", "license", "homepage")}
    if pack.get("original"):
        info["original"] = True
    skills = []
    for entry in pack["skills"]:
        folder = directory / entry["path"]
        skill_id = pack["id_prefix"] + folder.name
        roles, engines = entry.get("roles", []), entry.get("engines", [])
        if not set(roles) <= ROLE_IDS or not set(engines) <= ENGINE_IDS:
            raise ValueError(f"技能包 {name} 的 {skill_id} 包含未知的专家或引擎")
        references = sorted(f"{sub}/{file.name}" for sub in ("references", "assets") if (folder / sub).is_dir()
                            for file in (folder / sub).iterdir() if file.is_file())
        category = entry["path"].split("/")[1]
        skills.append(dict(id=skill_id, name=entry["name"], description=entry["description"], roles=roles, engines=engines,
                           instructions=_instructions(pack, entry, skill_id, references, _body((folder / "SKILL.md").read_text("utf-8"))),
                           pack=info, category=category, category_label=pack["categories"][category],
                           upstream=entry["path"], references=references, version=pack["version"]))
    return tuple(skills)


def pack_skills() -> list[dict]:
    """全部内置技能包中的 Skill（不含启用状态），每次返回独立副本。"""
    return copy.deepcopy([skill for name in PACKS for skill in _load(name)])


def read_reference(skill: dict, path: str) -> str:
    """读取技能包 Skill 附带的资料；只允许运行快照中登记的路径。"""
    if path not in skill.get("references", []):
        raise ValueError("该 Skill 没有这份资料")
    name = next((name for name in PACKS if _manifest(name)["id"] == skill.get("pack", {}).get("id")), None)
    if name is None:
        raise ValueError("该 Skill 所属的技能包已不在当前版本中")
    base = (ROOT / name).resolve()
    target = (base / skill["upstream"] / path).resolve()
    if not target.is_relative_to(base) or not target.is_file():
        raise ValueError("该资料在当前版本的技能包中不存在")
    return target.read_text("utf-8")
