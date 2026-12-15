"""Package independent captures and fingerprinted, standalone copies of the measured games."""
import argparse
import asyncio
import hashlib
import io
import json
import re
import shutil
import sys
from pathlib import Path
import zipfile

from PIL import Image

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from replay import CASES, DATA, SCHEDULE, VIEWPORTS, evidence_for, read, sha, source, source_revision
from judge import ARMS, SPEC
from analyze import checks, score, targets, value
from ruojing.engines.web_bundle import bundle_html, bundled_node, esbuild_module, BUNDLE_SUFFIXES

PRIVATE = re.compile(rb"(?i)(?:sk-[a-zA-Z0-9_-]{14,}|RJ_TEST_|\.env\.rj|file:///|api[_-]?key|[A-Za-z]:[\\/]Users[\\/]|prj_[0-9a-f]{12}|run_[0-9a-f]{12})")
CSP = ('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
       "style-src 'unsafe-inline'; script-src 'unsafe-inline'; connect-src data: blob:; "
       "img-src data: blob:; media-src data: blob:; font-src data: blob:; worker-src blob:; "
       "base-uri 'none'; form-action 'none'; object-src 'none'" + '">')
FILES = ("index.html", "room.css", "room.js")
TITLE = "同题试玩室"
SOURCES = {"mind": "若境", "codex": "Codex 源码版", "free": "若境 · 无开工美术建议", "guided": "若境 · 有开工美术建议",
           "self": "首玩后 · 自主判断", "notes": "首玩后 · 有美术建议"}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def place(out, relative, raw):
    file = out / relative
    if not file.resolve().is_relative_to(out.resolve()):
        raise ValueError("invalid output")
    file.parent.mkdir(parents=True, exist_ok=True)
    if file.suffix not in {".webp", ".png", ".jpg"} and PRIVATE.search(raw):
        raise ValueError("non-public text in " + relative)
    if not file.exists() or sha(file) != digest(raw):
        file.write_bytes(raw)
    return digest(raw)


async def build_game(game, out, cache, revision):
    # This allowlist does not include any project history, conversations or configuration.
    inputs = {f.relative_to(game).as_posix(): f.read_bytes() for f in game.rglob("*") if
              f.is_file() and f.resolve().is_relative_to(game.resolve()) and not f.is_symlink()
              and f.suffix.lower() in BUNDLE_SUFFIXES and not any(p.startswith(".") for p in f.relative_to(game).parts)
              and (f.suffix.lower() != ".json" or f.name not in
                   ("game-design.json", "game-assets.json", "playthrough.json", "acceptance.json"))}
    for key, contents in inputs.items():
        if PRIVATE.search(contents):
            raise ValueError("non-public game input " + key)
    node = bundled_node() or shutil.which("node")
    assert node and esbuild_module(node)
    files = [Path(sys.modules[bundle_html.__module__].__file__)]
    files.append(files[0].parent / "scripts/web_bundle.cjs")
    ticket = digest((revision + CSP + sha(Path(__file__)) + "".join(map(sha, files))).encode())
    entry = cache / (ticket + ".html")
    if entry.exists() and entry.with_suffix(".sha").is_file():
        raw = entry.read_bytes()
        assert entry.with_suffix(".sha").read_text("ascii") == digest(raw)
    else:
        text, _ = await bundle_html("index.html", inputs, node, esbuild_module(node))
        match = re.search(r"<head(?:\s[^>]*)?>", text, re.I) or re.search(r"<html(?:\s[^>]*)?>", text, re.I)
        if not match:
            raise ValueError("missing document root")
        raw = (text[:match.end()] + '<meta charset="UTF-8">' + CSP + text[match.end():]).encode()
        cache.mkdir(exist_ok=True, parents=True)
        entry.write_bytes(raw)
        entry.with_suffix(".sha").write_text(digest(raw), encoding="ascii")
    assert source_revision(game) == revision and CSP.encode() in raw
    name = "games/" + digest(raw)[:24] + ".html"
    return name, place(out, name, raw)


def captures(folder, row, width, out, labels, cache, original):
    device, height = VIEWPORTS[width]
    item, base = evidence_for(folder / "proof" / f"{width}-0")
    receipt = item["attempts"][item["measured"]]
    assert receipt["report_sha"] == row["routes"][f"{width}-0"]["sha"]
    assert item["revision"] == row["revision"]
    photos, audit = [], []
    for label in labels:
        shot = receipt["frames"].get(label)
        if not shot:
            photos.append(None)
            continue
        parent = base / str(item["measured"])
        file = parent / shot["file"]
        assert file.resolve().parent == parent.resolve() and sha(file) == shot["sha256"]
        if original:
            with Image.open(file) as image:
                assert image.size == (width, height) and image.format == "PNG"
                image.verify()
            dest = "media/" + shot["sha256"][:24] + ".png"
            photos.append(dest)
            audit.append(dict(width=width, label=label, original=shot["sha256"], file=dest,
                              sha=place(out, dest, file.read_bytes())))
            continue
        pocket = cache / ("frame-v1-" + shot["sha256"] + ".webp")
        if not pocket.exists():
            with Image.open(file) as image:
                assert image.size == (width, height)
                buffer = io.BytesIO()
                image.convert("RGB").save(buffer, "WEBP", quality=93, method=4)
                pocket.parent.mkdir(exist_ok=True, parents=True)
                pocket.write_bytes(buffer.getvalue())
        data = pocket.read_bytes()
        dest = "media/" + digest(data)[:24] + ".webp"
        photos.append(dest)
        audit.append(dict(width=width, label=label, original=shot["sha256"], file=dest, sha=place(out, dest, data)))
    return photos, audit


async def card(root, name, arm, pair, labels, out, cache, original):
    folder = root / arm / name
    row = pair[arm]
    game = source(folder, arm, name)
    assert source_revision(game) == row["revision"]
    link, checksum = await build_game(game, out, cache, row["revision"])
    frames, log = {}, []
    for width in VIEWPORTS:
        photos, copies = captures(folder, row, width, out, labels, cache, original)
        frames[width] = photos
        log.extend(copies)
    scores = [score(v, arm) for v in pair["votes"]]
    details = dict(source=SOURCES[arm],
                   status=("已通过 11 项检查" if arm != "codex" else "正常结束") if row["provider_complete"] else
                   {"interrupted": "运行环境中断", "incomplete": "制作未完成", "paused": "已暂停"}.get(
                       row["status"], "任务受阻" if row["blocked"] else "未完成"),
                   starter=row.get("starter"), seconds=row["seconds"], tokens=value(row, "tokens"),
                   scores=scores, counts={w: sum(r["passed"] for k, r in row["routes"].items() if k.startswith(str(w)+"-"))
                                          for w in VIEWPORTS},
                   total=len(targets(name)) // 3)
    if "new_usage" in row:
        details.update(tokens=sum(row["new_usage"].values()) if row["usage_complete"] else None,
                       requests=row["new_requests"])
    return (dict(id=checksum[:24], frames=frames, file=link, reveal=details),
            dict(name=name, arm=arm, revision=row["revision"], entry=link, sha=checksum, frames=log))


def whole_files(folder):
    return {p.relative_to(folder).as_posix(): sha(p) for p in sorted(folder.rglob("*")) if p.is_file()}


def verify(out, evidence):
    manifest = read(out / "receipts.json")
    expected = {"receipts.json", "games.js", *FILES}
    assert manifest["input"] == sha(evidence)
    actual = whole_files(out)
    for file in manifest.get("views", []):
        expected.add(file)
    for file in ("games.js", *FILES, *manifest.get("views", [])):
        assert actual[file] == manifest["room"][file]
    for frame in manifest.get("shared", []):
        expected.add(frame["file"])
        assert actual[frame["file"]] == frame["sha"]
    for row in manifest["games"]:
        expected.add(row["entry"])
        assert actual[row["entry"]] == row["sha"]
        for image in row["frames"]:
            expected.add(image["file"])
            assert actual[image["file"]] == image["sha"]
    assert expected == set(actual), sorted(set(actual) - expected)[:4]
    print("verified", len(actual), "files", len(manifest["games"]), "games", flush=True)
    return actual


async def build(args, *, arms=ARMS, validate=checks, study="paired-games-20261214", shared_frames=None,
                reference_root=None):
    data = read(args.evidence)
    validate(data, args.partial)
    cards, programs, shared = [], [], []
    for name in SCHEDULE:
        pair = data["trials"].get(name, {})
        required = (*arms, "codex") if reference_root else arms
        if not all(a in pair and set(pair[a].get("routes", {})) == targets(name) for a in required):
            if not args.partial:
                raise ValueError("missing evidence " + name)
            continue
        case = CASES[name[:-1]]
        timed = "times" in case
        labels = SPEC["timed_labels" if timed else "labels"]
        stages = ["开场", "操作", "结算"] if timed else ["开场", "局内", "操作", "结算"]
        entries = []
        for arm in arms:
            try:
                info, audit = await card(args.root, name, arm, pair, labels, args.out, args.cache, args.original)
            except Exception:
                print("failed to package", name, arm, flush=True)
                raise
            programs.append(audit)
            if reference_root:
                info["arm"] = arm
            entries.append(info)
        cards.append(dict(key=name, title=case["title"], round=int(name[-1]), text=case["task"],
                          labels=stages, works=sorted(entries, key=lambda item: item["id"])))
        if shared_frames:
            frames = shared_frames(name, args.out)
            shared.extend(frames)
            cards[-1]["draft"] = [f["file"] for f in frames]
        if reference_root:
            reference, audit = await card(reference_root, name, "codex", pair, labels, args.out, args.cache, args.original)
            programs.append(audit)
            cards[-1]["reference"] = reference
            assert len({item["id"] for item in [*entries, reference]}) == 3
        print("packaged", name, flush=True)
    assert cards
    if not args.partial:
        assert len(cards) == len(SCHEDULE)
    records = {file: place(args.out, file, (HERE / "room" / file).read_bytes()) for file in FILES}
    payload = json.dumps(cards, ensure_ascii=False, separators=(",", ":"), allow_nan=False).replace("<", "\\u003c")
    records["games.js"] = place(args.out, "games.js", (
        "window.studyId = " + json.dumps(study) + ";\nwindow.studies = " + payload + ";\n").encode())
    album = dict(title=TITLE, study=study, input=sha(args.evidence), room=records, games=programs)
    if reference_root:
        album["views"] = []
        for arm in arms:
            page = f"codex-{arm}.html"
            html = (HERE / "room/index.html").read_text("utf8")
            variant = html.replace('<html lang="zh-CN">', f'<html lang="zh-CN" data-against="{arm}">')
            assert variant != html
            records[page] = place(args.out, page, variant.encode())
            album["views"].append(page)
    if shared:
        album["shared"] = shared
    place(args.out, "receipts.json", (json.dumps(album, ensure_ascii=False, indent=2) + "\n").encode())
    return verify(args.out, args.evidence)


def main(*, root=DATA, study="paired-games-20261214", book=HERE, arms=ARMS, validate=checks):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=root)
    parser.add_argument("--evidence", type=Path, default=book / "evidence.json")
    parser.add_argument("--out", type=Path, default=root / "release")
    parser.add_argument("--cache", type=Path, default=root / "room-cache")
    parser.add_argument("--original", action="store_true", help="Pack the exact archived PNGs without any conversion")
    parser.add_argument("--partial", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--archive", type=Path)
    options = parser.parse_args()
    files = verify(options.out, options.evidence) if options.verify else asyncio.run(
        build(options, arms=arms, validate=validate, study=study))
    if options.archive:
        with zipfile.ZipFile(options.archive, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for name in files:
                bundle.write(options.out / name, name)
        with zipfile.ZipFile(options.archive, "r") as bundle:
            assert {name: digest(bundle.read(name)) for name in bundle.namelist()} == files
        print("verified zip", options.archive.stat().st_size, sha(options.archive))


if __name__ == "__main__":
    main()
