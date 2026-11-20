"""Deterministic skill selection and compact, task-specific catalog presentation."""
import json

from .retrieval import rank

DETAILED_SKILLS = 8


def skill_section(item: dict) -> str:
    return f"## Skill：{item['name']}（{item['id']} v{item['version']}）\n{item['instructions']}"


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
    return [items[index] for index in sorted(range(len(items)), key=lambda index: -scores[index])
            if not matches_only or scores[index] > 0]


def select_catalog(items: list[dict], query: str, roles: list[str], limit: int) -> list[dict]:
    """Share the fixed run budget across disciplines before one discipline fills it."""
    if len(items) <= limit:
        return items
    ranked = ranked_skills(items, query)
    queues = [iter([item for item in ranked if not item['roles'] or role in item['roles']]) for role in roles]
    selected = set()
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


def catalog_prompt(items: list[dict], query: str) -> str:
    ranked = ranked_skills(items, query)
    lines = ["## 可按需加载的 Skill",
             "以下 Skill 已启用且适用于你，正文未展开。按当前任务的相关度排列；"
             "用 use_skill 加载需要的方法，无需逐项加载。"]
    lines.extend(f"- {item['id']}：{item['name']} — {item['description']}" for item in ranked[:DETAILED_SKILLS])
    if len(ranked) > DETAILED_SKILLS:
        lines.append("### 其他可用 Skill（仅列名称，仍可用 use_skill 加载）")
        lines.extend(f"- {item['id']}：{item['name']}" for item in ranked[DETAILED_SKILLS:])
    return "\n".join(lines)
