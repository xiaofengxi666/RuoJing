"""Verify the offline study against the browser traces and all planned layouts."""
import argparse
import asyncio
import base64
from itertools import product
import json
from pathlib import Path
import sys

from search import PAIRS, play

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "core"))
from ruojing.playtesting import probe_page

METHODS = ("single", "single_adaptive", "round_robin", "independent", "shared")
RECORDS = {"12-13-23": "main", "12-12-23": "recover", **{"-".join([p] * 3): p for p in PAIRS}}


async def check(args, width, height):
    async def setup(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=width, height=height, deviceScaleFactor=1, mobile=width < 600))

    evidence = json.loads((HERE / "evidence.json").read_bytes())
    async with probe_page(args.browser, (HERE / "index.html").as_uri(), local_only=True, prepare=setup) as page:
        for _ in range(100):
            if await page.evaluate("document.readyState==='complete' && document.querySelectorAll('article').length===3"):
                break
            await asyncio.sleep(.05)
        else:
            raise RuntimeError(page.errors)
        shot = await page.send("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": True})
        (args.output / f"view-{width}.png").write_bytes(base64.b64decode(shot["data"]))
        for goal, info in evidence["goals"].items():
            shown = await page.evaluate(f"""(()=>{{
              document.querySelector('[data-goal="{goal}"]').click();
              return [document.querySelector('#verdict small').textContent,
                  Array.from(document.querySelectorAll('td:last-child'),td=>td.textContent),
                  document.documentElement.scrollWidth<=innerWidth,
                  document.querySelector('.recommend h3')?.firstChild.textContent || ''];
            }})()""")
            assert f'{info["legal"]} / 1,440' in shown[0] and shown[2]
            assert shown[3] == {"switch":"调整波次","perfect":"原版","keep_opening":""}[goal]
            for i, key in enumerate(METHODS):
                costs = [row[key]["checks"] for row in info["comparisons"]]
                assert shown[1][i] == " – ".join(map(str, sorted({min(costs), max(costs)})))
        for plan in product(PAIRS, repeat=3):
            name = "-".join(plan)
            shown = await page.evaluate(f"""(()=>{{
                const r='{name}'.split('-');
                const pickers=document.querySelectorAll('select');
                pickers.forEach((s,i)=>s.value=r[i]);
                pickers[0].dispatchEvent(new Event('change'));
                return [document.documentElement.scrollWidth<=innerWidth,
                    document.querySelector('#source').textContent.includes('Edge'),
                    ...Array.from(document.querySelectorAll('article'),a=>[
                      a.querySelector('.score').classList.contains('good'),
                      a.querySelector('em').textContent,
                      a.querySelector('.plot').getAttribute('aria-label'),
                      a.querySelectorAll('.tiles .win').length,
                      a.querySelector('.selected').classList.contains('win')])];
            }})()""")
            assert shown[:2] == [True, name in RECORDS]
            for row, spec in zip(shown[2:], evidence["variants"].values(), strict=True):
                trace = play(spec["waves"], plan, spec["shield"])
                if name in RECORDS:
                    which = "stock" if RECORDS[name] == "main" else "extra"
                    for pages in spec["pages"].values():
                        assert trace == pages[which]["traces"][RECORDS[name]]
                won = name in spec["wins"]
                values = [spec["shield"], *(s["shield"] for s in trace)]
                assert row == [won, f'引流 {trace[-1]["diverted"]}', "屏障依次为 " + "、".join(map(str, values)),
                               len(spec["wins"]), won], (row, name)
        for i, route in enumerate(("13-13-13", "12-13-23", "12-12-23")):
            result = await page.evaluate(f"""(()=>{{
                document.querySelectorAll('[data-route]')[{i}].click();
                return Array.from(document.querySelectorAll('select'),s=>s.value).join('-');
            }})()""")
            assert result == route
        assert not page.errors and not page.blocked
        print(width, "3 goals and 81 outcomes verified")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", default="C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=False)
    for width, height in ((1366, 960), (768, 1024), (390, 844)):
        await check(args, width, height)


if __name__ == "__main__":
    asyncio.run(main())
