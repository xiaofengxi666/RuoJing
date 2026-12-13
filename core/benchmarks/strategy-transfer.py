"""Replay the published strategy-transfer games without a model or the original workspaces."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.benchmark import save
from ruojing.playtesting import PlayScenario, run_scenario


HERE = Path(__file__).parent
LEVELS = {"01": "port", "02": "fork", "03": "surge", "04": "ice"}
ICE = {"A": [("wait", 150), ("right", 360)], "C": [("right", 360), ("right", 360)],
       "B": [("right", 360), ("down", 230), ("right", 250), ("up", 240)]}
SUFFIX = [("down", 220), ("left", 380), ("right", 380), ("up", 300)]


def unpack(output, record):
    archive = HERE / "strategy-transfer-play-20261212.zip"
    if hashlib.sha256(archive.read_bytes()).hexdigest() != record["archive_sha256"]:
        raise ValueError("试玩包指纹不匹配")
    with ZipFile(archive) as bundle:
        for name, digest in record["files"].items():
            content = bundle.read(name)
            if hashlib.sha256(content).hexdigest() != digest:
                raise ValueError(f"单文件指纹不匹配：{name}")
            version = "new" if name.endswith("-模型改版.html") else "old"
            (output / f"{LEVELS[name[:2]]}-{version}.html").write_bytes(content)


def route(identity, device, branch, ice, sequence):
    def press(control, duration=150, label=None):
        if ice and device == "desktop" and control not in {"start", "restart"}:
            key = "Space" if control == "wait" else "Arrow" + control.title()
            return dict(action="key", key=key, label=label or control, duration_ms=duration)
        return dict(action="touch" if device == "mobile" else "click", selector="#" + control,
                    label=label or control, duration_ms=duration)

    steps = [press("start")]
    if ice:
        moves = ICE[branch] + ([] if branch == "B" else SUFFIX)
        for index, (control, duration) in enumerate(moves):
            label = "choice-result" if index == int(branch != "B") else None
            if not index and branch != "B":
                label = "wait-turn" if branch == "A" else "strategy-move"
            steps.append(press(control, duration, label))
    else:
        steps.extend(press("build" if action == "B" else "upgrade") for action in sequence)
    for step in steps[:3] + [steps[-1]]:
        step["capture"] = True
    if not ice or branch != "C":
        steps.append(press("start" if ice and branch == "A" else "restart"))
    return PlayScenario(name=identity, device=device, seed=123 if ice else 817, standalone=True,
                        entry=identity.rsplit("-", 2)[0] + ".html", steps=steps)


async def replay(args, identity, expected):
    level, device, branch = identity.rsplit("-", 2)
    ice = level == "ice-new"
    scenario = route(identity, device, branch, ice, expected.get("sequence"))
    folder = args.output / identity
    raw = await run_scenario(args.browser, args.output, folder, scenario, extra_pages=0, require_audio=False,
                             require_performance=False, slide_choice=ice, strategy_move=1 if ice and branch == "C" else None)
    save(folder / "report.json", dict(raw, scenario=scenario.model_dump()))
    if not raw.get("ok") or any(raw.get(key) for key in ("errors", "blocked_inputs", "blocked_requests", "control_settle_timeouts")):
        return False
    states = [step["observation"]["state"] for step in raw["steps"]]
    if len(states) != len(scenario.steps) or states[0]["phase"] != "playing":
        return False
    reset = not ice or branch != "C"
    if reset and (states[-1]["turn"] != 0 or states[-1]["phase"] != "playing"):
        return False
    end = states[-2 if reset else -1]
    if ice:
        return all(end.get(key) == value for key, value in expected.items())
    return (states[0] == states[-1] and [state["score"] for state in states[1:-1]] == expected["scores"]
            and [state["energy"] for state in states] == [3, 2, 1, 0, 3]
            and all(end[key] == expected[key] for key in ("phase", "turn", "lives")))


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    record = json.loads((HERE / "strategy-transfer-20261212.json").read_text("utf8"))
    unpack(args.output, record)
    results = {}
    runs = list(record["runs"].items())
    for offset in range(0, len(runs), 2):
        pair = runs[offset:offset + 2]
        passed = await asyncio.gather(*(replay(args, name, expected) for name, expected in pair))
        results.update((name, ok) for (name, _), ok in zip(pair, passed))
        print(sum(results.values()), "/", len(results), "verified", flush=True)
    save(args.output / "results.json", results)
    if not all(results.values()):
        raise SystemExit("复跑不符：" + ", ".join(name for name, passed in results.items() if not passed))


if __name__ == "__main__":
    asyncio.run(main())
