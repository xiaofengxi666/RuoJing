"""Build isolated original and candidate demos. Never use the candidates for blind comparison."""
import argparse
import asyncio
from pathlib import Path
import shutil
import sys
from zipfile import ZIP_DEFLATED, ZipFile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from gallery import build_game, place
from replay import read, save, sha, source, source_revision


def edit_cloud(copy):
    entry, style = copy / "src/main.js", copy / "style.css"
    js = entry.read_text("utf8")
    changes = [
        ('<div id="log"></div>',
         '<div id="log"></div><button id="recap" hidden type="button" aria-keyshortcuts="H">'
         '<strong></strong><small></small><span aria-hidden="true"></span></button>'),
        ("  show('end');", "  show('end'); showRecap(history, letters);"),
        ("'+'+letters[i]+' 封':'跳过'", "'+'+letters[i]+' 封':'未送'+letters[i]+'封'"),
        ("fuel<2?'补充 1 格燃料':'燃料已满'",
         "`放弃 ${letters[station]} 封 · ${fuel<2?'燃料 +1':'油已满'}`"),
    ]
    for old, new in changes:
        assert js.count(old) == 1
        js = js.replace(old, new)
    entry.write_text(js + "\n" + (HERE / "recap.js").read_text("utf8"), "utf8", newline="\n")
    style.write_bytes(style.read_bytes() + b"\n" + (HERE / "recap.css").read_bytes())


async def build(out, repaired):
    out.mkdir(exist_ok=False, parents=True)
    versions = read(HERE / "evidence.json")["trials"]
    sources = {}
    for name, code in (("cloud", "cloud2"), ("snow", "snow1")):
        game = source(ROOT / ".validation/rq02/mind" / code, "mind", code)
        initial = versions[code]["mind"]["revision"]
        assert source_revision(game) == initial
        candidate = repaired / "fixed" if name == "snow" else out / "cloud-study"
        if name == "cloud":
            shutil.copytree(game, candidate)
            edit_cloud(candidate)
        else:
            details = read(repaired / "summary.json")
            assert initial == details["archive"] and source_revision(candidate) == details["fixed"]
        for tag, root in ((name + "-original", game), (name, candidate)):
            revision = source_revision(root)
            allowed = {"src/main.js", "style.css"} if name == "cloud" else {"src/main.js"}
            def contents(directory):
                return {p.relative_to(directory).as_posix(): sha(p) for p in directory.rglob("*") if p.is_file()}
            before, after = contents(game), contents(candidate)
            assert before.keys() == after.keys() and {k for k in before if before[k] != after[k]} == allowed
            path, checksum = await build_game(root, out / "bundles", out / "cache", revision)
            public = out / "public"
            raw = (out / "bundles" / path).read_bytes()
            assert place(public, tag + ".html", raw) == checksum
            sources[tag] = dict(source=revision, html=checksum)
        assert source_revision(game) == initial

    place(public, "index.html", (HERE / "examples.html").read_bytes())
    with ZipFile(out / "examples.zip", "x", compression=ZIP_DEFLATED) as bundle:
        for path in sorted(public.glob("*.html")):
            bundle.write(path, arcname=path.name)
    with ZipFile(out / "examples.zip") as archive:
        assert set(archive.namelist()) == {"index.html", *(name + ".html" for name in sources)}
        for name in archive.namelist():
            assert archive.read(name) == (public / name).read_bytes()
    save(out / "manifest.json", dict(games=sources, zip_sha256=sha(out / "examples.zip")))
    print(out / "public/index.html", sha(out / "examples.zip"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path)
    parser.add_argument("--snow", type=Path, default=ROOT / ".validation/aq15/snow-repair-a")
    args = parser.parse_args()
    if not __debug__:
        parser.error("Enable assertions")
    asyncio.run(build(args.out, args.snow))
