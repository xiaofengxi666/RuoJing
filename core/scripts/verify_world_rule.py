"""Check a source-derived dock purchase rule in QuickJS and real, isolated browser pages."""
import argparse
import asyncio
from hashlib import sha256
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.benchmark_world_prediction import Task, install, sandbox
from ruojing.playtesting import PlayScenario, PlayStep
from ruojing.runtime.tools import ToolContext
from ruojing.tools.playtest import record_ordinary_playtest, verify_playtest_files
from ruojing.web_rules import RuleSuite, read_rules, run_rule_worker, simulate_rules
from ruojing.world.bindings import WorldBindingsRequest, WorldExperimentRequest, inspect_bindings
from ruojing.world.experiments import WorldExperimentResult, _digest, _idle_status, _status, run_experiment
from ruojing.world.model import world_snapshot


SEED = 42
TEMPLATE = Path(__file__).resolve().parents[1] / "ruojing/game_starters/tpl_00000000ec01/game"
TRIP = ("#voyage", "#voyage")
# Predeclare the input prefix, target and prediction before running either engine.
CASES = {
    "insufficient": ((), "expanded", "supported"),
    "exact": (TRIP, "expanded", "supported"),
    "discount": (("#price-4",), "expanded", "supported"),
    "other_ship": (TRIP, "saving", "counterexample"),
    "already_expanded": ((*TRIP, "#upgrade", *TRIP), "expanded", "inconclusive"),
}
COMMANDS = {"#voyage": "sail", "#upgrade": "purchase", "#price-4": {"type": "restart", "price": 4}}
FIELDS = {"phase": "phase", "price": "price", "completed": "rows.length", "saving": "saving.balance",
          "freight": "freight.balance", "expanded": "freight.expanded", "checkpoint": "checkpoint"}

# Only the isolated worker receives this suffix. The original purchase logic is
# unchanged. The extra operation sets one field immediately before the last input.
SET_BALANCE = """
const applyOriginal = step;
step = (state, action) => action?.type === 'setBalance'
  ? {...state, freight:{...state.freight, balance:action.value}}
  : applyOriginal(state, action);
"""


def scenario(case):
    prefix, _, _ = CASES[case]
    return PlayScenario(name="货栈扩容 · " + case, seed=SEED, steps=[
        PlayStep(action="click", selector=s, label=s, duration_ms=100) for s in (*prefix, "#upgrade")])


def expected(before, balance, click):
    # A sufficient balance alone does not permit a second expansion.
    if click and before["phase"] == "dock" and not before["expanded"] and balance >= before["price"]:
        return dict(before, freight=balance - before["price"], expanded=True)
    return dict(before, freight=balance)


def route(name, commands, state):
    if set(state) != set(FIELDS) or state["checkpoint"] is not None:
        raise ValueError("The public state no longer matches this template adapter.")
    return dict(name=name, actions=commands, expect={path: state[field] for field, path in FIELDS.items()})


async def predictions(game, report, plan):
    source, config = read_rules(game)
    commands = [COMMANDS[s["action"]["selector"]] for s in report["steps"]]
    states = [report["initial"]["state"], *(s["observation"]["state"] for s in report["steps"])]
    normal = RuleSuite(seed=SEED, routes=[route(f"step-{i}", commands[:i], state) for i, state in enumerate(states)])
    original = await simulate_rules(game, normal)
    if not original["ok"]:
        raise ValueError(f"Unmodified module disagrees with the browser: {original}")
    before = states[-2]
    routes = []
    for group, balance in (("control", plan.control_value), ("variant", plan.test_value)):
        prefix = [*commands[:-1], dict(type="setBalance", value=balance)]
        for click in (True, False):
            name = group if click else "idle_" + group
            routes.append(route(name, [*prefix, "purchase" if click else "wait"], expected(before, balance, click)))
    suite = RuleSuite(seed=SEED, routes=routes)
    result = await run_rule_worker(dict(source=source + SET_BALANCE, config=config, suite=suite.model_dump()))
    projected = {}
    for row in result["routes"]:
        if not row["passed"] or not row["repeatable"]:
            raise ValueError(f"QuickJS condition prediction failed: {row}")
        values = {c["path"]: c["actual"] for c in row["checks"]}
        projected[row["name"]] = {field: values[path] for field, path in FIELDS.items()}
    return projected


def validate(record):
    name = record["case"]
    prefix, target, expected_status = CASES[name]
    plan = record["plan"]
    result = WorldExperimentResult.model_validate(plan["result"])
    idle = result.idle
    before = record["before"]
    completed = prefix.count("#voyage") // 2
    start = dict(phase="dock", price=4 if "#price-4" in prefix else 5, completed=completed,
                 saving=2 + 3 * completed, freight=5 if completed else 2,
                 expanded="#upgrade" in prefix, checkpoint=None)
    if set(record["files"]) != {"src/main.js", "src/rules.js"}:
        raise ValueError(f"{name}: missing source module")
    for site in (plan, plan.get("rule")):
        if not site or site["path"] not in record["files"]:
            raise ValueError(f"{name}: missing comparison site")
        data = (TEMPLATE / site["path"]).read_bytes()
        if sha256(data).hexdigest() != record["files"][site["path"]]:
            raise ValueError(f"{name}: template source has changed")
        line = data.decode("utf-8-sig").splitlines()[site["line"] - 1].encode("utf-16-le")
        if not line[2 * (site["column"] - 1):].decode("utf-16-le").startswith("ship.balance < book.price"):
            raise ValueError(f"{name}: comparison no longer at recorded position")
    if (not idle or result.plan_id != plan["id"] or target != plan["target"]
            or record["inputs"] != [*prefix, "#upgrade"] or plan["step"] != len(record["inputs"])
            or plan["device"] != "desktop" or plan["duration_ms"] != 100
            or plan["field"] != "freight" or plan["limit_field"] != "price"
            or plan["condition"] != "freight < price" or plan["limit_value"] != before["price"]
            or plan["control_value"] != before["freight"] or plan["seed"] != SEED
            or plan["path"] != "src/main.js" or plan["action"] != "点击 #upgrade"
            or plan["rule"]["action"] != "purchase" or plan["rule"]["path"] != "src/rules.js"
            or _digest(before) != _digest(start)
            or _digest(idle.before) != _digest(before[target]) or _digest(plan["before"]) != _digest(before[target])
            or _digest(plan["original"]) != _digest(result.control[0].after)
            or plan["test_value"] != (before["price"] if before["freight"] < before["price"] else before["price"] - 1)
            or result.status != _status(result.control, result.variant)
            or idle.status != _idle_status(result.status, idle.before, idle.control, idle.variant)
            or idle.status != expected_status):
        raise ValueError(f"{name}: rule or outcome changed")
    for group, balance in (("control", plan["control_value"]), ("variant", plan["test_value"])):
        for click in (True, False):
            key = group if click else "idle_" + group
            prediction = record["quickjs"][key]
            if _digest(prediction) != _digest(expected(before, balance, click)):
                raise ValueError(f"{name}: invalid rule projection for {key}")
            reached = click and not before["expanded"]
            counts = (int(reached and balance < before["price"]), int(reached and balance >= before["price"]))
            for trial in getattr(result if click else idle, group):
                if (not trial.rule or trial.rule.true_count != 0 or trial.rule.false_count != counts[1]
                        or trial.state_sha != _digest(prediction) or _digest(trial.after) != _digest(prediction[target])
                        or (trial.true_count, trial.false_count) != counts):
                    raise ValueError(f"{name}: browser mismatch in {key}")
    return idle.status


async def measure(services, name):
    store = services.storage
    pid, revision = await install(services, Task("ec01", "desktop", SEED, "explore", ()))
    game = store.game_dir(pid)
    ctx = ToolContext(services, pid, role="playtester", verification_revision=revision)
    inputs = scenario(name)
    receipt, _ = await record_ordinary_playtest(ctx, inputs)
    report = verify_playtest_files(store, pid, receipt)
    model, reports = world_snapshot(store, pid)
    request = WorldBindingsRequest(expected_revision=revision, expected_canvas_revision=model.canvas_revision,
                                   node_id="state:" + CASES[name][1])
    bindings = await inspect_bindings(services, pid, request)
    plan, = [p for p in bindings.experiments if p.step == len(inputs.steps) and p.route == receipt["id"]]
    forecast = await predictions(game, report, plan)
    result = await run_experiment(services, pid, WorldExperimentRequest(**request.model_dump(),
                                  plan_id=plan.id, compare_idle=True))
    refreshed = await inspect_bindings(services, pid, request)
    saved, = [p for p in refreshed.experiments if p.id == plan.id]
    if (saved.result != result or store.game_revision(pid, verify_content=True) != revision
            or world_snapshot(store, pid) != (model, reports) or store.baselines.regression_items(pid)):
        raise ValueError("Project changed, receipt could not be verified, or diagnostic entered evidence.")
    before = report["initial"] if plan.step == 1 else report["steps"][-2]["observation"]
    return dict(case=name, revision=revision, report_sha=receipt["report_sha"],
                files={p: sha256((game / p).read_bytes()).hexdigest() for p in ("src/main.js", "src/rules.js")},
                browser=report["performance"]["environment"]["browser"], inputs=[s.selector for s in inputs.steps],
                before=before["state"], quickjs=forecast, plan=saved.model_dump())


async def run(cases, out):
    async with sandbox() as services:
        for name in cases:
            record = await measure(services, name)
            status = validate(record)
            out.write(json.dumps(record, ensure_ascii=False, allow_nan=False) + "\n")
            out.flush()
            print(name, status, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", nargs="+", choices=tuple(CASES), default=tuple(CASES))
    files = parser.add_mutually_exclusive_group(required=True)
    files.add_argument("--output", type=Path)
    files.add_argument("--verify", type=Path)
    options = parser.parse_args()
    if len(set(options.cases)) != len(options.cases):
        parser.error("choose each case once")
    if options.output:
        with options.output.open("x", encoding="utf-8") as stream:
            asyncio.run(run(options.cases, stream))
    else:
        records = [json.loads(line) for line in options.verify.read_text("utf-8").splitlines()]
        if (sorted(r["case"] for r in records) != sorted(options.cases)
                or len({r["plan"]["route"] for r in records}) != len(records)
                or len({r["report_sha"] for r in records}) != len(records)
                or len({_digest([r["revision"], r["files"], r["browser"]]) for r in records}) != 1):
            parser.error("incomplete or mixed measurement")
        for item in records:
            print(item["case"], validate(item))
