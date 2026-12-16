"""Verify and reduce the browser studies for an offline, file:// compatible report."""
import argparse
from collections import Counter
from hashlib import sha256
import io
from itertools import product
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from analyze import ORIGINAL, deliver

OUTPUT = HERE / "verified-v2"
DEVICES = ("desktop", "mobile")
ARMS = ("control", "search")
LEGAL = {"".join(keys): value for keys in product("12", repeat=5)
         if (value := deliver(keys, ORIGINAL)) is not None}
BEST = max(LEGAL.values())
STARTS = {k for k, score in LEGAL.items() if score < BEST}
assert len(LEGAL) == 19 and len(STARTS) == 18


def read(p):
    return json.loads(p.read_bytes())


def sha(p):
    return sha256(p.read_bytes()).hexdigest()


def save(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Different output already exists at {path}. Use an empty output folder.")
    else:
        with path.open("xb") as f:
            f.write(data)


def examples(folder, results, output):
    from PIL import Image

    proof = read(results / "summary.json")
    manifest = proof["package"]
    assert not proof["quick"] and read(folder / "manifest.json") == manifest
    assert manifest["zip_sha256"] == sha(folder / "examples.zip")
    assert set(manifest["games"]) == {"cloud", "cloud-original", "snow", "snow-original"}
    with ZipFile(folder / "examples.zip") as bundle:
        assert sorted(bundle.namelist()) == sorted(["index.html"] + [f"{key}.html" for key in manifest["games"]])
        for path in bundle.namelist():
            item = folder / "public" / path
            assert bundle.read(path) == item.read_bytes()
            if path == "index.html":
                assert item.read_bytes() == (HERE / "examples.html").read_bytes()
            else:
                assert sha(item) == manifest["games"][item.stem]["html"]
    games = read(HERE / "evidence.json")["trials"]
    for game, name in [("cloud", "cloud2"), ("snow", "snow1")]:
        assert manifest["games"][game + "-original"]["source"] == games[name]["mind"]["revision"]

    matches, total, snow = 0, 0, Counter()
    hints = {}
    shots = {}
    for width in (320, 390, 1440):
        for game, count in [("cloud", 19), ("snow", 11)]:
            item = proof["checks"][f"{game}-{width}"]
            pair = {}
            for version, suffix in [("original", "-original"), ("candidate", "")]:
                prefix = f"{game}{suffix}-{width}"
                log = results / (prefix + ".json")
                assert sha(log) == item[version]
                records = read(log)
                assert len(records) == count == item["routes"]
                assert sum(len(row["states"]) for row in records.values()) == item["compared_states"]
                for route, row in records.items():
                    assert len(row["states"]) == len(route) + 1
                    for label, digest in row["frames"].items():
                        ending = {"closed": route, "choice": "choice", "expanded": route + "-expanded"}[label]
                        file = results / f"{prefix}-{ending}.png"
                        assert sha(file) == digest
                        shots[file.stem] = digest
                    if game == "snow":
                        snow[version] += row["correct"]
                pair[version] = records
                total += count
            assert pair["original"].keys() == pair["candidate"].keys()
            for route, row in pair["candidate"].items():
                old = pair["original"][route]
                assert old["states"] == row["states"] and old["goal"] == row["goal"]
                matches += len(row["states"])
                hint = row.get("hint")
                assert not old.get("hint") and bool(hint) == (game == "cloud" and route in STARTS)
                if game == "cloud":
                    assert row["states"][-1]["sent"] == LEGAL[route]
                if hint:
                    alt = hint["route"]
                    gain = LEGAL[alt] - LEGAL[route]
                    assert gain == hint["gain"] and gain > 0
                    assert gain + LEGAL[route] == pair["candidate"][alt]["states"][-1]["sent"]
                    assert [n for n, (a, b) in enumerate(zip(route, alt, strict=True), 1) if a != b] == hint["stations"]
                    assert hints.setdefault(route, hint) == hint
            assert item["hints"] == (18 if game == "cloud" else 0)
    assert total == 180 and len(hints) == 18 and matches == 495
    assert snow == {"original": 15, "candidate": 33}
    # Same viewport and same route in every comparison. No post-processing of individual frames.
    tiles = []
    for game, label in [("cloud", "choice"), ("cloud", "12121"), ("cloud", "12121-expanded"),
                        ("snow", "22"), ("snow", "1122")]:
        for suffix in ["-original", ""]:
            state = label.removesuffix("-expanded") if suffix else label
            name = f"{game}{suffix}-390-{state}"
            assert name in shots
            tiles.append(name)
    collage = Image.new("RGB", (390 * len(tiles), 844))
    for n, tile in enumerate(tiles):
        with Image.open(results / (tile + ".png")) as frame:
            assert frame.size == (390, 844)
            collage.paste(frame, (390 * n, 0))
    stream = io.BytesIO()
    collage.save(stream, format="WEBP", quality=92, method=6)
    save(output / "changes.webp", stream.getvalue())
    save(output / "examples.zip", (folder / "examples.zip").read_bytes())
    proof.update(rounds=total, paired_states=matches, hints=hints, correct_snow_subtitles=snow,
                 tiles=tiles, frames=shots, image_sha256=sha(output / "changes.webp"))
    save(output / "examples.json", (json.dumps(proof, ensure_ascii=False, indent=2) + "\n").encode())
    print(total, "rounds,", matches, "matching paired states,", len(hints), "distinct hints,", snow)


def touch_checks():
    """Keep the fixed and rotating viewport denominators separate in the offline page."""
    source = OUTPUT / "rotation.json"
    study = read(source)
    assert study["trials"] == sha(HERE / "evidence.json")
    assert study["protocol"] == sha(HERE / "rotation.py")
    rows = {}
    for arm in ("mind", "codex"):
        for view, total in study["totals"][arm].items():
            samples = [r for tag, r in study["records"].items() if tag.endswith(f"-{arm}-{view}")]
            assert len(samples) == total["complete"] == total["pairs"] == 4
            assert all(not s["issues"] and s["complete"] and all(t["match"] for t in s["outcomes"])
                       for s in samples)
            for key in ("rounds", "targets", "size44", "center", "inside", "hit9"):
                assert sum(s[key] for s in samples) == total[key]
            assert total["targets"] == total["center"] == total["inside"] == total["hit9"]
            misses = [f for s in samples for f in s["flags"] if not f["size44"]]
            assert len(misses) == total["targets"] - total["size44"]
            groups = Counter("option" if f["button"] in ("k1", "k2", "k3") else f["button"] for f in misses)
            assert set(groups) <= {"option", "start", "undo", "replay"}
            rows.setdefault(view, {})[arm] = dict(rounds=total["rounds"], targets=total["targets"],
                                                   passed=total["size44"], misses=groups)
    assert set(rows) == {"390-fixed", "390-turn", "320-fixed", "320-turn"}
    return dict(sha256=sha(source), rows=rows)


def search(source, output, notes=None, suite=None):
    record = read(source)
    assert record["revision"] == read(HERE / "evidence.json")["trials"]["cloud2"]["mind"]["revision"]
    assert record["budget"] == 4 and record["seed"] == 123 and set(record["starts"]) == STARTS
    cases = {}
    for device in DEVICES:
        totals = record["totals"][device]
        stats, diffs, order = {key: Counter() for key in ARMS}, Counter(), Counter()
        issues = {key: Counter() for key in ARMS}
        for start, devices in sorted(record["starts"].items()):
            pair = devices[device]
            assert sorted(pair["order"]) == list(ARMS) and pair["attempts"] >= 1
            order[pair["order"][0]] += 1
            view = cases.setdefault(start, {})[device] = {}
            for key in ARMS:
                item = pair[key]
                steps = item["trials"]
                assert 1 <= len(steps) == item["pages"] <= 4 and steps[0]["played"] == start
                assert len(set(t["report_sha"] for t in steps)) == len(steps)
                assert item["improved"] == (item["status"] == "confirmed") == (item["best"] > LEGAL[start])
                assert item["optimum"] == (item["best"] == BEST)
                if item["improved"]:
                    assert steps[-1]["score"] == item["best"] == max(t["score"] for t in steps if t["score"] is not None)
                    assert any(t.get("played") == steps[-1]["played"] for t in steps[1:-1])
                else:
                    assert item["best"] == LEGAL[start]
                minimal = []
                for t in steps:
                    if t["score"] is None:
                        assert t["problem"] in {"unfinished", "unavailable", "other"}
                        issues[key][t["problem"]] += 1
                    else:
                        assert t["phase"] == "end" and LEGAL[t["played"]] == t["score"]
                    minimal.append([t["input"], t.get("played"), t["score"], t.get("problem")])
                view[key] = dict(status=item["status"], best=item["best"], trials=minimal)
                stats[key].update({k: item[k] for k in ("improved", "optimum", "pages", "best")})
            diff = pair["search"]["best"] - pair["control"]["best"]
            diffs["better" if diff > 0 else "worse" if diff < 0 else "tied"] += 1
        assert order == {"search": 9, "control": 9}
        for key in ARMS:
            expected = totals[key]
            assert expected["starts"] == 18 and expected["issues"] == issues[key]
            assert all(expected[k] == v for k, v in stats[key].items())
        assert diffs == Counter(totals["pair"])
    payload = dict(sha256=sha(source), totals=record["totals"], routes=cases)
    if notes:
        advice = read(notes)
        assert advice["audit_sha"] == sha(source) and advice["source"] == record["source"]
        assert set(advice["cases"]) == STARTS
        for start, entries in advice["cases"].items():
            for device in DEVICES:
                search_info = entries[device]["search"]
                raw = cases[start][device]["search"]
                assert search_info["best"] == raw["best"] and search_info["status"] == raw["status"]
                assert isinstance(search_info["suggestion"], str) and search_info["suggestion"]
                if "changes" in search_info:
                    swing = search_info["changes"]
                    assert len(swing["start"]) == len(swing["candidate"]) == 5
                    assert swing["start"][-1] == LEGAL[start] and swing["candidate"][-1] == raw["best"]
                raw.update(advice=search_info["suggestion"], changes=search_info.get("changes"))
        payload.update(notes=sha(notes))
    if suite:
        scorecard = read(suite)
        cloud = scorecard["builds"]["cloud"]
        assert notes and cloud["sha256"] == sha(source) and cloud["notes_sha256"] == sha(notes)
        assert cloud["devices"] == record["totals"]
        builds = {}
        assert set(scorecard["builds"]) == {"cloud", "new3", "new4", "focus14"}
        for name, entry in scorecard["builds"].items():
            assert sha(suite.parent / (entry["source"] + ".json")) == entry["sha256"]
            assert sha(suite.parent / f"notes-{name}.json") == entry["notes_sha256"]
            builds[name] = dict(totals=entry["overall"], pairs=entry["comparisons"], maximum=entry["maximum"],
                                devices=entry["devices"])
        payload.update(suite=sha(suite), builds=builds, both=scorecard["two_candidates"],
                       source=scorecard["source"], touch=touch_checks())
    script = "window.playStudy=" + json.dumps(payload, separators=(",", ":"), allow_nan=False) + ";\n"
    save(output / "results.js", script.encode())
    print(sha(source), "verified", len(cases), "pairs for each input device")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--examples", type=Path, nargs=2, metavar=("BUNDLE", "REPLAYS"))
    parser.add_argument("--search", type=Path)
    parser.add_argument("--notes", type=Path)
    parser.add_argument("--scorecard", type=Path)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    args = parser.parse_args()
    if not __debug__ or not (args.examples or args.search):
        parser.error("Enable assertions. Select --examples and/or --search.")
    if (args.notes or args.scorecard) and not args.search or args.scorecard and not args.notes:
        parser.error("Select --search together with --notes, then optionally --scorecard.")
    args.output.mkdir(exist_ok=True, parents=True)
    if args.examples:
        examples(*args.examples, args.output)
    if args.search:
        search(args.search, args.output, args.notes, args.scorecard)
