"""Capture the first-look stimulus in a disposable copy of the reference game."""
import asyncio
import base64
import io
import shutil
import sys
import tempfile
from pathlib import Path

from PIL import Image

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.config import find_executable
from ruojing.engines.web import BROWSERS, PRODUCTION_KIT, VENDOR_DIR
from ruojing.playtesting import game_server, probe_page


async def main():
    browser = find_executable("", "RUOJING_BROWSER", ["msedge", "chrome", "chromium", "google-chrome"], BROWSERS)
    if not browser:
        raise SystemExit("需要 Edge 或 Chromium")

    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride",
                        dict(width=390, height=568, deviceScaleFactor=2, mobile=True))

    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder) / "game"
        shutil.copytree(ROOT / "docs/studies/mind-depth-20261215/game", root)
        (root / "vendor").mkdir(exist_ok=True)
        for name in PRODUCTION_KIT:
            shutil.copyfile(VENDOR_DIR / name, root / "vendor" / name)
        js = root / "main.js"
        source = js.read_text("utf-8")
        assert source.count("const mail = [1,5,2,4,1];") == 1
        js.write_text(source.replace("const mail = [1,5,2,4,1];", "const mail = [2,1,2,4,1];"), "utf-8")
        # Both arms use exactly this same image. Reserve the strip above the
        # controls, stop decorative motion and omit the inactive mute control.
        with (root / "style.css").open("a", encoding="utf-8") as css:
            css.write("\n*{animation:none!important} #balloon{translate:none!important}"
                      "#mute{display:none!important}.hud{left:50%}#game footer{padding-top:48px}\n")
        with game_server(root) as server:
            async with probe_page(browser, server + "/index.html", local_only=True, prepare=prepare) as page:
                for _ in range(150):
                    if await page.evaluate("typeof window.__ruojingInspect === 'function' && !!document.querySelector('.port')"):
                        break
                    await asyncio.sleep(.1)
                else:
                    raise RuntimeError((page.errors, page.blocked))
                await page.evaluate("document.getElementById('start').click()")
                await page.evaluate("document.fonts.ready.then(() => true)", await_promise=True)
                state = await page.evaluate("window.__ruojingInspect()")
                assert (state["current"], state["next"], state["fuel"]) == (2, 1, 1), state
                assert await page.evaluate("document.getElementById('game').hidden === false")
                print(await page.evaluate("""Object.fromEntries(['#now','#next','#game footer','#hint','#balloon',
                    '#progress','.hud','#k1','#k2'].map(s=>[s,document.querySelector(s).getBoundingClientRect().toJSON()]))"""))
                data = await page.send("Page.captureScreenshot", {"format": "png"})
                with Image.open(io.BytesIO(base64.b64decode(data["data"]))) as frame:
                    assert frame.size == (780, 1136), frame.size
                    dest = HERE / "first-look/flight.webp"
                    dest.parent.mkdir(exist_ok=True)
                    frame.convert("RGB").save(dest, lossless=True)
                    print(dest, dest.stat().st_size)


if __name__ == "__main__":
    asyncio.run(main())
