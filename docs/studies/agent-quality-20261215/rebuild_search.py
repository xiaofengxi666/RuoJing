"""Recheck four browser sweeps against one code snapshot, then publish a complete set."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]


def rebuild(args, out):
    # Load the requested package before the older replay helpers add the working tree to sys.path.
    sys.path[:0] = [str(args.code / "core"), str(HERE)]
    import ruojing
    assert Path(ruojing.__file__).resolve().parent == args.code / "core/ruojing"
    import all_starts
    import decision_notes
    import publish
    import scorecard

    for name in scorecard.BOARDS:
        folder = args.work / (name + "-d")
        game = all_starts.board(name)
        if args.resume:
            asyncio.run(all_starts.sweep(game, folder, game.starts))
        missing = [f"{s}-{d}" for s in game.starts for d in all_starts.DEVICES
                   if not (folder / f"{s}-{d}" / "complete.json").is_file()]
        if missing:
            raise ValueError(f"{name} missing {len(missing)} pairs: {', '.join(missing)}")
        record = all_starts.aggregate(game, folder)
        audit = out / ("full-search.json" if name == "cloud" else f"transfer-{name}.json")
        all_starts.save(audit, record)
        decision_notes.check(argparse.Namespace(game=name, work=folder, code=args.code, start=None,
                                                audit=audit, output=out / f"notes-{name}.json"))
    suite = out / "scorecard.json"
    suite.write_text(json.dumps(scorecard.aggregate(out), indent=2) + "\n", encoding="utf8", newline="\n")
    publish.search(out / "full-search.json", out, out / "notes-cloud.json", suite)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, default=ROOT / ".validation/aq15")
    parser.add_argument("--code", type=Path, help="Snapshot containing core/ruojing and web/src")
    parser.add_argument("--resume", action="store_true", help="Use Edge to finish missing pairs before checking")
    parser.add_argument("--output", type=Path, help="New directory. Without it, compare to the published files.")
    options = parser.parse_args()
    options.code = (options.code or options.work / "freeze-d").resolve()
    if not __debug__ or options.output and options.output.exists():
        parser.error("Enable assertions and use a new output directory.")
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        rebuild(options, stage)
        if options.output:
            options.output.mkdir(parents=True)
        for file in sorted(stage.iterdir()):
            if options.output:
                (options.output / file.name).write_bytes(file.read_bytes())
            else:
                assert file.read_bytes() == (HERE / "verified-v2" / file.name).read_bytes(), file.name
        print("Verified 4 builds, 144 pairs and all Web draft suggestions.")
