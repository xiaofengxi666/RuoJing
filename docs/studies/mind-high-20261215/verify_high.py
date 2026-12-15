"""Offline QA for the high-effort build. Observe public controls and results using trusted input."""
import asyncio
import base64
import sys
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from pack import ROOM, OUT, replay, ready, paths, perform, PlayStep, probe_page

GAME=ROOM/"index.html"
LETTERS=[1,5,2,4,1]


async def measure(cdp):
    return await cdp.evaluate(r"""(() => {
      const el=id=>document.getElementById(id);
      const rect=el=>{const r=el.getBoundingClientRect();return [r.left,r.top,r.width,r.height].map(x=>+x.toFixed(2))};
      const visible=e=>{const r=e.getBoundingClientRect();return r.width>0&&r.height>0&&r.right>0&&r.left<innerWidth
            &&r.bottom>0&&r.top<innerHeight&&getComputedStyle(e).visibility==='visible'};
      return {page:el('game').dataset.page,station:+el("station").innerText, fuel:el('fuel').querySelectorAll('.on').length,
        total:+el("score").innerText,disabled:el('k1').disabled,busy:el('choices').inert, 
        result:visible(el("result"))?el("result").innerText.replace(/\s/g,""):null,
        buttons:[...document.querySelectorAll('button')].filter(visible).map(e=>({id:e.id,rect:rect(e)})),
        tags:[...el('tags').children].flatMap((e,i)=>visible(e)?[{idx:i+1,label:e.querySelector("strong").innerText, 
          value:+e.querySelector("b").innerText,rect:rect(e)}]:[]),
        overflow:document.documentElement.scrollWidth>innerWidth+1,
        canvas:[el("sky").width,el("sky").height,...rect(el("sky")).slice(2)]}
    })()""")


async def settled(cdp):
    for i in range(80):
        if await cdp.evaluate("""document.getElementById("game").dataset.page!=='home' &&
            !document.getElementById("choices").inert"""):
            return await measure(cdp)
        await asyncio.sleep(.04)
    raise AssertionError("the choice control stayed locked")


async def press(cdp, action, touch):
    name="k"+action if action in ("1","2") else action
    args=dict(action="touch",selector="#"+name) if touch else dict(action="key",key="Digit"+action if name.startswith("k") else "Enter")
    assert not await perform(cdp,PlayStep(label=name, duration_ms=45, **args))


async def shot(cdp,name):
    raw=await cdp.send("Page.captureScreenshot",{"format":"png"})
    data=base64.b64decode(raw["data"])
    (OUT/"screens").mkdir(exist_ok=True)
    (OUT/"screens"/name).write_bytes(data)


def check(state,i,fuel,total):
    assert state["page"]=="play" and state["station"]==i+1 and state["total"]==total, state
    assert state["fuel"]==fuel and state["disabled"]==(not fuel), state
    assert [(t["idx"],t["value"]) for t in state["tags"]]==[(j+1,LETTERS[j]) for j in range(i,min(5,i+2))],state


async def play(cdp,route,touch,first=False,width=None):
    await press(cdp,"start" if first else "replay",touch)
    fuel,total=1,0
    states=[]
    for i,key in enumerate(route):
        state=await settled(cdp)
        check(state,i,fuel,total)
        states.append(state)
        if width:
            await asyncio.sleep(.10)
            await shot(cdp,f"{width}-{i+1}.png")
        if not fuel:
            await press(cdp,"1",False)
            state=await measure(cdp)
            check(state,i,fuel,total)
            assert not state["busy"]
        await press(cdp,key,touch)
        fuel=fuel-1 if key=="1" else min(2,fuel+1)
        if key=="1":
            total+=LETTERS[i]
    state=await settled(cdp)
    assert state["page"]=="end" and state["result"]==f"送达{total}封" and total==dict(paths())[route],(state,route)
    assert "replay" in [b["id"] for b in state["buttons"]]
    states.append(state)
    if width:
        await shot(cdp,f"{width}-end.png")
    return total,states


async def size(cdp,w,h):
    await cdp.send("Emulation.setDeviceMetricsOverride",dict(width=w,height=h,deviceScaleFactor=1,mobile=False))
    await cdp.send("Emulation.setTouchEmulationEnabled",dict(enabled=w<1000,maxTouchPoints=2))
    await asyncio.sleep(.12)


async def main():
    exhaustive="--all" in sys.argv
    sha=replay.sha(GAME)
    assert sha==replay.read(OUT/"audit.json")["package"]
    async with probe_page(str(replay.DEFAULT_BROWSER),GAME.as_uri(),local_only=True) as cdp:
        await ready(cdp)
        for _ in range(60):
            if await cdp.evaluate("!!window.__ruojingReady"):
                break
            await asyncio.sleep(.09)
        assert await cdp.evaluate("!!window.__ruojingReady"),cdp.errors[:3]
        if "--gallery" in sys.argv:
            views={}
            for i,(w,h) in enumerate([(390,844),(320,568),(1440,900)]):
                await size(cdp,w,h)
                total,states=await play(cdp,"21212",w!=1440,first=i==0,width=f"compare-{w}")
                assert total==9 and states[-1]["result"]=="送达9封"
                views[str(w)]=dict(states=states,files={
                    str(n):replay.sha(OUT/"screens"/f"compare-{w}-{n}.png") for n in (1,2,5,"end")})
            record=dict(route="21212",views=views)
            print("Matched comparison", list(views), "9 letters")
        elif exhaustive:
            await size(cdp,1440,900)
            scores={}
            for i,(route,expected) in enumerate(paths()):
                actual,_=await play(cdp,route,False,first=i==0)
                scores[route]=actual
                assert actual==expected
                print(route,actual,flush=True)
            assert len(scores)==19 and max(scores.values())==10
            record=dict(scores=scores)
        else:
            layouts=[]
            for i,(w,h) in enumerate([(390,844),(320,568),(1440,900)]):
                await size(cdp,w,h)
                if i==0:
                    await shot(cdp,"home.png")
                score,states=await play(cdp,"21211",w!=1440,first=i==0,width=w)
                flags=[(i,b["id"]) for i,s in enumerate(states) for b in s["buttons"] if min(b["rect"][2:])<44]
                clipped=[(i,t["idx"]) for i,s in enumerate(states[:5]) for t in s["tags"] if t["rect"][0]<0 or t["rect"][1]<0
                         or t["rect"][0]+t["rect"][2]>w+1 or t["rect"][1]+t["rect"][3]>h+1]
                layouts.append(dict(width=w,height=h,score=score,states=states,small=flags,clipped=clipped))
                other,_=await play(cdp,"12121",w!=1440)
                print(w,score,other,"small",flags,"clipped",clipped,flush=True)
            record=dict(layouts=layouts)
        assert not cdp.errors and not cdp.blocked,(cdp.errors[:2],cdp.blocked[:1])
        assert sha==replay.sha(GAME)
        name="gallery.json" if "--gallery" in sys.argv else "scores.json" if exhaustive else "layouts.json"
        replay.save(OUT/name,dict(package=sha,**record))

if __name__=="__main__":
    asyncio.run(main())
