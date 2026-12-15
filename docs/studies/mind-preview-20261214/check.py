"""Use the original independent routes on the finished revisions. No model calls."""
import argparse
import asyncio
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
import replay

ROOT = HERE.parents[2] / ".validation/fh19"
SPEC = replay.read(HERE / "protocol.json")


async def check(name, arm):
    folder = ROOT / ("reference" if arm == "codex" else "live") / arm / name
    game = replay.source(folder, arm, name)
    assert game is not None and (game / "index.html").is_file()
    case = name[:-1]
    print("checking", name, arm, flush=True)
    for mode in (("proof", "timing") if "times" in replay.CASES[case] else ("proof",)):
        out = folder / mode
        for w in replay.VIEWPORTS:
            for i in range(len(replay.CASES[case]["paths"])):
                for recover in (False, True, True):
                    await replay.one(replay.DEFAULT_BROWSER, game, out, case, i, w, recover, mode == "timing")
                    item, location = replay.evidence_for(out / f"{w}-{i}")
                    if not replay.transport_failure(replay.measured_report(item, location)):
                        break
                else:
                    raise RuntimeError("Browser disconnected three times")


def copy_reference():
    original = HERE.parents[2] / ".validation/rj17/codex"
    dest = ROOT / "reference/codex"
    fixed = replay.read(original / "conditions.json")
    assert fixed["cases_sha"] == replay.read(ROOT / "conditions.json")["book"]
    assert fixed["model"] == SPEC["model"] and fixed["limits"] == SPEC["limits"]
    dest.mkdir(parents=True, exist_ok=True)

    def copy(file):
        target = dest / file.relative_to(original)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        assert replay.sha(file) == replay.sha(target)

    copy(original / "conditions.json")
    for name in SPEC["cases"]:
        game = replay.source(original / name, "codex", name)
        assert game == (original / name / "game").resolve()
        copy(original / name / "result.json")
        for path in game.rglob("*"):
            if path.is_file():
                assert not path.is_symlink() and path.resolve().is_relative_to(game)
                copy(path)
        assert replay.source_revision(replay.source(dest / name, "codex", name)) == replay.source_revision(game)


async def run(wait, codex=False):
    assert replay.sha(replay.DEFAULT_BROWSER) == replay.read(ROOT / "paired.json")["browser"]
    if codex:
        copy_reference()
        for name in SPEC["cases"]:
            await check(name, "codex")
        return
    for name, arm in SPEC["order"]:
        done = ROOT / "live" / arm / name / "audit.json"
        if wait:
            for _ in range(210):
                if done.is_file():
                    break
                await asyncio.sleep(5)
            if not done.is_file():
                raise TimeoutError((name, arm))
        if done.is_file():
            await check(name, arm)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--wait", action="store_true")
    parser.add_argument("--codex", action="store_true", help="Recheck a local copy of the four archived Codex outputs")
    args = parser.parse_args()
    asyncio.run(run(args.wait, args.codex))
