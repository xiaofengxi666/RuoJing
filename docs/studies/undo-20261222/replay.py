"""Compare the former and current increment checks against real browser observations."""
import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BASE = ROOT / ".validation/f21d"
FOLDER = BASE / "runs/stamp/after"
sys.path.insert(0, str(ROOT / "core"))

from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.maker_scope import select_plan
from ruojing.runtime.review_findings import Findings
from ruojing.runtime.target_evidence import target_report


def read(path):
    return json.loads(path.read_bytes())


def scenario(device):
    steps = []

    def press(button, key, area, path, value, capture=False):
        action = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + button)
        steps.append(dict(**action, duration_ms=100, label=button, capture=capture,
                          expect=dict(area=area, path=path, value=value)))

    press("begin", "Enter", "start", "phase", "playing")
    press("mark", "KeyA", "progress", "count", 1)
    press("skip", "KeyS", "progress", "count", 2, True)
    press("skip", "KeyS", "progress", "count", 3, True)
    press("undo", "KeyZ", "progress", "count", 2, True)
    if device == "desktop":
        press("undo", "KeyZ", "progress", "count", 2)
    press("mark", "KeyA", "progress", "count", 3)
    press("undo", "KeyZ", "progress", "count", 2, True)
    press("skip", "KeyS", "progress", "count", 3)
    press("mark", "KeyA", "ending", "phase", "done", True)
    if device == "desktop":
        press("undo", "KeyZ", "ending", "phase", "done")
    press("again", "KeyR", "restart", "phase", "playing", True)
    if device == "desktop":
        press("undo", "KeyZ", "restart", "count", 0)
    return PlayScenario.model_validate(dict(name="两次撤回与重开", device=device, steps=steps))


def assess(report, old, plan):
    device = report["device"]
    findings = Findings()
    previous = bool(target_report(old, device, [report]))
    current = bool(target_report(plan, device, [report], findings=findings))
    return dict(old_target=previous, current_target=current, restart=findings.criterion({"target"})[0],
                undo=findings.criterion({"undo"})[0], details=[row["detail"] for row in findings.ordered()],
                checks=len(report["checks"]), checks_passed=all(c["passed"] for c in report["checks"]))


async def main():
    meta = read(FOLDER / "generation.json")
    source = (FOLDER / meta["game"]).resolve()
    assert source.is_relative_to(FOLDER) and source_revision(source) == meta["final"]
    run = read(source.parent / "runs" / (meta["run_id"] + ".json"))
    old = run["maker_plan"]
    plan = select_plan(read(source.parent / "project.json"), run)
    assert old["goals"] == ["restart"] and set(plan["goals"]) == {"restart", "undo"}
    browser = read(BASE / "frozen.json")["browser"]
    results = dict(revision=meta["final"], guards=plan["undo_guards"], archive={}, unchanged={}, wrong_score={})
    for row in run["tasks"][0]["playtests"]:
        report = read(source.parent / row["directory"] / "report.json")
        assert report["revision"] == meta["final"] and report["id"] == row["id"]
        result = assess(report, old, plan)
        assert result["old_target"] and result["undo"] == "unverified" and not result["current_target"]
        results["archive"][row["device"]] = result
    with TemporaryDirectory(dir=ROOT / ".validation") as tmp:
        for case in ("unchanged", "wrong_score"):
            game = shutil.copytree(source, Path(tmp) / case / "game")
            if case == "wrong_score":
                entry = game / "index.html"
                code = entry.read_bytes()
                assignment = b"score=lastSnapshot.score;"
                assert code.count(assignment) == 1
                entry.write_bytes(code.replace(assignment, b"/* deliberately keep the later score */"))
            for device in plan["devices"]:
                spec = scenario(device)
                out = game.parent / device
                out.mkdir()
                report = await run_scenario(browser, game, out, spec, trace_controls=True)
                assert report["ok"] and not report.get("blocked_inputs"), (report["errors"], report["checks"])
                report.update(id=case + "_" + device, scenario=spec.model_dump())
                result = assess(report, old, plan)
                assert result["old_target"] and result["restart"] == "passed" and result["checks_passed"]
                assert result["current_target"] == (case == "unchanged"), result
                assert result["undo"] == ("passed" if case == "unchanged" else "failed"), result
                result["before_change"], result["after_change"], result["after_undo"] = [
                    report["steps"][i]["observation"]["state"] for i in (2, 3, 4)]
                results[case][device] = result
    assert source_revision(source) == meta["final"]
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save", action="store_true")
    data = asyncio.run(main())
    path = HERE / "evidence.json"
    if parser.parse_args().save:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    else:
        assert data == read(path)
    for case in ("archive", "unchanged", "wrong_score"):
        for device, item in data[case].items():
            print(case, device, item["checks"], item["restart"], item["undo"], item["details"])
