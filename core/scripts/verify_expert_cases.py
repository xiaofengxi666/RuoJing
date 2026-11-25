"""Run the three specialist acceptance cases against faulty and restored games."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE))

from ruojing.acceptance import normalize_contract
from ruojing.playtesting import PlayScenario
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.services import Services
from ruojing.tools.builtin import NoArgs, QAArgs, RunArgs, engine_run, engine_validate, report_qa
from ruojing.tools.playtest import record_playtest
from scripts.verify_freight_ledger import verify as verify_freight

FIXTURES = CORE / "benchmarks" / "fixtures" / "expert-controls"
CASES = {
    "bridge": dict(goal="同一起点短跳能过必经断桥，跌落后可重试。", target="cross", control="retry",
                   source="bridge.json", original='"gap": 2.5', fault='"gap": 3.5',
                   path="phase", faulty_value="跌落"),
    "menu": dict(goal="关闭菜单恢复场景焦点，只有新的确认输入才搬箱。", target="confirm", control="cancel",
                 source="main.js", original="event.stopPropagation();", fault="/* 确认事件继续冒泡到场景 */",
                 path="moves", faulty_value=1),
}


def load_scenarios(case):
    return [PlayScenario.model_validate(item)
            for item in json.loads((FIXTURES / case / "scenarios.json").read_text("utf-8"))]


def seed_game(storage, pid, case):
    for path in sorted((FIXTURES / case).iterdir()):
        if path.name != "scenarios.json":
            storage.write_game_file(pid, path.name, path.read_text("utf-8"))


async def grade(services, pid, contract, scenarios, case, broken):
    tester = ToolContext(services, pid, role="playtester")
    tester.state["acceptance"] = contract
    routes = []
    for scenario in scenarios:
        entry, _ = await record_playtest(tester, scenario)
        if entry["errors"] or entry["blocked_requests"] or not entry["input_actions"]:
            raise RuntimeError(f"Browser could not exercise {scenario.name}: {entry['report_url']}")
        routes.append({key: entry[key] for key in ("name", "ok", "directory", "checks", "input_actions")})
    checks = [check for route in routes for check in route["checks"]]
    failures = [check for check in checks if not check["passed"]]
    if broken and not any(c["path"] == case["path"] and c["actual"] == case["faulty_value"] for c in failures):
        raise RuntimeError(f"Fault did not produce the expected observation: {failures}")
    qa = ToolContext(services, pid, role="qa")
    qa.state.update(acceptance=contract, acceptance_playtests=list(tester.state["playtests"].values()))
    await engine_validate(qa, NoArgs())
    await engine_run(qa, RunArgs())
    if not all(qa.state["engine_checks"][action]["ok"] for action in ("validate", "run")):
        raise RuntimeError(f"Fixture did not pass the two engine checks: {qa.state['engine_checks']}")
    rejection = None
    try:
        await report_qa(qa, QAArgs(passed=True, summary=contract["goal"]))
    except ToolFailure as error:
        if not broken or case["target"] not in str(error):
            raise
        rejection = str(error)
        await report_qa(qa, QAArgs(passed=False, summary=rejection))
    verdict = qa.state["qa"]
    expected = {case["target"]: "failed" if broken else "passed", case["control"]: "passed"}
    if (verdict["passed"] == broken or {row["id"]: row["status"] for row in verdict["acceptance_results"]} != expected
            or {c["criterion_id"] for c in failures} != ({case["target"]} if broken else set())):
        raise RuntimeError(f"Unexpected verdict for {contract['goal']}: {verdict}")
    return dict(revision=services.storage.game_revision(pid), routes=routes, qa=verdict, rejection=rejection)


async def verify(output):
    output.mkdir(parents=True, exist_ok=False)
    await verify_freight(output / "freight")
    freight = json.loads((output / "freight/report.json").read_text("utf-8"))
    results = {"freight": dict(report="freight/report.json", faulty=freight["faulty"]["qa"]["passed"],
                               repaired=freight["repaired"]["qa"]["passed"])}
    services = Services.create(output / "data")
    try:
        store = services.storage
        for name, case in CASES.items():
            scenarios = load_scenarios(name)
            criteria = [dict(id=identity, method="playtest", description=route.name, regression=True,
                             procedure=" → ".join(s.label for s in route.steps))
                        for identity, route in zip((case["target"], case["control"]), scenarios, strict=True)]
            contract = normalize_contract(dict(goal=case["goal"], scope="increment", criteria=criteria,
                web_coverage=dict(devices=["desktop"], areas=["start", "controls", "progress"])), "web")
            pid = store.create_project(case["goal"], "web", "2d")["id"]
            seed_game(store, pid, name)
            original = store.read_game_file(pid, case["source"])
            if original.count(case["original"]) != 1:
                raise ValueError(f"Expected a unique fault injection site in {name}/{case['source']}")
            source_revision = store.game_revision(pid)
            store.write_game_file(pid, case["source"], original.replace(case["original"], case["fault"]))
            print(f"{name}: injected fault", flush=True)
            faulty = await grade(services, pid, contract, scenarios, case, True)
            store.write_game_file(pid, case["source"], original)
            print(f"{name}: restored original", flush=True)
            repaired = await grade(services, pid, contract, scenarios, case, False)
            if faulty["revision"] == source_revision or repaired["revision"] != source_revision:
                raise RuntimeError(f"Restored game revision mismatch: {name}")
            results[name] = dict(project=pid, faulty=faulty, repaired=repaired)
    finally:
        services.preview.close()
    target = output / "report.json"
    target.write_text(json.dumps(dict(model_calls=0, cases=results), ensure_ascii=False, indent=2), "utf-8")
    print(f"3 faulty versions rejected, 3 restored versions accepted. {target}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for games, screenshots and verdicts")
    asyncio.run(verify(parser.parse_args().output.resolve()))
