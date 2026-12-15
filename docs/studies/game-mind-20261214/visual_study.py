"""Recompute art-only results and verify the optional offline research archive (Python 3.10+)."""
import argparse
from collections import Counter
import itertools
import json
from pathlib import Path
from statistics import mean

from analyze import digest, read, require, shortest, source_digest, verify as verify_earlier


HERE = Path(__file__).resolve().parent
CASES = ("light", "parcel", "bell", "garden")
METRICS = ["atmosphere", "consistency", "interface"]
ARMS = {"a4": ["source", "focus14", "a3", "a4"], "a5": ["source", "focus14", "a4", "a5"]}
PROTOCOLS = {
    "a4": "0b869eff6e9ce8d66c927e55a72330f42ed53a5ea00a024f88e0c1ef2fce0f85",
    "a5": "6381ddd9d7d70c567948a3c137978f9536d2ee479fbf3c5050025eb6df23411f",
}


def scores(tag, trial):
    """One observation per game. Four rotations measure order sensitivity, not independent games."""
    arms = ARMS[tag]
    cfg = trial["design"]
    require(cfg["arms"] == arms and cfg["criteria"] == METRICS and trial["protocol"] == PROTOCOLS[tag],
            f"protocol in {tag}")
    require(set(trial["reviews"]) == set(CASES), f"missing case in {tag}")
    table = {arm: {} for arm in arms}
    for case, review in trial["reviews"].items():
        orders = [[arms[(i + cfg["offsets"][case]) % 4] for i in order] for order in cfg["order"]]
        require(orders == review["order"] and len(orders) == 4 and all(sorted(o) == sorted(arms) for o in orders)
                and all(len(set(col)) == 4 for col in zip(*orders))
                and len({p for row in orders for p in zip(row, row[1:])}) == 12, f"rotation in {case}")
        rows = review["judgements"]
        require(len(rows) == (4 if tag == "a4" else 0), f"unexpected review count in {tag}/{case}")
        if not rows:
            continue
        observations = {arm: [] for arm in arms}
        for order, row in zip(orders, rows):
            require(row["order"] == order and len(row["scores"]) == 4, f"review in {case}")
            for arm, vector in zip(order, row["scores"]):
                require(len(vector) == 3 and all(type(x) is int and 1 <= x <= 10 for x in vector), "score range")
                observations[arm].append(vector)
        for arm, vectors in observations.items():
            cols = list(zip(*vectors))
            table[arm][case] = dict(mean=list(map(mean, cols)), low=list(map(min, cols)), high=list(map(max, cols)))
    if not any(table.values()):
        return {"reviews": 0, "unrated": list(CASES)}
    results = {"reviews": 16, "metrics": METRICS, "arms": {}, "by_case": table, "win_tie_loss": {}}
    for arm, games in table.items():
        vectors = list(zip(*(x["mean"] for x in games.values())))
        results["arms"][arm] = dict(mean=list(map(mean, vectors)), min_case=list(map(min, vectors)),
                                    max_case=list(map(max, vectors)))
        if arm != tag:
            deltas = [[table[tag][c]["mean"][k] - games[c]["mean"][k] for c in CASES] for k in range(3)]
            results["win_tie_loss"][arm] = [[sum(d > 0 for d in values), values.count(0), sum(d < 0 for d in values)]
                                             for values in deltas]
    return results


def primary_routes(tag, case):
    variants = [f"play-{case}"]
    if case == "light":
        variants += ["play-light_greedy", "play-light_read" if tag == "a4" else "play-light_dark"]
    if case == "bell":
        variants.append("full-bell_all" if tag == "a4" else "play-bell_all")
    return [f"{route}-{width}" for route in variants for width in (1440, 390, 320)]


def summarize(data, prior):
    require(data["version"] == 1 and data["prior"] == digest(HERE / "evidence.json")
            and set(data["rounds"]) == set(ARMS), "study files")
    output = {}
    limits = prior["limits"]
    for tag, trial in data["rounds"].items():
        games = trial["games"]
        require(set(games) == set(CASES) and trial["design"]["model"] == prior["model_names"]["astra"], tag)
        first, repeat = {}, {}
        for case, game in games.items():
            complete = (game["status"] == "completed" and game["qa"] is True and game["revision_confirmed"]
                        and game["gates"] == dict.fromkeys(prior["gates"], "passed"))
            require(complete == game["complete"] and len(prior["gates"]) == 11, "formal delivery")
            require(game["requests"] <= limits["max_requests"] and game["pages"] <= limits["pages"]
                    and game["seconds"] <= limits["timeout"] and game["budget_used"] <= limits["max_run_tokens"],
                    f"budget in {tag}/{case}")
            if game.get("resumed"):
                require(game["previous_revision"] == game["revision"]
                        and game["previous_requests"] + game["continued_requests"] == game["requests"]
                        and round(game["previous_seconds"] + game["continued_seconds"], 2) == game["seconds"],
                        "interruption accounting")
            names = primary_routes(tag, case)
            first.update({n: game["routes"][n]["passed"] for n in names})
            repeat.update({n: x["passed"] for n, x in game["routes"].items() if n not in names})
        garden = games["garden"]["detail"]
        solutions = list(map(shortest, garden["boards"]))
        require(solutions == garden["solutions"], f"garden solutions in {tag}")
        output[tag] = dict(
            completed=sum(g["complete"] for g in games.values()), first_passed=sum(first.values()),
            first_routes=len(first), first_failed=[k for k, ok in first.items() if not ok], follow_up=repeat,
            requests=sum(g["requests"] for g in games.values()), pages=sum(g["pages"] for g in games.values()),
            seconds=round(sum(g["seconds"] for g in games.values()), 2),
            tokens_known=sum(g["input"] + g["output"] for g in games.values()),
            missing_usage=[case for case, g in games.items() if not g["usage_complete"]],
            shortest_garden=list(map(len, solutions)), visual=scores(tag, trial))
    return output


def verify_reviews(root, data, prior, manifest):
    builds = {**prior["arms"], **{k: v["games"] for k, v in data["rounds"].items()}}
    for tag, trial in data["rounds"].items():
        folder = root / "art" / tag
        cfg = read(folder / "design.json")
        require(digest(folder / "design.json") == PROTOCOLS[tag] and cfg["temperature"] == 0
                and all(cfg[k] == v for k, v in trial["design"].items()), "frozen review protocol")
        for case, review in trial["reviews"].items():
            doc = folder / (case + ".json")
            plan = read(doc)
            require(digest(doc) == review["review_set"] and plan["question"] == prior["prompts"][case]
                    and plan["protocol"] == PROTOCOLS[tag] and plan["order"] == review["order"]
                    and list(plan["builds"]) == ARMS[tag] and plan["stages"] == cfg["labels"][case], "review set")
            for arm, original in plan["builds"].items():
                game = builds[arm][case]
                require(game["revision"] == original["revision"] and game["portable"] == original["portable"]
                        == manifest[f"portable/{arm}/{case}/index.html"], "reviewed build")
                require(set(original["views"]) == {"1440", "390"}, "missing view")
                for w, view in original["views"].items():
                    names = [cfg["ends"][arm] if x == "endB" else x for x in cfg["stages"][case]]
                    require(list(view["frames"]) == names and view["sha"] == manifest[f"art/{tag}/{case}-{arm}-{w}.jpg"]
                            and view["input_verified"] == ((arm, case, w) != ("a4", "bell", "1440")), "stage sheet")
                    for i, h in enumerate(view["frames"].values()):
                        require(manifest[f"art/frames/{arm}/{case}/{w}/{i}.png"] == h, "original capture")
            rows = review["judgements"]
            require(len(list(folder.glob(case + "-*.json"))) == len(rows), "unexpected raw judgement")
            for i, row in enumerate(rows):
                path = folder / f"{case}-{i}.json"
                raw = read(path)
                require(digest(path) == row["sha"] and raw["order"] == row["order"]
                        and raw["model"] == cfg["model"] and raw["review_set"] == review["review_set"], "raw review")
                actual = raw["assessment"]
                require(set(actual) == set("ABCD") and all(len(x["evidence"]) == 3 for x in actual.values())
                        and [[actual[j][k] for k in METRICS] for j in "ABCD"] == row["scores"], "raw grades")


def verify_lighthouse(tag, route, proof):
    """Enumerate the legal five-night strategies within each game's own economy."""
    start, unit, cap = (1, 1, 2) if tag == "a4" else (4, 2, 5)
    meta = proof["meta"]
    plans = meta["plans"] if tag == "a4" else [meta["plan"]]
    mode = "greedy" if "_greedy-" in route else "dark" if "_dark-" in route else "read"
    require(meta["mode"] == mode, "lighthouse policy")
    played = len(plans) if "_" in route else 1
    for j, fleet in enumerate(plans):
        def simulate(rule):
            oil, saved, path = start, 0, []
            for i, count in enumerate(fleet):
                on = (rule[i] if isinstance(rule, tuple) else
                      oil >= unit and (rule == "greedy" or rule == "read" and
                                       (i == 4 or oil == cap or count >= fleet[i + 1])))
                oil = min(cap, oil - unit if on else oil + 1)
                if oil < 0:
                    return -1, []
                saved += count if on else 0
                path.append((oil, saved))
            return saved, path

        best = max(simulate(s)[0] for s in itertools.product((False, True), repeat=5))
        require((meta["best"][j] if tag == "a4" else meta["best"]) == best, "maximum rescue count")
        for policy, total in meta["scores"].items():
            require(simulate(policy)[0] == (total[j] if tag == "a4" else total), "rescue comparison")
        if j < played:
            for i, expected in enumerate(simulate(mode)[1]):
                state = proof["states"][f"{j}n{i}" if j else f"night{i+1}"]
                require((state["oil"], state["saved"]) == expected, "observed night")


def verify_route(tag, case, name, proof):
    if not proof["passed"]:
        return
    states = proof["states"]
    if case == "light":
        verify_lighthouse(tag, name, proof)
    elif case == "parcel":
        key = "ending" if tag == "a4" else "end"
        require([states[f"end{i}"][key] for i in range(4)] == [0, 2, 1, 3]
                and all(states[f"restart{i}"]["route"] == -1 for i in range(4)), "branches")
    elif case == "bell":
        n = 18 if tag == "a4" else 20
        missed = "_all" not in name
        end = states["result"]
        require((end["index"], end["hits"], end["best"]) == (n, n - missed, n - 3 * missed)
                and states["after"]["hits"] == 1, "bell recovery and restart")
    else:
        for level, board in enumerate(proof["meta"]["boards"]):
            mask = int(board[::-1], 2)
            for move, cell in enumerate(shortest(board)):
                mask ^= sum(1 << j for j in range(9) if abs(cell//3 - j//3) + abs(cell%3 - j%3) <= 1)
                state = states[f"m{level}_{move}"]
                require((state["board"], state["moves"], state["level"]) == (mask, move+1, level+1), "flower state")
            require(mask == 511, "unsolved garden")

def verify_games(root, data, manifest):
    for tag, trial in data["rounds"].items():
        for case, game in trial["games"].items():
            label = f"{tag}/{case}"
            require(source_digest(manifest, f"original/{label}/") == game["revision"], "source in " + label)
            logs = root / "checks" / label
            audit = read(logs / "audit.json")
            require(digest(logs / "audit.json") == game["audit"]
                    and all(game[k] == v for k, v in audit["delivery"].items())
                    and sum(x["pages"] for x in audit["maker"]) == game["pages"]
                    and set(audit["tests"]) == set(game["routes"]), "maker records in " + label)
            path = root / "counts" / (label + ".json")
            calls = read(path)
            require(digest(path) == game["counts"] and len(calls) == game["requests"]
                    and sum(bool(c["vision"]) for c in calls) == game["visual_requests"]
                    and sum(c["stage"] == "resume" for c in calls) == game.get("continued_requests", 0)
                    and [c["http_status"] for c in calls if (c.get("http_status") or 0) >= 400] == game["http_errors"],
                    "request records in " + label)
            for key, field in [("input", "prompt_tokens"), ("output", "completion_tokens")]:
                require(sum(c[field] or 0 for c in calls) == game[key], "token total in " + label)
            for name, outcome in game["routes"].items():
                path = logs / name / "checks.json"
                proof = read(path)
                require(digest(path) == outcome["checks"] and proof["sha"] == game["portable"]
                        and proof["engine_ok"] and not proof["error_count"] and not proof["blocked"]
                        and proof["passed"] == all(proof["tests"].values()) == outcome["passed"]
                        == audit["tests"][name]["passed"], "input checks in " + name)
                verify_route(tag, case, name, proof)
                if name == f"play-{case}-390":
                    require(game["detail"] == proof["meta"], "game-specific evidence")
                if name == f"play-{case}-1440" and tag == "a5" and case == "garden":
                    again = read(logs / "enter-garden-1440/checks.json")
                    require(proof["scenario"] == again["scenario"] and not proof["passed"] and again["passed"]
                            and proof["states"]["stage3"]["level"] == 1 and again["states"]["stage3"]["level"] == 3,
                            "native Enter repetition")
    logs = root / "checks/a4/bell"
    old, repeat, fewer = [read(logs / f"{k}-bell-1440/checks.json") for k in ("play", "retry", "timing")]
    require(old["scenario"] == repeat["scenario"] and not old["passed"] and not repeat["passed"]
            and fewer["passed"], "retained failed timing routes")
    require(old["scenario"]["steps"][3].pop("capture") and old["scenario"] == fewer["scenario"], "single changed flag")


def verify_diagnostics(root, data, manifest):
    pairs = [r for group in read(root / "pairs/replay.json").values() for r in group]
    for r in pairs:
        new, old = r["replayed"], r["original"]
        require(new["steps"][:2] == r["selected"] and new["names"][:2] == r["requested"]
                and new["hashes"][:2] == r["hashes"] and len(new["steps"]) <= 8, "selected input frames")
        require(all(n in old["names"] for n in r["requested"]) == r["previous_files"]
                and all(h in old["hashes"] for h in r["hashes"]) == r["previous_pixels"], "original input frames")
        for name, h in r.get("example", {}).items():
            require(manifest["pairs/" + name] == h, "pair example")
    result = dict(pairs=len(pairs), prior_exact=sum(r["previous_files"] for r in pairs),
                  prior_pixels=sum(r["previous_pixels"] for r in pairs))
    folder = root / "timed-selection"
    routes = read(folder / "replay.json")
    result["scheduled"] = sum(g["n"] for g in routes.values())
    result["changed"] = sum(len(g["changed"]) for g in routes.values())
    game = data["rounds"]["a4"]["games"]["bell"]
    for device, old in read(folder / "recheck.json").items():
        path = folder / "timed" / device
        again, sheet = read(path / "checks.json"), read(path / "maker.json")
        require(again["scenario"] == old["scenario"] and again["portable"] == old["portable"] == game["portable"]
                and again["revision"] == old["revision"] == game["revision"] and not old["ok"] and again["ok"]
                and len(again["assertions"]) == 8 and all(a["passed"] for a in again["assertions"])
                and not again["blocked"] and not again["errors"], "timed replay")
        mark = again["selection"]["feedback"]
        frame = again["frames"][str(mark)]
        panels = sheet["selected"]
        require(len(panels) <= 8 and digest(path / "maker.png") == sheet["sheet"]
                and all(digest(path / p["file"]) == p["sha"] for p in panels)
                and [p["sha"] for p in panels if p["tag"] == "reaction" and p["step"] == mark] == [frame["sha"]]
                and frame["state"]["combo"] == 0 and frame["state"]["judgement"] == "漏拍", "miss in sheet")
        result[device + "_second_hit_late_ms"] = [r["dispatch"][2]["late_ms"] for r in (old, again)]
    for tag in ARMS:
        path = root / ("stable" + tag[-1])
        for width, record in read(path / "proof.json").items():
            trial = read(path / (width + ".json"))
            require(record["sha"] == trial["original"] and len(trial["events"]) == 16
                    and trial["portable"] == data["rounds"][tag]["games"]["garden"]["portable"], "animation")
            measurements = []
            for event in trial["events"]:
                cells = event["cells"]
                require({c["id"] for c in cells} == {f"c{i}" for i in range(9)} and not event["overflow"]
                        and all(c["interactable"] and c["in_viewport"] and min(c["width"], c["height"]) >= 44
                                for c in cells), "touch targets")
                measurements.append(sum(c["clipped"] for c in cells))
            require([[a, b] for a, b in zip(measurements[::2], measurements[1::2])] == record["measures"]
                    and not any(measurements[1::2]), "settled crop")
    return result


def verify_station(root, data, manifest):
    station = data["station"]
    game = data["rounds"]["a5"]["games"]["parcel"]
    folder = root / "repaired/station"
    require(source_digest(manifest, "repaired/station/source/") == station["revision"] != game["revision"]
            and game["revision"] == station["base"] and digest(folder / "index.html") == station["portable"]
            and set(station["trials"]) == {"1440", "390", "375", "360", "320"}, "manual station copy")
    for w, h in station["trials"].items():
        doc = folder / f"play-{w}/checks.json"
        trial = read(doc)
        require(digest(doc) == h and trial["sha"] == station["portable"] and trial["passed"]
                and all(trial["tests"].values()) and not any(trial[k] for k in ("small", "errors", "overflow", "clipped")),
                "manual check " + w)
        verify_route("a5", "parcel", "", trial)
        if w in ("1440", "390", "320"):
            orig = read(root / f"checks/a5/parcel/play-parcel-{w}/checks.json")
            require(orig["states"] == trial["states"] and orig["scenario"] == trial["scenario"], "story changed")
    for label, build in (("a5", game), ("night2", station)):
        for width in (320, 390):
            check = read(folder / f"layout/{label}-{width}.json")
            tails = [h["tail"] for i, h in check["hints"] if h]
            require(check["game"] == build["portable"] and tails == (["谁？"] if (label, width) == ("a5", 390) else []),
                    "measured line ending")


def verify(root, data, prior):
    root = root.resolve()
    manifest = read(root / "manifest.json")
    require(set(manifest) == {p.relative_to(root).as_posix() for p in root.rglob("*")
                              if p.is_file() and p != root / "manifest.json"}, "missing or unexpected files")
    verified = verify_earlier(root, prior)
    require(manifest["study/visual.json"] == digest(HERE / "visual.json"), "different study")
    verify_reviews(root, data, prior, manifest)
    verify_games(root, data, manifest)
    verify_station(root, data, manifest)
    ui = read(root / "study/compare-check.json")
    require(ui["sha"] == manifest["compare.html"] and ui["export_checked"] and not ui["blocked"] and not ui["errors"]
            and Counter((i, j) for i, j, _ in ui["rows"]) == Counter(itertools.product(range(4), repeat=2)),
            "playable comparison")
    return dict(files=verified, diagnostics=verify_diagnostics(root, data, manifest))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, nargs="?", const=HERE.parent, help="check an extracted research archive")
    args = parser.parse_args()
    evidence, earlier = read(HERE / "visual.json"), read(HERE / "evidence.json")
    summary = summarize(evidence, earlier)
    if args.verify:
        summary["verification"] = verify(args.verify, evidence, earlier)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
