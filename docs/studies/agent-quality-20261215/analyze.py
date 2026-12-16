"""Offline recomputation. Python 3.11+, standard library only."""
import json
from collections import Counter
from itertools import product
from pathlib import Path
from statistics import mean

HERE = Path(__file__).resolve().parent
ORIGINAL = (1, 5, 2, 4, 1)


def deliver(actions, letters):
    fuel, total = 1, 0
    for key, reward in zip(actions, letters, strict=True):
        if key == "1":
            if not fuel:
                return None
            total += reward
            fuel -= 1
        else:
            fuel = min(2, fuel + 1)
    return total


def candidates(route, legal):
    single = []
    for i, key in enumerate(route):
        alt = route[:i] + ("2" if key == "1" else "1") + route[i+1:]
        if alt in legal:
            single.append(alt)
    # All rewards are positive. Spending less without changing any other
    # action cannot help. Reuse those slots for adjacent, unequal exchanges.
    paired = [p for p in single if p.count("1") > route.count("1")]
    for i in range(len(route)-1):
        alt = route[:i] + route[i:i+2][::-1] + route[i+2:]
        if alt != route and alt in legal:
            paired.append(alt)
    return single, paired[:len(single)]


def search():
    all_routes = ["".join(k) for k in product("12", repeat=5)]
    legal = [p for p in all_routes if deliver(p, ORIGINAL) is not None]
    pool = {p: candidates(p, legal) for p in legal}
    counts = Counter()
    for rewards in product(range(1, 6), repeat=5):
        scores = {p: deliver(p, rewards) for p in legal}
        best = max(scores.values())
        group = "observed" if rewards == ORIGINAL else "other"
        for path, score in scores.items():
            if score == best:
                continue
            counts[group, "starts"] += 1
            for method, options in enumerate(pool[path]):
                counts[group, method, "cost"] += len(options)
                if any(scores[p] > score for p in options):
                    counts[group, method, "improved"] += 1
                elif group == "observed":
                    print("No improvement", method, path, score)
    for group in ("observed", "other"):
        for method in (0, 1):
            print(group, ("single", "paired")[method], counts[group, method, "improved"],
                  "/", counts[group, "starts"], "legal candidates", counts[group, method, "cost"])
    print("12121", [(p, deliver(p, ORIGINAL)) for p in pool["12121"][1]])
    flat = (1, 1, 1, 1, 1)
    assert max(deliver(p, flat) for p in pool["22112"][1]) == deliver("22112", flat) == 2
    assert deliver("21211", flat) == 3
    return legal


def main():
    data = json.loads((HERE / "evidence.json").read_bytes())
    trials = list(data["trials"].values())
    scores = {}
    for side in ("mind", "codex"):
        values = [t[side] for t in trials]
        by_task = [list(map(mean, zip(*(v[side] for v in t["votes"]), strict=True))) for t in trials]
        scores[side] = list(map(sum, by_task))
        print(side, "visual", scores[side], mean(scores[side]), list(map(mean, zip(*by_task))))
        tokens = sum(v["prompt_tokens"] + v["completion_tokens"] for v in values)
        first = sum(v["first_play_tokens"] for v in values)
        print(side, "first / rest / total", first, tokens-first, tokens, "seconds",
              round(sum(v["seconds"] for v in values), 2), "requests", sum(v["requests"] for v in values))
        print(side, "accepted replays", sum(sum(v["replay_passes"]) for v in values))
        print(side, "session status", dict(Counter(v["status"] for v in values)))
        print(side, "first tram attempt (separate)", data["interrupted_tram"][side])
    diff = [a-b for a, b in zip(scores["mind"], scores["codex"], strict=True)]
    print("Paired difference", diff, "leave-one-out", [mean(diff[:i]+diff[i+1:]) for i in range(len(diff))])
    for group in ("original", "extra_input"):
        rows = [r for r in data["audio"]["rows"] if r["variant"] == group]
        assert {r["device"] for r in rows} == {"desktop", "mobile"}
        print("Audio", group, sum(r["passed"] for r in rows), "/", len(rows))
    frozen = json.loads((HERE / "frozen-audio.json").read_bytes())
    assert frozen["revision"] == data["audio"]["revision"]
    for series in (data["audio"], frozen):
        assert len(series["rows"]) == 4
        assert {(r["device"], r["variant"]) for r in series["rows"]} == set(
            product(("mobile", "desktop"), ("original", "extra_input")))
        for row in series["rows"]:
            assert row["passed"] == (row["variant"] == "extra_input") and row["main_checks"] == 14
            if row["passed"]:
                muted, restored = row["inputs"]
                assert muted["peaks"] == {"music": 0, "sfx": 0}
                assert all(restored["peaks"][bus] >= .001 for bus in ("music", "sfx"))
                assert (muted["before"], muted["after"]) == (restored["before"], restored["after"]) == (1, 2)
    frames = data["frames"]
    assert {(r["arm"], r["width"], r["action"]) for r in frames} == set(
        product(("mind", "codex"), (390, 1440), ("1", "2")))
    for r in frames:
        assert r["end"] == ("收集5片" if r["action"] == "2" else "收集4片")
        assert r["revision"] == data["trials"]["tram1"][r["arm"]]["revision"]
    for name, results in data["sweeps"].items():
        print(name, "terminal outcomes", results["expected"])
        for side in ("mind", "codex"):
            print(side, "sweep", sum(results["results"][f"{side}-{w}"]["passed"] for w in (390, 1440)))
    legal = search()
    assert Counter(f"送达{deliver(p, ORIGINAL)}封" for p in legal) == data["sweeps"]["cloud2"]["expected"]


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    main()
