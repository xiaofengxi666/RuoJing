"""Repeat an archived Web game's paired comparison, using the original routes and source bytes."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
from time import monotonic

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.playtesting import PlayScenario, run_scenario


def revision(folder):
    """The three study games have no external model imports."""
    h = hashlib.sha256()
    for name in sorted(f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()):
        h.update(name.encode() + b"\0" + hashlib.sha256((folder / name).read_bytes()).digest())
    return h.hexdigest()


def routes(project, current):
    options = {}
    for path in (project / "runtime/playtests").glob("*/report.json"):
        data = json.loads(path.read_bytes())
        if (data.get("revision") == current and data.get("ok") and data.get("burst")
                and not data.get("evidence_scope")):
            if data["device"] in options:
                raise ValueError("Expected one final route per device")
            options[data["device"]] = PlayScenario.model_validate(data["scenario"])
    assert set(options) == {"desktop", "mobile"}, (current[:12], set(options))
    return options


async def main(args):
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    results = []
    for batch, folder in enumerate(args.archives):
        project, = (folder / "home/projects").glob("prj_*")
        game = project / "game"
        digest = revision(game)
        scenarios = routes(project, digest)
        for repeat in range(args.repeat):
            for i, device in enumerate(("mobile", "desktop")):
                scenario = scenarios[device]
                for enabled in ((False, True) if (repeat + i + batch) % 2 else (True, False)):
                    assert digest == revision(game)
                    name = f"{digest[:8]}-{repeat+1}-{device}-{'on' if enabled else 'off'}"
                    started = monotonic()
                    report = await run_scenario(str(args.browser), game, out / name, scenario,
                        production=True, require_audio=False, require_performance=False, extra_pages=0,
                        mind_loop="delivery", mind_motion=enabled)
                    elapsed = round((monotonic() - started) * 1000)
                    assert digest == revision(game)
                    (out / name / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
                    times = [s["elapsed_ms"] for s in report.get("burst", {}).get("sequence", [])]
                    row = dict(name=name, version=digest, device=device, enabled=enabled, ok=report["ok"],
                        steps=len(report["steps"]), pages=report.get("browser_runs", 1), checks=len(report["checks"]),
                        failed=sum(not check["passed"] for check in report["checks"]), elapsed_ms=elapsed,
                        frames=len(times), samples_ms=[t-times[0] for t in times], timing=report.get("motion_sampling"))
                    results.append(row)
                    print(name, row["ok"], row["checks"], row["samples_ms"],
                          (row["timing"] or {}).get("coverage"), flush=True)
                    (out / "comparison.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), "utf-8")
    assert all(r["ok"] and not r["failed"] and r["frames"] == 4 and r["pages"] == 1 for r in results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeat", type=int, choices=range(1, 11), default=1)
    parser.add_argument("archives", type=Path, nargs="+")
    asyncio.run(main(parser.parse_args()))
