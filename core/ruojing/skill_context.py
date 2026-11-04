"""Deterministic skill selection and compact, task-specific catalog presentation."""
from .retrieval import rank

DETAILED_SKILLS = 8


def ranked_skills(items: list[dict], query: str) -> list[dict]:
    scores = rank(query, [f"{item['id']} {item['name']} {item['description']}" for item in items])
    return [items[index] for index in sorted(range(len(items)), key=lambda index: -scores[index])]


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
