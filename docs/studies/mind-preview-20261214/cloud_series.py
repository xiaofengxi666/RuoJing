"""Local exploratory sample, never pooled with the paired trial. Same desktop action for every game."""
import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
import replay

BASE = HERE.parents[2] / ".validation"
DATA = BASE / "fh19"
TARGET = DATA / "cloud-series"


async def main():
    folders = [(f"{arm}{i}", f"rj17/{arm}", "cloud" + str(i), arm)
               for arm in ("codex", "mind") for i in (1, 2, 3)]
    folders += [("guided", "rj18/guided", "cloud1", "guided"),
                ("self", "fh19/live/self", "cloud1", "self"), ("notes", "fh19/live/notes", "cloud1", "notes")]
    assert replay.sha(replay.DEFAULT_BROWSER) == replay.read(DATA / "paired.json")["browser"]
    plan = replay.plan("cloud", 0, 1440)
    steps = plan.steps[:next(i for i, a in enumerate(plan.steps) if a.label == "play-0-0") + 1]
    scenario = plan.model_copy(update={"steps": steps})
    results = {}
    for label, folder, name, arm in folders:
        source = BASE / folder / name
        game = replay.source(source, arm, name)
        revision = replay.source_revision(game)
        orig = replay.read(source / ("result.json" if arm == "codex" else "generation.json"))
        assert orig["model"] == "gpt-6.3-astra"
        path = TARGET / label
        data = path / "sample.json"
        if not data.is_file():
            trial = await replay.run_scenario(str(replay.DEFAULT_BROWSER), game, path, scenario,
                                               require_performance=False, require_audio=False)
            assert trial["ok"] and not trial["errors"]
            shot = trial["screenshots"][-1]
            assert shot["label"] == "play-0-0"
            replay.save(data, dict(file=shot["file"], sha=replay.sha(path / shot["file"]),
                                   steps=[s["action"] for s in trial["steps"]], revision=revision))
        item = replay.read(data)
        assert item["steps"] == [s.model_dump() for s in steps] and item["revision"] == revision
        file = path / item["file"]
        assert replay.sha(file) == item["sha"]
        results[label] = dict(file=file.relative_to(BASE).as_posix(), sha=item["sha"],
                              revision=revision, original=(source.relative_to(BASE).as_posix()))
        print(label, "matched", flush=True)
    replay.save(TARGET / "frames.json", results)


if __name__ == "__main__":
    asyncio.run(main())
