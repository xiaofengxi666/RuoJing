"""Follow the preannounced station on an untouched build, in real time and on a sampled clock."""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify_high import GAME, OUT, measure, press, settled, size, shot, check
from pack import replay, probe_page, ready

# Only the browser clock is stepped. Inputs still originate in the browser's input dispatcher.
CLOCK = """(() => {
  let t=performance.now()+500;
  const queue=[];
  window.requestAnimationFrame=fn=>queue.push(fn);
  Object.defineProperty(performance,'now',{value:()=>t});
  window.advanceTo=ms=>{
    t=window.base+ms;
    queue.splice(0).forEach(fn=>fn(t));
    for(const a of document.getAnimations()){
      if(!a.target && !a.effect)continue;
      a.pause();a.currentTime=ms;
    }
    return queue.length;
  };
  window.base=t;
  return true;
})()"""

OBSERVE = """(() => {
  const tag=window.tracked, toast=document.querySelector("#toast");
  const rect=tag.getBoundingClientRect();
  return {same:tag===document.querySelector("#tags").children[1+window.turn],
          value:+tag.querySelector("b").innerText,label:tag.querySelector("strong").innerText,
          center:[rect.x+rect.width/2,rect.y+rect.height/2].map(x=>+x.toFixed(2)),
          toast:toast.innerText,alpha:+getComputedStyle(toast).opacity,
          game:window.__ruojingInspect()};
})()"""


async def initialize(cdp,width,height):
    await size(cdp,width,height)
    await ready(cdp)
    assert await cdp.evaluate("!!window.__ruojingReady")


async def doubles(width,height,touch):
    async with probe_page(str(replay.DEFAULT_BROWSER),GAME.as_uri(),local_only=True) as cdp:
        await initialize(cdp,width,height)
        await press(cdp,"start",touch)
        check(await settled(cdp),0,1,0)
        # A second, real key press or tap in the same transition must not spend another turn.
        tests=[]
        for j,action in enumerate("21"):
            await cdp.evaluate("""window.times=[];for(const ev of ['keydown','touchstart']) {
              if(!window.observer){window.observer=e=>window.times.push([e.type,e.timeStamp,e.isTrusted])}
              addEventListener(ev,window.observer,{capture:true});
            } true""")
            x,y=await cdp.evaluate(f"""(() => {{
                const r=document.getElementById("k{action}").getBoundingClientRect();
                return [r.left+r.width/2,r.top+r.height/2];
            }})()""")
            for n in range(2):
                if touch:
                    await cdp.send("Input.dispatchTouchEvent",dict(type="touchStart",touchPoints=[dict(x=x,y=y)]))
                    await asyncio.sleep(.035)
                    await cdp.send("Input.dispatchTouchEvent",dict(type="touchEnd",touchPoints=[]))
                else:
                    code=dict(code="Digit"+action,key=action,windowsVirtualKeyCode=ord(action))
                    await cdp.send("Input.dispatchKeyEvent",dict(type="keyDown",**code))
                    await asyncio.sleep(.035)
                    await cdp.send("Input.dispatchKeyEvent",dict(type="keyUp",**code))
                if not n:
                    await asyncio.sleep(.045)
                    assert (await measure(cdp))["busy"]
            inputs=await cdp.evaluate("window.times")
            assert len(inputs)==2 and all(entry[2] for entry in inputs),inputs
            gap=round(inputs[1][1]-inputs[0][1],1)
            assert 0<gap<820 and (await measure(cdp))["busy"],inputs
            state=await settled(cdp)
            check(state,j+1,2-j,5*j)
            tests.append(dict(action=action,gap_ms=gap,station=state["station"],score=state["total"],fuel=state["fuel"]))
        assert not cdp.errors and not cdp.blocked,cdp.errors[:2]
        print(width,tests,flush=True)
        return dict(width=width,input="touch" if touch else "keyboard",tests=tests)


async def frames(width,height):
    async with probe_page(str(replay.DEFAULT_BROWSER),GAME.as_uri(),local_only=True) as cdp:
        await initialize(cdp,width,height)
        js=cdp.evaluate
        await js(CLOCK)
        await asyncio.sleep(.15)
        assert await js("advanceTo(0)")>0
        await press(cdp,"start",False)
        await js("advanceTo(100)")
        rows=[]
        for i,action in enumerate("21"):
            await js(f"window.turn={i};window.tracked=document.querySelector('#tags').children[{i+1}];"
                     "window.base=performance.now()+200;advanceTo(0)")
            before=await measure(cdp)
            check(before,i,1+i,0)
            if width==390 or i:
                await shot(cdp,f"{width}-turn{i+1}-before.png")
            await press(cdp,action,False)
            for ms in list(range(0,821,20))+[900]:
                assert await js(f"advanceTo({ms})")>0
                state=await measure(cdp)
                item=await js(OBSERVE)
                assert item["same"] and item["value"]==[5,2][i]
                assert state["station"]==i+1+(ms>=820) and state["busy"]==(ms<820),state
                assert item["label"]==("下站" if ms<820 else "本站")
                assert item["game"]["choices"]==i+1
                rows.append(dict(turn=i+1,ms=ms,tags=state["tags"],score=state["total"],**item))
                if (width==390 and i and (ms%40==0 or ms==820)) or (
                    (i or width==390) and ms in (0,160,320,440,500,540,560,580,600,640,720,820,900)):
                    await shot(cdp,f"{width}-turn{i+1}-{ms}.png")
            check(state,i+1,2-i,i*5)
            print(width,i+1,"three visible labels", [r["ms"] for r in rows if r["turn"]==i+1 and len(r["tags"])==3],flush=True)
        assert not cdp.errors and not cdp.blocked,cdp.errors[:2]
        return dict(width=width,rows=rows)


async def main():
    sha=replay.sha(GAME)
    assert sha==replay.read(OUT/"audit.json")["package"]
    dbl=[await doubles(390,844,True),await doubles(1440,900,False)]
    sample=[await frames(w,h) for w,h in [(390,844),(320,568),(1440,900)]]
    assert replay.sha(GAME)==sha
    replay.save(OUT/"handoff.json",dict(package=sha,real_time=dbl,sampled=sample))


if __name__=="__main__":
    asyncio.run(main())
