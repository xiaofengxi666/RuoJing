"""DSL repair loop, evidence requirements and paired benchmark reports."""
import asyncio
import hashlib
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.dsl_benchmark import check_metrics
from ruojing.engines.base import BuildResult
from ruojing.engines.dsl import DSL_DIR
from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry

SOURCE = """game Pilot 2d
state score: int = 0
entity Player {
  prop speed = 6
  on update {
    x += speedd * dt
  }
}
"""
ERROR = {"code": "RJD2001", "severity": "error", "message": "unknown name", "file": "main.rj", "line": 6, "col": 5}


def project(service):
    created = service.storage.create_project("repair", "dsl", "2d")
    service.storage.write_game_file(created["id"], "main.rj", SOURCE)
    return created, ToolContext(service, created["id"], role="dsl_engineer")


@pytest.mark.parametrize("tool", ["dsl_check", "engine_validate", "engine_run", "engine_export"])
def test_located_diagnostic_does_not_register_a_file_read(services, monkeypatch, tool):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service)

    async def check(game_dir):
        return BuildResult(False, "check", "DSL 诊断", error_code="DSL_CHECK_FAILED", diagnostics=[ERROR])

    async def build(pid, action, target=None, **options):
        return BuildResult(False, action, "编译失败", error_code="DSL_COMPILE_FAILED", diagnostics=[ERROR]).public()

    monkeypatch.setattr(service.engine_for(created), "check", check)
    monkeypatch.setattr(service, "build", build)
    ok, output = asyncio.run(registry.call(context, tool, {}, [tool]))
    assert not ok and output.receipt["outcome"] == "source-error"
    assert json.loads(output.text)["diagnostics"] == [ERROR] and "speedd" not in output.text
    edit = {"path": "main.rj", "edits": [{"old": "speedd", "new": "speed"}]}
    ok, refused = asyncio.run(registry.call(context, "edit_file", edit, ["edit_file"]))
    assert not ok and "read_file" in refused.text


def test_old_runtime_settings_do_not_add_bots_to_browser_checks(services, scripted_playtesting, monkeypatch):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service)
    context.state["runtime_settings"] = {"dsl_headless_bots": True}

    async def build(pid, action, target=None, **options):
        return BuildResult(True, action, "浏览器冒烟通过", target="web").public()

    async def unexpected_bots(*args, **kwargs):
        pytest.fail("Browser checks must not launch rjc bots")

    monkeypatch.setattr(service, "build", build)
    monkeypatch.setattr(service.engine_for(created), "bots", unexpected_bots)
    ok, running = asyncio.run(registry.call(context, "engine_run", {}, ["engine_run"]))
    assert ok and "bots" not in json.loads(running.text)["details"]
    scenario = {"name": "inspect", "steps": [{"action": "inspect", "label": "start"}]}
    ok, played = asyncio.run(registry.call(context, "play_game", scenario, ["play_game"]))
    assert ok, played.text
    assert "headless_bots" not in json.loads(played.text)


def test_repair_loop_reads_the_source_and_rechecks_the_edited_revision(services):
    seen = []

    def script(messages, tools):
        seen.append(messages)
        results = tool_results(messages)
        if not results:
            edit_spec = next(tool["function"] for tool in tools if tool["function"]["name"] == "edit_file")
            assert "缺少原文或当前版本时先 read_file" in edit_spec["description"]
            assert "操作指南" in edit_spec["description"]
            return reply("", call("dsl_check"))
        last = results[-1]
        if '"ok": true' in last:
            return reply("检查通过。")
        if last.startswith("    1|"):
            return reply("", call("edit_file", path="main.rj", edits=[{"old": "speedd", "new": "speed"}]))
        if "outcome" in last:
            return reply("", call("read_file", path="main.rj"))
        return reply("", call("dsl_check"))

    service = services(script)
    created, context = project(service)
    engine = service.engine_for(created)
    game = service.storage.game_dir(created["id"])

    async def check(game_dir):
        broken = "speedd" in (game / "main.rj").read_text(encoding="utf-8")
        return BuildResult(not broken, "check", "DSL 诊断", error_code="DSL_CHECK_FAILED" if broken else None,
                           diagnostics=[ERROR] if broken else [])

    engine.check = check
    harness = service.load_harness()
    context.run_id, context.task_id, context.harness = "run_repair", "one", harness
    context.tool_ceiling = frozenset({"dsl_check", "read_file", "edit_file"})
    role = harness.roles[context.role]
    system = Team(service)._system(role, created, {"harness": harness.to_dict()})
    agent = Agent(role, service.model, registry, context, system=system, max_steps=8)
    result = asyncio.run(agent.run("修好诊断"))
    assert result.status == "completed", result.text
    read = agent.journal.tool_record("2:0")["data"]
    assert read["observation_digest"] == hashlib.sha256(SOURCE.encode()).hexdigest()
    checks = context.state["engine_checks"]
    assert checks["check"]["revision"] == service.storage.game_revision(created["id"])
    assert "validate" not in checks
    assert len(seen) == 5
    assert "x += speed * dt" in (game / "main.rj").read_text(encoding="utf-8")
    assert check_metrics(service.bus.history(context.run_id))["reads_before_repair"] == 1


@pytest.mark.parametrize("full_validation", [False, True], ids=["stale-check", "full-validation"])
def test_completion_hook_distinguishes_dsl_check_from_required_evidence(services, full_validation):
    def script(messages, tools):
        done = tool_results(messages)
        if not done:
            return reply("", call("write_file", path="extra.rj", content="// initial change"))
        if len(done) == 1:
            return reply("", call("dsl_check"))
        if len(done) == 2 and not full_validation:
            return reply("", call("write_file", path="later.rj", content="// change after the check"))
        return reply("检查通过。")

    svc = services(script)
    created, ctx = project(svc)

    async def check(game_dir):
        return BuildResult(True, "check", "DSL 检查通过")

    svc.engine_for(created).check = check
    ctx.run_id = "run_validation"
    ctx.task_id = "edit"
    ctx.harness = svc.load_harness()
    tools = {"write_file", "dsl_check"}
    if full_validation:
        tools.add("engine_validate")
    ctx.tool_ceiling = frozenset(tools)
    role = ctx.harness.roles[ctx.role]
    result = asyncio.run(Agent(role, svc.model, registry, ctx, system=role.prompt).run("修改工程并检查"))

    assert result.status == "incomplete" and result.termination_reason == "hook_blocked"
    expected = "engine_validate" if full_validation else "dsl_check"
    assert f"当前版本的 {expected} 通过证据" in result.text


def test_dsl_benchmark_cli_builds_a_paired_switch_comparison(tmp_path, monkeypatch):
    from scripts import benchmark_dsl
    import ruojing.dsl_benchmark as module
    captured = []

    async def execute(args, config=None):
        captured.append(args)
        return 0

    monkeypatch.setattr(module, "execute", execute)
    output = str(tmp_path / "out")
    assert benchmark_dsl.main(["--arms", "dsl", "--compare-agent-setting", "on_demand_tools=true",
                               "--output", output]) == 0
    assert captured[0].arms == ["dsl", "dsl-candidate"]
    assert captured[0].compare_agent_settings == {"on_demand_tools": True}
    assert benchmark_dsl.SETTING_KEYS == ("on_demand_tools",)
    assert benchmark_dsl.main(["--suite", "repair", "--compare-agent-setting", "on_demand_tools=true",
                               "--output", output]) == 0
    assert captured[1].suite == "repair" and captured[1].arms == ["dsl", "dsl-candidate"]
    base = ["--suite", "repair", "--baseline-agent-setting", "on_demand_tools=true"]
    assert benchmark_dsl.main([*base, "--compare-agent-setting", "on_demand_tools=false",
                               "--retry-transient", "--output", output]) == 0
    assert captured[2].baseline_agent_settings == {"on_demand_tools": True}
    assert captured[2].compare_agent_settings == {"on_demand_tools": False}
    assert captured[2].retry_transient and not captured[0].retry_transient
    assert benchmark_dsl.main([*base, "--compare-repair-tools", "--output", output]) == 0
    assert captured[3].compare_repair_tools and captured[3].arms == ["dsl", "dsl-candidate"]
    for argv in (["--arms", "web", "dsl", "--compare-agent-setting", "on_demand_tools=true"],
                 base, [*base, "--compare-agent-setting", "on_demand_tools=true"],
                 ["--compare-repair-tools"], [*base, "--compare-repair-tools", "--compare-agent-setting", "on_demand_tools=false"],
                 ["--arms", "dsl", "--compare-agent-setting", "on_demand_tools=false"],
                 ["--arms", "dsl", "--compare-agent-setting", "web_wrap_up_limits=false"],
                 ["--arms", "dsl", "--compare-agent-setting", "on_demand_tools=1"],
                 ["--suite", "repair", "--arms", "ts"], ["--suite", "repair", "--arms", "web"]):
        with pytest.raises(SystemExit) as exited:
            benchmark_dsl.main([*argv, "--output", output])
        assert exited.value.code == 2
    assert len(captured) == 4


@pytest.mark.parametrize(("profile", "on_demand"), [(None, False), ("dsl_repair", False), (None, True)])
def test_dsl_submission_exposes_the_selected_tools(services, profile, on_demand):
    from ruojing.submissions import RunInput

    captured = []

    def model(messages, tools):
        if tools:
            captured.append({t["function"]["name"] for t in tools})
        return reply("完成")

    svc = services(model)
    svc.settings.update({"agent": {"on_demand_tools": on_demand}})
    created, _ = project(svc)
    team = Team(svc)

    async def run():
        body = RunInput(prompt="修复现有 DSL 源码", mode="expert", role="dsl_engineer", tool_profile=profile,
                        generation_options={"image": False, "model3d": False})
        row = team.gateway.submit(created["id"], body)
        await team.active[row["id"]]
        assert row.get("tool_profile") == profile
        if profile:
            with pytest.raises(ValueError, match="dsl_repair"):
                team.start(created["id"], "普通任务", mode="team", tool_profile=profile)
        await team.shutdown()
    asyncio.run(run())
    assert captured
    assert ("discover_tools" in captured[0]) is on_demand
    optional = {"prepare_sprite", "import_asset", "engine_export"}
    resident = {"list_assets", "delete_file", "delegate_task"}
    assert (captured[0] & optional) == (set() if profile or on_demand else optional)
    assert (captured[0] & resident) == (set() if profile else resident)
    assert {"read_file", "edit_file", "dsl_check", "engine_validate", "engine_run", "play_game"} <= captured[0]


def test_every_repair_seed_has_a_located_error_and_its_reference_compiles(tmp_path):
    from ruojing.dsl_benchmark import REPAIR_CASES, reference_dsl, repair_source, verify_repair_seed
    from ruojing.engines.dsl import DslEngine

    engine = DslEngine({})
    if not engine.compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")

    async def run():
        for case in REPAIR_CASES:
            original, broken, code = case["repair"]
            seed = repair_source(case)
            source_file = tmp_path / "main.rj"
            source_file.write_bytes(seed.encode())
            result = await verify_repair_seed(case, engine, tmp_path)
            first_line = seed[:seed.index(broken)].count("\n") + 1
            assert {d["code"] for d in result["errors"]} == {code}
            assert all(first_line <= d["line"] <= first_line + broken.count("\n") for d in result["errors"])
            assert seed.replace(broken, original, 1) == reference_dsl(case)
            source_file.write_bytes(reference_dsl(case).encode())
            assert (await engine.check(tmp_path)).ok
            with pytest.raises(ValueError, match=code):
                await verify_repair_seed(case, engine, tmp_path)

    asyncio.run(run())


def test_switch_comparison_reports_both_groups_without_the_web_adoption_gate():
    from ruojing.dsl_benchmark import comparison, markdown
    rows = [dict(case=str(i), arm=arm, success=True, run_status="completed", usage_complete=True, after={"evaluated": True},
                 usage=dict(prompt_tokens=100 if arm == "dsl" else 80, completion_tokens=10), cached_prompt_tokens=0,
                 estimated_cost=1.0 if arm == "dsl" else .8, first_check_passed=False,
                 reads_before_repair=2 if arm == "dsl" else 0)
            for i in range(5) for arm in ("dsl", "dsl-candidate")]
    value = comparison(rows, 5, ["dsl", "dsl-candidate"])
    assert value["gate"] == "not-applicable" and value["candidates"]["dsl-candidate"]["gate"] == "not-applicable"
    assert value["candidates"]["dsl-candidate"]["cost_saving"] == pytest.approx(.2)
    assert value["groups"]["dsl"]["reads_before_repair"] == 10 and value["groups"]["dsl-candidate"]["reads_before_repair"] == 0
    report = dict(mode="live", records=rows, comparison=value,
                  conditions=dict(arms=["dsl", "dsl-candidate"], agent_settings_comparison={"on_demand_tools": True}))
    table = markdown(report)
    assert "开关对照：候选组 `dsl-candidate`" in table and "| dsl-candidate | 0/5 |" in table


def test_report_preserves_unknown_usage_and_shows_failed_retries():
    from ruojing.dsl_benchmark import comparison, markdown
    calls = [dict(request_number=1, status="interrupted", error_type="LLMError", error_code="model_error",
                  transport_error="ReadTimeout", prompt_tokens=None, completion_tokens=None),
             dict(request_number=2, retry_of=1, status="interrupted", error_type="LLMError", error_code="model_error",
                  http_status=502, prompt_tokens=None, completion_tokens=None)]
    row = dict(case="move", arm="dsl", run_status="interrupted", model_requests=2, usage_complete=False,
               usage=dict(prompt_tokens=0, completion_tokens=0), model_calls=calls)
    arms = ["dsl", "dsl-candidate"]
    report = dict(mode="live", records=[row], comparison=comparison([row], 1, arms),
                  conditions=dict(arms=arms, retry_transient=True, baseline_agent_settings={"on_demand_tools": True},
                                  agent_settings_comparison={"on_demand_tools": False}))
    table = markdown(report)
    assert "| — | — | 0 | — | — | — |" in table
    assert "| move | dsl | 1 | — | model_error | — | ReadTimeout |" in table
    assert "| move | dsl | 2 | 1 | model_error | 502 | — |" in table
    assert '"on_demand_tools": true' in table and '"on_demand_tools": false' in table
    row["logical_model_calls"] = 1
    calls[0]["network_attempts"] = calls[1]["network_attempts"] = 1
    calls[1].update(status="completed", prompt_tokens=25, completion_tokens=3, cached_tokens=0)
    row["usage"].update(prompt_tokens=25, completion_tokens=3)
    assert "| 1 | 2 | 1 | 25 | 0 / 25 | 3 |" in markdown(report)


@pytest.mark.parametrize(("arm", "expected"), [("dsl", False), ("dsl-candidate", True)])
@pytest.mark.parametrize("repair", [False, True])
def test_only_the_candidate_arm_runs_with_the_switch(tmp_path, monkeypatch, arm, expected, repair):
    import types
    import ruojing.dsl_benchmark as module
    seen = {}
    compiler = module.DslEngine({}).compiler_cmd()
    if repair and not compiler:
        pytest.skip("requires the DSL compiler")
    case = module.REPAIR_CASES[0] if repair else module.CASES[0]

    class StopTeam:
        def __init__(self, service):
            self.service = service

        def start(self, pid, prompt, **options):
            seen.update(agent=self.service.settings.section("agent"), engine=self.service.storage.get_project(pid)["engine"],
                        role=options["role"], prompt=prompt,
                        source=(self.service.storage.game_dir(pid) / "main.rj").read_bytes())
            raise RuntimeError("stop before any model call")

        async def shutdown(self):
            pass

    monkeypatch.setattr(module, "Team", StopTeam)
    args = types.SimpleNamespace(max_requests=1, max_steps=8, max_run_tokens=1000, quality="low", timeout=5,
                                 input_price=None, output_price=None, cached_input_price=None, _harness=None,
                                 _harness_ts=None, _compiler=compiler,
                                 baseline_agent_settings={"on_demand_tools": False},
                                 compare_agent_settings={"on_demand_tools": True})
    config = dict(base_url="http://127.0.0.1:9", model="unused", api_key="unused", max_tokens=256)
    row = asyncio.run(module.run_case(case, arm, tmp_path / arm, "", config, args))
    assert row["error_type"] == "RuntimeError" and row["model_requests"] == 0
    assert row["agent_overrides"] == {"on_demand_tools": expected}
    assert seen["agent"]["on_demand_tools"] is expected
    assert seen["engine"] == "dsl" and seen["role"] == "dsl_engineer"
    if repair:
        assert seen["source"] == module.repair_source(case).encode()
        assert row["seed_check"]["sha256"] == hashlib.sha256(seen["source"]).hexdigest()
        assert row["seed_check"]["errors"][0]["code"] == case["repair"][2]
        assert "先用 dsl_check" in seen["prompt"] and all(value not in seen["prompt"] for value in case["repair"])
