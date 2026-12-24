"""Test the pre-rollback stamp revision in isolation, without changing the actual score or project."""
import argparse
import asyncio
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from driver import WORK, freeze, read, save, validate

freeze.WORK = WORK
sys.path.insert(0, str(WORK / "after/core"))
import verify


def candidate():
    folder = WORK / "runs/stamp/after"
    g = read(folder / "generation.json")
    game = (folder / g["game"]).resolve()
    assert game.is_relative_to(folder)
    run = read(game.parent / "runs" / (g["run_id"] + ".json"))
    change, = run["champion"]["restores"]
    assert change["restored_revision"] == g["final"] == g["initial"] == verify.source_revision(game)
    assert change["from_revision"] != g["final"]
    log, = (game.parent / "runtime/rollouts").glob("*/*.jsonl")
    rows = (json.loads(x) for x in log.read_bytes().splitlines())
    write, = [r["data"] for r in rows if r["type"] == "tool.completed" and r["data"]["ok"]
              and r["data"]["call"]["name"] in ("edit_file", "write_file")]
    args = json.loads(write["call"]["arguments"])
    assert write["key"] == "7:0" and args["path"] == "index.html"
    assert all(row["ok"] and row["revision"] == change["from_revision"]
               for row in run["tasks"][0]["engine_checks"].values())
    return game, change, args["content"].encode("utf8")


async def inspect(write=False):
    plan = validate()
    assert verify.source_hash(WORK / "after") == plan["sources"]["after"]
    game, change, html = candidate()
    revision = change["from_revision"]
    target = WORK / "checkpoint/stamp/after"
    with TemporaryDirectory(dir=WORK) as tmp:
        alt = shutil.copytree(game, Path(tmp) / "game")
        (alt / "index.html").write_bytes(html)
        assert verify.source_revision(alt) == revision
        if write:
            target.mkdir(parents=True, exist_ok=False)
            rows = {}
            for device in ("desktop", "mobile"):
                for route in verify.SUITE["routes"]["stamp"]:
                    rows[device + "/" + route] = await verify.probe(alt, target, "stamp", route, device)
            save(target / "results.json", dict(revision=revision, ok=all(r["ok"] for r in rows.values()), rows=rows))
        assert verify.source_revision(alt) == revision
    assert verify.source_revision(game) == change["restored_revision"]
    import analyze
    analyze.WORK = WORK
    print("Pre-rollback only", analyze.replay("stamp", "after", revision, "checkpoint"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--record", action="store_true", help="Capture the separate diagnostic routes once")
    asyncio.run(inspect(parser.parse_args().record))
