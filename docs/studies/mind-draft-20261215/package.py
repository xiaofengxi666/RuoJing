"""Publish only standalone games, original PNGs, and the local comparison. No project metadata."""
import asyncio
import json
from pathlib import Path
import sys
import zipfile

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from verify import CHECK, DATA, ROOM, LIVE, LABELS, SOURCES, artifact, evidence, gallery, replay

TITLES = {"old": "若境 · 上一版", "codex": "Codex 源码版", "draft": "若境 · 自主起稿", "new": "若境 · 新交付版"}
CACHE = DATA / "bundle-cache"
STYLE = {"old": "#526b82", "codex": "#126565", "new": "#ba4429", "draft": "#526b82"}


def montage(data, arms, width, name):
    w = width if width < 1440 else 768
    h = round(w * replay.VIEWPORTS[width][1] / width)
    sep = 15
    header = 68
    sheet = Image.new("RGB", (len(arms)*(w+sep)+sep, h+header+sep), "#f3f3ec")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype("C:/Windows/Fonts/msyhbd.ttc", 24)
    for index, arm in enumerate(arms):
        x = sep + index*(w+sep)
        draw.rounded_rectangle((x, 26, x+9, 46), 4, fill=STYLE[arm])
        draw.text((x+20, 34), TITLES[arm], anchor="lm", fill="#142f49", font=font)
        frame = ROOM / data[arm]["photos"][width][1]
        with Image.open(frame) as im:
            sheet.paste(im.convert("RGB").resize((w, h), Image.Resampling.LANCZOS), (x, header))
    sheet.save(DATA / name, optimize=True)


async def main():
    meta, included = {}, set()
    for arm in SOURCES:
        row = evidence(arm)
        assert row["passed"] == 6
        if arm == "new":
            g = replay.read(LIVE / "generation.json")
            run = replay.read(LIVE / g["run_file"])
            assert g["status"] == "completed" and len(run["quality_results"]) == 11
            assert all(x["status"] == "passed" and x["revision"] == row["revision"] for x in run["quality_results"])
            assert g["requests"] == 20 and sum(g["usage"].values()) == 370534
        source, sha = await gallery.build_game(artifact(arm), CACHE, CACHE / "compiled", row["revision"])
        game = "games/" + arm + ".html"
        assert gallery.place(ROOM, game, (CACHE / source).read_bytes()) == sha
        included.add(game)
        photos, digests = {}, []
        for w in replay.VIEWPORTS:
            paths, audit = gallery.captures(CHECK / arm, row, w, ROOM, LABELS, CACHE, True)
            assert all(paths)
            photos[w] = paths
            digests.extend(audit)
            included.update(paths)
        meta[arm] = dict(title=TITLES[arm], game=game, photos=photos)
        replay.save(CHECK / arm / "manifest.json", dict(package=sha, frames=digests, revision=row["revision"]))
        print(arm, len(digests), "shots", game, sha[:12], flush=True)
    for width in (390, 1440):
        montage(meta, ("old", "codex", "new"), width, f"cloud-{width}.png")
        montage(meta, ("draft", "new"), width, f"stages-{width}.png")
    template = (HERE / "room.html").read_text("utf8")
    assert template.count("__VERSIONS__") == 1
    page = template.replace("__VERSIONS__", json.dumps(meta, ensure_ascii=False, separators=(",", ":")))
    gallery.place(ROOM, "index.html", page.encode())
    included.add("index.html")
    archive = DATA / "CloudPost.zip"
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=7) as z:
        for file in sorted(included):
            path = ROOM / file
            assert path.resolve().is_relative_to(ROOM.resolve()) and not path.is_symlink()
            z.write(path, "CloudPost/" + file)
    with zipfile.ZipFile(archive) as z:
        assert z.testzip() is None and len(z.namelist()) == len(included)
    print(len(included), "files", archive.stat().st_size, "bytes")


if __name__ == "__main__":
    asyncio.run(main())
