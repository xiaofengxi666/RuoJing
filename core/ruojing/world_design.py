"""Check simple canvas input rules against observed counters, never infer a key binding."""
import math
import operator
from collections import defaultdict

from pydantic import BaseModel

from .canvas_rules import condition_error, value_error
from .canvas_runtime import rule_actions
from .playtesting import _state_value
from .world_evidence import world_input


class WorldRuleDifference(BaseModel):
    rule: str
    field: str
    route: str
    step: int
    before: int | float | bool
    expected: int | float | bool
    actual: int | float | bool


_COMPARE = {"==": operator.eq, "!=": operator.ne, ">": operator.gt, ">=": operator.ge,
            "<": operator.lt, "<=": operator.le}


def _path(ref):
    if ref and ref.get("item_id"):
        return f'canvasState.{ref["node_id"]}.{ref["item_id"]}'


def _literal(item, text):
    if item["kind"] == "number":
        return float(text)
    return text.strip() == "true" if item["kind"] == "boolean" else text


def _typed(item, value):
    if item["kind"] == "number":
        return type(value) in (int, float) and abs(value) < 2**53
    return isinstance(value, bool if item["kind"] == "boolean" else str)


def _activation(before, after):
    """A single rising edge is stronger evidence than a coincident key press."""
    left, right = (_state_value(obs, "canvasInputs") for obs in (before, after))
    if not isinstance(left, dict) or not isinstance(right, dict) or left.keys() != right.keys():
        return None
    active = None
    for owner, counts in left.items():
        current = right[owner]
        if not isinstance(counts, dict) or not isinstance(current, dict) or counts.keys() != current.keys():
            return None
        for item, count in counts.items():
            value = current[item]
            if type(count) is not int or type(value) is not int or count < 0:
                return None
            if count != value:
                if active or value != count + 1:
                    return None
                active = owner, item
    return active


def _difference(structure, fields, writers, before, after):
    tests = []
    for condition in structure["conditions"]:
        path = _path(condition.get("field_ref"))
        item = fields.get(path)
        if not item or condition_error(item, condition):
            return
        value = _state_value(before, path)
        if not _typed(item, value):
            return
        tests.append(_COMPARE[condition["operator"]](value, _literal(item, condition["value"])))
    matched = not tests or (any(tests) if structure["match"] == "any" else all(tests))
    actions = structure["actions"] if matched else structure.get("else_actions", [])
    if len(actions) != 1:
        return
    action = actions[0]
    path = _path(action.get("target_ref"))
    item = fields.get(path)
    if (not item or item["kind"] == "text" or item.get("runtime") is False or len(writers[path]) != 1
            or action.get("delay_ms") or action["kind"] not in {"add", "set"}
            or action["kind"] == "add" and item["kind"] != "number" or value_error(item, action["value"])):
        return
    start, end = _state_value(before, path), _state_value(after, path)
    if not _typed(item, start) or not _typed(item, end):
        return
    expected = _literal(item, action["value"])
    if action["kind"] == "add":
        expected += start
    if _typed(item, expected) and not math.isclose(expected, end, rel_tol=0, abs_tol=1e-9):
        return dict(field=path, before=start, expected=expected, actual=end)


def rule_differences(snapshot, reports):
    nodes = [n for n in snapshot["nodes"] if n["data"].get("enabled", True)]
    controls = {(n["id"], a["id"]) for n in nodes if n["type"] == "input" for a in n["data"]["actions"]}
    if not controls:
        return []
    fields = {f'canvasState.{n["id"]}.{item["id"]}': item for n in nodes if n["type"] in {"entity", "level", "params"}
              for item in n["data"].get("items", [])}
    triggers, writers = defaultdict(list), defaultdict(set)
    for node in nodes:
        if node["type"] != "rule" or not (rule := node["data"].get("structure")):
            continue
        event = rule["event"]
        if event["kind"] == "input" and (ref := event.get("input_ref")):
            triggers[ref["node_id"], ref["item_id"]].append((node["id"], rule))
        for action in rule_actions(rule):
            if action["kind"] in {"add", "set"}:
                writers[_path(action.get("target_ref"))].add(node["id"])

    eligible = {key: rules[0] for key, rules in triggers.items() if key in controls and len(rules) == 1}
    differences = []
    for _, report in reports:
        previous = report["initial"]
        for index, row in enumerate(report["steps"], 1):
            if not eligible:
                return differences
            before, after = previous, row["observation"]
            previous = after
            if (row.get("reloaded") or not world_input(row["action"])
                    or any(obs.get("stateError") or obs.get("nonfinite") for obs in (before, after))):
                continue
            control = _activation(before, after)
            if control not in eligible:
                continue
            key, rule = eligible[control]
            if change := _difference(rule, fields, writers, before, after):
                differences.append(WorldRuleDifference(rule=key, route=report["id"], step=index, **change))
                del eligible[control]
                if len(differences) == 4:
                    return differences
    return differences
