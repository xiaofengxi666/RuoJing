"""Independent real-time input sweep of the frozen games. No project APIs or edits."""
import argparse
import asyncio
from collections import Counter
from itertools import product
import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from replay import (CASES, DEFAULT_BROWSER, KEYS, ROOT, VIEWPORTS, read, save, sha, source,
                    source_revision, visible_outcome)
from ruojing.playtesting import CONTROL_STATUS, PlayStep, game_server, perform, probe_page

ARCHIVE = ROOT / ".validation/rq01"
GAMES = ("snow1", "cloud2", "pond1", "tram1")
ARMS = ("mind", "codex")
WIDTHS = (1440, 390)


def snow(prefix="", temperature=3):
    if temperature <= 0:
        yield prefix, "温室结冰"
    elif len(prefix) == 4:
        yield prefix, f"观测{prefix.count('2')}次"
    else:
        drop = (1, 3, 1, 2)[len(prefix)]
        for key in "12":
            yield from snow(prefix + key, temperature + (2 if key == "1" else 0) - drop)


def post(prefix="", fuel=1, total=0):
    if len(prefix) == 5:
        yield prefix, f"送达{total}封"
        return
    if fuel:
        yield from post(prefix + "1", fuel - 1, total + (1, 5, 2, 4, 1)[len(prefix)])
    yield from post(prefix + "2", min(2, fuel + 1), total)


def pond(prefix="", path=(0,)):
    if path[-1] in (2, 5, 7):
        yield prefix, "莲池彼岸" if path[-1] == 7 else "跌进荷塘"
        return
    for key in "12":
        to = path[-1] + int(key)
        if to <= 7:
            yield from pond(prefix + key, (*path, to))
    if len(path) > 1 and "Z" not in prefix:
        yield from pond(prefix + "Z", path[:-1])


def routes(name):
    if name == "tram1":
        cases = {"".join(seq): "收集%d片" % sum(k == t for k, t in zip(seq, "21332", strict=True))
                 for seq in product("123", repeat=5)}
        assert len(cases) == 243
    elif name == "pond1":
        cases = dict(pond())
        cases["1212ZZZZ12121"] = "莲池彼岸"
    elif name == "cloud2":
        cases = dict(post())
        assert len(cases) == 19 and cases["21211"] == "送达10封"
    else:
        assert name == "snow1"
        cases = dict(snow())
    for keys, goal in CASES[name[:-1]]["paths"]:
        assert cases[keys] == goal
    return cases


SCAN = """(() => {
    const ready = id => {
        const b=document.getElementById(id);
        return !!b && (""" + CONTROL_STATUS + """)(b).interactable;
    };
    return {start:ready('start'), replay:ready('replay'), action:ready('k1')||ready('k2'),
            text:document.body?.innerText?.slice(0,2000)};
})()"""


async def wait_state(page, target):
    for _ in range(50):
        item = await page.evaluate(SCAN)
        if item[target] and not any(item[k] for k in ("start", "action", "replay") if k != target):
            return item
        await asyncio.sleep(.05)
    raise AssertionError((target, item, page.errors[:2]))


async def enter(page, key, width):
    code, selector = KEYS[key]
    action = dict(action="key", key=code) if width == 1440 else dict(action="touch", selector="#" + selector)
    trace = {}
    blocked = await perform(page, PlayStep(**action, label=selector, duration_ms=55), trace=trace)
    assert not blocked
    if width != 1440:
        x, y = trace["input_point"]
        assert 0 <= x < width and 0 <= y < VIEWPORTS[width][1]


def score(name, keys, goal, row):
    assert row["keys"] == keys and row["played"] == len(keys) and row["replay"] and not row["action"]
    spec = CASES[name[:-1]]
    # The old pair only covered two results. Retain conflicting labels and add this result to the vocabulary.
    spec = dict(spec, paths=[*spec["paths"], [keys, goal]])
    return visible_outcome(spec, {"text": row["text"]}, [goal]) == [goal]


async def sweep(name, arm, width, folder):
    game = source(ARCHIVE / arm / name, arm, name)
    revision = source_revision(game)
    cases = routes(name)
    device, height = VIEWPORTS[width]
    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                        deviceScaleFactor=1, mobile=device == "mobile"))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=device == "mobile", maxTouchPoints=1))
    file = folder / f"{name}-{arm}-{width}.jsonl"
    with game_server(game) as origin, file.open("x", encoding="utf8") as log:
        async with probe_page(str(DEFAULT_BROWSER), origin + "/index.html", local_only=True, prepare=prepare) as page:
            for _ in range(120):
                ready = await page.evaluate("document.readyState==='complete' && location.origin===" +
                    json.dumps(origin) + " && window.__ruojingReady!==false && document.fonts.status==='loaded'")
                if ready:
                    break
                await asyncio.sleep(.05)
            assert ready
            await wait_state(page, "start")
            # On mobile an oversize scene may enlarge innerWidth while the visible viewport remains unchanged.
            viewport = await page.evaluate("[visualViewport.width, visualViewport.height, visualViewport.scale]")
            assert viewport == [width, height, 1], (name, arm, width, viewport)
            print(json.dumps(dict(name=name, arm=arm, width=width, revision=revision, viewport=viewport)), file=log, flush=True)
            failures = []
            for index, (keys, goal) in enumerate(cases.items()):
                await enter(page, "R" if index else "S", width)
                await wait_state(page, "action")
                for pos, key in enumerate(keys):
                    await enter(page, key, width)
                    if pos < len(keys) - 1:
                        if name == "pond1":
                            await asyncio.sleep(.35)
                        await wait_state(page, "action")
                await wait_state(page, "replay")
                await asyncio.sleep(.30)
                end = await wait_state(page, "replay")
                row = dict(keys=keys, played=len(keys), **end)
                row["passed"] = score(name, keys, goal, row)
                print(json.dumps(row, ensure_ascii=False), file=log, flush=True)
                if not row["passed"]:
                    failures.append(keys)
                assert not page.errors and not page.blocked, (name, arm, keys, page.errors[:2], page.blocked[:2])
                if (index + 1) % 40 == 0:
                    print(name, arm, width, index + 1, "of", len(cases), "failed", len(failures), flush=True)
            await enter(page, "R", width)
            await wait_state(page, "action")
            assert not page.errors and not page.blocked and source_revision(game) == revision
            print(json.dumps(dict(restarted=True, count=len(cases), errors=[], blocked=[])), file=log, flush=True)
            print(name, arm, width, len(cases), "failed", failures[:8], flush=True)


def audit(folder):
    summary = {}
    for name in GAMES:
        expected = routes(name)
        checked = {}
        for arm in ARMS:
            game = source(ARCHIVE / arm / name, arm, name)
            for width in WIDTHS:
                file = folder / f"{name}-{arm}-{width}.jsonl"
                head, *rows, tail = map(json.loads, file.read_bytes().splitlines())
                assert head == dict(name=name, arm=arm, width=width, revision=source_revision(game),
                                    viewport=[width, VIEWPORTS[width][1], 1])
                assert tail == dict(restarted=True, count=len(expected), errors=[], blocked=[])
                failures = []
                for (keys, goal), row in zip(expected.items(), rows, strict=True):
                    assert row["passed"] == score(name, keys, goal, row)
                    if not row["passed"]:
                        failures.append(keys)
                checked[f"{arm}-{width}"] = dict(sha=sha(file), passed=len(rows)-len(failures), failed=failures)
        summary[name] = dict(routes=len(expected), expected=dict(Counter(expected.values())), results=checked)
    return summary


async def main():
    if not __debug__:
        raise RuntimeError("Assertions are required")
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--save", action="store_true")
    args = parser.parse_args()
    if args.run:
        args.out.mkdir(parents=True, exist_ok=False)
        for name, width, arm in product(GAMES, WIDTHS, ARMS):
            await sweep(name, arm, width, args.out)
    result = audit(args.out)
    if args.save:
        save(HERE / "choices.json", result)
    elif not args.run:
        assert result == read(HERE / "choices.json")
    for name, item in result.items():
        print(name, item["routes"], {k: v["passed"] for k,v in item["results"].items()})


if __name__ == "__main__":
    asyncio.run(main())
