"""Read-only canvas graph snapshot and on-demand query tool for experts."""
import json

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..canvas_context import canvas_catalog, canvas_neighbors
from ..canvas_rules import references, resolve_reference
from ..events import now
from ..runtime.tools import ToolContext, ToolFailure, registry
from ..storage import content_revision

EXCLUDED_TYPES = frozenset({"note", "text", "image", "video", "model3d"})
MAX_QUERY_MATCHES = 12
MAX_OUTPUT_CHARS = 8000


def freeze_canvas_snapshot(storage, pid: str) -> dict | None:
    """Freeze a compact, read-only business graph from canvas.json for a run."""
    from ..canvas_api import _canvas_path, _lock

    path = _canvas_path(storage, pid)
    with _lock:
        try:
            raw = path.read_bytes()
        except OSError:
            return None
    return parse_canvas_snapshot(raw)


def parse_canvas_snapshot(raw: bytes) -> dict | None:
    from ..canvas_api import CanvasDoc, dump

    try:
        doc = dump(CanvasDoc.model_validate(json.loads(raw)))
    except (ValueError, ValidationError):
        return None
    nodes = []
    for node in doc.get("nodes", []):
        if node["type"] in EXCLUDED_TYPES:
            continue
        compact = {"id": node["id"], "type": node["type"], "name": node["name"], "data": node.get("data") or {}}
        if node.get("source_key"):
            compact["source_key"] = node["source_key"]
        if node.get("exec"):
            compact["exec"] = node["exec"]
        nodes.append(compact)
    if not nodes:
        return None
    kept_ids = {node["id"] for node in nodes}
    edges = [
        {"id": edge["id"], "from": edge.get("from", edge.get("source")), "to": edge.get("to", edge.get("target")),
         "kind": edge.get("kind", "legacy")}
        for edge in doc.get("edges", [])
        if edge.get("from", edge.get("source")) in kept_ids and edge.get("to", edge.get("target")) in kept_ids
    ]
    return {"revision": content_revision(raw), "nodes": nodes, "edges": edges}


def _catalog_line(node: dict, labels: dict[str, str]) -> str:
    label = labels.get(node["type"], node["type"])
    data = node.get("data") or {}
    suffix = ""
    if node["type"] == "rule":
        when = " ".join(str(data.get("when") or "").split())[:50]
        then = " ".join(str(data.get("then") or "").split())[:50]
        status = "（已停用）" if not data.get("enabled", True) else ""
        suffix = f"{status}：当 {when or '（未写）'} → {then or '（未写）'}"
    else:
        items = data.get("items") or []
        if items:
            bound = sum(1 for item in items if item.get("binding"))
            bind_note = f"，{bound} 处源码绑定" if bound else ""
            suffix = f"（{len(items)} 项数值{bind_note}）"
        elif desc := " ".join(str(data.get("description") or "").split())[:60]:
            suffix = f"：{desc}"
    return f"- `{node['id']}` [{label}] {node['name']}{suffix}"


def canvas_catalog_prompt(snapshot: dict | None, *, role="", query="", fallback="", node_ids=(), ctx=None) -> str:
    if not snapshot or not snapshot.get("nodes"):
        return ""
    if ctx is not None and (ctx.state.get("peer_review_target") or
                            ctx.tool_ceiling is not None and "read_canvas" not in ctx.tool_ceiling):
        return ""
    text, receipt = canvas_catalog(snapshot, role=role, query=query, fallback=fallback, node_ids=node_ids,
                                   acceptance=ctx.state.get("acceptance") if ctx is not None else None)
    if ctx is not None and receipt:
        ctx.state["canvas_catalog"] = text, {**receipt, "task_id": ctx.task_id}
    return text


def _format_binding(binding: dict) -> str:
    location = binding.get("target") or binding.get("parameter") or json.dumps(binding.get("anchor", ""), ensure_ascii=False)
    return f"{binding['file']} · {location}"


def _item_text(node_id: str, item: dict) -> str:
    binding = item.get("binding") or {}
    parts = [f"{node_id}/{item['id']}", item.get("key"), item.get("label"), item.get("hint"),
             binding.get("file"), binding.get("anchor"), binding.get("target"), binding.get("parameter")]
    return "\n".join(part for part in parts if part).casefold()


def _format_node_detail(node: dict, all_nodes: list[dict], edges: list[dict], rules_by_target: dict, *, query="") -> str:
    from ..canvas_api import NODE_LABELS, _fmt_value, _node_brief, _related_rule_notes

    by_id = {n["id"]: n for n in all_nodes}
    label = NODE_LABELS.get(node["type"], node["type"])
    lines = [f"## [{label}] {node['name']} (`{node['id']}`)"]
    items = (node.get("data") or {}).get("items") or []
    summary = {**node, "data": {**node["data"], "items": []}} if items else node
    if brief := _node_brief(summary):
        lines.append(brief)
    if items:
        if query:
            words = set(query.casefold().split())
            def relevance(item):
                body = _item_text(node["id"], item)
                return (item["id"].casefold() in words, sum(word in body for word in words))
            items = sorted(items, key=relevance, reverse=True)
        lines.append("数值与源码绑定：")
        for item in items:
            key_part = f" / key={item['key']}" if item.get("key") else ""
            bind_part = f" → {_format_binding(item['binding'])}" if item.get("binding") else ""
            lines.append(f"- `{node['id']}/{item['id']}` {item.get('label') or item['id']}{key_part} "
                         f"({item.get('kind', 'number')}) = {_fmt_value(item)}{bind_part}")
    if node["type"] == "rule" and (structure := (node.get("data") or {}).get("structure")):
        refs = list({json.dumps(r, sort_keys=True): r for r in references(structure)}.values())
        if refs:
            lines.append("规则引用解析：")
            for ref in refs:
                resolved = resolve_reference(all_nodes, ref)
                if not resolved:
                    lines.append(f"- 缺失引用 `{ref['node_id']}/{ref.get('item_id') or ''}`")
                    continue
                target_node, item = resolved
                if item:
                    bind_part = f" → {_format_binding(item['binding'])}" if item.get("binding") else ""
                    lines.append(f"- `{ref['node_id']}/{item['id']}` {target_node['name']} / {item['label']} "
                                 f"({item['kind']}) = {_fmt_value(item)}{bind_part}")
                else:
                    lines.append(f"- `{ref['node_id']}` {target_node['name']}")
    related_edges = [e for e in edges if e["from"] == node["id"] or e["to"] == node["id"]]
    if related_edges:
        lines.append("连线关系：")
        for edge in related_edges:
            src = by_id.get(edge["from"], {}).get("name", edge["from"])
            dst = by_id.get(edge["to"], {}).get("name", edge["to"])
            lines.append(f"- `{edge['from']}`({src}) → `{edge['to']}`({dst}) [{edge.get('kind', 'legacy')}]")
    if related_rules := _related_rule_notes([node], {node["id"]}, rules_by_target):
        lines.append("引用本节点的规则：")
        lines.extend(related_rules.values())
    return "\n".join(lines)


def _search_score(node: dict, query: str, labels: dict[str, str]) -> int:
    q = query.casefold()
    tokens = [tok for tok in q.split() if tok]
    if not tokens:
        return 0
    name = str(node.get("name") or "").casefold()
    nid = str(node.get("id") or "").casefold()
    data = node.get("data") or {}
    haystack_parts = [
        nid, name, str(node.get("type") or "").casefold(), labels.get(node["type"], "").casefold(),
        str(data.get("summary") or "").casefold(), str(data.get("goal") or "").casefold(),
        str(data.get("description") or "").casefold(), str(data.get("when") or "").casefold(),
        str(data.get("then") or "").casefold(),
    ]
    for item in data.get("actions" if node["type"] == "input" else "items", ()):
        haystack_parts.append(_item_text(nid, item))
    haystack = "\n".join(p for p in haystack_parts if p)
    if q == nid or q == name:
        return 100
    if q in name or q in nid:
        return 60
    if q in haystack:
        return 30
    matched = sum(1 for tok in tokens if tok in haystack)
    return matched * 10 if matched == len(tokens) else 0


def _node_output(selected, snapshot, rules_by_target, *, header="", footer="", query=""):
    parts = [header] if header else []
    shown = []
    remaining = MAX_OUTPUT_CHARS - len(header) - len(footer) - 8
    for node in selected:
        section = _format_node_detail(node, snapshot["nodes"], snapshot.get("edges", []), rules_by_target, query=query)
        if len(section) > remaining - 48:
            if not shown:
                parts.append(section[:remaining - 56] + "…（该节点过长，内容不完整，可按数值项名检索）")
                shown.append(node["id"])
            break
        parts.append(section)
        shown.append(node["id"])
        remaining -= len(section) + 2
    if len(shown) < len(selected):
        parts.append(f"（省略 {len(selected) - len(shown)} 个节点，请缩小范围查阅）")
    if footer:
        parts.append(footer)
    return "\n\n".join(parts), shown


def _record_canvas_read(ctx: ToolContext, snapshot: dict, *, mode: str, node_ids: list[str], query: str, text: str):
    reads = ctx.state.setdefault("canvas_reads", [])
    revision = snapshot.get("revision", "")
    normalized_ids = list(dict.fromkeys(node_ids))
    if any(r.get("session_id") == ctx.session_id and r.get("revision") == revision
           and r.get("mode") == mode and r.get("node_ids") == normalized_ids and r.get("query") == query
           for r in reads):
        return
    record = {
        "revision": revision,
        "mode": mode,
        "node_ids": normalized_ids,
        "query": query,
        "role": ctx.role,
        "task_id": ctx.task_id,
        "session_id": ctx.session_id,
        "chars": len(text),
        "ts": now(),
    }
    reads.append(record)
    ctx.emit("canvas.read", record)


class ReadCanvasArgs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    node_ids: list[str] = Field(default_factory=list, max_length=12,
                                description="要查看详情的画布节点 id 列表（来自系统提示的「规则画布目录」）；留空则按 query 检索或返回概览")
    query: str = Field("", max_length=200,
                       description="按节点名、数值项名/key、规则内容或绑定源码路径检索画布节点")
    include_neighbors: bool = Field(False, description="按 node_ids 查询时，是否一并展开 1 跳相邻节点及关联规则的详情")


@registry.register("read_canvas",
                   "查询本项目规则画布的节点详情、数值表、源码绑定位置（file / anchor）与关联规则。只读，不修改画布或工程文件。",
                   ReadCanvasArgs, parallel_safe=True)
async def read_canvas(ctx: ToolContext, args: ReadCanvasArgs):
    from ..canvas_api import NODE_LABELS, _rules_by_target

    snapshot = ctx.state.get("canvas_graph")
    if not snapshot or not snapshot.get("nodes"):
        raise ToolFailure("本项目当前运行没有可查阅的规则画布快照。")
    nodes = snapshot["nodes"]
    edges = snapshot.get("edges") or []
    rules_by_target = _rules_by_target(nodes)
    by_id = {n["id"]: n for n in nodes}

    if args.node_ids:
        missing = [nid for nid in args.node_ids if nid not in by_id]
        selected = [by_id[nid] for nid in dict.fromkeys(args.node_ids) if nid in by_id]
        if not selected:
            sample = "、".join(n["id"] for n in nodes[:12])
            raise ToolFailure(f"画布中未找到节点：{'、'.join(missing)}。可用节点示例：{sample}")
        ordered = list(selected)
        if args.include_neighbors:
            links, _ = canvas_neighbors(nodes, edges, {node["id"] for node in selected})
            ordered.extend(by_id[key] for key in links if key in by_id)
        footer = "未找到的节点 id：" + "、".join(missing)[:600] if missing else ""
        text, shown = _node_output(ordered, snapshot, rules_by_target, footer=footer)
        mode = "nodes+neighbors" if args.include_neighbors else "nodes"
        _record_canvas_read(ctx, snapshot, mode=mode, node_ids=shown, query="", text=text)
        return text

    if args.query:
        scored = [(score, node) for node in nodes if (score := _search_score(node, args.query, NODE_LABELS)) > 0]
        if not scored:
            text = f"画布中未找到与「{args.query}」相关的节点。可留空参数查看全部节点概览。"
            _record_canvas_read(ctx, snapshot, mode="query", node_ids=[], query=args.query, text=text)
            return text
        scored.sort(key=lambda pair: (-pair[0], pair[1]["name"]))
        hits = [node for _, node in scored[:MAX_QUERY_MATCHES]]
        header = f"找到 {len(scored)} 个相关画布节点" + (f"（最多展示前 {len(hits)} 个）" if len(scored) > len(hits) else "") + "："
        text, shown = _node_output(hits, snapshot, rules_by_target, header=header, query=args.query)
        _record_canvas_read(ctx, snapshot, mode="query", node_ids=shown, query=args.query, text=text)
        return text

    lines = [f"规则画布概览（共 {len(nodes)} 个节点，{len(edges)} 条连线）："]
    for node in nodes:
        lines.append(_catalog_line(node, NODE_LABELS))
    if edges:
        lines.append("\n连线关系：")
        for edge in edges[:60]:
            lines.append(f"- `{edge['from']}` → `{edge['to']}` [{edge.get('kind', 'legacy')}]")
        if len(edges) > 60:
            lines.append(f"（其余 {len(edges) - 60} 条连线已省略，请按 node_ids 查询）")
    text = "\n".join(lines)
    if len(text) > MAX_OUTPUT_CHARS:
        notice = "\n…（已截断，请按 node_ids 或 query 查询具体节点）"
        text = text[:MAX_OUTPUT_CHARS - len(notice)] + notice
    _record_canvas_read(ctx, snapshot, mode="overview", node_ids=[], query="", text=text)
    return text
