"""Executable canvas design shared by web production, design packages and input replays."""
import hashlib
import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Id = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,48}$")]


class RuntimeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class FieldRef(RuntimeModel):
    node_id: Id
    item_id: Id


class InputAction(RuntimeModel):
    id: Id
    label: str = Field(min_length=1, max_length=60)
    key: str = Field(default="", pattern=r"^(?:Key[A-Z]|Digit[0-9]|Arrow(?:Left|Right|Up|Down)|Space|Enter|Escape|ShiftLeft)?$")
    mouse: Literal["left", "right"] | None = None
    gamepad: int | None = Field(default=None, ge=0, le=31, strict=True)
    touch: bool = False


class InputData(RuntimeModel):
    actions: list[InputAction] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def unique_actions(self):
        if len({a.id for a in self.actions}) != len(self.actions):
            raise ValueError("输入动作 ID 重复")
        return self


class AnimationState(RuntimeModel):
    id: Id
    name: str = Field(min_length=1, max_length=60)
    clip: str = Field(default="", max_length=200)
    motion_asset_id: Id | None = None
    motion_clip_index: int = Field(default=0, ge=0, strict=True)
    first_frame: int = Field(default=0, ge=0, le=255)
    frames: int = Field(default=1, ge=1, le=256)
    fps: int = Field(default=12, ge=1, le=60)


class InputTransition(RuntimeModel):
    from_state: Id
    to_state: Id
    input_ref: FieldRef


class FieldCondition(RuntimeModel):
    field_ref: FieldRef
    operator: Literal["==", "!=", ">", ">=", "<", "<="] = "=="
    value: str = Field(max_length=200)


class FieldTransition(RuntimeModel):
    from_state: Id
    to_state: Id
    condition: FieldCondition


class AnimationData(RuntimeModel):
    columns: int = Field(default=1, ge=1, le=256)
    states: list[AnimationState] = Field(default_factory=list, max_length=32)
    transitions: list[InputTransition | FieldTransition] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def valid_transitions(self):
        ids = {s.id for s in self.states}
        if len(ids) != len(self.states):
            raise ValueError("动画状态 ID 重复")
        seen = set()
        for t in self.transitions:
            trigger = (t.from_state, t.input_ref.model_dump_json() if isinstance(t, InputTransition) else t.condition.model_dump_json())
            if t.from_state not in ids or t.to_state not in ids or trigger in seen:
                raise ValueError("动画转换需要有效的起止状态，每个状态的切换条件必须唯一")
            seen.add(trigger)
        return self


def rule_actions(structure):
    return [*structure["actions"], *structure.get("else_actions", [])]


def is_binding(value, key):
    return isinstance(value, dict) and value.keys() == {key}


def param_sets(node):
    data = node["data"]
    if node["type"] == "component":
        yield data["params"]
    elif node["type"] == "page":
        for slot in data["slots"]:
            yield slot["params"]


def runtime_bindings(node):
    data = node["data"]
    if node["type"] == "rule" and (s := data.get("structure")):
        for ref in [s["event"].get("input_ref"), s["event"].get("subject_ref"),
                    *(c.get("field_ref") for c in s["conditions"]), *(a.get("target_ref") for a in rule_actions(s))]:
            if ref:
                yield ref["node_id"], ref.get("item_id")
        yield from ((a["rule_id"], None) for a in rule_actions(s) if a.get("rule_id"))
    if node["type"] == "animation":
        for t in data["transitions"]:
            ref = t["input_ref"] if "input_ref" in t else t["condition"]["field_ref"]
            yield ref["node_id"], ref["item_id"]
    for params in param_sets(node):
        for value in params.values():
            if is_binding(value, "$ref"):
                ref = FieldRef.model_validate(value["$ref"])
                yield ref.node_id, ref.item_id
            elif is_binding(value, "$rule"):
                yield value["$rule"], None


def runtime_refs(node):
    return (node_id for node_id, _ in runtime_bindings(node))


def game_nodes(doc, game_id):
    by_id = {n["id"]: n for n in doc["nodes"]}
    incoming = {}
    for edge in doc["edges"]:
        if edge.get("kind") != "dependency":
            incoming.setdefault(edge["to"], []).append(edge["from"])
    # Match the story, character and map relationships used by canvasGameInputs.
    maps = {n["id"] for n in doc["nodes"] if n["type"] == "level" and n["data"].get("tilemap")}
    for node in doc["nodes"]:
        nid, data = node["id"], node["data"]
        location = data.get("location") or {}
        if quest := location.get("quest_id"):
            incoming.setdefault(nid, []).append(quest)
        if location and not data.get("tilemap"):
            owner = location.get("map_id")
            for map_id in maps if not owner else maps.intersection([owner]):
                incoming.setdefault(map_id, []).append(nid)
            if owner in maps:
                incoming.setdefault(nid, []).append(owner)
        related = (data.get("quest") or {}).get("next", []) if node["type"] == "rule" else [
            r["target"] for r in (data.get("character") or {}).get("relations", [])]
        for target in related:
            other = by_id.get(target)
            if other and (other["type"] == node["type"] or (node["type"] == "entity" and other["type"] == "level"
                    and other["data"].get("location") and not other["data"].get("tilemap"))):
                incoming.setdefault(nid, []).append(target)
                incoming.setdefault(target, []).append(nid)
    seen, pending = set(), [game_id]
    while pending:
        key = pending.pop()
        if key in seen or key not in by_id:
            continue
        node = by_id[key]
        if node["type"] == "playtest" or (node["type"] == "game" and key != game_id):
            continue
        seen.add(key)
        pending.extend(incoming.get(key, ()))
        pending.extend(runtime_refs(node))
    return [n for n in doc["nodes"] if n["id"] in seen]


def uses_runtime(nodes):
    for node in nodes:
        data = node["data"]
        if node["type"] in ("input", "animation") or data.get("save_on"):
            return True
        if any(i.get("runtime") is not None or i.get("persist") for i in data.get("items", [])):
            return True
        s = data.get("structure")
        if s and (s["event"].get("input_ref") or s.get("else_actions") or
                  any(a.get("delay_ms") or a["kind"] == "chain" for a in rule_actions(s))):
            return True
        if any(is_binding(v, "$ref") or is_binding(v, "$rule") for p in param_sets(node) for v in p.values()):
            return True
    return False


def compile_design(nodes, edges, game_id, project_id):
    from .canvas_rules import condition_error, reference_errors, resolve_reference

    by_id = {n["id"]: n for n in nodes}
    game = by_id.get(game_id)
    if not game or game["type"] != "game":
        raise ValueError("请选择已保存的游戏节点")
    fields, controls, machines, rules = [], [], [], {}
    bindings = {}

    def input_exists(ref):
        owner = by_id.get(ref["node_id"])
        return owner and owner["type"] == "input" and any(a["id"] == ref["item_id"] for a in owner["data"]["actions"])

    for node in nodes:
        nid, data = node["id"], node["data"]
        if node["type"] == "input":
            for a in data["actions"]:
                if not (a["key"] or a["touch"] or a["mouse"] or a["gamepad"] is not None):
                    raise ValueError(f"输入「{a['label']}」需要至少一种设备映射")
                for device in ("key", "gamepad", "mouse"):
                    key = a[device]
                    if key is None or key == "":
                        continue
                    if (device, key) in bindings:
                        raise ValueError(f"输入映射 {device} {key} 同时用于「{bindings[device, key]}」和「{a['label']}」")
                    bindings[device, key] = a["label"]
                controls.append({**a, "node_id": nid})
        elif node["type"] == "animation":
            sources = [by_id.get(e["from"]) for e in edges if e["to"] == nid and e.get("kind") != "dependency"]
            if len(sources) != 1 or not sources[0] or sources[0]["type"] not in {"image", "model3d"}:
                raise ValueError(f"动画「{node['name']}」需要连接一个模型或精灵图")
            source = sources[0]
            if not data["states"] or not source["data"].get("asset_id"):
                raise ValueError(f"动画「{node['name']}」需要初始状态和可用素材")
            if source["type"] == "image" and any(s["first_frame"] + s["frames"] > data["columns"] or
                                                  s.get("motion_asset_id") for s in data["states"]):
                raise ValueError("精灵动作必须落在横向图集的帧范围内")
            for t in data["transitions"]:
                if "input_ref" in t:
                    if not input_exists(t["input_ref"]):
                        raise ValueError("动画转换引用的输入动作不存在")
                else:
                    c = t["condition"]
                    resolved = resolve_reference(nodes, c["field_ref"])
                    if not resolved or not resolved[1]:
                        raise ValueError("动画转换引用的属性已删除")
                    if error := condition_error(resolved[1], c):
                        raise ValueError("动画转换：" + error)
            machines.append({**data, "id": nid, "source_type": source["type"], "asset_id": source["data"]["asset_id"]})
        elif node["type"] == "rule" and data.get("enabled", True) and (s := data.get("structure")):
            errors = reference_errors(data, nodes)
            if errors:
                raise ValueError(f"规则「{node['name']}」：{errors[0]}")
            rules[nid] = s
        for item in data.get("items", []):
            fields.append({k: item[k] for k in ("id", "key", "label", "kind", "value", "runtime", "persist") if k in item} | {"node_id": nid})
        for params in param_sets(node):
            for value in params.values():
                if not isinstance(value, dict):
                    continue
                if is_binding(value, "$ref") and not resolve_reference(nodes, FieldRef.model_validate(value["$ref"]).model_dump()):
                    raise ValueError(f"「{node['name']}」绑定的属性已删除")
                if is_binding(value, "$rule"):
                    target = by_id.get(value["$rule"])
                    if not target or target["type"] != "rule" or not target["data"].get("structure"):
                        raise ValueError(f"「{node['name']}」回调需要引用结构化规则")

    validate_chains(rules)
    return {"version": 1, "scope": f"{project_id}/{game_id}", "save_on": game["data"].get("save_on", "manual"),
            "fields": fields, "controls": controls, "animations": machines, "rules": rules,
            "components": {n["id"]: n["data"] for n in nodes if n["type"] == "component"},
            "pages": {n["id"]: {k: n["data"][k] for k in ("slug", "title", "screen", "background", "slots")}
                      for n in nodes if n["type"] == "page"}}


def validate_chains(rules, roots=None):
    """Reject recursive calls, including delayed cycles. Drafts elsewhere stay editable."""
    visited = set()
    def visit(nid, active):
        if nid in active:
            raise ValueError(f"规则链包含循环：{nid}")
        if nid not in visited and nid in rules:
            for a in rule_actions(rules[nid]):
                if a["kind"] == "chain":
                    visit(a.get("rule_id"), active | {nid})
            visited.add(nid)
    for nid in roots if roots is not None else rules:
        visit(nid, set())


def runtime_path(scope):
    return f"ruojing-runtime/{hashlib.sha256(scope.encode()).hexdigest()[:16]}/runtime.mjs"


def runtime_file(design):
    source = "\n".join(Path(__file__).with_name(name).read_text("utf-8") for name in ("canvas_bindings.mjs", "canvas_runtime.mjs"))
    data = json.dumps(design, ensure_ascii=True, separators=(",", ":"))
    # JSON.parse also preserves identifiers such as __proto__ as ordinary own keys.
    content = f"export const design = JSON.parse({json.dumps(data)});\n{source}".encode()
    return runtime_path(design["scope"]), signature(content) + b"\n" + content


def signature(content):
    return b"// Generated by RuoJing canvas: " + hashlib.sha256(content).hexdigest().encode()


def input_scenarios(nodes, game_id):
    """Use the same action IDs and physical controls as the game, in the existing PlayScenario format."""
    inputs = [(n["id"], a) for n in nodes if n["type"] == "input" for a in n["data"]["actions"]]
    items = []
    for device in ("desktop", "mobile"):
        steps = []
        for nid, a in inputs:
            mapped = []
            if device == "mobile" and a["touch"]:
                mapped.append({"action": "touch", "selector": f'[data-rj-action="{nid}/{a["id"]}"]'})
            if device == "desktop" and a["key"]:
                mapped.append({"action": "key", "key": a["key"]})
            if device == "desktop" and a["mouse"]:
                mapped.append({"action": "click", "button": a["mouse"], "selector": "[data-rj-input-surface]"})
            for step in mapped:
                steps.append({**step, "label": a["label"], "expect": {"area": "controls", "source": "state",
                              "path": f'canvasInputs.{nid}.{a["id"]}', "operator": "changed"}})
        for start in range(0, len(steps), 40):
            title = "桌面" if device == "desktop" else "手机"
            scenario = {"name": f"画布输入 · {title} {start // 40 + 1}", "device": device, "steps": steps[start:start + 40]}
            digest = hashlib.sha256(json.dumps(scenario, sort_keys=True).encode()).hexdigest()
            gid = hashlib.sha256(game_id.encode()).hexdigest()[:12]
            items.append({"id": f"controls_{gid}_{device}_{start}", "revision": int(digest[:12], 16), "scenario": scenario})
    return items
