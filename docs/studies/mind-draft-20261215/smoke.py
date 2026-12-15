"""Exercise the packaged files with a local browser. Game outcomes are read only from visible text."""
import asyncio
import base64
import itertools
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from verify import CHECK, ROOM, SOURCES, replay
from ruojing.playtesting import probe_page, perform, PlayStep


def paths():
    for path in itertools.product("12", repeat=5):
        fuel, total = 1, 0
        for action, letters in zip(path, [1, 5, 2, 4, 1], strict=True):
            if action == "1":
                if not fuel:
                    break
                total += letters
                fuel -= 1
            else:
                fuel = min(fuel+1, 2)
        else:
            yield "".join(path), total


async def ready(cdp):
    for _ in range(120):
        if await cdp.evaluate("document.readyState === 'complete' && location.href !== 'about:blank'"):
            await asyncio.sleep(.24)
            return
        await asyncio.sleep(.06)
    raise RuntimeError("document unavailable")


async def screen(cdp, width):
    await cdp.send("Emulation.setDeviceMetricsOverride",
                   dict(width=width, height=replay.VIEWPORTS[width][1], deviceScaleFactor=1, mobile=False))


async def compare():
    checks = []
    async with probe_page(str(replay.DEFAULT_BROWSER), (ROOM / "index.html").as_uri(), local_only=True) as cdp:
        await ready(cdp)
        js = cdp.evaluate
        for w in replay.VIEWPORTS:
            await screen(cdp, w)
            for group, arms in enumerate((["old", "codex", "new"], ["draft", "new"])):
                for i, size in enumerate(replay.VIEWPORTS):
                    for phase in range(5):
                        for key, choice in (("group",group),("size",i),("phase",phase)):
                            await js(f"document.querySelectorAll('#{key} button')[{choice}].click();true")
                        for _ in range(60):
                            if await js("Array.from(document.images).every(x=>x.complete&&x.naturalWidth>0)"):
                                break
                            await asyncio.sleep(.06)
                        else:
                            raise AssertionError((w, group, size, phase, cdp.errors[:3]))
                        assert await js("document.documentElement.scrollWidth<=innerWidth")
                        assert await js("Array.from(document.images,x=>x.naturalWidth)") == [size]*len(arms)
                        assert await js("Array.from(document.querySelectorAll('.photo')).every(a=>a.href===a.firstChild.src)")
                        assert await js("Array.from(document.querySelectorAll('.play'),a=>a.getAttribute('href'))") == [
                            "games/"+arm+".html" for arm in arms]
                        assert await js("document.querySelectorAll('button[aria-pressed=true]').length===3")
                        checks.append([w, group, size, phase])
                        if group == 0 and size == 390 and phase == 1:
                            data = await cdp.send("Page.captureScreenshot", {"format":"png"})
                            (CHECK / f"room-{w}.png").write_bytes(base64.b64decode(data["data"]))
        assert not cdp.errors, cdp.errors[:3]
    print("room", len(checks), "viewport / group / device / phase combinations", flush=True)
    replay.save(CHECK / "room.json", checks)


async def play(name):
    game = ROOM / "games" / (name + ".html")
    assert replay.sha(game) == replay.read(CHECK / name / "manifest.json")["package"]
    scores = {}
    async with probe_page(str(replay.DEFAULT_BROWSER), game.as_uri(), local_only=True) as cdp:
        await screen(cdp, 1440)
        await ready(cdp)
        async def key(code):
            blocked = await perform(cdp, PlayStep(action="key", key=code, label=code, duration_ms=55))
            assert not blocked, (name, code, blocked)
        routes = dict(paths()) if name == "new" else {"21212": 9, "12121": 4}
        for route, expected in routes.items():
            await key("Enter")
            await asyncio.sleep(.38)
            for char in route:
                await key("Digit"+char)
                await asyncio.sleep(.35 if name != "new" else .05)
            for _ in range(23):
                text = re.sub(r"\s+", "", await cdp.evaluate("document.body.innerText"))
                hit = re.search(r"送达(\d+)封", text)
                if hit and await cdp.evaluate("document.querySelector('#replay')?.getClientRects().length>0"):
                    break
                await asyncio.sleep(.09)
            else:
                raise AssertionError((name, route, expected, text[:135], cdp.errors[:2]))
            assert int(hit[1]) == expected, (route, expected, text[:100])
            scores[route] = int(hit[1])
        if name == "new":
            assert max(scores.values()) == 10 and scores["21211"] == 10
            await key("Enter")
            await key("Digit1")
            await key("Digit1")
            await asyncio.sleep(.12)
            text = re.sub(r"\s+", "", await cdp.evaluate("document.body.innerText"))
            assert "燃料不足" in text and "航站2/5" in text and "送达1封" in text
        assert not cdp.errors, cdp.errors[:3]
    replay.save(CHECK / name / "offline.json", dict(sha=replay.sha(game), scores=scores))
    print(name, len(scores), "offline routes", "best", max(scores.values()), flush=True)


async def main(names):
    for name in names:
        if name == "room":
            await compare()
        else:
            assert name in SOURCES
            await play(name)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:] or ["room", *SOURCES]))
