"""Check the local comparison against the two studies and every enumerated layout."""
import argparse
import asyncio
import base64
import json
import runpy
import sys
from itertools import product
from pathlib import Path

HERE = Path(__file__).resolve().parent
CORE = HERE.parents[2] / "core"
sys.path.insert(0, str(CORE))

from ruojing.playtesting import probe_page


async def check(browser, out, width, height):
    async def setup(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=width, height=height, deviceScaleFactor=1, mobile=width < 600))

    wind_plan = runpy.run_path(str(CORE / "benchmarks/decision-probe.py"))["wind_plan"]
    evidence = json.loads((HERE / "evidence.json").read_bytes())
    replay = json.loads((HERE / "decision-summary.json").read_bytes())
    captures = {row["id"]: row for row in evidence["pages"]}
    async with probe_page(browser, (HERE / "index.html").as_uri(), local_only=True, prepare=setup) as page:
        for _ in range(120):
            if await page.evaluate("document.readyState==='complete' && document.querySelectorAll('.bar i').length===54"):
                break
            await asyncio.sleep(.05)
        else:
            raise RuntimeError(page.errors)
        assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        bars = await page.evaluate("Array.from(document.querySelectorAll('.bar'), b=>Array.from(b.children,c=>c.classList.contains('win')))")
        for capacity, cells in zip((3, 2), bars, strict=True):
            plans = product(("12", "13", "23"), repeat=3)
            assert cells == [wind_plan(plan, capacity)[1][-1]["phase"] == "won" for plan in plans]
            assert sum(cells) == replay["wind"][str(capacity)]["winning"]
        for tab in range(4):
            await page.evaluate(f"document.querySelectorAll('button')[{tab}].click()")
            for _ in range(100):
                if await page.evaluate("Array.from(document.images).every(i=>i.complete && i.naturalWidth>0)"):
                    break
                await asyncio.sleep(.05)
            else:
                raise RuntimeError("Missing evidence image")
            shown = await page.evaluate("""Array.from(document.querySelectorAll('figure'), f=>({
                label:f.querySelector('output').textContent, photo:f.querySelector('img').getAttribute('src'),
                link:f.querySelector('a').getAttribute('href')}))""")
            assert len(shown) == 2
            for i, panel in enumerate(shown):
                assert panel["photo"] == panel["link"]
                _, number, _ = panel["photo"].split("-")
                row = captures["page-" + number]
                states = row["states"]
                ends = [s for prev, s in zip(states, states[1:])
                        if prev["phase"] == "playing" and s["phase"] in ("won", "lost")]
                state = states[-1] if tab == 3 else ends[1 if tab == 1 else 0]
                assert row["value"] == 3-i and row["device"] == "mobile"
                assert f'{state["shield"]} 点' in panel["label"]
                assert ("失败" in panel["label"]) == (state["phase"] == "lost")
                if tab != 3:
                    assert state["diverted"] == (13, 15, 14)[tab]
            assert await page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            if tab == 0:
                shot = await page.send("Page.captureScreenshot", {"format": "png"})
                (out / f"page-{width}.png").write_bytes(base64.b64decode(shot["data"]))
        assert not page.errors and not page.blocked
        print(f"{width}px, 54 outcomes and 8 images verified")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(exist_ok=False, parents=True)
    for width, height in ((1366, 960), (390, 844)):
        await check(args.browser, args.output, width, height)


if __name__ == "__main__":
    asyncio.run(main())
