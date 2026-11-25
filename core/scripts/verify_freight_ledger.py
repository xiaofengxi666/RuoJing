"""Replay the freight template's published balance sheet through real browser and QA tools."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.acceptance import normalize_contract
from ruojing.game_templates import TemplateRemix
from ruojing.playtesting import PlayScenario
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.services import Services
from ruojing.tools.builtin import NoArgs, QAArgs, RunArgs, engine_run, engine_validate, report_qa
from ruojing.tools.playtest import play_game


TEMPLATE_ID = "tpl_00000000ec01"
SCENARIOS = ("quote-5", "quote-4", "repeat-purchase")


async def verify_revision(services, pid, contract, scenarios, *, broken):
    tester = ToolContext(services, pid, role="playtester")
    tester.state["acceptance"] = contract
    reports = []
    for device in contract["web_coverage"]["devices"]:
        for name, scenario in scenarios.items():
            steps = [step.model_copy(update={"action": "touch"}) if device == "mobile" and step.action == "click"
                     else step for step in scenario.steps]
            result = await play_game(tester, scenario.model_copy(update={"device": device, "steps": steps}))
            evidence = tester.state["playtests"][json.loads(result.text)["id"]]
            failed = [check for check in evidence["checks"] if not check["passed"]]
            print(f"  {device} {name}: {len(evidence['checks'])} checks, {len(failed)} failed", flush=True)
            if evidence["errors"] or evidence.get("blocked_requests"):
                raise RuntimeError(f"{device} {name}: {evidence['errors']}, blocked={evidence.get('blocked_requests')}")
            expected_failure = broken and name == "repeat-purchase"
            if evidence["ok"] == expected_failure or not evidence["checks"]:
                raise RuntimeError(f"Unexpected result for {device} {name}: {evidence['report_url']}")
            if expected_failure and not any(check.get("actual") == 1 and check.get("criterion_id") == "upgrade_once"
                                            for check in failed):
                raise RuntimeError(f"Expected a second debit from 6 to 1: {failed}")
            reports.append(dict(device=device, scenario=name, passed=evidence["ok"], checks=len(evidence["checks"]),
                                failed=failed, directory=evidence["directory"]))

    qa = ToolContext(services, pid, role="qa")
    qa.state.update(acceptance=contract, acceptance_playtests=list(tester.state["playtests"].values()))
    await engine_validate(qa, NoArgs())
    await engine_run(qa, RunArgs())
    rejection = None
    try:
        await report_qa(qa, QAArgs(passed=True, summary="按固定清单核对双船余额与重复购买"))
    except ToolFailure as error:
        if not broken or "upgrade_once" not in str(error):
            raise
        rejection = str(error)
        await report_qa(qa, QAArgs(passed=False, summary="第二次确认扩容又扣了五枚工票"))
    verdict = qa.state["qa"]
    statuses = {row["id"]: row["status"] for row in verdict["acceptance_results"]}
    expected = {item["id"]: "passed" for item in contract["criteria"]}
    if broken:
        expected["upgrade_once"] = "failed"
    if statuses != expected or verdict["passed"] == broken:
        raise RuntimeError(f"Unexpected QA verdict: {statuses}")
    return dict(revision=services.storage.game_revision(pid), reports=reports, qa=verdict, rejection=rejection)


async def verify(output):
    output.mkdir(parents=True, exist_ok=False)
    services = Services.create(output / "data")
    try:
        template = services.templates.get(TEMPLATE_ID)
        files = services.templates.files(template)
        contract = normalize_contract(json.loads(files["playtests/acceptance.json"]), "web")
        scenarios = {name: PlayScenario.model_validate_json(files[f"playtests/{name}.json"]) for name in SCENARIOS}
        project = services.templates.remix(TEMPLATE_ID, TemplateRemix(name="货栈回归副本"))["project"]
        pid = project["id"]
        store = services.storage
        script_path = "src/main.js"
        original = store.read_game_file(pid, script_path)
        guard = "if (ship.expanded) {"
        if original.count(guard) != 1:
            raise ValueError("扩容代码已改变，请核对测试故障的注入位置")
        # An affordable second confirmation now charges an already expanded ship again.
        faulty = original.replace(guard, "if (ship.expanded && ship.balance < book.price) {")
        store.write_game_file(pid, script_path, faulty)
        print("Isolated copy with repeat charge", flush=True)
        red = await verify_revision(services, pid, contract, scenarios, broken=True)
        store.write_game_file(pid, script_path, original)
        print("Restored shipping implementation", flush=True)
        green = await verify_revision(services, pid, contract, scenarios, broken=False)
        report = dict(template_id=TEMPLATE_ID, template_revision=template.source.revision, project_id=pid,
                      project_directory=str(store.project_dir(pid)), model_calls=0, faulty=red, repaired=green)
        target = output / "report.json"
        target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"QA rejected the defect and accepted the repaired copy. {target}", flush=True)
    finally:
        services.preview.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="New directory for the isolated project and reports")
    asyncio.run(verify(parser.parse_args().output.resolve()))
