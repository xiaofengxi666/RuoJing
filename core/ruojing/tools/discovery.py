"""Expose optional tool schemas from an agent's current, authorized catalog."""
from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolFailure, registry


# Everything else (including validation, reporting and ordinary editing) stays resident.
OPTIONAL = frozenset({
    "engine_export", "engine_open", "bundle_web_game", "install_model_delivery_runtime",
    "prepare_sprite", "generate_image", "generate_speech", "generate_3d_model", "build_parametric_model",
    "render_sprites", "rig_and_animate", "blender_rt_start", "blender_rt_see", "blender_rt_do",
    "blender_rt_plan", "blender_rt_export", "inspect_character_avatar", "export_character_avatar",
    "export_character_motion", "mcp_list_tools", "mcp_call_tool", "lookup_api", "import_asset",
})


class DiscoverTools(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field("", max_length=100, description="工具全名或用途关键词；留空列出目录")


@registry.register("discover_tools", "查找并载入工具参数，下一轮即可调用。", DiscoverTools, replay_safe=True)
async def discover_tools(ctx, args):
    catalog = ctx.state.get("discoverable_tools", {})
    if not args.query:
        return "可按需载入：" + "、".join(catalog)
    query = args.query.casefold()
    matches = ([query] if query in catalog else
               [name for name, description in catalog.items() if query in (name + " " + description).casefold()])
    if not matches:
        raise ToolFailure("当前工具目录中找不到匹配项。可选：" + "、".join(catalog), error_code="INVALID_ARGUMENTS")
    if len(matches) > 4:
        return "匹配多个工具，请按名称或更具体的关键词载入：" + "、".join(matches)
    loaded = ctx.state.setdefault("loaded_tools", [])
    for name in matches:
        if name not in loaded:
            loaded.append(name)
    return "下一轮可使用以下工具及完整参数：" + "、".join(matches)
