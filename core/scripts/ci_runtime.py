"""Check the actual backend browser and prepare per-job paths on GitHub runners."""
import asyncio
import os
from pathlib import Path
import shutil
from urllib.parse import quote

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtesting import probe_document


# Missing CJK glyphs can make distinct gameplay frames identical and change line breaks.
_BROWSER_CHECK = """<!doctype html><html lang="zh-CN"><body>
<p style="width:7em;font:16px/1.6 sans-serif;margin:0">这把红伞要借给谁</p>
<script>
const range = document.createRange();
const text = document.querySelector('p').firstChild;
range.selectNodeContents(text);
const lines = range.getClientRects().length;
range.setEnd(text, text.length - 1);
const wraps = lines === 2 && range.getClientRects().length === 1;
const ctx = document.createElement('canvas').getContext('2d');
ctx.font = '24px sans-serif';
function pixels(label) {
    ctx.clearRect(0, 0, 300, 150);
    ctx.fillText(label, 0, 36);
    return ctx.canvas.toDataURL();
}
document.title = wraps && pixels('开始') !== pixels('种树')
    ? 'rj-ready' : 'missing Chinese glyphs or unexpected line breaks';
</script></body></html>"""


def main():
    env_file = Path(os.environ["GITHUB_ENV"])
    if os.name == "nt":
        # Restricted children must be able to read the fixtures and write their own
        # low-integrity profile without relying on the shared runner's admin ACL.
        root = Path.home()
        browser = WebEngine(Settings()).browser()
    else:
        root = Path(os.environ["RUNNER_TEMP"])
        # The /usr/bin/chromium package can exit in ZygoteHostImpl on Ubuntu 24.04.
        browser = shutil.which("google-chrome")
    if not browser:
        raise RuntimeError("The backend suite requires a real Edge or Google Chrome installation")
    print(f"Checking headless browser: {browser}", flush=True)
    page, errors = asyncio.run(probe_document(browser, "data:text/html;charset=utf-8," + quote(_BROWSER_CHECK)))
    if errors or "<title>rj-ready</title>" not in page:
        raise RuntimeError(f"Browser failed to run the test page: {errors or page[:200]}")
    with env_file.open("a", encoding="utf8", newline="\n") as env:
        print(f"RUOJING_BROWSER={browser}", file=env)
        print(f"RJ_PYTEST_TEMP={root / 'rjpt'}", file=env)
        if os.name == "nt":
            print(f"RUOJING_HOME={root / 'rjhome'}", file=env)


if __name__ == "__main__":
    main()
