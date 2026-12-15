"""Re-evaluate the one newly generated game without changing its files or requesting a model."""
import asyncio
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import ROOT, gallery, replay
from smoke import paths, ready, screen
from ruojing.playtesting import PlayStep, perform, probe_page

DATA = ROOT / ".validation/gm22"
LIVE = DATA / "trial/live"
ROOM = DATA / "room"
CHECK = DATA / "check"


def generated():
    record = replay.read(LIVE/"generation.json")
    run = replay.read(LIVE/record["run_file"])
    game = LIVE / record["game"]
    assert record["status"]=="completed" and record["usage_complete"]
    assert (LIVE/"job.json").is_file() and replay.read(LIVE/"job.json")["prompt"] == replay.read(
        ROOT/".validation/gm20/trial/live/job.json")["prompt"]
    assert game.resolve().is_relative_to(LIVE.resolve()) and not any(p.is_symlink() for p in game.rglob("*"))
    revision = replay.source_revision(game)
    assert record["final_revision"] == revision and len(run["quality_results"]) == 11
    assert all(x["status"] == "passed" and x["revision"] == revision for x in run["quality_results"])
    return game, record, run


async def offline():
    doc = ROOM / "generated.html"
    scores = {}
    async with probe_page(str(replay.DEFAULT_BROWSER),doc.as_uri(),local_only=True) as cdp:
        await screen(cdp,390)
        await ready(cdp)
        async def press(key):
            assert not await perform(cdp,PlayStep(action="key",key=key,label=key,duration_ms=65))

        async def label(selector):
            text = await cdp.evaluate("document.querySelector('"+selector+"').innerText")
            return re.sub(r"\s+","",text)
        for route,score in paths():
            await press("Enter")
            await asyncio.sleep(.24)
            fuel = 1
            for i,key in enumerate(route):
                letters = [1,5,2,4,1]
                assert await label("#now") == "本站"+str(letters[i])+"封"
                if i<4:
                    assert await label("#next") == "下站"+str(letters[i+1])+"封"
                assert await cdp.evaluate("document.getElementById('k1').disabled") == (fuel==0)
                if not fuel:
                    await press("Digit1")
                    assert await label("#now") == "本站"+str(letters[i])+"封"
                await press("Digit"+key)
                fuel = fuel-1 if key=="1" else min(fuel+1,2)
            for _ in range(30):
                if await cdp.evaluate("document.querySelector('#replay').getClientRects().length > 0"):
                    break
                await asyncio.sleep(.095)
            text = await label("body")
            assert "送达"+str(score)+"封" in text and await cdp.evaluate(
                "document.querySelector('#replay').getClientRects().length>0"), (route,text[:100])
            scores[route]=score
        assert len(scores)==19 and scores["21211"]==max(scores.values())==10 and not cdp.errors and not cdp.blocked
    replay.save(CHECK/"offline.json",dict(scores=scores,sha=replay.sha(doc)))
    print("offline",len(scores),"best",max(scores.values()),flush=True)


async def main():
    game,record,run=generated()
    revision=record["final_revision"]
    if "--offline" not in sys.argv:
        dest,sha=await gallery.build_game(game,DATA/"cache",DATA/"bundle",revision)
        assert gallery.place(ROOM,"generated.html",(DATA/"cache"/dest).read_bytes())==sha
        print("standalone",sha[:14],flush=True)
    if "--browser" not in sys.argv:
        await offline()
    if "--offline" in sys.argv:
        return
    rows=[]
    for w in (390,320,1440):
        for i in range(2):
            item=await replay.one(replay.DEFAULT_BROWSER,game,CHECK/"proof","cloud",i,w,recover="--recover" in sys.argv)
            assert item
            row,where=replay.evidence_for(CHECK/"proof"/f"{w}-{i}")
            report=replay.measured_report(row,where)
            assert row["revision"]==revision and row["scenario"]==replay.plan("cloud",i,w).model_dump(mode="json",exclude_none=True)
            checks=replay.assess(replay.CASES["cloud"],replay.plan("cloud",i,w),i,report)
            assert item["passed"]==checks["passed"]
            rows.append(dict(width=w,order=i,**checks))
            print(w,i,checks["passed"],[len(checks[k]) for k in ("small","overflow","clipped")],flush=True)
    replay.save(CHECK/"results.json",dict(revision=revision,rows=rows))


if __name__ == "__main__":
    asyncio.run(main())
