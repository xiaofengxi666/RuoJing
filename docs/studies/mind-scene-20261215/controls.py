"""Recheck known interrupted Flash artifacts with real inputs and separate read-loop counts."""
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0,str(Path(__file__).resolve().parent))
from validate_new import ROOT, CHECK, replay
from ruojing.playtesting import PlayScenario, PlayStep, Expectation, run_scenario
from ruojing.runtime.opening_progress import read_streak, quarter_used

D = ROOT/".validation/q13/flash15"


def source(arm,case):
    base=D/arm/case
    m=replay.read(base/"generation.json")
    game=base/m["game"]
    assert replay.source_revision(game)==m["final_revision"]
    return game


def counts():
    out={}
    with ZipFile(D/"delivery/game-mind-flash.zip") as z:
        for arm in ("current","mind","compact"):
            for case in ("light","bell","parcel","garden"):
                game=source(arm,case)
                log,=(game.parent/"runtime/rollouts").glob("*/*.jsonl")
                tools={}
                for line in log.read_bytes().splitlines():
                    r=json.loads(line)
                    if r["type"]=="checkpoint":
                        execution=r["data"]["execution"]
                        if execution.get("calls"):
                            tools[execution["step"]]=[call["name"] for call in execution["calls"]]
                rows=json.loads(z.read(f"counts/{arm}/{case}.json"))
                used=streak=0
                read_alert=budget_at=first=None
                for i,row in enumerate(rows,1):
                    if row["writes"]:
                        first=i
                        break
                    used+=row["input"]+row["output"]
                    streak=read_streak(streak,tools.get(i,[]))
                    if streak==3 and not read_alert:
                        read_alert=i+1
                    if quarter_used(dict(limit=800000,used=used)) and not budget_at:
                        budget_at=i+1
                out[f"{arm}/{case}"]=dict(first_attempt=first,next_after_reads=read_alert,
                                          next_after_200k=budget_at,prewrite=used)
    return out


async def check(case,folder):
    original=source("compact",case)
    key=dict(bell="silent",light="long",garden="routes")[case]
    saved=replay.read(D/"tests"/key/"compact"/case/"mobile.json")
    assert saved["source_revision"]==replay.source_revision(original)
    scenario=PlayScenario.model_validate(saved["scenario"])
    seq=scenario.steps
    if case=="bell":
        seq[-1].expect=Expectation(area="feedback",check_id="idle_end",path="phase",value="lost")
    elif case=="light":
        seq.pop()  # The probe itself now waits for the visible controls.
        seq[-1].expect=Expectation(area="ending",check_id="ending",path="phase",value="ended")
        seq.append(PlayStep(action="touch",selector="#overlay-btn",label="重开",
            expect=Expectation(area="restart",check_id="restart",path="phase",value="planning")))
    else:
        seq[-3].expect=Expectation(area="ending",check_id="ending",path="phase",value="allclear")
        seq[-2].expect=Expectation(area="restart",check_id="restart",path="phase",value="playing")
    scenario=PlayScenario.model_validate(scenario.model_dump())
    result=await run_scenario(str(replay.DEFAULT_BROWSER),original,folder/case,scenario,
                              production=True,require_performance=False,require_audio=False,extra_pages=0,
                              mind_loop="delivery")
    last=result["steps"][-1]["observation"]["state"]
    print(case,result["ok"],last.get("phase"),str(result["errors"])[:90],flush=True)
    if case=="bell":
        assert last["phase"]=="won" and last["hits"]==last["totalNotes"]==0
        assert not result["ok"] and "静置" in str(result["errors"])
    elif case=="light":
        assert not result["ok"] and last["phase"]=="ended" and "重开入口" in str(result["errors"])
    else:
        assert result["ok"] and last["level"]==1 and last["phase"]=="playing"
    return dict(ok=result["ok"],phase=last["phase"],revision=saved["source_revision"],error=result["errors"][:1])


async def main():
    rows=counts()
    print("read reminders",sum(bool(row["next_after_reads"]) for row in rows.values()),
          "budget",sum(bool(row["next_after_200k"]) for row in rows.values()),flush=True)
    with TemporaryDirectory(dir=CHECK) as temp:
        routes={case:await check(case,Path(temp)) for case in ("bell","light","garden")}
    replay.save(CHECK/"controls.json",dict(historical_analysis=rows,offline_mobile=routes))


if __name__=="__main__":
    asyncio.run(main())
