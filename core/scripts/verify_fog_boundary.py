"""Intervene on one internal coordinate in disposable Fog Rush pages, never ordinary reports."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.playtest_assets import source_manifest
from ruojing.playtest_dependencies import DependencyTrace
from ruojing.playtesting import run_scenario
from ruojing.web_artifact import public_web_files, staged_web_files
from ruojing.web_rules import RuleSuite, read_rules, run_rule_worker
from ruojing.world_experiments import _check_intervention, _matches_environment
from scripts.verify_fog_steering import (
    LAB_CLOCK, REVISION, TASK, TEMPLATE, action_key, checked_pages, digest, displayed, install, read_steering,
    replay_plan, routes, sample_plan, sandbox, source_hashes,
)

# Both alternatives are displayed as 0.47. The ten-tick boundary is 7/15.
VALUES = (None, .466, .474)
ACTION, IDLE = "reverse-10/2", "wait-right-230"
ARMS = [(name, value) for name in (ACTION, IDLE) for value in VALUES]
ORDER = ARMS + ARMS[::-1]
# Only the staged entry gets the probe. No synthetic input and no change to step().
PROBE = b"""
window.__fogRead = () => ({view: window.__ruojingInspect(), raw: structuredClone(state)})
window.__fogArm = x => {
  const before = window.__fogRead()
  if (x !== null) state.x = x
  return [before, window.__fogRead()]
}
"""


class Probe:
    def __init__(self, value):
        self.value = value

    async def arm(self, cdp):
        self.before, self.ready = await cdp.evaluate(f"window.__fogArm({json.dumps(self.value)})")

    async def finish(self, cdp):
        self.end = await cdp.evaluate("window.__fogRead()")


def arm_record(probe, initial):
    before, ready = probe.before, probe.ready
    old = before["raw"]
    new_x = old["x"] if probe.value is None else probe.value
    if digest(ready["raw"]) != digest(dict(old, x=new_x)):
        raise ValueError("intervention changed other internal fields")
    _check_intervention(dict(state=initial), dict(state=before["view"]), dict(state=ready["view"]),
                        "x", initial["x"] if probe.value is None else .47)
    return dict(original=digest(old), original_x=old["x"], x=new_x, t=old["t"], view=ready["view"],
                final_x=probe.end["raw"]["x"], final_t=probe.end["raw"]["t"], final=probe.end["view"])


async def run_probe(browser, root, folder, route, manifest, trace, probe, browser_id):
    """Keep isolated measurements under the same input, source and clock checks."""
    page = await run_scenario(browser, root, folder, route, allowed_files=manifest,
                              dependency_trace=trace, boundary_probe=probe, source_locations=False,
                              capture_frames=False, require_performance=False,
                              lab_timing=True, lab_virtual_clock=True)
    env = page.get("capture_environment", {})
    if (not page["ok"] or not page["evaluated"] or page.get("blocked_inputs") or page.get("blocked_requests")
            or page.get("control_settle_timeouts") or not _matches_environment(route, env)
            or env.get("virtual_clock") != LAB_CLOCK or page["device"] != TASK.device
            or page["performance"]["environment"]["browser"] != browser_id
            or any(s.get("reloaded") for s in page["steps"])
            or page["input_actions"] != [s.action for s in route.steps if s.action != "wait"]
            or [s["action"] for s in page["steps"]] != [s.model_dump() for s in route.steps]
            or not trace.report("index.html")["complete"]
            or not all(trace.verified_load(p) for p in ("src/main.js", "src/rules.js"))):
        raise ValueError(f"invalid isolated page: {page.get('errors')}, {trace.issues}")
    states = [page["initial"]["state"], *(s["observation"]["state"] for s in page["steps"])]
    return page, states


async def measure(plans, pages, browser_id, output):
    async with sandbox() as services:
        store = services.storage
        pid, revision = await install(services, TASK)
        browser = services.engine_for(store.get_project(pid)).browser()
        if not browser or revision != REVISION:
            raise ValueError("missing browser or changed template")
        files = public_web_files(store.list_game_files(pid))
        with staged_web_files(store.game_dir(pid), files) as root, TemporaryDirectory() as work:
            if source_hashes(root) != source_hashes(TEMPLATE):
                raise ValueError("entry or rule bytes changed")
            with (root / "src/main.js").open("ab") as stream:
                stream.write(PROBE)
            manifest = source_manifest(root)
            for i, (name, value) in enumerate(ORDER):
                route = plans[name]
                probe, trace = Probe(value), DependencyTrace(manifest)
                page, states = await run_probe(browser, root, Path(work) / str(i), route, manifest, trace,
                                               probe, browser_id)
                if digest(states[:-1]) != digest(pages[name][:-1]) or digest(states[-1]) != digest(probe.end["view"]):
                    raise ValueError("unpaired prefix or probe")
                row = dict(index=i, name=name, value=value, revision=revision, clock=LAB_CLOCK, browser=browser_id,
                           entry=manifest["src/main.js"]["hash"], rules=manifest["src/rules.js"]["hash"],
                           virtual_ms=[s["virtual_ms"] for s in page["steps"]],
                           prefix=digest(states[:-1]), inputs=digest([action_key(s) for s in route.steps]),
                           **arm_record(probe, states[-2]))
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                print(i, name, value, row["view"]["x"], row["final"]["x"], flush=True)
        if store.game_revision(pid, verify_content=True) != revision or store.baselines.regression_items(pid):
            raise ValueError("original project changed")


# Only the isolated QuickJS copy accepts this one extra action. All actual
# movement is still computed by the bundled step function.
SET_X = """
const originalStep = step;
step = (state, action) => action?.type === 'study-x'
  ? {...state, x: action.value} : originalStep(state, action);
"""


def validate(rows, plans, pages, browser, rule):
    entry = sha256((TEMPLATE / "src/main.js").read_bytes() + PROBE).hexdigest()
    rules = source_hashes(TEMPLATE)["src/rules.js"]
    if len(rows) != len(ORDER) or len({r["original"] for r in rows}) != 1:
        raise ValueError("incomplete trial or hidden prefix drift")
    arms = {}
    for i, ((name, value), row) in enumerate(zip(ORDER, rows, strict=True)):
        plan, observed = plans[name], pages[name]
        schedule = list(sample_plan(plan, rule))
        _, prefix, end = replay_plan(plan, rule, intervention_x=value)
        before, after = prefix["expect"], end["expect"]
        original = before["x"]
        x = original if value is None else value
        view = dict(observed[-2], x=displayed(x, rule.precision))
        final = dict(observed[-1], x=displayed(after["x"], rule.precision))
        if (row["index"] != i or row["name"] != name or row["value"] != value
                or row["revision"] != REVISION or row["clock"] != LAB_CLOCK or row["browser"] != browser
                or row["entry"] != entry or row["rules"] != rules or len(row["original"]) != 64
                or row["prefix"] != digest(observed[:-1]) or row["inputs"] != digest([action_key(s) for s in plan.steps])
                or row["virtual_ms"] != [t for t, _ in schedule] or row["original_x"] != original
                or row["t"] != before["t"] or row["final_t"] != after["t"]
                or row["x"] != x or row["final_x"] != after["x"]
                or digest(row["view"]) != digest(view) or digest(row["final"]) != digest(final)
                or value is None and digest(final) != digest(observed[-1])):
            raise ValueError(f"unpaired or unexpected intervention {i}")
        prediction = rule.estimate(view, plan.steps[-1], schedule[-1][1])
        if not prediction:
            raise ValueError("unmapped intervention")
        arm = dict(x=x, shown=view["x"], reach=prediction["reach"], end=row["final_x"], shown_end=final["x"])
        if arms.setdefault((name, value), arm) != arm:
            raise ValueError("unrepeatable intervention")
    return [arms[key] for key in ARMS]


async def verify(rows, plans, pages, browser, rule):
    arms = validate(rows, plans, pages, browser, rule)
    suite = RuleSuite(seed=TASK.seed, routes=[
        dict(name=f"arm-{i}", **list(replay_plan(plans[name], rule, intervention_x=value))[-1])
        for i, (name, value) in enumerate(ARMS)])
    source, config = read_rules(TEMPLATE)
    results = await run_rule_worker(dict(source=source + SET_X, config=config, suite=suite.model_dump()))
    tests = results["routes"]
    if ([r["name"] for r in tests] != [r.name for r in suite.routes]
            or not all(r["passed"] and r["repeatable"] for r in tests)):
        raise ValueError("QuickJS disagrees with controlled intervention")
    return dict(pages=len(rows), replays=len(arms), action=arms[:len(VALUES)], wait=arms[len(VALUES):])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--routes", type=Path, required=True)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path)
    files.add_argument("--verify", type=Path)
    args = parser.parse_args()
    rows = [json.loads(line) for line in args.routes.read_text("utf-8").splitlines()]
    plans = routes()
    rule = read_steering(TEMPLATE)
    pages = checked_pages(rows, plans, rule)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            asyncio.run(measure(plans, pages, rows[0]["browser"], out))
    records = [json.loads(line) for line in (args.output or args.verify).read_text("utf-8").splitlines()]
    print(json.dumps(asyncio.run(verify(records, plans, pages, rows[0]["browser"], rule)), indent=2))
