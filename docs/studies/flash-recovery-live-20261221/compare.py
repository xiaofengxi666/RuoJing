"""Reconcile recorded requests, frozen first attempts, official outcomes and independent Edge routes."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from trial import CASES, CHANGED, OLD, PREVIOUS, PRIOR, WORK, freeze, read, save, sha, validate
from replacement import EXTRA, JOB, original

PAST = read(PREVIOUS / "evidence.json")
SUITE = read(PRIOR / "routes.json")["routes"]
LIMITS = read(PRIOR / "cases.json")["limits"]


def lines(path):
    return [json.loads(line) for line in path.read_bytes().splitlines() if line]


def rollouts(game):
    log, = (game.parent / "runtime/rollouts").glob("*/*.jsonl")
    return read(log.parent / "budget.json")["data"]["entries"], [
        r["data"] for r in lines(log) if r["type"] == "tool.completed"]


def actions(receipts):
    result = []
    for item in receipts:
        turn, _, index = item["key"].partition(":")
        call = item["call"]
        if not turn.isdigit() and call["name"] not in {"play_game", "review_playtest"}:
            continue
        row = dict(turn=int(turn) if turn.isdigit() else None, tool=call["name"], ok=item["ok"])
        if not item["ok"]:
            row["error"] = item.get("error_code")
        if call["name"] in {"read_file", "write_file", "edit_file"}:
            args = json.loads(call["arguments"])
            row["path"] = args.get("path")
            if args.get("source", "game") != "game":
                row["source"] = args["source"]
        if call["name"] == "play_game" and item["ok"]:
            try:
                report = json.loads(item["text"])
            except ValueError:
                report = {}
            row["passed"] = report.get("ok")
            row["device"] = report.get("device")
            row["preview"] = bool(report.get("evidence_scope"))
        if call["name"] == "review_playtest":
            row["incomplete"] = "视觉评审响应不完整" in item["text"]
        result.append((row["turn"] or 10000, int(index) if index.isdigit() else 0, row))
    return [row for _, _, row in sorted(result, key=lambda x: x[:2])]


def first(events, predicate):
    return min((item["turn"] for item in events if item["turn"] and item["ok"] and predicate(item)), default=None)


def milestones(events):
    writes = [i for i in events if i["tool"] in {"write_file", "edit_file"}]
    return dict(first_write=first(writes, lambda _: True),
                first_entry=first(writes, lambda e: e["path"] == "index.html"),
                first_script=first(writes, lambda e: e["path"] == "src/main.js"),
                first_play=first(events, lambda e: e["tool"] == "play_game" and e.get("passed") and not e.get("preview")))


def interrupted():
    from ruojing.playtest_assets import source_revision
    base = (WORK / JOB).parent
    g = read(base / "started.json")
    game = (base / g["game"]).resolve()
    assert game.is_relative_to(base) and not (base / "generation.json").exists()
    assert g["initial"] == PAST["samples"]["wind"]["initial"]
    assert sha(base / "job.json") == read(base / "attempt.json")["job"] == sha(EXTRA / JOB)
    entries, receipts = rollouts(game)
    assert [e["status"] for e in entries] == ["completed", "completed", "inflight"]
    usage = [r for r in lines(base / "requests.jsonl") if r["event"] == "usage"]
    for i, u in enumerate(usage):
        assert u["network_attempts"] == 1 and u["request_number"] == i + 1
        assert all(u[k] == entries[i][k] for k in ("prompt_tokens", "completion_tokens"))
    assert len(usage) == 2
    tokens = sum(u["prompt_tokens"] + u["completion_tokens"] for u in usage)
    reserved = entries[2]["prompt_tokens"] + entries[2]["completion_tokens"]
    return dict(case="wind", status="interrupted", recorded_requests=3, receipts=2,
                confirmed_raw=tokens, unconfirmed_requests=1, reserved_estimate=reserved,
                revision=source_revision(game), actions=actions(receipts))


def collect_job(job):
    import analyze
    from ruojing.playtest_assets import source_revision

    case = job["case"]
    archive = EXTRA if case == "wind" else WORK
    base = archive / "runs" / case / "after"
    spec = read(base / "job.json")
    assert sha(base / "job.json") == read(base / "attempt.json")["job"] == job["sha256"]
    assert all(spec[k] == v for k, v in LIMITS.items())
    g = read(base / "generation.json")
    game = (base / g["game"]).resolve()
    assert game.is_relative_to(base) and source_revision(game) == g["final"]
    assert g["case"] == case and g["model"] == spec["model"] == PAST["model"]
    assert g["initial"] == PAST["samples"][case]["initial"] and g["profile"] == PAST["samples"][case]["profile"]
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    task, = run["tasks"]
    assert run["prompt"] == spec["prompt"] == analyze.BOOK["cases"][case]["task"] + analyze.BOOK["common"]
    assert run["status"] == g["status"] and task.get("termination_reason") == g["termination"]
    assert not g["accepted"] or g["status"] == "completed"
    budget = run["token_budget"]
    assert (budget["limit"], budget["verification_reserve"], budget["repair_reserve"]) == (200000, 40000, 30000)
    assert not budget["reserved"] and not budget.get("cost_weighted")
    assert not budget["unknown_requests"] and not budget["estimated_tokens"]
    assert g["usage_complete"] and g["responses"] == g["calls"] <= LIMITS["max_requests"]
    trace = lines(base / "requests.jsonl")
    req = [r for r in trace if r["event"] == "request"]
    res = [r for r in trace if r["event"] == "response"]
    usage = [r for r in trace if r["event"] == "usage"]
    numbers = list(range(1, g["calls"] + 1))
    assert [r["number"] for r in req] == [r["number"] for r in res] == numbers
    assert [r["request_number"] for r in usage] == numbers
    assert all(r["network_attempts"] == 1 and r["status"] == "completed" for r in usage)
    assert all(sum(r[k] for r in usage) == v for k, v in g["usage"].items())
    assert sum(g["usage"].values()) == budget["used"] == sum(budget["phase_used"].values())
    prior = next(r for r in lines(OLD / "runs" / case / "after/requests.jsonl") if r["event"] == "request")
    assert req[0]["tools"] == prior["tools"] and req[0]["images"] == prior["images"]
    entries, receipts = rollouts(game)
    assert len(entries) == len(usage) and all(e["status"] == "completed" for e in entries)
    events = actions(receipts)
    calls = []
    for e, u, q in zip(entries, usage, req, strict=True):
        assert all(e.get(k) == u.get(k) for k in ("prompt_tokens", "completion_tokens", "cached_tokens"))
        assert e["output_limit"] == q["cap"]
        reply = e["reply"]
        details = reply["usage"].get("completion_tokens_details", {})
        calls.append(dict(source=json.loads(e["session"])[-1], phase=e["phase"], images=q["images"],
                          thinking=q["thinking"], effort=q["effort"], cap=q["cap"], finish=reply["finish_reason"],
                          reasoning_tokens=details.get("reasoning_tokens"), hints=q["hints"], shortened=q["shortened"]))
    for phase, value in budget["phase_used"].items():
        assert value == sum(e["prompt_tokens"] + e["completion_tokens"] for e in entries if e["phase"] == phase)
    trial = task.get("playtests", [])
    reviews = []
    for item in trial:
        if not (review := item.get("visual_review")):
            continue
        assert item["revision"] == review["revision"]
        path = game.parent / item["directory"] / "report.json"
        assert read(path)["visual_review"]["id"] == review["id"]
        reviews.append(dict(device=item["device"], current=item["revision"] == g["final"], issues=len(review["issues"])))
    analyze.WORK = archive
    diag = task["diagnostics"]
    row = dict(status=g["status"], stop=run.get("pause_reason") or g["termination"], verified=g["accepted"],
               initial=g["initial"], final=g["final"], profile=g["profile"], first_input=usage[0]["prompt_tokens"],
               calls=g["calls"], seconds=g["seconds"], **milestones(events), actions=events, reviews=reviews,
               opening=diag.get("opening_progress"), folded=diag.get("verification_files_folded", 0),
               transfers=[i for i, e in enumerate(entries, 1) if e.get("verified_review")],
               raw=budget["used"], remaining=budget["remaining"], phase_used=budget["phase_used"],
               input=g["usage"]["prompt_tokens"], output=g["usage"]["completion_tokens"],
               usage=[[u["prompt_tokens"], u["completion_tokens"], u.get("cached_tokens")] for u in usage],
               requests=calls, trial_checks=[[p["device"], p["ok"], len(p["checks"])] for p in trial],
               audit=analyze.replay(case, "after", g["final"], "audit"))
    if case == "wind":
        row["recheck"] = analyze.replay(case, "after", g["final"], "recheck")
    return row


async def collect():
    plan = validate()
    assert read(EXTRA / "frozen.json") == original()
    assert sha(EXTRA / JOB) == sha(WORK / JOB)
    freeze.WORK = WORK
    sys.path[:0] = [str(WORK / "after/core"), str(HERE.parent / "verification-budget-20261221")]
    import measure

    assert measure.source_hash(OLD / "after") == PAST["source"] == plan["prior"]
    assert measure.source_hash(WORK / "after") == measure.source_hash(EXTRA / "after") == plan["sources"]["after"]
    previous = read(OLD / "after/manifest.json")["files"]
    current = read(WORK / "after/manifest.json")["files"]
    assert previous.keys() <= current.keys()
    assert {k for k in current if previous.get(k) != current[k]} == {"core/ruojing/" + name for name in CHANGED}
    for name, detail in plan["modules"].items():
        key = "core/ruojing/" + name
        assert detail == dict(before=previous.get(key), after=current[key])
    results = {}
    for job in plan["jobs"]:
        case = job["case"]
        archive = EXTRA if case == "wind" else WORK
        row = collect_job(job)
        if row["stop"] == "build_budget":
            with TemporaryDirectory(dir=WORK.parent) as tmp:
                probe = await measure.replay(case + "/after", row, Path(tmp), archive=archive)
                assert probe["phase"] == "verify" and probe["admission"] == "build_budget"
                allowed = row["remaining"] - 30000
                gap = probe["input_estimate"] + probe["minimum_output"] - allowed
                assert gap > 0
                row["denied"] = dict(available=allowed, estimated_input=probe["input_estimate"],
                                     minimum_output=probe["minimum_output"], missing=gap)
        results[case] = row
    return dict(model=plan["model"], source=plan["sources"]["after"], modules=plan["modules"],
                prior=sha(PREVIOUS / "evidence.json"), frozen=sha(WORK / "frozen.json"),
                replacement=sha(EXTRA / "frozen.json"), driver=plan["driver"], worker=plan["worker"],
                extra_driver=sha(HERE / "replacement.py"), interrupted=interrupted(), samples=results)


def check(data):
    assert data["model"] == PAST["model"] and data["prior"] == sha(PREVIOUS / "evidence.json")
    assert data["driver"] == sha(HERE / "trial.py") and data["extra_driver"] == sha(HERE / "replacement.py")
    assert tuple(data["samples"]) == CASES
    for name, rows in (("previous", PAST["samples"]), ("current", data["samples"])):
        for case, row in rows.items():
            assert row["initial"] == PAST["samples"][case]["initial"]
            assert row["calls"] == len(row["usage"]) <= LIMITS["max_requests"]
            assert row["raw"] == row["input"] + row["output"] == sum(row["phase_used"].values())
            assert row["input"] == sum(r[0] for r in row["usage"]) and row["output"] == sum(r[1] for r in row["usage"])
            assert row["remaining"] == max(0, LIMITS["max_run_tokens"] - row["raw"])
            assert ("recheck" in row) == (case == "wind")
            for key in ("audit", "recheck") if case == "wind" else ("audit",):
                trials = row[key]["rows"]
                assert set(trials) == {d + "/" + r for d in ("mobile", "desktop") for r in SUITE[case]}
                for route, (n, total, ok) in trials.items():
                    assert 0 <= n <= total == sum(len(s["state"]) for s in SUITE[case][route.split("/")[1]])
                    assert not ok or n == total
                assert row[key]["ok"] == all(r[2] for r in trials.values())
            if name == "current":
                assert all(row[k] == v for k, v in milestones(row["actions"]).items())
                assert len(row["requests"]) == row["calls"]
                for phase, tokens in row["phase_used"].items():
                    assert tokens == sum(u[0] + u[1] for u, q in zip(row["usage"], row["requests"], strict=True)
                                         if q["phase"] == phase)
                assert len(row["transfers"]) <= 1
                for i in row["transfers"]:
                    assert row["requests"][i - 1]["phase"] == "verify"
                if row["stop"] == "build_budget":
                    d = row["denied"]
                    assert d["missing"] == d["estimated_input"] + d["minimum_output"] - d["available"] > 0
            print(name, case, row["status"], row["stop"], row["raw"], row.get("first_play"), row["trial_checks"],
                  row["audit"]["ok"], row.get("denied", {}))
        totals = {k: sum(r[k] for r in rows.values()) for k in ("raw", "input", "output", "calls", "verified", "seconds")}
        totals.update({k: sum(r["phase_used"][k] for r in rows.values()) for k in ("build", "verify", "repair")})
        totals.update(cached=sum(u[2] or 0 for row in rows.values() for u in row["usage"]),
                      audit=sum(r["audit"]["ok"] for r in rows.values()),
                      routes=sum(k[2] for r in rows.values() for k in r["audit"]["rows"].values()))
        print(name, totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Rebuild in disposable copies and compare or publish once")
    args = parser.parse_args()
    path = HERE / "evidence.json"
    result = asyncio.run(collect()) if args.collect else read(path)
    check(result)
    if args.collect:
        if path.exists():
            assert result == read(path)
        else:
            save(path, result)
