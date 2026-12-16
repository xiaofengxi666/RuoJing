"""Expose optional tool schemas from an agent's current, authorized catalog."""
import re

from pydantic import BaseModel, ConfigDict, Field

from ..runtime.tools import ToolFailure, registry


# Everything else (including validation, reporting and ordinary editing) stays resident.
OPTIONAL = frozenset({
    "save_production_contract",
    "engine_export", "engine_open", "bundle_web_game", "install_model_delivery_runtime",
    "prepare_sprite", "generate_image", "generate_speech", "generate_3d_model", "build_parametric_model",
    "render_sprites", "rig_and_animate", "blender_rt_start", "blender_rt_see", "blender_rt_do",
    "blender_rt_plan", "blender_rt_export", "inspect_character_avatar", "export_character_avatar",
    "export_character_motion", "mcp_list_tools", "mcp_call_tool", "lookup_api", "import_asset",
})
_QUERY_SPLIT = re.compile(r"[\s_\-/,:;，、；]+")


def search_tool_catalog(catalog: dict[str, str], query: str, *, limit: int = 8) -> list[str]:
    """Rank authorized optional tools by exact name, substring, and multi-token relevance."""
    raw = (query or "").strip().casefold()
    if not raw:
        return list(catalog)
    if (exact := query.strip()) in catalog:
        return [exact]
    if raw in catalog:
        return [raw]
    for name in catalog:
        if name.casefold() == raw:
            return [name]
    tokens = [tok for tok in _QUERY_SPLIT.split(raw) if tok]
    scored: list[tuple[int, str]] = []
    for name, description in catalog.items():
        name_low = name.casefold()
        desc_low = (description or "").casefold()
        haystack = f"{name_low} {desc_low}"
        score = 0
        if raw in name_low:
            score += 100
        elif raw in desc_low:
            score += 50
        if tokens:
            if all(tok in haystack for tok in tokens):
                for tok in tokens:
                    if tok in name_low:
                        score += 20
                        if name_low.startswith(tok):
                            score += 5
                    elif tok in desc_low:
                        score += 8
            elif score == 0:
                continue
        if score > 0:
            scored.append((score, name))
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [name for _, name in scored[: max(1, limit)]]


class DiscoverTools(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    query: str = Field("", max_length=100, description="工具全名或用途关键词；留空列出目录")


@registry.register("discover_tools", "查找并载入工具参数，下一轮即可调用。", DiscoverTools, replay_safe=True)
async def discover_tools(ctx, args):
    catalog = ctx.state.get("discoverable_tools", {})
    if not args.query:
        return "可按需载入：" + "、".join(catalog)
    # A tool in the current request is usable already, even if it is absent from
    # the optional catalog. Only accept explicit lists of authorized names.
    presented = ctx.presented_tools
    names = list(dict.fromkeys(re.split(r"[\s,:;，、；]+", args.query.strip())))
    if ("play_game" in presented and "play_game" in catalog
            and args.query in {"play_game", "audio_check", "record", "visual_setup", "standalone"}):
        loaded = ctx.state.setdefault("loaded_tools", [])
        if "play_game" not in loaded:
            loaded.append("play_game")
        return "下一轮将展开 play_game 的完整参数，包括音频检测、录制、预设和单文件。"
    existing = []
    if all(name in catalog or name in presented for name in names):
        existing = [name for name in names if name in presented]
        matches = [name for name in names if name not in presented]
        if not matches:
            return "已提供这些工具，可直接调用，无需再次查询：" + "、".join(existing)
    else:
        matches = search_tool_catalog(catalog, args.query, limit=len(catalog) or 1)
    if not matches:
        raise ToolFailure("当前工具目录中找不到匹配项。可选：" + "、".join(catalog), error_code="INVALID_ARGUMENTS")
    if len(matches) > 4:
        return "匹配多个工具，请按名称或更具体的关键词载入：" + "、".join(matches)
    loaded = ctx.state.setdefault("loaded_tools", [])
    for name in matches:
        if name not in loaded:
            loaded.append(name)
    prior = "以下工具已可直接使用：" + "、".join(existing) + "。" if existing else ""
    return prior + "下一轮可使用以下工具及完整参数：" + "、".join(matches)
