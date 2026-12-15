"""Recompute counts and balanced A/B scores locally. Uses the Python standard library only."""
import argparse
import hashlib
import itertools
import json
import statistics
from pathlib import Path


HERE = Path(__file__).resolve().parent
CASES = ("light", "bell", "garden", "parcel")
REFERENCE = ("source", "focus14")
LOW = ("v1", "v2")
RERUNS = ("a1", "a2", "a3")
GALLERIES = {"a1": "first", "a2": "index", "a3": "repeat"}


def read(path):
    return json.loads(path.read_bytes())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require(test, message):
    if not test:
        raise ValueError(message)


def shortest(board):
    start = int(board, 2)
    masks = [sum(1 << (8-j) for j in range(9) if abs(i//3 - j//3) + abs(i%3 - j%3) <= 1) for i in range(9)]
    for size in range(10):
        for route in itertools.combinations(range(9), size):
            value = start
            for step in route:
                value ^= masks[step]
            if value == 511:
                return list(route)
    raise ValueError(board)


def lighthouse(arm, fleet):
    initial, capacity, unit = {"a1": (2, 4, 2), "a2": (1, 3, 1), "a3": (1, 2, 1)}[arm]

    def collect(rule):
        oil, score = initial, 0
        for n, ships in enumerate(fleet):
            if isinstance(rule, tuple):
                on = rule[n]
            else:
                on = oil >= unit and (rule == "greedy" or n == 4 or oil >= 2*unit or ships >= fleet[n+1])
            if on:
                if oil < unit:
                    return -1
                score += ships
                oil -= unit
            else:
                oil = min(capacity, oil + unit)
        return score
    return (collect("greedy"), collect("read"), max(map(collect, itertools.product([False, True], repeat=5))))


def rating(trials):
    require(len(trials) == 2, "two orders required")
    result = []
    for side in ("maker", "reference"):
        vectors = [trial[side] for trial in trials]
        require(all(len(v) == 5 and all(type(x) is int and 1 <= x <= 5 for x in v) for v in vectors),
                "rating out of range")
        result.append(statistics.mean(sum(v) for v in vectors))
    return result


def summarize(data):
    require(data["protocol"] == 1, "unsupported evidence format")
    require(set(data["reviews"]) == set(RERUNS), "missing experiment")
    result = {}
    for model, groups in data["models"].items():
        summaries = result[data["model_names"][model]] = {}
        for v in groups:
            games = data["arms"][v]
            require(set(games) == set(CASES), f"missing task in {v}")

            def total(key):
                return sum(g[key] for g in games.values())

            for c, game in games.items():
                require(game["requests"] <= data["limits"]["max_requests"] and game["pages"] <= data["limits"]["pages"],
                        f"request or browser budget in {v}/{c}")
                if v in (*LOW, *RERUNS):
                    require(game["mind_seen"], f"no project feedback in {v}/{c}")
                    complete = (game["status"] == "completed" and game["qa"] is True and game["revision_confirmed"]
                                and game["gates"] == dict.fromkeys(data["gates"], "passed"))
                    require(game["complete"] == complete and len(data["gates"]) == 11, f"formal checks in {v}/{c}")
                    if v in LOW:
                        observed = all(game["routes"].values()) and game.get("limitation") != "offscreen_controls_hud"
                        require(observed == game["loop"], f"unconfirmed loop in {v}/{c}")
                if "tests" in game:
                    require(game["loop"] == all(game["tests"][dev] == "loop" for dev in ("desktop", "mobile")),
                            f"original route in {v}/{c}")
            first = [games[c].get("first_play_tokens") for c in CASES]
            summary = summaries[v] = dict(
                completed=sum(g["complete"] for g in games.values()),
                play_and_restart=[c for c in CASES if games[c]["loop"]],
                requests=total("requests"), browser_pages=total("pages"), seconds=round(total("seconds"), 2),
                raw_tokens=total("input")+total("output"),
                first_play_tokens=sum(first) if all(x is not None for x in first) else None,
                first_write_request=[games[c].get("first_write_request") for c in CASES],
                world_receipts=sum(bool(g.get("world_seen")) for g in games.values()),
                world_changes=sum(bool(g.get("world_observations")) for g in games.values()),
                incomplete_usage=[c for c, g in games.items() if g.get("usage_complete") is False])
            if v not in RERUNS:
                continue
            summary["routes"] = total("routes")
            garden = games["garden"]["detail"]
            solutions = [shortest(board) for board in garden["boards"]]
            require(len(solutions) == 3 and solutions == garden["solutions"], f"unexpected garden solution in {v}")
            summary["garden_steps"] = list(map(len, solutions))
            light = games["light"]["detail"]
            scores = list(zip(*(lighthouse(v, f) for f in light["plans"])))
            strategies = {k: list(s) for k, s in zip(("greedy", "read", "best"), scores)}
            require(strategies == dict(light["scores"], best=light["best"]), f"lighthouse result in {v}")
            summary["lighthouse"] = {k: sum(scores) for k, scores in strategies.items()}
            for other in REFERENCE:
                pairs = {c: rating(data["reviews"][v][c][other]) for c in CASES}
                means = list(map(statistics.mean, zip(*pairs.values())))
                summary[other] = dict(per_case=pairs, mean=means, difference=means[0]-means[1],
                                      win=sum(a>b for a, b in pairs.values()), tie=sum(a==b for a, b in pairs.values()),
                                      loss=sum(a<b for a, b in pairs.values()))
    return result


def glass_solution():
    """Shortest legal single-piece moves for three capacity-three jars, bottom to top."""
    start = ("SMS", "MSM", "")
    waiting = [(start, [])]
    visited = {start}
    for jars, route in waiting:
        if sorted(jars) == ["", "MMM", "SSS"]:
            return route
        for src, dst in itertools.permutations(range(3), 2):
            if not jars[src] or len(jars[dst]) == 3:
                continue
            nxt = list(jars)
            nxt[dst] += nxt[src][-1]
            nxt[src] = nxt[src][:-1]
            key = tuple(nxt)
            if key not in visited:
                visited.add(key)
                waiting.append((key, route+[[src + 1, dst + 1]]))
    raise ValueError("no legal solution")


def summarize_transfer(data, study):
    require(data["frozen"] == study["arms"]["a3"]["light"]["frozen"], "holdout source")
    require(data["model"] == study["model_names"]["astra"] and data["codex"] == study["codex"], "model or CLI")
    require(data["moves"] == glass_solution() and len(data["moves"]) == 6, "shortest glass solution")
    results = {"solution": data["moves"]}
    for arm in ("source", "control", "mind"):
        trial = data["arms"][arm]
        initial = trial["initial"]
        final = trial.get("resumed", initial)
        limits = data["limits"]
        require(final["requests"] <= limits["max_requests"] and final["seconds"] <= limits["timeout"]
                and final["pages"] <= limits["pages"], "combined budget for "+arm)
        if arm != "source":
            require(initial["status"] == "interrupted" and final["same_run"]
                    and final["from_revision"] == initial["revision"]
                    and initial["requests"]+final["add_requests"] == final["requests"]
                    and round(initial["seconds"]+final["add_seconds"], 2) == final["seconds"]
                    and final["charged_budget"] <= limits["max_run_tokens"], "checkpoint "+arm)
            require(final["qa"] and final["revision_confirmed"]
                    and final["gates"] == dict.fromkeys(study["gates"], "passed"), "resumed QA "+arm)
        play = trial["play"]
        require(set(play) == {str(w) for w, h in data["views"]}, "viewports "+arm)
        results[arm] = dict(initial=initial["status"], final=final["status"], requests=final["requests"],
                            known_tokens=final["input"]+final["output"], pages=final["pages"],
                            same_game=initial["revision"] == final["revision"],
                            loop_at=[w for w, r in play.items() if r["loop"]],
                            width_flags=[w for w, r in play.items() if not r["width_check"]],
                            cropped_controls={w: r["offscreen"] for w, r in play.items() if r["offscreen"]})
    results["visual_pairs"] = {k: rating(data["ratings"][k]) for k in ("source", "control")}
    return results


def source_digest(manifest, prefix):
    sha = hashlib.sha256()
    for key in sorted(path for path in manifest if path.startswith(prefix)):
        sha.update(key[len(prefix):].encode()+b"\0")
        sha.update(bytes.fromhex(manifest[key]))
    return sha.hexdigest()


def verify_glass_route(proof, moves, phone, label):
    """Independent move oracle. Validate each input including undo, reset and play after restart."""
    initial = ["SMS", "MSM", ""]
    commands = ["load", 1, 3, "undo", 1, 3, "reset", *itertools.chain.from_iterable(moves), "again", 1, 3]
    selected, count, jars = 0, 0, initial.copy()
    require(len(proof) == len(commands), "incomplete glass route "+label)
    for index, (step, command) in enumerate(zip(proof, commands)):
        if command in ("reset", "undo", "again"):
            jars, count, selected = initial.copy(), 0, 0
        elif command != "load":
            if not selected:
                selected = command
            else:
                a, b = selected - 1, command - 1
                require(a != b and jars[a] and len(jars[b]) < 3, "illegal move in "+label)
                jars[b] += jars[a][-1]
                jars[a] = jars[a][:-1]
                count += 1
                selected = 0
        expect = dict(jars=jars, moves=count, selected=selected,
                      phase="won" if sorted(jars) == ["", "MMM", "SSS"] else "playing")
        require(step["observed"] == expect, f"jars after input {index} in {label}")
        if not index:
            continue
        a = step["action"]
        if phone:
            selectors = {"reset": ("#reset",), "undo": ("#undo",), "again": ("#reset", "#again", "#ok")}
            require(a["action"] == "touch" and a["selector"] in selectors.get(command, (f"#j{command}", f"#jar{command}")),
                    "touch control "+label)
        else:
            key = {"reset": "KeyR", "again": "KeyR", "undo": "KeyZ"}.get(command, f"Digit{command}")
            require(a == {"action": "key", "key": key}, "keyboard control "+label)


def verify_transfer(root, manifest, study, data):
    require(digest(HERE/"transfer.json") == manifest["study/transfer.json"], "wrong holdout file")
    protocol = read(root/"glass/protocol.json")
    require(manifest["glass/protocol.json"] == data["protocol"] and protocol["prompt"] == data["prompt"]
            and protocol["source"] == data["frozen"] and protocol["moves"] == data["moves"]
            and protocol["limits"] == data["limits"], "holdout protocol")
    folder = root/"glass/ratings"
    plan = read(folder/"glass.json")
    require(plan["frozen"] == data["protocol"] and plan["system"] == protocol["system"]
            and plan["pairs"] == protocol["pairs"] and plan["temperature"] == 0, "holdout grading")
    for path, h in plan["views"].items():
        require(manifest["glass/ratings/"+path] == h, "graded sheet "+path)
    for other, maker in protocol["pairs"]:
        for idx, order in enumerate(((other, maker), (maker, other))):
            entry = read(folder/f"glass-{other}-{maker}-{idx}.json")
            require(entry["order"] == list(order) and entry["protocol"] == digest(folder/"glass.json")
                    and entry["model"] == data["model"], "holdout order")
            vectors = {arm: [entry["assessment"][k][d] for d in study["dimensions"]] for arm, k in zip(order, "AB")}
            require(data["ratings"][other][idx] == dict(maker=vectors[maker], reference=vectors[other]),
                    "holdout rating")
    for arm, game in {**data["arms"], "fixed": data["repaired"]}.items():
        prefix = "repaired/glass/" if arm == "fixed" else "glass/"+arm+"/"
        source = prefix + ("source/" if arm == "fixed" else "original/")
        revision = game.get("resumed", game.get("initial", game))["revision"]
        require(source_digest(manifest, source) == revision, "holdout source files "+arm)
        require(manifest[prefix+"index.html"] == game["portable"], "holdout playable "+arm)
        if arm == "fixed":
            require((root/"glass/mind/original/style.css").read_bytes()+(root/prefix/"adjustment.css").read_bytes()
                    == (root/source/"style.css").read_bytes(), "unverified CSS correction")
            for path, h in manifest.items():
                if path.startswith("glass/mind/original/") and not path.endswith("/style.css"):
                    require(h == manifest[source+path.removeprefix("glass/mind/original/")], "non-CSS correction")
        else:
            require(plan["bundle"][arm] == game["portable"] and plan["revisions"][arm] == revision, "grading build")
        if "resumed" in game:
            log = read(root/prefix/"counts.json")
            for name, calls in (("initial", log["initial"]), ("resumed", log["initial"]+log["resume"])):
                stats = game[name]
                require(len(calls) == stats["requests"], "holdout requests")
                for target, item in (("input", "prompt_tokens"), ("output", "completion_tokens")):
                    require(sum(c.get(item) or 0 for c in calls) == stats[target], "holdout usage")
        for w, record in game["play"].items():
            path = prefix+f"play-{w}/"
            require(record["checks"] == manifest[path+"checks.json"] and record["limits"] == manifest[path+"limits.json"],
                    "play evidence "+path)
            checks, limits = [read(root/path/f) for f in ("checks.json", "limits.json")]
            require(checks["sha"] == limits["sha"] == game["portable"] and checks["revision"] == revision, path)
            require(record["loop"] and checks["engine_ok"] and checks["tests"]["conclusion"]
                    and checks["tests"]["restart visible"] and checks["passed"] == all(checks["tests"].values())
                    and record["all_checks"] == (checks["passed"] and limits["passed"])
                    and all(s["same"] for s in limits["states"]), "input and layout checks "+path)
            verify_glass_route(checks["sequence"], data["moves"], int(w) < 500, path)
            for stage in data["stages"]:
                require(checks["frames"][stage] == manifest[path+stage+".png"], "holdout capture "+path)
    require(source_digest(manifest, "glass/mind/interrupted/") == data["arms"]["mind"]["initial"]["revision"],
            "missing interrupted copy")
    require(read(root/"glass/layout.json") == data["narrow_replay"]
            and read(root/"replay/outcome.json") == data["outcome_replay"], "diagnostic replays")
    for tag, result in data["narrow_replay"].items():
        trial = data["repaired"] if tag == "fixed" else data["arms"][tag]
        require(result["portable"] == trial["portable"] and result["pages"] == 1 and result["frames"] == 2
                and bool(result["viewport"]["cropped"]) == bool(trial["play"]["320"]["offscreen"]), "crop "+tag)
    for replay in data["outcome_replay"]["checked"].values():
        last = replay["states"][replay["hint"]["step"]-1]
        require(last["phase"] == "result" and last["saved"] == 0 and last["lost"] == 13
                and replay["revision"] == study["arms"]["v2"]["light"]["revision"], "outcome replay")
    for name, rows in (("glass", 3), ("flash", 13)):
        ui = read(root/f"study/{name}-check.json")
        require(ui["sha"] == manifest[name+".html"] and not ui["blocked"] and not ui["errors"]
                and len(ui["rows"]) == rows, "offline page "+name)


def verify(root, data):
    """Validate the extracted release, including raw score vectors and source revisions."""
    root = root.resolve()
    manifest = read(root/"manifest.json")
    for key, expected in manifest.items():
        path = (root/key).resolve()
        require(path.is_relative_to(root) and digest(path) == expected, f"file mismatch in {key}")
    require(digest(HERE/"evidence.json") == manifest["study/evidence.json"], "wrong study bundle")
    for name, expected in data["original"].items():
        require(manifest[f"study/reference-{name}.json"] == expected, f"wrong baseline {name}")
    for v in (*LOW, *RERUNS):
        for c in CASES:
            game = data["arms"][v][c]
            base = f"original/{v}/{c}/"
            require(source_digest(manifest, base) == game["revision"], f"source mismatch in {base}")
            require(manifest[f"portable/{v}/{c}/index.html"] == game["portable"], f"offline file mismatch in {base}")
            counts = read(root/f"counts/{v}/{c}.json")
            first = next((i for i, x in enumerate(counts, 1) if "write_file" in x.get("calls", [])), None)
            require(len(counts) == game["requests"] and first == game["first_write_request"], f"calls in {base}")
            for label, field in (("input", "prompt_tokens"), ("output", "completion_tokens")):
                require(game[label] == sum(x.get(field) or 0 for x in counts), f"usage in {base}")
            for key in ("mind", "world"):
                require(game[key+"_seen"] == any(x[key] for x in counts), f"maker feedback in {base}")
            logs = root/f"checks/{v}/{c}"
            audit = read(logs/"audit.json")
            require(sum(row["pages"] for row in audit["maker"]) == game["pages"], f"browser count in {base}")
            require(audit["delivery"]["gates"] == game["gates"], f"gate checks in {base}")
            route_names = list(game["routes"]) if v in LOW else list(audit["tests"])
            if v in RERUNS:
                require(len(route_names) == game["routes"], f"route count in {base}")
            for route in route_names:
                receipt = read(logs/route/"checks.json")
                expect = game["routes"][route] if v in LOW else True
                require(receipt["sha"] == game["portable"] and receipt["passed"] == expect
                        and all(receipt["tests"].values()) == expect, f"independent test in {base}{route}")
                if expect:
                    require(receipt["engine_ok"] and not receipt["blocked"] and not receipt["error_count"],
                            f"unverified input in {base}{route}")
    for tag in RERUNS:
        name = GALLERIES[tag]
        gallery = read(root/f"study/{name}-check.json")
        require(gallery["sha"] == manifest[f"{name}.html"] and not gallery["errors"] and not gallery["blocked"]
                and {(i, j) for i, j, _ in gallery["rows"]} == set(itertools.product(range(4), range(3))),
                f"incomplete gallery in {name}")
        folder = root/"ratings"/tag
        for c in CASES:
            protocol = read(folder/f"{c}.json")
            require(protocol["prompt"] == data["prompts"][c] and protocol["temperature"] == 0, "prompt mismatch")
            for image, original in protocol["views"].items():
                require(digest(folder/image) == original, f"view mismatch in {image}")
            for v in REFERENCE:
                require(manifest[f"portable/{v}/{c}/index.html"] == data["arms"][v][c]["portable"], f"base in {v}/{c}")
                for index, order in enumerate(((v, tag), (tag, v))):
                    values = read(folder/f"{c}-{v}-{tag}-{index}.json")
                    require(values["order"] == list(order) and values["protocol"] == digest(folder/f"{c}.json"),
                            f"review order in {c}")
                    actual = {arm: [values["assessment"][k][d] for d in data["dimensions"]]
                              for arm, k in zip(order, "AB")}
                    require(dict(maker=actual[tag], reference=actual[v]) == data["reviews"][tag][c][v][index],
                            f"review scores in {tag}/{c}")
    for name, row in data["repaired"].items():
        require(manifest[f"repaired/{name}/index.html"] == row["portable"], f"manual copy {name}")
        checks = list((root/"repaired"/name).glob("play-*/checks.json"))
        require(len(checks) == row["checks"] and all(read(f)["passed"] and read(f)["sha"] == row["portable"]
                                                  for f in checks), f"manual routes {name}")
    verify_transfer(root, manifest, data, read(HERE/"transfer.json"))
    return len(manifest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, nargs="?", const=HERE.parent, help="verify extracted archive")
    options = parser.parse_args()
    evidence = read(HERE/"evidence.json")
    stats = summarize(evidence)
    stats["holdout"] = summarize_transfer(read(HERE/"transfer.json"), evidence)
    if options.verify:
        print("Verified", verify(options.verify, evidence), "files")
    print(json.dumps(stats, indent=2))
