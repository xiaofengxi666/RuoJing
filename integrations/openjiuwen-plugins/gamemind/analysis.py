"""Local rules are explicit assumptions, separate from observed or replayed evidence."""
import math


def _simulate(inputs):
    def outcome(p):
        if "hp" in p:
            damage = max(0, p["power"] - p["armor"])
            hits = (p["hp"] + damage - 1) // damage if damage else None
            return {"damage": damage, "hits": hits, "defeatable": bool(damage),
                    "time_ms": p["delay_ms"] + (hits - 1) * p["interval_ms"] if hits else None}
        if "gravity" in p:
            flight = 2 * p["lift"] / p["gravity"]
            return {"max_height": p["lift"] * flight / 4, "airtime_seconds": flight,
                    "same_level_range": p["vx"] * flight}
        needed = p["cost"] * p["uses"]
        return {"needed": needed, "remaining": p["stock"] - needed, "sufficient": p["stock"] >= needed,
                "max_uses": p["stock"] // p["cost"] if p["cost"] else None}

    original, changed = inputs["baseline"], inputs["variant"]
    if original.keys() != changed.keys():
        raise ValueError("两组必须使用同一种规则和同一组字段")
    before, after = outcome(original), outcome(changed)
    return {"evidence": "formula_only", "before": before, "after": after,
            "changed_parameters": sorted(k for k in changed if original[k] != changed[k]),
            "changed_results": sorted(k for k in after if before[k] != after[k])}


def _trace(inputs):
    previous = inputs["initial"]
    transitions = []
    for i, step in enumerate(inputs["steps"], 1):
        now = step["state"]
        common = sorted(now.keys() & previous.keys())
        changes = {}
        for key in common:
            left, right = previous[key], now[key]
            numeric = all(type(v) in (int, float) for v in (left, right))
            if left == right and (numeric or type(left) is type(right)):
                continue
            change = {"before": left, "after": right}
            if numeric and math.isfinite(right - left):
                change["delta"] = right - left
            changes[key] = change
        transitions.append({"step": i, "action": step["action"], "changes": changes,
                            "missing": sorted(previous.keys() - now.keys()),
                            "new": sorted(now.keys() - previous.keys()), "compared": len(common)})
        previous = now
    return {"evidence": "supplied_observations", "transitions": transitions}


OFFLINE = {"mind_simulate": _simulate, "mind_trace": _trace}


def _project_result(name, data, params):
    if name == "mind_world":
        focus = params.get("node_id")
        nodes, links = data["nodes"], data["links"]
        if focus:
            if not any(n["id"] == focus for n in nodes):
                raise ValueError("当前版本没有这个节点，请先查看节点列表。")
            links = [edge for edge in links if focus in (edge["source"], edge["target"])]
            ids = {focus} | {edge[key] for edge in links for key in ("source", "target")}
            nodes = [node for node in nodes if node["id"] in ids]
        start = params.get("offset", 0)
        page = nodes[start:start+30]
        edges = links[start:start+30]
        shown = {node["id"] for node in page} | {edge["source"] for edge in edges}
        return {**{k: data[k] for k in ("revision", "canvas_revision", "warnings", "decision", "rule_differences")},
                "nodes": page, "links": edges,
                "action_stats": {k: v for k, v in data["action_stats"].items() if k in shown},
                "routes": [{k: r[k] for k in ("id", "name", "source", "device", "seed")} for r in data["routes"]],
                "node_count": len(nodes), "link_count": len(links),
                "next_offset": start + 30 if max(len(nodes), len(links)) > start + 30 else None}
    if name == "mind_source":
        # Inline base64 frames can be large. The preview connector can fetch approved screenshots.
        return {k: v for k, v in data.items() if k not in ("before_frame", "after_frame", "idle_frame")}
    return data
