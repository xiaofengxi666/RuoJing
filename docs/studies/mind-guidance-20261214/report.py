"""Offline analysis from the redacted records. Standard library only."""
import argparse
from collections import Counter
import json
from pathlib import Path
from statistics import fmean
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from generate import ARMS, CASES, NAMES, ORDER, PROTOCOL, SPEC, paired, read, sha
sys.path.insert(0, str((HERE / SPEC["source_cases"]).resolve().parent))
from analyze import (DIMS, checks, complete, is_hash, layout_problem, mean,
                     paired_comparison, passed, per_arm, score, side_cost, targets, uncertainty,
                     value, visuals, votes_for)


def validate(data, partial):
    assert __debug__
    fixed = data["design"]
    assert fixed["book"] == data["cases"] and fixed["assessments"] == data["visual"]
    assert fixed["protocol"] == sha(PROTOCOL.read_bytes())
    from generate import ORIGINAL_GENERATOR
    assert fixed["generator"] in {ORIGINAL_GENERATOR, sha((HERE / "generate.py").read_bytes())}
    assert data["preview"] == sha((HERE / "preview-protocol.json").read_bytes())
    assert fixed["order"] == [list(p) for p in ORDER]
    assert len(set(ORDER)) == len(ORDER) == 60
    assert all(is_hash(fixed[k]) for k in ("source", "protocol", "generator", "browser"))
    for arm in ARMS:
        condition = data["conditions"][arm]
        assert condition["frozen"] == fixed["source"] and condition["game_mind_art_guidance"] is (arm == "guided")
        assert condition["temperature"] == SPEC["temperature"] and condition["model"] == SPEC["model"]
        assert condition["limits"] == SPEC["limits"]
    assert set(data["missing"]) <= set(data["trials"]) == set(data["early"])
    missing_final = {name for name, reasons in data["missing"].items() if reasons.get("review")}
    missing_early = {name for name, reasons in data["missing"].items() if reasons.get("early")}
    checks(data, partial, arms=ARMS, series="R18", missing_votes=missing_final)
    first = {**data, "trials": {n: {**p, "votes": data["early"][n]} for n, p in data["trials"].items()}}
    checks(first, partial, arms=ARMS, series="R18-early", missing_votes=missing_early)
    for name, pair in data["trials"].items():
        audited = []
        for arm in ARMS:
            if arm not in pair and partial:
                continue
            item = pair[arm]
            a = item["audit"]
            assert all(is_hash(a[k]) for k in ("first", "normalized", "tools", "shared_job", "scaffold",
                                             "prompts", "acceptance"))
            assert set(a["blocks"]) == {"brief", "game-art", "game-modeling"} and all(map(is_hash, a["blocks"].values()))
            assert len(a["gates"]) == 11 and len(a["tool_names"]) == 7
            assert a["guidance"] is (arm == "guided") and (a["removed_characters"] > 0) is a["guidance"]
            assert item["mind_active"] and item["start_kind"] == "original"
            assert a["limits"]["max_task_seconds"] == SPEC["limits"]["timeout"]
            assert a["limits"]["max_run_tokens"] == SPEC["limits"]["max_run_tokens"]
            assert not a["limits"]["budget_cost_weighted"]
            assert item["requests"] <= SPEC["limits"]["max_requests"]
            assert item["requests"] == sum(item["request_outcomes"].values())
            assert item["frames"]["distinct"] == sum(item["frames"]["sizes"].values()) == len(item["frames"]["hashes"])
            assert all(is_hash(h) for h in item["frames"]["hashes"] + item["preview_frames"])
            assert len(item["preview_frames"]) in (0, 3)
            assert item["frames"]["maker_requests"] <= item["maker_turns"]
            audited.append(a)
        if len(audited) == 2:
            paired(*audited)
            assert (name in missing_early) == any(not pair[arm]["preview_frames"] for arm in ARMS)
            if name in missing_early:
                assert not data["early"][name]
                assert data["missing"][name]["early"] == [a for a in ARMS if not pair[a]["preview_frames"]]
            if name in missing_final:
                assert not pair["votes"] and all(data["missing"][name]["review"].values())


def collect_counts(rows):
    images = [g["frames"] for g in rows]
    count = Counter()
    for group in images:
        count.update(group["sizes"])
    return dict(original_images=sum(n["distinct"] for n in images),
                received_in_at_least_one_request=sum(bool(n["distinct"]) for n in images),
                dimensions=dict(count),
                projects_by_size={d: sum(d in o["sizes"] for o in images) for d in sorted(count)},
                maker_subsequent_review=sum(g["review_seen"] for g in rows),
                preview_originals_received=sum(bool(g["preview_frames"]) and
                                               set(g["preview_frames"]) <= set(g["frames"]["hashes"]) for g in rows),
                eligible_previews=sum(bool(g["preview_frames"]) for g in rows),
                review_requests=sum(g["external_reviews"] for g in rows),
                incomplete_usage=sum(not g["usage_complete"] for g in rows),
                request_outcomes=dict(sum((Counter(g["request_outcomes"]) for g in rows), Counter())))


def dimension_changes(rows):
    return {k: uncertainty({n: fmean(v["scores"]["free"][k] - v["scores"]["guided"][k] for v in p["votes"])
                            for n, p in rows.items() if len(p["votes"]) == 2}) for k in DIMS}


def scoring_cost(sets):
    ballots = [vote for group in sets for vote in group]
    return dict(n=len(ballots), **{key: sum(v["usage"][key] for v in ballots)
                                  for key in ("prompt_tokens", "completion_tokens")})


def summary(data, partial):
    validate(data, partial)
    trials = data["trials"]
    pairs = {n: p for n, p in trials.items() if all(a in p for a in ARMS)}
    played = {n: p for n, p in pairs.items() if all(set(p[a].get("routes", {})) == targets(n) for a in ARMS)}
    accepted = {n: p for n, p in pairs.items() if all(complete(p[a]) for a in ARMS)}
    correct = {n: p for n, p in played.items() if all(passed(n, p[a]) for a in ARMS)}
    ready = {n: p for n, p in accepted.items() if n in correct}
    early = {n: {"votes": v} for n, v in data["early"].items() if len(v) == 2}
    groups = {"final": pairs, "early": early, "both_completed": accepted, "both_correct": correct,
              "completed_and_correct": ready, "final_on_early_subset": {n: pairs[n] for n in early}}
    by_arm = {}
    for arm in ARMS:
        games = {n: p[arm] for n, p in trials.items() if arm in p}
        by_arm[arm] = per_arm(games, "mind")
        by_arm[arm]["observed"] = collect_counts(list(games.values()))
    per_case = {}
    for key in CASES:
        part = {n: p for n, p in pairs.items() if n[:-1] == key}
        votes = [v for p in part.values() if len(p["votes"]) == 2 for v in p["votes"]]
        by_trial = {n: votes_for(p, ARMS) for n, p in part.items() if len(p["votes"]) == 2}
        per_case[key] = dict(n=len(part), title=CASES[key]["title"], deltas=by_trial,
                             **{a: dict(delivered=sum(complete(p[a]) for p in part.values()),
                                        correct=sum(passed(n, p[a]) for n, p in part.items()),
                                        points=mean(score(v, a) for v in votes)) for a in ARMS})
    scheduling = {a: {n: p for n, p in pairs.items() if (n, a) in ORDER[::2]} for a in ARMS}
    usage = {k: scoring_cost(v) for k, v in (
        ("final", [p["votes"] for p in pairs.values()]), ("early", data["early"].values()))}
    usage["failed_calls"] = sum(len(attempts) for groups in data["errors"].values() for attempts in groups.values())
    usage["reported_failed_calls"] = scoring_cost([[x for groups in data["errors"].values() for attempts in groups.values()
                                                    for x in attempts if x.get("usage")]])
    return dict(scheduled=len(NAMES), matched_first_requests=len(pairs), arms=by_arm, by_case=per_case,
                visual={key: visuals(subset, ARMS) for key, subset in groups.items()},
                by_dimension={key: dimension_changes(groups[key]) for key in ("early", "final")},
                by_generation_order={a + "_first": visuals(rows, ARMS) for a, rows in scheduling.items()},
                delivery=paired_comparison(pairs, lambda _, g: complete(g), ARMS),
                gameplay=paired_comparison(played, passed, ARMS),
                layout={k: paired_comparison(played, lambda n, g: not layout_problem(g, k), ARMS)
                        for k in ("small_action", "short_target", "clip", "overflow")},
                cost=side_cost(pairs, ARMS),
                generation_ledger=data.get("generation_ledger"),
                cost_difference={k: uncertainty({n: value(p["free"], k) - value(p["guided"], k)
                                                 for n, p in pairs.items() if all(value(p[a], k) is not None for a in ARMS)})
                                 for k in ("requests", "seconds", "tokens", "first_play_tokens")},
                review_usage=usage, missing=data["missing"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=HERE / "evidence.json")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--allow-partial", action="store_true")
    options = parser.parse_args()
    result = summary(read(options.input), options.allow_partial)
    if options.output:
        options.output.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n", "utf-8")
    if options.verify:
        assert read(options.verify) == result
    for a, entry in result["arms"].items():
        print(a, entry["n"], "accepted", entry["completed"], "correct", entry["correct"],
              "routes", entry["passed_routes"], "/", entry["routes"])
    for group in ("early", "final", "completed_and_correct"):
        row = result["visual"][group]
        print(group, row["pairs"], row["points"], row["pair_result"], row["difference"].get("cluster_bootstrap_95"))
