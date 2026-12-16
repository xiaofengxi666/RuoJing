"""只读取主动交回的首见记录，按组和航线计数，不写回工程。"""
import argparse
import json
import re
from collections import Counter
from pathlib import Path

VERSION = "cloud-first-look-2"
KEYS = {"version", "source", "session", "prior", "demo", "arm", "route", "answers", "completed"}
OPTIONS = {
    "action": ("send", "skip", "unknown"),
    "risk": ("certain", "some", "guess", "unknown"),
    "deliver": (0, 1, 2, "unknown"),
    "refuel": (0, 1, 2, "unknown"),
    "rule": ("X", "Y", "neither", "unknown"),
}
CELLS = {(arm, route): ("neither" if arm == "base" else "X" if route == "A" else "Y")
         for arm in ("base", "signal") for route in ("A", "B")}


def validate(record):
    if (not isinstance(record, dict) or set(record) != KEYS or record["version"] != VERSION
            or record["source"] != "local_self_report"
            or not isinstance(record["session"], str)
            or not re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", record["session"])
            or type(record["completed"]) is not bool or type(record["demo"]) is not bool
            or record["prior"] not in ("first", "practice") or record["demo"] and record["prior"] != "practice"
            or record["arm"] not in ("base", "signal") or record["route"] not in ("A", "B")):
        raise ValueError("记录格式或版本不符")
    answers = record["answers"]
    if (not isinstance(answers, dict) or set(answers) != set(list(OPTIONS)[:len(answers)])
            or record["completed"] != (len(answers) == len(OPTIONS))
            or any(type(v) not in (int, str) or v not in OPTIONS[k] for k, v in answers.items())):
        raise ValueError("答题顺序、选项或完成状态不符")


def group(records, correct):
    def distribution(key):
        values = Counter(item["answers"].get(key, "missing") for item in records)
        return {value: values[value] for value in (*OPTIONS[key], "missing")}

    fuel = Counter()
    for item in records:
        ans = item["answers"]
        if "refuel" not in ans:
            fuel["missing"] += 1
        elif "unknown" in (ans["deliver"], ans["refuel"]):
            fuel["unknown"] += 1
        elif (ans["deliver"], ans["refuel"]) == (0, 2):
            fuel["both_correct"] += 1
        else:
            fuel["incorrect"] += 1
    rule = distribution("rule")
    return dict(records=len(records), completed=sum(item["completed"] for item in records),
                incomplete=sum(not item["completed"] for item in records),
                rule=dict(correct=rule[correct], incorrect=sum(rule[k] for k in ("X", "Y", "neither") if k != correct),
                          unknown=rule["unknown"], missing=rule["missing"]),
                fuel={k: fuel[k] for k in ("both_correct", "incorrect", "unknown", "missing")},
                action=distribution("action"), confidence=distribution("risk"))


def summarize(records):
    unique = {}
    duplicates = 0
    for record in records:
        validate(record)
        identity = record["session"]
        if identity in unique:
            if unique[identity] != record:
                raise ValueError("同一随机编号有冲突的记录，无法判定应使用哪一份")
            duplicates += 1
        else:
            unique[identity] = record
    first = [r for r in unique.values() if r["prior"] == "first" and not r["demo"]]
    return dict(version=VERSION, duplicate_files=duplicates, practice_excluded=len(unique) - len(first),
                first_self_reports=len(first),
                cells={"_".join(cell): group([r for r in first if (r["arm"], r["route"]) == cell], answer)
                       for cell, answer in CELLS.items()})


def unique_keys(items):
    if len(dict(items)) != len(items):
        raise ValueError("文件含有重复字段")
    return dict(items)


def read_records(directory):
    files = sorted(directory.glob("cloud-*.json"))
    if not files:
        raise ValueError("请指定存放 cloud-*.json 的文件夹")
    for path in files:
        try:
            if path.stat().st_size > 8192:
                raise ValueError("单份记录超出大小限制")
            row = json.loads(path.read_bytes(), object_pairs_hook=unique_keys)
            validate(row)
        except (OSError, ValueError, RecursionError) as exc:
            raise ValueError(f"{path.name} 无法汇总。{exc}") from exc
        yield row


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    try:
        stats = summarize(read_records(parser.parse_args().folder))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(stats, ensure_ascii=False, indent=2))
