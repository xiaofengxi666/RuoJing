"""Hold out new Fog Rush input histories and validate first-gate reconstruction."""
import argparse
import asyncio
from dataclasses import asdict
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.playtest_assets import source_manifest
from ruojing.playtest_dependencies import DependencyTrace
from ruojing.playtesting import LAB_CLOCK
from ruojing.web_artifact import public_web_files, staged_web_files
from ruojing.world.gate_history import GateAbstention, reconstruct_gate
from ruojing.world.model import world_snapshot
from scripts.verify_fog_boundary import run_probe
from scripts.verify_fog_gate import GATE_TICK, read_rows, timed_plan
from scripts.verify_fog_steering import (
    REVISION, TASK, TEMPLATE, action_key, checked_pages, digest, install, measure, read_steering,
    sample_plan, sandbox, source_hashes,
)


# Actions are issued after the preceding tick, then left in effect until the
# listed tick. None of these prefixes uses the earlier study's start at tick 5.
HISTORIES = {
    "plain": (("start", 9), ("right", 59), ("right", 100)),
    "prior": (("start", 9), ("left", 59), ("right", 100)),
    "late": (("start", 9), ("left", 59), ("right", 102)),
    "grow": (("start", 12), ("right", 38)),
    "edge": (("start", 13), ("left", 38), ("right", 93)),
    "boost": (("start", 13), ("left", 24), ("pulse", 38), ("right", 93)),
    "turns": (("start", 8), ("right", 25), ("left", 42), ("right", 55), ("left", 69), ("right", 99)),
    "active": (("start", 8), ("right", 35), ("pulse", 56)),
}


def routes():
    rule = read_steering(TEMPLATE)
    plans = {}
    for name, prefix in HISTORIES.items():
        for arm in ("left", "wait"):
            sequence = (*prefix, (arm, GATE_TICK))
            plans[f"{name}/{arm}"] = timed_plan(sequence, rule, "雾潮加成重建")
    return plans


# Only the temporary browser entry gets this getter. The rules, inputs and
# public inspect function do not change. Never pass this record to reconstruction.
PROBE = b"""
window.__fogReadGate = () => ({view: window.__ruojingInspect(), raw: structuredClone(state)})
"""


class GateProbe:
    async def arm(self, cdp):
        self.before = await cdp.evaluate("window.__fogReadGate()")

    async def finish(self, cdp):
        self.after = await cdp.evaluate("window.__fogReadGate()")


def snapshot(reading, view):
    raw = reading["raw"]
    if digest(reading["view"]) != digest(view) or raw["phase"] != "run" or raw["squad"] != view["squad"]:
        raise ValueError("unpaired gate read")
    door = raw["gates"][0]
    events = [e for e in raw["events"] if e["type"] == "gate"]
    return dict(t=raw["t"], left=door["left"]["value"], right=door["right"]["value"],
                passed=door["passed"], events=events, raw_sha256=digest(raw))


async def measure_hidden(plans, pages, browser_id, output):
    async with sandbox() as services:
        store = services.storage
        pid, revision = await install(services, TASK)
        browser = services.engine_for(store.get_project(pid)).browser()
        if not browser or revision != REVISION:
            raise ValueError("missing browser or changed project")
        files = public_web_files(store.list_game_files(pid))
        with staged_web_files(store.game_dir(pid), files) as root, TemporaryDirectory() as work:
            if source_hashes(root) != source_hashes(TEMPLATE):
                raise ValueError("unreviewed entry")
            with (root / "src/main.js").open("ab") as stream:
                stream.write(PROBE)
            manifest = source_manifest(root)
            for i, (name, plan) in enumerate(plans.items()):
                probe, trace = GateProbe(), DependencyTrace(manifest)
                page, states = await run_probe(browser, root, Path(work) / str(i), plan, manifest, trace,
                                               probe, browser_id)
                if digest(states) != digest(pages[name]) or page.get("nonfinite_state"):
                    raise ValueError(f"isolated probe differs from original: {name}")
                row = dict(name=name, revision=revision, browser=browser_id, clock=LAB_CLOCK,
                           device=plan.device, seed=plan.seed, viewport=[plan.width, plan.height],
                           entry=manifest["src/main.js"]["hash"], rules=manifest["src/rules.js"]["hash"],
                           inputs=digest([action_key(s) for s in plan.steps]), public=digest(states),
                           virtual_ms=[s["virtual_ms"] for s in page["steps"]],
                           before=snapshot(probe.before, states[-2]), after=snapshot(probe.after, states[-1]))
                print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
                print("read", name, flush=True)
        if (store.game_revision(pid, verify_content=True) != revision or store.baselines.regression_items(pid)
                or world_snapshot(store, pid, include_lab=True)[1]):
            raise ValueError("isolated probe changed source or evidence")


async def predict(rows, plans, pages):
    """No probe input. The two complete public prefixes must agree before we slice either one."""
    forecasts = {}
    first = {r["name"]: r for r in rows if r["run"] == 1}
    for name in HISTORIES:
        left, wait = name + "/left", name + "/wait"
        plan, control = plans[left], plans[wait]
        if (plan.steps[:-1] != control.steps[:-1] or digest(pages[left][:-1]) != digest(pages[wait][:-1])
                or plan.steps[-1].duration_ms != control.steps[-1].duration_ms
                or plan.steps[-1].key != "ArrowLeft" or control.steps[-1].action != "wait"):
            raise ValueError(f"unpaired history: {name}")
        row = first[left]
        prefix = plan.model_copy(update=dict(steps=plan.steps[:-1]))
        try:
            result = await reconstruct_gate(
                TEMPLATE, prefix, revision=row["revision"], clock=row["clock"],
                virtual_ms=row["virtual_ms"][:-1], states=pages[left][:-1],
                candidates=(plan.steps[-1], control.steps[-1]))
            forecasts[name] = asdict(result)
        except GateAbstention as error:
            forecasts[name] = dict(abstention=str(error))
    return forecasts


def validate_probes(records, plans, pages, browser):
    rule = read_steering(TEMPLATE)
    entry = sha256((TEMPLATE / "src/main.js").read_bytes() + PROBE).hexdigest()
    rules = source_hashes(TEMPLATE)["src/rules.js"]
    if [r["name"] for r in records] != list(plans):
        raise ValueError("missing or reordered gate observations")
    reads, prefixes = {}, {}
    for row in records:
        key = row["name"]
        name, _ = key.split("/")
        plan, states = plans[key], pages[key]
        if (row["browser"] != browser or row["clock"] != LAB_CLOCK or row["revision"] != REVISION
                or row["entry"] != entry or row["rules"] != rules or row["seed"] != plan.seed
                or row["device"] != plan.device or row["viewport"] != [plan.width, plan.height]
                or row["inputs"] != digest([action_key(s) for s in plan.steps])
                or row["virtual_ms"] != [t for t, _ in sample_plan(plan, rule)]
                or row["public"] != digest(states)):
            raise ValueError(f"unpaired gate observation: {key}")
        before, after = row["before"], row["after"]
        if digest(prefixes.setdefault(name, before)) != digest(before):
            raise ValueError(f"hidden state drift: {name}")
        for point in (before, after):
            value = point.get("left")
            if (not re.fullmatch("[0-9a-f]{64}", point.get("raw_sha256", ""))
                    or type(value) not in (float, int) or not 5 <= value <= 25 or point.get("right") != 2):
                raise ValueError(f"invalid gate reading: {key}")
        side = after["passed"]
        event = dict(type="gate", index=0, side=side, before=states[-2]["squad"], after=states[-1]["squad"])
        if (before["t"] != HISTORIES[name][-1][1] or before["passed"] is not None or before["events"] != []
                or after["t"] != GATE_TICK or side not in ("left", "right")
                or states[-2]["gatesPassed"] != [] or states[-1]["gatesPassed"] != [side]
                or digest(after["events"]) != digest([event])):
            raise ValueError(f"inconsistent gate event: {key}")
        reads[key] = row
    return reads


def compare(forecasts, reads, pages):
    totals = dict(covered=0, abstained=0, current_exact=0, settled_exact=0, side_exact=0,
                  squad_exact=0, gain_exact=0, frozen_gain_exact=0)
    cases, groups = {}, {}
    for name, prediction in forecasts.items():
        left, wait = name + "/left", name + "/wait"
        start = pages[left][-2]
        groups.setdefault(digest(start), []).append(name)
        before = reads[left]["before"]
        actual = [pages[key][-1]["squad"] for key in (left, wait)]
        gain = actual[0] - actual[1]
        row = cases[name] = dict(tick=before["t"], left_value=before["left"], squad=actual[0],
                                 wait=actual[1], gain=gain, arms={})
        if "abstention" in prediction:
            row["abstention"] = prediction["abstention"]
            totals["abstained"] += 1
            continue
        totals["covered"] += 1
        row["current_exact"] = (prediction["tick"] == before["t"] and prediction["left_value"] == before["left"]
                                and prediction["right_multiplier"] == before["right"])
        totals["current_exact"] += row["current_exact"]
        # Keep the same forecast of the gate side but freeze its value at the fork.
        frozen, projected = [], []
        for key, outcome in zip((left, wait), prediction["outcomes"], strict=True):
            last = reads[key]["after"]
            arm = dict(side=last["passed"], left_value=last["left"],
                       settled_exact=last["left"] == outcome["left_value"],
                       side_exact=last["passed"] == outcome["side"],
                       squad_exact=pages[key][-1]["squad"] == outcome["squad"])
            row["arms"][key.split("/")[1]] = arm
            for metric in ("settled_exact", "side_exact", "squad_exact"):
                totals[metric] += arm[metric]
            projected.append(outcome["squad"])
            frozen.append(start["squad"] + math.trunc(prediction["left_value"]) if outcome["side"] == "left"
                          else start["squad"] * prediction["right_multiplier"])
        row.update(predicted_gain=projected[0] - projected[1], frozen_gain=frozen[0] - frozen[1])
        totals["gain_exact"] += row["predicted_gain"] == gain
        totals["frozen_gain_exact"] += row["frozen_gain"] == gain
    return dict(totals=totals, cases=cases, identical_public_starts=[v for v in groups.values() if len(v) > 1])


async def verify(rows, records, saved=None):
    plans = routes()
    prefixes = {}
    pages = checked_pages(rows, plans, read_steering(TEMPLATE), prefixes=prefixes)
    forecasts = await predict(rows, plans, pages)
    if saved is not None and digest(saved) != digest(forecasts):
        raise ValueError("reconstructed forecasts differ from the saved predictions")
    reads = validate_probes(records, plans, pages, rows[0]["browser"])
    return dict(browser=rows[0]["browser"], pages=len(rows), replays=len(plans), probe_pages=len(records),
                nonempty_prefixes=len(prefixes) - 1, histories=len(HISTORIES), saved_checked=saved is not None,
                **compare(forecasts, reads, pages))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path, help="Record the original routes twice")
    files.add_argument("--routes", type=Path, help="Read the fixed original browser measurements")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--probe", type=Path, help="Record read-only browser gate values in a new file")
    modes.add_argument("--verify", type=Path, help="Compare reconstruction with saved browser gate values")
    parser.add_argument("--forecasts", type=Path, help="Write new predictions, or require identical ones with --verify")
    args = parser.parse_args()
    plans = routes()
    if args.output:
        if args.probe or args.verify or args.forecasts:
            parser.error("record the original routes first, then supply --routes")
        with args.output.open("x", encoding="utf-8") as output:
            asyncio.run(measure(output, plans=plans))
    rows = read_rows(args.output or args.routes)
    if args.verify:
        saved = json.loads(args.forecasts.read_text("utf-8")) if args.forecasts else None
        print(json.dumps(asyncio.run(verify(rows, read_rows(args.verify), saved)), indent=2))
    else:
        pages = checked_pages(rows, plans, read_steering(TEMPLATE))
        if args.forecasts:
            forecasts = asyncio.run(predict(rows, plans, pages))
            with args.forecasts.open("x", encoding="utf-8") as output:
                print(json.dumps(forecasts, indent=2), file=output)
        if args.probe:
            with args.probe.open("x", encoding="utf-8") as output:
                asyncio.run(measure_hidden(plans, pages, rows[0]["browser"], output))
