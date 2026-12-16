"""Offline migration experiment. The archived games and scoring code stay read-only."""
import argparse
import asyncio
from collections import Counter
from difflib import ndiff
import json
from pathlib import Path
import shutil
import sys
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
import choices
from choices import ARCHIVE, GAMES, ROOT, WIDTHS, read, save, source, source_revision

VENDOR = ROOT / "core/ruojing/engines/vendor"
KIT = ("ruojing-bootstrap.js", "ruojing-synth.js", "ruojing-coplay.js")
# Calls are inserted at the original decision, not derived from observed outcomes.
# In the mail game the disabled button already blocks deliveries at zero fuel.
# Keep that constraint even if a hypothetical rule selects a different action.
EDITS = {
    "snow1": ("{tuning,audio}", "'warm','温室保温',['温度高于零']",
              "if(temperature<=0)phase='frozen'", "if(!rjDecision(temperature>0))phase='frozen'"),
    "tram1": ("{audio,tuning}", "'pick','收集碎片',['轨道与目标相同']",
              "ok=i===route[history.length]", "ok=rjDecision(i===route[history.length])"),
    "pond1": ("o", "'land','落点安全',['石面完整']",
              "phase=broken(pos)?'lost'", "phase=!rjDecision(!broken(pos))?'lost'"),
    "cloud2": ("{audio,tuning}", "'post','送达信件',['选择投递']",
               "let v=id==='k1'?letters[log.length]:0",
               "let v=rjDecision(id==='k1')&&fuel>0?letters[log.length]:0"),
}


def original(name):
    game = source(ARCHIVE / "mind" / name, "mind", name)
    assert game and game.is_dir()
    return game


def adapt(name, destination):
    game = original(name)
    before = source_revision(game)
    shutil.copytree(game, destination)
    for module in KIT:
        shutil.copyfile(VENDOR / module, destination / "vendor" / module)
    file = destination / "src/main.js"
    code = file.read_bytes().decode("utf-8")
    args, spec, old, new = EDITS[name]
    init = "async init(" + args + "){"
    assert code.count(init) == code.count(old) == 1 and "rjDecision" not in code
    new_init = init if args == "o" else init.replace(args, args[:-1] + ",rule}")
    declare = "o.rule" if args == "o" else "rule"
    declaration = new_init + "rjDecision=" + declare + "(" + spec + ",'src/main.js');"
    code = "let rjDecision;\n" + code.replace(init, declaration).replace(old, new)
    file.write_bytes(code.encode("utf-8"))
    assert source_revision(game) == before
    return dict(original=before, copy=source_revision(destination))


def copies(folder):
    return {name: folder / name for name in GAMES}


async def export_single(game, destination, revision):
    from ruojing.engines.web_bundle import BUNDLE_SUFFIXES, LICENSE_NAMES, bundle_html, esbuild_module
    node = shutil.which("node")
    compiler = esbuild_module(node) if node else None
    if not compiler:
        raise RuntimeError("Requires Node.js and web's pinned esbuild")
    assert source_revision(game) == revision["copy"]
    files = {p.relative_to(game).as_posix(): p.read_bytes() for p in game.rglob("*")
             if p.is_file() and (p.suffix.lower() in BUNDLE_SUFFIXES or p.name.lower() in LICENSE_NAMES)}
    html, report = await bundle_html("index.html", files, node, compiler)
    assert all("vendor/" + name in report["inputs"] for name in KIT)
    destination.mkdir()
    entry = destination / "index.html"
    entry.write_bytes(html.encode("utf-8"))
    return dict(original=revision["original"], project=revision["copy"], copy=source_revision(destination),
                html_sha256=choices.sha(entry), bytes=entry.stat().st_size)


def compare_rows(project, bundled):
    # Outcome scoring is independent of transient text. Still disclose any
    # visible-text drift, and require the same actions and ending controls.
    def rows(file):
        return list(map(json.loads, file.read_bytes().splitlines()))[1:-1]

    changed, lines = 0, Counter()
    for a, b in zip(rows(project), rows(bundled), strict=True):
        left, right = a.pop("text"), b.pop("text")
        assert a == b
        if left != right:
            changed += 1
            lines.update(line for line in ndiff(left.splitlines(), right.splitlines()) if line[0] in "+-")
    if changed:
        print(bundled.name, changed, "different text readings", dict(lines))


async def main():
    if not __debug__:
        raise RuntimeError("Assertions required")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--run", action="store_true")
    parser.add_argument("--reuse", type=Path, help="Reuse completed logs only when the copy's digest matches")
    parser.add_argument("--bundle-from", type=Path, help="Run the same routes on single-file exports of a verified study")
    args = parser.parse_args()
    folder = args.out.resolve()
    games = copies(folder)
    arm_name = "standalone" if args.bundle_from else "kit"
    if args.bundle_from:
        reference = read(args.bundle_from / "summary.json")
    if args.run:
        folder.mkdir(parents=True, exist_ok=False)
        if args.bundle_from:
            builds = {name: await export_single(args.bundle_from / name, game, reference["revisions"][name])
                      for name, game in games.items()}
        else:
            builds = {name: adapt(name, game) for name, game in games.items()}
        save(folder / "revisions.json", builds)
    revisions = read(folder / "revisions.json")

    def migrated(_folder, arm, name):
        assert arm == arm_name and source_revision(games[name]) == revisions[name]["copy"]
        if args.bundle_from:
            entry = games[name] / "index.html"
            assert list(games[name].iterdir()) == [entry] and choices.sha(entry) == revisions[name]["html_sha256"]
            assert entry.stat().st_size == revisions[name]["bytes"]
            assert revisions[name]["project"] == reference["revisions"][name]["copy"] == source_revision(args.bundle_from / name)
        return games[name]

    # Only redirect the input directory for the existing independent check.
    # Retain its route generator, viewport checks, visible text scorer and audit.
    with patch.object(choices, "source", migrated), patch.object(choices, "ARMS", (arm_name,)):
        if args.run:
            for name in GAMES:
                for width in WIDTHS:
                    if args.reuse:
                        prior = args.reuse / f"{name}-{arm_name}-{width}.jsonl"
                        if prior.is_file() and read(args.reuse / "revisions.json")[name] == revisions[name]:
                            lines = prior.read_bytes().splitlines()
                            if lines and lines[-1].startswith(b'{"restarted": true,'):
                                shutil.copyfile(prior, folder / prior.name)
                                continue
                    await choices.sweep(name, arm_name, width, folder)
        results = choices.audit(folder)
    for name, item in results.items():
        assert source_revision(original(name)) == revisions[name]["original"]
        assert all(not row["failed"] for row in item["results"].values())
        if args.bundle_from:
            prior = reference["games"][name]
            assert item["expected"] == prior["expected"] and item["routes"] == prior["routes"]
            for width in WIDTHS:
                row = prior["results"][f"kit-{width}"]
                assert row["passed"] == item["routes"] and not row["failed"]
                log = args.bundle_from / f"{name}-kit-{width}.jsonl"
                assert row["sha"] == choices.sha(log)
                compare_rows(log, folder / f"{name}-{arm_name}-{width}.jsonl")
        print(name, item["routes"], "routes x", len(WIDTHS))
    report = dict(revisions=revisions, games=results)
    if args.run:
        save(folder / "summary.json", report)
    else:
        assert read(folder / "summary.json") == report


if __name__ == "__main__":
    asyncio.run(main())
