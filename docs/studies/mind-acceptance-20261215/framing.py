"""Recheck the same first two actions with the mobile framing hint on archived games."""
import argparse
import asyncio
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from choices import ARCHIVE, DEFAULT_BROWSER, GAMES
from replay import (DATA, VIEWPORTS, PlayScenario, plan, read, run_scenario, save, sha, source, source_revision)
from ruojing.mind_scene import scene_crop


def games():
    for name in GAMES:
        yield name, name, source(ARCHIVE / "mind" / name, "mind", name)
    sibling = ARCHIVE / "fix/siblings01/snow1"
    assert source_revision(sibling / "game") == read(sibling / "summary.json")["revision"]
    yield "snow-img", "snow1", sibling / "game"
    for name in ("snow1", "tram1", "pond1", "cloud2"):
        yield "rj17-" + name, name, source(DATA / "mind" / name, "mind", name)


async def measure(out, run):
    if run:
        out.mkdir(parents=True, exist_ok=False)
    results = {}
    for key, name, game in games():
        revision = source_revision(game)
        rows = {}
        for width, (device, height) in VIEWPORTS.items():
            directory = out / key / str(width)
            file = directory / "report.json"
            actions = plan(name[:-1], 0, width).steps
            scenario = PlayScenario(name="开局与首步", steps=[actions[0], actions[2]], device=device,
                                    seed=1701, width=width, height=height)
            if run:
                report = await run_scenario(str(DEFAULT_BROWSER), game, directory, scenario,
                                            production=True, require_audio=False, require_performance=False,
                                            mind_loop="preview", extra_pages=0)
                report.update(scenario=scenario.model_dump(), revision=revision)
                save(file, report)
            report = read(file)
            assert report["ok"] and not report["errors"] and not report.get("blocked_inputs")
            assert report.get("browser_runs", 1) == 1 and report["revision"] == revision
            assert report["scenario"] == scenario.model_dump(mode="json")
            assert [step["action"] for step in report["steps"]] == report["scenario"]["steps"]
            frames = report["screenshots"]
            assert [frame["step_index"] for frame in frames] == [-1, 0, 1]
            hint = scene_crop(report)
            rows[str(width)] = dict(report=sha(file), frames=[sha(directory / frame["file"]) for frame in frames],
                                    layer=hint["layer"] if hint else None, width=hint["width"] if hint else None,
                                    width_percent=hint["width_percent"] if hint else None)
            print(key, width, None if not hint else (hint["layer"], hint["width_percent"]), flush=True)
        assert source_revision(game) == revision
        results[key] = dict(revision=revision, views=rows)
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions are required")
    results = asyncio.run(measure(args.out, args.run))
    if args.save:
        save(HERE / "framing.json", results)
    elif not args.run:
        assert results == read(HERE / "framing.json")
