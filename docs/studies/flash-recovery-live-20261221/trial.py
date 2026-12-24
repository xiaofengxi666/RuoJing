"""One fifth-round attempt per prior job. Model access requires 'live' and an explicit case."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent / "verification-flash-20261221"
sys.path.insert(0, str(PREVIOUS))
import run as fourth
from run import CASES, PRIOR, ROOT, freeze, read, save, sha

OLD = fourth.WORK
WORK = OLD.with_name("f21d")
CHANGED = ("runtime/agent.py", "llm.py", "model_policy.py", "runtime/tools.py", "runtime/draft_context.py",
           "runtime/opening_progress.py", "runtime/play_hints.py", "runtime/web_creation.py", "tools/builtin.py",
           "cloud_model/catalog.py", "cloud_model/gateway.py")


def instrumented_worker():
    """Keep the original limits, single-attempt transport and exclusive job guard."""
    text = (PRIOR / "worker.py").read_text(encoding="utf8")
    for before, after in (
        ("llm=dict(model=MODEL, vision_model=MODEL,",
         'llm=dict(base_url=ORIGIN, protocol="openai", model=MODEL, vision_model=MODEL,'),
        ("        service.reload()\n",
         '        service.reload()\n'
         '        if service.settings.get("llm.base_url") != ORIGIN:\n'
         '            raise RuntimeError("Unexpected tool service")\n'),
        ('            record("request", number=meter.calls,',
         '            texts = [m["content"] for m in messages if m["role"] == "tool" and isinstance(m.get("content"), str)]\n'
         '            record("request", number=meter.calls, thinking=body.get("thinking", {}).get("type"),\n'
         '                   effort=body.get("reasoning_effort"), cap=body["max_completion_tokens"],\n'
         '                   hints=sum("源码候选，仅供 play_game 实测" in s for s in texts),\n'
         '                   shortened=sum("旧页中段省略" in s for s in texts),'),
    ):
        if text.count(before) != 1:
            raise SystemExit("Unexpected worker")
        text = text.replace(before, after)
    return text.encode("utf8")


def original():
    manifest = fourth.validate()
    evidence = read(PREVIOUS / "evidence.json")
    if (sha(OLD / "frozen.json") != evidence["frozen"] or manifest["model"] != freeze.MODEL
            or manifest["sources"]["after"] != evidence["source"]):
        raise SystemExit("Prior trial changed")
    return manifest


def prepare():
    parent = original()
    sys.path.insert(0, str(OLD / "after/core"))
    from ruojing.web_quality_benchmark import source_hash

    if source_hash(OLD / "after") != parent["sources"]["after"]:
        raise SystemExit("Prior code changed")
    worker = instrumented_worker()
    WORK.mkdir(exist_ok=False)
    source = WORK / "after"
    shutil.copytree(OLD / "after", source)
    manifest = read(source / "manifest.json")
    modules = {}
    for name in CHANGED:
        rel = "core/ruojing/" + name
        before = manifest["files"].get(rel)
        if (before is None) != (name == "runtime/play_hints.py") or before == sha(ROOT / rel):
            raise SystemExit("Unexpected change set " + name)
        shutil.copyfile(ROOT / rel, source / rel)
        manifest["files"][rel] = sha(source / rel)
        modules[name] = dict(before=before, after=manifest["files"][rel])
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    current = source_hash(source)
    (WORK / "flash_worker.py").write_bytes(worker)
    plan = dict(model=parent["model"], browser=parent["browser"], files=parent["files"], modules=modules,
                prior=parent["sources"]["after"], sources=dict(after=current), jobs=[],
                driver=sha(Path(__file__)), worker=sha(WORK / "flash_worker.py"))
    for item in parent["jobs"]:
        rel = Path("runs") / item["case"] / "after/job.json"
        (WORK / rel).parent.mkdir(parents=True)
        save(WORK / rel, dict(read(OLD / rel), source=current))
        plan["jobs"].append(dict(item, sha256=sha(WORK / rel)))
    save(WORK / "frozen.json", plan)
    print("Frozen", current, sha(WORK / "frozen.json"))


def validate():
    parent = original()
    plan = read(WORK / "frozen.json")
    if (plan["driver"] != sha(Path(__file__)) or plan["prior"] != parent["sources"]["after"]
            or plan["files"] != parent["files"] or plan["model"] != freeze.MODEL
            or plan["browser"] != parent["browser"] or tuple(plan["modules"]) != CHANGED
            or plan["worker"] != sha(WORK / "flash_worker.py")
            or (WORK / "flash_worker.py").read_bytes() != instrumented_worker()):
        raise SystemExit("Changed worker or manifest")
    for row, old in zip(plan["jobs"], parent["jobs"], strict=True):
        rel = Path("runs") / old["case"] / "after/job.json"
        if (row != dict(old, sha256=sha(WORK / rel)) or
                read(WORK / rel) != dict(read(OLD / rel), source=plan["sources"]["after"])):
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
    else:
        if not args.case or (args.action == "waits" and args.case != "wind"):
            raise SystemExit("Specify one case, extra waits only apply to wind")
        import verify
        if verify.source_hash(WORK / "after") != plan["sources"]["after"]:
            raise SystemExit("Changed source")
        asyncio.run(verify.verify(args.case, "after", "recheck" if args.action == "waits" else "audit"))


if __name__ == "__main__":
    main()
