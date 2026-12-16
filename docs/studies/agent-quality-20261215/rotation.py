"""Public touch controls across a fixed viewport or two mid-game viewport changes."""
import argparse
import asyncio
import base64
from collections import Counter
import json
from pathlib import Path
import sys

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(HERE.parent / "mind-acceptance-20261215"), str(ROOT / "core")]
from choices import (ARMS, CASES, DEFAULT_BROWSER, GAMES, KEYS, PlayStep, game_server, perform, probe_page,
                     read, save, sha, source, source_revision, visible_outcome)

PORTRAITS = [(390, 844), (320, 568)]
ARCHIVE = ROOT / ".validation/rq02"
INSPECT = """(() => {
 const w=visualViewport.width,h=visualViewport.height
 const items={}
 for(const id of ['start','replay','k1','k2','k3','undo']){
   const el=document.getElementById(id)
   if (!el || !el.checkVisibility({opacityProperty:true,visibilityProperty:true}))continue
   const box=el.getBoundingClientRect()
   if(!box.width || !box.height) continue
   const hit=(x,y)=>!!el.contains(document.elementFromPoint(box.x+box.width*x,box.y+box.height*y))
   const px=Math.max(0,Math.min(w,box.right)-Math.max(0,box.left))
   const py=Math.max(0,Math.min(h,box.bottom)-Math.max(0,box.top))
   const rounded=x=>Math.round(100*x)/100
   items[id]={whole:[box.width,box.height].map(rounded),shown:[px,py].map(rounded),
      center:hit(.5,.5),disabled:el.disabled||el.getAttribute('aria-disabled')==='true',
      inside:box.left>=-.25&&box.top>=-.25&&box.right<=w+.25&&box.bottom<=h+.25,
      size44: Math.min(px,py)>=44,
      points:[.22,.5,.78].flatMap(x=>[.22,.5,.78].map(y=>hit(x,y))).filter(Boolean).length}
 }
 return {viewport:[w,h,visualViewport.scale], items, text:document.body.innerText.slice(0,2000)}
})()"""


def runs():
    for w, h in PORTRAITS:
        for flip in (False, True):
            for ix, name in enumerate(GAMES):
                for arm in ARMS[::(-1 if (ix + int(flip) + int(w == 320)) % 2 else 1)]:
                    tag = f"{name}-{arm}-{w}-" + ("turn" if flip else "fixed")
                    yield tag, name, arm, (w, h), flip


async def measure(path, tag, name, arm, portrait, flip):
    width, height = portrait
    game = source(ARCHIVE / arm / name, arm, name)
    revision = read(HERE / "evidence.json")["trials"][name][arm]["revision"]
    assert source_revision(game) == revision
    result = dict(name=name, arm=arm, version=revision, portrait=portrait, turn=flip, observations=[],
                  outcomes=[], problems=[], captures={})

    async def resize(page, dimensions):
        w, h = dimensions
        await page.send("Emulation.setDeviceMetricsOverride",
                        dict(width=w, height=h, mobile=True, deviceScaleFactor=1))

    async def prepare(page):
        await resize(page, portrait)
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=True, maxTouchPoints=1))

    with game_server(game) as base:
        async with probe_page(str(DEFAULT_BROWSER), base + "/index.html", local_only=True, prepare=prepare) as page:
            async def observe(stage, size, photo=False):
                info = await page.evaluate(INSPECT)
                assert info["viewport"] == [*size, 1], (tag, size, info["viewport"])
                info["stage"] = stage
                result["observations"].append(info)
                if photo:
                    await capture(stage)
                return info

            async def capture(stage):
                target = path / f"{tag}-{stage}.png"
                shot = await page.send("Page.captureScreenshot", dict(format="png"))
                with target.open("xb") as stream:
                    stream.write(base64.b64decode(shot["data"], validate=True))
                result["captures"][stage] = sha(target)

            async def input_on(screen, key):
                control = KEYS[key][1]
                screen["target"] = control
                contact = {}
                step = PlayStep(action="touch", selector="#" + control, duration_ms=55, label=control)
                blocked = await perform(page, step, trace=contact)
                if blocked:
                    screen["blocked"] = True
                    result["problems"].append([screen["stage"], control, "blocked"])
                    if screen["stage"] not in result["captures"]:
                        await capture(screen["stage"])
                    return False
                x, y = contact["input_point"]
                screen["point"] = [x, y]
                w, h, _ = screen["viewport"]
                assert 0 <= x < w and 0 <= y < h
                return True

            for _ in range(150):
                if await page.evaluate("document.readyState==='complete' && document.fonts.status==='loaded' && window.__ruojingReady!==false && !!document.getElementById('start')"):
                    break
                await asyncio.sleep(.05)
            else:
                raise TimeoutError("Page setup incomplete")
            await asyncio.sleep(.8)
            size = portrait
            current = await observe("menu", size)
            spec = CASES[name[:-1]]
            for lap, (keys, goal) in enumerate(spec["paths"]):
                if not await input_on(current, "R" if lap else "S"):
                    break
                await asyncio.sleep(.8)
                current = await observe(f"{lap}-ready", size, photo=True)
                for index, key in enumerate(keys, 1):
                    if not await input_on(current, key):
                        break
                    await asyncio.sleep(.85)
                    if index == 1:
                        await observe(f"{lap}-before", size)
                        if flip:
                            size = (height, width) if not lap else portrait
                            await resize(page, size)
                        await asyncio.sleep(.8)
                    last = index == len(keys)
                    current = await observe(f"{lap}-{index}", size, photo=index == 1 or last)
                if result["problems"]:
                    break
                correct = visible_outcome(spec, {"text": current["text"]}, [goal]) == [goal]
                result["outcomes"].append(dict(keys=keys, goal=goal, match=correct))
                if not correct:
                    result["problems"].append([current["stage"], "result", goal])
                    break
            assert not page.errors and not page.blocked, (page.errors, page.blocked)
    assert source_revision(game) == revision
    save(path / (tag + ".json"), result)
    print(tag, [v["match"] for v in result["outcomes"]], result["problems"], flush=True)


async def sweep(path):
    path.mkdir(parents=True, exist_ok=True)
    manifest = dict(protocol=sha(Path(__file__)), trials=sha(HERE / "evidence.json"))
    if not (path / "protocol.json").exists():
        save(path / "protocol.json", manifest)
    assert read(path / "protocol.json") == manifest
    for row in runs():
        if (path / row[0] / (row[0] + ".json")).exists():
            continue
        folder = path / row[0]
        folder.mkdir(exist_ok=False)
        await measure(folder, *row)


def summarize(path, destination):
    data = read(HERE / "evidence.json")
    manifest = read(path / "protocol.json")
    assert manifest == dict(protocol=sha(Path(__file__)), trials=sha(HERE / "evidence.json"))
    records, totals = {}, {}
    for tag, name, arm, portrait, flip in runs():
        src = path / tag
        report = src / (tag + ".json")
        row = read(report)
        assert (row["name"], row["arm"], row["portrait"], row["turn"]) == (name, arm, list(portrait), flip)
        assert row["version"] == data["trials"][name][arm]["revision"]
        assert source_revision(source(ARCHIVE / arm / name, arm, name)) == row["version"]
        states = {v["stage"]: v for v in row["observations"]}
        for key, checksum in row["captures"].items():
            shot = src / f"{tag}-{key}.png"
            assert sha(shot) == checksum
            with Image.open(shot) as image:
                assert list(image.size) == states[key]["viewport"][:2]
        successes = 0
        for i, item in enumerate(row["outcomes"]):
            route, goal = CASES[name[:-1]]["paths"][i]
            assert item["keys"] == route and item["goal"] == goal
            last = states[f"{i}-{len(route)}"]
            correct = visible_outcome(CASES[name[:-1]], {"text": last["text"]}, [goal]) == [goal]
            assert item["match"] == correct
            successes += correct
        ok = successes == 2
        assert ok == (not row["problems"])
        if ok:
            assert [v["target"] for v in states.values() if "target" in v] == [
                KEYS[c][1] for i, (moves, _) in enumerate(CASES[name[:-1]]["paths"])
                for c in ("R" if i else "S") + moves]
            assert all("point" in v for v in states.values() if "target" in v)
        stats = totals.setdefault(arm, {}).setdefault(tag.split("-", 2)[2], Counter())
        metrics = dict(pairs=1, complete=int(ok), rounds=successes, screenshots=len(row["captures"]))
        flags = []
        for stage, frame in states.items():
            if not (target := frame.get("target")):
                continue
            box = frame["items"].get(target, {})
            tests = dict(size44=box.get("size44", False), center=box.get("center", False),
                         inside=box.get("inside", False), hit9=box.get("points") == 9)
            metrics["targets"] = metrics.get("targets", 0) + 1
            for key, flag in tests.items():
                metrics[key] = metrics.get(key, 0) + int(flag)
            if not all(tests.values()):
                flags.append(dict(stage=stage, viewport=frame["viewport"][:2], button=target, **box))
        stats.update(metrics)
        records[tag] = dict(sha256=sha(report), outcomes=row["outcomes"], issues=row["problems"], **metrics, flags=flags)
    result = dict(scope="Edge simulated touch. DOM result text and visible portion of the required button before each input. "
                        "44 CSS px is a diagnostic. 9 sampled points per target. No sensor or physical device test.",
                  **manifest, totals=totals, records=records)
    with destination.open("x", encoding="utf8", newline="\n") as stream:
        stream.write(json.dumps(result, indent=2, ensure_ascii=False) + "\n")
    print(json.dumps(totals, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("work", type=Path)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--run", action="store_true")
    mode.add_argument("--collect", type=Path)
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    if args.run:
        asyncio.run(sweep(args.work))
    else:
        summarize(args.work, args.collect)
