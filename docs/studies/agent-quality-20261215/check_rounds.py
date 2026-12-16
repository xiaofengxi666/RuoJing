"""Exercise the real offline room in temporary browser profiles. All votes remain synthetic."""
import argparse
import asyncio
import base64
from copy import deepcopy
import json
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "mind-acceptance-20261215")]
from play_again import STAGES, digest, read, tally
from choices import DEFAULT_BROWSER, VIEWPORTS, enter, probe_page, wait_state
from ruojing.playtesting import PlayStep, perform

ROUTES = {"snow1": "22", "pond1": "2", "tram1": "11111", "cloud2": "12121"}


def verify_tally(key, data):
    votes = data["ballots"]
    info = tally(key, [data, data])
    assert info["profiles"] == info["duplicate_exports"] == 1
    assert info["ballots"]["feel"]["tie"] == len(ROUTES)
    for name, row in votes.items():
        source = key["pairs"][name][row["order"][0]]
        assert info["by_game"][name]["art"][source] == 1
        assert row["finished"] == [True, True]
        assert row["restarted"] == row["continued"] == [True, False]
        assert info["second_round_action"][name][source] == 1
        assert all(info["stages"][name][source][stage] == 1 for stage in STAGES)
    name = next(iter(votes))
    for case in ("premature", "conflict", "skipped_stage", "wrong_version", "invalid_play", "bad_id", "bad_order"):
        bad = deepcopy(data)
        row = bad["ballots"][name]
        if case == "premature":
            row["finished"][1] = False
        if case == "conflict":
            row["continued"][0] = False
        if case == "skipped_stage":
            row["started"][1] = False
        if case == "wrong_version":
            bad["version"] = 2
        if case == "invalid_play":
            row["restarted"][0] = 1
        if case == "bad_id":
            bad["participant"] = "x"
        if case == "bad_order":
            row["order"][0] = 1
        try:
            tally(key, [data, bad] if case == "conflict" else [bad])
        except ValueError:
            continue
        raise AssertionError(case)
    partial = deepcopy(data)
    row = partial["ballots"][name]
    row["finished"][1] = False
    row["feel"] = None
    info = tally(key, [partial])
    assert info["second_round_action"][name]["incomplete"] == 1
    assert info["by_game"][name]["feel"]["skipped"] == 1


async def coordinates(url, actions, width):
    """Read layout from a separate copy at the same size without accessing the embedded frame."""
    async def prepare(cdp):
        await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=VIEWPORTS[width][1],
                       deviceScaleFactor=1, mobile=False))
        await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=True, maxTouchPoints=1))
    points = []
    async with probe_page(str(DEFAULT_BROWSER), url, local_only=True, prepare=prepare) as page:
        for action in actions:
            control = {"S": "start", "R": "replay"}.get(action, "k" + action)
            await wait_state(page, control if action in "SR" else "action")
            await asyncio.sleep(.34)
            point = await page.evaluate("""(() => {
              const el = document.getElementById('%s'), r = el.getBoundingClientRect();
              return [r.left+r.width/2, r.top+r.height/2, r.width, r.height];
            })()""" % control)
            assert point[2] > 0 and point[3] > 0, (control, point)
            points.append(point[:2])
            await enter(page, action, width)
        assert not page.errors and not page.blocked
    return points


async def run(folder, output, width):
    key = read(folder / "key.json")
    assert digest((folder / "play.zip").read_bytes()) == key["archive"]
    with ZipFile(folder / "play.zip") as bundle:
        assert not any(Path(n).name == "key.json" for n in bundle.namelist())
        assert all(bundle.read(n) == (folder / "public" / n).read_bytes() for n in bundle.namelist())
    touch = width != 1440
    height = VIEWPORTS[width][1]
    async def prepare(cdp):
        await cdp.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height, deviceScaleFactor=1, mobile=touch))
        await cdp.send("Emulation.setTouchEmulationEnabled", dict(enabled=touch, maxTouchPoints=1))

    async with probe_page(str(DEFAULT_BROWSER), (folder / "public/index.html").resolve().as_uri(),
                          local_only=True, prepare=prepare) as page:
        js = page.evaluate

        async def click(selector):
            await js("document.querySelector(" + json.dumps(selector) + ").click()")
            await asyncio.sleep(.15)

        async def wait(expression):
            for _ in range(100):
                if await js(expression):
                    return
                await asyncio.sleep(.08)
            await shot("timeout")
            raise AssertionError((expression, await js("JSON.parse(localStorage.getItem(studyId+'-v3'))?.ballots"), page.errors[:1]))

        async def shot(label):
            result = await page.send("Page.captureScreenshot", dict(format="png"))
            (output / f"{label}-{width}.png").write_bytes(base64.b64decode(result["data"]))

        async def tap(coords):
            x, y, w, h = await js("""(() => {
              const r = document.querySelector('iframe').getBoundingClientRect();
              return [r.left,r.top,r.width,r.height];
            })()""")
            point = dict(x=x+w*coords[0]/width, y=y+h*coords[1]/height)
            await page.send("Input.dispatchTouchEvent", dict(type="touchStart", touchPoints=[point]))
            await asyncio.sleep(.07)
            await page.send("Input.dispatchTouchEvent", dict(type="touchEnd", touchPoints=[]))

        await wait("document.readyState === 'complete' && document.querySelectorAll('.card').length === 2")
        await click(f'#sizes [data-size="{width}"]')
        await wait("[...document.querySelectorAll('.shot img')].every(img => img.naturalWidth > 0)")
        assert await js("document.getElementById('reveal').hidden && !JSON.stringify(studies).includes('reveal')")
        assert await js("document.documentElement.scrollWidth <= innerWidth")
        assert await js("studyId") == key["study"]
        await shot("room")
        names = await js("studies.map(card => card.key)")
        assert set(names) == set(ROUTES)
        locked = "document.querySelector('#feel button').disabled"
        for index, name in enumerate(names):
            path = ROUTES[name]
            row = "JSON.parse(localStorage.getItem(studyId+'-v3')).ballots." + name
            assert await js(locked)
            await click('#art [data-pick="A"]')
            for side in (0, 1):
                actions = "S" + path + ("R" + path[0] if side == 0 else "")
                await click(f".card:nth-child({side + 1}) .play")
                await wait(f"document.activeElement.tagName==='IFRAME' && {row}.opened[{side}]")
                await asyncio.sleep(.8)
                print(width, name, side, await js("document.querySelector('iframe').src.split('/').pop()"), flush=True)
                assert await js(locked)
                if side == 0 and not index:
                    await js("window.postMessage('round-study:finished','*')")
                    await click("#reset")
                    await wait("document.activeElement.tagName==='IFRAME'")
                    await asyncio.sleep(.9)
                    assert not await js(row + ".finished[0]") and not await js(row + ".restarted[0]")
                if touch:
                    points = await coordinates(await js("document.querySelector('iframe').src"), actions, width)
                for i, action in enumerate(actions):
                    if touch:
                        await tap(points[i])
                    else:
                        code = "Enter" if action in "SR" else "Digit" + action
                        await perform(page, PlayStep(action="key", key=code, duration_ms=70, label="按键"))
                    await asyncio.sleep(.49)
                    if i == 0:
                        await wait(f"{row}.started[{side}]")
                        assert not await js(f"{row}.played[{side}]")
                    if i == 1:
                        await wait(f"{row}.played[{side}]")
                    if i < len(path):
                        assert await js(locked) and not await js(f"{row}.finished[{side}]")
                    if i == len(path):
                        await wait(f"{row}.finished[{side}]")
                        assert await js(locked) == (side == 0)
                        assert not await js(f"{row}.restarted[{side}]")
                    if action == "R":
                        await wait(f"{row}.restarted[{side}]")
                        assert not await js(f"{row}.continued[{side}]")
                if side == 0:
                    await wait(f"{row}.continued[0]")
                await click("#viewer .dismiss")
                await wait("!document.querySelector('iframe')")
                await wait(f"document.querySelectorAll('.shothead.done').length === {side+1}")
                assert await js("""[...document.querySelectorAll('.work,.play')].every(el=>{
                  const r=el.getBoundingClientRect(),card=el.closest('.card').getBoundingClientRect();
                  return r.width>0 && r.left>=card.left && r.right<=card.right+1;
                })""")
                if side == 1 and not index:
                    # Opening the game again and using the viewer's reset button cannot count as replay.
                    await click(".card:nth-child(2) .play")
                    await wait("document.activeElement.tagName==='IFRAME' && !!document.querySelector('iframe').dataset.ready")
                    await click("#reset")
                    await wait("document.activeElement.tagName==='IFRAME' && !!document.querySelector('iframe').dataset.ready")
                    assert not await js(f"{row}.restarted[1]")
                    await click("#viewer .dismiss")
                    await wait("!document.querySelector('iframe')")
            await click('#feel [data-pick="tie"]')
            if not index:
                await js("document.getElementById('feel').scrollIntoView({block:'center'})")
                await shot("vote")
            print(width, name, "both finished, A continued, B stopped", flush=True)
            if index + 1 < len(names):
                await click("#next")
        await page.send("Page.reload")
        await wait("document.querySelector('#progress')?.textContent.includes('8 / 8')")
        await js("""(() => {
            const original = URL.createObjectURL.bind(URL);
            URL.createObjectURL = data => {data.text().then(raw => window.exported=raw);return original(data)};
            HTMLAnchorElement.prototype.click = () => {};
            return true;
        })()""")
        await click("#export")
        await wait("typeof window.exported === 'string'")
        verify_tally(key, json.loads(await js("window.exported")))
        assert not page.errors and not page.blocked, (page.errors[:2], page.blocked[:2])
        print(width, "temporary profile export and decoding passed, zero votes saved", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("package", type=Path)
    parser.add_argument("output", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--touch", action="store_true")
    mode.add_argument("--narrow", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable assertions")
    args.output.mkdir(exist_ok=False, parents=True)
    asyncio.run(run(args.package, args.output, 320 if args.narrow else 390 if args.touch else 1440))
