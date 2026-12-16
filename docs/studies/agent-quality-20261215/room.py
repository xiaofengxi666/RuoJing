"""Reuse the project's offline blind room with paired high-build fingerprints."""
import argparse
import asyncio
import base64
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
import play
from replay import ROOT, save
from gallery import build_game, place


async def offline_copy(game, out, cache, revision):
    link, checksum = await build_game(game, out, cache, revision)
    if game == play.ARCHIVE / "codex/tram1/game":
        # Dynamic new Image().src assignments survive the standard HTML bundler.
        # Change only the standalone copy and use exactly the original SVG bytes.
        data = play.checked(out / link, checksum)
        assert data.count(b".src='leaf.svg'") == 3
        uri = b"data:image/svg+xml;base64," + base64.b64encode((game / "leaf.svg").read_bytes())
        data = data.replace(b".src='leaf.svg'", b".src='" + uri + b"'")
        link = "games/" + play.digest(data)[:24] + ".html"
        checksum = place(out, link, data)
    return link, checksum


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--pack", action="store_true")
    mode.add_argument("--touch", action="store_true")
    args = parser.parse_args()
    play.ARCHIVE = ROOT / ".validation/rq02"
    original = HERE / "evidence.json"
    data = play.read(original)
    play.EVIDENCE = args.out.parent / "room-source.json"
    cases = {}
    for name in play.SAMPLES:
        for side in play.ARMS:
            path = play.ARCHIVE / side / name
            revision = play.source_revision(play.source(path, side, name))
            assert revision == data["trials"][name][side]["revision"]
        cases[name] = dict(revision=data["trials"][name]["mind"]["revision"])
    fixed = dict(input=play.sha(original), cases=cases)
    if args.pack:
        if args.out.exists() or play.EVIDENCE.exists():
            raise FileExistsError("Choose a fresh study folder")
        save(play.EVIDENCE, fixed)
        play.build_game = offline_copy
        await play.pack(args.out)
    else:
        assert play.read(play.EVIDENCE) == fixed
        await play.verify(args.out, args.touch)


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("Enable assertions")
    asyncio.run(main())
