"""Exercise the GameMind browser probe on the same offline actions in both games."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from build import OUT, generated, replay
from ruojing.mind_scene import canvas_scale, scene_reading
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.playtest_images import playtest_panels

async def main():
    src, record, _ = generated()
    rows=[]
    for w,h in ((390,844),(320,568),(1440,900)):
        mobile=w<600
        def action(key,control):
            return dict(label=control,duration_ms=60,capture=True,**(
                dict(action="touch",selector="#"+control) if mobile else dict(action="key",key=key)))
        scenario=PlayScenario(name="cloud-observation",seed=1701,width=w,height=h,device="mobile" if mobile else "desktop",
                              steps=[action("Enter","start"), action("Digit2","k2"),
                                     dict(action="wait",label="arrival",duration_ms=1150,capture=True),
                                     action("Digit1","k1"),dict(action="wait",label="delivered",duration_ms=1250,capture=True)])
        for name,game in (("original",src),("edited",OUT/"source")):
            result=await run_scenario(str(replay.DEFAULT_BROWSER),game,OUT/"probe"/f"{name}-{w}",scenario,
                                      production=True,mind_loop="draft",require_audio=False,
                                      require_performance=False,extra_pages=0)
            result.update(scenario=scenario.model_dump())
            assert result["ok"] and not result.get("blocked_inputs"),result.get("errors",[])[:3]
            reading=scene_reading(result)
            scale=canvas_scale(result)
            if reading:
                result["scene_reading"]=reading
            pair=[p[0] for p in playtest_panels(result,draft=True) if p[2] in ("before input","after input")]
            final=result["steps"][-1]["observation"]["state"]
            assert final["completed"]==2 and final["total"]==5 and final["fuel"]==1,final
            print(name,w,reading and reading["kind"],scale and scale["x_to_y"],pair,flush=True)
            if name=="original" and not reading:
                print([s["runtime"].get("scene_labels") for s in result["steps"]],flush=True)
            rows.append(dict(name=name,width=w,revision=replay.source_revision(game),reading=reading,scale=scale,
                             pair=pair,final=final,pages=result.get("browser_runs",1)))
    replay.save(OUT/"observations.json",dict(rows=rows))
    assert all(r["pages"]==1 for r in rows)
    assert all(bool(r["scale"]) == (r["name"]=="original" and r["width"]<600) for r in rows)
    for row in rows:
        if row["name"]=="original":
            assert row["reading"]["kind"]=="fixed_labels" and row["pair"]==[0,1]
        else:
            assert not row["reading"] and not row["scale"]
    assert replay.source_revision(src)==record["final_revision"]

if __name__=="__main__":
    asyncio.run(main())
