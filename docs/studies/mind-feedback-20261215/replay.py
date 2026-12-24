"""Compare original and revised capture plans on byte-verified first GameMind submissions."""
import argparse
import asyncio
import hashlib
import json
import re
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.mind_playthrough import Playthrough
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.mind_delivery import _paired_frames
from ruojing.runtime.playtest_images import mind_frames
from ruojing.storage import safe_join
from ruojing.task_changes import read_changes
from ruojing.tools.playtest import describe_screenshots, verify_playtest_files
from ruojing.world.model import route_insight

SAMPLES = ("loom1", "loom2", "pond2", "snow1", "snow2")


def read(path):
    return json.loads(path.read_bytes())


def sha(data):
    return hashlib.sha256(data).hexdigest()


def undo_edit(path, edit):
    """Reverse only complete, matching text hunks inside the disposable project."""
    assert edit["status"] == "modified" and not edit["truncated"] and not edit["binary"]
    data = path.read_bytes()
    assert sha(data) == edit["after_revision"]
    lines = data.decode().splitlines(keepends=True)
    diff = []
    for line in edit["diff"].splitlines(keepends=True):
        if line.startswith("\\ No newline at end of file"):
            diff[-1] = diff[-1].removesuffix("\n")
        else:
            diff.append(line)
    hunks = [i for i, line in enumerate(diff) if line.startswith("@@ ")]
    for i, end in reversed(list(zip(hunks, hunks[1:] + [len(diff)]))):
        start = int(re.search(r"\+(\d+)", diff[i]).group(1)) - 1
        hunk = diff[i+1:end]
        before = [line[1:] for line in hunk if line[0] in " -"]
        after = [line[1:] for line in hunk if line[0] in " +"]
        assert lines[start:start+len(after)] == after
        lines[start:start+len(after)] = before
    restored = "".join(lines).encode()
    assert sha(restored) == edit["before_revision"]
    path.write_bytes(restored)


def prepare(name, folder):
    root = ROOT / ".validation/rj17/mind" / name
    gen = read(root / "generation.json")
    task = read(safe_join(root, gen["run_file"]))["tasks"][0]
    game = safe_join(root, gen["game"])
    store = SimpleNamespace(project_dir=lambda pid: game.parent)
    entries = [e for e in task["playtests"] if e.get("visual_review") and e["name"].startswith("一局与重开-")]
    revision = entries[0]["revision"]
    original = {e["device"]: verify_playtest_files(store, gen["project_id"], e)
                for e in entries if e["revision"] == revision}
    assert set(original) == {"desktop", "mobile"}
    copy = shutil.copytree(game, folder / "game")
    assert source_revision(copy) == gen["final_revision"]
    history = read_changes(store, gen["project_id"], gen["run_id"], task["id"])
    assert not history["incomplete"] and not history["limited"]
    for edit in reversed(history["changes"]):
        if source_revision(copy) == revision:
            break
        undo_edit(safe_join(copy, edit["path"]), edit)
    assert source_revision(copy) == revision
    return copy, original


def without_captures(scenario):
    data = scenario.model_dump()
    for step in data["steps"]:
        step.pop("capture")
    return data


async def replay(browser, game, folder, route):
    report = await run_scenario(browser, game, folder, route, production=True, require_audio=False,
                                require_performance=False, extra_pages=0, mind_loop="delivery")
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False), encoding="utf8")
    assert report["ok"] and not report["blocked_requests"] and not report.get("blocked_inputs"), folder
    assert report.get("browser_runs", 1) == 1
    return report


def trace(report):
    return [s["observation"]["state"] for s in report["steps"]]


def assertions(report):
    keys = ("step", "area", "source", "path", "operator", "value", "check_id", "actual", "previous", "passed")
    return [{key: c.get(key) for key in keys} for c in report["checks"]]


def stills(report):
    return {s["step_index"]: s for s in report["screenshots"] if not s.get("sequence")}


def maker_images(out, rows):
    """Check the two-device attachment budget against the real replay pixels, offline."""
    for name in SAMPLES:
        with tempfile.TemporaryDirectory(dir=out) as temp:
            project = Path(temp)
            store = SimpleNamespace(project_dir=lambda pid: project)
            plan = Playthrough.model_validate_json((out / name / "game/playthrough.json").read_bytes())
            groups = {}
            for row in (r for r in rows if r["name"] == name):
                device = row["device"]
                source = out / name / device / "new"
                folder = shutil.copytree(source, project / "runtime/playtests" / device)
                report = read(folder / "report.json")
                report.update(id=device, revision=row["revision"], report_url=(source / "report.json").as_uri(),
                              scenario=plan.route(device).model_dump())
                describe_screenshots(folder, source.as_uri(), report["screenshots"])
                report["world_model"] = route_insight(report)
                groups[device] = mind_frames(store, name, report)
            selected = _paired_frames(groups)
            assert len(selected) == 4
            for row in (r for r in rows if r["name"] == name):
                pair = [ref["sha256"] for ref in groups[row["device"]] if ref in selected]
                assert len(pair) == 2 and ("added" not in row or row["added"]["sha"] in pair)
                row["maker_sha"] = pair


def contact_sheet(out, rows):
    """Arrange the three extra photos and the passive HUD example without cropping or scaling."""
    sheet = Image.new("RGB", (4 * 390 + 3 * 12, 844), "#172034")
    photos = [r for r in rows if r["device"] == "mobile" and ("added" in r or r["name"] == "snow2")]
    assert [r["name"] for r in photos] == ["loom1", "loom2", "pond2", "snow2"]
    for column, row in enumerate(photos):
        frame = row.get("added", row["ending_frame"])
        path = out / row["name"] / "mobile" / "new" / frame["file"]
        assert sha(path.read_bytes()) == frame["sha"]
        with Image.open(path) as picture:
            assert picture.size == (390, 844)
            sheet.paste(picture, (column * 402, 0))
    sheet.save(out / "mobile.png")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--prepare-only", action="store_true")
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    rows = []
    for name in SAMPLES:
        folder = out / name
        game, original = prepare(name, folder)
        plan = Playthrough.model_validate_json((game / "playthrough.json").read_bytes())
        for device, archived in original.items():
            before = PlayScenario.model_validate(archived["scenario"])
            after = plan.route(device)
            assert without_captures(before) == without_captures(after)
            if args.prepare_only:
                print(name, device, archived["revision"][:12])
                continue
            old = await replay(args.browser, game, folder / device / "old", before)
            new = await replay(args.browser, game, folder / device / "new", after)
            assert source_revision(game) == archived["revision"]
            assert old["initial"]["state"] == new["initial"]["state"] == archived["initial"]["state"]
            assert old["capture_environment"] == new["capture_environment"] == archived["capture_environment"]
            assert trace(old) == trace(new) == trace(archived)
            assert old["input_actions"] == new["input_actions"] == archived["input_actions"]
            assert assertions(old) == assertions(new) == assertions(archived)
            prior, current = stills(old), stills(new)
            assert prior.keys() == stills(archived).keys()
            added = sorted(current.keys() - prior.keys())
            dropped = sorted(prior.keys() - current.keys())
            assert len(prior) == len(current) == 8
            assert all(i in current for i, s in enumerate(after.steps)
                       if s.purpose or s.expect and s.expect.area in {"ending", "restart"} and s.expect.source == "state")
            assert added == ({"loom1": [2], "loom2": [2], "pond2": [3]}.get(name, []))
            assert dropped == ([0] if added else [])
            assert new["burst"]["before"] and len(new["burst"]["sequence"]) == 4
            end_step, = [step for step in new["steps"] if "ending_ui" in step]
            ending, end_file = end_step["ending_ui"], end_step["screenshot"]
            assert ending["result"] and (device == "desktop" or ending["restart"])
            sample = dict(name=name, device=device, revision=archived["revision"], steps=len(trace(old)),
                          environment=new["capture_environment"],
                          checks=len(old["checks"]), ending_ui=ending,
                          ending_frame=dict(file=end_file, sha=sha((folder / device / "new" / end_file).read_bytes())),
                          state_sha=sha(json.dumps(trace(old), sort_keys=True).encode()),
                          checks_sha=sha(json.dumps(assertions(old), sort_keys=True).encode()),
                          old_feedback=archived["visual_review"]["production_rubric"]["feedback"]["score"],
                          old_feedback_reason=archived["visual_review"]["production_rubric"]["feedback"]["reason"],
                          old_stills=sorted(prior), new_stills=sorted(current))
            if added:
                shot = current[added[0]]
                assert shot["state"] == trace(new)[added[0]]
                check, = [c for c in new["checks"] if c["step"] == added[0] and c["passed"]]
                data = (folder / device / "new" / shot["file"]).read_bytes()
                sample["added"] = dict(step=added[0], label=shot["label"], path=check["path"],
                                       actual=check["actual"], file=shot["file"], sha=sha(data))
            print(name, device, sample.get("added", {}).get("label", "same plan"), len(trace(old)), flush=True)
            rows.append(sample)
    if rows:
        maker_images(out, rows)
        contact_sheet(out, rows)
        (out / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


if __name__ == "__main__":
    asyncio.run(main())
