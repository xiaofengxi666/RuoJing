"""Pair a lane change with equal-time waiting at the first Fog Rush gate."""
import argparse
import asyncio
from copy import deepcopy
import json
import math
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.playtesting import POST_STEP_MS, PlayScenario, PlayStep
from ruojing.web_rules import RuleSuite, read_rules, run_rule_worker
from scripts.verify_fog_steering import (
    TASK, TEMPLATE, checked_pages, digest, displayed, measure, read_steering, replay_plan, sample_plan, scenario,
)


# Each pair describes the initial lane and the tick just before
# the intervention. All routes are on the right at the decision point.
CASES = {
    "early": ("right", 20),
    "middle": ("right", 50),
    "twelve": ("right", 95),
    "eleven": ("right", 96),
    "seven": ("right", 100),
    "six": ("right", 101),
    "five": ("right", 102),
    "charged": ("left", 101),
}
GATE_TICK, END_TICK = 107, 114
VIEWPORT = (640, 400)
AFTER_HORDE = 180
FOLLOW_UP = ("early", "six", "charged")
EDGES = {"before-tie": ("right", 48), "tie": ("right", 49)}


def timed_plan(sequence, rule, name):
    """Choose virtual sample times between game ticks, then check the frame accumulator."""
    now, steps = 100, []
    for command, tick in sequence:
        at = 120 + (tick * 1000 + rule.hz - 1) // rule.hz
        duration = at - now - POST_STEP_MS
        if command == "wait":
            step = PlayStep(action="wait", duration_ms=duration, label="等待")
        elif command == "pulse":
            step = PlayStep(action="key", key="Space", label="脉冲", duration_ms=duration)
        else:
            step, = scenario(TASK, ((command, duration),)).steps
        steps.append(step)
        now = at
    plan = PlayScenario(name=name, steps=steps, width=VIEWPORT[0], height=VIEWPORT[1],
                        seed=TASK.seed, device=TASK.device)
    total = 0
    for (_, ticks), (_, expected) in zip(sample_plan(plan, rule), sequence, strict=True):
        total += ticks
        if total != expected:
            raise ValueError("unexpected gate sampling time")
    return plan


def routes(*, follow_up=False, edges=False):
    rule = read_steering(TEMPLATE)
    plans = {}
    for name, (lane, fork) in (EDGES if edges else CASES).items():
        if follow_up and name not in FOLLOW_UP:
            continue
        # Keep the same number of inputs in both six-tick histories. Select
        # right again at tick 65 even when the player is already on that lane.
        prefix = [("start", 5), (lane, min(fork, 65))]
        if fork > 65:
            prefix.append(("right", fork))
        for arm in ("left", "wait"):
            sequence = [*prefix, (arm, GATE_TICK), ("wait", END_TICK)]
            if follow_up:
                sequence.append(("wait", AFTER_HORDE))
            plans[f"{name}/{arm}"] = timed_plan(sequence, rule, "雾潮首门")
    return plans


# Unasserted observations come directly from the isolated rule worker. In
# particular the gate's current value is absent from the public browser state.
OBSERVE = [
    "phase", "t", "x", "z", "tx", "squad", "peak", "kills", "pulseTicks",
    "gates.0.left.value", "gates.0.right.value", "gates.0.passed", "gates.1.passed",
    "hordes.0.count", "events.0.type", "events.0.index", "events.0.side",
    "events.0.before", "events.0.after", "hordes.0.z", "range",
]


async def project(jobs, *, swap=False):
    source, config = read_rules(TEMPLATE)
    if swap:
        source += SET_GATE
    results = {}
    for offset in range(0, len(jobs), 12):
        suite = RuleSuite(seed=TASK.seed, routes=jobs[offset:offset + 12])
        batch = await run_rule_worker(dict(source=source, config=config, suite=suite.model_dump(), observe=OBSERVE))
        for route, row in zip(suite.routes, batch["routes"], strict=True):
            if (not row["passed"] or not row["repeatable"] or row["name"] != route.name
                    or route.name in results or row["trace_sha256"] != row["repeat_sha256"]):
                raise ValueError(f"unrepeatable or unexpected rule route: {route.name}")
            state = row["observed"]
            if (any(path not in state for path in OBSERVE if not path.startswith("events."))
                    or state["gates.1.passed"] is not None or state["pulseTicks"] != 0):
                raise ValueError("unexpected rule context")
            results[route.name] = state
    return results


def check_event(before, gate):
    if (before["t"] != GATE_TICK - 1 or gate["t"] != GATE_TICK or before["gates.0.passed"] is not None
            or gate.get("events.0.type") != "gate" or gate.get("events.0.index") != 0
            or gate.get("events.0.side") != gate["gates.0.passed"]
            or gate.get("events.0.side") != ("left" if gate["x"] < 0 else "right")
            or gate.get("events.0.before") != before["squad"] or gate.get("events.0.after") != gate["squad"]):
        raise ValueError("missing or inconsistent first gate event")
    after = (before["squad"] + math.trunc(before["gates.0.left.value"]) if gate["x"] < 0
             else before["squad"] * before["gates.0.right.value"])
    if gate["squad"] != after:
        raise ValueError("rule reward disagrees with gate before entry")


async def projections(plans, rule):
    """Predict from the input prefixes alone. Also stop one tick before each gate event."""
    jobs, keys = {}, {}
    for name, plan in plans.items():
        for spec in replay_plan(plan, rule):
            tick = spec["expect"]["t"]
            if tick == GATE_TICK:
                short = deepcopy(spec)
                short["repetitions"][-1] -= 1
                short["expect"] = dict(t=tick - 1, phase="run")
                key = digest(short)
                keys[name, tick - 1] = key
                jobs[key] = dict(name=key, **short)
            key = digest(spec)
            keys[name, tick] = key
            jobs[key] = dict(name=key, **spec)
    results = await project(list(jobs.values()))
    states = {pair: results[key] for pair, key in keys.items()}
    for name in plans:
        check_event(states[name, GATE_TICK - 1], states[name, GATE_TICK])
    return states


# Counterfactual checks run only in a separate QuickJS module. Play the
# original prefix, exchange one scalar, then leave every subsequent tick alone.
SET_GATE = """
const originalStep = step;
step = (state, action) => action?.type === 'study-charge'
  ? {...state, gates:state.gates.map((gate, i) => i ? gate :
       {...gate, left:{...gate.left, value:action.value}})}
  : originalStep(state, action);
"""


async def swap_charges(plans, pages, states, rule):
    """Compare two real prefixes with identical public state and different prior fire."""
    a, b = "six/left", "charged/left"
    if (digest(pages[a][-3]) != digest(pages[b][-3]) or plans[a].steps[-2:] != plans[b].steps[-2:]
            or plans[a].steps[:-2] == plans[b].steps[:-2]):
        raise ValueError("different public start or input in charge comparison")
    jobs, result, donors = [], {}, {}
    field = "gates.0.left.value"
    for case, donor in (("six", "charged"), ("charged", "six")):
        value = states[donor + "/left", 101][field]
        for arm in ("left", "wait"):
            name = case + "/" + arm
            donors[name] = donor + "/" + arm
            if (value == states[name, 101][field] or states[name, 101][field] != states[name, GATE_TICK - 1][field]
                    or value != states[donors[name], GATE_TICK - 1][field]):
                raise ValueError("expected distinct, stable charges during the final six ticks")
            prefix, event, _ = list(replay_plan(plans[name], rule))[-3:]
            index = len(prefix["actions"])
            event["actions"].insert(index, dict(type="study-charge", value=value))
            event["repetitions"].insert(index, 1)
            jobs.append(dict(name=name, **event))
    swapped = await project(jobs, swap=True)
    for name, gate in swapped.items():
        original = states[name, GATE_TICK]
        donor = states[donors[name], GATE_TICK - 1]
        check_event(donor, gate)
        if gate[field] != donor[field] or gate["squad"] != states[donors[name], GATE_TICK]["squad"]:
            raise ValueError("charge exchange did not reproduce donor reward")
        if any(gate[k] != original[k] for k in ("x", "tx", "z", "gates.0.passed")):
            raise ValueError("value intervention affected movement")
        result[name] = dict(original=original["squad"], swapped=gate["squad"],
                            original_value=original[field], swapped_value=gate[field])
    return result


def switch_route(rule, fork, end=GATE_TICK):
    return dict(name=f"{fork}-{end}", actions=[dict(type="start"), "tick",
                dict(type="steer", x=rule.targets["ArrowRight"]), "tick",
                dict(type="steer", x=rule.targets["ArrowLeft"]), "tick"],
                repetitions=[1, 5, 1, fork - 5, 1, end - fork], expect=dict(t=end, phase="run"))


async def sweep(rule):
    """Hold right from tick 5 until one selected switch. No repeated browser cases in these totals."""
    start = dict(type="start")
    right = dict(type="steer", x=rule.targets["ArrowRight"])
    expected = dict(t=GATE_TICK, phase="run")
    jobs = [dict(name="wait", actions=[start, "tick", right, "tick"],
                 repetitions=[1, 5, 1, GATE_TICK - 5], expect=expected)]
    # After tick 11 the player is at the centre of the right lane.
    for fork in range(11, GATE_TICK):
        jobs.append(switch_route(rule, fork))
    data = await project(jobs)
    baseline = data.pop("wait")
    ranges = []
    for name, gate in data.items():
        fork = int(name.split("-")[0])
        result = dict(side=gate["gates.0.passed"], squad=gate["squad"], gain=gate["squad"] - baseline["squad"])
        if ranges and all(ranges[-1][k] == value for k, value in result.items()):
            ranges[-1]["last"] = fork
        else:
            ranges.append(dict(first=fork, last=fork, **result))
    # Check both ends of the charging window on the first neutral route.
    readings = await project([switch_route(rule, 49, t) for t in (53, 54, 55, 83, 84, 85)])
    samples = {}
    for tick in (54, 55, 84, 85):
        prev, now = readings[f"49-{tick - 1}"], readings[f"49-{tick}"]
        # fire() runs after the player advances but before the horde moves.
        gap = prev["hordes.0.z"] - now["z"]
        samples[tick] = dict(x=now["x"], left_value=now["gates.0.left.value"],
                             gate_hit=now.get("events.0.type") == "gate-hit",
                             horde_gap=gap, horde_in_range=0 <= gap <= now["range"])
    return dict(wait=baseline["squad"], trials=len(data), ranges=ranges, transition=samples,
                near_integers={i: data[f"{i}-{GATE_TICK}"]["gates.0.left.value"] for i in (19, 34, 49, 64)})


def check_sample(state, raw, rule):
    """Only compare fields actually mapped by this version of __ruojingInspect."""
    expected = {k: raw[k] for k in ("phase", "tx", "squad", "peak", "kills", "pulseTicks")}
    side = raw["gates.0.passed"]
    expected.update(gatesPassed=[side] if side else [], screen="play", paused=False, trial=False, picks=0,
                    x=displayed(raw["x"], rule.precision), z=displayed(raw["z"], 10))
    # JSON encodes an exact integer such as zero as 0, not 0.0.
    for axis in ("x", "z"):
        if expected[axis].is_integer():
            expected[axis] = int(expected[axis])
    if digest({k: state.get(k) for k in expected}) != digest(expected):
        raise ValueError(f"browser / QuickJS disagreement at tick {raw['t']}")


def check_pair(name, plans, pages, states, rule):
    fork = (CASES | EDGES)[name][1]
    left, wait = name + "/left", name + "/wait"
    if (digest(pages[left][:-2]) != digest(pages[wait][:-2])
            or plans[left].steps[:-2] != plans[wait].steps[:-2]
            or plans[left].steps[-2].duration_ms != plans[wait].steps[-2].duration_ms):
        raise ValueError("unpaired starting state or action duration")
    for key in (left, wait):
        prior, gate = states[key, GATE_TICK - 1], states[key, GATE_TICK]
        prediction = rule.gate_crossing(pages[key][-3], plans[key].steps[-2], GATE_TICK - fork)
        if not prediction or prediction["ticks"] != GATE_TICK - fork:
            raise ValueError("unresolved crossing tick")
        for label, raw in (("prior", prior), ("crossing", gate)):
            bound = prediction[label]
            if (bound["side"] != ("left" if raw["x"] < 0 else "right")
                    or bound["reach"] is not (raw["x"] == raw["tx"])):
                raise ValueError(f"unresolved or incorrect gate prediction: {key}/{label}")
        if key == left:
            forecast = prediction

    moved, idle = pages[left][-2], pages[wait][-2]
    return dict(fork=fork, ticks=forecast["ticks"], before_side=forecast["prior"]["side"],
                centered_before=forecast["prior"]["reach"], side=moved["gatesPassed"][0],
                centered_at_gate=forecast["crossing"]["reach"], x=moved["x"], later_x=pages[left][-1]["x"],
                left_value=states[left, GATE_TICK - 1]["gates.0.left.value"],
                squad=moved["squad"], wait=idle["squad"], gain=moved["squad"] - idle["squad"])


def check_samples(plans, pages, states, rule):
    for name, plan in plans.items():
        tick = 0
        for (_, ticks), state in zip(sample_plan(plan, rule), pages[name][1:], strict=True):
            tick += ticks
            check_sample(state, states[name, tick], rule)


def check_continuation(records, plans, pages, states, rule, browser, prefixes):
    longer = routes(follow_up=True)
    observed = checked_pages(records, longer, rule, prefixes=prefixes)
    if records[0]["browser"] != browser:
        raise ValueError("changed browser")
    check_samples(longer, observed, states, rule)
    for name, trace in observed.items():
        if (longer[name].steps[:-1] != plans[name].steps or digest(trace[:-1]) != digest(pages[name])
                or states[name, AFTER_HORDE]["hordes.0.count"] != 0 or trace[-1]["kills"] != 30):
            raise ValueError("unpaired continuation or horde still active")
    result = {}
    for case in FOLLOW_UP:
        moved, idle = [observed[case + "/" + arm][-1]["squad"] for arm in ("left", "wait")]
        result[case] = dict(squad=moved, wait=idle, gain=moved - idle)
    return result


async def verify(rows, continuation=None, edges=None):
    rule, plans = read_steering(TEMPLATE), routes()
    prefixes = {}
    pages = checked_pages(rows, plans, rule, prefixes=prefixes)
    all_rows = rows + (continuation or []) + (edges or [])
    if len({r["report_sha"] for r in all_rows}) != len(all_rows):
        raise ValueError("reused browser report")
    edge_plans = routes(edges=True) if edges is not None else {}
    if edges is not None:
        pages.update(checked_pages(edges, edge_plans, rule, prefixes=prefixes))
        if rows[0]["browser"] != edges[0]["browser"]:
            raise ValueError("changed browser")
        plans.update(edge_plans)
    # Every gate prediction is generated from fixed inputs. The only extra
    # action in the continuation is a wait after both original samples.
    selected = plans | routes(follow_up=True) if continuation is not None else plans
    states = await projections(selected, rule)
    check_samples(plans, pages, states, rule)
    cases = {name: check_pair(name, plans, pages, states, rule) for name in CASES}
    browser = rows[0]["browser"]
    main = dict(left=sum(c["side"] == "left" for c in cases.values()),
                centered=sum(c["centered_at_gate"] for c in cases.values()),
                better=sum(c["gain"] > 0 for c in cases.values()),
                tied=sum(c["gain"] == 0 for c in cases.values()),
                worse=sum(c["gain"] < 0 for c in cases.values()))
    result = dict(browser=browser, viewport=VIEWPORT, pages=len(rows), cases=cases,
                  main=main, total_pages=len(all_rows), replays=len(all_rows) // 2,
                  sweep=await sweep(rule), swap=await swap_charges(plans, pages, states, rule))
    if continuation is not None:
        result["follow_up"] = check_continuation(continuation, plans, pages, states, rule, browser, prefixes)
        result["extra_pages"] = len(continuation)
    if edges is not None:
        result["edge_cases"] = {name: check_pair(name, plans, pages, states, rule) for name in EDGES}
        result["edge_pages"] = len(edges)
    result["nonempty_prefixes"] = len(prefixes) - 1
    return result


def read_rows(path):
    return [json.loads(line) for line in path.read_text("utf-8").splitlines()]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path)
    files.add_argument("--verify", type=Path)
    records = parser.add_mutually_exclusive_group()
    records.add_argument("--follow-up", action="store_true", help="Record the separate first-horde continuation")
    records.add_argument("--edge", action="store_true", help="Record ticks 48/49 separately from the original study")
    parser.add_argument("--horde", type=Path, help="Include saved first-horde measurements with --verify")
    parser.add_argument("--edges", type=Path, help="Include separately saved timing edge measurements")
    args = parser.parse_args()
    if args.output:
        if args.horde or args.edges:
            parser.error("--horde and --edges require --verify")
        plans = routes(follow_up=args.follow_up, edges=args.edge)
        with args.output.open("x", encoding="utf-8") as out:
            asyncio.run(measure(out, plans=plans))
        checked_pages(read_rows(args.output), plans, read_steering(TEMPLATE))
    else:
        if args.follow_up or args.edge:
            parser.error("--follow-up and --edge require --output")
        summary = asyncio.run(verify(read_rows(args.verify), read_rows(args.horde) if args.horde else None,
                                     read_rows(args.edges) if args.edges else None))
        print(json.dumps(summary, indent=2))
