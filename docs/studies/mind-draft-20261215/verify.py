"""Read-only replays of the four Cloud Post artifacts. Requires local Edge, never an LLM."""
import argparse
import asyncio
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
import replay
import gallery

DATA = ROOT / ".validation/gm20"
LIVE = DATA / "trial/live"
ARCHIVE = ROOT / ".validation/rj17/codex/cloud1"
PREVIOUS = ROOT / ".validation/fh19/live/self/cloud1"
SOURCES = {"old": PREVIOUS, "codex": ARCHIVE, "draft": LIVE, "new": LIVE}
ROOM = DATA / "room"
CHECK = DATA / "check"
LABELS = ["初始画面", "play-0-0", "play-0-3", "result-0", "result-1"]


def artifact(name):
    folder = SOURCES[name]
    if name == "draft":
        game = LIVE / "draft"
        receipt = replay.read(LIVE / "submission.json")
        assert replay.source_revision(game) == receipt["revision"]
        assert replay.read(LIVE / "job.json")["prompt"] == replay.read(ARCHIVE / "result.json")["prompt"]
    else:
        game = replay.source(folder, name, "cloud1")
    assert game and (game / "index.html").is_file()
    assert not any(x.is_symlink() for x in game.rglob("*"))
    return game


def evidence(name):
    proof = CHECK / name / "proof"
    rev = replay.source_revision(artifact(name))
    routes = {}
    for width in replay.VIEWPORTS:
        for i in range(2):
            key = f"{width}-{i}"
            row, location = replay.evidence_for(proof / key)
            assert row["revision"] == rev
            scenario = replay.plan("cloud", i, width)
            assert row["scenario"] == scenario.model_dump(mode="json", exclude_none=True)
            report = replay.measured_report(row, location)
            result = replay.assess(replay.CASES["cloud"], scenario, i, report)
            assert row["passed"] == result["passed"]
            shot = row["attempts"][row["measured"]]
            for label, frame in shot["frames"].items():
                file = location / str(row["measured"]) / frame["file"]
                assert file.resolve().parent == (location / str(row["measured"])).resolve()
                assert replay.sha(file) == frame["sha256"], label
            routes[key] = dict(sha=shot["report_sha"], **result)
    return dict(revision=rev, routes=routes, passed=sum(r["passed"] for r in routes.values()))


async def verify(names, recover):
    for name in names:
        game = artifact(name)
        proof = CHECK / name / "proof"
        for width in replay.VIEWPORTS:
            for i in range(2):
                await replay.one(replay.DEFAULT_BROWSER, game, proof, "cloud", i, width, recover=recover)
        row = evidence(name)
        replay.save(CHECK / name / "results.json", row)
        print(name, row["passed"], "/ 6", {k: sum(len(r[k]) for r in row["routes"].values())
                                       for k in ("overflow", "small", "clipped")}, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("names", nargs="+", choices=tuple(SOURCES))
    parser.add_argument("--recover", action="store_true", help="Repeat confirmed browser disconnections only")
    args = parser.parse_args()
    asyncio.run(verify(args.names, args.recover))
