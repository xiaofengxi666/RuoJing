"""Run the actual bounded search against deterministic turn games without a browser or model."""
import argparse
import hashlib
import itertools
import json
import random
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE), str(ROOT / "core")]

from search_control import search_mode
from ruojing import play_lab_search, turn_order
from ruojing.play_lab_search import Trace, achieved, next_route, reward
from ruojing.playtesting import PlayScenario, PlayStep

EMPTY_MODEL = SimpleNamespace(nodes=[], links=[])
BUDGET = 4
SEED = 20261215
MODES = ("base", "adjacent", "current")


@dataclass(frozen=True)
class Rules:
    turns: int
    maximum: int
    start: int
    cost: int
    restore: int
    resource: str
    metric: str
    value: str


PROFILES = {
    "cloud": Rules(5, 2, 1, 1, 1, "fuel", "sent", "current"),
    "short": Rules(4, 3, 1, 1, 1, "energy", "points", "payout"),
    "empty": Rules(5, 3, 0, 1, 2, "stamina", "score", "offer"),
    "craft": Rules(6, 4, 2, 2, 2, "mana", "stars", "reward"),
    "unequal": Rules(6, 5, 3, 2, 1, "supplies", "delivered", "current"),
    "larger": Rules(7, 5, 2, 1, 2, "fuel", "deliveries", "payout"),
}


def seed(moves):
    def press(key):
        return PlayStep(action="key", key=key, label=key, duration_ms=90)

    return PlayScenario(name="初始路线", seed=123, steps=[press("Enter"), *(
        press("KeyB" if move == "1" else "Space") for move in moves)])


def play(scenario, game, offers):
    """Private rules are used only for transitions and the final evaluation."""
    available, earned = game.start, 0
    states = [dict(phase="home")]
    for i, action in enumerate(scenario.steps[1:]):
        if i >= game.turns:
            return Trace(scenario, {}, states, "after end")
        states.append(dict(phase="play", turn=i, **{game.resource: available, game.metric: earned, game.value: offers[i]}))
        if action.key == "KeyB":
            if available < game.cost:
                return Trace(scenario, {}, states, "insufficient resources")
            available -= game.cost
            earned += offers[i]
        elif action.key == "Space":
            available = min(game.maximum, available + game.restore)
        else:
            return Trace(scenario, {}, states, "unknown input")
    if len(scenario.steps) != game.turns + 1 or scenario.steps[0].key != "Enter":
        return Trace(scenario, {}, states, "incomplete")
    states.append(dict(phase="end", **{game.resource: available, game.metric: earned}))
    return Trace(scenario, {}, states, None)


def run(start, game, offers):
    metric = reward(start.final)
    assert metric == game.metric
    traces = [start]
    while len(traces) < BUDGET - 1:
        plan = next_route(traces, "score", metric, EMPTY_MODEL)
        if not plan:
            break
        traces.append(play(plan, game, offers))
    improvements = [item for item in traces[1:] if achieved(item, "score", metric, start)]
    winner = max(improvements, key=lambda t: t.final[metric], default=None)
    if winner:
        replay = play(winner.scenario, game, offers)
        assert replay.states == winner.states and not replay.problem
    return dict(improved=winner is not None, best=(winner or start).final[metric],
                attempts=len(traces) - 1, invalid=sum(bool(t.problem) for t in traces[1:]),
                pages=len(traces) + bool(winner))


def study(holdout=False):
    sample_seed = 20261216 if holdout else SEED
    rng = random.Random(sample_seed)
    data = {}
    # New combinations of turn count, cost, refill, capacity and field names.
    # Board values are generated before running any of the three policies.
    extra = {
        "tight": Rules(6, 3, 1, 1, 2, "energy", "score", "current"),
        "stock": Rules(7, 7, 4, 3, 2, "inventory", "points", "price"),
        "uneven": Rules(7, 4, 2, 2, 3, "fuel", "points", "reward"),
        "delayed": Rules(6, 6, 0, 2, 3, "crystals", "stars", "batch"),
        "limited": Rules(5, 1, 1, 1, 1, "stamina", "score", "offer"),
        "unknown": Rules(8, 5, 1, 1, 1, "ink", "collected", "load"),
    }
    for name, game in (extra if holdout else PROFILES).items():
        if holdout:
            vectors = [tuple(rng.randint(1, 9) for _ in range(game.turns)) for _ in range(8)]
        else:
            vectors = ([(1, 5, 2, 4, 1)] if name == "cloud" else
                       [(1,) * game.turns, *[tuple(rng.randint(1, 7) for _ in range(game.turns)) for _ in range(8)]])
        trials = []
        for offers in vectors:
            starts = {}
            for keys in itertools.product("12", repeat=game.turns):
                moves = "".join(keys)
                trace = play(seed(moves), game, offers)
                if not trace.problem:
                    starts[moves] = trace
            high = max(t.final[game.metric] for t in starts.values())
            # The solver never receives the legal set, score ceiling, or unseen action names.
            for moves, trace in starts.items():
                if trace.final[game.metric] < high:
                    trials.append((offers, moves, trace, high))
        data[name] = dict(rules=asdict(game), vectors=vectors, starts=len(trials), methods={})
        paired = {}
        for mode in MODES:
            totals = dict(improved=0, optimal=0, attempts=0, invalid=0, pages=0)
            with search_mode(mode):
                for offers, moves, trace, high in trials:
                    result = run(trace, game, offers)
                    paired.setdefault((offers, moves), {})[mode] = result["best"]
                    totals["optimal"] += result["best"] == high
                    for key in ("improved", "attempts", "invalid", "pages"):
                        totals[key] += result[key]
                    assert result["pages"] <= BUDGET
                    if name == "cloud":
                        data[name].setdefault("routes", {}).setdefault(moves, {})[mode] = result
            data[name]["methods"][mode] = totals
        differences = [pair["current"] - pair["base"] for pair in paired.values()]
        assert len(differences) == len(trials)
        data[name]["vs_base"] = dict(better=sum(x > 0 for x in differences), tied=differences.count(0),
                                     worse=sum(x < 0 for x in differences))
        print(name, len(trials), [data[name]["methods"][m]["improved"] for m in MODES], flush=True)
    sources = [Path(mod.__file__) for mod in (play_lab_search, turn_order)]
    return dict(scope="Deterministic state simulation. No browser, external model, or human judgments.",
                seed=sample_seed, holdout=holdout, budget=BUDGET, methods=MODES, profiles=data,
                source_sha256={f.name: hashlib.sha256(f.read_bytes()).hexdigest() for f in sources})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    if not __debug__ or args.output.exists():
        parser.error("enable assertions and choose a new output file")
    results = study(args.holdout)
    with args.output.open("x", encoding="utf8") as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
        f.write("\n")
