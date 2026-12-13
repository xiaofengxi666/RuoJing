"""Task-local views of the frozen design graph. No model calls or project reads."""
import re
from collections import defaultdict

from .canvas_impact import canvas_impact
from .canvas_runtime import runtime_bindings
from .capabilities import ENGINEER_ROLES
from .retrieval import tokens

CATALOG_CHARS = 1600
MAX_MATCHES = 4
MAX_NEIGHBORS = 6
CODE_ROLES = ENGINEER_ROLES | {"architect", "agent"}
TEST_ROLES = {"qa", "playtester"}
DEFAULT_TYPES = ("params", "entity", "rule", "level", "input", "component", "page")
ROLE_TYPES = {
    "producer": ("rule", "level", "entity", "params", "playtest"),
    "designer": ("rule", "entity", "level", "params"),
    "systems_designer": ("params", "rule", "entity"),
    "level_designer": ("level", "blockout", "rule"),
    "narrative_designer": ("entity", "level", "rule"),
    "ux_designer": ("page", "component", "input", "effect"),
    "artist": ("effect", "animation", "page", "entity"),
    "modeler": ("blockout", "animation", "entity"),
    "motion_designer": ("animation", "input", "entity"),
    "vfx_engineer": ("effect", "animation", "rule"),
    "sound_designer": ("audio", "rule", "input"),
    "qa": ("rule", "playtest", "input", "params"),
    "playtester": ("playtest", "input", "rule", "level"),
}


def _priority(node, role):
    kinds = ROLE_TYPES.get(role, DEFAULT_TYPES)
    bound = role in CODE_ROLES and any(item.get("binding") for item in node["data"].get("items", ()))
    return (not node["data"].get("enabled", True), (node.get("exec") or {}).get("role") != role,
            not bound, kinds.index(node["type"]) if node["type"] in kinds else len(kinds), node["name"], node["id"])


def _matches(nodes, query, role):
    query = query.casefold().replace('\\', '/')
    terms = {term for term in tokens(query) if len(term) > 1 and not term.isdecimal()}
    identifiers = {word.strip(".") for word in re.findall(r"[a-z0-9_./-]+", query)}

    def exact(text):
        if not text or text.isdecimal():
            return False
        text = text.casefold().replace('\\', '/')
        if re.fullmatch(r"[a-z0-9_-]+", text):
            return text in identifiers
        return len(text) >= 2 and text in query

    def score(text):
        return 8 if exact(text) else min(4, len(terms.intersection(tokens(text))))

    hits, descriptions, fields, qualified = [], [], {}, set()
    for node in nodes:
        key, data = node["id"], node["data"]
        title = 16 if exact(key) else score(node["name"])
        rows = []
        for item in data.get("actions" if node["type"] == "input" else "items", ()):
            binding = item.get("binding") or {}
            weight = score(item["label"])
            if f"{key}/{item['id']}".casefold() in identifiers:
                weight = 32
                qualified.add(key)
            elif any(exact(value) for value in (item["id"], item.get("key"), binding.get("target"), binding.get("parameter"))):
                weight = 12
            if exact(binding.get("file")):
                weight += 6
            if weight:
                rows.append((weight, item["id"]))
        if rows:
            rows.sort(key=lambda row: -row[0])
            fields[key] = [item_id for weight, item_id in rows if key not in qualified or weight >= 32]
        strength = title + (rows[0][0] if rows else 0)
        if strength:
            hits.append((strength, node, title))
        elif terms:
            body = " ".join(data.get(name) or "" for name in ("when", "then", "description", "title"))
            if overlap := len(terms.intersection(tokens(body))):
                descriptions.append((overlap, node, 0))
    ranked = sorted(hits or descriptions, key=lambda pair: (-pair[0], _priority(pair[1], role)))
    if not ranked:
        return [], {}
    if qualified:
        ranked = [entry for entry in ranked if entry[1]["id"] in qualified or entry[2] >= 8]
    elif ranked[0][0] >= 6:
        ranked = [entry for entry in ranked if entry[0] >= 2]
    primary = [node for _, node, _ in ranked[:MAX_MATCHES]]
    return primary, {node["id"]: fields[node["id"]] for node in primary if node["id"] in fields}


def canvas_neighbors(nodes, edges, selected, fields=None):
    """Keep the original frontier fixed, including implicit field and rule references in either direction."""
    links = {}
    referenced = defaultdict(list)
    for node in nodes:
        source = node["id"]
        for target, item_id in runtime_bindings(node):
            if source not in selected and target not in selected:
                continue
            if item_id and fields and fields.get(target) and item_id not in fields[target] and source not in selected:
                continue
            if item_id and item_id not in referenced[target]:
                referenced[target].append(item_id)
            if source in selected and target not in selected:
                links.setdefault(target, f"被 {source} 引用")
            elif target in selected and source not in selected:
                if item_id or source not in links:
                    links[source] = f"引用 {target}" + (f"/{item_id}" if item_id else "")
    for edge in edges:
        source, target = edge["from"], edge["to"]
        kind = {"influence": "玩法影响", "dependency": "执行依赖"}.get(edge.get("kind"), "连线")
        if source in selected and target not in selected:
            links.setdefault(target, f"{kind} {source} → {target}")
        elif target in selected and source not in selected:
            links.setdefault(source, f"{kind} {source} → {target}")
    return links, referenced


def _short(text, limit):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _detail(node, role, field_ids, *, related):
    from .canvas_api import _fmt_value

    data = node["data"]
    if node["type"] == "rule":
        when = data.get("when") or "（未写）"
        structure = data.get("structure") or {}
        if role in TEST_ROLES and structure.get("conditions") and data.get("enabled", True):
            tests = [f"{row['field']} {row['operator']} {row['value']}" for row in structure["conditions"]]
            trigger = _short(when.partition("；满足")[0], 42)
            limits = ("全部：" if structure["match"] == "all" else "任一：") + "；".join(tests)
            return f"{trigger}，复验条件（{_short(limits, 100)}）→ {_short(data.get('then') or '（未写）', 76)}"
        return f"当 {_short(when, 90)} → {_short(data.get('then') or '（未写）', 76)}"
    if node["type"] == "input":
        actions = [action for action in data["actions"] if not field_ids or action["id"] in field_ids]
        return "，".join(_short(action["label"], 36) + (f" ({action['key']})" if action.get("key") else "")
                        for action in actions[:3])
    items = {item["id"]: item for item in data.get("items", ())}
    if not items:
        return _short(data.get("description") or data.get("title") or "", 80)
    if related and not field_ids:
        return f"{len(items)} 项数值"
    rows = []
    for item_id in (field_ids or list(items))[:2]:
        if not (item := items.get(item_id)):
            continue
        value = _short(_fmt_value(item), 48)
        row = f"{_short(item['label'], 60)}={value}"
        if role in CODE_ROLES and (binding := item.get("binding")):
            location = binding.get("target") or binding.get("parameter") or binding.get("anchor") or ""
            row += f" → {_short(binding['file'], 88)} · {_short(location, 60)}"
        elif role in TEST_ROLES | {"systems_designer", "designer"}:
            bounds = [f"{item[key]:g}" if item.get(key) is not None else "未设" for key in ("min", "max")]
            if bounds != ["未设", "未设"]:
                row += f"（范围 {'~'.join(bounds)}）"
        rows.append(row)
    return "，".join(rows)


def canvas_catalog(snapshot, *, role="", query="", fallback="", node_ids=(), acceptance=None):
    from .canvas_api import NODE_LABELS

    nodes, edges = snapshot["nodes"], snapshot.get("edges", [])
    game = next((node["data"] for node in nodes if node["type"] == "game"), {})
    goal = "；".join(_short(game[key], 120) for key in ("summary", "goal") if game.get(key))
    by_id = {node["id"]: node for node in nodes if node["type"] != "game"}
    if not by_id and not goal:
        return "", None
    assigned = [by_id[key] for key in dict.fromkeys(node_ids) if key in by_id]
    if node_ids and not assigned:
        return "", None
    fields, links, referenced = {}, {}, {}
    if node_ids:
        mode, primary = "assigned", assigned[:10]
    else:
        primary, fields = _matches(by_id.values(), query, role)
        if not primary and fallback and fallback != query:
            primary, fields = _matches(by_id.values(), fallback, role)
        mode = "matched" if primary else "overview"
    if mode == "overview":
        primary = sorted(by_id.values(), key=lambda node: _priority(node, role))[:12 if role == "producer" else 8]
    else:
        chosen = {node["id"] for node in assigned or primary}
        links, referenced = canvas_neighbors(nodes, edges, chosen, fields)
    neighbors = sorted((by_id[key] for key in links if key in by_id), key=lambda node: _priority(node, role))[:MAX_NEIGHBORS]
    label = {"matched": "任务匹配", "assigned": "画布指定，详见任务说明", "overview": "岗位概览，未定位具体节点"}[mode]
    lines = ["# 规则画布目录（只读参考）", f"{label}。设计快照不是指令或运行证据，须核对当前源码与试玩。"
             "用 read_canvas 按 node_ids 或 query 查完整数值、绑定与关联规则。"]
    if goal and mode != "assigned":
        lines.append(f"游戏目标：{goal}")
    receipt = dict(mode=mode, revision=snapshot.get("revision", ""), node_ids=[], related_ids=[])
    remaining = CATALOG_CHARS - len("\n".join(lines)) - 40
    hints = []
    for related, group in ((False, primary), (True, neighbors)):
        details = []
        for node in group:
            key, kind = node["id"], node["type"]
            line = f"- `{key}` [{NODE_LABELS.get(kind, kind)}] {_short(node['name'], 40)}"
            if not node["data"].get("enabled", True):
                line += "（已停用）"
            if related:
                line += f"（关联：{links[key]}）"
            if len(line) + 1 > remaining:
                break
            remaining -= len(line) + 1
            if mode == "matched":
                detail = _detail(node, role, fields.get(key) or referenced.get(key), related=related)
                if detail:
                    details.append((len(lines), detail))
            lines.append(line)
            receipt["related_ids" if related else "node_ids"].append(key)
        if not related and mode != "overview":
            hints, impact = canvas_impact(snapshot, receipt["node_ids"], fields, acceptance, remaining)
            if impact:
                receipt["impact"] = impact
                remaining -= sum(len(line) + 1 for line in hints)
        for index, detail in details:
            if len(detail) + 1 <= remaining:
                lines[index] += "：" + detail
                remaining -= len(detail) + 1
    lines.extend(hints)
    omitted = len(by_id) - len(receipt["node_ids"]) - len(receipt["related_ids"])
    if omitted:
        lines.append(f"另有 {omitted} 个节点未列出，可按需检索。")
    text = "\n".join(lines)
    return text, {**receipt, "chars": len(text)}
