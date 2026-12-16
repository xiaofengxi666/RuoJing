"""Windgate study. Local, deterministic proposal queues and shared counterexamples."""
from itertools import permutations, product
import json

BASE = ((3, 1, 0), (2, 2, 2), (1, 1, 3))
PAIRS = ("12", "13", "23")
FANS = {"1": (2, 1, 0), "2": (1, 2, 1), "3": (0, 1, 2)}
MAIN = ("12", "13", "23")
RECOVER = ("12", "12", "23")
FIXED = {pair: (pair,) * 3 for pair in PAIRS}
ORDERS = tuple(permutations(range(3)))


def play(waves, route, shield=3):
    """One state per gate opening. Never send actions after a terminal state."""
    diverted, states = 0, []
    for number, (wave, pair) in enumerate(zip(waves, route), 1):
        pressure = [sum(FANS[key][i] for key in pair) for i in range(3)]
        saved = sum(min(a, b) for a, b in zip(wave, pressure))
        diverted += saved
        shield = max(0, shield + saved - sum(wave))
        phase = "lost" if not shield else "won" if number == 3 else "playing"
        states.append(dict(wave=number, phase=phase, shield=shield, diverted=diverted))
        if phase != "playing":
            break
    return states


def rules(goal):
    def original(w):
        trace = play(w, MAIN)
        return (trace[-1]["phase"] == "won" and trace[1]["diverted"] == 10
                and trace[-1]["diverted"] == 15)

    def recovery(w):
        last = play(w, RECOVER)[-1]
        return last["phase"] == "won" and last["diverted"] >= 14

    def opening(w):
        return (sum(w[0]) >= 3 and all(play(w, [pair])[0]["shield"] > 0 for pair in PAIRS)
                and (goal != "keep_opening" or w[0] == BASE[0]))

    def challenge(w, route):
        last = play(w, route)[-1]
        return last["phase"] == "lost" or (goal == "perfect" and last["diverted"] < 15)

    return {"original": original, "recovery": recovery, "opening": opening,
            **{"fixed_" + p: lambda w, r=r: challenge(w, r) for p, r in FIXED.items()}}


def pool():
    # Redistribute each lane's original total. Each cell remains in [0, 3].
    choices = [[col for col in product(range(4), repeat=3) if sum(col) == sum(src)]
               for src in zip(*BASE)]
    return [tuple(zip(*cols)) for cols in product(*choices)]


def order_key(w, priority):
    changes = [sum(abs(a - b) for a, b in zip(w[i], BASE[i])) for i in range(3)]
    return sum(changes), tuple(changes[i] for i in priority), w


def search(options, tests, priority, *, share=False, stop=False, workers=3):
    # Three designers take turns protecting a wave. Each proposes the smallest
    # change left in its queue. Even the control shares candidate deduplication.
    queues = [iter(sorted(options, key=lambda w: order_key(w, priority[i:] + priority[:i])))
              for i in range(workers)]
    seen, learned, events = set(), [], []
    checks = reviews = 0
    while len(seen) < len(options):
        for i, queue in enumerate(queues):
            for w in queue:
                if w in seen:
                    continue
                seen.add(w)
                # Known failed tests are executable replay predicates, not prose.
                # Count all prefilter work and reuse a pass within the same proposal.
                for key in learned:
                    checks += 1
                    if not tests[key](w):
                        break
                else:
                    reviews += 1
                    failures = []
                    for key, test in tests.items():
                        if key in learned:
                            continue
                        checks += 1
                        if not test(w):
                            failures.append(key)
                            if stop:
                                break
                    if share:
                        learned.extend(failures)
                        events.append(dict(protect=priority[i] + 1, waves=w, failed=failures))
                    if not failures:
                        return dict(chosen=w, seen=len(seen), reviews=reviews, checks=checks, events=events)
                    break
    return dict(chosen=None, seen=len(seen), reviews=reviews, checks=checks, events=events)


def study():
    options = pool()
    results = {}
    for goal in ("switch", "perfect", "keep_opening"):
        tests = rules(goal)
        legal = [w for w in options if all(test(w) for test in tests.values())]
        comparisons = []
        for priority in ORDERS:
            runs = {
                "single": search(options, tests, priority, stop=True, workers=1),
                "single_adaptive": search(options, tests, priority, share=True, workers=1),
                "round_robin": search(options, tests, priority, stop=True),
                "independent": search(options, tests, priority),
                "shared": search(options, tests, priority, share=True),
            }
            for run in runs.values():
                assert (run["chosen"] in legal if legal else run["chosen"] is None)
            assert all(run["chosen"] == runs["shared"]["chosen"] for run in runs.values())
            comparisons.append(dict(priority=priority, **runs))
        results[goal] = dict(legal=len(legal), comparisons=comparisons)
    picked = results["switch"]["comparisons"][0]["shared"]["chosen"]
    assert len(options) == 1440 and results["switch"]["legal"] == 1
    assert results["perfect"]["comparisons"][0]["shared"]["chosen"] == BASE
    assert results["keep_opening"]["legal"] == 0
    variants = {}
    for name, w, limit in [("base", BASE, 3), ("shield", BASE, 2), ("waves", picked, 3)]:
        wins = ["-".join(r) for r in product(PAIRS, repeat=3) if play(w, r, limit)[-1]["phase"] == "won"]
        variants[name] = dict(waves=w, shield=limit, wins=wins)
    return dict(domain=len(options), variants=variants, goals=results)


if __name__ == "__main__":
    data = study()
    print(json.dumps(data["variants"], indent=2))
    for goal, result in data["goals"].items():
        print(goal, result["legal"], [(r["independent"]["reviews"], r["shared"]["reviews"],
              r["independent"]["checks"], r["shared"]["checks"], r["single"]["checks"]) for r in result["comparisons"]])
        print(result["comparisons"][0]["shared"]["events"])
