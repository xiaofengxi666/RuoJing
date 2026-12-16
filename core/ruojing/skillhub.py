"""Export instruction-only Skills in the openJiuwen Agentic Hub package format.

Independently implemented against skillhub/cli/cli_core/plugin.py and its CLI
documentation (Apache-2.0). No upstream implementation is bundled; see NOTICE.
"""
import io
import json
import zipfile

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .library import SkillInput


class HubPackage(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    slug: str = Field(min_length=1, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
    author: str = Field(min_length=1, max_length=80)
    version: str = Field(default="1.0.0", max_length=32, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")

    @field_validator("slug")
    @classmethod
    def portable_directory(cls, value):
        reserved = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}
        if value in reserved:
            raise ValueError("发布标识不能使用 Windows 保留目录名")
        return value

    @property
    def filename(self):
        return f"{self.slug}-{self.version}.zip"


class SkillHubExport(HubPackage):
    skill: SkillInput


def export_skill_package(spec: SkillHubExport) -> bytes:
    """Build solely from the submitted fields; never read project files or settings."""
    skill = spec.skill
    # JSON scalars/sequences are valid YAML. Escape Unicode in the header so
    # newlines, quotes and YAML-special characters cannot create extra fields.
    header = {
        "name": spec.slug,
        "description": skill.description,
        "display_name": skill.name,
        "author": spec.author,
        "version": spec.version,
        "tags": ["game-development", "ruojing", *skill.engines],
        "compatibility": "Written for RuoJing game-development agents. Referenced tools and project files must be provided by the receiving platform.",
    }
    lines = ["---", *(f"{key}: {json.dumps(value)}" for key, value in header.items()), "metadata:"]
    # These describe the source Skill, not executable permissions or scheduling
    # instructions. In particular, enabled/always must not activate a remote Skill.
    meta_entries = {"ruojing-roles": skill.roles, "ruojing-engines": skill.engines}
    if skill.capabilities:
        meta_entries["ruojing-capabilities"] = [entry.model_dump() for entry in skill.capabilities]
    for key, value in meta_entries.items():
        lines.append(f"  {key}: {json.dumps(json.dumps(value, ensure_ascii=False))}")
    content = "\n".join([*lines, "---", "", skill.instructions, ""])
    readme = (
        f"# {skill.name}\n\n{skill.description}\n\n"
        f"作者：{spec.author}\n\n发布标识：`{spec.slug}`\n\n版本：`{spec.version}`\n\n"
        "这是若境导出的普通 Skill 指令包，入口为 `SKILL.md`。\n"
        "发布前请补齐指令依赖的参考文件、脚本、素材及其许可证，确认接收平台提供所需工具。\n"
        "导出器只使用本次选择的指令和元数据，不读取若境工程文件、运行历史、模型配置或凭据。\n"
        "本包没有自动指定许可证，由作者确认内容权利并补充适用的许可证及来源声明。\n\n"
        "## 使用 Agentic Hub CLI\n\n"
        "在 ZIP 解压后的父目录中执行：\n\n"
        f"```text\nagentichub validate ./{spec.slug}\n"
        f"agentichub publish ./{spec.slug} --plugin-version {spec.version}\n```\n\n"
        "发布前按 CLI 文档配置市场地址和用户令牌；以上导出不会自动上传。\n"
        "官方市场：https://agentichub.openjiuwen.com/\n"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, text in {"SKILL.md": content, "README.md": readme}.items():
            # Stable archive metadata makes repeated exports of the same draft identical.
            entry = zipfile.ZipInfo(f"{spec.slug}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o100644 << 16
            archive.writestr(entry, text.encode("utf-8"))
    return output.getvalue()
