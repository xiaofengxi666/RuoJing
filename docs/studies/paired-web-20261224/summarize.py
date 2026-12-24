"""Recompute paired outcomes from the de-identified run table using the Python standard library."""
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median

STUDY = Path(__file__).resolve().parent
sys.path.insert(0, str(STUDY))
from cases import CASES
from audit import DEVICES, suite

ROUTES = {case: {f"{name}/{d}" for name in routes for d in DEVICES}
          for case, routes in suite().items()}


def distribution(values):
    values = [x for x in values if x is not None]
    return round(median(values), 1) if values else None


def stats(rows):
    total = sum(r["tokens"] for r in rows)
    both = sum(r["qualified"] for r in rows)
    valid = [r for r in rows if r["first_input_start_s"] is not None]
    held = [r for r in rows if r["independent"] and not r["official"]]
    required = [r for r in rows if r["required_rules"]]
    checks = Counter(status for r in required for status in r["required_rules"].values())
    delivered = [r for r in required if r["official"]]
    def evidence(r):
        if not r["playtests"]:
            return "no_play"
        if not r["final_playtests"]:
            return "older_version_only"
        if r["outstanding"]:
            return "nonpassing_report"
        return "both_devices" if len(r["current_devices"]) == 2 else "missing_device"

    return dict(started=len(rows), official=sum(r["official"] for r in rows),
                independent=sum(r["independent"] for r in rows), qualified=both,
                missed=sum(r["official"] and not r["independent"] for r in rows),
                held=len(held), held_stops=dict(Counter(r["stop"] for r in held)),
                held_phase_limits=dict(Counter(r["last_budget_phase"] for r in held if r["stop"] == "build_budget")),
                held_evidence=dict(Counter(evidence(r) for r in held)),
                unchanged=sum(r["initial"] == r["revision"] for r in rows),
                routes=sum(r["routes"] for r in rows), passed_routes=sum(r["passed_routes"] for r in rows),
                measured_routes=sum(len(r["measured_routes"]) for r in rows),
                regressions=sum(r["base_regression"] for r in rows),
                rule_runs=len(required), required_routes=checks.total(),
                rule_passed=checks["passed"], rule_failed=checks["failed"], rule_unverified=checks["unverified"],
                rule_runs_complete=sum(set(r["required_rules"].values()) == {"passed"} for r in required),
                rule_delivered=len(delivered),
                delivered_with_unverified=sum("unverified" in r["required_rules"].values() for r in delivered),
                delivered_with_failed=sum("failed" in r["required_rules"].values() for r in delivered),
                scheduled=sum(bool(r["paired_reports"]) for r in rows),
                during_build=sum(bool(r["paired_in_build"]) for r in rows),
                repair=sum(r["repair"] for r in rows),
                replays=dict(Counter(x for r in rows for x in r["repair_replays"])),
                valid_input=len(valid), no_play=sum(not r["playtests"] for r in rows),
                captured_input=sum(r["captured_input"] for r in rows),
                first_input_start_median_s=distribution(r["first_input_start_s"] for r in valid),
                first_input_end_median_s=distribution(r["first_input_end_s"] for r in valid),
                first_input_final_revision=sum(r["first_on_final"] for r in valid),
                raw_tokens=total, incomplete_usage=sum(not r["usage_complete"] for r in rows),
                missing_usage=sum(r["missing_usage"] for r in rows), resumed=sum(r["resumed"] for r in rows),
                requests=sum(r["requests"] for r in rows), responses=sum(r["responses"] for r in rows),
                tokens_per_qualified=round(total/both, 1) if both else None,
                stops=dict(sorted(Counter(r["stop"] for r in rows).items())),
                median_generation_s=distribution(r["seconds"] for r in rows))


def paired(rows):
    table = defaultdict(dict)
    for row in rows:
        table[row["case"], row["repeat"]][row["arm"]] = row
    pairs = [(p["before"], p["after"]) for p in table.values() if len(p) == 2]
    summary = {}
    for key in ("official", "independent", "qualified"):
        scores = Counter(int(b[key]) - int(a[key]) for a, b in pairs)
        summary[key] = dict(before_only=scores[-1], after_only=scores[1],
                            both=sum(a[key] and b[key] for a, b in pairs),
                            neither=sum(not a[key] and not b[key] for a, b in pairs))
    times = Counter()
    for a, b in pairs:
        if a["first_input_start_s"] is None or b["first_input_start_s"] is None:
            times["missing"] += 1
        elif a["first_input_end_s"] < b["first_input_start_s"]:
            times["before_earlier"] += 1
        elif b["first_input_end_s"] < a["first_input_start_s"]:
            times["after_earlier"] += 1
        else:
            times["overlap"] += 1
    return dict(pairs=len(pairs), first_input_order=dict(times), before=stats([r for r in rows if r["arm"] == "before"]),
                after=stats([r for r in rows if r["arm"] == "after"]), outcomes=summary)


def summarize(rows, *, partial=False):
    if len({(r["case"], r["repeat"], r["arm"]) for r in rows}) != len(rows):
        raise ValueError("A cell was counted twice")
    ids = {r["id"] for r in rows}
    if len(ids) != len(rows) or not partial and ids != {f"{n:02}" for n in range(1, 49)}:
        raise ValueError("Incomplete or duplicated attempt numbers")
    for r in rows:
        measured = set(r["measured_routes"])
        required = r["required_rules"]
        start, end = r["first_input_start_s"], r["first_input_end_s"]
        if (r["arm"] not in {"before", "after"} or r["repeat"] not in (1, 2)
                or r["category"] != CASES[r["case"]][0] or r["qualified"] != (r["official"] and r["independent"])
                or r["tokens"] != r["prompt_tokens"] + r["completion_tokens"] or not 0 <= r["responses"] <= r["requests"] <= 16
                or not 0 <= r["missing_usage"] <= r["requests"] or r["usage_complete"] != (r["missing_usage"] == 0)
                or (r["seconds"] is None) != (r["stop"] == "worker_interrupted")
                or (start is None) != (end is None) or start is not None and (not r["captured_input"] or not 0 <= start <= end)
                or not 0 <= r["paired_in_build"] <= r["paired_reports"] <= r["playtests"]
                or (r["paired_in_build"] and r["arm"] == "before") or (r["paired_reports"] and not r["autonomous"])
                or bool(required) != bool(r["rule_kind"]) or bool(required) != (r["category"] in {"实时", "回合"})
                or set(required.values()) - {"passed", "failed", "unverified"}
                or r["independent"] != (r["routes"] == r["passed_routes"]) or r["routes"] != len(ROUTES[r["case"]])
                or not set(r["failures"]) <= ROUTES[r["case"]] or not measured <= ROUTES[r["case"]]
                or len(measured) != len(r["measured_routes"])
                or len(r["failures"]) != r["routes"] - r["passed_routes"]):
            raise ValueError("Inconsistent row " + r["id"])
    by_case = {k: [r for r in rows if r["case"] == k] for k in CASES}
    for key, group in by_case.items():
        if (len({r["initial"] for r in group}) > 1
                or len({frozenset(r["required_rules"]) for r in group}) > 1):
            raise ValueError("Initial project or mandatory rules changed " + key)
    cases = {key: paired(group)["outcomes"] for key, group in by_case.items()}
    groups = {category: paired([r for r in rows if r["category"] == category])
              for category in dict.fromkeys(c[0] for c in CASES.values())}
    repeats = {str(i): paired([r for r in rows if r["repeat"] == i]) for i in (1, 2)}
    # Post-hoc checks always remove the whole pair, never just the interrupted arm.
    affected = {(r["case"], r["repeat"]) for r in rows if r["stop"] in {"worker_interrupted", "model_connection"}}
    sensitivity = paired([r for r in rows if (r["case"], r["repeat"]) not in affected])
    return dict(overall=paired(rows), groups=groups, cases=cases, repeats=repeats,
                compiled=paired([r for r in rows if r["rule_kind"]]),
                without_interrupted_pairs=sensitivity)


def public_data():
    def load(filename):
        return json.loads((STUDY / filename).read_bytes())

    rows = load("runs.json")
    results = summarize(rows)
    frozen = load("frozen.json")
    keys = ("id", "case", "arm", "repeat")
    if any(any(row[k] != job[k] for k in keys) for row, job in zip(rows, frozen["jobs"], strict=True)):
        raise ValueError("Rows differ from frozen schedule")
    if results != load("results.json"):
        raise ValueError("Saved aggregate differs")
    diagnostics = load("diagnostics.json")
    pacing = load("pacing.json")
    repairs = load("repairs.json")
    windows = load("windows.json")
    expected = [r["id"] for r in rows if r["category"] != "实时" and not r["independent"]]
    if pacing["extra_wait_ms"] != 800 or [p["id"] for p in pacing["rows"]] != expected:
        raise ValueError("Unexpected pacing sample")
    if [p["id"] for p in repairs] != ["44", "45"]:
        raise ValueError("Unexpected local repair sample")
    if [(p["id"], p["device"]) for p in windows] != [(k, d) for k in ("25", "29") for d in DEVICES]:
        raise ValueError("Unexpected bell replay sample")
    notes = {}
    for row, d in zip(rows, diagnostics, strict=True):
        key = row["id"]
        if (d["id"] != key or len(d["early"]) != row["paired_in_build"]
                or d["confirmed_candidate"] != row["official"]
                or (d["unmet"] and d["confirmed_candidate"])
                or {k: v for k, v in d["unmet"].items() if k.startswith("rule_")}
                != {k: v for k, v in row["required_rules"].items() if v != "passed"}):
            raise ValueError("Inconsistent saved criteria " + key)
        note = dict(early_current=sum(p["on_final"] for p in d["early"]), unmet=d["unmet"])
        if p := next((p for p in pacing["rows"] if p["id"] == key), None):
            if (p["case"] != row["case"] or p["revision"] != row["revision"] or p["official"] != row["official"]
                    or set(p["routes"]) != set(row["failures"])
                    or p["all_now_pass"] != all(v["ok"] for v in p["routes"].values())):
                raise ValueError("Inconsistent pacing result " + key)
            note["delayed_pass"] = p["all_now_pass"]
        if p := next((p for p in repairs if p["id"] == key), None):
            if (p["case"] != row["case"] or p["original"] != row["revision"] or p["copy"] == row["revision"]
                    or p["before"] != {label: label not in row["failures"] for label in ROUTES[row["case"]]}
                    or set(p["after"]) != set(p["before"]) or not all(p["after"].values())):
                raise ValueError("Inconsistent copy result " + key)
            note["copy_pass"] = True
        for p in (p for p in windows if p["id"] == key):
            if (p["revision"] != row["revision"] or p["target_ms"] != [0, 420, 940, 1150]
                    or p["expected"] != [0, 1, 1] or len(p["observed"]) != 3
                    or not (p["aligned"] and p["timing_confirmed"] and p["frames"])
                    or any(not 0 <= t - target < 150 for page in ("input_ms", "capture_ms")
                           for t, target in zip(p[page], p["target_ms"], strict=True))
                    or p["status"] != ("passed" if p["observed"] == p["expected"] else "failed")
                    or row["required_rules"]["rule_window_" + p["device"]] != "unverified"):
                raise ValueError("Inconsistent bell replay " + key)
            note.setdefault("window_counts", []).append(p["observed"])
        notes[key] = note
    return rows, results, notes


if __name__ == "__main__":
    rows, results, notes = public_data()
    print(json.dumps(results["overall"], ensure_ascii=False, indent=2))
