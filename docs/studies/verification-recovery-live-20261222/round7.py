"""Replay round six with only the first-play and iteration-retention changes."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "verification-play-live-20261222"
sys.path.insert(0, str(PREVIOUS))
import driver as sixth
from driver import CASES, PRIOR, ROOT, freeze, read, save, sha

OLD = sixth.WORK
WORK = OLD.with_name("f22b")
PATCH = HERE / "recovery.diff"
MODULES = {"runtime/" + n + ".py" for n in ("agent", "draft_context", "evolution", "team", "verification_next")}
MODULES.add("tools/builtin.py")


def overlay():
    """Only apply exact hunks from the two changes to the six frozen files."""
    patch = PATCH.read_text("utf8")
    if hashlib.sha256(patch.encode()).hexdigest() != "acf140ac28dd06d5544a83d507c6de598eef48643c29207d5c942c1296817314":
        raise SystemExit("Unexpected patch")
    for name in sorted(MODULES):
        rel = "core/ruojing/" + name
        section = patch.split("--- a/" + rel + "\n+++ b/" + rel + "\n")[1].split("\n--- a/")[0]
        lines = (OLD / "after" / rel).read_text("utf8").splitlines()
        chunks = re.split(r"(?m)^@@ -(\d+)(?:,\d+)? \+\d+(?:,\d+)? @@\n", section)
        assert not chunks[0] and len(chunks) > 1
        for pos, chunk in reversed(list(zip(chunks[1::2], chunks[2::2], strict=True))):
            i = int(pos) - 1
            before = [s[1:] for s in chunk.splitlines() if s.startswith((" ", "-"))]
            after = [s[1:] for s in chunk.splitlines() if s.startswith((" ", "+"))]
            if lines[i:i+len(before)] != before:
                raise SystemExit("Unexpected source " + rel)
            lines[i:i+len(before)] = after
        body = "\n".join(lines) + "\n"
        compile(body, rel, "exec")
        yield rel, body.encode()


def baseline():
    plan = sixth.validate()
    evidence = read(PREVIOUS / "evidence.json")
    if (plan["sources"]["after"] != evidence["source"] or sha(OLD / "frozen.json") != evidence["frozen"]
            or tuple(row["case"] for row in plan["jobs"]) != CASES):
        raise SystemExit("Round six changed")
    return plan


def prepare():
    parent = baseline()
    sys.path.insert(0, str(OLD / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(OLD / "after") != parent["sources"]["after"]:
        raise SystemExit("Prior source changed")
    changes = dict(overlay())
    WORK.mkdir(exist_ok=False)
    source = shutil.copytree(OLD / "after", WORK / "after")
    manifest = read(source / "manifest.json")
    modules = {}
    for rel, content in changes.items():
        before = manifest["files"][rel]
        (source / rel).write_bytes(content)
        manifest["files"][rel] = sha(source / rel)
        modules[rel] = dict(before=before, after=manifest["files"][rel])
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    version = source_hash(source)
    shutil.copyfile(OLD / "flash_worker.py", WORK / "flash_worker.py")
    plan = dict(model=parent["model"], browser=parent["browser"], files=parent["files"], modules=modules,
                prior=parent["sources"]["after"], sources=dict(after=version), jobs=[],
                driver=sha(Path(__file__)), worker=parent["worker"], patch=sha(PATCH))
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
    if (plan["driver"] != sha(Path(__file__)) or plan["prior"] != parent["sources"]["after"]
            or plan["files"] != parent["files"] or plan["model"] != freeze.MODEL
            or plan["browser"] != parent["browser"] or sha(PATCH) != plan["patch"]
            or not plan["worker"] == sha(WORK / "flash_worker.py") == parent["worker"]):
        raise SystemExit("Changed worker or manifest")
    old = read(OLD / "after/manifest.json")["files"]
    new = read(WORK / "after/manifest.json")["files"]
    changes = {rel: dict(before=old[rel], after=hashlib.sha256(content).hexdigest()) for rel, content in overlay()}
    if (plan["modules"] != changes or new != {**old, **{rel: m["after"] for rel, m in changes.items()}}
            or len(changes) != 6 or any(m["before"] == m["after"] for m in changes.values())):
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
    parser.add_argument("action", choices=("prepare", "preflight", "live", "audit"))
    parser.add_argument("case", nargs="?", choices=CASES)
    args = parser.parse_args()
    if args.action == "prepare":
        return prepare()
    plan = validate()
    freeze.WORK = WORK
    if args.action != "preflight" and not args.case:
        raise SystemExit("One explicit case required")
    if args.action == "audit":
        sys.path.insert(0, str(WORK / "after/core"))
        import verify
        if verify.source_hash(WORK / "after") != plan["sources"]["after"]:
            raise SystemExit("Changed source")
        return asyncio.run(verify.verify(args.case, "after", "audit"))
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
