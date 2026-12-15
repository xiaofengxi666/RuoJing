"""Recheck archived measurements and prepare the local comparison. No browser or provider calls."""
import argparse
import base64
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from analyze import checks, side_cost, visuals
from evidence import measured_routes, verdicts
from judge import ARMS, DIMENSIONS, SPEC
from recheck_delivery import summarize_trial
from replay import CASES, DATA, ROOT, VIEWPORTS, evidence_for, read, save, sha, source, source_revision
from study_usage import ledger
from ruojing.game_production import production_results

SAMPLES = ("snow1", "tram1", "pond1", "cloud2")
LABELS = ("初始画面", "start", "play-0-0", "result-0", "result-1")
ARCHIVE = ROOT / ".validation/rq01"
FIX = ARCHIVE / "fix"


def paired_history(historical):
    paired = {name: pair for name, pair in historical.items() if all(arm in pair for arm in ARMS)}
    usage = ledger(DATA, ARMS, paired)
    missing = {arm: [name for name, job in log["jobs"].items() if not job["usage_complete"]]
               for arm, log in usage.items()}
    known = {name: row for name, row in paired.items() if all(name not in missing[arm] for arm in ARMS)}
    for name, row in paired.items():
        assert verdicts(DATA, name) == row["votes"] and len(row["votes"]) == 2
        for arm in ARMS:
            folder = DATA / arm / name
            file = folder / ("generation.json" if arm == "mind" else "result.json")
            if arm == "codex" and not file.exists():
                file = folder / "interruption.json"
            assert sha(file) == row[arm]["receipt"]
            assert usage[arm]["jobs"][name]["status"] == row[arm]["status"]
            if name in known:
                assert usage[arm]["jobs"][name]["usage"] == row[arm]["usage"]
    costs = side_cost(known)
    active = {name: row for name, row in known.items() if row["mind"]["mind_active"]}
    failed = {}
    for name, row in paired.items():
        item = row["mind"]
        if not item["provider_complete"]:
            failed[name] = dict(status=item["status"], mind_active=item["mind_active"], starter=item["starter"],
                                stage_budget=item["stage_budget"],
                                gates={k: v for k, v in item["gates"].items() if v != "passed"})
    return dict(historical_pairs=len(paired),
                historical_completed={a: sum(p[a]["provider_complete"] for p in paired.values()) for a in ARMS},
                historical_visual=visuals(paired), historical_incomplete=failed,
                historical_costs=dict(missing=missing, tokens=costs["tokens"], seconds=costs["seconds"],
                                      active_tokens=side_cost(active)["tokens"]))


def rescore():
    archive = read(DATA / "rolling.json")
    checks(archive, partial=True)
    historical = archive["trials"]
    counts = {}
    for root in (DATA, ARCHIVE):
        for arm in ARMS:
            totals = dict(before=0, after=0, count=0, changed=[])
            names = [k for k, pair in historical.items() if arm in pair] if root == DATA else SAMPLES
            for name in names:
                folder = root / arm / name
                revision = source_revision(source(folder, arm, name))
                results = measured_routes(folder, name, revision, "proof")
                if root == DATA:
                    assert results.keys() == historical[name][arm]["routes"].keys()
                else:
                    assert len(results) == len(VIEWPORTS) * len(CASES[name[:-1]]["paths"])
                for key, row in results.items():
                    if root == DATA:
                        old = historical[name][arm]["routes"][key]
                        assert old["sha"] == row["sha"]
                    else:
                        old, _ = evidence_for(folder / "proof" / key)
                    totals["count"] += 1
                    totals["before"] += old["passed"]
                    totals["after"] += row["passed"]
                    if old["passed"] != row["passed"]:
                        totals["changed"].append(name + "/" + key)
            counts[root.name + "/" + arm] = totals
    return dict(routes=counts, **paired_history(historical))


def audit_sample(name):
    folder = ARCHIVE / "mind" / name
    game = source(folder, "mind", name)
    gen = read(folder / "generation.json")
    original = read(folder / gen["run_file"])
    revision = gen["final_revision"]
    review_dir = FIX / ("review02" if name == "cloud2" else "review01")
    live = read(review_dir / (name + ".json"))
    assert live["model"] == SPEC["model"] and live["revision"] == revision and gen["status"] == live["original"]
    project = review_dir / "home/projects" / live["project_id"]
    assert source_revision(project / "game") == revision
    originals = {}
    for task in original["tasks"]:
        for row in task["playtests"]:
            if row["revision"] == revision and row.get("audio_trial"):
                file = game.parent / row["directory"] / "report.json"
                assert sha(file) == row["report_sha"]
                originals[row["device"]] = read(file)
    reports, devices = [], {}
    for device in ("desktop", "mobile"):
        entry = live["reviews"][device]
        path = project / entry["report"] / "report.json"
        assert sha(path) == entry["sha"]
        report = read(path)
        assert report["revision"] == revision and report["ok"] and report["device"] == device
        assert report["scenario"] == originals[device]["scenario"]
        assert [s["action"] for s in report["steps"]] == [s["action"] for s in originals[device]["steps"]]
        for frame in report["screenshots"]:
            assert sha(path.parent / frame["file"]) == frame["sha256"]
        scores = {k: row["score"] for k, row in report["visual_review"]["production_rubric"].items()}
        assert scores == entry["scores"]
        reports.append(report)
        devices[device] = dict(sha=entry["sha"], scores=scores,
                               before=summarize_trial(originals[device]), after=summarize_trial(report))
    gates = {row["id"]: row["status"]
             for row in production_results(game, original["game_production"], reports, revision)}
    assert len(gates) == 11 and all(live["checks"][k] == v for k, v in gates.items())
    assert live["status"] == "completed" and len(live["checks"]) == 14 and set(live["checks"].values()) == {"passed"}
    failed = [r["id"] for r in original["quality_results"] if r["status"] != "passed"]
    votes = verdicts(ARCHIVE, name)
    assert len(votes) == 2 and votes[0]["order"] == votes[1]["order"][::-1]
    blind = {arm: [sum(vote["scores"][arm][key] for vote in votes) / 2 for key in DIMENSIONS] for arm in ARMS}
    result = dict(title=CASES[name[:-1]]["title"], revision=revision, original=gen["status"], failed=failed,
                  replay=live["status"], checks=live["checks"], devices=devices, blind=blind)
    if name in ("tram1", "snow1"):
        sibling = read(FIX / "siblings01" / name / "summary.json")
        assert sibling["revision"] != revision
        for d, item in sibling["devices"].items():
            assert sha(FIX / "siblings01" / name / d / "report.json") == item["replay"]
        gate = failed[0]
        calls = read(folder / "calls.json")
        assert len(calls) == 13 and sum(sum(x.get("tokens", {}).values()) for x in calls) == sum(gen["usage"].values())
        assert calls[8]["calls"] == ["edit_file"] and not calls[6]["tools"] and not calls[7]["tools"]
        result["sibling"] = dict(revision=sibling["revision"], gate=gate,
                                 old=sibling["prior"][gate], current=sibling["replay"][gate])
        result["historical_review_tokens"] = sum(sum(x["tokens"].values()) for x in calls
                                                  if x["vision"] and not x["tools"] and x.get("tokens"))
        result["historical_tokens_after_first_reviews"] = sum(sum(x["tokens"].values()) for x in calls[8:])
    return result


def gallery(data, output):
    # Keep the original PNGs at native resolution. No external scripts, fonts or image URLs.
    pictures = {}
    for name in SAMPLES:
        pictures[name] = {}
        for width in VIEWPORTS:
            pictures[name][width] = {}
            for arm in ARMS:
                row, origin = evidence_for(ARCHIVE / arm / name / "proof" / f"{width}-0")
                receipt = row["attempts"][row["measured"]]
                frames = []
                for label in LABELS:
                    photo = receipt["frames"][label]
                    path = origin / str(row["measured"]) / photo["file"]
                    assert sha(path) == photo["sha256"] and path.suffix == ".png"
                    frames.append("data:image/png;base64," + base64.b64encode(path.read_bytes()).decode("ascii"))
                pictures[name][width][arm] = frames
    template = (HERE / "viewer.html.in").read_text("utf8")
    page = template.replace("__EVIDENCE__", json.dumps(data, ensure_ascii=False)).replace(
        "__PICTURES__", json.dumps(pictures, separators=(",", ":")))
    output.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--html", type=Path)
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    calls = [call for path in ("review01", "review02") for call in read(FIX / path / "usage.json")["calls"]]
    usage = dict(attempts=len(calls), completed=sum(c["status"] == "completed" for c in calls),
                 failures=[c["http_status"] for c in calls if c["status"] != "completed"],
                 known_tokens=sum((c["prompt_tokens"] or 0) + (c["completion_tokens"] or 0) for c in calls))
    data = dict(model=SPEC["model"], dimensions=DIMENSIONS, usage=usage,
                **rescore(), cases={name: audit_sample(name) for name in SAMPLES})
    if args.save:
        save(HERE / "evidence.json", data)
    else:
        assert data == read(HERE / "evidence.json")
    if args.html:
        gallery(data, args.html)
    print(usage, data["routes"])
