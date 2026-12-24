"""Resolve declared capabilities against the tools and settings of a particular run."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..capabilities import CAPABILITY_SPEC_MAP, ENGINE_IDS, MAX_SELECTED_EXPERTS, CapabilityId, parse_mcp_capability
from ..capability_status import capability_availability, capability_is_available, mcp_capability_metadata
from ..library import MAX_SELECTED_SKILLS, SKILL_BUDGET
from .adapters import RuntimeId
from .creation_policy import GenerationOptions, expert_generation_tools
from .harness_bridge import GAME_TOOLS
from .production_routes import ProductionRoute, route_allows_tool
from .roles import Role


class CreationCapabilityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    engine: str = Field(max_length=max(map(len, ENGINE_IDS)))
    project_id: str | None = Field(None, max_length=100)
    mode: Literal["agent", "auto", "team", "expert"] = "team"
    runtime: RuntimeId = "native"
    role: str | None = Field(None, max_length=100)
    team_id: str | None = Field(None, max_length=100)
    expert_roles: list[str] | None = Field(None, max_length=MAX_SELECTED_EXPERTS)
    skill_ids: list[str] | None = Field(None, max_length=MAX_SELECTED_SKILLS)
    generation_options: GenerationOptions | None = None
    production_route: ProductionRoute | None = None
    workflow: Literal["auto", "direct", "default", "custom"] = "auto"
    workflow_steps: list[Literal["design", "model", "viewer", "audio"]] = Field(default_factory=list, max_length=4)


class CapabilityCheck(BaseModel):
    id: CapabilityId
    label: str
    source: str
    source_id: str | None = None
    required: bool
    status: Literal["ready", "fallback", "blocked"]
    reason: Literal["configuration", "disabled", "route", "expert", "workspace", "runtime"] | None = None
    message: str = ""
    fallback: str = ""
    settings_section: Literal["image", "model3d", "game_audio", "tts", "video", "engines", "extensions"]


REASONS = {
    "configuration": "服务尚未配置或启用，请前往设置。",
    "disabled": "此能力在本次创作中已关闭。",
    "route": "所选制作路线无法使用此能力，请调整制作路线。",
    "expert": "本次参与且适用此 Skill 的专家没有对应工具，请调整专家或 Skill。",
    "workspace": "当前项目未开启共享 MCP，请在工作空间设置中开启。",
    "runtime": "当前运行时未接入若境生成工具，请切换运行时。",
}


def declared_capabilities(skills, profile=None):
    entries = [(skill, binding) for skill in skills for binding in skill.get("capabilities", [])]
    skill_caps = {binding["id"] for _, binding in entries}
    if profile:
        entries.extend((profile, {"id": cid, "required": False})
                       for cid in profile.get("capabilities", []) if cid not in skill_caps)
    return entries


def team_skill_ids(profile, skill_ids):
    if profile and profile["skill_ids"] and skill_ids != []:
        return list(dict.fromkeys([*profile["skill_ids"], *(skill_ids or [])]))
    return skill_ids


def check_skill_recipients(skills: list[dict], roles: list[Role]) -> None:
    remaining = {role.id: SKILL_BUDGET for role in roles}
    for skill in skills:
        recipients = [identity for identity in remaining
                      if identity == "agent" or not skill["roles"] or identity in skill["roles"]]
        if not recipients:
            raise ValueError(f"所选 Skill「{skill['name']}」在当前专家团或制作流程中没有适用的专家，请调整成员或制作流程。")
        size = len(skill["instructions"])
        eligible = [identity for identity in recipients if remaining[identity] >= size]
        if not eligible:
            raise ValueError(f"所选 Skill「{skill['name']}」超出接手专家的 {SKILL_BUDGET} 字预算，请减少绑定或改用按需匹配。")
        for identity in eligible:
            remaining[identity] -= size


def _unavailable_reason(cid, tool, users, options, route, runtime, available, mcp):
    if not route_allows_tool(route, tool):
        return "route"
    if runtime == "jiuwenswarm" or (runtime == "deepseek_harness" and (mcp or tool not in GAME_TOOLS)):
        # The Harness bridge serves RuoJing's game tools only; user MCP servers are not forwarded.
        return "runtime"
    if mcp and mcp["enabled"] and not mcp["workspace_enabled"]:
        return "workspace"
    if not capability_is_available(available, cid):
        return "configuration"
    if options is not None and options.get(cid) is False:
        return "disabled"
    if mcp:
        if not any(not mcp["roles"] or role.id in mcp["roles"] for role in users):
            return "expert"
    elif not any(tool in role.tools or (runtime == "native" and tool in expert_generation_tools(role, options))
                 for role in users):
        return "expert"
    return None


def check_capabilities(services, entries, roles: list[Role], *, options=None, route="auto", runtime="native",
                       workspace=None) -> list[CapabilityCheck]:
    if not entries:
        return []
    available = capability_availability(services.settings, blender_available=bool(services.blender.executable()),
                                        library=services.library, workspace=workspace)
    servers = mcp_capability_metadata(services.library, workspace=workspace)
    checks = []
    for source, binding in entries:
        cid, required = binding["id"], binding.get("required", False)
        users = [role for role in roles if role.id == "agent" or not source.get("roles") or role.id in source["roles"]]
        mcp = None
        if parsed := parse_mcp_capability(cid):
            server, tool_name = parsed
            mcp = servers.get(f"mcp:{server}")
            label = f"MCP · {mcp['name'] if mcp else server}"
            if tool_name:
                label += f" / {tool_name}"
            tool, section, default_fallback = "mcp_call_tool", "extensions", "使用已有素材或内置工具"
        else:
            spec = CAPABILITY_SPEC_MAP[cid]
            label, tool, section, default_fallback = (spec["label"], spec["tools"][0], spec["settings_section"], spec["fallback"])
        reason = _unavailable_reason(cid, tool, users, options, route, runtime, available, mcp)
        status = "ready" if reason is None else "blocked" if required else "fallback"
        checks.append(CapabilityCheck(id=cid, label=label, source=source["name"], source_id=source.get("id"),
                                     required=required, status=status,
                                     reason=reason, message=REASONS[reason] if reason else "",
                                     fallback=(binding.get("fallback") or "").strip() or default_fallback,
                                     settings_section=section))
    return checks


def require_capabilities(checks: list[CapabilityCheck]):
    missing = [f"「{item.source}」需要{item.label}。{item.message}" for item in checks if item.status == "blocked"]
    if missing:
        raise ValueError(" ".join(missing))
