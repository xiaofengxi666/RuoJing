"""Bounded design-time impact and recheck hints, never acceptance evidence."""
import re
from collections import Counter, defaultdict, deque

from .canvas_rules import condition_error, value_error
from .canvas_runtime import rule_actions, runtime_bindings

MAX_DEPTH = 3
MAX_LINKS = 6
MAX_CHECKS = 3
IMPACT_CHARS = 500


def _ref(ref):
    if not ref:
        return None
    return ref["node_id"] + ("/" + ref["item_id"] if ref.get("item_id") else "")


def design_flows(nodes, fields):
    inputs = {ref for ref in fields if nodes[ref.partition('/')[0]]["type"] == "input"}
    values = fields.keys() - inputs
    for key, node in nodes.items():
        kind, data = node["type"], node["data"]
        if kind == "rule" and (structure := data.get("structure")):
            event = structure["event"]
            for condition in structure["conditions"]:
                source = _ref(condition.get("field_ref"))
                if source in values and not condition_error(fields[source], condition):
                    yield source, key, "条件"
            if event.get("input_ref"):
                if event["kind"] == "input" and (source := _ref(event["input_ref"])) in inputs:
                    yield source, key, "输入"
            elif (source := _ref(event.get("subject_ref"))) in nodes and nodes[source]["type"] in {"entity", "level"}:
                yield source, key, "事件对象"
            for branch, prefix in (("actions", ""), ("else_actions", "否则")):
                for action in structure.get(branch, ()):
                    operation = action["kind"]
                    target = _ref(action.get("target_ref"))
                    if operation == "chain":
                        target = action.get("rule_id")
                        if target in nodes and nodes[target]["data"].get("structure"):
                            yield key, target, prefix + "规则链"
                    elif operation in {"set", "add"} and target in values:
                        item = fields[target]
                        if item.get("runtime") is False or (operation == "add" and item["kind"] != "number"):
                            continue
                        if value_error(item, action["value"]):
                            continue
                        yield key, target, prefix + ("设置" if operation == "set" else "增减")
                    elif operation in {"spawn", "destroy"} and target in nodes and nodes[target]["type"] == "entity":
                        yield key, target, prefix + ("生成" if operation == "spawn" else "移除")
        elif kind == "animation":
            for transition in data["transitions"]:
                if "input_ref" in transition:
                    if (source := _ref(transition["input_ref"])) in inputs:
                        yield source, key, "动画切换"
                elif (source := _ref(transition["condition"]["field_ref"])) in values:
                    yield source, key, "动画切换"
        elif kind in {"component", "page"}:
            for owner, field in runtime_bindings(node):
                if field:
                    source = f"{owner}/{field}"
                    if source in values:
                        yield source, key, "界面绑定"
                elif owner in nodes and nodes[owner]["data"].get("structure"):
                    yield key, owner, "界面回调"


def _downstream(nodes, edges, fields, roots):
    outgoing = defaultdict(list)
    pairs = set()
    for source, target, reason in design_flows(nodes, fields):
        owner = source.partition('/')[0]
        outgoing[owner].append((source, target, reason))
        pairs.add((owner, target.partition('/')[0]))
    for edge in edges:
        source, target = edge["from"], edge["to"]
        if edge.get("kind") == "influence" and source in nodes and target in nodes and (source, target) not in pairs:
            outgoing[source].append((source, target, "玩法连线"))

    queue = deque((root, 0) for root in roots)
    seen, reported, links = set(roots), set(), []
    while queue:
        current, depth = queue.popleft()
        owner = current.partition('/')[0]
        for source, target, reason in outgoing[owner]:
            if current != owner and current != source and reason != "玩法连线":
                continue
            if depth and reason == "界面回调":
                continue
            target_node = target.partition('/')[0]
            visited = target in seen or target_node in seen
            if target in reported or (visited and (depth or target_node == owner)):
                continue
            if depth == MAX_DEPTH or len(links) == MAX_LINKS:
                return links, True
            reported.add(target)
            if not visited:
                seen.add(target)
                queue.append((target, depth + 1))
            links.append({"source": source, "target": target, "reason": reason})
    return links, False


def _criterion(target, node, fields, names, criteria):
    aliases = [target] if len(target) >= 2 else []
    name = node["name"]
    if names[name] == 1 and len(name) >= 2 and name != "节点":
        if target in fields:
            label = fields[target]["label"]
            aliases.extend([name + label, f"{name} / {label}"])
        else:
            aliases.append(name)
    for criterion in criteria:
        text = f"{criterion['description']}\n{criterion['procedure']}"
        for alias in aliases:
            if alias in text and re.search(r"(?<![A-Za-z0-9_/-])" + re.escape(alias) + r"(?![A-Za-z0-9_/-])", text):
                return criterion["id"]
    return None


def _check(nodes, target, link):
    node = nodes[target.partition('/')[0]]
    source = link.get("source")
    kind, data = node["type"], node["data"]
    if kind == "rule":
        structure = data.get("structure") or {}
        if conditions := structure.get("conditions"):
            condition = next((row for row in conditions if source and _ref(row.get("field_ref")) == source), conditions[0])
            field = " ".join(condition["field"].split())
            value = " ".join(condition["value"].split())
            test = f"{field} {condition['operator']} {value}" if len(field) + len(value) <= 54 else "规则条件"
            operator = condition["operator"]
            cases = "相等和不等" if operator in {"==", "!="} else "临界值及两侧"
            equal = "成立" if operator in {"==", "<=", ">="} else "不成立"
            branches = "两支动作" if structure.get("else_actions") else "触发与未触发"
            setup = ""
            if len(conditions) > 1:
                setup = "其余条件均成立，" if structure["match"] == "all" else "其余条件均不成立，"
            return f"{test}：{setup}测{cases}（等值时该条件{equal}），核对{branches}"
        return "触发一次，核对动作结果和执行次数"
    if kind in {"component", "page"}:
        return "改变绑定值，核对显示同步" if link.get("reason") == "界面绑定" else "核对界面显示及交互反馈"
    if kind == "animation":
        return "核对切换条件满足和未满足时的动画状态"
    if kind == "input":
        return "按下、松开再按，核对触发次数"
    if kind == "playtest":
        return "重放关联场景，核对原有断言"
    if "/" in target:
        if source in nodes and (structure := nodes[source]["data"].get("structure")):
            writes = [action for action in rule_actions(structure)
                      if action["kind"] in {"add", "set"} and _ref(action.get("target_ref")) == target]
            if len(writes) == 1 and 0 < len(writes[0]["value"]) <= 24:
                action = writes[0]
                delay = f"等待 {action['delay_ms']} ms 后" if action.get("delay_ms") else ""
                expected = "变化量" if action["kind"] == "add" else "结果"
                value = action["value"]
                return f"{delay}核对该步{expected}为 {value if value.isprintable() else repr(value)}"
        return "核对动作前后的数值变化" if source else "核对配置与实际生效值"
    return None


def _checks(nodes, fields, roots, links, criteria):
    names = Counter(node["name"] for node in nodes.values())
    candidates = []
    affected = {link["target"]: link for link in links}
    for target in dict.fromkeys([*affected, *roots]):
        link = affected.get(target, {})
        node = nodes[target.partition('/')[0]]
        criterion = _criterion(target, node, fields, names, criteria)
        check = _check(nodes, target, link)
        if not check and not criterion:
            continue
        row = {"target": target, "check": check or "按原验收步骤核对预期结果"}
        if criterion:
            row["criterion_id"] = criterion
        candidates.append(row)
    candidates.sort(key=lambda row: ("criterion_id" not in row, nodes[row["target"].partition('/')[0]]["type"] != "rule"))
    picked = {}
    for row in candidates:
        picked.setdefault(("criterion_id" in row, row.get("criterion_id", row["target"])), row)
    return list(picked.values())


def _step(link, nodes, fields, node_ids):
    source, target, reason = link["source"], link["target"], link["reason"]
    if source.partition('/')[0] not in node_ids:
        label = fields[target]["label"] if target in fields else nodes[target]["name"]
        if label != "节点" and label != target:
            reason += " · " + " ".join(label.split())[:24]
    return f"{source} → {target}（{reason}）"


def canvas_impact(snapshot, node_ids, selected_fields, acceptance, budget):
    nodes = {node["id"]: node for node in snapshot["nodes"] if node["data"].get("enabled", True)}
    fields = {f"{key}/{item['id']}": item for key, node in nodes.items()
              for item in node["data"].get("actions" if node["type"] == "input" else "items", ())}
    roots = [f"{key}/{field}" if field else key for key in node_ids if key in nodes
             for field in selected_fields.get(key) or [None]]
    if not roots:
        return [], None
    links, truncated = _downstream(nodes, snapshot.get("edges", ()), fields, roots)
    candidates = _checks(nodes, fields, roots, links, (acceptance or {}).get("criteria", ()))
    while links or candidates:
        checks = candidates[:MAX_CHECKS]
        lines = []
        if links:
            lines.append("可能影响：" + "；".join(_step(link, nodes, fields, node_ids) for link in links))
        if checks:
            lines.append("建议复验（未执行，不替代验收）：" + "；".join(
                row["target"] + (f" [{row['criterion_id']}]" if "criterion_id" in row else "") + "：" + row["check"]
                for row in checks))
        partial = truncated or len(candidates) > MAX_CHECKS
        if partial:
            lines.append("仅列部分影响或建议，可按节点查阅。")
        if sum(len(line) + 1 for line in lines) <= min(budget, IMPACT_CHARS):
            return lines, {"links": links, "checks": checks, "truncated": partial}
        truncated = True
        if len(checks) > 1 or not links:
            candidates = checks[:-1]
        else:
            removed = links.pop()["target"]
            candidates = [row for row in candidates if row["target"] != removed]
    return [], None
