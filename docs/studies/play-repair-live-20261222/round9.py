"""Round nine: round eight's frozen build plus only the play-repair replay. Only 'live CASE' calls the provider."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "hidden-read-live-20261222"
sys.path[:0] = [str(HERE), str(PREVIOUS)]
import round8 as eighth
from round8 import CASES, ROOT, freeze, read, save, sha
import repair_patch

OLD = eighth.WORK
WORK = OLD.with_name("f22d")


def baseline():
    parent = eighth.validate()
    for case in CASES:
        if not (OLD / "runs" / case / "after/generation.json").is_file():
            raise SystemExit("Round eight is not finished: " + case)
    return parent


def changes():
    return {"core/ruojing/" + f: t.encode("utf8") for f, t in repair_patch.patched().items()}


def prepare():
    parent = baseline()
    sys.path.insert(0, str(OLD / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(OLD / "after") != parent["sources"]["after"]:
        raise SystemExit("Prior source changed")
    edits = changes()
    WORK.mkdir(exist_ok=False)
    source = shutil.copytree(OLD / "after", WORK / "after")
    manifest = read(source / "manifest.json")
    modules = {}
    for rel, content in edits.items():
        before = manifest["files"].get(rel)
        (source / rel).write_bytes(content)
        manifest["files"][rel] = sha(source / rel)
        modules[rel] = dict(before=before, after=manifest["files"][rel])
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    version = source_hash(source)
    shutil.copyfile(OLD / "flash_worker.py", WORK / "flash_worker.py")
    plan = dict(model=parent["model"], browser=parent["browser"], files=parent["files"], modules=modules,
                prior=parent["sources"]["after"], sources=dict(after=version), jobs=[],
                driver=sha(Path(__file__)), patch=sha(HERE / "repair_patch.py"), worker=parent["worker"])
    for item in parent["jobs"]:
        rel = Path("runs") / item["case"] / "after/job.json"
        (WORK / rel).parent.mkdir(parents=True)
        save(WORK / rel, dict(read(OLD / rel), source=version))
        plan["jobs"].append(dict(item, sha256=sha(WORK / rel)))
    save(WORK / "frozen.json", plan)
    validate()
    print("Frozen", version, sha(WORK / "frozen.json"))


def validate():
    parent = baseline()
    plan = read(WORK / "frozen.json")
    if (plan["driver"] != sha(Path(__file__)) or plan["patch"] != sha(HERE / "repair_patch.py")
            or plan["prior"] != parent["sources"]["after"] or plan["files"] != parent["files"]
            or plan["model"] != freeze.MODEL or plan["browser"] != parent["browser"]
            or not plan["worker"] == sha(WORK / "flash_worker.py") == parent["worker"]):
        raise SystemExit("Changed worker or manifest")
    old = read(OLD / "after/manifest.json")["files"]
    new = read(WORK / "after/manifest.json")["files"]
    edits = {rel: dict(before=old.get(rel), after=hashlib.sha256(c).hexdigest()) for rel, c in changes().items()}
    if (plan["modules"] != edits or new != {**old, **{r: m["after"] for r, m in edits.items()}}
            or len(edits) != 3 or any(m["before"] == m["after"] for m in edits.values())):
        raise SystemExit("Unexpected source changes")
    for row, original in zip(plan["jobs"], parent["jobs"], strict=True):
        rel = Path("runs") / original["case"] / "after/job.json"
        job = read(WORK / rel)
        if (row != dict(original, sha256=sha(WORK / rel))
                or job != dict(read(OLD / rel), source=plan["sources"]["after"])
                or (job["max_requests"], job["max_run_tokens"], job["timeout"]) != (16, 200000, 900)):
            raise SystemExit("Changed job")
    return plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("prepare", "preflight", "live", "audit", "waits"))
    parser.add_argument("case", nargs="?", choices=CASES)
    args = parser.parse_args()
    if args.action == "prepare":
        return prepare()
    plan = validate()
    freeze.WORK = WORK
    if args.action in ("audit", "waits"):
        if not args.case or (args.action == "waits" and args.case != "wind"):
            raise SystemExit("Specify one case, extra waits only apply to wind")
        sys.path.insert(0, str(WORK / "after/core"))
        import verify
        if verify.source_hash(WORK / "after") != plan["sources"]["after"]:
            raise SystemExit("Changed source")
        return asyncio.run(verify.verify(args.case, "after", "recheck" if args.action == "waits" else "audit"))
    if args.action == "live" and not args.case:
        raise SystemExit("One explicit case required")
    sys.path.insert(0, str(WORK))
    import flash_worker as worker
    sys.argv = [worker.__file__, "after", args.case or "all"]
    if args.action == "live":
        sys.argv.append("--live")
    else:
        worker.config_key()
    worker.main()


if __name__ == "__main__":
    main()
