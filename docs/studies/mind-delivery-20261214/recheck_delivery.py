"""Recheck archived production routes on the current runtime, without reusing visual scores."""
import argparse
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import DEFAULT_BROWSER, ROOT, PlayScenario, read, run_scenario, save, sha, source, source_revision
from ruojing.game_production import production_results


def summarize_trial(report):
    trial = report["audio_trial"]
    index = trial["source_step"]
    slot = next(item for item in report["screenshots"]
                if item.get("step_index") == index and not item.get("sequence"))["runtime"]
    actions = [dict(purpose=item["action"]["purpose"], previous=item["check"]["previous"],
                    actual=item["check"]["actual"], levels=item["runtime"]["audio_peak"])
               for item in trial["steps"] if item["action"]["purpose"] in ("muted_core", "core")]
    return dict(pages=report["browser_runs"], audio=trial["ok"], actions=actions,
                rearm=trial.get("rearm_source_steps", []), assets=slot["assets"], pixels=slot.get("asset_pixels", {}))


async def verify(root, name, out, browser):
    folder = root / "mind" / name
    game = source(folder, "mind", name)
    info = read(folder / "generation.json")
    revision = info["final_revision"]
    run = read(folder / info["run_file"])
    records = {r["id"]: r for task in run["tasks"] for r in task["playtests"]}
    old, fresh, results = [], [], {}
    for file in sorted((game.parent / "runtime/playtests").glob("*/report.json")):
        data = read(file)
        if data["revision"] != revision or "audio_trial" not in data:
            continue
        device = data["device"]
        assert device not in results and data["ok"] and sha(file) == records[data["id"]]["report_sha"]
        scenario = PlayScenario.model_validate(data["scenario"])
        dest = out / name / device
        dest.mkdir(parents=True, exist_ok=False)
        result = await run_scenario(str(browser), game, dest, scenario, production=True, require_audio=True,
                                    require_performance=True, mind_loop="delivery", narrow_layout=device == "mobile",
                                    extra_pages=data["browser_runs"] - 1)
        result.update(revision=revision, scenario=scenario.model_dump(), id="local_" + device)
        new_file = dest / "report.json"
        save(new_file, result)
        assert source_revision(game) == revision and result["ok"] and not result["errors"], result["errors"]
        assert [s["action"] for s in result["steps"]] == [s["action"] for s in data["steps"]]
        assert all(check["passed"] for check in result["checks"])
        old.append(data)
        fresh.append(result)
        results[device] = dict(original_sha=sha(file), replay_sha=sha(new_file),
                               before=summarize_trial(data), after=summarize_trial(result))
        print(name, device, results[device]["after"], flush=True)
    assert set(results) == {"desktop", "mobile"}

    def gates(reports):
        return {row["id"]: row["status"] for row in
                production_results(game, run["game_production"], reports, revision)}

    before, after = gates(old), gates(fresh)
    assert before == {row["id"]: row["status"] for row in run["quality_results"]}
    assert after["production_visual"] == "unverified"
    print(name, {key: value for key, value in after.items() if value != "passed"}, flush=True)
    summary = dict(revision=revision, original_status=info["status"], devices=results, before=before, after=after)
    save(out / name / "summary.json", summary)
    return summary


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=ROOT / ".validation/rq01")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--browser", type=Path, default=DEFAULT_BROWSER)
    parser.add_argument("names", nargs="*", default=["tram1", "snow1", "pond1", "cloud2"])
    args = parser.parse_args()
    summary = {name: await verify(args.root, name, args.out, args.browser) for name in args.names}
    save(args.out / "summary.json", summary)


if __name__ == "__main__":
    asyncio.run(main())
