"""Read explicitly named gameplay tables when a game stores its design in JSON."""
import json
import math
import re
from collections import Counter, defaultdict
from pathlib import PurePosixPath


TABLES = {"characters": "entity", "enemies": "entity", "items": "entity", "levels": "level",
          "stages": "level", "params": "params", "balance": "params"}


def _rows(table, contents):
    if TABLES[table] == "params":
        if isinstance(contents, dict):
            yield table, contents
    elif isinstance(contents, list):
        for row in contents:
            if isinstance(row, dict) and (key := row.get("id", row.get("name"))) is not None:
                yield str(key), row
    elif isinstance(contents, dict):
        for key, row in contents.items():
            if isinstance(row, dict):
                yield str(key), row


def _fields(row, file, text, counts):
    fields = {**row, **(row["stats"] if isinstance(row.get("stats"), dict) else {})}
    items = []
    for key, value in fields.items():
        if key == "id" or not isinstance(value, (bool, int, float)):
            continue
        if (isinstance(value, int) and abs(value) > 2**53 - 1) or not math.isfinite(value):
            continue
        literal = json.dumps(value)
        binding = None
        if counts[key, value] == 1 and (isinstance(value, bool) or "e" not in literal):
            # Only bind a unique JSON member whose complete literal can be rewritten by the canvas.
            match = re.search(re.escape(json.dumps(key, ensure_ascii=False)) + r"\s*:\s*" +
                              re.escape(literal) + r"(?=\s*[,}])", text)
            if match and len(match[0]) <= 200:
                binding = {"file": file, "anchor": match[0]}
        items.append({"key": key, "label": key, "kind": "boolean" if isinstance(value, bool) else "number",
                      "value": value, "binding": binding})
    return items


def game_tables(sources):
    nodes, references = [], []
    entities = defaultdict(list)
    for file, text in sources:
        path = PurePosixPath(file)
        if path.suffix.lower() != ".json":
            continue
        counts = Counter()

        def count_fields(pairs):
            counts.update((key, value) for key, value in pairs if isinstance(value, (bool, int, float)))
            return dict(pairs)

        try:
            data = json.loads(text.lstrip("\ufeff"), object_pairs_hook=count_fields)
        except (ValueError, RecursionError):
            continue
        tables = data
        if path.stem in TABLES and not (isinstance(data, dict) and path.stem in data):
            tables = {path.stem: data}
        if not isinstance(tables, dict):
            continue
        for table, contents in tables.items():
            if table not in TABLES:
                continue
            for key, row in _rows(table, contents):
                name = str(row.get("name") or ("全局数值" if TABLES[table] == "params" else key))
                fields = _fields(row, file, text, counts)
                if TABLES[table] == "params" and not fields:
                    continue
                index = len(nodes)
                fields_data = {"items": fields}
                if TABLES[table] != "params":
                    fields_data["description"] = str(row.get("description") or "")
                nodes.append({"type": TABLES[table], "name": name, "data": fields_data,
                              "source_key": f"json:{file}:{table}:{key}"})
                if TABLES[table] == "entity":
                    for alias in {key, name}:
                        entities[table, alias].append(index)
                if TABLES[table] == "level":
                    for group in ("characters", "enemies", "items"):
                        ids = row.get(group, [])
                        if isinstance(ids, list):
                            references.extend((index, group, str(ref)) for ref in ids if isinstance(ref, (str, int)))
                if len(nodes) >= 120:
                    break
            if len(nodes) >= 120:
                break
        if len(nodes) >= 120:
            break
    edges = [[indices[0], level] for level, group, key in references if len(indices := entities[group, key]) == 1]
    return nodes, edges
