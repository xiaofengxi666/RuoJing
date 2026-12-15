"""Replay the original maker's first two requests to play, without generating or editing art."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import artifact, OUT, prepare, replay
from measure import checkpoints
from verify import LIVE
from ruojing.mind_scene import scene_reading
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.playtest_images import playtest_panels


def original(root, records, revision):
    game = shutil.copytree(artifact("draft"), root / "first")
    for m in records[6]:
        for call in m.get("tool_calls", ()):
            if call["function"]["name"] != "write_file":
                continue
            args = json.loads(call["function"]["arguments"])
            assert args["path"] in {"style.css", "index.html", "src/main.js", "src/art.js"}
            (game/args["path"]).write_bytes(args["content"].encode("utf8"))
    assert replay.source_revision(game) == revision
    return game


async def compare():
    new = artifact("new")
    run = replay.read(LIVE/replay.read(LIVE/"generation.json")["run_file"])
    task = run["tasks"][0]
    previews = task["diagnostics"]["mind_draft"]["previews"]
    records = checkpoints(new.parent,run)
    rows = []
    with TemporaryDirectory(dir=OUT) as tmp:
        root = Path(tmp)
        first = original(root, records, previews[0]["revision"])
        for label, game, indices in [("first",first,[0,1]),("draft",artifact("draft"),[2]),
                                    ("delivered",new,[0,1]),("manual",prepare(),[0,1])]:
            revision = replay.source_revision(game)
            for n in indices:
                saved = previews[n]
                report = replay.read(new.parent / "runtime/playtests" / saved["id"] / "report.json")
                assert report["revision"] == saved["revision"] and report["ok"]
                if label in ("first","draft"):
                    assert revision == report["revision"]
                scenario = PlayScenario.model_validate(report["scenario"])
                result = await run_scenario(str(replay.DEFAULT_BROWSER), game, root/f"{label}{n}",scenario,
                                            production=True, mind_loop="draft", require_audio=False,
                                            require_performance=False, extra_pages=0)
                result.update(scenario=scenario.model_dump())
                assert result["ok"] and not result.get("blocked_inputs"), result["errors"][:2]
                reading = scene_reading(result)
                if reading:
                    result["scene_reading"] = reading
                pair = [p[0] for p in playtest_panels(result, draft=True) if p[2] in ("before input","after input")]
                print(label,scenario.device,"reading",reading and reading["values"],"pair",pair,flush=True)
                if not reading and label != "manual":
                    print("strips",[(s.get("runtime") or {}).get("choice_strip") for s in result["steps"]][:4])
                rows.append(dict(source=label, revision=revision, device=scenario.device, steps=len(scenario.steps),
                                 new_pair=pair, reading=reading, pages=result.get("browser_runs",1)))
    assert len(rows)==7 and all(r["pages"]==1 for r in rows)
    assert all(bool(r["reading"]) == (r["source"]!="manual") for r in rows)
    assert all(r["new_pair"]==r["reading"]["steps"] for r in rows if r["reading"])
    observed = []
    for item in task["playtests"]:
        file = new.parent / "runtime/playtests" / item["id"] / "report.json"
        assert replay.sha(file) == item["report_sha"]
        report = replay.read(file)
        review = report["visual_review"]
        observed.append(dict(device=report["device"], composition=review["art_rubric"]["composition"]["score"],
                             layout=review["production_rubric"]["layout"]["score"]))
    replay.save(OUT/"diagnosis.json",dict(offline=True, comparisons=rows, historical_scores=observed))
    print("historical scores",observed)


if __name__ == "__main__":
    asyncio.run(compare())
