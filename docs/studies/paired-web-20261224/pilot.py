"""Freeze one comparison. Offline inspection is free. Only --live can send requests."""
import argparse
import asyncio
import hashlib
import json
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

STUDY = Path(__file__).resolve().parent
ROOT = STUDY.parents[2]
WORK = ROOT / ".validation/pw24"
PRIOR = STUDY.parent / "fresh-delivery-20261221"
sys.path[:0] = [str(STUDY), str(PRIOR)]
from cases import CASES, STARTERS, prompt
from freeze import MODEL, ORIGIN, read, save, sha

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
LIMITS = dict(max_requests=16, max_run_tokens=200000, timeout=900, max_tokens=32768,
              temperature=0.2, resume_incomplete_stream=True)
ARMS = ("before", "after")
INPUTS = (STUDY / "cases.py", STUDY / "starter.html", STUDY / "audit.py", STUDY / "pilot.py",
          PRIOR / "worker.py", PRIOR / "freeze.py")


def starter(key):
    template = (STUDY / "starter.html").read_text("utf8")
    for name, value in zip("title take skip help cards points color".split(), STARTERS[key], strict=True):
        text = json.dumps(value, ensure_ascii=False) if isinstance(value, list) else value
        template = template.replace(f"@@{name}@@", text)
    if "@@" in template:
        raise ValueError("Unresolved template token")
    return template.encode("utf8")


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError("Unexpected source " + old)
    return text.replace(old, new)


def worker():
    # Retain the prior study's single-attempt transport, usage receipts and endpoint check.
    text = (PRIOR / "worker.py").read_text("utf8").split("\ndef main():")[0]
    for old, new in (
        ('STUDY / "stamp.html"', 'dest / "starter.html"'),
        ("llm=dict(model=MODEL, vision_model=MODEL,",
         'llm=dict(base_url=ORIGIN, protocol="openai", model=MODEL, vision_model=MODEL,'),
        ("        service.reload()\n",
         '        service.reload()\n'
         '        if service.settings.get("llm.base_url") != ORIGIN:\n'
         '            raise RuntimeError("Unexpected tool service")\n'),
    ):
        text = replace_once(text, old, new)
    return text


def files():
    return {p.relative_to(ROOT).as_posix(): sha(p) for p in INPUTS}


def order():
    # Stagger identical prompts. Reverse first arm for each case on the second repetition.
    keys = list(CASES)
    for repeat in (1, 2):
        for i in range(0, 12, 4):
            for half in range(2):
                for j, key in enumerate(keys[i:i+4]):
                    yield key, repeat, ARMS[(j + half + repeat - 1) % 2]


def freeze():
    sys.path.insert(0, str(ROOT / "core"))
    from ruojing.benchmark_snapshot import capture
    from ruojing.web_quality_benchmark import source_hash
    from audit import DEVICES, scenario, suite

    if not EDGE.is_file() or len(CASES) != 12 or set(CASES) != set(suite()):
        raise ValueError("Missing browser or case")
    for routes in suite().values():
        for moves in routes.values():
            for device in DEVICES:
                scenario(moves, device)
    before, after = (WORK / arm for arm in ARMS)
    WORK.mkdir(parents=True, exist_ok=False)
    capture(ROOT, after)
    shutil.copytree(after, before)
    name = "core/ruojing/runtime/agent.py"
    target = before / name
    early = b"if autonomous and can_verify:"
    late = b'if autonomous and can_verify and self.ctx.budget_phase in {"verify", "repair"}:'
    data = target.read_bytes()
    if data.count(early) != 1 or b"from .paired_play import assist" not in data.split(early)[1][:80]:
        raise ValueError("Unexpected scheduler call site")
    target.write_bytes(data.replace(early, late))
    manifest = read(before / "manifest.json")
    manifest["files"][name] = sha(target)
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (before / "manifest.json").write_text(json.dumps(manifest), "utf8")
    sources = {arm: source_hash(WORK / arm) for arm in ARMS}
    adapter = WORK / "flash_worker.py"
    adapter.write_text(worker(), encoding="utf8", newline="\n")
    book = dict(model=MODEL, endpoint=ORIGIN, limits=LIMITS, sources=sources, files=files(), worker=sha(adapter),
                scheduler={arm: sha(WORK / arm / name) for arm in ARMS}, jobs=[])
    for pos, (key, repeat, arm) in enumerate(order(), 1):
        dest = WORK / "runs" / f"{pos:02}"
        dest.mkdir(parents=True)
        profile = "incremental" if key in STARTERS else "default"
        job = dict(case=key, repeat=repeat, arm=arm, prompt=prompt(key), browser=str(EDGE), source=sources[arm],
                   model=MODEL, profile=profile, **LIMITS)
        if key in STARTERS:
            (dest / "starter.html").write_bytes(starter(key))
            job["starter"] = sha(dest / "starter.html")
        save(dest / "job.json", job)
        book["jobs"].append(dict(id=dest.name, sha256=sha(dest / "job.json"), **job))
    save(WORK / "frozen.json", book)
    print("Frozen", sha(WORK / "frozen.json"), sources, len(book["jobs"]))


def check():
    book = read(WORK / "frozen.json")
    if (book["files"] != files() or book["worker"] != sha(WORK / "flash_worker.py")
            or MODEL != "deepseek-v4.1-flash-1017" or ORIGIN != "https://api.modelarts-maas.com/v2"
            or len(book["jobs"]) != 48):
        raise ValueError("Inputs changed")
    for n, (row, expected) in enumerate(zip(book["jobs"], order(), strict=True), 1):
        dest = WORK / "runs" / f"{n:02}"
        job = read(dest / "job.json")
        if (row != dict(id=dest.name, sha256=sha(dest / "job.json"), **job)
                or (job["case"], job["repeat"], job["arm"]) != expected or job["model"] != MODEL
                or job["prompt"] != prompt(expected[0]) or any(job[k] != v for k, v in LIMITS.items())
                or job["source"] != book["sources"][expected[2]] or job["browser"] != str(EDGE)
                or (job.get("starter") and sha(dest / "starter.html") != job["starter"])):
            raise ValueError("Job changed " + dest.name)
    return book


def run_arm(arm, live, number=None):
    book = check()
    sys.path[:0] = [str(WORK / arm / "core"), str(WORK)]
    from ruojing.web_quality_benchmark import source_hash
    from flash_worker import run, config_key
    if source_hash(WORK / arm) != book["sources"][arm]:
        raise ValueError("Frozen source changed")
    for job in book["jobs"]:
        if job["arm"] != arm or (job["id"] != number if live else job["repeat"] != 1):
            continue
        dest = WORK / "runs" / job["id"]
        if live:
            if (not (WORK / "inspected.json").exists()
                    or read(WORK / "inspected.json")["sha256"] != sha(WORK / "frozen.json")
                    or (dest / "home").exists() or (dest / "requests.jsonl").exists() or not config_key()):
                raise ValueError("Missing inspection or attempt already started")
            save(dest / "attempt.json", dict(job=job["sha256"], utc=datetime.now(timezone.utc).isoformat()))
            asyncio.run(run(job, dest, True))
            return
        with TemporaryDirectory(dir=WORK) as folder:
            tmp = Path(folder)
            if "starter" in job:
                shutil.copyfile(dest / "starter.html", tmp / "starter.html")
            asyncio.run(run(job, tmp, False))
            info = read(tmp / "generation.json")
            if info["calls"] != 1 or info["responses"] or info["budget"] != LIMITS["max_run_tokens"]:
                raise ValueError("Unexpected offline budget")
            save(dest / "offline.json", dict(initial=info["initial"], policy=info["policy"], budget=info["budget"]))


def launch(*args):
    subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", "-u", str(Path(__file__).resolve()), *args],
                   creationflags=subprocess.CREATE_NO_WINDOW, check=True)


def inspect():
    book = check()
    for arm in ARMS:
        launch("inspect", "--arm", arm)
    initial = {}
    for row in book["jobs"][:24]:
        info = read(WORK / "runs" / row["id"] / "offline.json")
        if initial.setdefault(row["case"], info) != info:
            raise ValueError("Offline project mismatch")
    save(WORK / "inspected.json", dict(sha256=sha(WORK / "frozen.json"), initial=initial))
    print("Offline checks passed", len(initial), "pairs")


def batch():
    book = check()
    jobs = [r for r in book["jobs"] if not (WORK / "runs" / r["id"] / "attempt.json").exists()]
    first = WORK / "runs/01/requests.jsonl"
    if not first.exists() or not any(json.loads(s)["event"] == "response" for s in first.read_text().splitlines()):
        raise ValueError("Confirm first response before expanding")
    def start(row):
        print("Starting", row["id"], row["case"], row["repeat"], row["arm"], flush=True)
        launch("make", "--arm", row["arm"], "--number", row["id"], "--live")
        dest = WORK / "runs" / row["id"]
        if read(dest / "generation.json")["responses"] == 0:
            raise RuntimeError("Missing responses, check service")
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i in range(0, len(jobs), 4):
            list(pool.map(start, jobs[i:i+4]))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("freeze", "inspect", "make", "batch"))
    parser.add_argument("--arm", choices=ARMS)
    parser.add_argument("--number")
    parser.add_argument("--live", action="store_true")
    args = parser.parse_args()
    if args.action == "freeze" and not args.live:
        freeze()
    elif args.action == "inspect" and not args.live:
        run_arm(args.arm, False) if args.arm else inspect()
    elif args.action == "make" and args.live and args.arm and args.number:
        run_arm(args.arm, True, args.number)
    elif args.action == "batch" and args.live:
        batch()
    else:
        parser.error("Choose freeze, inspect, make --arm ... --number ... --live, or batch --live")
