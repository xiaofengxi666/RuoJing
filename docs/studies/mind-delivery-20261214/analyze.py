"""Recompute the study from the public, redacted JSON. Python 3.10+, standard library only."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from math import comb, isfinite
from pathlib import Path
from random import Random
import re
from statistics import fmean, median

HERE = Path(__file__).resolve().parent
BOOK = HERE / "cases.json"
POLICY = HERE / "visual-protocol.json"
SPEC = json.loads(POLICY.read_bytes())
DESIGN = json.loads(BOOK.read_bytes())
QUESTIONS = DESIGN["cases"]
PLAN = [key + str(i) for i in range(1, DESIGN["rounds"] + 1) for key in QUESTIONS]
ARMS = ("mind", "codex")
WIDTHS = (1440, 390, 320)
DIMS = SPEC["dimensions"]
METRICS = ("requests", "pages", "seconds", "first_play_tokens", "prompt_tokens", "completion_tokens", "tokens")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def targets(name):
    return {f"{width}-{i}" for width in WIDTHS for i in range(len(QUESTIONS[name[:-1]]["paths"]))}


def is_hash(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def complete(game):
    return game["status"] == "completed" and not game.get("blocked")


def checks(data, partial, *, arms=ARMS, series="R17", missing_votes=()):
    """Validate the denominators and mapping, without needing the private project archives."""
    if not __debug__:
        raise RuntimeError("Use normal Python without -O so evidence checks run")
    assert data["cases"] == digest(BOOK) and data["visual"] == digest(POLICY)
    assert set(data["conditions"]) == set(arms)
    assert SPEC["weights"] == [1] * len(DIMS)
    for cfg in data["conditions"].values():
        assert cfg["cases_sha"] == data["cases"] and cfg["model"] == SPEC["model"]
        assert cfg["limits"] == DESIGN["limits"]
    assert len({cfg["temperature"] for cfg in data["conditions"].values()}) == 1
    trials = data["trials"]
    assert set(trials) <= set(PLAN)
    if not partial:
        assert set(trials) == set(PLAN), "A planned task is missing"
    found = set()
    for name, pair in trials.items():
        assert set(pair) <= {*arms, "votes"}
        for arm in arms:
            if arm not in pair and partial:
                continue
            row = pair[arm]
            assert is_hash(row["receipt"]) and is_hash(row["revision"])
            assert row["receipt"] not in found
            found.add(row["receipt"])
            assert row["provider_complete"] is complete(row)
            if arm != "codex" and complete(row):
                assert len(row["gates"]) >= 11 and set(row["gates"].values()) == {"passed"}
            for metric in METRICS:
                number = value(row, metric)
                if number is not None:
                    assert type(number) in (float, int) and isfinite(number) and number >= 0
            for group in ("routes", "timing"):
                required = row["playable_entry"] and (group == "routes" or "times" in QUESTIONS[name[:-1]])
                routes = row.get(group, {})
                assert set(routes) <= (targets(name) if required else set())
                if not partial and required:
                    assert set(routes) == targets(name), (name, arm, group, "missing route")
                for key, route in routes.items():
                    assert is_hash(route["sha"]) and route["sha"] not in found
                    found.add(route["sha"])
                    assert route["passed"] is (not route["failed"])
                    if route["passed"]:
                        choices = QUESTIONS[name[:-1]]["paths"]
                        first = int(key.split("-")[1])
                        assert route["matched"] == [choices[(first + i) % len(choices)][1:] for i in (0, 1)]
                        assert not route["disconnected"]
        votes = pair["votes"]
        assert len(votes) <= 2
        if not partial and name not in missing_votes and all(pair[a]["playable_entry"] for a in arms):
            assert len(votes) == 2, (name, "missing review")
        expected = sorted(arms, key=lambda a: sha256(f"{series}/{name}/{a}".encode()).hexdigest())
        orders = []
        for vote in votes:
            assert all(a in pair for a in arms) and set(vote["scores"]) == set(arms)
            assert is_hash(vote["sha"]) and vote["sha"] not in found
            found.add(vote["sha"])
            assert vote["order"] in [expected, expected[::-1]] and vote["order"] not in orders
            orders.append(vote["order"])
            for score in vote["scores"].values():
                assert set(score) == {*DIMS, "evidence"} and len(score["evidence"]) == 2
                assert all(type(score[k]) is int and 1 <= score[k] <= 10 for k in DIMS)


def value(row, metric):
    if metric == "tokens":
        return (sum(row["usage"].get(k, 0) for k in ("prompt_tokens", "completion_tokens"))
                if row.get("usage") else None)
    if metric.endswith("_tokens") and metric != "first_play_tokens":
        return (row.get("usage") or {}).get(metric)
    return row.get(metric)


def rnd(val):
    return round(val, 4) if val is not None else None


def mean(numbers):
    nums = list(numbers)
    return rnd(fmean(nums)) if nums else None


def describe(nums):
    sample = [n for n in nums if n is not None]
    if not sample:
        return dict(n=0)
    return dict(n=len(sample), total=rnd(sum(sample)), mean=mean(sample), median=rnd(median(sample)),
                min=min(sample), max=max(sample))


def sign(x):
    return "win" if x > 0 else "loss" if x < 0 else "tie"


def count_signs(values):
    counts = Counter(sign(x) for x in values)
    return {k: counts[k] for k in ("win", "tie", "loss")}


def uncertainty(differences):
    """Resample whole question clusters, not screenshots, paths, votes or repeated games."""
    groups = defaultdict(list)
    for name, delta in differences.items():
        groups[name[:-1]].append(delta)
    by_question = {k: mean(v) for k, v in groups.items()}
    means = [fmean(v) for v in groups.values()]
    out = dict(pairs=len(differences), questions=len(groups), average_pair_delta=mean(differences.values()),
               equal_question_delta=mean(means), by_question=by_question, question_signs=count_signs(means))
    if len(groups) >= 2:
        rng = Random(20261214)
        n = len(means)
        draws = sorted(sum(rng.choices(means, k=n))/n for _ in range(20000))
        out["cluster_bootstrap_95"] = [rnd(draws[500]), rnd(draws[19499])]
        out["leave_one_question_out"] = [rnd((sum(means)-v)/(n-1)) for v in means]
        positive, negative = sum(x > 0 for x in means), sum(x < 0 for x in means)
        m = positive + negative
        out["descriptive_two_sided_sign_p"] = rnd(min(1, 2*sum(comb(m, k) for k in range(min(positive, negative)+1))/2**m))
    return out


def passed(name, game, *, width=None, controls=False):
    use_timing = controls and "times" in QUESTIONS[name[:-1]]
    routes = game.get("timing" if use_timing else "routes", {})
    keys = [key for key in targets(name) if not width or key.startswith(str(width)+"-")]
    return all(routes.get(key, {}).get("passed") is True for key in keys)


def layout_problem(game, what, width=None):
    return any(route[what] for key, route in game.get("routes", {}).items()
               if (key.startswith(str(width)+"-") if width else not key.startswith("1440-")))


def per_arm(games, arm):
    rows = list(games.values())
    routes = [r for g in rows for r in g.get("routes", {}).values()]
    prior = [item for route in routes for item in route["previous"]]
    timed = [r for g in rows for r in g.get("timing", {}).values()]
    playable = {n: g for n, g in games.items() if set(g.get("routes", {})) == targets(n)}
    qualifying = [n for n, g in games.items() if passed(n, g)]
    out = dict(n=len(games), completed=sum(complete(g) for g in rows),
               unsuccessful={n: g["blocked"] or g["status"] for n, g in games.items() if not complete(g)},
               tested=len(playable), correct=len(qualifying),
               completed_and_correct=sum(complete(games[n]) for n in qualifying),
               all_correct_with_timing_control=sum(passed(n, g, controls=True) for n, g in games.items()),
               sizes={w: sum(passed(n, g, width=w) for n, g in games.items()) for w in WIDTHS},
               routes=len(routes), passed_routes=sum(r["passed"] for r in routes),
               first_attempt_passed=sum((r["previous"] or [r])[0]["passed"] for r in routes),
               failed_routes={n: {k: r["failed"] for k, r in g["routes"].items() if not r["passed"]}
                              for n, g in playable.items() if n not in qualifying},
               disconnected=sum(r["disconnected"] for r in routes), previous_attempts=len(prior),
               previous_disconnects=sum(t["disconnect"] for t in prior),
               active_late_over_320=sum(r["max_late_ms"] > 320 for r in routes),
               no_capture=dict(n=len(timed), passed=sum(r["passed"] for r in timed),
                               late_ms=describe(r["max_late_ms"] for r in timed)),
               cost={key: describe(value(g, key) for g in rows) for key in METRICS})
    out["touch_issues"] = {
        field: {str(width or "either"): [n for n, g in playable.items() if layout_problem(g, field, width)]
                for width in (390, 320, None)}
        for field in ("small_action", "short_target", "clip", "overflow")
    }
    if arm == "mind":
        out["process"] = dict(
            active=sum(g.get("mind_active", False) for g in rows),
            templates=[k for k, g in games.items() if g.get("starter")],
            stage_budget=[k for k, g in games.items() if g.get("stage_budget")],
            maker_image=sum(g.get("maker_saw_image", False) for g in rows),
            preview=sum(bool(g.get("preview")) for g in rows),
            preview_success=sum(bool(g.get("preview", {}).get("ok")) for g in rows),
            shortcut=sum(bool(g.get("delivery")) for g in rows),
            idle=sum(any(r["idle"] for step in g.get("delivery", []) for r in step["routes"]) for g in rows),
            polish=dict(Counter(g.get("polish", {}).get("reason", "none") for g in rows)),
            adopted=[n for n, g in games.items() if (g.get("polish") or {}).get("status") == "adopted"])
    return out


def score(vote, arm):
    return sum(vote["scores"][arm][k] for k in DIMS)


def votes_for(row, arms=ARMS):
    return [score(v, arms[0]) - score(v, arms[1]) for v in row["votes"]]


def visuals(pairs, arms=ARMS):
    eligible = {name: pair for name, pair in pairs.items() if len(pair["votes"]) == 2}
    votes = [v for row in eligible.values() for v in row["votes"]]
    gap = {name: fmean(votes_for(row, arms)) for name, row in eligible.items()}
    observed = {arm: {key: mean(v["scores"][arm][key] for v in votes) for key in DIMS} for arm in arms}
    counts = Counter()
    for row in eligible.values():
        a, b = votes_for(row, arms)
        if sign(a) == sign(b):
            counts["double_" + sign(a)] += 1
        elif a * b < 0:
            counts["opposite"] += 1
        else:
            counts["one_tie"] += 1
    return dict(pairs=len(eligible), votes=len(votes), points={a: mean(score(v, a) for v in votes) for a in arms},
                items=observed, pair_result=count_signs(gap.values()), consistency=dict(counts),
                vote_result=count_signs(score(v, arms[0])-score(v, arms[1]) for v in votes),
                first_position=count_signs(score(v, v["order"][0])-score(v, v["order"][1]) for v in votes),
                difference=uncertainty(gap))


def side_cost(pairs, arms=ARMS):
    comparison = {}
    for key in METRICS:
        known = [pair for pair in pairs.values() if all(value(pair[arm], key) is not None for arm in arms)]
        numbers = {arm: [value(row[arm], key) for row in known] for arm in arms}
        comparison[key] = dict(n=len(known), **{a: describe(numbers[a]) for a in arms},
                               ratio_of_totals=rnd(sum(numbers[arms[0]])/sum(numbers[arms[1]])) if sum(numbers[arms[1]]) else None)
    return comparison


def paired_comparison(pairs, predicate, arms=ARMS):
    diffs = {n: int(predicate(n, row[arms[0]]))-int(predicate(n, row[arms[1]])) for n, row in pairs.items()}
    return dict(result=count_signs(diffs.values()), difference=uncertainty(diffs))


def analyze(data, *, partial=False):
    checks(data, partial)
    trials = data["trials"]
    by_arm = {a: per_arm({n: row[a] for n, row in trials.items() if a in row}, a) for a in ARMS}
    paired = {n: row for n, row in trials.items() if all(a in row for a in ARMS)}
    completed = {n: p for n, p in paired.items() if all(complete(p[a]) for a in ARMS)}
    tested = {n: p for n, p in paired.items() if all(set(p[a].get("routes", {})) == targets(n) for a in ARMS)}
    correct = {n: p for n, p in tested.items() if all(passed(n, p[a]) for a in ARMS)}
    active = {n: p for n, p in paired.items() if p["mind"].get("mind_active")}
    both = {n: p for n, p in correct.items() if n in completed}
    summaries = {}
    for case, spec in QUESTIONS.items():
        rows = {n: p for n, p in paired.items() if n[:-1] == case}
        reviews = [v for row in rows.values() if len(row["votes"]) == 2 for v in row["votes"]]
        summaries[case] = dict(title=spec["title"], n=len(rows), votes=len(reviews),
            **{a: dict(completed=sum(complete(p[a]) for p in rows.values()),
                       correct=sum(passed(n, p[a]) for n, p in rows.items()),
                       visual=mean(score(v, a) for v in reviews)) for a in ARMS},
            signs=count_signs(fmean(votes_for(p)) for p in rows.values() if len(p["votes"]) == 2))
    layout = {}
    for metric in ("small_action", "short_target", "clip", "overflow"):
        layout[metric] = paired_comparison(tested, lambda n, g: not layout_problem(g, metric))
    all_votes = [v for row in trials.values() for v in row["votes"]]
    return dict(
        scheduled=len(PLAN), paired=len(paired), dual_checked=len(tested), arms=by_arm,
        generation_ledger=data.get("generation_ledger"),
        by_question=summaries,
        votes={key: visuals(rows) for key, rows in [
            ("assigned", paired), ("used_mind", active), ("both_completed", completed), ("both_correct", correct),
            ("both_completed_correct", both),
            ("used_mind_completed_correct", {n: p for n, p in both.items() if n in active}),
        ]},
        routes=paired_comparison(tested, passed), layout=layout, costs=side_cost(paired),
        completed_costs=side_cost(completed),
        judge_budget=dict(votes=len(all_votes), total_tokens=sum(sum(v["usage"].values()) for v in all_votes)),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=HERE / "evidence.json")
    parser.add_argument("--allow-partial", action="store_true", help="Diagnostic mode only")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    result = analyze(json.loads(args.input.read_bytes()), partial=args.allow_partial)
    summary = json.dumps(result, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    if args.output:
        args.output.write_text(summary, encoding="utf-8")
    if args.verify:
        assert json.loads(args.verify.read_bytes()) == json.loads(summary), "Published results differ from the evidence"
    for arm, data in result["arms"].items():
        print(arm, data["completed"], "/", data["n"], "completed,", data["correct"], "/", data["tested"],
              "fully playable,", data["passed_routes"], "/", data["routes"], "routes")
    for group, data in result["votes"].items():
        print(group, data["pairs"], data["points"], data["pair_result"],
              data["difference"].get("cluster_bootstrap_95"))
