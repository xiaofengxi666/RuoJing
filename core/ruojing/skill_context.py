"""Deterministic skill selection and compact, task-specific catalog presentation."""
import json

from .capabilities import CAPABILITY_SPEC_MAP, parse_mcp_capability
from .capability_status import capability_is_available
from .retrieval import rank

DETAILED_SKILLS = 8


def skill_section(item: dict) -> str:
    return f"## Skill：{item['name']}（{item['id']} v{item['version']}）\n{item['instructions']}"


def mcp_load_hint(server_id: str, tool: str | None) -> str:
    query = f'"{tool}"' if tool else "用途关键词"
    target = f'"{tool}"' if tool else "已载入的工具名"
    return (f'先用 mcp_list_tools(server_id="{server_id}", query={query}) 载入参数，'
            f'下一轮用 mcp_call_tool(server_id="{server_id}", name={target}) 调用')


def _describe_capability(cid: str, mcp_capabilities: dict[str, dict] | None = None, *,
                         deferred_mcp_tools: bool = False) -> tuple[str, str, str, dict | None]:
    """Return (label, tools_text, default_fallback, mcp_meta_or_None) for built-in or MCP capability."""
    if spec := CAPABILITY_SPEC_MAP.get(cid):
        return spec["label"], "、".join(spec["tools"]), spec["fallback"], None
    parsed = parse_mcp_capability(cid)
    if parsed is not None:
        server_id, tool = parsed
        meta = (mcp_capabilities or {}).get(f"mcp:{server_id}")
        server_name = meta["name"] if meta else server_id
        label = f"MCP · {server_name}/{tool}" if tool else f"MCP · {server_name}"
        if deferred_mcp_tools:
            return label, mcp_load_hint(server_id, tool), "改用内置工具或已有素材", meta
        tools = (
            f'mcp_list_tools(server_id="{server_id}") 与 mcp_call_tool(server_id="{server_id}", name="{tool}")'
            if tool else f'mcp_list_tools(server_id="{server_id}") 与 mcp_call_tool(server_id="{server_id}", ...)'
        )
        return label, tools, "改用内置工具或已有素材", meta
    return cid, cid, "按工程已有素材降级", None


def skill_capability_summary(item: dict, capabilities: dict[str, bool] | None = None,
                             generation_options: dict | None = None,
                             mcp_capabilities: dict[str, dict] | None = None, checks: list[dict] | tuple = ()) -> str:
    """Compact one-line summary of external API capabilities declared by a skill."""
    declared = item.get("capabilities") or []
    if not declared:
        return ""
    options = generation_options or {}
    states = {check["id"]: check["status"] for check in checks if check.get("source_id") == item.get("id")}
    parts = []
    for entry in declared:
        cid = entry["id"]
        label, _, _, mcp_meta = _describe_capability(cid, mcp_capabilities)
        kind = "必需" if entry.get("required") else "可选"
        if cid in states:
            state = {"ready": "本次可用", "fallback": "本次采用替代方案", "blocked": "本次缺少必需能力"}[states[cid]]
        elif options.get(cid) is False:
            state = "本次已关闭"
        elif capabilities is not None:
            if capability_is_available(capabilities, cid):
                state = "已配置"
            elif mcp_meta and mcp_meta.get("enabled") and not mcp_meta.get("workspace_enabled"):
                state = "项目未共享 MCP"
            else:
                state = "未配置"
        else:
            state = "按配置启用"
        parts.append(f"{label}（{kind}·{state}）")
    return "〔融合 API：" + "、".join(parts) + "〕"


def skill_prompt_block(item: dict, capabilities: dict[str, bool] | None = None,
                       generation_options: dict | None = None,
                       mcp_capabilities: dict[str, dict] | None = None, checks: list[dict] | tuple = (), *,
                       deferred_mcp_tools: bool = False) -> str:
    """Render full skill instructions plus live API capability guidance without altering skill_section."""
    base = skill_section(item)
    declared = item.get("capabilities") or []
    if not declared:
        return base
    options = generation_options or {}
    by_id = {check["id"]: check for check in checks if check.get("source_id") == item.get("id")}
    lines = ["### 融合外部 API 能力与降级指引"]
    for entry in declared:
        cid = entry["id"]
        label, tools, default_fallback, mcp_meta = _describe_capability(cid, mcp_capabilities, deferred_mcp_tools=deferred_mcp_tools)
        fallback = (entry.get("fallback") or "").strip() or default_fallback
        requirement = "必需" if entry.get("required") else "可选"
        check = by_id.get(cid)
        if check and check["status"] != "ready":
            action = "报告必需能力缺口。" if entry.get("required") else f"请按降级方案执行：{fallback}。"
            lines.append(f"- {label}（{requirement}）：{check['message']} {action}")
        elif options.get(cid) is False:
            action = "报告必需能力缺口。" if entry.get("required") else f"请按降级方案执行：{fallback}。"
            lines.append(f"- {label}（{requirement}）：本次运行已被用户关闭。{action}")
        elif capabilities is None or capability_is_available(capabilities, cid):
            lines.append(f"- {label}（{requirement}·已配置）：按任务需要使用对应工具（{tools}）产出真实结果。调用失败时报告原因并按工具错误处理。")
        elif mcp_meta and mcp_meta.get("enabled") and not mcp_meta.get("workspace_enabled"):
            action = "需用户在项目工作空间设置开启共享 MCP，当前不得假装已调用" if entry.get("required") else f"请按降级方案执行：{fallback}"
            lines.append(f"- {label}（{requirement}·项目未共享 MCP）：该 MCP 已在「我的扩展」启用，但当前项目未开启共享 MCP；{action}。")
        else:
            action = "缺少必需 API，须明确报告缺口，不得假装已生成" if entry.get("required") else f"请按降级方案执行：{fallback}"
            lines.append(f"- {label}（{requirement}·未配置）：相关服务未配置或未启用（工具：{tools}）；{action}。")
    return base + "\n\n" + "\n".join(lines)


def request_skill_inputs(snapshot: dict, role: str, messages: list[dict]) -> list[dict]:
    """Identify complete frozen methods in this specific request, after compaction."""
    pinned, catalog = snapshot.get("skills", []), snapshot.get("skill_catalog", [])
    if not pinned and not catalog:
        return []
    system = [m["content"] for m in messages if m.get("role") == "system" and isinstance(m.get("content"), str)]
    result = [{"skill_id": item["id"], "version": item["version"], "via": "system"}
              for item in pinned if (not item["roles"] or role in item["roles"])
              and any(skill_section(item) in text for text in system)]
    if not catalog:
        return result
    by_id = {item["id"]: item for item in catalog if not item["roles"] or role in item["roles"]}
    calls, seen = {}, set()
    for message in messages:
        if message.get("role") == "assistant":
            # Provider call IDs can repeat in a later reply.
            calls.clear()
            for call in message.get("tool_calls") or []:
                function = call.get("function", {})
                if function.get("name") != "use_skill":
                    continue
                try:
                    args = json.loads(function.get("arguments", ""))
                except (TypeError, ValueError):
                    continue
                if isinstance(args, dict) and isinstance(args.get("skill_id"), str) and not args.get("reference"):
                    calls[call["id"]] = args["skill_id"]
            continue
        if message.get("role") != "tool":
            continue
        identity = calls.get(message.get("tool_call_id"))
        item = by_id.get(identity)
        text = message.get("content")
        if item and identity not in seen and isinstance(text, str) and skill_section(item) in text:
            result.append({"skill_id": identity, "version": item["version"], "via": "tool"})
            seen.add(identity)
    return result


def ranked_skills(items: list[dict], query: str, *, matches_only: bool = False) -> list[dict]:
    scores = rank(query, [f"{item['id']} {item['name']} {item['description']}" for item in items])
    names = rank(query, [item["name"] for item in items])
    return [items[index] for index in sorted(range(len(items)), key=lambda index: -(scores[index] + names[index]))
            if not matches_only or scores[index] > 0]


def select_catalog(items: list[dict], query: str, roles: list[str], limit: int) -> list[dict]:
    """Share the fixed run budget across disciplines before one discipline fills it."""
    if len(items) <= limit:
        return items
    preferred = [item for item in items if item.get("project_presets") or item.get("team_presets")]
    if len(preferred) >= limit:
        items = preferred
    ranked = ranked_skills(items, query)
    queues = [iter([item for item in ranked if not item['roles'] or role in item['roles']]) for role in roles]
    selected = {item["id"] for item in preferred} if len(preferred) < limit else set()
    while len(selected) < limit:
        added = False
        for queue in queues:
            candidate = next((item for item in queue if item['id'] not in selected), None)
            if candidate is not None:
                selected.add(candidate['id'])
                added = True
            if len(selected) >= limit:
                break
        if not added:
            break
    # Keep stable storage order. Each expert ranks its own view when starting work.
    return [item for item in items if item['id'] in selected]


def catalog_prompt(items: list[dict], query: str, *, capabilities: dict[str, bool] | None = None,
                   generation_options: dict | None = None, mcp_capabilities: dict[str, dict] | None = None) -> str:
    ranked = ranked_skills(items, query)
    lines = ["## 可按需加载的 Skill",
             "以下 Skill 已启用且适用于你，正文未展开。按当前任务的相关度排列；"
             "用 use_skill 加载需要的方法，无需逐项加载。"]
    for item in ranked[:DETAILED_SKILLS]:
        cap_note = skill_capability_summary(item, capabilities, generation_options, mcp_capabilities)
        lines.append(f"- {item['id']}：{item['name']} — {item['description']}" + (f" {cap_note}" if cap_note else ""))
    if len(ranked) > DETAILED_SKILLS:
        lines.append("### 其他可用 Skill（仅列名称，仍可用 use_skill 加载）")
        for item in ranked[DETAILED_SKILLS:]:
            cap_note = skill_capability_summary(item, capabilities, generation_options, mcp_capabilities)
            lines.append(f"- {item['id']}：{item['name']}" + (f" {cap_note}" if cap_note else ""))
    return "\n".join(lines)
