"""Check the local-file gallery in a disposable Edge profile. No votes are sent or reused."""
import argparse
import asyncio
import base64
import io
import json
from pathlib import Path
import sys

from PIL import Image, ImageChops, ImageStat

sys.path.insert(0, str(Path(__file__).resolve().parent))
from replay import DATA, DEFAULT_BROWSER, read, save, sha
from ruojing.playtesting import PlayStep, perform, probe_page


async def check(args):
    room, out, browser, quick = args.room, args.out, args.browser, args.quick
    manifest = read(room / "receipts.json")
    programs = manifest["games"]
    study = manifest.get("study", "paired-games-20261214")
    page = "index.html"
    works = json.loads((room / "games.js").read_text("utf8").split("window.studies = ", 1)[1].rstrip(";\r\n"))
    expected = ({"若境 · 无开工美术建议", "若境 · 有开工美术建议"} if study == "mind-guidance-20261214"
                else {"若境", "Codex 源码版"})
    if study == "mind-preview-20261214":
        expected = {"首玩后 · 自主判断", "首玩后 · 有美术建议"}
        if args.against:
            page = f"codex-{args.against}.html"
            study += "-codex-" + args.against
            for work in works:
                work.pop("draft")
                work["works"] = [work["reference"], next(t for t in work["works"] if t["arm"] == args.against)]
            expected = {"Codex 源码版", "首玩后 · 自主判断" if args.against == "self" else "首玩后 · 有美术建议"}
    assert len(programs) == sum(2 + int("reference" in w) for w in works)
    for work in works:
        assert {item["reveal"]["source"] for item in work["works"]} == expected
        for item in work["works"]:
            assert sha(room / item["file"]).startswith(item["id"])
    out.mkdir(exist_ok=False, parents=True)
    results = []
    async with probe_page(str(browser), (room / page).resolve().as_uri(), local_only=True) as cdp:
        js = cdp.evaluate

        async def shot(name):
            image = (await cdp.send("Page.captureScreenshot", {"format":"png"}))["data"]
            data = base64.b64decode(image)
            if name:
                (out / (name+".png")).write_bytes(data)
            return Image.open(io.BytesIO(data)).convert("RGB")

        async def wait(expr, limit=14):
            end = asyncio.get_running_loop().time() + limit
            while asyncio.get_running_loop().time() < end:
                if await js(expr):
                    return
                await asyncio.sleep(.15)
            raise TimeoutError(expr[:125])

        async def ready():
            await wait("document.readyState === 'complete' && document.querySelectorAll('#pair .shot img').length === 2 && "
                       "[...document.querySelectorAll('#pair .shot img')].every(i=>i.complete && i.naturalWidth)")
            assert await js("document.documentElement.scrollWidth<=innerWidth")
            assert await js("document.getElementById('results').hidden && !document.querySelector('#stats').children.length")

        async def click(selector):
            expr = "document.querySelector(" + json.dumps(selector) + ")"
            await js(expr+".scrollIntoView({block:'nearest',behavior:'instant'})")
            await asyncio.sleep(.12)
            await perform(cdp, PlayStep(action="click", label="点击", selector=selector, duration_ms=45))
            await asyncio.sleep(.09)

        async def resize(width, height):
            await cdp.send("Emulation.setDeviceMetricsOverride", dict(
                width=width, height=height, deviceScaleFactor=1, mobile=False))
            await asyncio.sleep(.2)

        async def play(side):
            await click(".card:nth-child(" + str(side+1) + ") .play")
            await wait("document.querySelector('#viewer').open && document.activeElement.tagName==='IFRAME'")
            assert await js("document.querySelector('iframe').getAttribute('sandbox')==='allow-scripts'")
            await asyncio.sleep(1.25)
            baseline = await shot("opening" if not results and not side else "")
            title = await js("document.querySelector('#viewtitle').textContent")
            dims = await js("(()=>{const r=document.querySelector('iframe').getBoundingClientRect();"
                            "return [r.x,r.y,r.width,r.height]})()")
            x,y,w,h = dims
            rect = (int(x+1), int(y+1), int(x+w-1), int(y+h-1))
            spread = max(ImageStat.Stat(baseline.crop(rect)).stddev)
            for key in ("Enter", "Digit1"):
                await perform(cdp, PlayStep(action="key", key=key, label="开始", duration_ms=70))
                await asyncio.sleep(.26)
            latest = await shot("started" if not results and not side else "")
            delta = max(ImageStat.Stat(ImageChops.difference(baseline.crop(rect), latest.crop(rect))).mean)
            results.append(dict(title=title, contrast=round(spread,3), change=round(delta,3)))
            if spread < 8 or delta < .05:
                await shot("check-" + str(len(results)))
            assert spread >= 8 and delta >= .05, results[-1]
            if len(results) == 1:
                await click("#reset")
                await wait("document.activeElement.tagName === 'IFRAME'")
                await click("#switcher")
                await wait("document.activeElement.tagName === 'IFRAME'")
                assert (await js("document.querySelector('#viewtitle').textContent")).startswith("B")
                await click("#switcher")
                await wait("document.activeElement.tagName === 'IFRAME'")
            await click("#viewer .dismiss")
            await wait("!document.querySelector('iframe')")

        try:
            await ready()
            if manifest.get("views"):
                assert await js("document.querySelectorAll('.compare-tabs a').length === 3")
                assert await js("document.querySelector('.compare-tabs [aria-current]').pathname.endsWith(location.pathname)")
            assert await js("new Set([...document.querySelectorAll('[id]')].map(e=>e.id)).size===document.querySelectorAll('[id]').length")
            await js("(()=>{window.roomLog=[];for(const event of ['mousedown','mouseup','click','load'])"
                     "document.addEventListener(event,e=>window.roomLog.push([event,e.target.tagName,e.target.id,"
                     "e.target.closest?.('button')?.id]),true);return true})()")
            await resize(1440, 980)
            await click('[data-size="1440"]')
            await ready()
            await shot("desktop")
            for width in (390, 320, 1440):
                await click(f'[data-size="{width}"]')
                await ready()
                assert await js(f"[...document.querySelectorAll('.shot img')].every(i => i.naturalWidth==={width})")
                if width != 1440:
                    await shot("mobile-cards-" + str(width))
            await resize(390, 844)
            await click('[data-size="390"]')
            await ready()
            await js("window.scrollTo(0,0)")
            await shot("phone")
            await resize(320, 568)
            await click('[data-size="320"]')
            await ready()
            await js("window.scrollTo(0,0)")
            await shot("short")
            await click("#catalog")
            assert await js("document.querySelector('#picker').scrollWidth<=document.querySelector('#picker').clientWidth")
            await shot("picker")
            await click("#picker .dismiss")
            await resize(1440, 980)
            await click('[data-size="1440"]')
            await ready()
            await click(".card:first-child .zoom")
            await wait("document.querySelector('#stage img')?.naturalWidth===1440")
            await click("#switcher")
            await wait("document.querySelector('#stage img')?.naturalWidth===1440")
            await click("#viewer .dismiss")
            if args.case:
                target = next(i for i, work in enumerate(works) if work["key"] == args.case)
                for _ in range(target):
                    await click("#next")
                await ready()
            for i, work in enumerate(works):
                if i and quick and not args.case:
                    break
                if args.case and work["key"] != args.case:
                    continue
                assert await js("document.querySelector('#title').textContent") == work["title"]
                for label in expected:
                    assert label not in await js("document.querySelector('#pair').innerText")
                assert not await js("document.querySelector('#tally').textContent")
                assert await js("document.querySelector('#feel button').disabled")
                if work.get("draft"):
                    await click("#rounds button")
                    await wait("document.querySelectorAll('.draft img').length===3 && "
                               "[...document.querySelectorAll('.draft img')].every(i=>i.naturalWidth===320 && i.naturalHeight===568)")
                    if not i:
                        await shot("shared")
                    await click(".draft button")
                    await wait("!document.querySelector('.draft')")
                for j in range(len(work["labels"])):
                    await click("#stages button:nth-child("+str(j+1)+")")
                    await ready()
                await click("#art [data-pick=A]")
                await play(0)
                await play(1)
                await click("#feel [data-pick=tie]")
                assert await js("document.querySelectorAll('.choices button[aria-pressed=true]').length===2")
                if i == 0:
                    await click("#reveal")
                    await click("#confirm .dismiss")
                    await ready()
                    await click("#reveal")
                    await click("#yes")
                    await wait("!document.querySelector('#results').hidden")
                    stats = await js("document.querySelector('#stats').innerText")
                    assert all(label in stats for label in expected)
                    await click("#personal summary")
                    tally = await js("document.querySelector('#tally').innerText")
                    assert "平手 1" in tally and "更喜欢的画面（1 票）" in tally
                    chosen = await js("document.querySelector('#stats h3').textContent.slice(4)")
                    assert chosen + " 1" in tally
                    assert await js("[...document.querySelectorAll('.choices button')].every(b=>b.disabled)")
                    await shot("revealed")
                print(work["key"], "checked", flush=True)
                if i+1 < len(works) and not args.case:
                    await click("#next")
                    await ready()
            # Read the exact Blob that would be downloaded, without writing to the user's Downloads folder.
            await js("(()=>{const make=URL.createObjectURL.bind(URL);URL.createObjectURL=b=>{"
                     "b.text().then(t=>window.exported=t);return make(b)};HTMLAnchorElement.prototype.click=function(){};return true})()")
            await click("#export")
            await wait("typeof window.exported==='string'")
            data = json.loads(await js("window.exported"))
            assert data["study"] == study
            assert len(data["ballots"]) == len(works)
            for item in [w for i,w in enumerate(works) if w["key"] == args.case or not args.case and (not quick or not i)]:
                row = data["ballots"][item["key"]]
                assert row["art"] == "A" and row["feel"] == "tie" and row["opened"] == [True,True]
                assert sorted(row["order"]) == sorted(t["id"] for t in item["works"])
            await cdp.send("Page.reload")
            await asyncio.sleep(.7)
            await wait("document.querySelector('#progress')?.textContent.includes('已投')")
            assert await js("document.querySelector('#progress').textContent") == f"已投 {len(results)} / {len(works)*2} 票"
            assert not cdp.errors and not cdp.blocked, (str(cdp.errors)[:140], len(cdp.blocked))
            save(out/"verified.json", dict(instances=results, simulated=True, pairs=len(works), remote_requests=0,
                                            manifest=sha(room/"receipts.json"), quick=quick, case=args.case))
        except Exception:
            print("browser", str(cdp.errors)[:260], "blocked", len(cdp.blocked), flush=True)
            print("recent", await js("[document.activeElement.tagName, document.activeElement.id, window.roomLog?.slice(-10)]"))
            await shot("failure")
            raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--room", type=Path, default=DATA/"release")
    parser.add_argument("--browser", type=Path, default=DEFAULT_BROWSER)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--case")
    parser.add_argument("--against", choices=("self", "notes"))
    opts = parser.parse_args()
    asyncio.run(check(opts))
