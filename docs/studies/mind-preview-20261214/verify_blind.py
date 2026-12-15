"""Exercise a blind package in a temporary Edge profile without saving any simulated ballots."""
import argparse
import asyncio
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "mind-delivery-20261214")]
from blind import CONTROLS, read, summarize
from replay import DEFAULT_BROWSER
from ruojing.playtesting import PlayStep, perform, probe_page


async def check(folder, browser, touch, controls=CONTROLS):
    key = read(folder / "key.json")
    room = folder / "public"
    assert not (room / "key.json").exists()
    async with probe_page(str(browser), (room / "index.html").resolve().as_uri(), local_only=True) as cdp:
        js = cdp.evaluate

        async def wait(expression):
            try:
                async with asyncio.timeout(12):
                    while not await js(expression):
                        await asyncio.sleep(.1)
            except TimeoutError:
                raise TimeoutError(expression) from None

        async def click(selector):
            await js("document.querySelector(" + json.dumps(selector) + ").click()")
            await asyncio.sleep(.12)

        async def press(code):
            await perform(cdp, PlayStep(action="key", key=code, label="操作", duration_ms=70))

        async def touch_points(name):
            # The sandboxed iframe is cross-origin. Locate controls on a
            # separate copy of the same game at the same intrinsic viewport.
            url = await js("document.querySelector('iframe').src")
            points = []
            async with probe_page(str(browser), url, local_only=True) as game:
                await game.send("Emulation.setDeviceMetricsOverride", dict(
                    width=390, height=844, deviceScaleFactor=1, mobile=False))
                await game.send("Page.reload")
                await asyncio.sleep(.9)
                for control in ("start", "hit" if controls[name] == "H" else "k1"):
                    coords = await game.evaluate("""(() => {
                      const r = document.getElementById('%s').getBoundingClientRect();
                      return [r.left+r.width/2, r.top+r.height/2, r.width, r.height];
                    })()""" % control)
                    assert coords[2] > 0 and coords[3] > 0, (name, control, coords)
                    points.append(coords[:2])
                    if control == "start":
                        await perform(game, PlayStep(action="click", selector="#start", label="开始", duration_ms=70))
                        await asyncio.sleep(.4)
            return points

        async def tap(coords):
            x, y, width, height = await js("""(() => {
              const r = document.querySelector('iframe').getBoundingClientRect();
              return [r.left, r.top, r.width, r.height];
            })()""")
            point = dict(x=x + width * coords[0] / 390, y=y + height * coords[1] / 844)
            await cdp.send("Input.dispatchTouchEvent", dict(type="touchStart", touchPoints=[point]))
            await asyncio.sleep(.07)
            await cdp.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))
            await asyncio.sleep(.2)

        await wait("document.readyState==='complete' && document.querySelectorAll('.card').length===2")
        assert await js("document.querySelector('#reveal').hidden && !JSON.stringify(studies).includes('reveal')")
        for width, height in ((320, 568), (390, 844), (1440, 960)):
            await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                                                                       deviceScaleFactor=1, mobile=False))
            await click(f'[data-size="{width}"]')
            await wait(f"[...document.querySelectorAll('.shot img')].every(i=>i.naturalWidth==={width})")
            assert await js("document.documentElement.scrollWidth<=innerWidth")
        if touch:
            await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=True))
            await click('[data-size="390"]')
        locked = "document.querySelector('#feel button').disabled"
        names = await js("studies.map(g=>g.key)")
        assert sorted(names) == sorted(controls)
        for index, name in enumerate(names):
            await wait("[...document.querySelectorAll('.shot img')].every(i=>i.naturalWidth)")
            assert await js(locked)
            await click("#art [data-pick=A]")
            for side in (0, 1):
                row = "JSON.parse(localStorage.getItem(studyId+'-v2')).ballots." + name
                await click(f".card:nth-child({side+1}) .play")
                await wait(f"document.activeElement.tagName==='IFRAME' && {row}.opened[{side}]")
                await asyncio.sleep(.75)
                assert await js(locked)
                if touch:
                    start, action = await touch_points(name)
                    await tap(start)
                else:
                    await press("Enter")
                await asyncio.sleep(.4)
                assert await js(locked)
                if name == "keys1" and not touch:
                    await press("Digit1")
                    assert await js(locked)
                if touch:
                    await tap(action)
                else:
                    await press("Space" if controls[name] == "H" else "Digit1")
                await wait(f"{row}.played[{side}]")
                assert await js(locked) == (side == 0), (name, side)
                await click("#viewer .dismiss")
                await wait("!document.querySelector('iframe')")
            await click("#feel [data-pick=tie]")
            if index + 1 < len(controls):
                await click("#next")
        # Reload before exporting so persistence, random assignment and duplicate
        # handling are exercised. Extract the Blob without launching a download.
        await cdp.send("Page.reload")
        total = len(controls) * 2
        await wait(f"document.querySelector('#progress')?.textContent.includes('{total} / {total}')")
        await js("""(() => {
          const make = URL.createObjectURL.bind(URL);
          URL.createObjectURL = blob => {blob.text().then(s=>window.copy=s); return make(blob)};
          HTMLAnchorElement.prototype.click = () => {};
          return true;
        })()""")
        await click("#export")
        await wait("typeof window.copy==='string'")
        data = json.loads(await js("window.copy"))
        info = summarize(key, [data, data])
        assert info["profiles"] == info["duplicate_exports"] == 1
        assert info["ballots"]["feel"]["tie"] == len(controls)
        for name, row in data["ballots"].items():
            assert row["played"] == [True, True]
            assert info["by_game"][name]["art"][key["pairs"][name][row["order"][0]]] == 1
        assert not cdp.errors and not cdp.blocked, (str(cdp.errors)[:170], len(cdp.blocked))
        print(folder.name, "verified", len(data["ballots"]), "pairs, simulated only", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packages", type=Path, nargs="+")
    parser.add_argument("--browser", type=Path, default=DEFAULT_BROWSER)
    parser.add_argument("--touch", action="store_true")
    options = parser.parse_args()
    for folder in options.packages:
        asyncio.run(check(folder, options.browser, options.touch))
