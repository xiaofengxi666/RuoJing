"""Summarize one local pilot CSV without exporting participant rows."""
import argparse
import csv
import json
from pathlib import Path
import re

GROUPS = {
    "experience": ("metric_pass", "player_accepts"),
    "twin": ("player_success", "default_success", "calibrated_success"),
    "lessons": ("lesson_unaided", "transfer_unaided"),
}
HEADER = ["participant", "revision", "consent", *(key for keys in GROUPS.values() for key in keys)]


def summarize(stream):
    reader = csv.DictReader(stream, strict=True)
    if reader.fieldnames != HEADER:
        raise ValueError("请使用真人试玩记录模板的原始表头")
    participants = set()
    revision = None
    results = {name: [] for name in GROUPS}
    for row in reader:
        def invalid(reason):
            raise ValueError(f"第 {reader.line_num} 行{reason}")

        if None in row or None in row.values():
            invalid("列数不正确")
        if row["consent"] != "yes":
            invalid("缺少明确同意，请移除该行")
        code = row["participant"]
        if not re.fullmatch(r"P[0-9]{3,6}", code) or code in participants:
            invalid("需要未重复的匿名编号")
        participants.add(code)
        if not re.fullmatch(r"[a-f0-9]{8,64}", row["revision"]):
            invalid("缺少有效的工程版本")
        if revision and row["revision"] != revision:
            invalid("与其他行版本不同，请分表统计")
        revision = row["revision"]
        recorded = False
        for name, fields in GROUPS.items():
            values = [row[key] for key in fields]
            if not any(values):
                continue
            if any(value not in {"0", "1"} for value in values):
                invalid(f"的 {name} 组需要全部填 0 或 1，未测请整组留空")
            recorded = True
            results[name].append(tuple(map(int, values)))
        if not recorded:
            invalid("缺少有效观测")
    if not participants:
        raise ValueError("空表，没有可汇总的试玩记录")

    experience, twin, lessons = (results[k] for k in ("experience", "twin", "lessons"))
    return {
        "participants": len(participants),
        "experience": {
            "n": len(experience),
            "metric_passed": sum(passed for passed, _ in experience),
            "passed_but_rejected": experience.count((1, 0)),
            "failed_but_accepted": experience.count((0, 1)),
        },
        "twin": {
            "n": len(twin),
            "default_matches": sum(base == human for human, base, _ in twin),
            "calibrated_matches": sum(cal == human for human, _, cal in twin),
            "gained": sum(base != human == cal for human, base, cal in twin),
            "lost": sum(base == human != cal for human, base, cal in twin),
        },
        "lessons": {
            "n": len(lessons),
            "lesson_unaided": sum(first for first, _ in lessons),
            "transfer_unaided": sum(second for _, second in lessons),
            "both_unaided": lessons.count((1, 1)),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv_file", type=Path)
    args = parser.parse_args()
    try:
        with args.csv_file.open(encoding="utf-8-sig", newline="") as stream:
            report = summarize(stream)
    except (ValueError, OSError, csv.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
