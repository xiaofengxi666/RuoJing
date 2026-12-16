"""Replay the public, standalone demos through actual input. No state injection."""
import argparse
import asyncio
import base64
from pathlib import Path
import sys
from zipfile import ZipFile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
from choices import DEFAULT_BROWSER, VIEWPORTS, enter, probe_page, read, routes, save, score, sha, wait_state
from ruojing.playtesting import PlayStep, perform

INSPECT = """(() => {
  const shown = id => {
    const el = document.getElementById(id);
    return !!el && el.checkVisibility({opacityProperty:true,visibilityProperty:true}) && el.getBoundingClientRect().width>0;
  };
  const rect = el => {
    const r = el.getBoundingClientRect();
    return [r.x,r.y,r.width,r.height];
  };
  const tip = document.getElementById('recap');
  const nodes = [...document.querySelectorAll('#receipt,#receipt b,#log small,button,#recap strong,#recap small')]
                     .filter(el=>el.checkVisibility({opacityProperty:true,visibilityProperty:true}));
  return {
    state:window.__ruojingInspect(),
    shown:shown('recap'), expanded:tip?.getAttribute('aria-expanded'),
    header:tip?.querySelector('strong')?.innerText, detail:tip?.querySelector('small')?.innerText,
    gain:document.getElementById('gain')?.innerText,
    markers:[...document.querySelectorAll('#log>div')].map((el,i)=>el.classList.contains('compare')?i:-1).filter(i=>i>=0),
    clipped:nodes.filter(el=>{
      const [x,y,w,h]=rect(el);
      return x<-.5||y<-.5||x+w>innerWidth+.5||y+h>innerHeight+.5||
             (el.id!=='mute' && el.scrollWidth>el.clientWidth+2);
    }).map(el=>[el.id||el.tagName,...rect(el),el.scrollWidth,el.clientWidth]),
    replay:shown('replay')?rect(document.getElementById('replay')):null,
    subtitle:document.getElementById('subtitle')?.innerText,
    receipt:[...document.querySelectorAll('#log b')].map(el=>el.innerText)
  };
})()"""


async def visit(game, variant, width, folder, out, quick):
    name = game + ("-original" if variant == "original" else "")
    device, height = VIEWPORTS[width]

    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                        mobile=device == "mobile", deviceScaleFactor=1))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=device == "mobile", maxTouchPoints=1))

    path = folder / "public" / (name + ".html")
    cases = routes("cloud2" if game == "cloud" else "snow1")
    selected = ("12121", "21211", "22222") if game == "cloud" else ("22", "1122", "1121")
    if quick:
        cases = {k: cases[k] for k in selected}
    records = {}
    async with probe_page(str(DEFAULT_BROWSER), path.resolve().as_uri(), local_only=True, prepare=prepare) as page:
        async def inspect():
            data = await page.evaluate(INSPECT)
            assert not data["clipped"], (name, width, keys, data["clipped"])
            return data

        async def shot(label):
            png = out / f"{name}-{width}-{label}.png"
            result = await page.send("Page.captureScreenshot", dict(format="png"))
            png.write_bytes(base64.b64decode(result["data"]))
            return sha(png)

        async def toggle():
            if device == "desktop":
                step = PlayStep(action="key", key="KeyH", duration_ms=60, label="提示")
            else:
                step = PlayStep(action="touch", selector="#recap", duration_ms=60, label="提示")
            assert not await perform(page, step)
            await asyncio.sleep(.15)

        await wait_state(page, "start")
        actual = await page.evaluate("[visualViewport.width,visualViewport.height,visualViewport.scale]")
        assert actual == [width, height, 1], (name, width, actual)
        for turn, (keys, expected) in enumerate(cases.items()):
            await enter(page, "S" if turn == 0 else "R", width)
            await wait_state(page, "action")
            first = await inspect()
            assert not first["shown"]
            states = [first["state"]]
            images = {}
            for n, k in enumerate(keys):
                if game == "cloud" and variant == "candidate":
                    current = await inspect()
                    value = current["state"]["current"]
                    assert f"放弃 {value} 封" in current["gain"]
                    assert ("已满" in current["gain"]) == (current["state"]["fuel"] == 2)
                if game == "cloud" and keys == "12121" and n == 1:
                    await asyncio.sleep(.84)
                    images["choice"] = await shot("choice")
                await enter(page, k, width)
                await asyncio.sleep(.14)
                if n + 1 < len(keys):
                    await wait_state(page, "action")
                states.append(await page.evaluate("window.__ruojingInspect()"))
            await wait_state(page, "replay")
            await asyncio.sleep(.42)
            end = await wait_state(page, "replay")
            assert score("cloud2" if game == "cloud" else "snow1", keys, expected,
                         dict(keys=keys, played=len(keys), **end))
            final = await inspect()
            assert final["replay"] and final["state"] == states[-1]
            result = dict(goal=expected, states=states, frames=images)
            if keys in selected:
                images["closed"] = await shot(keys)
            if game == "snow":
                result["subtitle"] = final["subtitle"]
                subtitle = "第" + "一二三四"[len(keys)-1] + "更" if expected == "温室结冰" else "天亮了"
                result["correct"] = final["subtitle"].startswith(subtitle)
                assert result["correct"] == (variant != "original" or expected != "温室结冰")
            else:
                assert final["shown"] == (variant == "candidate" and expected != "送达10封")
                assert len(final["receipt"]) == 5
                if final["shown"]:
                    assert not final["markers"] and final["expanded"] == "false" and final["detail"] == "看一条线索"
                    await toggle()
                    opened = await inspect()
                    assert opened["expanded"] == "true" and opened["state"] == final["state"]
                    assert opened["replay"] == final["replay"] and len(opened["markers"]) in [1, 2]
                    changed = list(keys)
                    slots = opened["markers"]
                    if len(slots) == 1:
                        assert changed[slots[0]] == "2"
                        changed[slots[0]] = "1"
                    else:
                        a, b = slots
                        assert b == a+1 and changed[a] != changed[b]
                        changed[a], changed[b] = changed[b], changed[a]
                    route = "".join(changed)
                    other = routes("cloud2")[route]
                    gain = int(other[2:-1]) - int(expected[2:-1])
                    assert gain > 0 and f"{gain} 封" in opened["detail"]
                    result["hint"] = dict(stations=[i+1 for i in slots], route=route, gain=gain,
                                          question=opened["header"], detail=opened["detail"])
                    if keys in selected:
                        images["expanded"] = await shot(keys + "-expanded")
                    await toggle()
                    closed = await inspect()
                    assert closed == final
            assert not page.errors and not page.blocked, (page.errors[:1], page.blocked[:1])
            records[keys] = result
        await enter(page, "R", width)
        await wait_state(page, "action")
        first = await inspect()
        assert not first["shown"] and first["state"] == records[next(iter(records))]["states"][0]
        assert not page.errors and not page.blocked
    print(name, width, len(records), "routes", sum("hint" in r for r in records.values()), "hints", flush=True)
    save(out / f"{name}-{width}.json", records)
    return records


async def check(folder, out, quick):
    out.mkdir(exist_ok=False, parents=True)
    data = read(folder / "manifest.json")
    assert sha(folder / "examples.zip") == data["zip_sha256"]
    with ZipFile(folder / "examples.zip") as bundle:
        for path in bundle.namelist():
            assert bundle.read(path) == (folder / "public" / path).read_bytes()
    for name, entry in data["games"].items():
        assert sha(folder / "public" / (name + ".html")) == entry["html"]
    results = dict(quick=quick, package=data, checks={})
    for width in (320, 390, 1440):
        for game in ("cloud", "snow"):
            new = await visit(game, "candidate", width, folder, out, quick)
            old = await visit(game, "original", width, folder, out, quick)
            verified, count = 0, 0
            assert old.keys() == new.keys()
            for keys, row in new.items():
                assert row["states"] == old[keys]["states"] and row["goal"] == old[keys]["goal"]
                verified += len(row["states"])
                if "hint" in row:
                    alternate = row["hint"]["route"]
                    if not quick:
                        assert new[alternate]["states"][-1]["sent"] == row["states"][-1]["sent"] + row["hint"]["gain"]
                    count += 1
            results["checks"][f"{game}-{width}"] = dict(routes=len(new), compared_states=verified, hints=count,
                candidate=sha(out / f"{game}-{width}.json"), original=sha(out / f"{game}-original-{width}.json"))
            save(out / "summary.json", results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--quick", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    asyncio.run(check(args.folder, args.output, args.quick))
