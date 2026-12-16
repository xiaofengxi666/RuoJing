"""Check a one-expression text repair on isolated game files, without changing any archive."""
import argparse
import asyncio
import base64
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
from choices import (DEFAULT_BROWSER, VIEWPORTS, enter, game_server, probe_page, routes, save, score,
                     sha, source, source_revision, wait_state)


async def sweep(game, variant, width, out):
    version = source_revision(game)
    device, height = VIEWPORTS[width]
    mobile = device == "mobile"

    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=width, height=height, mobile=mobile, deviceScaleFactor=1))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=mobile, maxTouchPoints=1))

    results = {}
    with game_server(game) as origin:
        async with probe_page(str(DEFAULT_BROWSER), origin + "/index.html", local_only=True, prepare=prepare) as page:
            await wait_state(page, "start")
            assert await page.evaluate("[visualViewport.width,visualViewport.height,visualViewport.scale]") == [width, height, 1]
            for index, (keys, expected) in enumerate(routes("snow1").items()):
                await enter(page, "R" if index else "S", width)
                for key in keys:
                    await wait_state(page, "action")
                    await enter(page, key, width)
                await wait_state(page, "replay")
                await asyncio.sleep(.3)
                row = dict(keys=keys, played=len(keys), **await wait_state(page, "replay"))
                assert score("snow1", keys, expected, row)
                assert not page.errors and not page.blocked
                cold = expected == "温室结冰"
                subtitle = "第" + "一二三四"[len(keys) - 1] + "更" if cold else "天亮了"
                label = await page.evaluate("document.getElementById('subtitle').innerText")
                results[keys] = dict(goal=expected, expected=subtitle, actual=label, correct=subtitle in label,
                                     text=row["text"])
                if keys in ("22", "1122", "1121"):
                    frame = out / f"{variant}-{width}-{keys}.png"
                    shot = await page.send("Page.captureScreenshot", dict(format="png"))
                    frame.write_bytes(base64.b64decode(shot["data"]))
                    results[keys].update(frame=frame.name, sha256=sha(frame))
            await enter(page, "R", width)
            await wait_state(page, "action")
            assert not page.errors and not page.blocked and version == source_revision(game)
    print(variant, width, "outcomes", len(results), "correct subtitles", sum(r["correct"] for r in results.values()), flush=True)
    return results


async def verify(out):
    archive = source(ROOT / ".validation/rq02/mind/snow1", "mind", "snow1")
    initial = source_revision(archive)
    fresh = out / "fixed"
    filename = "src/main.js"
    old = b"${cn[turn]}" + "更 · ".encode() + b"${weather[turn-1]}"
    new = old.replace(b"[turn]", b"[turn-1]")
    for src in archive.rglob("*"):
        if not src.is_file():
            continue
        rel = src.relative_to(archive)
        dest = fresh / rel
        dest.parent.mkdir(exist_ok=True, parents=True)
        data = src.read_bytes()
        if rel.as_posix() == filename:
            assert data.count(old) == 1
            data = data.replace(old, new)
        dest.write_bytes(data)
    assert (fresh / filename).read_bytes().replace(new, old, 1) == (archive / filename).read_bytes()
    revised = source_revision(fresh)
    assert revised != initial
    report = dict(archive=initial, fixed=revised, file=filename, change=[old.decode(), new.decode()], views={})
    for width in (390, 1440, 320):
        original = await sweep(archive, "archive", width, out)
        repaired = await sweep(fresh, "fixed", width, out)
        assert original.keys() == repaired.keys() and len(original) == 11
        for key, a in original.items():
            b = repaired[key]
            assert b["correct"] and b["goal"] == a["goal"]
            assert b["text"] == a["text"].replace(a["actual"], b["actual"]) and b["actual"] in b["text"]
            assert b["actual"].partition(" · ")[2] == a["actual"].partition(" · ")[2]
            if b["goal"] != "温室结冰":
                assert a["text"] == b["text"]
        report["views"][width] = dict(archive=original, fixed=repaired)
        save(out / "summary.json", report)
        assert source_revision(archive) == initial and source_revision(fresh) == revised


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    args = parser.parse_args()
    if not __debug__ or not args.name.isascii() or not args.name.replace("-", "").isalnum():
        parser.error("choose a new simple experiment name, with assertions enabled")
    dest = ROOT / ".validation/aq15" / args.name
    dest.mkdir(exist_ok=False, parents=True)
    asyncio.run(verify(dest))
