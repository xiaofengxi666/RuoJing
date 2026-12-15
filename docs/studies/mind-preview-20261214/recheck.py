"""Separate post-study check of both unchanged ferry games with the current asset probe."""
import asyncio
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
import replay
from ruojing.game_production import production_results
from ruojing.mind_playthrough import Playthrough
from ruojing.tools.playtest import describe_screenshots

ROOT = HERE.parents[2] / ".validation/fh19"


async def verify(arm):
    folder = ROOT / "live" / arm / "ferry1"
    game = replay.source(folder, arm, "ferry1")
    info = replay.read(folder / "generation.json")
    run = replay.read(folder / info["run_file"])
    plan = Playthrough.model_validate_json((game / "playthrough.json").read_bytes())
    output = ROOT / "asset-review" / arm
    output.mkdir(parents=True, exist_ok=False)
    revision = info["final_revision"]
    results, samples = [], {}
    for device in ("mobile", "desktop"):
        trial = plan.route(device)
        target = output / device
        report = await replay.run_scenario(str(replay.DEFAULT_BROWSER), game, target, trial,
            production=True, require_audio=True, require_performance=True, extra_pages=2, narrow_layout=device == "mobile")
        assert replay.source_revision(game) == revision and report["ok"]
        report.update(id="supplement-" + device, revision=revision, scenario=trial.model_dump(mode="json"),
                      report_url=device + "/report.json")
        describe_screenshots(target, device, report["screenshots"])
        replay.save(target / "report.json", report)
        results.append(report)
        step = next(c["step"] for c in report["checks"] if c.get("check_id") == "core" and c["passed"])
        frame = next(s for s in report["screenshots"] if s["step_index"] == step and not s.get("sequence"))
        samples[device] = dict(label=frame["label"], file=frame["file"], sha=frame["sha256"],
                               pixels=frame["runtime"].get("asset_pixels", {}))
    checks = production_results(game, run["game_production"], results, revision)
    # No imported visual reviews. This pass cannot replace either recorded delivery result.
    result = dict(revision=revision, probe=replay.sha(HERE.parents[2] / "core/ruojing/game_probe.js"),
                  samples=samples, gates={c["id"]: c["status"] for c in checks})
    replay.save(output / "summary.json", result)
    print(arm, result["gates"], [v["pixels"] for v in samples.values()], flush=True)


if __name__ == "__main__":
    for key in ("self", "notes"):
        asyncio.run(verify(key))
