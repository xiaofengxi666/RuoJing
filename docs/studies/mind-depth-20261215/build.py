"""Build an independent, local playable version. Never modify the generated project."""
import asyncio
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-scene-20261215"))
from validate_new import ROOT, generated, replay, gallery, ready, paths, perform, PlayStep, probe_page
from ruojing.playtesting import OBSERVE

OUT = ROOT / ".validation/gm23"
ROOM = OUT / "room"


async def build():
    src, record, _ = generated()
    assert record["final_revision"].startswith("c232dc334989")
    # Include only the files actually used by this game, no old test contracts or history.
    files = {p.relative_to(HERE / "game"): p.read_bytes() for p in (HERE / "game").rglob("*") if p.is_file()}
    for path in ("vendor/ruojing-bootstrap.js", "vendor/ruojing-synth.js", "vendor/ruojing-production.js"):
        files[Path(path)] = (src / path).read_bytes()
    game = OUT / "source"
    for path, data in files.items():
        gallery.place(game, path.as_posix(), data)
    assert set(files) == {p.relative_to(game) for p in game.rglob("*") if p.is_file()}
    revision = replay.source_revision(game)
    dest, sha = await gallery.build_game(game, OUT/"public", OUT/"cache", revision)
    assert gallery.place(ROOM, "index.html", (OUT/"public"/dest).read_bytes()) == sha
    assert replay.source_revision(src) == record["final_revision"]
    print("Offline game",sha[:14],flush=True)
    return sha


if __name__ == "__main__":
    asyncio.run(build())
