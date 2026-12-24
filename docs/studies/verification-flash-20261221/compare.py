"""Compare two sets of four first attempts. Never calls a model or changes any saved game."""
import argparse
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from run import CASES, CHANGED, OLD, PRIOR, WORK, read, save, sha, validate
import analyze as original

PAST = read(PRIOR / "evidence.json")
LIMIT = original.BOOK["limits"]
SUITE = original.SUITE


def sample(job):
    from ruojing.playtest_assets import source_revision

    case = job["case"]
    folder = WORK / "runs" / case / "after"
    assert sha(folder / "job.json") == read(folder / "attempt.json")["job"] == job["sha256"]
    g = read(folder / "generation.json")
    spec = read(folder / "job.json")
    assert (g["case"], g["arm"], g["profile"]) == (case, "after", original.BOOK["cases"][case]["profile"])
    assert all(spec[k] == v for k, v in LIMIT.items()) and g["model"] == spec["model"] == PAST["model"]
    game = (folder / g["game"]).resolve()
    assert game.is_relative_to(folder) and source_revision(game) == g["final"]
    assert g["initial"] == PAST["samples"][case + "/after"]["initial"]
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    task, = run["tasks"]
    assert run["prompt"] == spec["prompt"] == original.BOOK["cases"][case]["task"] + original.BOOK["common"]
    assert run["status"] == g["status"] and g["budget"] == LIMIT["max_run_tokens"]
    assert task["termination_reason"] == g["termination"] == "build_budget"
    assert task["error"].startswith("验证阶段额度不足")
    budget = run["token_budget"]
    assert (budget["limit"], budget["verification_reserve"], budget["repair_reserve"]) == (200000, 40000, 30000)
    assert budget["reserved"] == 0 and not budget.get("cost_weighted")
    assert not budget["blocked"] and not budget["unknown_requests"] and not budget["estimated_tokens"]
    assert g["calls"] == g["responses"] <= LIMIT["max_requests"] and g["usage_complete"]
    raw = original.lines(folder / "requests.jsonl")
    inputs = [r for r in raw if r["event"] == "request"]
    responses = [r for r in raw if r["event"] == "response"]
    usage = [r for r in raw if r["event"] == "usage"]
    numbers = list(range(1, g["calls"] + 1))
    assert [r["number"] for r in inputs] == [r["number"] for r in responses] == numbers
    assert [r["request_number"] for r in usage] == numbers
    assert all(r["network_attempts"] == 1 and r["status"] == "completed" for r in usage)
    assert all(sum(r[k] for r in usage) == v for k, v in g["usage"].items())
    assert sum(g["usage"].values()) == budget["used"] == sum(budget["phase_used"].values())
    parent = OLD / "runs" / case / "after"
    first = next(r for r in original.lines(parent / "requests.jsonl") if r["event"] == "request")
    assert inputs[0] == first
    log, = (game.parent / "runtime/rollouts").glob("*/*.jsonl")
    ledger = read(log.parent / "budget.json")["data"]
    entries = ledger["entries"]
    assert len(entries) == len(usage) and all(row["status"] == "completed" for row in entries)
    for field in ("prompt_tokens", "completion_tokens", "cached_tokens"):
        assert [r[field] for r in entries] == [r[field] for r in usage]
    for phase, tokens in budget["phase_used"].items():
        assert tokens == sum(r["prompt_tokens"] + r["completion_tokens"] for r in entries if r["phase"] == phase)
    receipts = [row["data"] for row in original.lines(log) if row["type"] == "tool.completed"]
    scripts, html, plays, reviews = [], [], [], []
    for item in receipts:
        turn = item["key"].partition(":")[0]
        fn = item["call"]
        if fn["name"] == "review_playtest":
            reviews.append(dict(turn=int(turn) if turn.isdigit() else None, ok=item["ok"],
                                error_code=item.get("error_code")))
        if not turn.isdigit():
            continue
        if fn["name"] == "play_game":
            plays.append([int(turn), item["ok"]])
        if item["ok"] and fn["name"] in ("write_file", "edit_file", "patch_files"):
            args = json.loads(fn["arguments"])
            for target in args.get("files", [args]):
                if target.get("path") == "index.html":
                    html.append(int(turn))
                if target.get("path") == "src/main.js":
                    scripts.append(int(turn))
    diag = task["diagnostics"]
    trial = task.get("playtests", [])
    assert all(task["engine_checks"][k]["ok"] and task["engine_checks"][k]["revision"] == g["final"]
               for k in ("validate", "run"))
    assert all(p["revision"] == g["final"] and not p.get("visual_review") for p in trial)
    # A completed tool invocation does not establish that a usable review was saved.
    if case == "stamp":
        receipt, = [r for r in receipts if r["call"]["name"] == "review_playtest"]
        assert receipt["ok"] and "视觉评审响应不完整" in receipt["text"]
        last = entries[-1]
        assert json.loads(last["session"])[-1] == "tool" and inputs[-1]["images"]
        assert last["reply"]["finish_reason"] == "length" and not last["reply"]["content"]
        assert last["completion_tokens"] == last["output_limit"] == 4000
    else:
        assert not reviews
    result = dict(status=g["status"], stop=run.get("pause_reason") or g["termination"], verified=g["accepted"],
                  initial=g["initial"], final=g["final"], profile=g["profile"], first_input=usage[0]["prompt_tokens"],
                  calls=g["calls"], seconds=g["seconds"], first_entry=min(html, default=None),
                  first_script=min(scripts, default=None), play_calls=plays, reviews=reviews,
                  preview=bool(diag.get("mind_preview")), phases=diag.get("budget_phases", []),
                  folded=diag.get("verification_files_folded", 0),
                  transfers=[i for i, entry in enumerate(entries, 1) if entry.get("verified_review")],
                  raw=budget["used"], remaining=budget["remaining"], phase_used=budget["phase_used"],
                  input=g["usage"]["prompt_tokens"], output=g["usage"]["completion_tokens"],
                  usage=[[r["prompt_tokens"], r["completion_tokens"], r.get("cached_tokens")] for r in usage],
                  call_phases=[e["phase"] for e in entries],
                  trial_checks=[[p["device"], p["ok"], len(p["checks"])] for p in trial],
                  audit=original.replay(case, "after", g["final"], "audit"))
    if case == "wind":
        result["recheck"] = original.replay(case, "after", g["final"], "recheck")
    return result


def collect():
    plan = validate()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    assert plan["prior"] == PAST["sources"]["after"] == source_hash(OLD / "after")
    assert plan["sources"]["after"] == source_hash(WORK / "after")
    old = read(OLD / "after/manifest.json")["files"]
    new = read(WORK / "after/manifest.json")["files"]
    assert old.keys() == new.keys()
    assert {path for path in old if old[path] != new[path]} == {"core/ruojing/" + f for f in CHANGED}
    for name, hashes in plan["modules"].items():
        path = "core/ruojing/" + name
        assert hashes == dict(before=old[path], after=new[path])
    return dict(model=plan["model"], baseline=sha(PRIOR / "evidence.json"), driver=plan["driver"],
                frozen=sha(WORK / "frozen.json"), prior=plan["prior"], source=plan["sources"]["after"],
                modules=plan["modules"], samples={j["case"]: sample(j) for j in plan["jobs"]})


def summarize(data):
    assert data["model"] == PAST["model"] and data["baseline"] == sha(PRIOR / "evidence.json")
    assert data["driver"] == sha(HERE / "run.py")
    assert data["prior"] == PAST["sources"]["after"] and tuple(data["modules"]) == CHANGED
    assert all(sha(PRIOR / path) == digest for path, digest in PAST["plan"].items())
    assert sha(PRIOR / "verify.py") == PAST["verifier"]
    assert tuple(data["samples"]) == CASES
    for name, group in [("prior", {k: PAST["samples"][k + "/after"] for k in CASES}),
                        ("current", data["samples"])]:
        rows = list(group.values())
        passed = []
        for case, row in group.items():
            assert row["initial"] == data["samples"][case]["initial"]
            assert row["profile"] == original.BOOK["cases"][case]["profile"]
            assert row["calls"] == len(row["usage"]) <= LIMIT["max_requests"]
            assert row["first_input"] == row["usage"][0][0] == data["samples"][case]["first_input"]
            assert row["raw"] == row["input"] + row["output"] == sum(row["phase_used"].values())
            assert row["input"] == sum(t[0] for t in row["usage"])
            assert row["output"] == sum(t[1] for t in row["usage"])
            assert row["remaining"] == max(0, LIMIT["max_run_tokens"] - row["raw"])
            if name == "current":
                assert len(row["call_phases"]) == row["calls"]
                for phase, tokens in row["phase_used"].items():
                    assert tokens == sum(t[0] + t[1] for t, p in zip(row["usage"], row["call_phases"]) if p == phase)
                assert len(row["transfers"]) <= 1 and all(row["call_phases"][i-1] == "verify" for i in row["transfers"])
            assert ("recheck" in row) == (case == "wind")
            for section in ("audit", "recheck") if case == "wind" else ("audit",):
                trials = row[section]["rows"]
                assert set(trials) == {d + "/" + r for d in ("desktop", "mobile") for r in SUITE[case]}
                for k, (n, total, ok) in trials.items():
                    assert 0 <= n <= total == sum(len(step["state"]) for step in SUITE[case][k.split("/")[1]])
                    assert not ok or n == total
                    if section == "audit":
                        passed.append(ok)
                assert all(x[2] for x in trials.values()) == row[section]["ok"]
            print(name, case, row["stop"], row["verified"], row["raw"], row["phase_used"],
                  "audit", sum(t[2] for t in row["audit"]["rows"].values()), "trial", row["trial_checks"])
        print(name, {k: sum(r[k] for r in rows) for k in ("raw", "input", "output", "calls", "verified")},
              "cached", sum(u[2] or 0 for r in rows for u in r["usage"]),
              "review transfers", sum(len(r.get("transfers", [])) for r in rows) if name == "current" else "n/a",
              "seconds", round(sum(r["seconds"] for r in rows), 2),
              "audit", sum(r["audit"]["ok"] for r in rows), f"routes {sum(passed)}/{len(passed)}",
              "with waits", sum(r.get("recheck", r["audit"])["ok"] for r in rows))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--collect", action="store_true", help="Recompute from local artifacts and compare or save once")
    args = parser.parse_args()
    path = HERE / "evidence.json"
    result = collect() if args.collect else read(path)
    summarize(result)
    if args.collect:
        if path.exists():
            assert read(path) == result
        else:
            save(path, result)
