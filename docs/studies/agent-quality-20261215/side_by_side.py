"""Photograph equal public choices in two archived builds and the separate research copy."""
import argparse
import asyncio
import base64
from contextlib import nullcontext
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
from choices import (DEFAULT_BROWSER, ROOT, VIEWPORTS, enter, game_server, probe_page, read, routes,
                     save, score, sha, source, source_revision, wait_state)

CASES = {"cloud2": ("12121", "21211"), "snow1": ("22", "1122", "1121")}
ARMS = ("mind", "codex", "example")
WIDTH = 390
FRAMES = {"cloud2": ("start", "1", "2", "12121", "21211"), "snow1": CASES["snow1"]}


def entry(name, arm, examples):
    if arm == "example":
        short = name[:-1]
        path = examples / "public" / (short + ".html")
        expected = read(HERE / "verified-v2/examples.json")["package"]["games"][short]["html"]
        return path, expected, sha
    path = source(ROOT / ".validation/rq02" / arm / name, arm, name)
    return path, read(HERE / "evidence.json")["trials"][name][arm]["revision"], source_revision


async def capture(name, arm, examples, output):
    path, digest, verify = entry(name, arm, examples)
    assert verify(path) == digest
    url = nullcontext(path.resolve().as_uri()) if arm == "example" else game_server(path)
    height = VIEWPORTS[WIDTH][1]

    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=WIDTH, height=height, mobile=True, deviceScaleFactor=1))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=True, maxTouchPoints=1))

    row = dict(build=digest, frames={}, outcomes={})
    with url as base:
        address = base if arm == "example" else base + "/index.html"
        async with probe_page(str(DEFAULT_BROWSER), address, local_only=True, prepare=prepare) as page:
            async def still(label):
                await asyncio.sleep(.62)
                assert await page.evaluate("[visualViewport.width, visualViewport.height, visualViewport.scale]") == [WIDTH, height, 1]
                file = output / f"{name}-{arm}-{label}.png"
                shot = await page.send("Page.captureScreenshot", dict(format="png"))
                with file.open("xb") as f:
                    f.write(base64.b64decode(shot["data"], validate=True))
                text = await page.evaluate("document.body.innerText")
                row["frames"][label] = dict(sha256=sha(file), text=text)
            await wait_state(page, "start")
            for _ in range(160):
                if await page.evaluate("document.readyState==='complete' && document.fonts.status==='loaded' && window.__ruojingReady!==false"):
                    break
                await asyncio.sleep(.05)
            else:
                raise TimeoutError("Game resources not loaded")
            for turn, keys in enumerate(CASES[name]):
                await enter(page, "R" if turn else "S", WIDTH)
                await wait_state(page, "action")
                if name == "cloud2" and not turn:
                    await still("start")
                for i, key in enumerate(keys):
                    await enter(page, key, WIDTH)
                    if i+1 < len(keys):
                        await wait_state(page, "action")
                        if name == "cloud2" and i == 0:
                            await still(key)
                await wait_state(page, "replay")
                await still(keys)
                final = await wait_state(page, "replay")
                expected = routes(name)[keys]
                assert score(name, keys, expected, dict(keys=keys, played=len(keys), **final))
                row["outcomes"][keys] = expected
            assert not page.blocked and not page.errors
    assert set(row["frames"]) == set(FRAMES[name])
    assert verify(path) == digest
    save(output / f"{name}-{arm}.json", row)
    print(name, arm, row["outcomes"], flush=True)


async def run(folder, examples):
    folder.mkdir(exist_ok=False, parents=True)
    for name in CASES:
        for arm in ARMS:
            await capture(name, arm, examples, folder)


def collect(folder, examples, dest):
    from PIL import Image, ImageDraw, ImageFont
    dest.mkdir(exist_ok=False, parents=True)
    results = dict(viewport=[WIDTH, VIEWPORTS[WIDTH][1]], inputs="touch", raw_files={}, images={})
    titles = ["若境 · 存档", "Codex · 存档", "若境 · 研究副本"]
    names = {"cloud2": "云邮局", "snow1": "雪山气象站"}
    for name in CASES:
        rows = {}
        for arm in ARMS:
            item = folder / f"{name}-{arm}.json"
            row = rows[arm] = read(item)
            path, digest, verify = entry(name, arm, examples)
            assert verify(path) == row["build"] == digest
            assert row["outcomes"] == {k: routes(name)[k] for k in CASES[name]}
            assert set(row["frames"]) == set(FRAMES[name])
            results["raw_files"][f"{name}-{arm}"] = dict(source=digest, log=sha(item),
                images={k:v["sha256"] for k,v in row["frames"].items()}, outcomes=row["outcomes"])
        for label in FRAMES[name]:
            sheet = Image.new("RGB", (1242, 952), "#f5f6f4")
            draw = ImageDraw.Draw(sheet)
            for index, arm in enumerate(ARMS):
                png = folder / f"{name}-{arm}-{label}.png"
                assert sha(png) == rows[arm]["frames"][label]["sha256"]
                x = 18 + index * 408
                draw.text((x, 15), titles[index], font=ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 23), fill="#163c46")
                with Image.open(png) as source_image:
                    assert list(source_image.size) == results["viewport"]
                    sheet.paste(source_image.convert("RGB"), (x, 57))
            suffix = {"start":"已开始，尚未选择", "1":"第一站投递后", "2":"第一站补油后"}.get(label, label + " 结算")
            caption = f"{names[name]}   /   {suffix}    ·    390 × 844 模拟触控    ·    右侧为单独修改的若境副本，未参与原始评分"
            draw.text((18, 913), caption, font=ImageFont.truetype("C:/Windows/Fonts/msyh.ttc", 18), fill="#34545c")
            file = dest / f"{name}-{label}.webp"
            sheet.save(file, "WEBP", quality=92, method=5)
            results["images"][file.name] = sha(file)
    (dest/"contrast.json").write_text(json.dumps(results,ensure_ascii=False,indent=2)+"\n","utf8",newline="\n")
    print(len(results["images"]), "sets of 3")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("folder", type=Path)
    p.add_argument("--examples", type=Path, default=ROOT / ".validation/aq15/examples-b")
    p.add_argument("--collect", type=Path)
    args = p.parse_args()
    if not __debug__:
        p.error("Do not disable assertions")
    if args.collect:
        collect(args.folder, args.examples, args.collect)
    else:
        asyncio.run(run(args.folder, args.examples))
