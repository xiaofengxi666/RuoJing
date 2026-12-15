"""Check continuity of the same landmarks during every handoff, including the final stop."""
import asyncio
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from frames import size, key, shot
from build import ROOT, OUT, ROOM, probe_page, replay, ready

edited = ROOM/"index.html"
original = ROOT/".validation/gm22/room/generated.html"


async def duplicate(doc):
    async with probe_page(str(replay.DEFAULT_BROWSER),doc.as_uri(),local_only=True) as cdp:
        await size(cdp,390,844)
        await ready(cdp)
        await key(cdp,"Enter")
        await key(cdp,"2")
        await key(cdp,"2")
        await asyncio.sleep(1.2)
        state = await cdp.evaluate("window.__ruojingInspect()")
        assert not cdp.errors and not cdp.blocked
    return state


async def track(w,h):
    async with probe_page(str(replay.DEFAULT_BROWSER),edited.as_uri(),local_only=True) as cdp:
        await size(cdp,w,h)
        await ready(cdp)
        js=cdp.evaluate
        await js("""window.queue=[];window.requestAnimationFrame=fn=>window.queue.push(fn);
            window.tick=ms=>{window.queue.splice(0).forEach(fn=>fn(ms));return window.queue.length};true""")
        await asyncio.sleep(.15)
        assert await js("tick(2000)")>0
        await key(cdp,"Enter")
        await js("""window.originals=Array.from(document.querySelectorAll('.port'));
        window.sample=ms=>{
          tick(ms);
          const visible=Array.from(document.querySelectorAll('.port')).filter(p=>!p.hidden&&+p.style.opacity>0);
          return {ports:visible.map(el=>{
            const tag=el.querySelector('.tag'), land=el.querySelector('.land').getBoundingClientRect();
            return {id:originals.indexOf(el)+1,count:+tag.querySelector('b').textContent,
                    width:+land.width.toFixed(2),x:+(land.x+land.width/2).toFixed(2),y:+(land.y+land.height/2).toFixed(2)};
          }),state:window.__ruojingInspect(),end:!document.querySelector('#end').hidden,
          locked:document.querySelector('#k2').disabled, letter:!document.querySelector('#letter').hidden};
        };tick(2100)""")
        rows=[]
        mail=[1,5,2,4,1]
        for i,digit in enumerate("21211"):
            await key(cdp,digit)
            frames=[]
            for ms in range(0,1251,25):
                frame=await js(f"sample({2100+1250*i+ms})")
                ports=frame["ports"]
                ids=[p["id"] for p in ports]
                if frame["end"]:
                    assert i==4 and frame["state"]["total"]==10 and ms>=890
                else:
                    assert all(p["id"] and p["count"]==mail[p["id"]-1] for p in ports)
                    assert 1<=len(ids)<=2 and (len(ids)==1 or ids[1]==ids[0]+1)
                    assert i+2 in ids if i<4 else ids==[5]
                    if ms<=(450 if digit=="1" else 350):
                        assert i+1 in ids and frame["locked"] and i+3 not in ids
                    if frame["letter"]:
                        assert digit=="1" and i+1 in ids
                frames.append(dict(ms=ms,**frame))
            if i<4:
                follow=[next(p for p in f["ports"] if p["id"]==i+2) for f in frames]
                assert frames[0]["ports"][-1]["id"]==frames[-1]["ports"][0]["id"]==i+2
                widths=[p["width"] for p in follow]
                assert len(set(widths))>=19 and sorted(widths)==widths and widths[-1]>widths[0]*2
                assert [p["y"] for p in follow]==sorted(p["y"] for p in follow)
                assert not frames[-1]["locked"]
                rows.append(dict(station=i+2,count=mail[i+1],from_width=widths[0],to_width=widths[-1],
                                 sizes=len(set(widths)),samples=len(frames)))
            else:
                assert frames[-1]["end"]
                rows.append(dict(ending=True,first_end_ms=next(f["ms"] for f in frames if f["end"]),
                                 samples=len(frames)))
        assert not cdp.errors and not cdp.blocked
        print(w,rows[0],rows[-1],flush=True)
        return dict(width=w,height=h,steps=rows)


async def main():
    old,new=await duplicate(original),await duplicate(edited)
    print("quick double press completed",old["completed"],new["completed"],flush=True)
    assert old["completed"]==2 and new["completed"]==1
    rows=[await track(w,h) for w,h in [(390,844),(320,568),(1440,900)]]
    replay.save(OUT/"journey.json",dict(sha=replay.sha(edited),duplicates=[old,new],rows=rows))

if __name__=="__main__":
    asyncio.run(main())
