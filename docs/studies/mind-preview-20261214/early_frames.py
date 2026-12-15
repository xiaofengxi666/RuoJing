"""Match the first saved Codex playtest on the shared draft and three finished games. Local Edge only."""
import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
import replay

BASE = HERE.parents[2] / ".validation"
DATA = BASE / "fh19"
TARGET = DATA / "early-match"
# Each index refers to an actual screenshot in the first archived playtest.
SHOTS = {"cloud1": 2, "fern1": 1, "ferry1": 2, "keys1": 3}


async def main():
    assert replay.sha(replay.DEFAULT_BROWSER) == replay.read(DATA / "paired.json")["browser"]
    result = {}
    for name, idx in SHOTS.items():
        archived = BASE / "rj17/codex" / name / "page1"
        record = replay.read(archived / "trial.json")
        chosen = record["screenshots"][idx]
        assert record["ok"] and not record["errors"]
        steps = [s["action"] for s in record["steps"][:chosen["step_index"] + 1]]
        scenario = replay.PlayScenario(name="test", device=record["device"], steps=steps, seed=123)
        info = result[name] = dict(device=record["device"], actions=len(steps), frames={})

        def add(arm, path, shot):
            file = path / shot["file"]
            assert shot["step_index"] == chosen["step_index"]
            info["frames"][arm] = dict(file=file.relative_to(BASE).as_posix(), sha=replay.sha(file))

        add("codex_first", archived, chosen)
        for label, folder, arm in (("draft", "probe/self", "self"), ("codex", "reference/codex", "codex"),
                                   ("self", "live/self", "self"), ("notes", "live/notes", "notes")):
            source = DATA / folder / name
            game = replay.source(source, arm, name)
            if label == "draft":
                revision = replay.source_revision(game)
                for branch in ("self", "notes"):
                    g = replay.read(DATA / "live" / branch / name / "generation.json")
                    assert g["free_creation"]["preview"]["revision"] == revision
            path = TARGET / name / label
            raw = path / "sample.json"
            if not raw.exists():
                sample = await replay.run_scenario(str(replay.DEFAULT_BROWSER), game, path, scenario,
                                                   require_performance=False, require_audio=False)
                assert sample["ok"] and not sample["errors"], (name, label, sample["errors"][:1])
                replay.save(raw, dict(revision=replay.source_revision(game), device=sample["device"],
                                      steps=[s["action"] for s in sample["steps"]], screenshots=sample["screenshots"]))
            data = replay.read(raw)
            assert data["revision"] == replay.source_revision(game) and data["device"] == record["device"]
            assert data["steps"] == [s.model_dump() for s in scenario.steps]
            add(label, path, data["screenshots"][-1])
            print(name, label, "matched", flush=True)
    replay.save(TARGET / "frames.json", result)


if __name__ == "__main__":
    asyncio.run(main())
