"""Reconcile the two rounds with the original delivery and independent-play rules."""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from round7 import CASES, OLD, PREVIOUS, WORK, freeze, read, save, sha, validate
from results import fifth, totals

PAST = read(PREVIOUS / "evidence.json")


def extend(case, row):
    from ruojing.delivery import current_delivery
    from ruojing.storage import Storage

    base = WORK / "runs" / case / "after"
    g = read(base / "generation.json")
    game = (base / g["game"]).resolve()
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    task, = run["tasks"]
    # Reopen the original final files with a fresh index in a disposable copy.
    # Never turn any of the later independent checks into official evidence.
    with TemporaryDirectory(dir=WORK.parent) as tmp:
        root = Path(tmp)
        shutil.copytree(game.parent, root / "projects" / game.parent.name)
        delivery = current_delivery(Storage(root), game.parent.name)
        assert delivery["current_revision"] == g["final"] and delivery["run_id"] == g["run_id"]
        assert row["verified"] == (g["status"] == "completed" and delivery["accepted"])
    entries, receipts = fifth.rollouts(game)
    trace = fifth.lines(base / "requests.jsonl")
    req = [r for r in trace if r["event"] == "request"]
    replies = [r for r in trace if r["event"] == "response"]
    old = next(r for r in fifth.lines(OLD / "runs" / case / "after/requests.jsonl") if r["event"] == "request")
    assert all(old[k] == req[0][k] for k in ("estimate", "tools", "images", "cap"))
    row["opening_estimate"] = old["estimate"]
    for rec, q, res, e in zip(row["requests"], req, replies, entries, strict=True):
        assert q["finish"] == bool(e.get("verification_finish"))
        rec.update(focus=q["focus"], text_finish=q["finish"], tools=len(q["tools"]), returned=res["calls"])
    diag = task["diagnostics"]
    row["required"] = run["token_budget"].get("required", 0)
    row["phases"] = diag.get("budget_phases", [])
    row["focus_requests"] = [q["number"] for q in req if q["focus"]]
    row["finish_requests"] = [q["number"] for q in req if q["finish"]]
    row["focus"] = diag.get("first_play_focus")
    row["focus_results"] = []
    for q in req:
        if not q["focus"]:
            continue
        n = q["number"]
        assert row["focus"] == dict(step=n, tools=q["tools"])
        assert "read_file" not in q["tools"] and "play_game" in q["tools"]
        batch = [x for x in receipts if x["key"].startswith(f"{n}:")]
        assert [x["call"]["name"] for x in batch] == replies[n - 1]["calls"]
        previous = [x for x in receipts if x["key"].startswith(f"{n - 1}:") and x["call"]["name"] == "read_file"]
        assert previous and all(x["ok"] for x in previous)
        used = row["usage"][n-1]
        row["focus_results"].append(dict(step=n, shown=q["tools"], raw=used[0] + used[1],
            previous_reads=[dict(path=json.loads(x["call"]["arguments"])["path"],
                                 archived="完整输出已保存" in x["text"]) for x in previous],
            results=[dict(tool=x["call"]["name"], ok=x["ok"], error=x.get("error_code")) for x in batch]))
    row["checkpoints"] = [dict(id=e["id"], revision=e["revision"], level=e["metrics"]["level"],
                               promoted=e["promoted"], regressed=e["regressed"],
                               checked_routes=e["metrics"]["checked_route_count"])
                          for e in (run.get("champion") or {}).get("checkpoints", [])]
    row["restores"] = [{k: r[k] for k in ("checkpoint_id", "from_revision", "restored_revision")}
                       for r in (run.get("champion") or {}).get("restores", [])]
    row["play_reports"] = []
    row["reviews_attempted"] = []
    reports = {p["id"]: p for p in task.get("playtests", [])}
    for item in receipts:
        name = item["call"]["name"]
        if name == "review_playtest":
            identity = json.loads(item["call"]["arguments"]).get("evidence_id")
            p = reports.get(identity, {})
            saved = p.get("visual_review")
            row["reviews_attempted"].append(dict(device=p.get("device"), saved=bool(saved),
                issues=[x["severity"] for x in saved["issues"]] if saved else [], error=item.get("error_code")))
        if name != "play_game" or not item["ok"]:
            continue
        data = json.loads(item["text"])
        if data.get("evidence_scope"):
            continue
        p = reports[data["id"]]
        step = item["key"].split(":")[0]
        active = p["revision"] == g["final"] and p["id"] not in run.get("retired_playtests", [])
        checks = p["checks"]
        row["play_reports"].append(dict(step=int(step) if step.isdigit() else None, device=p["device"],
            active=active, ok=p["ok"], passed=sum(bool(c["passed"]) for c in checks),
            checks=len(checks), inputs=p["input_actions"]))
    row["first_tool_success"] = row.pop("first_play")
    row["first_play"] = min((p["step"] for p in row["play_reports"]
                             if p["step"] and p["active"] and p["ok"] and p["checks"] and p["inputs"]), default=None)
    row["reads_before_play"] = sum(x["tool"].startswith("read_") and bool(x["turn"])
                                  and (not row["first_play"] or x["turn"] < row["first_play"]) for x in row["actions"])
    if case == "wind":
        row["waits_ms"] = [[s["duration_ms"] for s in p["scenario"]["steps"] if s["action"] == "wait"]
                           for p in reports.values()]
    return row


def collect(plan):
    from ruojing.web_quality_benchmark import source_hash
    assert source_hash(OLD / "after") == PAST["source"] == plan["prior"]
    assert source_hash(WORK / "after") == plan["sources"]["after"]
    samples = {}
    with patch.multiple(fifth, WORK=WORK, EXTRA=WORK, OLD=OLD, PAST=PAST):
        for job in plan["jobs"]:
            case = job["case"]
            samples[case] = extend(case, fifth.collect_job(job))
    return dict(model=plan["model"], source=plan["sources"]["after"], prior=sha(PREVIOUS / "evidence.json"),
                modules=plan["modules"], frozen=sha(WORK / "frozen.json"), worker=plan["worker"],
                driver=plan["driver"], patch=plan["patch"], samples=samples)


def summary(book):
    assert sha(PREVIOUS / "evidence.json") == book["prior"]
    assert book["worker"] == PAST["worker"] and book["model"] == PAST["model"]
    assert book["patch"] == sha(HERE / "recovery.diff")
    focused = [event for row in book["samples"].values() for event in row["focus_results"]]
    assert len(focused) == 2 and sum(event["raw"] for event in focused) == 26437
    assert all(event["results"] == [dict(tool="read_file", ok=False, error="PERMISSION_DENIED")]
               and not any(r["archived"] for r in event["previous_reads"]) for event in focused)
    assert book["samples"]["stamp"]["initial"] != book["samples"]["stamp"]["final"]
    assert not book["samples"]["stamp"]["restores"]
    assert book["samples"]["wind"]["recheck"]["ok"]
    for label, data in [("sixth", PAST), ("seventh", book)]:
        print(label, totals(data))
        for k, row in data["samples"].items():
            print(k, row["status"], row["stop"], row["verified"], row["first_play"], row["raw"],
                  row["audit"]["ok"], row["focus_requests"], row["finish_requests"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--collect", action="store_true", help="Reconcile local measurements and create or check evidence")
    group.add_argument("--waits", action="store_true", help="Separate, unscored wind diagnostic using the previous waits")
    args = parser.parse_args()
    path = HERE / "evidence.json"
    if args.collect or args.waits:
        manifest = validate()
        freeze.WORK = WORK
        sys.path.insert(0, str(WORK / "after/core"))
        import verify
        if args.waits:
            assert verify.source_hash(WORK / "after") == manifest["sources"]["after"]
            asyncio.run(verify.verify("wind", "after", "recheck"))
            sys.exit(0)
        measured = collect(manifest)
        summary(measured)
        if path.exists():
            assert read(path) == measured
        else:
            save(path, measured)
    else:
        summary(read(path))
