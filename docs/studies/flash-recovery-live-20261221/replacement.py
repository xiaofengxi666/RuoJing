"""One separately approved replacement for the interrupted wind job. Never rewrites the interrupted attempt."""
import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import trial
from trial import WORK, read, save, sha

EXTRA = WORK.with_name("f21e")
JOB = Path("runs/wind/after/job.json")


def original():
    plan = trial.validate()
    run = (WORK / JOB).parent
    if (run / "generation.json").exists() or not (run / "started.json").exists():
        raise SystemExit("Expected one interrupted attempt")
    trace = [json.loads(line)["event"] for line in (run / "requests.jsonl").read_bytes().splitlines()]
    if trace != ["request", "response", "usage"] * 2 + ["request"]:
        raise SystemExit("Prior attempt changed")
    row, = [j for j in plan["jobs"] if j["case"] == "wind"]
    return dict(plan, jobs=[row], interrupted_log=sha(run / "requests.jsonl"), replacement=sha(Path(__file__)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "live", "audit", "waits"))
    args = parser.parse_args()
    plan = original()
    if args.action == "prepare":
        EXTRA.mkdir(exist_ok=False)
        shutil.copytree(WORK / "after", EXTRA / "after")
        (EXTRA / JOB).parent.mkdir(parents=True)
        shutil.copyfile(WORK / JOB, EXTRA / JOB)
        save(EXTRA / "frozen.json", plan)
    if read(EXTRA / "frozen.json") != plan or sha(EXTRA / JOB) != plan["jobs"][0]["sha256"]:
        raise SystemExit("Unmatched replacement job")
    trial.freeze.WORK = EXTRA
    if args.action in ("prepare", "live"):
        sys.path.insert(0, str(WORK))
        import flash_worker
        sys.argv = [flash_worker.__file__, "after", "wind"]
        if args.action == "live":
            sys.argv.append("--live")
        flash_worker.main()
        return
    import verify
    if verify.source_hash(EXTRA / "after") != plan["sources"]["after"]:
        raise SystemExit("Changed source")
    asyncio.run(verify.verify("wind", "after", "recheck" if args.action == "waits" else "audit"))


if __name__ == "__main__":
    main()
