"""Browser input checks for the local example. No use of the game's state API."""
import asyncio
import base64
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import prepare, OUT, ROOM, replay
from smoke import paths, ready
from ruojing.playtesting import PlayStep, perform, probe_page


async def press(cdp, code):
    key = code if code=="Enter" else "Digit"+code
    assert not await perform(cdp, PlayStep(action="key", key=key, label=key, duration_ms=55))


async def viewport(cdp, w, h):
    await cdp.send("Emulation.setDeviceMetricsOverride",
                   dict(width=w,height=h,deviceScaleFactor=1,mobile=False))
    await asyncio.sleep(.16)


async def snap(cdp, name):
    content=await cdp.send("Page.captureScreenshot",{"format":"png"})
    (OUT/name).write_bytes(base64.b64decode(content["data"]))


async def text(cdp,selector):
    return re.sub(r"\s+","",await cdp.evaluate("document.querySelector('"+selector+"').innerText"))


async def ui(cdp):
    return await cdp.evaluate("""(()=>{
      const keys=['hud','mute','feedback','here','onward','k1','k2','record','replay'];
      const rects=[], issues=[];
      for(const name of keys){
        const node=document.getElementById(name);
        if(!node.getClientRects().length||!node.getBoundingClientRect().height)continue;
        const r=node.getBoundingClientRect();
        if(r.left<0||r.right>innerWidth+.1||r.top<0||r.bottom>innerHeight+.1)issues.push('clip '+name);
        if(node.tagName==='BUTTON'&&Math.min(r.width,r.height)<44)issues.push('small '+name);
        for(const [key,m] of rects)if(r.left<m.right&&r.right>m.left&&r.top<m.bottom&&r.bottom>m.top)
           issues.push('overlap '+key+' '+name);
        rects.push([name,r]);
      }
      return issues;
    })()""")


async def validate(layout_only):
    file = ROOM/"scene.html"
    result=dict(sha=replay.sha(file), viewports=[], scores={})
    async with probe_page(str(replay.DEFAULT_BROWSER),file.as_uri(),local_only=True) as cdp:
        await ready(cdp)
        await viewport(cdp,390,844)
        await press(cdp,"Enter")
        await asyncio.sleep(.4)
        await press(cdp,"2")
        await asyncio.sleep(.7)
        sizes=[(320,568),(390,844),(414,896),(720,960),(768,1024),(1024,768),(1366,768),
               (1440,900),(1920,1080),(568,320),(667,375),(844,390),(915,412),(960,540),(1280,720)]
        for w,h in sizes:
            await viewport(cdp,w,h)
            faults=await ui(cdp)
            result["viewports"].append(dict(width=w,height=h,issues=faults))
            if faults or w in (320,390,844,720,1440):
                await snap(cdp,f"layout-{w}.png")
            if faults:
                print("layout",w,h,faults,flush=True)
        await viewport(cdp,1440,900)
        for digit in "1211":
            await press(cdp,digit)
        await asyncio.sleep(.3)
        assert "送达10封" in await text(cdp,"#end h2")
        for w,h in sizes:
            await viewport(cdp,w,h)
            faults=await ui(cdp)
            result["viewports"][sizes.index((w,h))]["end_issues"]=faults
            if faults or w==844:
                print("end",w,h,faults,flush=True)
                await snap(cdp,f"result-{w}.png")
        if not layout_only:
            await viewport(cdp,390,844)
            mail=[1,5,2,4,1]
            for route, score in paths():
                await press(cdp,"Enter")
                history=""
                fuel=1
                for i, digit in enumerate(route):
                    assert await text(cdp,"#here")==("末站" if i==4 else "本站")+str(mail[i])+"封"
                    assert await cdp.evaluate("document.querySelector('#onward').hidden") == (i==4)
                    if i<4:
                        assert await text(cdp,"#onward")=="下站"+str(mail[i+1])+"封"
                    assert await text(cdp,"#send")=="投递"+str(mail[i])+"封"
                    assert await cdp.evaluate("document.getElementById('k1').disabled") == (fuel==0)
                    assert await cdp.evaluate("document.querySelectorAll('#hud em.on').length") == fuel
                    if not fuel:
                        await press(cdp,"1")
                        assert "燃料不足" in await text(cdp,"#feedback")
                        assert await text(cdp,"#num")==str(i+1)
                    if digit=="1":
                        assert fuel
                        fuel-=1
                    else:
                        fuel=min(2,fuel+1)
                    history+=f"第{i+1}站"+("+"+str(mail[i]) if digit=="1" else "跳过")
                    await press(cdp,digit)
                assert await text(cdp,"#end h2")==f"送达{score}封"
                assert await text(cdp,"#record")==history
                result["scores"][route]=score
            assert len(result["scores"])==19
        assert not cdp.errors,cdp.errors[:3]
    assert not any(r["issues"] or r["end_issues"] for r in result["viewports"])
    if not layout_only:
        result["revision"]=replay.source_revision(prepare())
        replay.save(OUT/"demo-checks.json",result)
    print("verified",len(sizes),"viewports,",len(result["scores"]),"paths")


if __name__=="__main__":
    asyncio.run(validate("--layout" in sys.argv))
