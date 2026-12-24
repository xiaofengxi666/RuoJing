"""Controlled, fixed Fog Rush routes. Only real browser previews enter the observation log."""
import argparse
import asyncio
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from ruojing.play_lab import _checked_trace
from ruojing.play_lab_search import action_key
from ruojing.playtesting import LAB_CLOCK, PlayStep
from ruojing.runtime.tools import ToolContext
from ruojing.tools.playtest import PLAY_LAB_PREVIEW_KEY, record_playtest, verify_playtest_files
from ruojing.web_rules import RuleSuite, simulate_rules
from ruojing.world.gate_history import REVISION
from ruojing.world.model import world_snapshot
from ruojing.world.state import state_signature
from ruojing.world.steering import displayed, fog_schedule, read_steering
from scripts.benchmark_coordinate_buckets import WIDTHS, count_query, position
from scripts.benchmark_world_prediction import TASKS, digest, install, sandbox, scenario

TEMPLATE = CORE / "ruojing/game_starters/tpl_00000000cb01/game"
TASK = TASKS["fog"]
FILES = ("index.html", "src/main.js", "src/rules.js", "src/config.js")
# Two earlier routes and a held-out route. Each prefix takes exactly the same time.
PREFIXES = ((210, 10), (180, 40), (160, 60))
CASES = {
    "continue": ("right", "right", 10),
    "reverse-short": ("right", "left", 10),
    "reverse-10": ("right", "left", 230),
    "reverse-11": ("right", "left", 265),
    "mirror-10": ("left", "right", 230),
    "mirror-11": ("left", "right", 265),
}


def routes():
    # The two 10 ms queries share a single matched wait. No wait, later case or
    # second pass is available as historical support for a query.
    result = {}
    for case, (direction, key, ms) in CASES.items():
        prefixes = [(("start", click), (direction, steer)) for click, steer in PREFIXES]
        for i, prefix in enumerate(prefixes):
            result[f"{case}/{i}"] = scenario(TASK, (*prefix, (key, ms)))
        wait = scenario(TASK, prefixes[-1])
        wait.steps.append(PlayStep(action="wait", duration_ms=ms, label="等时等待"))
        result[f"wait-{direction}-{ms}"] = wait
    return result


def source_hashes(game):
    return {name: sha256((game / name).read_bytes()).hexdigest() for name in FILES}


async def measure(output, *, plans=None):
    if plans is None:
        plans = routes()
    async with sandbox() as services:
        store = services.storage
        pid, revision = await install(services, TASK)
        files = source_hashes(store.game_dir(pid))
        if revision != REVISION or files != source_hashes(TEMPLATE):
            raise ValueError("unexpected fog version")
        for run, names in enumerate((list(plans), reversed(plans)), 1):
            for name in names:
                plan = plans[name]
                ctx = ToolContext(services, pid, role="playtester", verification_revision=revision,
                                  active_call_key=PLAY_LAB_PREVIEW_KEY)
                receipt, _ = await record_playtest(ctx, plan, lab_virtual_clock=True)
                page = verify_playtest_files(store, pid, receipt, allow_preview=True)
                trace = _checked_trace(page, pid, revision, virtual_clock=True)
                if (trace.keys != tuple(map(action_key, plan.steps)) or page.get("nonfinite_state")
                        or not all(trace.state_keys)):
                    raise ValueError(f"invalid browser trace: {name}")
                states = [page["initial"]["state"], *(s["observation"]["state"] for s in page["steps"])]
                row = dict(name=name, run=run, revision=revision, files=files, clock=LAB_CLOCK,
                           browser=page["performance"]["environment"]["browser"], device=page["device"],
                           seed=trace.scenario.seed, report_sha=receipt["report_sha"], inputs=digest(trace.keys),
                           virtual_ms=[s["virtual_ms"] for s in page["steps"]], states=states,
                           signatures=digest(trace.state_keys))
                if plan.width is not None or plan.height is not None:
                    env = page["capture_environment"]
                    row["viewport"] = [env["width"], env["height"]]
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                print(run, name, [(s["x"], s["z"], s["particles"]) for s in states[1:]], flush=True)
        if (store.game_revision(pid, verify_content=True) != revision or store.baselines.regression_items(pid)
                or world_snapshot(store, pid, include_lab=True)[1]):
            raise ValueError("preview leaked into evidence or template changed")


def sample_plan(plan, rule):
    return fog_schedule(plan, rule, LAB_CLOCK)


def replay_plan(plan, rule, *, intervention_x=None):
    """Map only the reviewed start, lane keys and waits to the unchanged rule module."""
    actions, repeats = [], []
    t = x = z = tx = 0
    for i, (step, (_, ticks)) in enumerate(zip(plan.steps, sample_plan(plan, rule), strict=True)):
        if intervention_x is not None and i == len(plan.steps) - 1:
            actions.append(dict(type="study-x", value=intervention_x))
            repeats.append(1)
            x = intervention_x
        if i == 0 and step.action == "click" and step.selector == "#start":
            actions.append(dict(type="start"))
            repeats.append(1)
        elif step.action == "key" and step.key in rule.targets:
            if tx != rule.targets[step.key]:
                tx = rule.targets[step.key]
                actions.append(dict(type="steer", x=tx))
                repeats.append(1)
        elif step.action != "wait":
            raise ValueError("unmapped action")
        actions.append("tick")
        repeats.append(ticks)
        # Independent numerical reference for the five unrounded rule fields.
        stride = rule.speed * (1 / rule.hz)
        for _ in range(ticks):
            t += 1
            x += min(stride, max(-stride, tx - x))
            z += rule.forward_speed * (1 / rule.hz)
        yield dict(actions=actions.copy(), repetitions=repeats.copy(), expect=dict(phase="run", t=t, x=x, tx=tx, z=z))


async def rule_checks(plans, rule):
    """Execute every distinct prefix in QuickJS twice. No browser outputs are inputs here."""
    unique = {}
    for plan in plans.values():
        for i, spec in enumerate(replay_plan(plan, rule), 1):
            key = digest([action_key(s) for s in plan.steps[:i]])
            unique[key] = dict(name=key, **spec)
    jobs, results = list(unique.values()), {}
    for i in range(0, len(jobs), 12):
        suite = RuleSuite(seed=TASK.seed, routes=jobs[i:i + 12])
        batch = await simulate_rules(TEMPLATE, suite)
        if not batch["ok"]:
            raise ValueError(f"source projection disagrees with QuickJS: {batch['routes']}")
        for row in batch["routes"]:
            if not row["repeatable"] or row["trace_sha256"] != row["repeat_sha256"]:
                raise ValueError("rule replay diverged")
            actual = {c["path"]: c["actual"] for c in row["checks"]}
            for axis, scale in (("x", rule.precision), ("z", 10)):
                actual[axis] = displayed(actual[axis], scale)
            results[row["name"]] = actual
    if results.keys() != unique.keys():
        raise ValueError("incomplete rule check")
    return results


def checked_pages(rows, plans, rule, *, prefixes=None):
    """Refuse mixed versions, duplicate pages, drift and changes to any recorded input."""
    files, seen, first = source_hashes(TEMPLATE), set(), {}
    order = [(1, k) for k in plans] + [(2, k) for k in reversed(plans)]
    if ([(r["run"], r["name"]) for r in rows] != order
            or len({r["browser"] for r in rows}) != 1 or not rows[0]["browser"]):
        raise ValueError("incomplete or unpaired browser measurements")
    if prefixes is None:
        prefixes = {}
    for row in rows:
        name, states = row["name"], row["states"]
        plan = plans[name]
        keys = [action_key(s) for s in plan.steps]
        times = [t for t, _ in sample_plan(plan, rule)]
        signatures = [state_signature(dict(state=s)) for s in states]
        if (row["revision"] != REVISION or row["files"] != files or row["clock"] != LAB_CLOCK
                or row["seed"] != TASK.seed or row["device"] != TASK.device
                or row.get("viewport", [1440, 900]) != [plan.width or 1440, plan.height or 900]
                or not re.fullmatch("[0-9a-f]{64}", row["report_sha"]) or row["report_sha"] in seen
                or row["inputs"] != digest(keys) or row["virtual_ms"] != times
                or len(states) != len(keys) + 1 or not all(signatures)
                or row["signatures"] != digest(signatures)):
            raise ValueError(f"invalid source, input or state in {name}")
        seen.add(row["report_sha"])
        for i, sig in enumerate(signatures):
            prefix = tuple(keys[:i])
            if prefixes.setdefault(prefix, sig) != sig:
                raise ValueError(f"strict prefix or independent replay drift in {name}, step {i}")
        first.setdefault(name, states)
    return first


def check_projection(plans, pages, predictions):
    for name, plan in plans.items():
        for i, observed in enumerate(pages[name][1:], 1):
            key = digest([action_key(s) for s in plan.steps[:i]])
            expected = predictions[key]
            if any(type(observed.get(k)) is bool or observed.get(k) != expected[k] for k in ("x", "z", "tx", "phase")):
                raise ValueError(f"QuickJS differs from browser in {name}, step {i}")


def analyze_case(case, plans, pages, rule):
    direction, _, duration = CASES[case]
    names = [f"{case}/{i}" for i in range(len(PREFIXES))]
    wait = f"wait-{direction}-{duration}"
    held = names[-1]
    action = plans[held].steps[-1]
    ticks = list(sample_plan(plans[held], rule))[-1][1]
    if (any(action_key(plans[n].steps[-1]) != action_key(action) for n in names)
            or plans[wait].steps[-1].duration_ms != duration
            or plans[wait].steps[:-1] != plans[held].steps[:-1]):
        raise ValueError("unpaired control or input")
    estimates = [rule.estimate(pages[n][-2], action, ticks) for n in names]
    actual = [pages[n][-1]["x"] == rule.targets[action.key] for n in names]
    verdicts = [e["reach"] if e else None for e in estimates]

    def point(name, i):
        return position(state_signature(dict(state=pages[name][i])))

    # Only the first two histories are eligible. The final page is checked
    # strictly after counting historical agreement. z and every other field stay exact.
    start = point(held, -2)
    matches = []
    for i, name in enumerate(names[:-1]):
        before = point(name, -2)
        if before["x"] != start["x"] and before["rest"] == start["rest"] and before["z"] == start["z"]:
            matches.append(dict(report=i, route=digest([action_key(s) for s in plans[name].steps]),
                                before=before, after=point(name, -1)))
    query = dict(start=start, matches=matches, actual=[point(held, -1)])
    buckets = {label: count_query(query, widths) for label, widths in WIDTHS.items() if widths[1] is None}
    return dict(ticks=ticks, estimates=estimates, actual=actual,
                matches=sum(p is a for p, a in zip(verdicts, actual)), abstentions=verdicts.count(None),
                after=[pages[n][-1]["x"] for n in names], waiting=pages[wait][-1]["x"],
                same_as_wait=point(held, -1)["strict"] == point(wait, -1)["strict"], buckets=buckets)


async def verify(rows):
    plans, rule = routes(), read_steering(TEMPLATE)
    pages = checked_pages(rows, plans, rule)
    predictions = await rule_checks(plans, rule)
    check_projection(plans, pages, predictions)
    cases = {case: analyze_case(case, plans, pages, rule) for case in CASES}
    totals = {label: sum((c["buckets"][label] for c in cases.values()), Counter())
              for label in cases["continue"]["buckets"]}
    derived = dict(unit="lane", speed_per_second=rule.speed, hz=rule.hz,
                   maximum_display_error=.5 / rule.precision, before_gate_metres=rule.first_gate)
    return dict(browser=rows[0]["browser"], pages=len(rows), replays=len(plans),
                observed=["x", "z", "tx", "phase"], derived=derived,
                quickjs_prefixes=len(predictions), sources=rule.sources, cases=cases,
                rule_matches=sum(c["matches"] for c in cases.values()),
                abstentions=sum(c["abstentions"] for c in cases.values()), buckets=totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path, help="Write fresh preview measurements to a new JSONL file")
    files.add_argument("--verify", type=Path, help="Validate recorded browser states and rerun the local rules")
    args = parser.parse_args()
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            asyncio.run(measure(out))
    records = [json.loads(line) for line in (args.output or args.verify).read_text("utf-8").splitlines()]
    print(json.dumps(asyncio.run(verify(records)), indent=2))
