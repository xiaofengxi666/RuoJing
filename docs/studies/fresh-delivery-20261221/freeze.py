"""Prepare a pair of RuoJing builds and immutable prompts. No model calls."""
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parent
ROOT = STUDY.parents[2]
WORK = ROOT / ".validation" / "f21b"
BASE = "23c848e"
MODULES = (
    "runtime/agent.py", "runtime/tool_scope.py", "tools/playtest.py",
    "runtime/draft_context.py", "runtime/mind_delivery.py", "visual_context.py",
    "runtime/opening_progress.py", "runtime/starter_context.py", "runtime/web_creation.py",
)
MODEL = "deepseek-v4.1-flash-1017"
ORIGIN = "https://api.modelarts-maas.com/v2"


def read(path):
    return json.loads(path.read_bytes())


def save(path, data):
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def freeze():
    sys.path.insert(0, str(ROOT / "core"))
    from ruojing.benchmark_snapshot import capture
    from ruojing.web_quality_benchmark import source_hash

    cases = read(STUDY / "cases.json")
    browser = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    if not browser.is_file():
        raise SystemExit("Edge is required")
    WORK.mkdir(exist_ok=False, parents=True)
    before = WORK / "before"
    after = WORK / "after"
    after.mkdir()
    capture(ROOT, after)
    shutil.copytree(after, before)
    records = {}
    for name in MODULES:
        path = "core/ruojing/" + name
        saved = subprocess.check_output(["git", "show", BASE + ":" + path], cwd=ROOT)
        current = after / path
        if not current.is_file() or current.read_bytes() != (ROOT / path).read_bytes():
            raise ValueError(path)
        if name == "tools/playtest.py":
            # Unrelated world-model logging and revision checks are present on both arms.
            old = saved.decode("utf-8")
            new = current.read_text("utf-8")
            marker = "async def review_playtest("
            end = '    if evidence.get("report_sha"):'
            start, old_start = new.index(marker), old.index(marker)
            new = new[:start] + old[old_start:old.index(end, old_start)] + new[new.index(end, start):]
            new = new.replace("from ..visual_context import playtest_context_prompt, review_checks_text, visual_context",
                              "from ..visual_context import visual_context, visual_context_prompt")
            assert "record_ordinary_playtest" in new and "playtest_context_prompt" not in new
            saved = new.encode("utf-8")
        (before / path).write_bytes(saved)
        records[name] = dict(before=sha(before / path), after=sha(current))
    manifest = read(before / "manifest.json")
    for name in MODULES:
        manifest["files"]["core/ruojing/" + name] = records[name]["before"]
    manifest["sha256"] = hashlib.sha256(json.dumps(manifest["files"], sort_keys=True).encode()).hexdigest()
    (before / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    hashes = {label: source_hash(work) for label, work in (("before", before), ("after", after))}
    if hashes["before"] == hashes["after"]:
        raise RuntimeError("Missing differences")
    book = dict(model=MODEL, baseline=BASE, sources=hashes, modules=records, browser=str(browser),
                files={n: sha(STUDY / n) for n in ("cases.json", "stamp.html", "routes.json", "worker.py")},
                jobs=[])
    for key, case in cases["cases"].items():
        for label in case["order"]:
            job = dict(case=key, arm=label, prompt=case["task"] + cases["common"], browser=str(browser),
                       source=hashes[label], profile=case["profile"], model=MODEL,
                       resume_incomplete_stream=True, **cases["limits"])
            folder = WORK / "runs" / key / label
            folder.mkdir(parents=True)
            save(folder / "job.json", job)
            book["jobs"].append(dict(case=key, arm=label, sha256=sha(folder / "job.json")))
    save(WORK / "frozen.json", book)
    print("Frozen", sha(WORK / "frozen.json"), hashes)


if __name__ == "__main__":
    freeze()
