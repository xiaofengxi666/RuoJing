"""Compare the current budget planner with frozen final-version checks. No browser or model."""
import json
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core"))

from ruojing.playtest_assets import source_revision
from ruojing.playtest_evidence import verified_attempts
from ruojing.runtime import play_budget, requirement_rules, rule_evidence
from ruojing.runtime.free_delivery import _routes


def read(path):
    return json.loads(path.read_text("utf8"))


def check(row):
    folder = ROOT / ".validation/pw24/runs" / row["id"]
    start = read(folder / "started.json")
    pid, rid = start["project_id"], start["run_id"]
    # Only the project path is needed to verify the original reports and screenshots.
    store = SimpleNamespace(project_dir=lambda identity: folder / "home/projects" / identity)
    project = store.project_dir(pid)
    run = read(project / "runs" / (rid + ".json"))
    task, = run["tasks"]
    revision = source_revision(project / "game")
    if revision != row["revision"] or run["project_id"] != pid or run["id"] != rid:
        raise ValueError("Archive mismatch " + row["id"])
    state = dict(run, playtests={r["id"]: r for r in task.get("playtests", [])})
    ctx = SimpleNamespace(run_id=rid, state=state)
    _, reports, invalid = verified_attempts(store, pid, _routes(ctx, revision))
    if invalid:
        raise ValueError((row["id"], invalid))
    devices = run["acceptance"]["web_coverage"]["devices"]
    plan = play_budget.Coverage.for_rule(requirement_rules.active(run), devices, run["game_production"])
    outstanding = sorted(plan.routes[k].name for k in plan.missing(reports))
    checks = rule_evidence.results(run, reports, revision)
    if ({r["id"]: r["status"] for r in checks} != row["required_rules"]
            or len(plan.routes) != len(checks)
            or outstanding != sorted(r["description"] for r in checks if r["status"] != "passed")
            or row["official"] and outstanding):
        raise ValueError("Coverage mismatch " + row["id"])
    return plan.fresh, Counter(r["status"] for r in checks)


if __name__ == "__main__":
    rows = read(ROOT / "docs/studies/paired-web-20261224/runs.json")
    cases, statuses = Counter(), Counter()
    for row in rows:
        if row["required_rules"]:
            pages, counts = check(row)
            cases[row["case"], pages] += 1
            statuses.update(counts)
    if len(cases) != 6 or set(cases.values()) != {4} or statuses.total() != 112:
        raise ValueError("Incomplete paired study")
    print(json.dumps(dict(projects=cases.total(), checks=statuses,
                          fresh_pages={case: pages for case, pages in cases}), indent=2))
