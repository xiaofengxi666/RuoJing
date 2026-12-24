"""Run one sixth-round attempt per frozen case. Only 'live CASE' invokes the provider."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "flash-recovery-live-20261221"
sys.path.insert(0, str(PREVIOUS))
import trial as fifth
from trial import CASES, PRIOR, ROOT, freeze, read, save, sha

OLD = fifth.WORK
WORK = OLD.with_name("f22")
CHANGED = ("agent.py", "budget.py", "draft_context.py", "play_hints.py", "tool_scope.py",
           "verification_next.py", "verification_finish.py")


def worker_bytes():
    # Only add diagnostic flags. Keep the same transport, ceilings and exclusive attempt marker.
    text = fifth.instrumented_worker().decode("utf8")
    marker = '            record("request", number=meter.calls,'
    extra = ('            notes = [m["content"] for m in messages if m["role"] == "user" and isinstance(m.get("content"), str)]\n'
             + marker + ' focus=any("本轮优先用 play_game 实测" in s for s in notes),\n'
             '                   finish=any("本次只用文字简短交稿" in s for s in notes),')
    if text.count(marker) != 1:
        raise SystemExit("Unexpected worker")
    return text.replace(marker, extra).encode("utf8")


def baseline():
    parent = fifth.validate()
    evidence = read(PREVIOUS / "evidence.json")
    if (parent["sources"]["after"] != evidence["source"] or sha(OLD / "frozen.json") != evidence["frozen"]
            or tuple(row["case"] for row in parent["jobs"]) != CASES):
        raise SystemExit("Fifth-round inputs changed")
    return parent


def prepare():
    parent = baseline()
    sys.path.insert(0, str(OLD / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(OLD / "after") != parent["sources"]["after"]:
        raise SystemExit("Prior build changed")
    WORK.mkdir(exist_ok=False)
    source = shutil.copytree(OLD / "after", WORK / "after")
    manifest = read(source / "manifest.json")
    modules = {}
    for name in CHANGED:
        rel = "core/ruojing/runtime/" + name
        before = manifest["files"].get(rel)
        if (before is None) != name.startswith("verification_") or before == sha(ROOT / rel):
            raise SystemExit("Unexpected module " + name)
        shutil.copyfile(ROOT / rel, source / rel)
        manifest["files"][rel] = sha(source / rel)
        modules[name] = dict(before=before, after=manifest["files"][rel])
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    version = source_hash(source)
    (WORK / "flash_worker.py").write_bytes(worker_bytes())
    plan = dict(model=parent["model"], browser=parent["browser"], files=parent["files"], modules=modules,
                prior=parent["sources"]["after"], sources=dict(after=version), jobs=[],
                driver=sha(Path(__file__)), worker=sha(WORK / "flash_worker.py"))
    for row in parent["jobs"]:
        rel = Path("runs") / row["case"] / "after/job.json"
        (WORK / rel).parent.mkdir(parents=True)
        save(WORK / rel, dict(read(OLD / rel), source=version))
        plan["jobs"].append(dict(row, sha256=sha(WORK / rel)))
    save(WORK / "frozen.json", plan)
    print("Frozen", version, sha(WORK / "frozen.json"))


def validate():
    parent = baseline()
    plan = read(WORK / "frozen.json")
    if (plan["driver"] != sha(Path(__file__)) or plan["prior"] != parent["sources"]["after"]
            or plan["files"] != parent["files"] or plan["model"] != freeze.MODEL
            or plan["browser"] != parent["browser"] or tuple(plan["modules"]) != CHANGED
            or plan["worker"] != sha(WORK / "flash_worker.py")
            or (WORK / "flash_worker.py").read_bytes() != worker_bytes()):
        raise SystemExit("Changed worker or manifest")
    for row, old in zip(plan["jobs"], parent["jobs"], strict=True):
        rel = Path("runs") / old["case"] / "after/job.json"
        job = read(WORK / rel)
        if (row != dict(old, sha256=sha(WORK / rel)) or job != dict(read(OLD / rel), source=plan["sources"]["after"])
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
    if args.action in ("preflight", "live"):
        sys.path.insert(0, str(WORK))
        import flash_worker as worker
        if args.action == "live" and not args.case:
            raise SystemExit("One explicit case required")
        if args.action == "preflight":
            worker.config_key()
        sys.argv = [worker.__file__, "after", args.case or "all"]
        if args.action == "live":
            sys.argv.append("--live")
        worker.main()
        return
    if not args.case or (args.action == "waits" and args.case != "wind"):
        raise SystemExit("Specify one case, extra waits only apply to wind")
    sys.path.insert(0, str(WORK / "after/core"))
    import verify
    if verify.source_hash(WORK / "after") != plan["sources"]["after"]:
        raise SystemExit("Changed source")
    asyncio.run(verify.verify(args.case, "after", "recheck" if args.action == "waits" else "audit"))


if __name__ == "__main__":
    main()
