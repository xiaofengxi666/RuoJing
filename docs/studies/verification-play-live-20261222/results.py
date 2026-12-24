"""Compare the frozen fifth and sixth rounds. No provider or game code is executed."""
import argparse
import hashlib
import json
import re
from pathlib import Path
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from driver import CASES, CHANGED, OLD, PREVIOUS, PRIOR, WORK, freeze, read, save, sha, validate
sys.path.insert(0, str(PREVIOUS))
import compare as fifth

PAST = read(PREVIOUS / "evidence.json")


def details(case, row):
    """Match a play to the actual current revision, active report and nonempty checks."""
    folder = WORK / "runs" / case / "after"
    g = read(folder / "generation.json")
    game = (folder / g["game"]).resolve()
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    task, = run["tasks"]
    entries, receipts = fifth.rollouts(game)
    trace = fifth.lines(folder / "requests.jsonl")
    req = [x for x in trace if x["event"] == "request"]
    replies = [x for x in trace if x["event"] == "response"]
    assert len(req) == len(entries) == row["calls"]
    assert (req[0]["estimate"], req[0]["tools"], req[0]["images"]) == tuple(
        next(x for x in fifth.lines((OLD.with_name("f21e") if case == "wind" else OLD)
                                    / "runs" / case / "after/requests.jsonl") if x["event"] == "request")[key]
        for key in ("estimate", "tools", "images"))
    for rec, q, res, e in zip(row["requests"], req, replies, entries, strict=True):
        assert q["finish"] == bool(e.get("verification_finish"))
        rec.update(focus=q["focus"], text_finish=q["finish"], tools=len(q["tools"]), returned=res["calls"])
    row["required"] = run["token_budget"].get("required", 0)
    row["phases"] = task["diagnostics"].get("budget_phases", [])
    row["focus_requests"] = [q["number"] for q in req if q["focus"]]
    row["finish_requests"] = [q["number"] for q in req if q["finish"]]
    row["play_reports"] = []
    row["reviews_attempted"] = []
    reports = {p["id"]: p for p in task.get("playtests", [])}
    for item in receipts:
        call = item["call"]
        if call["name"] == "review_playtest":
            p = reports[json.loads(call["arguments"])["evidence_id"]]
            saved = p.get("visual_review")
            row["reviews_attempted"].append(dict(device=p["device"], saved=bool(saved),
                issues=[x["severity"] for x in saved["issues"]] if saved else [], error=item.get("error_code")))
            continue
        if call["name"] != "play_game" or not item["ok"]:
            continue
        data = json.loads(item["text"])
        if data.get("evidence_scope"):
            continue
        p = reports[data["id"]]
        step = int(item["key"].split(":")[0])
        active = p["revision"] == g["final"] and p["id"] not in run.get("retired_playtests", [])
        checks = p["checks"]
        row["play_reports"].append(dict(step=step, device=p["device"], active=active, ok=p["ok"],
            passed=sum(bool(c["passed"]) for c in checks), checks=len(checks), inputs=p["input_actions"]))
    row["first_tool_success"] = row.pop("first_play")
    row["first_play"] = min((p["step"] for p in row["play_reports"]
                            if p["active"] and p["ok"] and p["checks"] and p["inputs"]), default=None)
    row["reads_before_play"] = sum(x["tool"].startswith("read_") and bool(x["turn"])
                                  and (not row["first_play"] or x["turn"] < row["first_play"]) for x in row["actions"])
    if row["first_play"]:
        assert all(q["source"] == "agent" for q in row["requests"][:row["first_play"]])
        row["through_first_play"] = sum(u[0] + u[1] for u in row["usage"][:row["first_play"]])
    if case == "loom":
        row["archive"] = archive_info(game, receipts)
    if case == "stamp":
        import analyze
        from checkpoint import candidate
        from ruojing.playtest_assets import source_revision

        original, restore, data = candidate()
        assert source_revision(original) == restore["restored_revision"]
        assert original == game and (game / "index.html").read_bytes() == (PRIOR / "stamp.html").read_bytes()
        assert all(not p["active"] for p in row["play_reports"])
        row["rollback"] = dict(checkpoint=restore["checkpoint_id"], reason=restore["reason"],
            before=restore["from_revision"], after=restore["restored_revision"],
            html_sha256=hashlib.sha256(data).hexdigest(),
            diagnostic=analyze.replay("stamp", "after", restore["from_revision"], "checkpoint"))
    if case == "wind":
        tests = task["playtests"]
        row["waits_ms"] = [[s["duration_ms"] for s in p["scenario"]["steps"] if s["action"] == "wait"] for p in tests]
        assert row["stop"] == "run_token_budget" and row["required"] > row["remaining"]
    return row


def archive_info(game, receipts):
    from ruojing.runtime.draft_context import _read_reference
    from ruojing.runtime.play_hints import candidates

    by_key = {x["key"]: x for x in receipts}
    call = by_key["6:0"]
    args = json.loads(call["call"]["arguments"])
    assert call["call"]["name"] == "read_file" and call["ok"] and args["path"] == "src/main.js"
    body = (game / args["path"]).read_text("utf8")
    assert json.loads(by_key["3:0"]["call"]["arguments"])["content"] == body and by_key["3:0"]["ok"]
    summary = call["text"]
    ref = re.search(r'read_tool_output\(reference="(out_[a-f0-9]{32})"', summary)[1]
    file = game.parent / "runtime" / (ref + ".txt")
    complete = file.read_text("utf8")
    assert _read_reference(args, summary, body) == summary
    assert _read_reference(args, complete, body) != complete
    slices = []
    for key in ("7:0", "8:0"):
        page = by_key[key]
        args2 = json.loads(page["call"]["arguments"])
        assert page["ok"] and page["call"]["name"] == "read_tool_output" and args2["reference"] == ref
        start, length = args2.get("offset", 0), args2["limit"]
        part = json.loads(page["text"])
        assert part["reference"] == ref and part["offset"] == start and part["total_chars"] == len(complete)
        assert complete[start:start+length] == part["content"]
        slices.append([start, length])
    return dict(step=6, path=args["path"], requested_lines=args["limit"], summary_chars=len(summary),
                full_chars=len(complete), summary_matches=False, full_matches=True, full_sha256=sha(file),
                slices=slices, reconstructed=candidates(body)._asdict())


def collect():
    plan = validate()
    freeze.WORK = WORK
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash
    assert source_hash(OLD / "after") == PAST["source"] == plan["prior"]
    assert source_hash(WORK / "after") == plan["sources"]["after"]
    old = read(OLD / "after/manifest.json")["files"]
    current = read(WORK / "after/manifest.json")["files"]
    assert old.keys() <= current.keys()
    assert {k for k in current if old.get(k) != current[k]} == {"core/ruojing/runtime/" + n for n in CHANGED}
    for name, diff in plan["modules"].items():
        key = "core/ruojing/runtime/" + name
        assert diff == dict(before=old.get(key), after=current[key])
    # Reuse the exact receipt, usage, tool and independent browser checks of round five.
    # All four runs belong to the same directory this time, including wind.
    samples = {}
    with patch.multiple(fifth, WORK=WORK, EXTRA=WORK, OLD=OLD, PAST=PAST):
        for job in plan["jobs"]:
            case = job["case"]
            row = fifth.collect_job(job)
            samples[case] = details(case, row)
    return dict(model=plan["model"], source=plan["sources"]["after"], prior=sha(PREVIOUS / "evidence.json"),
                modules=plan["modules"], frozen=sha(WORK / "frozen.json"), worker=plan["worker"],
                driver=plan["driver"], samples=samples)


def totals(book):
    samples = book["samples"]
    assert tuple(samples) == CASES
    values = list(samples.values())
    for row in values:
        assert row["raw"] == row["input"] + row["output"] == sum(row["phase_used"].values())
        assert row["calls"] == len(row["usage"]) == len(row["requests"]) <= 16
        assert row["remaining"] == 200000 - row["raw"]
        assert row["audit"]["ok"] == all(v[2] for v in row["audit"]["rows"].values())
    combined = {k: sum(row[k] for row in values) for k in ("calls", "raw", "input", "output", "verified")}
    for phase in ("build", "verify", "repair"):
        combined[phase] = sum(row["phase_used"][phase] for row in values)
    routes = [v for row in values for v in row["audit"]["rows"].values()]
    assert len(routes) == 22
    return dict(**combined, seconds=round(sum(row["seconds"] for row in values), 2),
                passed=sum(v[2] for v in routes), independent=sum(row["audit"]["ok"] for row in values),
                checks=[sum(v[i] for v in routes) for i in (0, 1)],
                cached=sum(u[2] or 0 for row in values for u in row["usage"]),
                reasoning=sum(q["reasoning_tokens"] or 0 for row in values for q in row["requests"]),
                reviews=sum(len(row["reviews"]) for row in values),
                sent_reviews=sum(q["source"] == "tool" for row in values for q in row["requests"]),
                played=sum(bool(row["first_play"]) for row in values))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Validate local runs, then create or verify evidence")
    args = parser.parse_args()
    path = HERE / "evidence.json"
    if args.collect:
        data = collect()
        if path.exists():
            assert read(path) == data
        else:
            save(path, data)
    data = read(path)
    assert sha(PREVIOUS / "evidence.json") == data["prior"]
    for label, book in [("fifth", PAST), ("sixth", data)]:
        print(label, totals(book))
        for name, row in book["samples"].items():
            print(name, row["stop"], row["first_play"], row["raw"], row["audit"]["ok"],
                  row.get("focus_requests", []), row.get("finish_requests", []))
