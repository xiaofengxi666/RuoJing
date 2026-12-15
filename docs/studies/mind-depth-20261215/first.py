"""Recover the maker's actual first play from versioned writes and reuse its input sequences."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build import OUT, generated, replay
from validate_new import LIVE
from measure import checkpoints
from ruojing.mind_scene import canvas_scale, scene_reading
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.playtest_images import playtest_panels

async def main():
    game, record, run = generated()
    previews = run["tasks"][0]["diagnostics"]["mind_draft"]["previews"]
    history = checkpoints(game.parent,run)[4]
    rows=[]
    with TemporaryDirectory(dir=OUT) as tmp:
        first=shutil.copytree(LIVE/"draft", Path(tmp)/"first")
        for message in history:
            for action in message.get("tool_calls",()):
                if action["function"]["name"]!="write_file":
                    continue
                args=json.loads(action["function"]["arguments"])
                assert args["path"] in {"index.html","style.css","src/main.js"}
                (first/args["path"]).write_bytes(args["content"].encode())
        for index, preview in enumerate(previews):
            current = first if index<2 else LIVE/"draft"
            report = replay.read(game.parent/"runtime/playtests"/preview["id"]/"report.json")
            assert replay.source_revision(current)==preview["revision"]==report["revision"]
            scenario = PlayScenario.model_validate(report["scenario"])
            out = OUT/"first"/str(index)
            result = await run_scenario(str(replay.DEFAULT_BROWSER),current,out,scenario,production=True,
                                        require_audio=False,require_performance=False,extra_pages=0,mind_loop="draft",
                                        **({"narrow_layout":True} if scenario.device=="mobile" else {}))
            result.update(scenario=scenario.model_dump())
            assert result["ok"] and not result.get("blocked_inputs"),result.get("errors")
            scale,reading = canvas_scale(result),scene_reading(result)
            if reading:
                result.update(scene_reading=reading)
            pair = [p[0] for p in playtest_panels(result,draft=True) if p[2] in ("before input","after input")]
            print(index,scenario.device,scale and scale["x_to_y"],reading and reading["kind"],pair,flush=True)
            rows.append(dict(preview=index,device=scenario.device,revision=preview["revision"],scale=scale,
                             reading=reading,pair=pair,pages=result.get("browser_runs",1),
                             frames=[dict(file=r["file"],sha=replay.sha(out/r["file"]),at=r.get("elapsed_ms")) for r in result["screenshots"]]))
    assert replay.source_revision(game)==record["final_revision"]
    assert all(r["pages"]==1 for r in rows)
    replay.save(OUT/"first.json",dict(rows=rows))
if __name__=="__main__":
    asyncio.run(main())
