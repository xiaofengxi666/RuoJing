"""Exercise all offline report states and the four portable HTML files in headless Edge."""
import argparse
import asyncio
import base64
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from driver import CASES, PRIOR, WORK, read, sha, validate

sys.path.insert(0, str(WORK / "after/core"))
from ruojing.playtesting import probe_page
from ruojing.web_quality_benchmark import source_hash

SUITE = read(PRIOR / "routes.json")
PLAN = validate()
PORTS = [case + ".html" if case != "stamp" else "stamp-before-rollback.html" for case in CASES]


async def ready(cdp, condition):
    for _ in range(100):
        if await cdp.evaluate(condition):
            return
        await asyncio.sleep(.05)
    raise AssertionError((condition, cdp.errors[:2]))


async def set_size(cdp, w, h, touch):
    await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=w, height=h, deviceScaleFactor=1, mobile=touch))
    await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=touch))


async def gallery():
    count = 0
    async with probe_page(PLAN["browser"], (HERE / "index.html").as_uri()) as cdp:
        await ready(cdp, "document.querySelectorAll('#tabs button').length===4")
        for width, height in ((1380, 960), (910, 768), (390, 844), (320, 640)):
            await set_size(cdp, width, height, width < 500)
            for tab, name in enumerate(PORTS):
                await cdp.evaluate(f"document.querySelectorAll('#tabs button')[{tab}].click()")
                assert await cdp.evaluate("document.getElementById('play').getAttribute('href')") == name
                for variant in (range(2) if tab in (1, 3) else (None,)):
                    if variant is not None:
                        await cdp.evaluate(f"document.querySelectorAll('#extra button')[{variant}].click()")
                    for device in (1, 0):
                        for stage in (0, 2, 1):
                            await cdp.evaluate(f"""document.querySelectorAll('#device button')[{device}].click();
                              document.querySelectorAll('#stage button')[{stage}].click();""")
                            await ready(cdp, "document.images.length===2 && [...document.images].every(i=>i.complete && i.naturalWidth)")
                            assert await cdp.evaluate("document.documentElement.scrollWidth <= innerWidth+1"), (width, tab, device)
                            assert await cdp.evaluate("[...document.images].every(i=>i.parentElement.href===i.src)")
                            assert await cdp.evaluate("document.querySelectorAll('[aria-pressed=true]').length") == 3 + (variant is not None)
                            count += 1
                            if width in (1380, 390) and tab == 3 and variant == 1 and device == 0 and stage == 1:
                                shot = await cdp.send("Page.captureScreenshot", dict(format="png", captureBeyondViewport=True))
                                (WORK / f"view-{width}.png").write_bytes(base64.b64decode(shot["data"]))
        assert not cdp.errors and count == 144
    print("Comparison states", count)


async def send(cdp, name, mobile, disabled):
    if mobile:
        pos = await cdp.evaluate(f"""(()=>{{const btn=document.getElementById('{name}');
          if(!btn) return null; const r=btn.getBoundingClientRect();
          return [r.x+r.width/2,r.y+r.height/2,r.width,r.height]}})()""")
        assert pos, name
        x, y, width, height = pos
        if not width or not height:
            assert disabled
            return
        assert 0 < x < 390 and 0 < y < 844, (name, pos)
        await cdp.send("Input.dispatchTouchEvent", dict(type="touchStart", touchPoints=[dict(x=x, y=y)]))
        await cdp.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))
    else:
        code = SUITE["keymap"][name]
        key = {"Space": " ", "Enter": "Enter"}.get(code, code[-1].lower())
        vk = 13 if code == "Enter" else ord(key.upper())
        for kind in ("keyDown", "keyUp"):
            await cdp.send("Input.dispatchKeyEvent", dict(type=kind, key=key, code=code, windowsVirtualKeyCode=vk))


async def play(case, mobile):
    html = HERE / PORTS[CASES.index(case)]
    async with probe_page(PLAN["browser"], html.as_uri()) as cdp:
        width, height = (390, 844) if mobile else (1440, 900)
        await set_size(cdp, width, height, mobile)
        checks = 0
        routes = SUITE["routes"][case]
        for i, (route, moves) in enumerate(routes.items()):
            if i:
                await cdp.send("Page.reload", dict(ignoreCache=True))
                await asyncio.sleep(.35)
            await ready(cdp, "typeof window.__ruojingInspect==='function' && window.__ruojingInspect().phase==='ready'")
            origin = time.monotonic()
            for step, move in enumerate(moves):
                if "at_ms" in move:
                    await asyncio.sleep(max(0, origin + move["at_ms"]/1000 - time.monotonic()))
                if move["key"] != "inspect":
                    await send(cdp, move["key"], mobile, move.get("may_be_disabled", False))
                # Keep the separately reported wind animation waits in the portable check.
                await asyncio.sleep(1.1 if case == "wind" else .16)
                state = await cdp.evaluate("window.__ruojingInspect()")
                for field, expected in move["state"].items():
                    value = state.get(field)
                    assert type(value) == type(expected) and value == expected, (
                        case, mobile, route, step, field, value, expected)
                    checks += 1
            assert not cdp.errors, (case, mobile, cdp.errors[:2])
        print(case, "mobile" if mobile else "desktop", len(routes), "routes", checks, "checks")


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=(*CASES, "gallery", "all"), default="all", nargs="?")
    arg = parser.parse_args()
    assert source_hash(WORK / "after") == PLAN["sources"]["after"]
    assert sha(PRIOR / "routes.json") == PLAN["files"]["routes.json"]
    if arg.case in ("gallery", "all"):
        await gallery()
    for case in CASES:
        if arg.case in (case, "all"):
            for device in (False, True):
                await play(case, device)


if __name__ == "__main__":
    asyncio.run(main())
