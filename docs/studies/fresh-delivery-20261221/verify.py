"""Replay the frozen keyboard and touch routes without changing a game's files."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from freeze import STUDY, WORK, read, save, sha

sys.path.insert(0, str(WORK / "after" / "core"))
from ruojing.playtest_assets import source_revision
from ruojing.playtesting import ReplayScenario, run_scenario
from ruojing.web_quality_benchmark import source_hash

MANIFEST = read(WORK / "frozen.json")
SUITE = read(STUDY / "routes.json")


def scenario(case, route, device, *, settled=False):
    steps = []
    last_ms = 0
    for i, expected in enumerate(SUITE["routes"][case][route]):
        key = expected["key"]
        row = dict(label=f"{i+1} {key}", duration_ms=100)
        if key == "inspect":
            # at_ms is only legal for real inputs. Sample the automatic ending after a real wait.
            row.update(action="wait", duration_ms=expected["at_ms"] - last_ms)
        else:
            if device == "desktop":
                row.update(action="key", key=SUITE["keymap"][key])
            else:
                row.update(action="touch", selector="#" + key)
                if expected.get("may_be_disabled"):
                    row.update(allow_blocked=True, expect=dict(area="feedback", path="score", operator="unchanged"))
            if "at_ms" in expected:
                last_ms = row["at_ms"] = expected["at_ms"]
        if i in (0, 1, 2) or expected["state"].get("phase") == "done":
            row.update(capture=True)
        steps.append(row)
        if settled and case != "loom":
            steps.append(dict(label="等待过场", action="wait", duration_ms=1000,
                              capture=row.pop("capture", False)))
    return ReplayScenario.model_validate(dict(name=case+"-"+route, device=device, steps=steps, seed=123))


def checks(case, route, device, report):
    moves = SUITE["routes"][case][route]
    passed, total, errors = 0, 0, []
    for i, move in enumerate(moves):
        entry = report["steps"][i] if i < len(report["steps"]) else {}
        observed = entry.get("observation") or {}
        state = observed.get("state")
        if not isinstance(state, dict):
            state = {}
        for field, value in move["state"].items():
            total += 1
            actual = state.get(field)
            if actual == value and type(actual) is type(value):
                passed += 1
            else:
                errors.append(dict(step=i+1, field=field, expected=value, observed=actual))
        if observed.get("stateError") or observed.get("nonfinite"):
            errors.append(dict(step=i+1, invalid_observation=True))
        if entry.get("blocked_input") and not move.get("may_be_disabled"):
            errors.append(dict(step=i+1, blocked=True))
    action = "touch" if device == "mobile" else "key"
    if action not in report["input_actions"] or not report["screenshots"] or report["blocked_requests"]:
        errors.append(dict(device=device, missing_input_or_image=True))
    if report["errors"] or not report["ok"]:
        errors.append(dict(browser=report["errors"][:3]))
    return dict(ok=not errors, passed=passed, total=total, failures=errors[:5])


async def probe(game, target, case, route, device, *, settled=False):
    spec = scenario(case, route, device, settled=settled)
    dest = target / device / route
    dest.mkdir(parents=True, exist_ok=False)
    report = await run_scenario(MANIFEST["browser"], game, dest, spec)
    save(dest / "observations.json", report)
    measured = report
    if settled and case != "loom":
        rows = report["steps"]
        pairs = [dict(rows[i], observation=rows[i+1].get("observation")) for i in range(0, len(rows)-1, 2)]
        measured = dict(report, steps=pairs)
    result = checks(case, route, device, measured)
    print(case, device, route, result["ok"], result["passed"], result["total"], result["failures"][:1], flush=True)
    return result


async def verify(case, arm, tag):
    base = WORK / "runs" / case / arm
    info = read(base / "generation.json")
    game = (base / info["game"]).resolve()
    if not game.is_relative_to(base) or source_revision(game) != info["final"]:
        raise RuntimeError("Not the original game revision")
    target = WORK / tag / case / arm
    rows = {}
    for device in ("desktop", "mobile"):
        for route in SUITE["routes"][case]:
            result = await probe(game, target, case, route, device, settled=tag == "recheck")
            rows[device + "/" + route] = result
    if source_revision(game) != info["final"]:
        raise RuntimeError("Game changed during replay")
    save(target / "results.json", dict(revision=info["final"], ok=all(r["ok"] for r in rows.values()), rows=rows))


async def self_test():
    count = 0
    for case, routes in SUITE["routes"].items():
        for route in routes:
            for device in ("desktop", "mobile"):
                scenario(case, route, device)
                count += 1
    print("Validated scenarios", count)
    with TemporaryDirectory(dir=WORK) as folder:
        game = Path(folder) / "game"
        game.mkdir()
        (game / "index.html").write_bytes((STUDY / "stamp.html").read_bytes())
        for device in ("desktop", "mobile"):
            original = await probe(game, Path(folder), "stamp", "original", device)
            missing = await probe(game, Path(folder), "stamp", "revise", device)
            assert original["ok"] and not missing["ok"]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=["self", *SUITE["routes"]])
    parser.add_argument("arm", choices=["before", "after", "both"], nargs="?", default="both")
    parser.add_argument("--tag", choices=("audit", "recheck"), default="audit")
    args = parser.parse_args()
    if source_hash(WORK / "after") != MANIFEST["sources"]["after"] or any(
            sha(STUDY / name) != digest for name, digest in MANIFEST["files"].items()):
        raise SystemExit("Original frozen suite required")
    if args.case == "self":
        asyncio.run(self_test())
    else:
        for arm in (["before", "after"] if args.arm == "both" else [args.arm]):
            asyncio.run(verify(args.case, arm, args.tag))
