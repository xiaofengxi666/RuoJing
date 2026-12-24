"""Repeat only the four prior 'after' jobs with the five verification changes.
The shared worker requires a single explicit case and an exclusive attempt marker.
"""
import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PRIOR = HERE.parent / "fresh-delivery-20261221"
sys.path.insert(0, str(PRIOR))
import freeze

ROOT = freeze.ROOT
OLD = freeze.WORK
WORK = OLD.with_name("f21c")
freeze.WORK = WORK
CASES = ("loom", "wind", "radio", "stamp")
CHANGED = ("runtime/agent.py", "runtime/budget.py", "runtime/draft_context.py",
           "runtime/tools.py", "tools/playtest.py")
read, save, sha = freeze.read, freeze.save, freeze.sha


def inputs():
    plan = read(OLD / "frozen.json")
    book = read(PRIOR / "evidence.json")
    if sha(OLD / "frozen.json") != book["frozen"] or plan["model"] != freeze.MODEL:
        raise SystemExit("Original manifest changed")
    if sha(PRIOR / "verify.py") != book["verifier"] or any(
            sha(PRIOR / name) != digest for name, digest in plan["files"].items()):
        raise SystemExit("Frozen worker, suite or verifier changed")
    return plan


def prepare():
    prior = inputs()
    sys.path.insert(0, str(OLD / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(OLD / "after") != prior["sources"]["after"]:
        raise SystemExit("Original after build changed")
    WORK.mkdir(exist_ok=False)
    source = WORK / "after"
    shutil.copytree(OLD / "after", source)
    manifest = read(source / "manifest.json")
    patch = {}
    for name in CHANGED:
        path = "core/ruojing/" + name
        old = sha(source / path)
        if old != manifest["files"][path] or old == sha(ROOT / path):
            raise SystemExit("Unexpected input " + path)
        shutil.copyfile(ROOT / path, source / path)
        manifest["files"][path] = sha(source / path)
        patch[name] = dict(before=old, after=manifest["files"][path])
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    current = source_hash(source)
    plan = dict(model=prior["model"], browser=prior["browser"], files=prior["files"],
                prior=prior["sources"]["after"], sources=dict(after=current), modules=patch,
                driver=sha(Path(__file__)), jobs=[])
    for row in prior["jobs"]:
        if row["arm"] != "after":
            continue
        job_path = Path("runs") / row["case"] / "after" / "job.json"
        if sha(OLD / job_path) != row["sha256"]:
            raise SystemExit("Parent job changed")
        spec = read(OLD / job_path)
        if spec["source"] != plan["prior"]:
            raise SystemExit("Parent build mismatch")
        (WORK / job_path).parent.mkdir(parents=True)
        save(WORK / job_path, dict(spec, source=current))
        plan["jobs"].append(dict(row, sha256=sha(WORK / job_path)))
    if tuple(job["case"] for job in plan["jobs"]) != CASES:
        raise SystemExit("Unexpected case set")
    save(WORK / "frozen.json", plan)
    print("Prepared", current, sha(WORK / "frozen.json"))


def validate():
    prior = inputs()
    plan = read(WORK / "frozen.json")
    if plan["driver"] != sha(Path(__file__)) or plan["files"] != prior["files"]:
        raise SystemExit("Frozen inputs changed")
    if tuple(r["case"] for r in plan["jobs"]) != CASES or set(plan["modules"]) != set(CHANGED):
        raise SystemExit("Unexpected job set")
    if not Path(plan["browser"]).is_file():
        raise SystemExit("Original browser required")
    for row in plan["jobs"]:
        rel = Path("runs") / row["case"] / "after" / "job.json"
        old, = [j for j in prior["jobs"] if j["case"] == row["case"] and j["arm"] == "after"]
        if (row["arm"] != "after" or sha(OLD / rel) != old["sha256"] or sha(WORK / rel) != row["sha256"]
                or read(WORK / rel) != dict(read(OLD / rel), source=plan["sources"]["after"])):
            raise SystemExit("Unmatched job")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["prepare", "preflight", "live", "audit", "waits"])
    parser.add_argument("case", nargs="?", choices=CASES)
    args = parser.parse_args()
    if args.action == "prepare":
        return prepare()
    plan = validate()
    if args.action in ("preflight", "live"):
        import worker
        if args.action == "live" and not args.case:
            raise SystemExit("One explicit job required")
        if args.action == "preflight":
            worker.config_key()  # Check configured model and presence without printing or sending credentials.
        sys.argv = [worker.__file__, "after", args.case or "all"]
        if args.action == "live":
            sys.argv.append("--live")
        worker.main()
    else:
        if not args.case or (args.action == "waits" and args.case != "wind"):
            raise SystemExit("Specify one case, extra waits only apply to wind")
        import asyncio
        import verify
        if verify.source_hash(WORK / "after") != plan["sources"]["after"]:
            raise SystemExit("Changed source")
        asyncio.run(verify.verify(args.case, "after", "recheck" if args.action == "waits" else "audit"))


if __name__ == "__main__":
    main()
