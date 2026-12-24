"""Post-hoc diagnostic for failed untimed routes. Never edit the primary verdict or source."""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import check as evaluate, scenario, suite
from pilot import CASES, EDGE, WORK, STUDY, check, read, save
from trial_record import generation_record

GAP = 800


def delayed(moves):
    expanded = []
    for move in moves:
        if move["ms"] is not None or not move["button"]:
            raise ValueError("Only untimed button inputs")
        # Keep the original press length. Sample the same fields after release.
        expanded.append(dict(move, state={}))
        expanded.append(dict(move, button=None, wait=GAP, blocked=False))
    return expanded


async def diagnose(folder, key):
    from ruojing.playtest_assets import source_revision
    from ruojing.playtesting import run_scenario
    audit = read(folder / "audit.json")
    generation = generation_record(folder)
    project = folder / "home/projects" / generation["project_id"] / "game"
    if audit["revision"] != generation["final"] or source_revision(project) != audit["revision"]:
        raise ValueError("Final version changed")
    results = {}
    for label, outcome in audit["routes"].items():
        if outcome["ok"]:
            continue
        route, device = label.split("/")
        plan = delayed(suite()[key][route])
        path = folder / "gap800" / device / route
        report = path / "report.json"
        if not report.exists():
            path.mkdir(exist_ok=False, parents=True)
            raw = await run_scenario(str(EDGE), project, path, scenario(plan, device))
            save(report, raw)
        results[label] = evaluate(read(report), plan, device)
    if source_revision(project) != audit["revision"]:
        raise ValueError("Version changed during diagnostic")
    return dict(id=folder.name, case=key, official=generation["accepted"], revision=audit["revision"],
                routes=results, all_now_pass=all(r["ok"] for r in results.values()))


async def main(write):
    manifest = check()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.web_quality_benchmark import source_hash
    if source_hash(WORK / "after") != manifest["sources"]["after"]:
        raise ValueError("Changed browser runner")
    rows = []
    for job in manifest["jobs"]:
        folder = WORK / "runs" / job["id"]
        if not (folder / "audit.json").exists():
            if write:
                raise ValueError("Wait for all primary results")
            continue
        if CASES[job["case"]][0] == "实时" or read(folder / "audit.json")["ok"]:
            continue
        item = await diagnose(folder, job["case"])
        print(job["id"], job["case"], item["official"], item["all_now_pass"], flush=True)
        rows.append(item)
    target = STUDY / "pacing.json"
    if write or target.exists():
        data = dict(extra_wait_ms=GAP, rows=rows)
        if write and not target.exists():
            save(target, data)
        if read(target) != data:
            raise ValueError("Changed diagnostic")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    asyncio.run(main(parser.parse_args().write))
