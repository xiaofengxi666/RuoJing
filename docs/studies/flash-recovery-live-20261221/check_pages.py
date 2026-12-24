"""Open the exported local files in Edge. All input events go through CDP."""
import asyncio
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from trial import PRIOR, WORK, read, validate

PLAN = validate()
sys.path.insert(0, str(WORK / "after/core"))
from ruojing.playtesting import probe_page
from ruojing.web_quality_benchmark import source_hash


async def ready(cdp, test):
    for _ in range(100):
        if await cdp.evaluate(test):
            return
        await asyncio.sleep(.05)
    raise AssertionError((test, cdp.errors[:2]))


async def gallery():
    count = 0
    async with probe_page(PLAN["browser"], (HERE / "index.html").as_uri()) as cdp:
        await ready(cdp, "document.querySelectorAll('#tabs button').length===4")
        assert await cdp.evaluate("document.querySelector('#play').href.endsWith('/radio.html')")
        for w, h in [(1380, 960), (920, 760), (390, 844), (320, 640)]:
            await cdp.send("Emulation.setDeviceMetricsOverride",
                           dict(width=w, height=h, deviceScaleFactor=1, mobile=w < 500))
            for tab in (0, 1, 3, 2):
                for device in (1, 0):
                    for stage in (0, 2, 1):
                        for key, ix in (("tabs", tab), ("devices", device), ("stages", stage)):
                            await cdp.evaluate(f"document.querySelectorAll('#{key} button')[{ix}].click()")
                        await ready(cdp, "document.images.length===2 && [...document.images].every(im=>im.complete&&im.naturalWidth>0)")
                        assert await cdp.evaluate("document.documentElement.scrollWidth<=innerWidth+1 && document.querySelectorAll('[aria-pressed=true]').length===3")
                        assert await cdp.evaluate("document.querySelector('h2').innerText.length>0 && [...document.images].every(im=>im.parentElement.href===im.src && im.naturalWidth===" + ("1200" if device else "390") + ")")
                        count += 1
            await cdp.evaluate("scrollTo(0,0)")
        assert not cdp.errors
    print("Gallery views", count)


async def play(mobile, route, moves):
    async with probe_page(PLAN["browser"], (HERE / "radio.html").as_uri()) as cdp:
        w, h = (390, 844) if mobile else (1440, 900)
        await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=w, height=h, deviceScaleFactor=1, mobile=mobile))
        await cdp.send("Emulation.setTouchEmulationEnabled", {"enabled": mobile})
        await ready(cdp, "typeof window.__ruojingInspect==='function' && window.__ruojingInspect().phase==='ready'")
        for step in moves:
            name = step["key"]
            if mobile:
                x, y = await cdp.evaluate(f"""(()=>{{const r=document.getElementById('{name}').getBoundingClientRect();
                    return [r.x+r.width/2,r.y+r.height/2]}})()""")
                assert 0 < x < w and 0 < y < h
                await cdp.send("Input.dispatchTouchEvent", dict(type="touchStart", touchPoints=[dict(x=x, y=y)]))
                await cdp.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))
            else:
                key, code, vk = {"begin": ("Enter", "Enter", 13), "one": ("1", "Digit1", 49),
                                 "two": ("2", "Digit2", 50), "again": ("r", "KeyR", 82)}[name]
                for kind in ("keyDown", "keyUp"):
                    await cdp.send("Input.dispatchKeyEvent", dict(type=kind, key=key, code=code, windowsVirtualKeyCode=vk))
            await asyncio.sleep(.18)
            state = await cdp.evaluate("window.__ruojingInspect()")
            assert all(state[k] == v for k, v in step["state"].items()), (mobile, route, name, state)
        assert not cdp.errors
    print("Standalone", "touch" if mobile else "keyboard", route, "OK")


async def main():
    assert source_hash(WORK / "after") == PLAN["sources"]["after"]
    await gallery()
    for mobile in (False, True):
        for route, moves in read(PRIOR / "routes.json")["routes"]["radio"].items():
            await play(mobile, route, moves)


if __name__ == "__main__":
    asyncio.run(main())
