"""Replay archived production routes and sample one delivery with actual browser timing."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build import generated, replay, OUT
from ruojing.playtesting import run_scenario, PlayScenario

def timing(report, label):
    burst=next(r for r in report["screenshots"] if r.get("sequence"))
    frames=burst["sequence"]
    times=[f["elapsed_ms"] for f in frames]
    assert times==sorted(times) and len(set(f["file"] for f in frames))==len(frames)==4
    still=next(r for r in report["screenshots"] if r["step_index"]==burst["step_index"] and not r.get("sequence"))
    return dict(source=label,device=report["scenario"]["device"],action_index=burst["step_index"],
                offsets=[t-times[0] for t in times],still_ms=still["elapsed_ms"]-times[0],
                pages=report.get("browser_runs",1))

async def run(game,scenario,name):
    output=OUT/"bursts"/(name+"-"+scenario.device)
    result=await run_scenario(str(replay.DEFAULT_BROWSER),game,output,scenario,production=True,
                             require_performance=False,require_audio=False,mind_loop="delivery",extra_pages=0)
    result.update(scenario=scenario.model_dump())
    assert result["ok"] and all(c["passed"] for c in result["checks"]), (result.get("errors"),[c for c in result["checks"] if not c["passed"]][:1])
    row=timing(result,name)
    assert row["offsets"][1] < row["still_ms"] and row["pages"]==1
    print(row,flush=True)
    return row

async def main():
    original,record,run_record=generated()
    timing_rows=[]
    for item in run_record["tasks"][0]["playtests"]:
        if item["revision"]!=record["final_revision"]:
            continue
        archive=original.parent/"runtime/playtests"/item["id"]/"report.json"
        assert replay.sha(archive)==item["report_sha"]
        old=replay.read(archive)
        scenario=PlayScenario.model_validate(old["scenario"])
        timing_rows.append(timing(old,"archive"))
        timing_rows.append(await run(original,scenario,"replay"))
        # Keep the input device, but allow the edited game's foreground action to finish.
        def choice(key,id,core=False):
            return dict(label=id,duration_ms=60,capture=True,burst=core,purpose="core" if core else None,
                        **(dict(action="key",key=key) if scenario.device=="desktop" else dict(action="touch",selector="#"+id)))
        inspect=PlayScenario(name="投递过程实拍",device=scenario.device,seed=1701,steps=[
            choice("Enter","start"),choice("Digit2","k2"),
            dict(label="到站",action="wait",duration_ms=1200,capture=True),
            choice("Digit1","k1",True),dict(label="完成",action="wait",duration_ms=1300,capture=True)])
        timing_rows.append(await run(OUT/"source",inspect,"edited"))
    assert len(timing_rows)==6
    replay.save(OUT/"bursts.json",dict(rows=timing_rows))

if __name__=="__main__":
    asyncio.run(main())
