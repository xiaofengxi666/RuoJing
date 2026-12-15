"""Build a local blind playable gallery, including the shared original mobile frames."""
import argparse
import asyncio
import json
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from report import ROOT, SPEC, ARMS, collect
import gallery
from replay import read, sha


def shared(name, output):
    folder = ROOT / "live/self" / name
    result = read(folder / "generation.json")
    run = read(folder / result["run_file"])
    diag = run["tasks"][0]["diagnostics"]["mind_preview"]
    preview = folder / "home/projects" / result["project_id"] / "runtime/playtests" / diag["evidence_id"]
    report = read(preview / "report.json")
    frames = []
    assert report["evidence_scope"] == "choice_preview" and report["archived_preview"]
    for index, shot in enumerate(report["screenshots"]):
        assert (shot["width"], shot["height"]) == (320, 568)
        source = preview / shot["file"]
        assert source.resolve().parent == preview.resolve() and sha(source) == shot["sha256"]
        dest = "media/" + shot["sha256"][:24] + ".png"
        frames.append(dict(name=name, index=index, file=dest, sha=gallery.place(output, dest, source.read_bytes())))
    assert sorted(f["sha"] for f in frames) == sorted(read(folder / "input.json")["common"]["images"])
    return frames


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--partial", action="store_true")
    opts = parser.parse_args()
    results = collect(opts.partial)
    path = ROOT / ("rolling.json" if opts.partial else "evidence.json")
    path.write_text(json.dumps(results, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    options = SimpleNamespace(root=ROOT / "live", out=ROOT / ("preview" if opts.partial else "room"),
                              partial=True, original=True, evidence=path, cache=ROOT / "bundle-cache")

    def verify(data, _partial):
        assert data == results and data["study"] == HERE.name

    files = asyncio.run(gallery.build(options, arms=ARMS, validate=verify, study=HERE.name, shared_frames=shared,
                                      reference_root=ROOT / "reference"))
    if opts.partial:
        return
    manifest = read(options.out / "receipts.json")
    assert len(manifest["games"]) == len(SPEC["order"]) + len(SPEC["cases"])
    assert len(manifest["shared"]) == len(SPEC["cases"]) * 3
    archive = ROOT / "GameMind-preview.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for name in files:
            bundle.write(options.out / name, name)
    with zipfile.ZipFile(archive, "r") as bundle:
        assert {name: gallery.digest(bundle.read(name)) for name in bundle.namelist()} == files
    print("verified archive", archive.stat().st_size, sha(archive))


if __name__ == "__main__":
    main()
