"""Check the actual backend browser and prepare per-job paths on GitHub runners."""
import asyncio
import os
from pathlib import Path
import shutil

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.playtesting import probe_document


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
    page, errors = asyncio.run(probe_document(browser, "data:text/html,<script>document.title='rj-ready'</script>"))
    if errors or "<title>rj-ready</title>" not in page:
        raise RuntimeError(f"Browser failed to run the test page: {errors or page[:200]}")
    with env_file.open("a", encoding="utf8", newline="\n") as env:
        print(f"RUOJING_BROWSER={browser}", file=env)
        print(f"RJ_PYTEST_TEMP={root / 'rjpt'}", file=env)
        if os.name == "nt":
            print(f"RUOJING_HOME={root / 'rjhome'}", file=env)


if __name__ == "__main__":
    main()
