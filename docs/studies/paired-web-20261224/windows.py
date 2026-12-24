"""Out-of-band replay of the two missing bell checks. No model or delivery writes."""
import argparse
import asyncio
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pilot import EDGE, WORK, check, read, save


async def replay():
    book = check()
    sys.path.insert(0, str(WORK / "after/core"))
    from ruojing.playtest_assets import source_revision
    from ruojing.playtest_evidence import timing_confirmed
    from ruojing.playtesting import run_scenario
    from ruojing.runtime import requirement_rules, rule_evidence
    from ruojing.web_quality_benchmark import source_hash
    if source_hash(WORK / "after") != book["sources"]["after"]:
        raise ValueError("Frozen code changed")
    rows = []
    for job in book["jobs"]:
        if job["case"] != "bell" or job["repeat"] != 2:
            continue
        folder = WORK / "runs" / job["id"]
        gen = read(folder / "generation.json")
        project = folder / "home/projects" / gen["project_id"]
        game = project / "game"
        run = read(project / "runs" / (gen["run_id"] + ".json"))
        rule = requirement_rules.active(run)
        if (run["prompt"] != job["prompt"] or run["id"] != gen["run_id"] or not rule
                or source_revision(game) != gen["final"] or read(folder / "audit.json")["revision"] != gen["final"]):
            raise ValueError("Final version or rule changed")
        routes = rule_evidence.required_routes(rule, ["desktop", "mobile"])["window"]
        for route in routes:
            with TemporaryDirectory(dir=WORK) as out:
                # Also collect the capture page for on-time assertion failures.
                report = await run_scenario(str(EDGE), game, Path(out), route, production=True,
                                            require_performance=False, require_audio=False,
                                            extra_pages=1, trace_controls=True)
                report["scenario"] = route.model_dump()
                timing = timing_confirmed(report)
                frames = bool(report["screenshots"]) and all(
                    (Path(out) / shot["file"]).stat().st_size for shot in report["screenshots"])
                checks = [c for c in report["checks"] if c.get("path") == rule["counter"]]
                observed = [c.get("actual") for c in checks]
                expected = [s.expect.value for s in route.steps if s.expect and s.expect.path == rule["counter"]]
                capture = report.get("capture_trial", {})
                if source_revision(game) != gen["final"]:
                    raise ValueError("Game changed during replay")
                valid = (timing and frames and not report["errors"] and not report["blocked_requests"]
                         and not report.get("blocked_inputs") and len(observed) == len(expected)
                         and report["input_actions"] == [s.action for s in route.steps])
                status = ("unverified" if not valid else "passed" if report["ok"] and observed == expected
                          else "failed" if observed != expected else "unverified")
                row = dict(id=job["id"], revision=gen["final"], device=route.device, seed=route.seed,
                           target_ms=[s.at_ms for s in route.steps], expected=expected, observed=observed,
                           input_ms=[s["actual_ms"] for s in report.get("input_timing", [])],
                           capture_ms=[s["actual_ms"] for s in capture.get("input_timing", [])],
                           aligned=capture.get("aligned"), timing_confirmed=timing, frames=frames, status=status)
                rows.append(row)
                print(job["id"], route.device, row, flush=True)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--save", type=Path, help="Write a new file. Dispatch times vary with load.")
    args = parser.parse_args()
    rows = asyncio.run(replay())
    if args.save:
        save(args.save, rows)
