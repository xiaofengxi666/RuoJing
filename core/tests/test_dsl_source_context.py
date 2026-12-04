"""agent.dsl_check_source_context：DSL 检查失败时附带出错行附近的源码并登记版本。

默认关闭，关闭时输出与原来逐字相同；打开后模型可直接 edit_file，不必先 read_file。"""
import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.dsl_benchmark import check_metrics
from ruojing.engines.base import BuildResult
from ruojing.engines.dsl import DSL_DIR
from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools.dsl import error_source_context

SOURCE = "\n".join(["game Pilot 2d", "state score: int = 0", "entity Player {", "  prop speed = 6",
                    "  on update {", "    x += speedd * dt", "  }", "}"]
                   + [f"// filler {n}" for n in range(9, 21)]
                   + ["entity Coin {", "  on hit { score += lives }", "}"])
HEADER = "出错位置附近的源码"


@pytest.mark.parametrize("enabled,expect_ref", [(False, False), (True, True)])
def test_same_turn_source_projection_preserves_both_tool_results_and_raw_journal(services, enabled, expect_ref):
    seen = []

    def model(messages, tools):
        if not tool_results(messages):
            return reply("", call("dsl_check"), call("read_file", path="./main.rj", offset=3, limit=5))
        seen.extend(m for m in messages if m.get("role") == "tool")
        return reply("完成")

    service = services(model)
    created, _ = project(service, True)
    service.settings.update({"agent": {"dsl_deduplicate_source": enabled}})
    failing_check(service, created, [diagnostic(6)])
    ctx = ToolContext(service, created["id"], role="dsl_engineer", run_id="run_overlap", task_id="repair",
                      tool_ceiling=frozenset({"dsl_check", "read_file"}))
    role = service.load_harness().roles["dsl_engineer"]
    agent = Agent(role, service.model, registry, ctx, system=role.prompt)
    asyncio.run(agent.run("检查源码"))
    assert len(seen) == 2 and seen[0]["tool_call_id"] != seen[1]["tool_call_id"]
    shown, read = [m["content"] for m in seen]
    assert ("见同轮 read_file" in shown) is expect_ref
    assert ("    6|     x += speedd * dt" in shown) is not expect_ref
    assert "    6|     x += speedd * dt" in read and "    3| " in shown and "    9| " in shown
    saved = agent.journal.tool_record("1:0")["data"]
    assert saved["receipt"]["error_codes"] == ["RJD2001"] and "    6|     x += speedd * dt" in saved["text"]
    assert bool(saved.get("source_spans")) is enabled


def test_revision_and_visible_output_boundaries_for_source_projection(services):
    from types import SimpleNamespace
    from ruojing.runtime.source_context import batch_model_texts
    service = services(lambda *_: pytest.fail("no model"))
    created, ctx = project(service, True)
    service.settings.update({"agent": {"dsl_deduplicate_source": True}})
    failing_check(service, created, [diagnostic(6)])
    calls = [SimpleNamespace(name="read_file"), SimpleNamespace(name="dsl_check")]

    async def run():
        check = await registry.call(ctx, "dsl_check", {}, ["dsl_check"])
        service.storage.write_game_file(created["id"], "main.rj", SOURCE + "\n// changed elsewhere")
        read = await registry.call(ctx, "read_file", {"path": "main.rj"}, ["read_file"])
        assert batch_model_texts(calls, [read, check]) == [read[1].text, check[1].text]
        service.storage.write_game_file(created["id"], "main.rj", SOURCE + "\n" + "a" * 15000)
        read = await registry.call(ctx, "read_file", {"path": "main.rj"}, ["read_file"])
        assert not read[1].source_spans

    asyncio.run(run())


def diagnostic(line, path="main.rj", severity="error", code="RJD2001"):
    return {"code": code, "severity": severity, "message": "unknown name", "file": path, "line": line, "col": 5}


def project(service, enabled):
    if enabled is not None:
        service.settings.update({"agent": {"dsl_check_source_context": enabled}})
    created = service.storage.create_project("source", "dsl", "2d")
    service.storage.write_game_file(created["id"], "main.rj", SOURCE)
    return created, ToolContext(service, created["id"], role="dsl_engineer")


def failing_check(service, created, diagnostics, during=None):
    engine = service.engine_for(created)

    async def check(game_dir):
        if during:
            during()
        return BuildResult(False, "check", "DSL 诊断", error_code="DSL_CHECK_FAILED", diagnostics=diagnostics)

    engine.check = check


def edit(context):
    return registry.call(context, "edit_file", {"path": "main.rj", "edits": [{"old": "speedd", "new": "speed"}]},
                         ["edit_file"])


@pytest.mark.parametrize("enabled", [None, False])
def test_switch_off_keeps_the_json_receipt_and_the_read_before_edit_rule(services, enabled):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, enabled)
    failing_check(service, created, [diagnostic(6)])

    async def run():
        ok, output = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok and HEADER not in output.text and json.loads(output.text)["outcome"] == "source-error"
        ok, refused = await edit(context)
        assert not ok and "read_file" in refused.text

    asyncio.run(run())
    assert service.settings.get("agent.dsl_check_source_context") is False


def test_failed_check_brings_numbered_source_and_allows_a_direct_edit(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    failing_check(service, created, [diagnostic(6), diagnostic(22), diagnostic(4, severity="warning", code="RJD3012")])

    async def run():
        ok, output = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok
        receipt, _, source = output.text.partition("\n\n" + HEADER)
        assert json.loads(receipt)["error_codes"] == ["RJD2001"] and output.receipt["outcome"] == "source-error"
        # 每处错误上下 3 行，不重叠的窗口分开；警告行不单独附带。
        assert "--- main.rj（第 3–9、19–23 行）" in source
        assert "    6|     x += speedd * dt" in source and "   22|   on hit { score += lives }" in source
        assert "    2| " not in source and "   10| " not in source and "   18| " not in source
        ok, edited = await edit(context)
        assert ok, edited.text

    asyncio.run(run())
    assert "x += speed * dt" in (service.storage.game_dir(created["id"]) / "main.rj").read_text(encoding="utf-8")


def test_full_source_switch_returns_every_line_and_allows_edit_without_reading(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, False)
    assert service.settings.get("agent.dsl_check_full_source") is False
    service.settings.update({"agent": {"dsl_check_full_source": True}})
    failing_check(service, created, [diagnostic(6)])

    async def run():
        ok, output = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok
        lines = SOURCE.splitlines()
        expected = [f"{i:>5}| {line}" for i, line in enumerate(lines, 1)]
        assert output.text.split(f"--- main.rj（完整源码，共 {len(lines)} 行）\n")[1].splitlines() == expected
        assert (await edit(context))[0]

    asyncio.run(run())


def test_full_source_reserves_other_error_windows_and_falls_back_within_room(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    pid = created["id"]
    service.storage.write_game_file(pid, "other.rj.ts", SOURCE + "\n" + "x" * 13000)
    revision = service.storage.source_revision(pid)
    wanted = [diagnostic(6), diagnostic(6, path="other.rj.ts")]
    windows = error_source_context(context, wanted, revision, 3000)
    service.settings.update({"agent": {"dsl_check_full_source": True}})
    full = error_source_context(context, wanted, revision, 3000)
    assert "--- main.rj（完整源码" in full and "--- other.rj.ts（第 3–9 行）" in full
    assert len(full) <= 3000
    assert error_source_context(context, wanted, revision, len(full) - 1) == windows
    assert error_source_context(context, wanted, revision, len(full)) == full
    assert error_source_context(context, wanted, "stale", 3000) == ""


def test_diagnostic_context_respects_file_read_permissions(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    service.settings.update({"agent": {"dsl_check_full_source": True}})
    service.storage.write_game_file(created["id"], ".env.local.rj", "private material")
    revision = service.storage.source_revision(created["id"])
    assert error_source_context(context, [diagnostic(1, path=".env.local.rj")], revision, 3000) == ""
    assert not context.state.get("file_revisions")


def test_many_error_ranges_can_cost_more_than_the_complete_file(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    pid = created["id"]
    service.storage.write_game_file(pid, "main.rj", "\n".join(["//"] * 47))
    revision = service.storage.source_revision(pid)
    diagnostics = [diagnostic(i) for i in range(4, 45, 8)]
    windows = error_source_context(context, diagnostics, revision, 3000)
    service.settings.update({"agent": {"dsl_check_full_source": True}})
    full = error_source_context(context, diagnostics, revision, 3000)
    assert "完整源码，共 47 行" in full and len(full) < len(windows)
    assert error_source_context(context, diagnostics, revision, len(full)) == full


def test_small_full_file_can_use_the_last_few_hundred_characters(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, False)
    service.settings.update({"agent": {"dsl_check_full_source": True}})
    service.storage.write_game_file(created["id"], "main.rj", "game Tiny 2d\nstate score: int = unknown\n")
    revision = service.storage.source_revision(created["id"])
    expected = error_source_context(context, [diagnostic(2)], revision, 3000)
    assert "完整源码，共 2 行" in expected and len(expected) < 400
    assert error_source_context(context, [diagnostic(2)], revision, len(expected)) == expected
    assert "完整源码" not in error_source_context(context, [diagnostic(2)], revision, len(expected) - 1)


def test_source_that_changed_during_the_check_is_neither_shown_nor_registered(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    pid = created["id"]
    failing_check(service, created, [diagnostic(6)],
                  during=lambda: service.storage.write_game_file(pid, "main.rj", "game Other 2d\n" + SOURCE))

    async def run():
        ok, output = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok and HEADER not in output.text
        ok, refused = await edit(context)
        assert not ok and "read_file" in refused.text

    asyncio.run(run())


def test_edit_from_diagnostic_rejects_a_later_change_until_reread(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    failing_check(service, created, [diagnostic(6)])
    updated = SOURCE + "\n// another edit\n"

    async def run():
        ok, check = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok and HEADER in check.text
        service.storage.write_game_file(created["id"], "main.rj", updated)
        ok, conflict = await edit(context)
        assert not ok and "版本冲突" in conflict.text and "read_file" in conflict.text
        assert service.storage.read_game_file(created["id"], "main.rj") == updated
        assert (await registry.call(context, "read_file", {"path": "main.rj"}, ["read_file"]))[0]
        assert (await edit(context))[0]

    asyncio.run(run())
    assert service.storage.read_game_file(created["id"], "main.rj") == updated.replace("speedd", "speed")


@pytest.mark.parametrize("diagnostics", [
    [diagnostic(6, path="export/web/src/main.js")],
    [diagnostic(6, path="export/main.rj")],
    [{"code": "RJD3001", "severity": "error", "message": "缺少 game 声明"}],
    [diagnostic(99)],
    [diagnostic(6, path="other.rj")],
])
def test_generated_unlocated_or_missing_positions_get_no_source(services, diagnostics):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    revision = service.storage.source_revision(created["id"])
    assert error_source_context(context, diagnostics, revision, 12000) == ""
    assert not context.state.get("file_revisions")


def test_a_snippet_that_does_not_fit_is_dropped_whole(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    revision = service.storage.source_revision(created["id"])
    assert error_source_context(context, [diagnostic(6)], revision, 120) == ""
    assert error_source_context(context, [diagnostic(6)], revision, 12000).count("|") == 7
    assert context.state["file_revisions"]


def test_omission_note_fits_only_after_the_complete_registered_snippet(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    pid = created["id"]
    service.storage.write_game_file(pid, "main.rj", SOURCE.replace("speedd", "speedd" + " " * 400))
    service.storage.write_game_file(pid, "other.rj", "game Other 2d\n")
    revision = service.storage.source_revision(pid)
    expected = error_source_context(context, [diagnostic(6)], revision, 3000)
    fresh = ToolContext(service, pid, role="dsl_engineer")
    actual = error_source_context(fresh, [diagnostic(6), diagnostic(1, path="other.rj")], revision, len(expected))
    assert actual == expected and "    6| " in actual
    assert set(fresh.state["file_revisions"]) == {service.storage.game_file_key(pid, "main.rj")}


def test_engine_validate_on_a_dsl_project_also_brings_the_source(services, monkeypatch):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)

    async def build(pid, action, target=None, **options):
        return BuildResult(False, action, "编译失败", error_code="DSL_COMPILE_FAILED", diagnostics=[diagnostic(6)]).public()

    monkeypatch.setattr(service, "build", build)

    async def run():
        ok, output = await registry.call(context, "engine_validate", {}, ["engine_validate"])
        assert not ok and "    6|     x += speedd * dt" in output.text
        assert output.receipt["outcome"] == "source-error"
        ok, edited = await edit(context)
        assert ok, edited.text

    asyncio.run(run())


@pytest.mark.parametrize(("enabled", "requests", "reads"), [(False, 5, 1), (True, 4, 0)])
def test_controlled_repair_loop_skips_the_read_after_a_failed_check(services, enabled, requests, reads):
    """受控对照：同一个按结果决定是否先读文件的脚本，开关打开后少一步模型请求。不代表真实模型的行为。"""
    seen = []

    def script(messages, tools):
        seen.append(messages)
        results = tool_results(messages)
        if not results:
            assert "登记为已读取" in messages[0]["content"]
            edit_spec = next(tool["function"] for tool in tools if tool["function"]["name"] == "edit_file")
            assert "诊断回执已登记的源码片段可直接用作 old" in edit_spec["description"]
            assert "操作指南" in edit_spec["description"]
            return reply("", call("dsl_check"))
        last = results[-1]
        if '"ok": true' in last:
            return reply("检查通过。")
        if "outcome" in last and HEADER in last or last.startswith("    1|"):
            return reply("", call("edit_file", path="main.rj", edits=[{"old": "speedd", "new": "speed"}]))
        if "outcome" in last:
            return reply("", call("read_file", path="main.rj"))
        return reply("", call("dsl_check"))

    service = services(script)
    created, context = project(service, enabled)
    engine = service.engine_for(created)
    game = service.storage.game_dir(created["id"])

    async def check(game_dir):
        broken = "speedd" in (game / "main.rj").read_text(encoding="utf-8")
        return BuildResult(not broken, "check", "DSL 诊断", error_code="DSL_CHECK_FAILED" if broken else None,
                           diagnostics=[diagnostic(6)] if broken else [])

    engine.check = check
    harness = service.load_harness()
    context = ToolContext(service, created["id"], role="dsl_engineer", run_id="run_source", task_id="one",
                          tool_ceiling=frozenset({"dsl_check", "read_file", "edit_file"}), harness=harness)
    role = harness.roles[context.role]
    system = Team(service)._system(role, created, {"harness": harness.to_dict()})
    agent = Agent(role, service.model, registry, context, system=system, max_steps=8)
    result = asyncio.run(agent.run("修好诊断"))
    assert result.status == "completed", result.text
    checks = context.state["engine_checks"]
    assert checks["check"]["revision"] == service.storage.game_revision(created["id"])
    assert "validate" not in checks
    assert len(seen) == requests
    assert "x += speed * dt" in (game / "main.rj").read_text(encoding="utf-8")
    assert check_metrics(service.bus.history(context.run_id))["reads_before_repair"] == reads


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
    created, ctx = project(svc, False)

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


def test_real_compiler_positions_line_up_with_the_attached_source(services):
    service = services(lambda *_: pytest.fail("no model"))
    created, context = project(service, True)
    if not service.engine_for(created).compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
        pytest.skip("requires Node and a built DSL compiler")
    service.storage.write_game_file(created["id"], "main.rj", "game Pilot 2d\nstate score: int = 0\nstate score: int = 1\n")

    async def run():
        ok, output = await registry.call(context, "dsl_check", {}, ["dsl_check"])
        assert not ok, output.text
        receipt, _, source = output.text.partition("\n\n" + HEADER)
        located = [d for d in json.loads(receipt)["diagnostics"] if d.get("severity") == "error" and d.get("line")]
        assert located, receipt
        for item in located:
            assert f"{item['line']:>5}| " in source

    asyncio.run(run())


def test_dsl_benchmark_cli_builds_a_paired_switch_comparison(tmp_path, monkeypatch):
    from scripts import benchmark_dsl
    import ruojing.dsl_benchmark as module
    captured = []

    async def execute(args, config=None):
        captured.append(args)
        return 0

    monkeypatch.setattr(module, "execute", execute)
    output = str(tmp_path / "out")
    assert benchmark_dsl.main(["--arms", "dsl", "--compare-agent-setting", "dsl_check_source_context=true",
                               "--output", output]) == 0
    assert captured[0].arms == ["dsl", "dsl-candidate"]
    assert captured[0].compare_agent_settings == {"dsl_check_source_context": True}
    assert benchmark_dsl.SETTING_KEYS == ("on_demand_tools", "dsl_check_source_context", "dsl_check_full_source", "dsl_deduplicate_source", "dsl_headless_bots")
    assert benchmark_dsl.main(["--suite", "repair", "--compare-agent-setting", "dsl_check_source_context=true",
                               "--output", output]) == 0
    assert captured[1].suite == "repair" and captured[1].arms == ["dsl", "dsl-candidate"]
    base = ["--suite", "repair", "--baseline-agent-setting", "dsl_check_source_context=true"]
    assert benchmark_dsl.main([*base, "--compare-agent-setting", "dsl_check_full_source=true",
                               "--retry-transient", "--output", output]) == 0
    assert captured[2].baseline_agent_settings == {"dsl_check_source_context": True}
    assert captured[2].compare_agent_settings == {"dsl_check_full_source": True}
    assert captured[2].retry_transient and not captured[0].retry_transient
    assert benchmark_dsl.main([*base, "--compare-agent-setting", "dsl_check_source_context=false", "--output", output]) == 0
    assert benchmark_dsl.main(["--suite", "repair", "--baseline-agent-setting", "dsl_check_source_context=false",
                               "--compare-agent-setting", "dsl_check_source_context=true", "--output", output]) == 0
    assert captured[4].baseline_agent_settings == {"dsl_check_source_context": False}
    assert benchmark_dsl.main([*base, "--compare-repair-tools", "--output", output]) == 0
    assert captured[5].compare_repair_tools and captured[5].arms == ["dsl", "dsl-candidate"]
    for argv in (["--arms", "web", "dsl", "--compare-agent-setting", "dsl_check_source_context=true"],
                 base, [*base, "--compare-agent-setting", "dsl_check_source_context=true"],
                 ["--compare-repair-tools"], [*base, "--compare-repair-tools", "--compare-agent-setting", "dsl_check_full_source=true"],
                 ["--arms", "dsl", "--compare-agent-setting", "dsl_check_source_context=false"],
                 ["--arms", "dsl", "--compare-agent-setting", "web_wrap_up_limits=false"],
                 ["--arms", "dsl", "--compare-agent-setting", "dsl_check_source_context=1"],
                 ["--suite", "repair", "--arms", "ts"], ["--suite", "repair", "--arms", "web"]):
        with pytest.raises(SystemExit) as exited:
            benchmark_dsl.main([*argv, "--output", output])
        assert exited.value.code == 2
    assert len(captured) == 6


@pytest.mark.parametrize("profile", [None, "dsl_repair"])
def test_dsl_repair_profile_through_submission_changes_tools_only_on_request(services, profile):
    from ruojing.submissions import RunInput
    captured = []
    def model(messages, tools):
        if tools:
            captured.append({t["function"]["name"] for t in tools})
        return reply("完成")
    svc = services(model)
    created, _ = project(svc, None)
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
    changed = {"prepare_sprite", "list_assets", "import_asset", "engine_export", "delete_file", "delegate_task"}
    assert (captured[0] & changed) == (set() if profile else changed)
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
                  conditions=dict(arms=["dsl", "dsl-candidate"], agent_settings_comparison={"dsl_check_source_context": True}))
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
                  conditions=dict(arms=arms, retry_transient=True, baseline_agent_settings={"dsl_check_source_context": True},
                                  agent_settings_comparison={"dsl_check_full_source": True}))
    table = markdown(report)
    assert "| — | — | 0 | — | — | — |" in table
    assert "| move | dsl | 1 | — | model_error | — | ReadTimeout |" in table
    assert "| move | dsl | 2 | 1 | model_error | 502 | — |" in table
    assert "dsl_check_source_context" in table and "dsl_check_full_source" in table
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
                                 baseline_agent_settings={"dsl_check_source_context": True},
                                 compare_agent_settings={"dsl_check_full_source": True})
    config = dict(base_url="http://127.0.0.1:9", model="unused", api_key="unused", max_tokens=256)
    row = asyncio.run(module.run_case(case, arm, tmp_path / arm, "", config, args))
    assert row["error_type"] == "RuntimeError" and row["model_requests"] == 0
    assert row["agent_overrides"] == ({"dsl_check_source_context": True, "dsl_check_full_source": True}
                                      if expected else {"dsl_check_source_context": True})
    assert seen["agent"]["dsl_check_source_context"] is True
    assert seen["agent"]["dsl_check_full_source"] is expected
    assert seen["engine"] == "dsl" and seen["role"] == "dsl_engineer"
    if repair:
        import hashlib
        assert seen["source"] == module.repair_source(case).encode()
        assert row["seed_check"]["sha256"] == hashlib.sha256(seen["source"]).hexdigest()
        assert row["seed_check"]["errors"][0]["code"] == case["repair"][2]
        assert "先用 dsl_check" in seen["prompt"] and all(value not in seen["prompt"] for value in case["repair"])
