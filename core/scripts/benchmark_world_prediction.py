"""Paired Play Lab measurements in disposable projects. No cloud model, pin or publication."""
import argparse
import asyncio
from collections import Counter
from contextlib import asynccontextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from time import perf_counter

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from ruojing.play_lab import LabRequest, Receipt, explore, load_lab
from ruojing.play_lab_search import Trace, action_key, next_route, signature
from ruojing.playtesting import DEVICE_INPUTS, LAB_CLOCK, PlayScenario, PlayStep
from ruojing.runtime.tools import ToolContext
from ruojing.services import Services
from ruojing.tools.playtest import PLAY_LAB_PREVIEW_KEY, record_ordinary_playtest, record_playtest
from ruojing.web_artifact import record_web_build
from ruojing.world_model import world_snapshot
from ruojing.world_prediction import _lookup_log

MODES = ("off", "shadow", "rank")


@dataclass(frozen=True)
class Task:
    template: str
    device: str
    seed: int
    goal: str
    route: tuple
    history: tuple = ()
    # Only fields explicitly identified by the corresponding game source.
    coordinates: tuple = ()
    coins: tuple = ()
    order_seed: int | None = None


TASKS = {
    "ice": Task("100e", "desktop", 17, "win", ("start", "right", "down", "right", "left"),
                (("start", "right", "up"),)),
    "touch": Task("100e", "mobile", 17, "win", ("start", "right", "down", "up", "down", "right", "left"),
                  (("start", "right", "up"),)),
    "courier": Task("d311", "desktop", 17, "win", (("start", 200), ("left", 1900))),
    "coins": Task("dsl", "desktop", 0, "win", (("right", 750), ("down", 500))),
    # cb01/src/rules.js uses metres for z and lane units for x. tx is an input target.
    "fog": Task("cb01", "desktop", 17, "explore", (("start", 110), ("left", 300)),
                ((("start", 160), ("right", 300)), (("start", 270), ("right", 300))), ("x", "z")),
}
DEFAULT_CASES = tuple(TASKS)

# Hold the controls, game rules and goals fixed across courier orders. The entry
# reads rules.json for the order, independently of the browser's random stream.
EXPANDED = {
    "coins-turn": Task("dsl", "desktop", 0, "win", (("up", 500), ("right", 500)), coins=((-2, 2),)),
    "coins-continue": Task("dsl", "desktop", 0, "win", (("down", 350),), coins=((0, -2.5),)),
    "coins-distance": Task("dsl", "desktop", 0, "win", (("left", 300),), coins=((-4, 0),)),
    "coins-two": Task("dsl", "desktop", 0, "win", (("right", 500), ("down", 500), ("left", 500)),
                      coins=((2, 0), (2, 2))),
    **{f"courier-{i}": Task("d311", "desktop", 17, "win", (("start", 200), ("right", 2800), ("down", 3400)),
                            order_seed=i * 2**30) for i in range(4)},
}
TASKS.update(EXPANDED)


def scenario(task, route):
    steps = []
    for item in route:
        name, ms = (item, 75) if isinstance(item, str) else item
        if task.device == "mobile" or name == "start":
            steps.append(PlayStep(action="touch" if task.device == "mobile" else "click",
                                  selector="#" + name, label=name, duration_ms=ms))
        else:
            steps.append(PlayStep(action="key", key="Arrow" + name.title(), label=name, duration_ms=ms))
    return PlayScenario(name="排序评测", seed=task.seed, device=task.device, steps=steps)


def target(task, state):
    """Extra checks on the browser's raw state. Never use simulation output here."""
    if task.template == "100e":
        return state.get("phase") == "won" and state.get("reached") is True and state.get("position") == 16
    if task.template == "d311":
        return (state.get("phase") == "won" and state.get("goal") == 3
                and type(state.get("delivered")) is int and state["delivered"] >= 3)
    if task.template == "dsl":
        fields = state.get("states")
        return (state.get("phase") == "over" and state.get("result") == "win"
                and isinstance(fields, dict) and type(fields.get("score")) is int
                and fields["score"] >= (len(task.coins) or 1))
    return (task.template == "cb01" and state.get("phase") == "run" and state.get("tx") == .6
            and type(state.get("x")) in (float, int) and state["x"] > 0)


def coordinates_only(left, right, fields):
    """Compare the two original signatures, including pinned values and JSON types."""
    if not fields or left == right:
        return False
    a, b = json.loads(left), json.loads(right)
    changed = False
    for key in fields:
        if any(type(s[0].get(key)) not in (float, int) for s in (a, b)):
            return False
        changed |= a[0][key] != b[0][key]
        del a[0][key], b[0][key]
    return changed and signature(a) == signature(b)


def lookup_reason(task, starts, action, observations):
    if action is None:
        return "known_prefix"
    if len(starts) != 1:
        return "ambiguous_prefix" if starts else "missing_prefix"
    step = json.loads(action)
    if step["action"] not in DEVICE_INPUTS[task.device]:
        return "not_input"
    start, = starts
    bucket = observations.get((start, action))
    if bucket:
        if len({row[0] for row in bucket.values()}) > 1:
            return "conflict"
        return "one_report" if len({rid for rid, _ in bucket}) == 1 else "multiple_reports"
    matching = [key for key in observations if key[1] == action]
    if not matching:
        def without_duration(key):
            data = json.loads(key)
            del data["duration_ms"]
            return signature(data)
        expected = without_duration(action)
        return ("different_duration" if any(without_duration(other) == expected
                                            for _, other in observations) else "unseen_input")
    # An upper bound on possible coverage, never a substitute for a matching state.
    reports = {rid for key in matching if coordinates_only(start, key[0], task.coordinates)
               for rid, _ in observations[key]}
    if reports:
        return "coordinates_multiple" if len(reports) >= 2 else "coordinates_one"
    return "other_state"


def classify(task, log):
    # Different tails may ask exactly the same question on one decision page.
    unique = {(page, starts, action): rows for page, starts, action, rows in log}
    return Counter(lookup_reason(task, starts, action, rows) for (_, starts, action), rows in unique.items())


@asynccontextmanager
async def sandbox():
    with TemporaryDirectory(prefix="rj-bench-") as folder:
        services = Services.create(Path(folder))
        try:
            yield services
        finally:
            await services.close_runtime(None)


def coin_source(source, coins):
    if not coins:
        return source
    marker = 'spawn Coin at (3, 2)\nwhen score >= 1 { end(win, "done") }'
    if source.count(marker) != 1:
        raise ValueError("coin fixture changed")
    spawns = "".join(f"spawn Coin at ({x}, {y})\n" for x, y in coins)
    return source.replace(marker, spawns + f'when score >= {len(coins)} {{ end(win, "done") }}')


async def install(services, task):
    store = services.storage
    if task.template == "dsl":
        sys.path.insert(0, str(CORE / "tests"))
        try:
            from test_dsl_headless_bots import HEALTHY
        finally:
            sys.path.pop(0)
        project = store.create_project("拾币", "dsl", "2d")
        pid = project["id"]
        services.ensure_scaffold(pid)
        store.write_game_file(pid, "main.rj", coin_source(HEALTHY, task.coins))
        build = await services.engine_for(project).export(store.game_dir(pid), target="web")
        if not build.ok:
            raise RuntimeError("DSL export failed: " + build.log[:300])
        record_web_build(store, pid, store.source_revision(pid), build.details["web_files"])
    else:
        record = services.templates.get("tpl_00000000" + task.template)
        pid = store.create_project(record.name, "web", record.dimension)["id"]
        for name, data in services.templates.files(record).items():
            if task.order_seed is not None and name == "src/rules.json":
                data = json.dumps(dict(json.loads(data), seed=task.order_seed), indent=2).encode()
            store.write_game_bytes(pid, name, data)
        if task.order_seed is not None:
            config = json.loads((store.game_dir(pid) / "src/rules.json").read_bytes())
            if config != dict(seed=task.order_seed, delivery_goal=3, time_limit=45):
                raise ValueError("unexpected courier configuration")
    return pid, store.game_revision(pid, verify_content=True)


async def prepare(services, task, *, virtual_clock=False):
    store = services.storage
    pid, revision = await install(services, task)
    ids, history = [], []
    for route in (*task.history, task.route):
        context = ToolContext(services, pid, role="playtester", verification_revision=revision)
        if virtual_clock:
            context.active_call_key = PLAY_LAB_PREVIEW_KEY
            report, _ = await record_playtest(context, scenario(task, route), lab_virtual_clock=True)
            history.append(Receipt.model_validate(report))
        else:
            report, _ = await record_ordinary_playtest(context, scenario(task, route))
        if not report["ok"]:
            raise RuntimeError(f"initial recording failed: {report.get('errors')}")
        ids.append(report["id"])
    return store.project_dir(pid), revision, tuple(reversed(ids)), tuple(reversed(history))


def digest(value):
    return sha256(signature(value).encode()).hexdigest()


def evidence(store, pid, history):
    model, reports = world_snapshot(store, pid, virtual_history=history)
    expected = "exploration" if history else "diagnostic"
    if not reports or any(source != expected for source, _ in reports) or store.baselines.regression_items(pid):
        raise RuntimeError("unexpected evidence or baseline")
    if history and (load_lab(store, pid, model.revision, [])[0] or world_snapshot(store, pid, include_lab=True)[1]):
        raise RuntimeError("virtual previews leaked into ordinary play")
    return model.revision, tuple(r["id"] for _, r in reports), digest(reports), Trace.read(reports[0][1])


def first_drift(ref, trace):
    return trace.first_drift(ref)


def common_steps(ref, trace):
    count = 0
    for original, played in zip(ref.keys, trace.keys):
        if original != played:
            break
        count += 1
    return count


def check_shadow(result, traces, model, reports):
    """Recompute off on each exact pre-decision history. Exclude later pages and the replay."""
    checks = []
    for d in result.decisions:
        idx = d.page - 1
        route = next_route(traces[:idx], result.goal, result.metric, model, reports=reports)
        expected = tuple(action_key(step) for step in route.steps) if route else None
        played = traces[idx].keys
        if expected != played or d.applied:
            raise RuntimeError(f"shadow changed the selected route on page {d.page}")
        common = common_steps(traces[0], traces[idx])
        check = dict(page=d.page, off=digest(expected), played=digest(played), common_steps=common,
                     prefix=digest(traces[idx].state_keys[:common + 1]),
                     reference=digest(traces[0].state_keys[:common + 1]))
        step = first_drift(traces[0], traces[idx])
        if step is not None:
            a, b = traces[0].states[step], traces[idx].states[step]
            check.update(first_drift=step, signals=result.trials[idx].signals, visible_differences=sorted(
                k for k in a.keys() | b.keys() if k not in a or k not in b or signature(a[k]) != signature(b[k])))
        checks.append(check)
    return checks


def outcome(task, original, result, traces):
    ref = traces[0]
    best = result.best_index
    replay = best is not None and 0 < best < len(traces) - 1 and traces[best].keys == traces[-1].keys
    repeated = (replay and not traces[-1].problem and not traces[best].problem
                and traces[best].report["id"] != traces[-1].report["id"]
                and traces[best].state_keys == traces[-1].state_keys)
    end = len(traces) - int(replay)
    hits, drift = [], Counter()
    if ref.state_keys != original.state_keys:
        drift["seed"] += 1
    for i, trace in enumerate(traces[1:end], 1):
        step = first_drift(ref, trace)
        if step is not None:
            drift["initial" if step == 0 else "prefix"] += 1
        if not trace.problem and target(task, trace.report["steps"][-1]["observation"]["state"]):
            hits.append(i)
    if replay and traces[best].state_keys != traces[-1].state_keys:
        drift["replay"] += 1
    success = (result.status == "confirmed" and repeated and best in hits
               and target(task, traces[-1].report["steps"][-1]["observation"]["state"]))
    return dict(status=result.status, success=success, pages=len(traces), first_target=hits[0] + 1 if hits else None,
                common_steps=[common_steps(ref, t) for t in traces[1:end]],
                best_page=best + 1 if best is not None else None,
                replay=bool(repeated) if replay else None, drift=drift, problems=sum(bool(t.problem) for t in traces),
                inputs=digest([t.keys for t in traces]), states=digest([t.state_keys for t in traces]))


async def measure(task, prepared, budget, mode, *, audit=None):
    source, revision, ids, history = prepared
    pid = source.name
    async with sandbox() as services:
        store = services.storage
        shutil.copytree(source, store.project_dir(pid))
        before = evidence(store, pid, history)
        if before[:2] != (revision, ids):
            raise RuntimeError("initial evidence changed")
        request = LabRequest(expected_revision=revision, route_id=ids[0], goal=task.goal, budget=budget, ordering=mode)
        log = []
        token = _lookup_log.set(log)
        try:
            started = perf_counter()
            result = await explore(services, pid, request, virtual_history=history)
            elapsed = round((perf_counter() - started) * 1000)
        finally:
            _lookup_log.reset(token)
        checked, traces = load_lab(store, pid, revision, [], virtual_clock=bool(history))
        if checked != result or evidence(store, pid, history)[:3] != before[:3]:
            raise RuntimeError("replay receipts failed validation or preview leaked into evidence")
        original, ref = before[3], traces[0]
        browsers = {t.report["performance"]["environment"]["browser"] for t in [original, *traces]}
        if (len(browsers) != 1 or original.keys != ref.keys or set(ids).intersection(t.report["id"] for t in traces)
                or original.problem or any(t.problem and t.drift_step is None for t in traces)):
            raise RuntimeError("unpaired browser or seed route")
        row = outcome(task, original, result, traces)
        row["seed_check"] = dict(browser=browsers.pop(), inputs=digest(ref.keys), recorded=digest(original.state_keys),
                                 replayed=digest(ref.state_keys), first_drift=first_drift(original, ref))
        if history:
            row["seed_check"]["virtual_ms"] = [s["virtual_ms"] for s in ref.report["steps"]]
        row.update(mode=mode, ms=elapsed, history=before[2], lookups=classify(task, log),
                   decisions=[d.model_dump(exclude_none=True, exclude={"reason", "rules_sha", "config_sha"})
                              for d in result.decisions])
        if task.template == "d311":
            row["delivered"] = [t.final.get("delivered") for t in traces]
            if task.order_seed is not None:
                row["stops"] = ref.report["initial"]["state"]["activeStops"]
                if any(d.logic_seed != task.order_seed for d in result.decisions if d.mapping == "courier-v1"):
                    raise RuntimeError("mismatched order seed")
        if task.coins:
            row["scores"] = [t.report["steps"][-1]["observation"]["state"]["states"]["score"] for t in traces]
        if task.coins or task.order_seed is not None:
            if target(task, ref.report["steps"][-1]["observation"]["state"]):
                raise RuntimeError("starting route already meets the goal")
            if row["success"]:
                row["winning_steps"] = [json.loads(k) for k in traces[result.best_index].keys]
        if mode == "shadow":
            model, reports = world_snapshot(store, pid, virtual_history=history)
            row["checks"] = check_shadow(result, traces, model, reports)
            if row["replay"] is False:
                row["replay_signals"] = result.trials[-1].signals
            if audit:
                audit(task, log, traces, reports, row)
        return row


async def run(args, output):
    clock = LAB_CLOCK if args.virtual_clock else "real"
    for name in args.cases:
        task = TASKS[name]
        async with sandbox() as services:
            prepared = await prepare(services, task, virtual_clock=args.virtual_clock)
            for i, budget in enumerate(args.budgets):
                if args.check_shadow:
                    row = await measure(task, prepared, budget, "shadow")
                    audit = dict(case=name, revision=prepared[1], seed=task.seed, device=task.device, budget=budget,
                                 clock=clock, seed_check=row["seed_check"], problems=row["problems"],
                                 checks=row["checks"], drift=row["drift"], decisions=row["decisions"],
                                 status=row["status"], replay=row["replay"], replay_signals=row.get("replay_signals", []))
                    output.write(json.dumps(audit, ensure_ascii=False) + "\n")
                    output.flush()
                    print(name, clock, budget, len(row["checks"]), "shadow decisions matched", row["drift"], flush=True)
                    continue
                offset = i % len(MODES)
                batch = {}
                for mode in MODES[offset:] + MODES[:offset]:
                    row = await measure(task, prepared, budget, mode)
                    batch[mode] = row
                    print(name, budget, mode, row["status"], row["success"], row["ms"], row["lookups"], flush=True)
                if len({row["history"] for row in batch.values()}) != 1:
                    raise RuntimeError("unpaired histories")
                pair = dict(case=name, device=task.device, seed=task.seed, revision=prepared[1], goal=task.goal, clock=clock,
                            budget=budget, runs=batch)
                if name in EXPANDED:
                    pair["level"] = level_spec(task)
                output.write(json.dumps(pair, ensure_ascii=False) + "\n")
                output.flush()


def level_spec(task):
    if task.coins:
        return dict(coins=[list(pos) for pos in task.coins], required=len(task.coins))
    return dict(order_seed=task.order_seed, required=3)


def validate_level(pair):
    task = EXPANDED[pair["case"]]
    rows = pair["runs"]
    if (not pair.get("revision") or pair.get("level") != level_spec(task) or pair["seed"] != task.seed
            or pair["goal"] != task.goal or pair["device"] != task.device):
        raise ValueError("unexpected level or seed")
    if task.order_seed is not None:
        stops = rows["off"]["stops"]
        if len(stops) != 5 or len(set(stops)) != 5 or any(row["stops"] != stops for row in rows.values()):
            raise ValueError("courier stops changed")
    shadow = rows["shadow"]
    check_shadow_measurement(task, pair["clock"], pair["budget"], shadow)
    played = {c["page"]: c["played"] for c in shadow["checks"]}
    for row in rows.values():
        if task.order_seed is not None and any(d.get("logic_seed") != task.order_seed
                for d in row["decisions"] if d.get("mapping") == "courier-v1"):
            raise ValueError("wrong prediction seed")
        progress = row["scores" if task.coins else "delivered"]
        if (len(progress) != row["pages"] or any(type(n) is not int or n < 0 for n in progress)
                or progress[0] >= pair["level"]["required"] or bool(row.get("winning_steps")) != row["success"]):
            raise ValueError("invalid progress or winning inputs")
        if row["success"]:
            best = row["best_page"]
            if (not 1 < best < row["pages"] or progress[best - 1] != progress[-1]
                    or progress[-1] < pair["level"]["required"]):
                raise ValueError("winning steps did not reach the required count")
            keys = [signature(s) for s in row["winning_steps"]]
            if row["pages"] == 3:
                start = [action_key(step) for step in scenario(task, task.route).steps]
                if row["inputs"] != digest([start, keys, keys]):
                    raise ValueError("inconsistent winning inputs")
            if row["inputs"] == shadow["inputs"] and played.get(best) != digest(keys):
                raise ValueError("winning inputs disagree with shadow page")
            decision = next((d for d in row["decisions"] if d["page"] == best), None)
            if decision and (decision["applied"] or decision["proposed"] == 1):
                if decision["candidate_key"] != digest(keys)[:16]:
                    raise ValueError("winner does not match the selected candidate")


def winning_routes(pairs):
    """Deduplicate full inputs across budgets and modes, never across scenarios."""
    winners = {}
    for pair in pairs:
        name = pair["case"]
        task = EXPANDED[name]
        for mode, row in pair["runs"].items():
            if not row["success"]:
                continue
            steps = [PlayStep(label="复测", **s) for s in row["winning_steps"]]
            route = PlayScenario(name="获胜路线真实时间复测", seed=task.seed, device=task.device, steps=steps)
            keys = [action_key(s) for s in steps]
            if keys != [signature(s) for s in row["winning_steps"]]:
                raise ValueError("altered winning input")
            key = name, digest(keys)
            entry = winners.setdefault(key, (route, pair["revision"], row["seed_check"]["browser"], []))
            entry[-1].append([pair["budget"], mode])
    return winners


def real_summary(pairs, rows):
    expected = winning_routes(pairs)
    stops = {p["case"]: p["runs"]["off"].get("stops") for p in pairs}
    passed = 0
    for row in rows:
        key = row["case"], row["inputs"]
        if key not in expected:
            raise ValueError("unknown or duplicate real-time route")
        task = EXPANDED[row["case"]]
        _, revision, browser, sources = expected.pop(key)
        if (row["clock"] != "real" or row["revision"] != revision or row["browser"] != browser
                or row["seed"] != task.seed or row["device"] != task.device or not row["states"]
                or sorted(row["sources"]) != sorted(sources)
                or task.order_seed is not None and row["final"].get("activeStops") != stops[row["case"]]
                or row["target"] is not target(task, row["final"])):
            raise ValueError("inconsistent real-time check")
        passed += int(row["target"])
    if expected:
        raise ValueError("missing real-time route")
    return dict(routes=len(rows), passed=passed)


async def recheck_wins(pairs, output):
    """Independent wall-time check after all virtual searches. Never add results to the paired history."""
    summarize(pairs)
    if not pairs or any(p["case"] not in EXPANDED or p["clock"] != LAB_CLOCK for p in pairs):
        raise ValueError("expected expanded virtual measurements")
    for (name, inputs), (route, expected, browser, sources) in winning_routes(pairs).items():
        task = EXPANDED[name]
        async with sandbox() as services:
            pid, revision = await install(services, task)
            if expected != revision:
                raise RuntimeError("game revision changed")
            context = ToolContext(services, pid, role="playtester", verification_revision=revision)
            summary, _ = await record_ordinary_playtest(context, route)
            _, ids, _, trace = evidence(services.storage, pid, ())
            report = trace.report
            if (trace.problem or ids != (summary["id"],) or digest(trace.keys) != inputs
                    or report.get("evidence_scope") or "virtual_clock" in report["capture_environment"]
                    or report["performance"]["environment"]["browser"] != browser):
                raise RuntimeError("incomplete or incompatible real-time check")
            final = report["steps"][-1]["observation"]["state"]
            row = dict(case=name, revision=revision, browser=browser, seed=task.seed, device=task.device,
                       inputs=inputs, sources=sources, clock="real", states=digest(trace.state_keys),
                       target=target(task, final), final=final)
            print(json.dumps(row, ensure_ascii=False), file=output, flush=True)
            print(name, inputs[:16], row["target"], flush=True)


def check_seed(task, clock, seed):
    steps = scenario(task, task.route).steps
    if not seed["browser"] or seed["inputs"] != digest([action_key(step) for step in steps]):
        raise ValueError("unpaired seed inputs or browser")
    different = seed["recorded"] != seed["replayed"]
    first = seed["first_drift"]
    if (not seed["recorded"] or not seed["replayed"] or different != (first is not None)
            or first is not None and (type(first) is not int or not 0 <= first <= len(steps))):
        raise ValueError("inconsistent seed signatures")
    if clock == LAB_CLOCK:
        # Fixed routes use only single keys, touches and clicks. Include the initial 100 ms.
        expected = []
        at = 100
        for step in steps:
            at += step.duration_ms + 100
            expected.append(at)
        if seed.get("virtual_ms") != expected:
            raise ValueError("unexpected virtual sample times")
    elif "virtual_ms" in seed:
        raise ValueError("virtual sample on a real page")
    return different


def check_shadow_measurement(task, clock, budget, row):
    """Recompute drift and verify that every shadow choice followed the original policy."""
    checks = row["checks"]
    if (not checks or len(checks) > budget - 2
            or [c["page"] for c in checks] != list(range(2, 2 + len(checks)))
            or [c["page"] for c in checks] != [d["page"] for d in row["decisions"]]
            or any(d["applied"] for d in row["decisions"])
            or "common_steps" in row and row["common_steps"] != [c["common_steps"] for c in checks]):
        raise ValueError("inconsistent shadow decisions")
    drift = Counter()
    if check_seed(task, clock, row["seed_check"]):
        drift["seed"] += 1
    for check in checks:
        step = check.get("first_drift")
        if (not check["off"] or check["off"] != check["played"] or not check["prefix"] or not check["reference"]
                or not 0 <= check["common_steps"] <= len(task.route)
                or (check["prefix"] != check["reference"]) != (step is not None)
                or step is not None and not 0 <= step <= check["common_steps"]):
            raise ValueError("inconsistent prefix signatures")
        if step is not None:
            drift["initial" if step == 0 else "prefix"] += 1
    if row["replay"] is False:
        drift["replay"] += 1
    if dict(drift) != row["drift"]:
        raise ValueError("inconsistent drift counts")
    return drift


def compare_clocks(rows):
    """Compare within-clock drift. A real trace is never the reference for a virtual page."""
    grouped = {}
    for row in rows:
        name, clock, budget = row["case"], row["clock"], row["budget"]
        group = grouped.setdefault((name, budget), {})
        if clock not in ("real", LAB_CLOCK) or clock in group:
            raise ValueError("unknown or duplicate clock")
        group[clock] = row
    if not grouped:
        raise ValueError("empty clock comparison")
    result = {}
    for (name, budget), group in grouped.items():
        if set(group) != {"real", LAB_CLOCK}:
            raise ValueError("incomplete clock comparison")
        task = TASKS[name]
        pair = result[f"{name}/{budget}"] = {}
        for clock, row in group.items():
            seed, checks = row["seed_check"], row["checks"]
            if (row["seed"] != task.seed or row["device"] != task.device
                    or not row["revision"] or row["revision"] != group["real"]["revision"]
                    or seed["browser"] != group["real"]["seed_check"]["browser"]):
                raise ValueError("unpaired route or browser")
            drift = check_shadow_measurement(task, clock, budget, row)
            pair[clock] = dict(seed=drift["seed"], initial=drift["initial"], prefix=drift["prefix"],
                               candidates=len(checks), shared=sum(c["common_steps"] > 0 for c in checks),
                               replay=row["replay"], status=row["status"])
    return result


def summarize(pairs):
    """Keep failed tasks in the denominator and don't pool shadow and rank lookups."""
    seen = set()
    clocks = set()
    levels = {}
    by_mode = {mode: Counter(drift_seed=0, drift_initial=0, drift_prefix=0, drift_replay=0) for mode in MODES}
    shadow_lookups, changes = Counter(), Counter()
    for pair in pairs:
        clocks.add(pair.get("clock", "real"))
        if len(clocks) != 1 or not clocks <= {"real", LAB_CLOCK}:
            raise ValueError("mixed or unknown clocks")
        key = pair["case"], pair["device"], pair["seed"], pair["budget"]
        rows = pair["runs"]
        if key in seen or set(rows) != set(MODES) or len({r["history"] for r in rows.values()}) != 1:
            raise ValueError("duplicate or unpaired task")
        seen.add(key)
        if pair["case"] in EXPANDED:
            validate_level(pair)
            ref = rows["off"]
            conditions = (pair["revision"], ref["seed_check"]["browser"], ref["history"], ref.get("stops"))
            if levels.setdefault(pair["case"], conditions) != conditions:
                raise ValueError("changed version, browser, history or stops across budgets")
        if "clock" in pair:
            seeds = [r["seed_check"] for r in rows.values()]
            if len({(s["browser"], s["recorded"]) for s in seeds}) != 1:
                raise ValueError("unpaired recording or browser")
        for mode, row in rows.items():
            if "clock" in pair:
                changed = check_seed(TASKS[pair["case"]], pair["clock"], row["seed_check"])
                if (row["drift"].get("seed", 0) != int(changed)
                        or len(row["common_steps"]) != row["pages"] - 1 - int(row["replay"] is not None)):
                    raise ValueError("inconsistent drift or candidate count")
            if (row["mode"] != mode or row["pages"] > pair["budget"]
                    or row["success"] and (row["status"] != "confirmed" or row["replay"] is not True)
                    or mode != "rank" and any(d["applied"] for d in row["decisions"])):
                raise ValueError("invalid mode, budget or confirmation")
            stats = by_mode[mode]
            stats.update(tasks=1, successes=int(row["success"]), pages=row["pages"], ms=row["ms"],
                         replays=int(row["replay"] is not None), matched=int(row["replay"] is True),
                         problems=row["problems"])
            stats.update({"drift_" + key: n for key, n in row["drift"].items()})
            if "common_steps" in row:
                stats["shared"] += sum(n > 0 for n in row["common_steps"])
            for d in row["decisions"]:
                stats.update(decisions=1, proposed_change=int(d["proposed"] > 1), applied=int(d["applied"]),
                             fallback=int(d["strategy"] == "fallback"))
        off, shadow, rank = (rows[mode] for mode in MODES)
        changes.update(shadow_input_changes=int(off["inputs"] != shadow["inputs"]),
                       shadow_state_changes=int(off["states"] != shadow["states"]),
                       rank_gains=int(rank["success"] and not off["success"]),
                       rank_losses=int(off["success"] and not rank["success"]))
        shadow_lookups.update(shadow["lookups"])
    if (len({r[0] for r in levels.values()}) != len(levels)
            or len({frozenset(r[3]) for r in levels.values() if r[3]}) != sum(bool(r[3]) for r in levels.values())):
        raise ValueError("duplicate expanded revision or courier order")
    return dict(modes=by_mode, paired=changes, shadow_lookups=shadow_lookups)


def report(paths, real_checks=None):
    pairs = [json.loads(line) for path in paths for line in path.read_text("utf-8").splitlines()]
    if not pairs:
        raise ValueError("no complete pairs")
    totals = summarize(pairs)
    for name in sorted({p["case"] for p in pairs}):
        print(name, json.dumps(summarize(p for p in pairs if p["case"] == name)))
    if all(p["case"] in EXPANDED for p in pairs):
        for budget in sorted({p["budget"] for p in pairs}):
            print("budget", budget, json.dumps(summarize(p for p in pairs if p["budget"] == budget)))
        winners = winning_routes(pairs)
        print("distinct winning routes", len(winners))
        print("distinct winning inputs", len({inputs for _, inputs in winners}))
    if real_checks:
        if any(p["case"] not in EXPANDED or p["clock"] != LAB_CLOCK for p in pairs):
            raise ValueError("expected expanded virtual measurements")
        checks = [json.loads(line) for line in real_checks.read_text("utf-8").splitlines()]
        print("real time", json.dumps(real_summary(pairs, checks)))
    print("total", json.dumps(totals, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--virtual-clock", action="store_true",
                        help="Record fresh, separate Play Lab previews and replay them at 60 Hz in disposable projects")
    parser.add_argument("--real-checks", type=Path, help="Validate saved real-time checks with --summarize")
    cases = parser.add_mutually_exclusive_group()
    cases.add_argument("--cases", nargs="+", choices=TASKS, default=DEFAULT_CASES)
    cases.add_argument("--expanded", action="store_true", help="Four new coin layouts and four new courier orders")
    cases.add_argument("--recheck-wins", type=Path, help="Replay distinct winners from expanded virtual pairs in real time")
    parser.add_argument("--budgets", nargs="+", type=int, choices=(3, 5, 6), default=[3, 5, 6])
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path, help="New JSONL file, one complete pair per line")
    files.add_argument("--check-shadow", type=Path, help="New JSONL file for same-history shadow checks only")
    files.add_argument("--summarize", nargs="+", type=Path, help="Only read existing paired results")
    files.add_argument("--compare-clocks", nargs=2, type=Path, help="Compare real and virtual --check-shadow logs")
    options = parser.parse_args()
    if options.real_checks and not options.summarize:
        parser.error("--real-checks requires --summarize")
    if options.expanded:
        options.cases = tuple(EXPANDED)
    if options.virtual_clock and not (options.output or options.check_shadow):
        parser.error("--virtual-clock is only for new measurements")
    if options.recheck_wins:
        if not options.output or options.virtual_clock:
            parser.error("--recheck-wins requires --output and real time")
        pairs = [json.loads(line) for line in options.recheck_wins.read_text("utf-8").splitlines()]
        with options.output.open("x", encoding="utf-8") as out:
            asyncio.run(recheck_wins(pairs, out))
    elif options.output or options.check_shadow:
        with (options.output or options.check_shadow).open("x", encoding="utf-8") as out:
            asyncio.run(run(options, out))
        if options.output:
            report([options.output])
    elif options.compare_clocks:
        print(json.dumps(compare_clocks(json.loads(line) for path in options.compare_clocks
                                        for line in path.read_text("utf-8").splitlines()), indent=2))
    else:
        report(options.summarize, options.real_checks)
