"""Run the loom scoring experiment on disposable HTML copies. No model calls."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "core"))
from ruojing.playtesting import ReplayScenario, run_scenario

GAME = HERE.parent / "verification-play-live-20261222" / "loom.html"
ROUTES = HERE.parent / "fresh-delivery-20261221" / "routes.json"
SOURCE = "a5bfbd169fe09b5f404469e6ec9cafc827a16458177d88d610c7d32262ad5d6e"
EDITS = {
    "original": None,
    "repeat_scores": "if (state.caught[idx]) {",
    "early_scores": "if (prog >= 1 / 3 && prog <= 2 / 3) {",
}
BOUNDARY = [
    dict(key="begin", at_ms=0, state=dict(phase="playing", hits=0)),
    dict(key="weave", at_ms=300, state=dict(hits=0)),
    dict(key="weave", at_ms=850, state=dict(hits=1)),
    dict(key="weave", at_ms=1150, state=dict(hits=1)),
]


def scenario(route, moves, keymap, device):
    """Mirror the original replay's keys, durations, captures and scheduled inputs."""
    steps, last = [], 0
    for i, move in enumerate(moves):
        key = move["key"]
        row = dict(label=f"{i+1} {key}", capture=i < 3 or move["state"].get("phase") == "done")
        if route == "boundary":
            row["capture"] = i == len(moves) - 1
        if key == "inspect":
            row.update(action="wait", duration_ms=move["at_ms"] - last)
        else:
            last = move["at_ms"]
            row.update(at_ms=last, duration_ms=40 if route == "boundary" else 100)
            if device == "desktop":
                row.update(action="key", key=keymap[key])
            else:
                row.update(action="touch", selector="#" + key)
        steps.append(row)
    return ReplayScenario(name="loom-" + route, device=device, steps=steps, seed=123)


def evaluate(report, moves, device):
    if (not report["ok"] or report["errors"] or report["blocked_requests"] or not report["screenshots"]
            or len(report["steps"]) != len(moves)
            or ("key" if device == "desktop" else "touch") not in report["input_actions"]):
        raise ValueError(f"Invalid browser run: {report['errors'][:2]}")
    observed, dispatch, failed = [], [], []
    for n, (move, row) in enumerate(zip(moves, report["steps"], strict=True), 1):
        obs = row["observation"]
        if row.get("blocked_input") or obs.get("stateError") or obs.get("nonfinite"):
            raise ValueError("Unreliable input or state")
        state = obs["state"]
        observed.append({key: state.get(key) for key in move["state"]})
        if move["key"] != "inspect":
            actual = row["dispatch"]["actual_ms"]
            dispatch.append(actual)
            # The final restart can be late after the 6.5 s sampling wait.
            if move["key"] == "weave" and abs(actual - move["at_ms"]) > 120:
                raise ValueError(f"Retest late weave at {actual} ms")
        for key, expected in move["state"].items():
            if type(state.get(key)) is not type(expected) or state[key] != expected:
                failed.append([n, key, expected, state.get(key)])
    return dict(ok=not failed, observed=observed, dispatch_ms=dispatch, failed=failed)


async def paired_trials(browser, game, variant, walk):
    """Check the new compiler independently on both devices, including after a fault."""
    from ruojing.playtest_evidence import playtest_status
    from ruojing.runtime.paired_play import Walk

    main, probes = Walk.model_validate(walk).routes(["desktop", "mobile"])
    rows = []
    for plan in (main if variant == "original" else []) + probes:
        route = "main" if plan in main else "boundary"
        dest = game.parent / plan.device / route
        dest.mkdir(parents=True)
        report = await run_scenario(browser, game, dest, plan, production=True, require_audio=False, trace_controls=True)
        expected = {"original": [], "early_scores": [1], "repeat_scores": [3]}[variant]
        failed = [c["step"] for c in report["checks"] if not c["passed"]]
        capture = report.get("capture_trial", {})
        targets = [s.at_ms for s in plan.steps if s.at_ms is not None]
        trials = [report] + ([capture] if capture else [])
        inputs = [s.get("input_state") or {} for s in report["steps"] if s["action"].get("at_ms")]
        zones = [state.get("inZone") for state in inputs]
        expected_zones = [True, True, True] if route == "main" else [False, True, True]
        action = "key" if plan.device == "desktop" else "touch"
        data = dict(variant=variant, device=plan.device, route=route, targets_ms=targets,
                    dispatch_ms=[t["actual_ms"] for t in report.get("input_timing", ())],
                    capture_dispatch_ms=[t["actual_ms"] for t in capture.get("input_timing", ())],
                    actual=[c["actual"] for c in report["checks"]], failed_steps=failed, in_zone=zones,
                    game_ms=[round(6000 - s["timeLeftMs"], 1) if "timeLeftMs" in s else None for s in inputs],
                    status=playtest_status(report), pages=report.get("browser_runs", 1), aligned=capture.get("aligned"))
        print(data, flush=True)
        if (report["errors"] or report["blocked_requests"] or report.get("blocked_inputs")
                or action not in report["input_actions"] or len(report["checks"]) != len(plan.steps)
                or zones != expected_zones or failed != expected
                or playtest_status(report) != ("failed" if expected else "passed")
                or not report["screenshots"] or not capture.get("aligned")
                or any([t["target_ms"] for t in p["input_timing"]] != targets
                       or any(abs(t["actual_ms"] - t["target_ms"]) > 120 for t in p["input_timing"]) for p in trials)):
            raise ValueError((variant, plan.device, route, report["errors"], data))
        rows.append(data)
    return rows


async def run(browser, paired=False):
    source = GAME.read_text(encoding="utf8")
    if hashlib.sha256(source.encode()).hexdigest() != SOURCE:
        raise ValueError("Check the reference game before applying the two single-condition changes")
    if paired:
        walk = json.loads((HERE / "loom-walk.json").read_bytes())
    else:
        rules = json.loads(ROUTES.read_bytes())
        routes = dict(**rules["routes"]["loom"], boundary=BOUNDARY)
    rows = []
    with TemporaryDirectory(prefix="rj-loom-") as temp:
        for variant, test in EDITS.items():
            html = source
            if test:
                if source.count(test) != 1:
                    raise ValueError(test)
                html = source.replace(test, "if (false) {" if variant == "repeat_scores" else "if (true) {")
            game = Path(temp) / variant / "game"
            game.mkdir(parents=True)
            (game / "index.html").write_text(html, encoding="utf8", newline="\n")
            if paired:
                rows.extend(await paired_trials(browser, game, variant, walk))
                continue
            for device in ("desktop", "mobile"):
                for route, moves in routes.items():
                    dest = game.parent / device / route
                    dest.mkdir(parents=True)
                    plan = scenario(route, moves, rules["keymap"], device)
                    report = await run_scenario(browser, game, dest, plan)
                    data = evaluate(report, moves, device)
                    print(variant, device, route, data["ok"], data["dispatch_ms"], data["failed"], flush=True)
                    rows.append(dict(variant=variant, device=device, route=route, **data))
    if paired:
        return dict(source=SOURCE, walk=walk, results=rows)
    return dict(source=SOURCE, seed=123, boundary=BOUNDARY, results=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--paired", action="store_true", help="Use the native Web walk compiler and timed capture")
    parser.add_argument("--browser", default=r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")
    parser.add_argument("--save", help="Create a new JSON file, never overwrite a previous run", type=Path)
    args = parser.parse_args()
    result = asyncio.run(run(args.browser, paired=args.paired))
    if args.save:
        with args.save.open("x", encoding="utf8", newline="\n") as out:
            json.dump(result, out, ensure_ascii=False, indent=2)
            out.write("\n")
