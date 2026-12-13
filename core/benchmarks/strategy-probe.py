"""Compare the shipped solution with a seeded shuffle and no input, without model calls."""
import argparse
import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.benchmark import save
from ruojing.decision_probe import decision_routes, measured_outcome, strategy_window
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.template_catalog import catalog, write_game


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--seed", type=int, default=123)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    selected = ["tpl_00000000100" + suffix for suffix in "1567de"]
    results = []
    for record, files, scenarios in catalog(selected):
        game = args.output / record.id / "game"
        write_game(game, files)
        revision = source_revision(game)
        for device in ("desktop", "mobile"):
            solution = next(route for route in scenarios if route.device == device)
            scenario = PlayScenario.model_validate(dict(solution.model_dump(), seed=args.seed))
            window = strategy_window(scenario)
            if not window:
                raise ValueError(f"No strategy window: {record.id} {device}")
            routes = decision_routes(game, scenario, window)
            routes["original"] = scenario
            outcomes = {}
            for name, route in routes.items():
                folder = args.output / record.id / device / name
                raw = await run_scenario(args.browser, game, folder, route, production=True, stop_at_ending=name != "original",
                                         require_audio=False, require_performance=False, extra_pages=0)
                save(folder / "report.json", dict(raw, scenario=route.model_dump(), revision=revision))
                end = window[1] if name == "original" else len(raw["steps"]) - 1
                start = measured_outcome(raw, window[0] - 1, "phase")
                outcomes[name] = measured_outcome(raw, end, "phase") if start == "playing" else None
            if source_revision(game) != revision:
                raise ValueError(f"Source changed: {record.id}")
            results.append(dict(template=record.id, revision=revision, device=device, **outcomes))
            print(record.id, device, outcomes, flush=True)
    if len(results) != len(selected) * 2:
        raise ValueError("Missing device or template")
    save(args.output / "summary.json", dict(seed=args.seed, results=results))


if __name__ == "__main__":
    asyncio.run(main())
