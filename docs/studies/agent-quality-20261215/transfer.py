"""A stress test of search against fixed and history-dependent rules. No browser."""
import argparse
from collections import Counter
from contextlib import nullcontext
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import random
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[2] / "core")]
from simulate_search import EMPTY_MODEL, Trace, next_route, play_lab_search, search_mode, seed, turn_order
from ruojing.play_lab_search import achieved

SEED = 715311
KINDS = ("fixed", "after_spend", "streak", "variable_cost", "variable_restore")
METHODS = ("base", "budget", "unguarded", "two_rounds")


def simulate(plan, rules, kind):
    """The price list and transition rules only enter this scorekeeper."""
    maximum, tank, cost, restore, offers = rules
    if len(plan.steps) != len(offers)+1 or plan.steps[0].key != "Enter":
        return Trace(plan, {}, [], "wrong action count")
    points, run = 0, 0
    states = [dict(phase="home")]
    for n, step in enumerate(plan.steps[1:]):
        value = offers[n]
        if kind == "after_spend" and run:
            value = 10 - value
        states.append(dict(phase="play", turn=n+1, energy=tank, offer=value, score=points))
        if step.key == "KeyB":
            tank -= cost + int(kind == "variable_cost" and run >= 1)
            if tank < 0:
                return Trace(plan, {}, states, "unaffordable")
            points += value + (3 if run >= 1 and kind == "streak" else 0)
            run += 1
        elif step.key == "Space":
            tank = min(maximum, tank + restore + int(kind == "variable_restore" and n % 2 == 0))
            run = 0
        else:
            return Trace(plan, {}, states, "unsupported")
    states.append(dict(phase="end", energy=tank, score=points))
    return Trace(plan, {}, states, None)


def sample(sample_seed, size):
    rng = random.Random(sample_seed)
    for _ in range(size):
        maximum = rng.randint(2, 6)
        yield (maximum, rng.randint(0, maximum), rng.randint(1, maximum - 1), rng.randint(1, maximum),
               tuple(rng.randint(1, 9) for _ in range(rng.randint(5, 8))))


def moves(trace):
    return "".join({"KeyB": "1", "Space": "2"}.get(s.key, "?") for s in trace.scenario.steps[1:])


def solve(original, rules, kind):
    traces = [original]
    for _ in range(2):
        candidate = next_route(traces, "score", "score", EMPTY_MODEL)
        if candidate is None:
            break
        traces.append(simulate(candidate, rules, kind))
    wins = [t for t in traces[1:] if achieved(t, "score", "score", original)]
    winner = max(wins, key=lambda t:t.final["score"], default=original)
    if wins:
        replay = simulate(winner.scenario, rules, kind)
        assert not replay.problem and replay.states == winner.states and replay.keys == winner.keys
    return dict(best=winner.final["score"], path=moves(winner), attempts=len(traces)-1,
                improved=int(bool(wins)), invalid=sum(bool(t.problem) for t in traces), pages=len(traces)+bool(wins))


def compare(kind, boards):
    cases = []
    for i, board in enumerate(boards):
        inputs = ["".join(v) for v in product("12", repeat=len(board[-1]))]
        valid = [trace for v in inputs if not (trace := simulate(seed(v), board, kind)).problem]
        maximum = max(t.final["score"] for t in valid)
        cases.extend((i, t, maximum) for t in valid if t.final["score"] < maximum)

    results, totals = {}, {}
    for method in METHODS:
        methods = {"base": search_mode("base"), "budget": patch.object(turn_order, "_second_plan", return_value=None),
                   "unguarded": patch.object(turn_order, "_supported_plan", return_value=True), "two_rounds": nullcontext()}
        total = Counter()
        with methods[method]:
            for idx, original, maximum in cases:
                row = solve(original, boards[idx], kind)
                assert original.final["score"] <= row["best"] <= maximum and row["pages"] <= 4
                total.update({k: row[k] for k in ("improved", "invalid", "attempts", "pages", "best")})
                total["optimal"] += row["best"] == maximum
                results.setdefault((idx, moves(original)), {})[method] = row
        totals[method] = dict(total)
    comparisons = {}
    for earlier in METHODS[:-1]:
        outcomes = [v["two_rounds"]["best"] - v[earlier]["best"] for v in results.values()]
        regressions = [dict(board=i, start=start, best={k:(r["path"],r["best"]) for k,r in row.items()})
                       for (i,start), row in results.items() if row["two_rounds"]["best"] < row[earlier]["best"]]
        comparisons[earlier] = dict(better=sum(v>0 for v in outcomes), tied=outcomes.count(0),
                                    worse=sum(v<0 for v in outcomes), examples=regressions[:3])
    comparisons["unguarded_vs_budget"] = dict(worse=sum(row["unguarded"]["best"] < row["budget"]["best"]
                                                          for row in results.values()))
    print(kind, len(cases), [totals[m]["optimal"] for m in METHODS],
          [comparisons[m]["worse"] for m in METHODS[:2]], flush=True)
    return dict(starts=len(cases), methods=totals, vs=comparisons)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--confirm", action="store_true", help="fresh random boards for a fixed candidate")
    args = p.parse_args()
    if not __debug__ or args.output.exists():
        p.error("use a new output and keep assertions enabled")
    sample_seed = 6119633 if args.confirm else SEED
    boards = list(sample(sample_seed, 36 if args.confirm else 12))
    files = [Path(mod.__file__) for mod in (turn_order, play_lab_search)]
    data = dict(scope="Simulated states. No control labels, browser, model, or human preferences.",
                seed=sample_seed, confirm=args.confirm, rules=["cap","initial","cost","restore","offers"], boards=boards,
                files={f.name:sha256(f.read_bytes()).hexdigest() for f in files},
                profiles={kind: compare(kind, boards) for kind in KINDS})
    with args.output.open("x",encoding="utf8",newline="\n") as stream:
        stream.write(json.dumps(data,ensure_ascii=False,indent=2)+"\n")
