"""Exercise the offline artifact on a real clock without using any private game commands."""
import asyncio
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from frames import key, size, shot
from build import OUT, ROOM, paths, replay, probe_page, perform, PlayStep, ready

SIZES=[(320,568),(360,640),(390,844),(412,915),(540,540),(600,800),(768,1024),
       (1024,768),(1280,720),(1440,900),(1920,1080),(568,320),(667,375),(844,390),(915,412)]
GAME=ROOM/"index.html"

async def settled(cdp):
    for _ in range(90):
        if await cdp.evaluate("document.querySelector('#replay').getClientRects().length>0 || "
                              "(!document.querySelector('#game').hidden&&!document.querySelector('#k2').disabled)"):
            return
        await asyncio.sleep(.04)
    raise RuntimeError("controls did not unlock")

async def read(cdp):
    return await cdp.evaluate(r"""(() => {
      const read = id=>document.getElementById(id)?.innerText.replace(/\s+/g,'');
      return {now:read('now'), next:read('next'), fuel:read('fuel'), total:read('total'), stop:read('stop'),
        disabled:document.querySelector('#k1').disabled, replay:!!document.querySelector('#replay').getClientRects().length,
        result:read('result'), record:read('record'), state:window.__ruojingInspect()}
    })()""")

async def action(cdp,target,kind):
    if kind=="key":
        return await key(cdp,target if target in "12" else "Enter")
    name="#"+("k"+target if target in "12" else target)
    assert not await perform(cdp,PlayStep(action=kind,selector=name,label=target,duration_ms=40))

async def route(cdp,route,expected,kind="key",first=False,capture=False):
    await action(cdp,"start" if first else "replay",kind)
    await settled(cdp)
    fuel,total,log=1,0,""
    for i,(choice,count) in enumerate(zip(route,[1,5,2,4,1],strict=True)):
        row=await read(cdp)
        assert not row["replay"] and row["stop"]==f"第{i+1}/5站" and row["total"]==str(total),(route,i,row)
        assert row["now"]==("末站" if i==4 else "本站")+f"{count}封",(route,i,row)
        assert row.get("next")==("下站"+str([5,2,4,1][i])+"封" if i<4 else None),row
        assert row["fuel"]==str(fuel)+"/2" and row["disabled"]==(fuel==0)
        if not fuel:
            await key(cdp,"1")
            assert await read(cdp)==row
        if capture:
            await shot(cdp,f"stage-{i+1}.png")
        await action(cdp,choice,kind)
        await settled(cdp)
        total+=count if choice=="1" else 0
        fuel=fuel-1 if choice=="1" else min(fuel+1,2)
        log+=f"第{i+1}站"+(f"+{count}封" if choice=="1" else "跳过")
    r=await read(cdp)
    assert r["replay"] and r["result"]==f"送达{expected}封" and r["record"]==log and total==expected,r
    assert r["state"]["completed"]==5 and r["state"]["fuel"]==fuel
    if capture:
        await shot(cdp,"end.png")
    return total

async def layout(cdp,name):
    rects=await cdp.evaluate("""(() => {
      const out={};
      for (const [name,selector] of Object.entries({hero:'#balloon',current:'#now',preview:'#next',
          near:'.port:has(#now) .land',far:'.port:has(#next) .land',mute:'#mute',hud:'.hud>div',
          counter:'#progress',controls:'button:not(#mute)',result:'#record',title:'section:not([hidden]) header h1,section:not([hidden]) header h2',
          hint:'#hint'})){
        document.querySelectorAll(selector).forEach((el,i)=>{
          if(!el.getClientRects().length) return;
          const r=el.getBoundingClientRect();
          out[name+i]=[r.x,r.y,r.width,r.height].map(v=>+v.toFixed(2));
        })
      }
      return out;
    })()""")
    w,h=await cdp.evaluate("[innerWidth,innerHeight]")
    issues=[]
    for i,(a,(x,y,b,d)) in enumerate(rects.items()):
        if x<-.5 or y<-.5 or x+b>w+.5 or y+d>h+.5:
            issues.append("edge "+a)
        if a.startswith(("controls","mute")) and min(b,d)<43.9:
            issues.append("small "+a)
        for e,(u,v,g,f) in list(rects.items())[:i]:
            dx=min(x+b,u+g)-max(x,u)
            dy=min(y+d,v+f)-max(y,v)
            if min(dx,dy)>.5:
                issues.append([a,e,round(dx),round(dy)])
    if issues:
        print(w,h,name,issues,flush=True)
    if name=="play":
        assert abs(rects["hero0"][2]/rects["hero0"][3]-200/314)<.001
        assert rects["far0"][2] < rects["near0"][2]*.45
    if w in (320,390,540,600,768,1440,568,844) or issues:
        await shot(cdp,f"{name}-{w}.png")
    return dict(width=w,height=h,phase=name,rects=rects,issues=issues)

async def matrix(cdp):
    rows=[]
    for phase in ("home","play","end"):
        if phase=="play":
            await key(cdp,"Enter")
            await key(cdp,"2")
            await settled(cdp)
        if phase=="end":
            for digit in "1211":
                await key(cdp,digit)
                await settled(cdp)
            assert (await read(cdp))["result"]=="送达10封"
        for w,h in SIZES:
            await size(cdp,w,h)
            rows.append(await layout(cdp,phase))
    replay.save(OUT/"layout.json",dict(sha=replay.sha(GAME),rows=rows))
    print("views",len(rows),"flagged",sum(bool(row["issues"]) for row in rows),flush=True)

async def keyboard(cdp):
    await size(cdp,1440,900)
    results={}
    for i,(r,s) in enumerate(paths()):
        results[r]=await route(cdp,r,s,first=i==0)
        print(r,results[r],flush=True)
    assert len(results)==19 and max(results.values())==results["21211"]==10
    replay.save(OUT/"routes.json",dict(sha=replay.sha(GAME),results=results))

async def interact(cdp):
    await size(cdp,390,844)
    await cdp.send("Emulation.setTouchEmulationEnabled",dict(enabled=True,maxTouchPoints=2))
    await action(cdp,"start","touch")
    await action(cdp,"2","touch")
    # Raw duplicate inputs must NOT wait for the animation to finish.
    x,y=await cdp.evaluate("(()=>{const r=document.querySelector('#k2').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]})()")
    await cdp.send("Input.dispatchTouchEvent",{"type":"touchStart","touchPoints":[{"x":x,"y":y},{"x":390-x,"y":y}]})
    await cdp.send("Input.dispatchTouchEvent",{"type":"touchEnd","touchPoints":[]})
    await key(cdp,"2")
    await key(cdp,"1")
    await size(cdp,844,390)
    await settled(cdp)
    res=await read(cdp)
    assert res["stop"]=="第2/5站" and res["total"]=="0" and res["fuel"]=="2/2",res
    await action(cdp,"mute","touch")
    assert await cdp.evaluate("document.querySelector('#mute').getAttribute('aria-pressed')==='true'")
    await action(cdp,"1","touch")
    await cdp.evaluate("window.dispatchEvent(new Event('blur'))")
    paused=await read(cdp)
    await asyncio.sleep(1.24)
    assert await read(cdp)==paused
    await cdp.evaluate("window.dispatchEvent(new Event('focus'))")
    await settled(cdp)
    assert (await read(cdp))["total"]=="5"
    await size(cdp,390,844)
    for digit in "211":
        await action(cdp,digit,"touch")
        await settled(cdp)
    assert (await read(cdp))["result"]=="送达10封"
    results=[]
    for width,height,pattern,kind in [(390,844,"21211","touch"),(320,568,"12121","touch"),
                                        (844,390,"22222","touch"),(1024,768,"21212","click")]:
        await size(cdp,width,height)
        total=await route(cdp,pattern,dict(paths())[pattern],kind,capture=width==390)
        results.append([width,height,kind,pattern,total])
    await cdp.send("Emulation.setEmulatedMedia",dict(features=[dict(name="prefers-reduced-motion",value="reduce")]))
    await size(cdp,390,844)
    assert await route(cdp,"21211",10,"touch")==10
    replay.save(OUT/"input.json",dict(sha=replay.sha(GAME),results=results,duplicates=res,blur_resume=True,reduced_motion=True))
    print("interaction OK",results,flush=True)

async def main():
    async with probe_page(str(replay.DEFAULT_BROWSER),GAME.as_uri(),local_only=True) as cdp:
        await ready(cdp)
        assert await cdp.evaluate("window.__ruojingReady")
        await {"layout":matrix,"keyboard":keyboard,"input":interact}[sys.argv[1]](cdp)
        assert not cdp.errors and not cdp.blocked,(cdp.errors,cdp.blocked)
if __name__=="__main__":
    asyncio.run(main())
