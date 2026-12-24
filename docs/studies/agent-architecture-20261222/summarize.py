"""Reconcile frozen Flash rounds without loading game or model code."""
import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ARCHIVES = HERE.parents[2] / ".validation"
INPUTS = HERE.parent / "fresh-delivery-20261221" / "routes.json"
BOOK = HERE / "runs.csv"
DEVICES = {"desktop": {"key", "click"}, "mobile": {"touch"}}
COUNTS = ("delivered", "audit", "passed", "routes", "devices", "calls", "build", "verify", "repair")


def read(path):
    return json.loads(path.read_bytes())


def devices(run, revision):
    """Count report metadata for the funnel only. This cannot grant delivery."""
    seen = set()
    for p in run["tasks"][0].get("playtests", []):
        scenario = p["scenario"]
        if (p["ok"] and p["revision"] == revision and p["run_id"] == run["id"]
                and p["id"] not in run.get("retired_playtests", [])
                and scenario.get("entry", "index.html") == "index.html"
                and not scenario.get("standalone") and not scenario.get("visual_setup")
                and p["checks"] and all(c["passed"] for c in p["checks"]) and p["screenshots"]
                and DEVICES[p["device"]].intersection(p["input_actions"])):
            seen.add(p["device"])
    return len(seen)


def collect():
    suite = read(INPUTS)["routes"]
    for number, name in enumerate(("f22", "f22b", "f22c", "f22d"), 6):
        for case, routes in suite.items():
            root = ARCHIVES / name
            base = root / "runs" / case / "after"
            g = read(base / "generation.json")
            if not (re.fullmatch(r"prj_[a-z0-9]+", g["project_id"]) and re.fullmatch(r"run_[a-z0-9]+", g["run_id"])):
                raise ValueError("Unexpected archive id")
            run = read(base / "home/projects" / g["project_id"] / "runs" / (g["run_id"] + ".json"))
            audit = read(root / "audit" / case / "after/results.json")
            rows = audit["rows"]
            budget = run["token_budget"]
            phases = budget["phase_used"]
            usage = [x for x in map(json.loads, (base / "requests.jsonl").read_bytes().splitlines())
                     if x["event"] == "usage"]
            if not (g["model"] == "deepseek-v4.1-flash-1017" and g["budget"] == budget["limit"] == 200000
                    and g["case"] == case and g["arm"] == "after" and g["run_id"] == run["id"]
                    and len(run["tasks"]) == 1 and g["usage_complete"] and len(usage) == g["calls"]
                    and all(u["status"] == "completed" for u in usage)
                    and sum(u["prompt_tokens"] + u["completion_tokens"] for u in usage)
                    == sum(phases.values()) == budget["used"]
                    and g["final"] == audit["revision"]
                    and set(rows) == {f"{d}/{r}" for d in DEVICES for r in routes}
                    and audit["ok"] == all(row["ok"] for row in rows.values())
                    and g["accepted"] == (g["status"] == "completed" and g["termination"] == "verified_delivery")):
                raise ValueError(f"Cannot reconcile {number} {case}")
            yield dict(round=number, game=case, profile=g["profile"], revision=g["final"][:12],
                       delivered=int(g["accepted"]), audit=int(audit["ok"]),
                       passed=sum(int(row["ok"]) for row in rows.values()), routes=len(rows),
                       devices=devices(run, g["final"]), stop=g["termination"] or g["status"],
                       calls=len(usage), **{phase: phases[phase] for phase in ("build", "verify", "repair")})


def summary(rows):
    for key in ("all", "loom", "wind", "radio", "stamp"):
        group = [row for row in rows if key == "all" or row["game"] == key]
        counts = {k: sum(int(r[k]) for r in group) for k in COUNTS}
        print(key, len(group), counts)
    missed = [r for r in rows if int(r["audit"]) and not int(r["delivered"])]
    print("Passed independent checks without delivery, grouped by device count",
          dict(Counter(int(r["devices"]) for r in missed)))
    print("Delivered despite failed independent checks",
          sum(int(r["delivered"]) and not int(r["audit"]) for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--collect", action="store_true", help="Create runs.csv once from local archives")
    mode.add_argument("--check", action="store_true", help="Reconcile runs.csv with local archives")
    args = parser.parse_args()
    if args.collect:
        data = list(collect())
        with BOOK.open("x", encoding="utf8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=list(data[0]), lineterminator="\n")
            writer.writeheader()
            writer.writerows(data)
    with BOOK.open(encoding="utf8", newline="") as stream:
        data = list(csv.DictReader(stream))
    if args.check and data != [{k: str(v) for k, v in r.items()} for r in collect()]:
        raise SystemExit("Archive mismatch")
    summary(data)
