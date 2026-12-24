"""Render the offline comparison and export a portable copy of the delivered game."""
import argparse
import io
import json
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from trial import PRIOR, PREVIOUS, WORK, read, validate
from replacement import EXTRA
from gallery import SCENES


def publish(name, data, check):
    target = HERE / name
    if check:
        assert target.read_bytes() == data, name
    else:
        target.write_bytes(data)


def standalone(check, current):
    from ruojing.playtest_assets import source_revision

    base = WORK / "runs/radio/after"
    g = read(base / "generation.json")
    game = (base / g["game"]).resolve()
    assert game.is_relative_to(base) and current["radio"]["verified"]
    assert source_revision(game) == current["radio"]["final"]
    html = (game / "index.html").read_text("utf8")
    css = (game / "style.css").read_text("utf8")
    script = (game / "src/main.js").read_text("utf8")
    assert "</style" not in css.lower() and "</script" not in script.lower()
    for source, replacement in (
        ('<link rel="stylesheet" href="style.css">', '<style>' + css + '</style>'),
        ('<script type="module" src="src/main.js"></script>', '<script type="module">' + script + '</script>'),
    ):
        assert html.count(source) == 1
        html = html.replace(source, replacement)
    publish("radio.html", html.encode("utf8"), check)


def frames(case, device, current, check):
    _, route, _, indices = SCENES[case]
    if not current:
        if case == "wind" and device == "mobile":
            indices = (0, 1, 1)
        paths = [f"../{PREVIOUS.name}/frames/{case}-{device}-{i:02d}.webp" for i in indices]
        for path in paths:
            with Image.open(HERE / path) as image:
                image.verify()
        return paths
    source = (EXTRA / "recheck" if case == "wind" else WORK / "audit") / case / "after" / device / route
    shots = read(source / "observations.json")["screenshots"]
    paths = []
    for stage, index in enumerate(indices):
        shot = shots[index]
        assert shot["file"] == f"frame-{index:02d}.png"
        assert shot["state"]["phase"] == ("ready", "playing", "done")[stage]
        path = f"frames/{case}-{device}-{index:02d}.webp"
        with Image.open(source / shot["file"]) as original:
            frame = original.convert("RGB")
        frame.thumbnail((1200, 900), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        frame.save(buf, format="WEBP", quality=84, method=5)
        publish(path, buf.getvalue(), check)
        paths.append(path)
    return paths


def report(check):
    plan = validate()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    assert source_hash(WORK / "after") == source_hash(EXTRA / "after") == plan["sources"]["after"]
    old = read(PREVIOUS / "evidence.json")["samples"]
    new = read(HERE / "evidence.json")["samples"]
    standalone(check, new)
    if not check:
        (HERE / "frames").mkdir(exist_ok=True)
    games = []
    for case, (name, _, action, _) in SCENES.items():
        arms = []
        for current, row in enumerate((old[case], new[case])):
            audit = row["audit"]
            count = sum(x[2] for x in audit["rows"].values())
            start = row["first_entry"]
            if current:
                play = row["first_play"]
                reviews = len(row["reviews"])
            else:
                # Prior successful play_game calls all have matching, passing reports.
                trials = [t for t, ok in row["play_calls"] if ok]
                assert len(trials) == len(row["trial_checks"]) and all(p[1] for p in row["trial_checks"])
                play = min(trials, default=None)
                assert all(not r["ok"] or case == "stamp" for r in row["reviews"])
                reviews = 0
            arms.append(dict(
                ok=audit["ok"], verified=row["verified"], shown=row.get("recheck", audit)["ok"],
                routes=count, raw=row["raw"], reviews=reviews,
                stats=[f"第 {start} 轮" if start else "未写入", f"第 {play} 轮" if play else "未通过",
                       f"{count} / {len(audit['rows'])}", reviews, row["calls"],
                       f"{row['phase_used']['verify']:,}", f"{row['raw']:,}"],
                frames=[frames(case, device, current, check) for device in ("mobile", "desktop")]))
        games.append(dict(key=case, name=name, action=action, arms=arms, denied=new[case].get("denied")))
    pairs = list(zip(*(g["arms"] for g in games)))
    totals = {key: [sum(a[key] for a in arm) for arm in pairs] for key in ("verified", "ok", "routes", "raw", "reviews")}
    data = json.dumps(dict(totals=totals, games=games), ensure_ascii=False)
    style = (PRIOR / "report.template.html").read_text("utf8").split("<style>")[1].split("</style>")[0]
    html = (HERE / "report.template.html").read_text("utf8").replace("__STYLE__", style).replace("__DATA__", data)
    publish("index.html", html.encode("utf8"), check)
    print("Offline report", totals, len(list((HERE / "frames").glob("*.webp"))), "new frames")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Verify stills, page and game export")
    report(parser.parse_args().check)
