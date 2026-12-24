"""Repeat fixed, ordinary inputs in fresh Play Lab pages. Never pin diagnostic results."""
import argparse
import asyncio
from collections import Counter, defaultdict
from functools import partial
import json
import math
from pathlib import Path
from statistics import median
import sys
import time
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.benchmark_world_prediction import TASKS, digest, first_drift, install, sandbox, scenario
from ruojing import playtesting
from ruojing.play_lab import _checked_trace
from ruojing.play_lab_search import action_key
from ruojing.runtime.tools import ToolContext
from ruojing.tools.playtest import PLAY_LAB_PREVIEW_KEY, record_playtest, verify_playtest_files

CASES = ("coins", "courier", "fog")
MODES = ("original", "precise")


def _sleep_until(deadline):
    delay = deadline - time.perf_counter()
    if delay > 0:
        time.sleep(delay)


async def _precise_delay(seconds):
    """Experimental Windows timer for the last 40 ms of a key press only."""
    deadline = time.perf_counter() + seconds
    if seconds > .04:
        await asyncio.sleep(seconds - .04)
    if seconds > 0:
        await asyncio.to_thread(_sleep_until, deadline)
    else:
        await asyncio.sleep(0)


def describe(name, trace):
    perf = trace.report["performance"]
    readings = perf.get("input_intervals", [])
    if [r["step"] for r in readings] != list(range(len(trace.keys))):
        raise RuntimeError(f"Missing input timing: {perf.get('error')}, {readings}")
    steps = []
    for step, fields, reading in zip(trace.scenario.steps, trace.states[1:], readings, strict=True):
        if name == "coins":
            values = dict(x=fields["entities.0.pos.x"], y=fields["entities.0.pos.y"])
        elif name == "fog":
            values = dict(x=fields["x"], z=fields["z"])
        else:
            values = dict(tick=fields["tick"], delivered=fields["delivered"])
        steps.append(dict(**reading, requested_ms=step.duration_ms, **values))
    return steps


async def run(args, output):
    for name in args.cases:
        task = TASKS[name]
        async with sandbox() as services:
            pid, revision = await install(services, task)
            source = scenario(task, task.route)
            refs = {}
            # Alternate AB/BA. The only difference is the host-side key hold wait.
            actions = {"original": playtesting._act, "precise": partial(playtesting._act, key_delay=_precise_delay)}
            runs = [(i, mode) for i in range(args.repeat)
                    for mode in (MODES if i % 2 == 0 else reversed(MODES))]
            for i, mode in runs:
                ctx = ToolContext(services, pid, role="playtester", verification_revision=revision,
                                  active_call_key=PLAY_LAB_PREVIEW_KEY)
                with patch.object(playtesting, "_act", actions[mode]):
                    summary, _ = await record_playtest(ctx, source)
                report = verify_playtest_files(services.storage, pid, summary, allow_preview=True)
                trace = _checked_trace(report, pid, revision)
                ref = refs.setdefault(mode, trace)
                if trace.keys != ref.keys:
                    raise RuntimeError("The input sequence changed.")
                row = dict(case=name, run=i + 1, mode=mode, revision=revision, seed=task.seed,
                           browser=report["performance"]["environment"]["browser"],
                           inputs=digest(trace.keys), states=digest(trace.state_keys),
                           first_drift=first_drift(ref, trace), steps=describe(name, trace))
                output.write(json.dumps(row) + "\n")
                output.flush()
                print(name, i + 1, mode, row["first_drift"],
                      [s.get("hold_ms") for s in row["steps"]], flush=True)


def summarize(rows):
    """Compare all pairs within each mode. Pairs sharing a page are dependent."""
    groups = defaultdict(dict)
    for row in rows:
        name, mode, run_id = row["case"], row["mode"], row["run"]
        if name not in CASES or mode not in MODES or type(run_id) is not int or run_id < 1:
            raise ValueError("unknown case, mode or run")
        if (mode, run_id) in groups[name]:
            raise ValueError(f"{name}: duplicate run")
        groups[name][mode, run_id] = row
    if not groups:
        raise ValueError("empty measurement")
    result = {}
    for name, group in groups.items():
        n = len(group) // 2
        if n < 2 or set(group) != {(m, i) for m in MODES for i in range(1, n + 1)}:
            raise ValueError(f"{name}: incomplete pair")
        baseline = group["original", 1]
        task = TASKS[name]
        route = scenario(task, task.route)
        inputs = digest([action_key(step) for step in route.steps])
        expected = [(i, step.action, step.duration_ms) for i, step in enumerate(route.steps)]
        for row in group.values():
            if (row["seed"] != task.seed or row["inputs"] != inputs
                    or any(not row[k] or row[k] != baseline[k] for k in ("browser", "revision"))
                    or [(s["step"], s["action"], s["requested_ms"]) for s in row["steps"]] != expected):
                raise ValueError(f"{name}: unpaired conditions")
            same = row["states"] == group[row["mode"], 1]["states"]
            if not row["states"] or same != (row["first_drift"] is None):
                raise ValueError(f"{name}: inconsistent state summary")
        result[name] = {}
        for mode in MODES:
            pages = [group[mode, i] for i in range(1, n + 1)]
            keys = [s for p in pages for s in p["steps"] if s["action"] == "key"]
            if not all(type(s.get(k)) in (int, float) and math.isfinite(s[k]) and s[k] >= 0
                       for s in keys for k in ("hold_ms", "release_to_sample_ms")):
                raise ValueError(f"{name}: missing or invalid timing")
            counts = Counter(p["states"] for p in pages)
            result[name][mode] = dict(
                pages=n, keys=len(keys), pairs=math.comb(n, 2),
                equal_pairs=sum(math.comb(count, 2) for count in counts.values()),
                median_hold_error_ms=round(median(s["hold_ms"] - s["requested_ms"] for s in keys), 2),
                median_release_to_sample_ms=round(median(s["release_to_sample_ms"] for s in keys), 2))
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeat", type=int, choices=range(2, 21), default=4)
    parser.add_argument("--cases", nargs="+", choices=CASES, default=CASES)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path, help="New JSONL file, one page per line")
    files.add_argument("--summarize", type=Path, help="Recompute statistics without launching a browser")
    options = parser.parse_args()
    if options.output:
        if len(set(options.cases)) != len(options.cases):
            parser.error("choose each case once")
        with options.output.open("x", encoding="utf-8") as out:
            asyncio.run(run(options, out))
    with (options.output or options.summarize).open(encoding="utf-8") as measurements:
        print(json.dumps(summarize(json.loads(s) for s in measurements), indent=2))
