"""Make portable copies of the measured levels and check their real touch inputs."""
import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from PIL import Image

CORE = Path(__file__).resolve().parents[2] / "core"
sys.path.insert(0, str(CORE))

from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.rule_difficulty import run_difficulty


def standalone(game, seed):
    def read(name):
        return (game / name).read_text("utf8")

    main = "\n".join(line for line in read("src/main.js").splitlines() if not line.startswith("import "))
    main = main.replace("Math.floor(Math.random() * 4294967296)", str(seed))
    module = "\n".join([read("src/rules.js"), "const config = " + read("src/rules.json"),
                        "const tuning = " + read("tuning.json"), main])
    return read("index.html").replace('<script type="module" src="src/main.js"></script>',
                                      f'<script type="module">{module}</script>')


async def review(output, browser, rail=False):
    output.mkdir(parents=True, exist_ok=False)
    fixture = "mail_rail" if rail else "tide_balance"
    bundle = "rail" if rail else "tides"
    game = shutil.copytree(CORE / "tests/fixtures" / fixture, output / "game")
    proposal = await run_difficulty(game)
    if proposal["status"] != "suggested":
        raise ValueError(proposal["status"])
    files = {"before-1011.html": standalone(game, 1011)}
    if rail:
        files["before-1002.html"] = standalone(game, 1002)
        files["before-1012.html"] = standalone(game, 1012)
    change, = proposal["diff"]
    config = game / change["file"]
    values = json.loads(config.read_text("utf8"))
    values[change["key"]] = change["after"]
    config.write_text(json.dumps(values), encoding="utf8")
    replay = await run_difficulty(game, recheck=proposal)
    if replay["status"] != "verified":
        raise ValueError(replay["status"])
    for seed in (1011, 1012 if rail else 1015):
        files[f"after-{seed}.html"] = standalone(game, seed)
    if rail:
        files["after-1002.html"] = standalone(game, 1002)
        control = shutil.copytree(game, output / "layout-only")
        manual = {**change["after"], "mechanic": change["before"]["mechanic"]}
        (control / change["file"]).write_text(json.dumps({**values, change["key"]: manual}), encoding="utf8")
        files["layout-1002.html"] = standalone(control, 1002)
    for name, html in files.items():
        (output / name).write_text(html, encoding="utf8")

    if rail:
        routes = [("before-1011.html", ["north", "north", "south"], "won", 13),
                  ("after-1011.html", ["north"] * 3, "won", 12),
                  ("after-1011.html", ["south", "north", "north"], "won", 13),
                  ("before-1012.html", ["north"] * 3, "won", 14),
                  ("after-1012.html", ["north"] * 3, "won", 14),
                  ("after-1012.html", ["south", "north", "north"], "won", 13),
                  ("before-1002.html", ["north", "south", "south"], "won", 13),
                  ("layout-1002.html", ["south", "north", "south"], "lost", 11),
                  ("after-1002.html", ["south", "north", "south"], "won", 13)]
    else:
        routes = [("before-1011.html", ["east"] * 3, "won", 18), ("after-1011.html", ["east"] * 2, "lost", 6),
                  ("after-1011.html", ["west", "west", "east"], "won", 18), ("after-1015.html", ["east"] * 3, "won", 17)]
    columns = 3 if rail else len(routes)
    strip = Image.new("RGB", (390 * columns, 540 * (len(routes) // columns)))
    pages = []
    for index, (name, moves, ending, score) in enumerate(routes):
        steps = [dict(action="touch", selector="#" + move, label=move) for move in ["start", *moves]]
        steps[-1]["expect"] = dict(area="ending", path="phase", value=ending)
        if rail:
            rule = "离开车库时免费" if name.startswith("after") else "手动道岔"
            steps[0].update(capture=True, expect=dict(area="start", source="text", operator="contains", value=rule))
            receipt = f"送达 {score} 袋" if ending == "won" else "还差 1 袋"
            steps.append(dict(action="wait", duration_ms=300, label="receipt", expect=dict(
                area="ending", source="text", operator="contains", value=receipt)))
        steps.append(dict(action="inspect", label="score", expect=dict(area="ending", path="score", value=score)))
        scenario = PlayScenario(name=f"{fixture}-{index}", entry=name, standalone=True, device="mobile", steps=steps)
        folder = output / scenario.name
        page = await run_scenario(browser, output, folder, scenario)
        if not page["ok"] or page.get("blocked_requests"):
            raise ValueError((name, page["errors"], page["checks"]))
        state = page["steps"][-1]["observation"]["state"]
        pages.append(dict(file=name, moves=moves, state=state))
        with Image.open(folder / page["screenshots"][-1]["file"]) as image:
            strip.paste(image.crop((0, 152, 390, 692)), (390 * (index % columns), 540 * (index // columns)))
    strip.save(output / f"{bundle}.webp", lossless=True)
    report = dict(proposal=proposal, recheck=replay, pages=pages)
    with ZipFile(output / f"{bundle}.zip", "x", ZIP_DEFLATED) as archive:
        for name in files:
            archive.write(output / name, name)
        archive.writestr("results.json", json.dumps(report, ensure_ascii=False, indent=2))
    print(json.dumps(dict(change=change, episodes=proposal["episodes"] + replay["episodes"], pages=pages)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--rail", action="store_true")
    args = parser.parse_args()
    asyncio.run(review(args.output.resolve(), args.browser, args.rail))
