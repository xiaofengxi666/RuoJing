"""Exercise the comparison and local blind selection in Edge."""
import asyncio
import base64
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parent))
from validate_new import CHECK, ROOM, replay, ready, screen, probe_page


async def main():
    checks=[]
    async with probe_page(str(replay.DEFAULT_BROWSER),(ROOM/"index.html").as_uri(),local_only=True) as page:
        await ready(page)
        js=page.evaluate
        async def click(selector):
            await js(f"document.querySelector('{selector}').click();true")
        async def loaded(width):
            for _ in range(70):
                if await js("Array.from(document.images,i=>i.complete&&i.naturalWidth?i.naturalWidth:0)") == [width]*3:
                    break
                await asyncio.sleep(.05)
            else:
                raise AssertionError((width, page.errors[:2]))
            assert await js("document.documentElement.scrollWidth<=innerWidth")
        for viewport in (1440,390,320):
            await screen(page,viewport)
            for n,w in enumerate((1440,390,320),1):
                await click(f"#size button:nth-child({n})")
                for phase in range(4):
                    await click(f"#phase button:nth-child({phase+1})")
                    await loaded(w)
                    assert await js("Array.from(document.querySelectorAll('.play'),a=>a.getAttribute('href'))")==[
                        "prior.html","codex.html","generated.html"]
                    assert await js("Array.from(document.querySelectorAll('.photo img'),e=>e.getAttribute('src'))")==[
                        f"{arm}-{w}-{phase}.png" for arm in ("prior","codex","generated")]
                    assert await js("document.getElementById('mask').disabled")== (phase==3)
                    if phase<3:
                        await click("#mask")
                        assert await js("getComputedStyle(document.querySelector('.photo'),'::after').content.includes('遮盖')")
                        await click("#mask")
                    if w==390 and phase==1:
                        shot=await page.send("Page.captureScreenshot",{"format":"png"})
                        (CHECK/f"view-{viewport}.png").write_bytes(base64.b64decode(shot["data"]))
                    checks.append([viewport,w,phase])
            await click("#blind")
            assert await js("!document.querySelector('.play') && document.getElementById('notes').hidden")
            assert await js("Array.from(document.querySelectorAll('h3'),x=>x.innerText)")==["作品 A","作品 B","作品 C"]
            await click("#phase button:first-child")
            await click("figure:nth-child(2) button")
            assert await js("document.querySelector('figure.selected h3').innerText.startsWith('B · ')")
            await click("#blind")
            await click("#vote button")
            assert await js("document.querySelector('#vote').innerText.includes('难分高下')")
            await click("#blind")
            await click("#blind")
        assert not page.errors and not page.blocked,(page.errors[:2],page.blocked[:2])
    async with probe_page(str(replay.DEFAULT_BROWSER),(ROOM/"index.html").as_uri()+"#blind",local_only=True) as page:
        await ready(page)
        assert await page.evaluate("document.getElementById('notes').hidden && !document.querySelector('.play')")
        assert await page.evaluate("Array.from(document.querySelectorAll('h3'),e=>e.innerText)")==["作品 A","作品 B","作品 C"]
        assert not page.errors and not page.blocked
    replay.save(CHECK/"compare.json",dict(views=checks,sha=replay.sha(ROOM/"index.html")))
    print("verified",len(checks),"views, selection, tie, cancel, mask and replay links")


if __name__=="__main__":
    asyncio.run(main())
