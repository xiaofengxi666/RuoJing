"""Typed edits to frozen Harness configuration."""
import re
from collections import defaultdict
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from .harness_check import validate
from .runtime.harness import HARNESS_ID, HarnessSnapshot, StageBudgetRatios, digest
from .runtime.hooks import HookRule
from .runtime.tool_guides import ToolGuide


SHA256 = r"^[0-9a-f]{64}$"


class Edit(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RoleSection(Edit):
    kind: Literal["role_section"]
    role: str = Field(pattern=HARNESS_ID)
    before: str = Field(min_length=1, max_length=2400)
    after: str = Field(min_length=1, max_length=3000)


class GuideEdit(Edit):
    kind: Literal["tool_guide"]
    tool: str = Field(pattern=HARNESS_ID)
    instructions: str = Field(min_length=1, max_length=6000)


class HookEdit(Edit):
    kind: Literal["hook"]
    id: str = Field(pattern=HARNESS_ID)
    rule: HookRule | None


class StageBudgetEdit(Edit):
    kind: Literal["stage_budget"]
    ratios: StageBudgetRatios


class RouteEdit(Edit):
    kind: Literal["web_route"]
    route: Literal["auto", "engine", "html"]


class HarnessPatch(Edit):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: Literal[1] = 1
    base_sha: str = Field(pattern=SHA256)
    hypothesis: str = Field(min_length=1, max_length=600)
    failure_category: str = Field(pattern=HARNESS_ID)
    changes: list[Annotated[RoleSection | GuideEdit | HookEdit | StageBudgetEdit | RouteEdit,
                            Field(discriminator="kind")]] = Field(min_length=1, max_length=6)


def apply_patches(base, patches):
    """Resolve edits against the same baseline and reject overlapping targets."""
    if not patches:
        raise ValueError("至少需要一个 Harness 补丁")
    content = base.content
    targets, sections = set(), defaultdict(list)

    def claim(target):
        if target in targets:
            raise ValueError("补丁修改了同一区段：" + "/".join(target))
        targets.add(target)

    for patch in patches:
        if patch.base_sha != base.sha256:
            raise ValueError("补丁的基线 SHA 不匹配")
        for edit in patch.changes:
            if isinstance(edit, RoleSection):
                original = content["roles"].get(edit.role, {}).get("prompt", "")
                matches = list(re.finditer(r"(?m)^" + re.escape(edit.before) + "$", original))
                if (len(matches) != 1 or edit.before == original or edit.before == edit.after
                        or not edit.before.strip() or not edit.after.strip()):
                    raise ValueError(f"{edit.role} 的正文锚点须唯一且只覆盖正文的一个区段")
                start, end = matches[0].span()
                if any(start < other_end and other_start < end for other_start, other_end, _ in sections[edit.role]):
                    raise ValueError(f"{edit.role} 的正文修改重叠")
                sections[edit.role].append((start, end, edit.after))
            elif isinstance(edit, GuideEdit):
                claim((edit.kind, edit.tool))
                guides = content.setdefault("tool_guides", {})
                prior = guides.get(edit.tool, {})
                if prior.get("instructions") == edit.instructions and prior.get("enabled"):
                    raise ValueError(f"{edit.tool} 的工具指南未改变")
                guides[edit.tool] = ToolGuide(version=prior.get("version", 0) + 1,
                                              instructions=edit.instructions).model_dump()
            elif isinstance(edit, HookEdit):
                claim((edit.kind, edit.id))
                rules = content.setdefault("hooks", [])
                index = next((i for i, rule in enumerate(rules) if rule["id"] == edit.id), len(rules))
                if edit.rule is None:
                    if index == len(rules):
                        raise ValueError(f"Hook {edit.id} 不存在")
                    rules.pop(index)
                else:
                    if edit.rule.id != edit.id:
                        raise ValueError("Hook 的目标与规则 ID 不同")
                    rules[index:index + 1] = [edit.rule.model_dump()]
            elif isinstance(edit, StageBudgetEdit):
                claim((edit.kind,))
                content["stage_budget"] = edit.ratios.model_dump()
            else:
                claim((edit.kind,))
                content["web_route"] = edit.route
    for role, edits in sections.items():
        text = content["roles"][role]["prompt"]
        for start, end, replacement in sorted(edits, reverse=True):
            text = text[:start] + replacement + text[end:]
        content["roles"][role]["prompt"] = text

    if set(content) - set(base.content):
        content["version"] = 2
    snapshot = HarnessSnapshot.create("patch-" + digest(content)[:20], content)
    if snapshot.sha256 == base.sha256:
        raise ValueError("补丁未改变 Harness")
    return snapshot


def check_patches(base, patches, *, route=None):
    snapshot = apply_patches(base, patches)
    return snapshot, validate(snapshot, route=route or snapshot.content.get("web_route") or "auto")
