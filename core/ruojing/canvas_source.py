"""Read gameplay data from JSON and static JavaScript or TypeScript tables."""
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

from .engines.base import run_process
from .engines.web_bundle import bundled_node, esbuild_module


TABLES = {"characters": "entity", "enemies": "entity", "items": "entity", "levels": "level",
          "stages": "level", "scenes": "level", "params": "params", "balance": "params",
          "rules": "rule", "quests": "rule", "questSteps": "rule", "initialState": "params"}
ALIASES = {"heroes": "characters", "players": "characters", "npcs": "characters",
           "enemiesConfig": "enemies", "collectibles": "items", "locations": "scenes",
           "areas": "scenes", "workshops": "scenes", "mechanics": "rules",
           "missions": "quests", "defaultState": "initialState"}
TABLE_NAMES = {name.replace("_", "").lower(): canonical for name, canonical in
               ({name: name for name in TABLES} | ALIASES).items()}

PARAM_LABELS = {
    "hp": "生命值", "maxhp": "生命上限", "health": "生命值", "maxhealth": "生命上限",
    "stamina": "体力", "maxstamina": "体力上限", "lives": "生命数", "startlives": "初始生命数",
    "initiallives": "初始生命数", "speed": "移动速度", "movespeed": "移动速度", "playerspeed": "玩家移速",
    "jumpspeed": "跳跃速度", "jumpforce": "跳跃力度", "gravity": "重力", "maxmeteors": "流星数量上限",
    "damage": "伤害", "heal": "恢复量", "cooldown": "冷却时间", "range": "作用范围",
    "time": "时间", "timelimit": "时限", "duration": "持续时间", "spawninterval": "生成间隔",
    "difficulty": "难度", "score": "分数", "reward": "奖励", "coins": "金币", "ammo": "弹药",
}
INITIAL_STATS = {"hp", "health", "stamina", "lives", "ammo"}


def anchor_pattern(anchor: str) -> re.Pattern:
    """Use identifier boundaries so speed: 420 cannot match maxspeed: 4200."""
    head = r"(?<![\w$])" if re.match(r"[\w$]", anchor) else ""
    tail = r"(?![\w.])" if re.search(r"[\w$]$", anchor) else ""
    return re.compile(head + re.escape(anchor) + tail)


def anchor_location(text: str, anchor: str) -> tuple[int, int] | None:
    """Return the editor position of a unique anchor in newline-normalized source."""
    matches = anchor_pattern(anchor).finditer(text)
    match = next(matches, None)
    if match is None or next(matches, None) is not None:
        return None
    offset = match.start()
    start = text.rfind("\n", 0, offset) + 1
    return text.count("\n", 0, offset) + 1, len(text[start:offset].encode("utf-16-le")) // 2 + 1


def _table_name(name):
    return TABLE_NAMES.get(name.replace("_", "").lower())


def parameter_label(key):
    return PARAM_LABELS.get(key.replace("_", "").lower(), key.replace("_", " ").strip())


async def script_tables(sources, configured_node: str | None):
    """Use the parser shipped with the web compiler. The game scripts are input data."""
    files = []
    budget = 2_000_000
    for file, text in sources:
        if PurePosixPath(file).suffix.lower() in {".js", ".mjs", ".ts", ".tsx", ".jsx"} and len(text) <= budget:
            files.append((file, text))
            budget -= len(text)
    if not files:
        return {}
    for node in dict.fromkeys(filter(None, (bundled_node(), configured_node))):
        if compiler := esbuild_module(node):
            break
    else:
        return {}
    script = Path(__file__).with_name("engines") / "scripts" / "canvas_source.cjs"
    payload = {"files": files, "tables": TABLE_NAMES}
    try:
        status, output = await run_process([node, str(script), str(compiler)], timeout=10, input=json.dumps(payload).encode())
        return {} if status else json.loads(output)
    except (OSError, ValueError, TimeoutError):
        return {}


def _rows(table, contents):
    if TABLES[table] == "params":
        if isinstance(contents, dict):
            yield table, (), contents
    elif isinstance(contents, list):
        for index, row in enumerate(contents):
            if isinstance(row, dict) and (key := row.get("id") or row.get("name") or row.get("title")) is not None:
                yield str(key), (str(index),), row
            elif table == "questSteps" and isinstance(row, list) and len(row) >= 2 and all(isinstance(v, str) for v in row[:2]):
                yield row[0], (str(index),), {"name": row[0], "when": f"主线推进到「{row[0]}」", "objective": row[1]}
    elif isinstance(contents, dict):
        for key, row in contents.items():
            if isinstance(row, dict):
                yield str(key), (key,), row


def _fields(row, anchor_for, *, initial=False):
    stats = row["stats"] if isinstance(row.get("stats"), dict) else {}
    fields = {**row, **stats}
    items = []
    for key, value in fields.items():
        if key == "id" or (initial and key.lower() not in INITIAL_STATS):
            continue
        is_array = initial and isinstance(value, list) and value and all(
            type(v) in (int, float) and v == value[0] for v in value)
        if is_array:
            value = value[0]
        if not isinstance(value, (bool, int, float)) or (
                isinstance(value, int) and abs(value) > 2**53 - 1) or not math.isfinite(value):
            continue
        label = ("初始" if initial else "") + parameter_label(key)
        binding = None if is_array else anchor_for(("stats", key) if key in stats else (key,), value)
        items.append({"key": key, "label": label, "kind": "boolean" if isinstance(value, bool) else "number",
                      "value": value, "binding": binding})
    return items


def _json_tables(file, text):
    counts = Counter()

    def count_fields(pairs):
        counts.update((key, value) for key, value in pairs if isinstance(value, (bool, int, float)))
        return dict(pairs)

    def anchor_for(path, value):
        key = path[-1]
        literal = json.dumps(value)
        if counts[key, value] == 1 and (isinstance(value, bool) or "e" not in literal):
            match = re.search(re.escape(json.dumps(key, ensure_ascii=False)) + r"\s*:\s*" +
                              re.escape(literal) + r"(?=\s*[,}])", text)
            if match and len(match[0]) <= 200:
                return {"file": file, "anchor": match[0]}
        return None

    try:
        data = json.loads(text.lstrip("\ufeff"), object_pairs_hook=count_fields)
    except (ValueError, RecursionError):
        return
    stem = PurePosixPath(file).stem
    tables = data
    canonical = _table_name(stem)
    if canonical and not (isinstance(data, dict) and any(_table_name(k) == canonical for k in data)):
        tables = {stem: data}
    if isinstance(tables, dict):
        for name, contents in tables.items():
            if _table_name(name):
                yield name, contents, anchor_for


def _script_tables(file, declarations):
    for name, contents, raw_anchors in declarations:
        anchors = {tuple(path): anchor for path, anchor in raw_anchors}

        def anchor_for(path, value):
            if anchor := anchors.get(path):
                return {"file": file, "anchor": anchor}
            return None

        yield name, contents, anchor_for


def _row_data(table, row, anchor_for):
    if TABLES[table] == "rule":
        data = {"when": str(row.get("when") or row.get("trigger") or ""),
                "then": str(row.get("then") or row.get("result") or row.get("objective") or row.get("description") or "")}
        if type(row.get("enabled")) is bool:
            data["enabled"] = row["enabled"]
        return data
    data = {"items": _fields(row, anchor_for, initial=table == "initialState")}
    if TABLES[table] != "params":
        description = row.get("description") or row.get("note") or row.get("hint") or ""
        fields = [row.get("element"), row.get("skill"), description] if table == "characters" else [description]
        data["description"] = " · ".join(str(field) for field in fields if field)
    return data


def game_tables(sources, scripts=None):
    nodes, references = [], []
    entities = defaultdict(list)
    seen = set()
    for file, text in sources:
        is_json = PurePosixPath(file).suffix.lower() == ".json"
        tables = _json_tables(file, text) if is_json else _script_tables(file, (scripts or {}).get(file, []))
        for symbol, contents, anchor_for in tables:
            table = _table_name(symbol)
            kind = TABLES[table]
            for key, path, row in _rows(table, contents):
                default_name = "初始数值" if table == "initialState" else "全局数值" if kind == "params" else key
                name = str(row.get("name") or row.get("title") or default_name)
                data = _row_data(table, row, lambda field, value: anchor_for(path + field, value))
                if (kind == "params" and not data["items"]) or (kind == "rule" and not (data["when"] or data["then"])):
                    continue
                index = len(nodes)
                origin = "json" if is_json else "code"
                source_key = f"{origin}:{file}:{symbol}:{key}"
                if source_key in seen:
                    continue
                seen.add(source_key)
                nodes.append({"type": kind, "name": name, "data": data, "source_key": source_key})
                if kind == "entity":
                    for alias in {key, name}:
                        entities[table, alias].append(index)
                if kind == "level":
                    for field, ids in row.items():
                        group = _table_name(field)
                        if group in {"characters", "enemies", "items"} and isinstance(ids, list):
                            references.extend((index, group, str(ref)) for ref in ids if isinstance(ref, (str, int)))
                if len(nodes) >= 120:
                    break
            if len(nodes) >= 120:
                break
        if len(nodes) >= 120:
            break
    edges = [[indices[0], level] for level, group, key in references if len(indices := entities[group, key]) == 1]
    return nodes, edges
