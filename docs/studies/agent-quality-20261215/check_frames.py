"""Verify every caption, crop and zoom on the offline comparison page in Edge."""
import asyncio
import base64
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from probe import DEFAULT_BROWSER, probe_page


async def check(width, height, out):
    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=width, height=height, deviceScaleFactor=1, mobile=width < 600))
    url = (HERE / "frames.html").as_uri() + "#snow1-1122"
    async with probe_page(str(DEFAULT_BROWSER), url, local_only=True, prepare=prepare) as page:
        async def ready(key):
            for _ in range(100):
                if await page.evaluate("""(() => {
                    const key=""" + json.dumps(key) + """
                    return document.readyState==='complete' && location.hash==='#'+key &&
                      $('source').href.endsWith('/'+key+'.webp') &&
                      [...document.querySelectorAll('#images img')].every(i=>i.naturalWidth>0)
                })()"""):
                    return
                await asyncio.sleep(.05)
            raise AssertionError((width, key, page.errors, page.blocked))

        async def shot(key):
            data = await page.send("Page.captureScreenshot", {"format": "png"})
            (out / f"{key}-{width}.png").write_bytes(base64.b64decode(data["data"]))

        await ready("snow1-1122")
        assert await page.evaluate("group===2 && index===1 && $('point').textContent.includes('undefined')")
        await shot("deep-link")
        groups = await page.evaluate("groups.map(g=>g.items.map(r=>r[0]))")
        assert list(map(len, groups)) == [4, 5, 3]
        zooms = 0
        for g, items in enumerate(groups):
            await page.evaluate(f"$('games').querySelectorAll('button')[{g}].click();true")
            await ready(items[0])
            for i, key in enumerate(items):
                await page.evaluate(f"$('scenes').children[{i}].click();true")
                await ready(key)
                for m in range(3 if g and width <= 760 else 1):
                    if g and width <= 760:
                        await page.evaluate(f"$('compose').children[{m}].click();true")
                    checks = await page.evaluate("""(() => {
                        const trio=group>0, phone=innerWidth<=760
                        const visible=$('compose').getBoundingClientRect().height>0
                        const cols=trio?(phone?modes[mode]:[0,1,2]):[0,1]
                        if (visible!==(trio && phone) || $('images').children.length!==cols.length ||
                            $('scenes').querySelector('[aria-pressed=true]').textContent!==groups[group].items[index][1] ||
                            $('games').querySelector('[aria-pressed=true]').textContent!==groups[group].name ||
                            !$('record').href.endsWith(trio?'contrast.json':'first-choices.json') ||
                            document.documentElement.scrollWidth>innerWidth) return 'controls'
                        function cropOK(panel,col) {
                          const img=panel.firstElementChild, b=panel.getBoundingClientRect(), r=img.getBoundingClientRect()
                          const sx=(b.left-r.left)*img.naturalWidth/r.width
                          const sy=(b.top-r.top)*img.naturalHeight/r.height
                          return img.naturalWidth===(trio?1242:838) && img.naturalHeight===(trio?952:978)
                              && Math.abs(sx-((trio?18:20)+408*col))<.3 && Math.abs(sy-(trio?57:84))<.3
                              && Math.abs(b.height/r.height*img.naturalHeight-844)<.4 && b.width>=120
                        }
                        for (const [slot,col] of cols.entries()) {
                          const f=$('images').children[slot], b=f.querySelector('button')
                          const title=trio?['若境原作','Codex 原作','研究副本'][col]:['首局','重开'][col]
                          if(f.querySelector('b').textContent!==title || !cropOK(b,col)) return 'crop '+col
                          b.click()
                          if (!$('zoom').open || !$('zoomLabel').textContent.endsWith(title) ||
                              !cropOK($('large').firstElementChild,col) ||
                              $('zoom').scrollWidth>$('zoom').clientWidth ||
                              $('zoom').scrollHeight>$('zoom').clientHeight) return 'zoom '+col
                          $('close').click()
                          if ($('zoom').open) return 'close'
                        }
                        return [group,index,mode,cols.length]
                    })()""")
                    assert checks == [g, i, m, 3 if g and width > 760 else 2], (width, key, m, checks)
                    zooms += checks[-1]
                    if key in ("pond1", "cloud2-12121") and m == int(bool(g) and width <= 760):
                        await page.evaluate("document.querySelector('.board').scrollIntoView({block:'center'});true")
                        await shot(key)
                        if g:
                            await page.evaluate("$('images').lastElementChild.querySelector('button').click();true")
                            await shot("zoom")
                            await page.evaluate("$('close').click();true")
        await page.evaluate("location.hash='missing';true")
        for _ in range(50):
            if await page.evaluate("group===0 && index===0"):
                break
            await asyncio.sleep(.03)
        else:
            raise AssertionError("Unknown URL fragment did not return to the first scene")
        assert not page.errors and not page.blocked, (page.errors, page.blocked)
        print(width, sum(map(len, groups)), "scenes,", zooms, "zooms OK", flush=True)


async def main():
    out = Path(sys.argv[1])
    out.mkdir(parents=True, exist_ok=False)
    for size in ((1440, 900), (390, 844), (320, 568)):
        await check(*size, out)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    asyncio.run(main())
