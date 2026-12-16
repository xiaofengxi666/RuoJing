"""Recount saved paired sweeps and their costs without importing the search policy."""
import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
DATA = HERE / "verified-v2"
DEVICES = ("desktop", "mobile")
ARMS = ("control", "search")
# The reward array is only used AFTER search. Costs differ between games.
BOARDS = {
    "cloud": ("12", (1, 5, 2, 4, 1), 1, 2, 1, 1),
    "new3": ("AD", (4, 1, 2, 5, 4), 2, 4, 2, 3),
    "new4": ("AD", (1, 4, 3, 1, 5), 2, 4, 2, 2),
    "focus14": ("AD", (3, 1, 2, 5, 4), 3, 4, 2, 2),
}
PREVIOUS = {
    "cloud": ("search-first", "search-budget"),
    "new3": ("light-new3",),
    "new4": ("light-new4",),
}


def oracle(name):
    actions, offers, initial, cap, cost, gain = BOARDS[name]
    paths = {}
    for route in product(actions, repeat=len(offers)):
        resource, total, history = initial, 0, []
        for act, value in zip(route, offers, strict=True):
            if act == actions[0]:
                total += value
                resource -= cost
                if resource < 0:
                    break
            else:
                resource = min(cap, resource + gain)
            history.append(total)
        else:
            paths["".join(route)] = history
    assert len(paths) == 19
    return paths


def read(name, directory=DATA):
    raw = (directory / (name + ".json")).read_bytes()
    return sha256(raw).hexdigest(), json.loads(raw)


def stats(record, name, notes=None):
    paths = oracle(name)
    maximum = max(row[-1] for row in paths.values())
    starts = sorted(k for k, values in paths.items() if values[-1] < maximum)
    assert len(starts) == 18 and starts == sorted(record["starts"])
    assert (record["budget"], record["seed"]) == (4, 123)
    metrics = {arm: Counter() for arm in ARMS}
    matched = {arm: Counter() for arm in ARMS}
    pairs = Counter()
    hashes = set()
    regressions = []
    for device in DEVICES:
        computed = {arm: Counter() for arm in ARMS}
        reasons = {arm: Counter() for arm in ARMS}
        order, gap = Counter(), Counter()
        for start in starts:
            d = record["starts"][start][device]
            assert sorted(d["order"]) == list(ARMS) and d["attempts"] >= 1
            order[d["order"][0]] += 1
            row = {}
            for arm in ARMS:
                result = d[arm]
                trials = result["trials"]
                assert 1 <= len(trials) == result["pages"] <= 4
                assert trials[0]["played"] == start
                for t in trials:
                    h = t["report_sha"]
                    assert re.fullmatch("[a-f0-9]{64}", h) and h not in hashes
                    hashes.add(h)
                    if t["score"] is None:
                        assert t["problem"] in ("unfinished", "unavailable", "other")
                        reasons[arm][t["problem"]] += 1
                    else:
                        assert t["played"] == t["input"] and t["score"] == paths[t["played"]][-1]
                        end = {"cloud": "end", "focus14": "won" if t["score"] else "lost"}.get(name, "ended")
                        assert t["phase"] == end and "problem" not in t
                score = max(t["score"] for t in trials if t["score"] is not None)
                assert result["best"] == score
                confirmed = score > paths[start][-1]
                assert result["improved"] == confirmed == (result["status"] == "confirmed")
                assert result["optimum"] == (score == maximum)
                if confirmed:
                    assert trials[-1]["score"] == score
                    assert trials[-1]["played"] in {r.get("played") for r in trials[1:-1]}
                attempts = len(trials) - 1 - int(confirmed)
                assert 0 <= attempts <= 2
                diagnostics = dict(improved=int(confirmed), optimum=int(result["optimum"]),
                                   pages=len(trials), best=score, starts=1)
                computed[arm].update(diagnostics)
                diagnostics.pop("best")
                diagnostics.update(candidates=attempts, issues=sum(t["score"] is None for t in trials))
                if notes is not None:
                    info = notes["cases"][start][device][arm]
                    assert info["status"] == result["status"] and info["best"] == score
                    assert info.get("route") == (trials[-1]["played"] if confirmed else None)
                    change = info.get("changes")
                    diagnostics["reversals"] = int(bool(change))
                    if change:
                        assert change["start"] == paths[start] and change["candidate"] == paths[info["route"]]
                        assert change["first_lead"] == next(i for i, (x, y) in enumerate(
                            zip(change["start"], change["candidate"], strict=True), 1) if y > x)
                metrics[arm].update(diagnostics)
                row[arm] = diagnostics
            if row["control"]["candidates"] == row["search"]["candidates"] == 2:
                for arm in ARMS:
                    matched[arm].update(row[arm])
            diff = d["search"]["best"] - d["control"]["best"]
            gap.update(dict(better=int(diff > 0), worse=int(diff < 0), tied=int(diff == 0)))
            if diff < 0:
                regressions.append(dict(start=start, device=device, delta=diff))
        assert order == Counter(control=9, search=9)
        results = record["totals"][device]
        for arm in ARMS:
            assert results[arm] == dict(computed[arm], issues=dict(reasons[arm]))
        assert gap == results["pair"]
        pairs.update(gap)
    if notes:
        for arm in ARMS:
            m = metrics[arm]
            assert notes["counts"][arm] == dict(drafts=m["starts"], confirmed=m["improved"], reversal=m["reversals"])
    return dict(maximum=maximum, overall=metrics, two_candidates=matched, comparisons=pairs,
                regressions=regressions, devices=record["totals"])


def aggregate(directory=DATA):
    main = {k: Counter() for k in ARMS}
    matched = {k: Counter() for k in ARMS}
    compared = Counter()
    builds = {}
    versions = None
    frontend = None
    for name in BOARDS:
        base = "full-search" if name == "cloud" else "transfer-" + name
        sha, record = read(base, directory)
        note_sha, notes = read("notes-" + name, directory)
        assert notes["audit_sha"] == sha
        for k in ("source", "revision", "budget", "seed"):
            assert record[k] == notes[k]
        if versions is None:
            versions = record["source"]
            frontend = notes["frontend_sha"]
        assert versions == record["source"] and frontend == notes["frontend_sha"]
        current = stats(record, name, notes)
        for arm in ARMS:
            main[arm].update(current["overall"][arm])
            matched[arm].update(current["two_candidates"][arm])
        compared.update(current["comparisons"])
        past = {}
        for old in PREVIOUS.get(name, ()):
            previous_sha, stage = read(old)
            assert stage["revision"] == record["revision"] and stage["source"] != versions
            previous = stats(stage, name)
            sums = Counter()
            for start, devices in record["starts"].items():
                for device, pair in devices.items():
                    c = stage["starts"][start][device]
                    diff = pair["search"]["best"] - c["search"]["best"]
                    sums.update(dict(better=int(diff > 0), tied=int(diff == 0), worse=int(diff < 0),
                                     same_control=int(c["control"]["best"] == pair["control"]["best"])))
            past[old] = dict(sha256=previous_sha, result=previous["overall"], final_vs_stage=sums)
        builds[name] = dict(source=base, sha256=sha, notes_sha256=note_sha, revision=record["revision"],
                            **current, earlier=past)
        print(name, current["overall"], current["comparisons"])
    assert len({v["revision"] for v in builds.values()}) == len(BOARDS)
    for arm in ARMS:
        row = main[arm]
        assert row["pages"] == row["starts"] + row["candidates"] + row["improved"]
    print("ALL", main, compared, "BOTH TRIED TWICE", matched)
    return dict(scope=("One mail game and three lighthouse builds. Each build has 18 starts tested on two inputs. "
                       "Each pair shares a preliminary verification page outside the search budget. "
                       "two_candidates is a descriptive subset defined by observed attempts after search."),
                source=versions, frontend_sha=frontend, builds=builds, totals=main, pairs=compared,
                shared_pages=main["control"]["starts"], two_candidates=matched)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    parser.add_argument("--earlier", action="store_true")
    args = parser.parse_args()
    if not __debug__ or (args.earlier and args.output):
        parser.error("Enable assertions. Save final results only.")
    if args.earlier:
        for code, files in PREVIOUS.items():
            for stem in files:
                print(stem, stats(read(stem)[1], code)["overall"])
    else:
        result = aggregate()
        if args.output:
            with args.output.open("x", encoding="utf8", newline="\n") as stream:
                stream.write(json.dumps(result, indent=2) + "\n")
        else:
            assert result == read("scorecard")[1]
