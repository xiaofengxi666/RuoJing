"""Bounded, model-facing discovery within an already authorized MCP connection."""
from collections import Counter

from ..mcp_apps import connection_id
from ..runtime.permissions import fingerprint
from ..runtime.tools import ToolFailure
from .discovery import search_tool_catalog


PAGE_SIZE = 12
MAX_MATCHES = 4


def _binding(ctx, server):
    allow = ctx.state.get("mcp_allowlist")
    if allow is not None and server["id"] not in allow:
        return None
    scope = sorted(allow[server["id"]]) if allow is not None else None
    return fingerprint([connection_id(server), server.get("trusted") is True, ctx.role, scope])


def prune_promotions(ctx, servers):
    loaded = ctx.state.get("mcp_promotions", {})
    if loaded:
        ctx.state["mcp_promotions"] = {
            server["id"]: entry for server in servers
            if (entry := loaded.get(server["id"])) and _binding(ctx, server) == entry["binding"]
        }


def _page(key, items, offset, hint):
    end = offset + PAGE_SIZE
    result = {key: items[offset:end], "total": len(items), "hint": hint}
    if end < len(items):
        result["next_offset"] = end
    return result


def list_servers(ctx, servers, args):
    allow = ctx.state.get("mcp_allowlist")
    items = [{"id": server["id"], "name": server["name"], "description": str(server.get("description") or "")[:120]}
             for server in servers if allow is None or server["id"] in allow]
    return _page("servers", items, args.offset, "用 mcp_list_tools(server_id=服务ID, query=工具名或用途) 载入参数。")


def _visible(ctx, server, tools, catalog):
    scope = (ctx.state.get("mcp_allowlist") or {}).get(server["id"])
    hidden = set(catalog["app_only"])
    counts = Counter(catalog["names"])
    return {name: item for item in tools[:100]
            if isinstance(item, dict) and isinstance(name := item.get("name"), str) and 0 < len(name) <= 200
            and counts[name] == 1 and name not in hidden and (not scope or name in scope)}


def select_tools(ctx, server, result, catalog, args):
    visible = _visible(ctx, server, result["tools"], catalog)
    binding = _binding(ctx, server)
    if binding is None:
        raise ToolFailure("该 MCP 服务未获当前画布节点授权。", error_code="PERMISSION_DENIED")
    digest = fingerprint(visible)
    loaded = ctx.state.setdefault("mcp_promotions", {})
    previous = loaded.get(args.server_id, {})
    if (previous.get("binding"), previous.get("catalog")) != (binding, digest):
        loaded.pop(args.server_id, None)
        previous = {}
    descriptions = {name: str(item.get("description") or item.get("title") or "") for name, item in visible.items()}
    matches = search_tool_catalog(descriptions, args.query, limit=len(visible))
    info = {"server_id": args.server_id, "truncated": bool(result.get("truncated"))}
    if args.query.strip() and 0 < len(matches) <= MAX_MATCHES:
        names = sorted(set(previous.get("names", ())).union(matches))
        loaded[args.server_id] = {"binding": binding, "catalog": digest, "names": names}
        definitions = [{key: item[key] for key in ("name", "description", "inputSchema", "annotations") if key in item}
                       for item in (visible[name] for name in matches)]
        return {**info, "tools": definitions, "hint": "已载入，下一轮用 mcp_call_tool 调用。"}
    items = [{"name": name, "description": descriptions[name][:120]} for name in matches]
    hint = ("仅目录，未载入。用相同 server_id 和更具体的 query（如工具全名）载入参数。" if matches else
            "未匹配工具。请更换 query，或留空浏览目录。")
    return {**info, **_page("tools", items, args.offset, hint)}


def presented(ctx, server, name):
    server_id = server["id"]
    loaded = ctx.state.get("mcp_promotions", {})
    current = loaded.get(server_id)
    if not current or current["binding"] != _binding(ctx, server):
        loaded.pop(server_id, None)
        return False
    request = ctx.presented_mcp if ctx.presented_mcp is not None else loaded
    shown = request.get(server_id, {})
    return (shown.get("binding") == current["binding"] and shown.get("catalog") == current["catalog"]
            and name in shown.get("names", ()) and name in current["names"])


def verify_catalog(ctx, server, tools, catalog):
    loaded = ctx.state.get("mcp_promotions", {})
    current = loaded.get(server["id"], {})
    if (current.get("binding") != _binding(ctx, server)
            or current.get("catalog") != fingerprint(_visible(ctx, server, tools, catalog))):
        loaded.pop(server["id"], None)
        raise ToolFailure("MCP 目录已变化，该调用未执行。请重新用 mcp_list_tools 指定 query 载入工具参数。",
                          error_code="INVALID_ARGUMENTS")
