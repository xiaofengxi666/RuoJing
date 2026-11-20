import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.dsl_benchmark import CASES, HOLDOUT_CASES, check_metrics, comparison, markdown, scenarios
from ruojing.engines.base import BuildResult
from ruojing.engines.dsl import DSL_DIR
from ruojing.runtime.agent import Agent
from ruojing.runtime.tools import ToolContext, ToolFailure, registry
from ruojing.tools.dsl import dsl_tool_result


ERROR = {"code": "RJD2105", "severity": "error", "message": "wrong arguments", "line": 2}
WARNING = {"code": "RJD3012", "severity": "warning", "message": "unknown audio"}


def completed(tool, ok, **data):
    return {"type": "tool.completed", "data": {"tool": tool, "ok": ok, **data}}


def test_warning_only_validation_is_a_pass_even_when_its_summary_mentions_diagnostics():
    result = dsl_tool_result(BuildResult(True, "validate", diagnostics=[WARNING]), revision="rev")
    assert "编译诊断：" in json.loads(result.text)["summary"]
    assert result.receipt["warning_codes"] == ["RJD3012"]
    actual = check_metrics([completed("engine_validate", True, receipt=result.receipt, output=result.text[:40])])
    assert actual == dict(first_check_passed=True, first_check_outcome="ok", first_check_tool="engine_validate",
                          first_check_error_codes=[], repair_rounds=0, reached_passing_check=True,
                          reads_before_repair=0)


def test_first_failure_and_only_rechecked_edits_are_counted_no_log_scraping():
    with pytest.raises(ToolFailure) as failure:
        dsl_tool_result(BuildResult(False, "check", diagnostics=[ERROR, ERROR, WARNING]))
    receipt = failure.value.receipt
    failed = completed("dsl_check", False, call_id="initial", receipt=receipt, output="RJD9999")
    edit = {"type": "file.changed", "data": {"path": "main.rj"}}
    events = [edit, failed, edit, completed("dsl_check", False, call_id="initial", replayed=True), edit,
              completed("dsl_check", False), completed("dsl_check", False), edit, completed("engine_run", True),
              edit, completed("engine_validate", False)]
    metrics = check_metrics(iter(events))
    assert metrics == dict(first_check_passed=False, first_check_outcome="source-error", first_check_tool="dsl_check",
                           first_check_error_codes=["RJD2105"], repair_rounds=2, reached_passing_check=True,
                           reads_before_repair=0)
    assert not check_metrics([failed, edit])["reached_passing_check"]
    assert check_metrics([edit])["first_check_passed"] is None
    legacy = check_metrics([completed("dsl_check", False, output="[RJD2105] 错误")])
    assert legacy["first_check_outcome"] == "unclassified" and legacy["first_check_error_codes"] is None
    rows = [dict(case=str(index), arm="dsl", **item) for index, item in enumerate([metrics, legacy])]
    value = comparison(rows, 2)
    group = value["groups"]["dsl"]
    assert group["first_failure_rjd"] == {"RJD2105": 1}
    assert group["first_failures_without_receipt"] == 1
    assert group["first_failure_outcomes"] == {"source-error": 1, "unclassified": 1}
    table = markdown({"mode": "live", "suite": "holdout", "records": rows, "comparison": value})
    assert "RJD2105: 1" in table and "RJD3012" not in table and "留出题" in table


@pytest.mark.parametrize(("status", "body", "outcome"), [
    (0, {"ok": True, "diagnostics": [WARNING]}, "ok"),
    (1, {"ok": False, "diagnostics": [ERROR, WARNING]}, "source-error"),
    (1, {"ok": False, "error": "drift", "diagnostics": [{**ERROR, "code": "RJD4002"}]}, "output-conflict"),
    (1, {"ok": False, "diagnostics": [{**ERROR, "code": "RJD0001"}]}, "engine-error"),
    (0, {"ok": True, "diagnostics": [ERROR]}, "engine-error"),
    (0, {"ok": True, "diagnostics": ["bad diagnostic"]}, "engine-error"),
    (0, [], "engine-error"), (-1, None, "engine-error"), (None, None, "environment-error"),
])
def test_real_tool_boundary_has_a_parseable_receipt_on_success_and_failure(services, monkeypatch, status, body, outcome):
    service = services(lambda *_: pytest.fail("A diagnostic check must not call the model"))
    project = service.storage.create_project("metric", "dsl", "2d")
    service.ensure_scaffold(project["id"])
    engine = service.engine_for(project)
    monkeypatch.setattr(engine, "compiler_cmd", lambda: None if status is None else ["node", "rjc.mjs"])

    async def process(*args, **kwargs):
        return status, json.dumps(body)

    monkeypatch.setattr("ruojing.engines.dsl.run_process", process)
    context = ToolContext(service, project["id"], role="dsl_engineer")
    ok, output = asyncio.run(registry.call(context, "dsl_check", {}, ["dsl_check"]))
    result = json.loads(output.text)
    assert result["ok"] is ok is (outcome == "ok")
    assert output.receipt["outcome"] == result["outcome"] == outcome
    assert result["next"] == output.receipt["next"] and result["next"]
    if outcome == "source-error":
        assert result["diagnostics"] == [ERROR, WARNING] and result["error_codes"] == ["RJD2105"]
    if status == -1:
        assert output.error_code == "DSL_COMPILER_TIMEOUT"


def test_compact_receipt_survives_journal_replay_and_truncated_tool_event(services, monkeypatch):
    service = services(lambda messages, tools: reply("done") if tool_results(messages) else reply("", call("dsl_check")))
    project = service.storage.create_project("replay", "dsl", "2d")
    service.ensure_scaffold(project["id"])
    engine = service.engine_for(project)
    calls = []

    async def check(game_dir):
        calls.append(game_dir)
        return BuildResult(False, "check", "x" * 6000, diagnostics=[ERROR])

    monkeypatch.setattr(engine, "check", check)
    context = ToolContext(service, project["id"], role="dsl_engineer", run_id="run_receipt", task_id="one",
                          tool_ceiling=frozenset({"dsl_check"}))
    agent = Agent(service.roles[context.role], service.model, registry, context, system="Check the source", max_steps=3)
    invocation = call("dsl_check")

    async def run():
        await agent.run("Check once")
        original = agent.journal.latest("tool.completed")
        replay_ok, replay = await agent._call(invocation, original["key"])
        assert not replay_ok and original["receipt"] == replay.receipt

    asyncio.run(run())
    assert len(calls) == 1
    events = service.bus.history(context.run_id)
    checks = [event["data"] for event in events if event["type"] == "tool.completed"]
    assert len(checks) == 2 and checks[1]["replayed"]
    for event in checks:
        assert len(event["output"]) == 4000 and event["receipt"]["error_codes"] == ["RJD2105"]
    assert check_metrics(events)["repair_rounds"] == 0


def test_real_compiler_warning_passes_but_a_hand_edited_output_stays_protected(services):
    service = services(lambda *_: pytest.fail("Checking and building a DSL project must not call the model"))
    project = service.storage.create_project("protected", "dsl", "2d")
    engine = service.engine_for(project)
    if not engine.compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")
    project_id = project["id"]
    game = service.storage.game_dir(project_id)
    service.storage.write_game_file(project_id, "main.rj", 'game Verify 2d\nentity Player { on start { play("missing") } }')
    context = ToolContext(service, project_id, role="dsl_engineer")

    async def run():
        ok, checked = await registry.call(context, "engine_validate", {}, ["engine_validate"])
        assert ok and checked.receipt["warning_codes"] == ["RJD3012"], checked.text
        output_file = game / "export/web/index.html"
        output_file.write_text("creator's edits", encoding="utf-8")
        ok, source = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert ok and source.receipt["outcome"] == "ok"
        ok, refused = await registry.call(context, "engine_validate", {}, ["engine_validate"])
        assert not ok and refused.receipt["outcome"] == "output-conflict", refused.text
        assert refused.receipt["error_codes"] == ["RJD4002"] and refused.receipt["warning_codes"] == ["RJD3012"]
        assert "--out" in json.loads(refused.text)["next"] and output_file.read_text(encoding="utf-8") == "creator's edits"

    asyncio.run(run())


def test_holdout_cases_have_distinct_requirements_and_use_their_own_score_oracle():
    def requirements(case):
        return {key: value for key, value in case.items() if key != "id"}

    assert len(HOLDOUT_CASES) == 5
    assert not {case["id"] for case in CASES} & {case["id"] for case in HOLDOUT_CASES}
    assert all(scenarios(case, "mobile")[0].steps[3].duration_ms == 2200 for case in CASES)
    for case in HOLDOUT_CASES:
        assert all(requirements(case) != requirements(original) for original in CASES)
        for device in ("desktop", "mobile"):
            main = scenarios(case, device)[0]
            assert main.steps[2].expect.value == main.steps[-1].expect.value == case["values"][0]
            assert main.steps[3].duration_ms > 2200
