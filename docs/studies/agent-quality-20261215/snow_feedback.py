"""Rephotograph both historic snow outcomes. Never write a rating or modify the game."""
import argparse
import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / "mind-delivery-20261214"), str(ROOT / "core")]
from replay import read, save, sha, source, source_revision
from ruojing.game_production import gameplay_frames
from ruojing.playtesting import PlayScenario
from ruojing.runtime.mind_delivery import _summary
from ruojing.runtime.mind_review import _contrast, feedback_retake
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services
from ruojing.tools.playtest import record_playtest, verify_playtest_files


async def capture(out):
    folder = ROOT / ".validation/rq02/mind/snow1"
    game = source(folder, "mind", "snow1")
    version = source_revision(game)
    old_run = read(folder / read(folder / "generation.json")["run_file"])
    previous = [read(p) for p in (game.parent / "runtime/playtests").glob("*/report.json")]
    service = Services.create(out / "home", model=object())
    store = service.storage
    pid = store.create_project("温室结局补拍", "web", "2d")["id"]
    for path in game.rglob("*"):
        if path.is_file():
            store.write_game_bytes(pid, path.relative_to(game).as_posix(), path.read_bytes())
    assert store.game_revision(pid) == version
    state = dict(game_production=old_run["game_production"], acceptance=old_run["acceptance"])
    ctx = ToolContext(service, pid, run_id="run_study_snow", task_id="study", role="agent", state=state)
    summaries = {}
    for device in ("mobile", "desktop"):
        archived = [r for r in previous if r["revision"] == version and r["device"] == device
                    and not r.get("standalone") and not r.get("evidence_scope")]
        prior, = [r for r in archived if r.get("visual_review")]
        extra, = [r for r in archived if not r.get("visual_review")]
        marked = any(gameplay_frames(extra))
        plan = PlayScenario.model_validate(extra["scenario"])
        assert plan.steps[1].capture and plan.steps[1].expect.area == "controls"
        if not marked:
            plan.steps[1].purpose = "core"
        # The metadata change must not alter the actual inputs, wait times or assertions.
        before = PlayScenario.model_validate(extra["scenario"]).model_dump()
        if not marked:
            before["steps"][1]["purpose"] = "core"
        assert plan.model_dump() == before
        receipt, _ = await record_playtest(ctx, plan)
        report = verify_playtest_files(store, pid, receipt)
        assert report["ok"] and report["revision"] == version and report["device"] == device
        assert report["contract_hash"] == prior["contract_hash"] and report["run_id"] != prior["run_id"]
        assert any(gameplay_frames(report)) and not report.get("visual_review")
        assert all(c["passed"] for c in report["checks"]) and not report["blocked_requests"]
        observed = _summary(receipt)
        assert "undefined" in observed["result_warning"] and observed["result_warning"] == report["result_warning"]
        # Only the historic pair shares a run. A fresh pair is usable for inspection alone.
        initial = feedback_retake([prior, extra], [prior["id"]])
        assert bool(initial) == marked
        assert not feedback_retake([prior, report], [prior["id"]])
        pair = _contrast(report)
        if device == "desktop":
            assert "下标 14" in observed["result_warning"]
        frames = []
        for file in pair:
            frame, = [item for item in report["screenshots"] if item["file"] == file]
            location = store.project_dir(pid) / receipt["directory"] / file
            assert sha(location) == frame["sha256"]
            frames.append(dict(step=frame["step_index"], file=file, phase=frame["state"]["phase"], sha256=frame["sha256"]))
        assert [item["phase"] for item in frames] == ["frozen", "won"]
        summaries[device] = dict(archive_marked=marked, added_purpose=not marked, checks=len(report["checks"]),
                                 report_sha=receipt["report_sha"], id=report["id"], pair=frames,
                                 warning=observed["result_warning"], model_judgment=None)
        assert store.game_revision(pid) == version == source_revision(game)
        print(device, marked, frames[0]["file"], frames[1]["file"], observed["result_warning"], flush=True)
    save(out / "summary.json", dict(revision=version, devices=summaries,
                                  scope="Fresh captures only. Cross-run reuse rejected. No delivery credit or visual score."))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    args = parser.parse_args()
    if not __debug__ or not args.name.isascii() or not args.name.replace("-", "").isalnum():
        parser.error("choose a new simple experiment name, with assertions enabled")
    destination = ROOT / ".validation/aq15" / args.name
    destination.mkdir(exist_ok=False, parents=True)
    asyncio.run(capture(destination))
