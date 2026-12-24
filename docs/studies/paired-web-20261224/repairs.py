"""Post-hoc one-line fixes on disposable copies. Keep every frozen verdict intact."""
import argparse
import asyncio
import shutil
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from audit import verify
from pilot import EDGE, STUDY, WORK, check, read, save

EDITS = {
    "44": ("index.html", "id==='playing'&&id==='brake'", "phase==='playing'&&id==='brake'"),
    "45": ("style.css", 'body:not([data-phase="done"]) .choices', 'body:not([data-phase="playing"]) .choices'),
}


async def main(write):
    book = check()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.playtest_assets import source_revision
    from ruojing.web_quality_benchmark import source_hash
    if source_hash(WORK / "after") != book["sources"]["after"]:
        raise ValueError("Browser runner changed")
    rows = []
    for job in book["jobs"]:
        number = job["id"]
        if number not in EDITS:
            continue
        folder = WORK / "runs" / number
        gen = read(folder / "generation.json")
        original = folder / gen["game"]
        primary = read(folder / "audit.json")
        if (not original.resolve().is_relative_to(folder) or gen["case"] != job["case"]
                or gen["final"] != primary["revision"] or source_revision(original) != gen["final"]):
            raise ValueError("Unexpected final version")
        name, old, new = EDITS[number]
        with TemporaryDirectory(dir=WORK) as tmp:
            game = Path(tmp) / "game"
            shutil.copytree(original, game)
            path = game / name
            data = path.read_bytes()
            if data.count(old.encode()) != 1:
                raise ValueError("Expected exactly one condition")
            path.write_bytes(data.replace(old.encode(), new.encode()))
            revision = source_revision(game)
            repaired = await verify(str(EDGE), game, Path(tmp) / "out", job["case"], revision)
        if source_revision(original) != gen["final"] or revision == gen["final"]:
            raise ValueError("Unexpected revision")
        before = {k: v["ok"] for k, v in primary["routes"].items()}
        after = {k: v["ok"] for k, v in repaired["routes"].items()}
        if before.keys() != after.keys() or all(before.values()) or not all(after.values()):
            raise ValueError((number, repaired))
        rows.append(dict(id=number, case=job["case"], original=gen["final"], copy=revision,
                         file=name, old=old, new=new, before=before, after=after))
        print(number, job["case"], sum(before.values()), "->", sum(after.values()), "/", len(after))
    dest = STUDY / "repairs.json"
    if write and not dest.exists():
        save(dest, rows)
    if dest.exists() and read(dest) != rows:
        raise ValueError("Repair test results changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    asyncio.run(main(parser.parse_args().write))
