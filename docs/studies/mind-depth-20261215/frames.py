"""Capture intermediate animation frames deterministically, with actual keyboard dispatch."""
import asyncio
import base64
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from build import OUT, ROOM, ROOT, ready, replay, probe_page, PlayStep, perform, OBSERVE

async def size(cdp,w,h):
    await cdp.send("Emulation.setDeviceMetricsOverride",dict(width=w,height=h,deviceScaleFactor=1,mobile=False))
    await asyncio.sleep(.08)

async def shot(cdp,name):
    raw = await cdp.send("Page.captureScreenshot", {"format":"png"})
    (OUT/name).write_bytes(base64.b64decode(raw["data"]))

async def key(cdp, code):
    name = "Enter" if code=="Enter" else "Digit"+code
    assert not await perform(cdp,PlayStep(action="key",key=name,label=name,duration_ms=40))

async def sample(original=False):
    folder = "before" if original else "after"
    doc = ROOT/".validation/gm22/room/generated.html" if original else ROOM/"index.html"
    (OUT/folder).mkdir(parents=True,exist_ok=True)
    rows = []
    async with probe_page(str(replay.DEFAULT_BROWSER),doc.as_uri(),local_only=True) as cdp:
        js = cdp.evaluate
        await size(cdp,390,844)
        await ready(cdp)
        assert await js("window.__ruojingReady")
        await shot(cdp,folder+"/home.png")
        # Stop the game's own frame scheduling. No direct calls to the game or writes to its state.
        await js("""window.queue=[]; window.requestAnimationFrame=fn=>window.queue.push(fn);
            window.tick=ms=>{window.queue.splice(0).forEach(fn=>fn(ms));return window.queue.length};true""")
        await asyncio.sleep(.16)
        assert await js("tick(2000)")>0
        await key(cdp,"Enter")
        await js("tick(2020)")
        await shot(cdp,folder+"/start.png")
        obs = await js(OBSERVE)
        if not original:
            await js("window.followed = document.querySelector('[data-station=\"2\"]');true")
        for i,choice in enumerate("21"):
            base = 2020+i*1600
            await key(cdp,choice)
            for offset in (0,150,320,520,680,830,1120,1600):
                await js(f"tick({base+offset})")
                data = await js("""(() => {
                    const one = el=>{const r=el.getBoundingClientRect();return [r.x,r.y,r.width,r.height].map(x=>+x.toFixed(2))};
                    return {state:window.__ruojingInspect(), text:document.body.innerText,
                    ports:[...document.querySelectorAll('.port')].filter(p=>!p.hidden && +p.style.opacity>0).map(p=>({
                    id:p.dataset.station, followed:p===window.followed, rect:one(p.querySelector('svg.land')),
                    label:p.querySelector('.tag').innerText, tag:one(p.querySelector('.tag'))})),
                    letter:document.getElementById('letter')?one(document.getElementById('letter')):null}
                })()""")
                rows.append(dict(step=i+1,ms=offset,**data))
                await shot(cdp,f"{folder}/{i+1}-{offset}.png")
            print(folder,i+1,[(r["ms"],r["state"]["completed"],[p["id"] for p in r["ports"]]) for r in rows if r["step"]==i+1],flush=True)
        assert not cdp.errors and not cdp.blocked,cdp.errors[:3]
    replay.save(OUT/folder/"sample.json",dict(sha=replay.sha(doc),rows=rows,canvas={k:obs[k] for k in ("viewport","canvases","canvas_rects")}))
    if original:
        assert rows[0]["state"]["current"] == 5 and rows[8]["state"]["current"] == 2
    else:
        assert all(len(r["ports"])<=2 for r in rows)
        assert [r["state"]["current"] for r in [rows[0],rows[3],rows[7],rows[8],rows[-1]]] == [1,1,5,5,2]
        tracked=[next(p for p in r["ports"] if p["followed"]) for r in rows[:11]]
        assert all("5" in p["label"] for p in tracked)
        widths=[p["rect"][2] for p in tracked]
        assert widths == sorted(widths) and widths[0]<widths[-1]*.5 and len(set(widths))>=4
        assert rows[8]["state"]["total"]==0 and rows[10]["state"]["total"]==5
        assert rows[9]["letter"][2]>0 and rows[10]["ports"][0]["id"]=="2"

if __name__=="__main__":
    asyncio.run(sample("--original" in sys.argv))
