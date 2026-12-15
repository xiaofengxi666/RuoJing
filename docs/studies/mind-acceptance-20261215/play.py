"""Build the player-only archive and verify packaged games and voting without saving ballots."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "mind-preview-20261214")]
from choices import ARCHIVE, ARMS, CASES, DEFAULT_BROWSER, VIEWPORTS, enter, score, wait_state
from audit import LABELS, SAMPLES
from blind import UI, checked, digest, tracked_game, write_package
from gallery import FILES, build_game, captures
from replay import evidence_for, read, sha, source, source_revision
from ruojing.playtesting import probe_page
from verify_blind import check

CONTROLS = {"snow1": "12", "tram1": "123", "pond1": "12", "cloud2": "12"}
EVIDENCE = HERE / "evidence.json"


async def pack(out):
    data = read(EVIDENCE)
    assert list(data["cases"]) == list(SAMPLES) == list(CONTROLS)
    cache = out.parent / "game-cache"
    files = {name: (UI / name).read_bytes() for name in FILES}
    mapping, cards = {}, []
    for name in SAMPLES:
        spec = CASES[name[:-1]]
        ids, entries = {}, []
        for arm in ARMS:
            folder = ARCHIVE / arm / name
            game = source(folder, arm, name)
            revision = source_revision(game)
            if arm == "mind":
                assert revision == data["cases"][name]["revision"]
            link, checksum = await build_game(game, cache, cache, revision)
            tracked = tracked_game(checked(cache / link, checksum), CONTROLS[name])
            identity = digest(tracked)[:24]
            dest = "games/" + identity + ".html"
            files[dest] = tracked
            ids[identity] = arm
            frames = {}
            for width in VIEWPORTS:
                key = f"{width}-0"
                receipt, _ = evidence_for(folder / "proof" / key)
                attempt = receipt["attempts"][receipt["measured"]]
                row = dict(revision=revision, routes={key: dict(sha=attempt["report_sha"])})
                photos, audit = captures(folder, row, width, cache, LABELS, cache, original=True)
                assert len(audit) == len(LABELS) and all(photos)
                for item in audit:
                    files[item["file"]] = checked(cache / item["file"], item["original"])
                frames[width] = photos
            entries.append(dict(id=identity, file=dest, frames=frames))
        assert len(ids) == 2
        mapping[name] = ids
        cards.append(dict(key=name, title=spec["title"], text=spec["task"], round=int(name[-1]),
                          labels=["开场", "局内", "操作", "结算", "再玩结算"],
                          works=sorted(entries, key=lambda entry: entry["id"])))
    result = write_package(out, list(ARMS), files, cards, mapping, sha(EVIDENCE))
    print(result["study"], out / "play.zip", result["archive"])


async def verify(out, touch):
    key = read(out / "key.json")
    room = out / "public"
    assert key["input"] == sha(EVIDENCE) and key["archive"] == sha(out / "play.zip")
    with zipfile.ZipFile(out / "play.zip") as bundle:
        assert set(bundle.namelist()) == {p.relative_to(room).as_posix() for p in room.rglob("*") if p.is_file()}
        assert all(bundle.read(n) == (room / n).read_bytes() for n in bundle.namelist())
    cards = json.loads((room / "games.js").read_bytes().split(b"window.studies = ")[1].rstrip(b";\n"))
    assert [card["key"] for card in cards] == list(SAMPLES)
    width = 390 if touch else 1440
    height = VIEWPORTS[width][1]
    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(width=width, height=height,
                        deviceScaleFactor=1, mobile=touch))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=touch, maxTouchPoints=1))
    for card in cards:
        name = card["key"]
        assert {item["id"] for item in card["works"]} == set(key["pairs"][name])
        for item in card["works"]:
            game = room / item["file"]
            assert sha(game)[:24] == item["id"]
            async with probe_page(str(DEFAULT_BROWSER), game.resolve().as_uri(), local_only=True, prepare=prepare) as page:
                await wait_state(page, "start")
                await asyncio.sleep(.45)
                for i, (keys, goal) in enumerate(CASES[name[:-1]]["paths"]):
                    await enter(page, "S" if not i else "R", width)
                    await wait_state(page, "action")
                    for k in keys:
                        await enter(page, k, width)
                        await asyncio.sleep(.35)
                    end = await wait_state(page, "replay")
                    assert score(name, keys, goal, dict(end, keys=keys, played=len(keys))), (name, keys, end)
                assert not page.errors and not page.blocked, (page.errors[:2], page.blocked[:2])
        print("verified offline", name, width, flush=True)
    await check(out, DEFAULT_BROWSER, touch, CONTROLS)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--pack", action="store_true")
    parser.add_argument("--touch", action="store_true")
    args = parser.parse_args()
    if not __debug__:
        raise RuntimeError("Assertions are required")
    asyncio.run(pack(args.out) if args.pack else verify(args.out, args.touch))
