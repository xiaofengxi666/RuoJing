"""Publish browser stills and offline HTML from verified local files. No network access."""
import argparse
import base64
import io
import json
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from driver import CASES, OLD, PREVIOUS, WORK, freeze, read, sha, validate
from results import PAST, totals
from checkpoint import candidate
from ruojing.playtest_assets import source_revision
from ruojing.web_quality_benchmark import source_hash

SCENES = {
    "loom": ("织毯接梭", "active", (0, 2, 4), "接住第一枚梭子"),
    "wind": ("云端风闸", "immediate", (0, 2, 4), "放行第一架邮机"),
    "radio": ("山谷译电", "repair", (0, 2, 3), "选择联系桥工"),
    "stamp": ("错版邮票", "revise", (0, 3, 5), "尝试撤回盖章"),
}


def publish(name, content):
    dest = HERE / name
    if dest.exists():
        assert dest.read_bytes() == content, name
    else:
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open("xb") as out:
            out.write(content)


def data_url(mime, data):
    return "data:" + mime + ";base64," + base64.b64encode(data).decode("ascii")


def portable(case, row):
    base = WORK / "runs" / case / "after"
    game = (base / read(base / "generation.json")["game"]).resolve()
    assert game.is_relative_to(base) and source_revision(game) == row["final"]
    if case == "stamp":
        _, change, body = candidate()
        assert change["from_revision"] == row["rollback"]["before"]
        publish("stamp-before-rollback.html", body)
        assert sha(HERE / "stamp-before-rollback.html") == row["rollback"]["html_sha256"]
        return "stamp-before-rollback.html"
    html = (game / "index.html").read_text("utf8")
    css = (game / "style.css").read_text("utf8")
    script = (game / "src/main.js").read_text("utf8")
    if case == "wind":
        vendor = game / "vendor"
        bootstrap = (vendor / "ruojing-bootstrap.js").read_text("utf8")
        for lib in ("production", "synth", "coplay"):
            name = f"ruojing-{lib}.js"
            source = (vendor / name).read_text("utf8")
            if lib == "production":
                loc = 'new URL("../tuning.json", import.meta.url)'
                assert source.count(loc) == 1
                source = source.replace(loc, json.dumps(data_url("application/json", (game / "tuning.json").read_bytes())))
            assert bootstrap.count("./" + name) == 1
            bootstrap = bootstrap.replace("./" + name, data_url("text/javascript", source.encode("utf8")))
        plane = "new URL('../assets/plane.svg', import.meta.url).href"
        module = "../vendor/ruojing-bootstrap.js"
        assert script.count(plane) == script.count(module) == 1
        script = script.replace(plane, json.dumps(data_url("image/svg+xml", (game / "assets/plane.svg").read_bytes())))
        script = script.replace(module, data_url("text/javascript", bootstrap.encode("utf8")))
    assert "</style" not in css.lower() and "</script" not in script.lower()
    for tag, inline in (('<link rel="stylesheet" href="style.css">', "<style>" + css + "</style>"),
                        ('<script type="module" src="src/main.js"></script>', '<script type="module">' + script + "</script>")):
        assert html.count(tag) == 1
        html = html.replace(tag, inline)
    publish(case + ".html", html.encode("utf8"))
    return case + ".html"


def frames(case, mode):
    _, route, indices, _ = SCENES[case]
    all_devices = []
    for device in ("mobile", "desktop"):
        if mode == "past":
            paths = [f"../{PREVIOUS.name}/frames/{case}-{device}-{i:02d}.webp" for i in indices]
            for path in paths:
                with Image.open(HERE / path) as img:
                    img.verify()
            all_devices.append(paths)
            continue
        root = OLD.with_name("f21e") if mode == "quick" else WORK
        tag = "audit" if mode == "quick" else mode
        folder = root / tag / case / "after" / device / route
        shots = read(folder / "observations.json")["screenshots"]
        chosen = indices
        if case == "stamp" and mode == "audit" and device == "mobile":
            # The original game lacks the undo button, so the touch route stopped early.
            chosen = (0, 2, 3)
        paths = []
        for i in chosen:
            shot = shots[i]
            assert shot["file"] == f"frame-{i:02d}.png"
            with Image.open(folder / shot["file"]) as image:
                rgb = image.convert("RGB")
            rgb.thumbnail((1200, 900), Image.Resampling.LANCZOS)
            stream = io.BytesIO()
            rgb.save(stream, format="WEBP", quality=84, method=5)
            path = f"frames/{case}-{mode}-{device}-{i:02d}.webp"
            publish(path, stream.getvalue())
            paths.append(path)
        all_devices.append(paths)
    return all_devices


def score(row):
    return dict(verified=row["verified"], entry=row["first_entry"], play=row["first_play"],
                routes=sum(r[2] for r in row["audit"]["rows"].values()), count=len(row["audit"]["rows"]),
                reviews=len(row["reviews"]), calls=row["calls"], verify=row["phase_used"]["verify"], raw=row["raw"])


def main():
    plan = validate()
    assert source_hash(WORK / "after") == plan["sources"]["after"]
    evidence = read(HERE / "evidence.json")
    assert evidence["source"] == plan["sources"]["after"] and evidence["prior"] == sha(PREVIOUS / "evidence.json")
    games = []
    for case in CASES:
        row = evidence["samples"][case]
        name, _, _, action = SCENES[case]
        past, current = score(PAST["samples"][case]), score(row)
        normal = [frames(case, "quick" if case == "wind" else "past"), frames(case, "audit")]
        variant = None
        if case == "wind":
            variant = [frames(case, "past"), frames(case, "recheck")]
        if case == "stamp":
            variant = [normal[0], frames(case, "checkpoint")]
        games.append(dict(key=case, name=name, action=action, stats=[past, current], images=normal,
                          extra=variant, link=portable(case, row)))
    data = dict(games=games, totals=[totals(PAST), totals(evidence)])
    raw = (HERE / "page.html.in").read_text("utf8")
    assert raw.count("__DATA__") == 1
    page = raw.replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    publish("index.html", page.encode("utf8"))
    print("Verified four portable games and", len(list((HERE / "frames").glob("*.webp"))), "local frames")


if __name__ == "__main__":
    main()
