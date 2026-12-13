"""Replay the frozen-lake benchmark's choice check on a static-ice template copy."""

import argparse
import asyncio
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "core"))

from ruojing.benchmark import save
from ruojing.playtest_assets import read_json
from ruojing.template_catalog import catalog, write_game
from ruojing.web_quality_benchmark import SUITE, replay


def choice_marker(position):
    return {
        "action": "wait", "duration_ms": 1100, "label": "choice-result", "capture": True,
        "expect": {"area": "progress", "source": "state", "path": "tileId", "value": position},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)

    template, files, scenarios = next(catalog(["tpl_00000000100e"]))
    game = out / "game"
    write_game(game, files)
    # Expose the actual position under the name required by the benchmark.
    with (game / "src/main.js").open("a", encoding="utf-8") as script:
        script.write("""
const inspectOriginal = window.__ruojingInspect;
window.__ruojingInspect = () => {
  const state = inspectOriginal();
  return {...state, tileId: state.position};
};
""")

    routes = {}
    for scenario in scenarios[:2]:  # The shipped winning route for each device.
        start, first_slide, *rest = [step.model_dump(exclude_none=True) for step in scenario.steps]
        routes[scenario.device] = {
            "A": [start, choice_marker(10), first_slide, *rest],
            "B": [start, first_slide, choice_marker(12), *rest],
        }
    save(game / "quality-routes.json", routes)

    case = next(case for case in read_json(SUITE)["cases"] if case["id"] == "frozen-lake")
    result = asyncio.run(replay(game, out, args.browser, case, seed=123))
    result.update(case=case["id"], seed=123, template_revision=template.source.revision)
    save(out / "result.json", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["gates"]["desktop"] and result["gates"]["mobile"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
