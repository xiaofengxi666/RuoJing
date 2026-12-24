"""Serial local replay against final project hashes, with no model access."""
import argparse
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import suite, verify
from pilot import EDGE, STARTERS, WORK, check, read, save, sha, starter
from trial_record import INTERRUPTED, generation_record


async def replay(watch=False, controls=False):
    book = check()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash
    from ruojing.playtest_assets import source_revision
    if source_hash(WORK / "after") != book["sources"]["after"]:
        raise ValueError("Unexpected replay source")
    if controls:
        for key in STARTERS:
            with TemporaryDirectory(dir=WORK) as tmp:
                game = Path(tmp) / "game"
                game.mkdir()
                (game / "index.html").write_bytes(starter(key))
                data = await verify(str(EDGE), game, Path(tmp) / "out", key, source_revision(game))
                if not all(r["ok"] == name.startswith("base/") for name, r in data["routes"].items()):
                    raise ValueError("Unexpected starter verdict")
                print(key, data["routes"])
        return
    inspection = read(WORK / "inspected.json")
    if sha(WORK / "frozen.json") != inspection["sha256"]:
        raise ValueError("Frozen schedule changed")
    while True:
        complete = 0
        for job in book["jobs"]:
            folder = WORK / "runs" / job["id"]
            if job["id"] not in INTERRUPTED and not (folder / "generation.json").exists():
                continue
            record = generation_record(folder)
            key = job["case"]
            game = folder / "home/projects" / record["project_id"] / "game"
            if (record["case"] != key or record["arm"] != job["arm"]
                    or read(folder / "attempt.json")["job"] != job["sha256"]
                    or record["initial"] != inspection["initial"][key]["initial"]
                    or record["game"] != game.relative_to(folder).as_posix()
                    or not game.resolve().is_relative_to(folder) or record["budget"] != job["max_run_tokens"]):
                raise ValueError("Generation mismatch " + job["id"])
            dest = folder / "audit.json"
            if not dest.exists():
                out = folder / "independent"
                result = await verify(str(EDGE), game, out, key, record["final"])
                save(dest, result)
                print(job["id"], key, job["arm"], record["accepted"], result["ok"],
                      [k for k, r in result["routes"].items() if not r["ok"]], flush=True)
            result = read(dest)
            if (result["revision"] != record["final"] or len(result["routes"]) != 2 * len(suite()[key])
                    or result["ok"] != all(v["ok"] for v in result["routes"].values())):
                raise ValueError("Replay mismatch " + job["id"])
            complete += 1
        if complete == len(book["jobs"]) or not watch:
            print("Complete", complete)
            return
        await asyncio.sleep(10)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--watch", action="store_true", help="Wait for all 48 generations")
    parser.add_argument("--controls", action="store_true", help="Test old games against base and edit requirements")
    args = parser.parse_args()
    asyncio.run(replay(args.watch, args.controls))
