"""Isolated synthetic evaluation fixtures; no provider calls or real benchmark claims."""
import asyncio
import copy
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import execute, suite
from ruojing.harness_benchmark import comparison, freeze, markdown as harness_markdown
from ruojing.llm import ChatResult
from ruojing.runtime.harness import export_default, load_harness


def options(tmp_path, **changes):
    return SimpleNamespace(**dict(dict(mode="live", output=tmp_path / "results", browser="unused-browser",
        case=["create-grid"], repeat=1, max_requests=4, timeout=30, max_run_tokens=80000,
        currency="CNY", input_price=None, output_price=None, knowledge="off", execution_mode="team"), **changes))


def bundle(tmp_path, folder, marker):
    path = tmp_path / folder
    # Equal display ids are valid: each arm owns a separate immutable snapshot.
    export_default(path, "trial")
    shared = path / "roles/_shared.md"
    shared.write_text(shared.read_text("utf-8") + "\n" + marker, encoding="utf-8")
    return path


def test_full_runner_uses_frozen_variants_in_isolated_arms(tmp_path, monkeypatch):
    base = bundle(tmp_path, "base", "BASE_ONLY")
    candidate = bundle(tmp_path, "candidate", "CANDIDATE_ONLY")
    expected_hashes = {"baseline": load_harness("trial", directory=base).sha256,
                       "candidate": load_harness("trial", directory=candidate).sha256}
    prompts = []

    async def controlled_model(self, messages, tools=None, **kwargs):
        prompts.append(json.dumps(messages, ensure_ascii=False))
        # Edit the original candidate before it ever runs. All repetitions must
        # continue using the configuration captured before the first baseline.
        (candidate / "roles/_shared.md").write_text("EDITED_DURING_EXPERIMENT", encoding="utf-8")
        if any(tool["function"]["name"] == "submit_plan" for tool in tools or []):
            return reply("", call("submit_plan", summary="受控网页工程",
                                  tasks=[dict(id="web", role="web_engineer", title="实现", instructions="实现移动")]))
        return ChatResult(content="受控测试响应", usage={"prompt_tokens": 30, "completion_tokens": 8})

    async def independent_failure(*args):
        return {"passed": False, "checks": {"independent-win": False}, "scenarios": []}

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", controlled_model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", independent_failure)
    args = options(tmp_path, harness=base, compare_harness=candidate, repeat=2, max_requests=12)
    report = asyncio.run(execute(args, {"model": "test-model", "api_key": "test-private-marker"}))
    assert report["status"] == "completed"
    assert [row["arm"] for row in report["records"]] == ["baseline", "candidate", "candidate", "baseline"]
    assert any("BASE_ONLY" in p for p in prompts) and any("CANDIDATE_ONLY" in p for p in prompts)
    assert all("EDITED_DURING_EXPERIMENT" not in p for p in prompts)
    assert all(not ("BASE_ONLY" in p and "CANDIDATE_ONLY" in p) for p in prompts)
    assert len({row["before_revision"] for row in report["records"]}) == 1
    assert len({row["project_id"] for row in report["records"]}) == 4
    comparison = report["harness_comparison"]
    assert comparison["complete"], comparison["problems"]
    assert not comparison["identical_content"]
    assert comparison["candidate_minus_baseline"]["success_rate"] == 0
    assert comparison["candidate_minus_baseline"]["estimated_cost"] is None
    for row in report["records"]:
        assert row["harness_sha"] == expected_hashes[row["arm"]]
        assert not row["success"]  # The independent failure is never replaced by a model claim.
        folder = args.output / f"create-grid-{row['arm']}-{row['repetition']}"
        saved_run = json.loads((folder / "run.json").read_text("utf-8"))
        assert saved_run["harness"]["sha256"] == row["harness_sha"]
        assert row["repair_rounds"] == saved_run.get("recovery", {}).get("fixes", 0)
        assert row["replans"] == saved_run.get("recovery", {}).get("replans", 0)
        assert row["repeated_failures"] == saved_run["failure_evidence"]["repeated_across_rounds"]
        assert json.loads((folder / "result.json").read_text("utf-8"))["arm"] == row["arm"]
        assert json.loads((folder / "home/settings.json").read_text("utf-8"))["llm"]["api_key"] == ""
    public = (args.output / "report.json").read_text("utf-8")
    assert "test-private-marker" not in public
    assert "Harness 配对对照" in (args.output / "report.md").read_text("utf-8")
    assert json.loads(public)["limits"]["tokens_per_run"] == 80000
    for arm in ("baseline", "candidate"):
        assert json.loads((args.output / f"harnesses/{arm}.json").read_text("utf-8"))["sha256"] == expected_hashes[arm]


def synthetic_comparison_inputs():
    """Explicitly synthetic records used only to exercise aggregation contracts."""
    variants = {arm: {"harness_id": arm, "harness_sha": arm + "-sha"} for arm in ("baseline", "candidate")}
    runtime = dict(runtime_sha="test-runtime", tool_schema_sha="test-tools")
    rows = [dict(case="fixture", repetition=1, arm=arm, kind="fix", mode="live", replayed=False,
                 harness_id=arm, harness_sha=arm + "-sha", **runtime, before_revision="same-fixture",
                 model="test", execution_mode="team", task_models={}, knowledge_mode="off", currency="CNY",
                 success=arm == "baseline", after={"passed": arm == "baseline", "checks": {"old": arm == "baseline", "new": True}},
                 before={"checks": {"old": True}}, static={"ok": True}, run_status="completed",
                 conditions_sha="test-conditions", suite_sha="test-suite",
                 model_requests=2, model_responses=2, usage={"prompt_tokens": 10, "completion_tokens": 2}, usage_complete=True,
                 elapsed_seconds=1.0, estimated_cost=None,
                 regression={"eligible_checks": 1, "regressed_checks": [] if arm == "baseline" else ["old"]})
            for arm in variants]
    expected = [{key: row[key] for key in ("case", "repetition", "arm", "knowledge_mode", "kind")} for row in rows]
    return rows, expected, variants, runtime


@pytest.mark.parametrize("mode", ["team", "expert"])
def test_web_skill_comparison_runs_frozen_native_methods_and_requires_delivery(tmp_path, monkeypatch, mode):
    baseline = tmp_path / 'old.md'
    baseline.write_text('BASELINE_WEB_METHOD', encoding='utf-8')
    proposal = tmp_path / 'proposed.md'
    proposal.write_text('PROPOSED_WEB_METHOD', encoding='utf-8')
    prompts = []

    async def controlled(self, messages, tools=None, **kwargs):
        prompts.append(messages[0]['content'])
        baseline.write_text('EDIT_DURING_TRIAL', encoding='utf-8')
        proposal.write_text('EDIT_DURING_TRIAL', encoding='utf-8')
        if any(tool['function']['name'] == 'submit_plan' for tool in tools or []):
            return reply('', call('submit_plan', summary='受控 Web 任务', tasks=[
                dict(id='web', role='web_engineer', title='实现移动', instructions='实现移动输入')]))
        return reply('受控检查完成')

    async def grade(*_args):
        return dict(passed=False, checks={'observable_move': False}, scenarios=[])

    monkeypatch.setattr('ruojing.llm.OpenAICompatible.chat', controlled)
    monkeypatch.setattr('ruojing.benchmark.evaluate', grade)
    args = options(tmp_path, compare_web_skill=baseline, repeat=2, max_requests=12, execution_mode=mode,
                   baseline_skill_version=2 if mode == 'expert' else None,
                   candidate_web_skill=proposal if mode == 'expert' else None)
    report = asyncio.run(execute(args, {'model': 'fixture-model'}))
    methods = report['skill_methods']
    assert methods['baseline']['version'] == (2 if mode == 'expert' else 1)
    assert methods['candidate']['version'] == (4 if mode == 'expert' else 3)
    if mode == 'expert':
        assert methods['candidate']['instructions'] == 'PROPOSED_WEB_METHOD'
    assert methods['baseline']['instructions'] == 'BASELINE_WEB_METHOD'
    assert all('EDIT_DURING_TRIAL' not in text for text in prompts)
    for arm in methods:
        assert any(methods[arm]['instructions'] in text for text in prompts)
    assert not any(all(method['instructions'] in text for method in methods.values()) for text in prompts)
    records = report['records']
    assert [r['arm'] for r in records] == ['baseline', 'candidate', 'candidate', 'baseline']
    assert report['skill_comparison']['complete'], report['skill_comparison']['problems']
    assert not report['skill_comparison']['identical_content']
    for row in records:
        method = methods[row['arm']]
        assert row['skill_used'] and {r['version'] for r in row['skill_requests']} == {method['version']}
        assert all(r['skill_id'] == 'web-game' and r['via'] == 'system' for r in row['skill_requests'])
        saved = json.loads((args.output / f"create-grid-{row['arm']}-{row['repetition']}/run.json").read_text('utf-8'))
        if mode == "expert":
            assert saved['mode'] == 'expert' and saved['role'] == 'web_engineer'
        [native] = [s for s in saved['context']['skills'] if s['id'] == 'web-game']
        assert native['version'] == method['version'] and native['instructions'] == method['instructions']
    assert len({r['harness_sha'] for r in records}) == len({r['before_revision'] for r in records}) == 1
    assert len({r['project_id'] for r in records}) == 4
    assert '网页小游戏 Skill 配对对照' in (args.output / 'report.md').read_text('utf-8')
    records[0].update(skill_used=False, skill_requests=[])
    result = comparison(records, report['expected'], report['harnesses'], report['conditions_sha'], report['runtime'],
                        report['suite']['sha256'], skill_methods=methods)
    assert not result['complete'] and result['candidate_minus_baseline']['success_rate'] is None


def compare(rows, expected, variants, runtime):
    return comparison(rows, expected, variants, "test-conditions", runtime, "test-suite")


def test_cloud_wiki_comparison_freezes_once_and_preserves_local_setting(tmp_path, monkeypatch):
    revision = "a" * 40
    resolutions, tool_lists = [], []

    def resolve():
        resolutions.append(1)
        return revision

    async def model(self, messages, tools=None, **kwargs):
        if tools:
            names = {t["function"]["name"] for t in tools}
            tool_lists.append(names)
            if "search_game_wiki" in names and not tool_results(messages):
                return reply("", call("search_game_wiki", platform="godot", query="Player"))
        return ChatResult(content="受控测试", usage={"prompt_tokens": 30, "completion_tokens": 8})

    async def grade(*_args):
        return dict(passed=False, evaluated=True, checks={"win": False}, scenarios=[])

    monkeypatch.setattr("ruojing.game_wiki.resolve_revision", resolve)
    monkeypatch.setattr("ruojing.game_wiki.search", lambda *args, **kw: dict(version="4.7", results=[]))
    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", grade)
    args = options(tmp_path, cloud_wiki="compare", repeat=2, execution_mode="expert")
    report = asyncio.run(execute(args, {"model": "fixture-model"}))
    assert len(resolutions) == 1
    assert report["conditions"]["game_wiki_revision"] == revision
    assert report["wiki_comparison"]["complete"], report["wiki_comparison"]["problems"]
    assert any("search_game_wiki" in names for names in tool_lists)
    assert any("search_game_wiki" not in names for names in tool_lists)
    for row in report["records"]:
        enabled = row["arm"] == "candidate"
        run_file = args.output / f"create-grid-{row['arm']}-{row['repetition']}/run.json"
        context = json.loads(run_file.read_text("utf-8"))["context"]
        assert context["knowledge_enabled"] is False
        assert row["game_wiki_enabled"] is context["game_wiki_enabled"] is enabled
        assert row["game_wiki_revision"] == context["game_wiki_revision"] == (revision if enabled else None)
        assert len(row["game_wiki_searches"]) == int(enabled)
        if enabled:
            [search] = row["game_wiki_searches"]
            assert search["query"] == "Player" and search["sources"] == [] and search["revision"] == revision
    assert "已返回查询数" in (args.output / "report.md").read_text("utf-8")
    report["records"][1]["game_wiki_revision"] = "b" * 40
    assert not comparison(report["records"], report["expected"], report["harnesses"], report["conditions_sha"],
                          report["runtime"], report["suite"]["sha256"], wiki_comparison=True)["complete"]


def test_unavailable_browser_invalidates_even_a_recorded_baseline_failure():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0]["success"] = False
    rows[0]["after"].update(passed=False, checks={"win": False}, evaluated=False)
    result = compare(rows, expected, variants, runtime)
    assert result["recorded_complete"] and not result["complete"] and result["candidate_wins"] is None


def test_comparison_counts_failures_and_preserves_unknown_costs():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    result = compare(rows, expected, variants, runtime)
    assert result["complete"] and result["candidate_minus_baseline"]["success_rate"] == -1
    assert result["candidate_losses"] == 1 and result["paired_regressions"] == 1
    assert result["candidate_minus_baseline"]["estimated_cost"] is None
    rows[1]["usage_complete"] = False
    result = compare(rows, expected, variants, runtime)
    assert result["complete"] and result["candidate_minus_baseline"]["total_tokens"] is None
    assert result["by_arm"]["candidate"]["expected_attempts"] == 1


def test_budgeted_delivery_verdict_counts_behavior_and_separates_transport_failure():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    lost = compare(rows, expected, variants, runtime)
    assert lost["delivery_effect"]["verdict"] == "退化"
    assert lost["delivery_pairs"][0]["regressed_checks"] == ["old"]
    assert lost["delivery_effect"]["candidate"] == dict(deliveries=0, recorded_deliveries=0, requests=2, total_tokens=12)
    rows[0].update(success=False, run_status="interrupted", pause_reason="run_token_budget")
    rows[1].update(success=True)
    rows[1]["after"].update(passed=True, checks={"old": True, "new": True})
    win = compare(rows, expected, variants, runtime)
    assert win["delivery_effect"]["verdict"] == "改善" and not win["complete"]
    rows[0]["pause_reason"] = "model_connection"
    assert compare(rows, expected, variants, runtime)["delivery_effect"]["verdict"] == "证据不足"


def test_live_settings_path_uses_the_same_history_and_rejects_missing_recall(tmp_path, monkeypatch):
    async def scripted(self, messages, tools=None, **kwargs):
        return reply("受控测试，不声称修复成功。")

    async def oracle(*args):
        checks = {f"{device}/core/reset-moves": False for device in ("desktop", "mobile")}
        return dict(passed=False, evaluated=True, checks=checks, scenarios=[])

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", scripted)
    monkeypatch.setattr("ruojing.benchmark.evaluate", oracle)
    args = options(tmp_path, case=["fix-restart"], memory_fixture="grid-v1", execution_mode="expert",
                   compare_agent_settings=dict(memory_shadow=True, memory_hybrid=True))
    report = asyncio.run(execute(args, {"model": "test-model"}))
    baseline, candidate = report["records"]
    assert report["settings_comparison"]["complete"], report["settings_comparison"]["problems"]
    assert baseline["memory_fixture_sha"] == candidate["memory_fixture_sha"] == report["conditions"]["memory_fixture_sha"]
    assert baseline["memory_recalled"] == candidate["memory_recalled"] == 8
    for row in (baseline, candidate):
        assert len(set(row["memory_fixture_selection"])) == 8
        assert all(1 <= index <= 10 for index in row["memory_fixture_selection"])
    assert baseline["memory_fixture_selection"] != candidate["memory_fixture_selection"]
    assert baseline["memory_shadow_runs"] == 0 and candidate["memory_shadow_runs"] == 1
    candidate["memory_recalled"] = 0
    invalid = comparison(report["records"], report["expected"], report["harnesses"], report["conditions_sha"],
                         report["runtime"], report["suite"]["sha256"], settings_arms=report["agent_settings_arms"])
    assert not invalid["complete"] and invalid["candidate_minus_baseline"]["task_steps"] is None


def test_shadow_comparison_requires_actual_sample_and_identical_applied_order():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    settings = {"baseline": {}, "candidate": {"memory_shadow": True}}
    for row, planned in zip(rows, expected):
        planned["memory_fixture_sha"] = "fixture"
        row.update(memory_fixture_sha="fixture", memory_recalled=2, memory_fixture_selection=[2, 4],
                   memory_shadow_runs=int(row["arm"] == "candidate"), agent_overrides=settings[row["arm"]])

    def evaluate_pair():
        return comparison(rows, expected, variants, "test-conditions", runtime, "test-suite", settings_arms=settings)

    assert evaluate_pair()["complete"]
    rows[1]["memory_fixture_selection"].reverse()
    assert not evaluate_pair()["complete"]
    rows[1]["memory_fixture_selection"].reverse()
    rows[1]["memory_shadow_runs"] = 0
    assert not evaluate_pair()["complete"]


def test_runtime_metrics_are_paired_without_imputing_missing_steps():
    from ruojing.harness_benchmark import markdown
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0].update(task_steps=8, status_queries=0, memory_shadow_runs=0, memory_selection_changes=0)
    rows[1].update(task_steps=6, status_queries=2, memory_shadow_runs=1, memory_selection_changes=0)
    result = compare(rows, expected, variants, runtime)
    assert result["candidate_minus_baseline"]["task_steps"] == -2
    assert result["candidate_minus_baseline"]["status_queries"] == 2
    assert result["candidate_minus_baseline"]["memory_shadow_runs"] == 1
    assert "| 任务步数 | 8 | 6 | -2 |" in markdown(result)
    del rows[0]["task_steps"]
    assert compare(rows, expected, variants, runtime)["candidate_minus_baseline"]["task_steps"] is None


def test_recovery_metrics_are_paired_and_missing_history_is_unknown():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0].update(repair_rounds=3, replans=1, repeated_failures=2)
    rows[1].update(repair_rounds=1, replans=0, repeated_failures=0)
    result = compare(rows, expected, variants, runtime)
    assert result["candidate_minus_baseline"]["repair_rounds"] == -2
    assert result["candidate_minus_baseline"]["replans"] == -1
    assert result["candidate_minus_baseline"]["repeated_failures"] == -2
    del rows[1]["repeated_failures"]
    result = compare(rows, expected, variants, runtime)
    assert result["candidate_minus_baseline"]["repeated_failures"] is None
    assert result["by_arm"]["candidate"]["repeated_failures"] is None


def test_archived_output_comparison_tracks_use_and_keeps_missing_history_unknown():
    from ruojing.harness_benchmark import markdown

    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0].update(tool_outputs_saved=3, tool_output_synopses=2, read_tool_output_calls=1,
                   mcp_discovery_rounds=1, mcp_list_output_chars=5800, mcp_call_attempts=2, mcp_call_errors=1,
                   history_search_calls=0, history_read_calls=0, task_note_calls=0, history_sources=0, history_index_errors=0)
    rows[1].update(tool_outputs_saved=3, tool_output_synopses=0, read_tool_output_calls=4,
                   mcp_discovery_rounds=2, mcp_list_output_chars=900, mcp_call_attempts=1, mcp_call_errors=0,
                   history_search_calls=2, history_read_calls=1, task_note_calls=3, history_sources=8, history_index_errors=0)
    result = compare(rows, expected, variants, runtime)
    changes = result["candidate_minus_baseline"]
    assert (changes["tool_outputs_saved"], changes["tool_output_synopses"], changes["read_tool_output_calls"]) == (0, -2, 3)
    assert "归档回读调用次数" in markdown(result, label="运行开关")
    assert [changes[key] for key in ("history_search_calls", "history_read_calls", "task_note_calls", "history_sources", "history_index_errors")] == [2, 1, 3, 8, 0]
    assert "任务历史搜索次数" in markdown(result, label="运行开关")
    assert [changes[key] for key in ("mcp_discovery_rounds", "mcp_list_output_chars", "mcp_call_attempts", "mcp_call_errors")] == [1, -4900, -1, -1]
    assert "MCP 发现轮数" in markdown(result, label="运行开关")
    del rows[1]["history_search_calls"]
    assert compare(rows, expected, variants, runtime)["candidate_minus_baseline"]["history_search_calls"] is None
    del rows[1]["read_tool_output_calls"]
    assert compare(rows, expected, variants, runtime)["candidate_minus_baseline"]["read_tool_output_calls"] is None


def test_handoff_comparison_keeps_first_report_timing_and_unknown_tokens_honest():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    settings_arms = {"baseline": {}, "candidate": {"producer_handoff_review": True}}
    rows[0].update(agent_overrides={}, handoff_metrics=dict(first_reports={"qa": {"seconds": 100}},
        review_count=0, rework_tasks=2, advisory_tokens=0))
    rows[1].update(agent_overrides={"producer_handoff_review": True},
        handoff_metrics=dict(first_reports={"producer": {"seconds": 15}, "qa": {"seconds": 110}},
        review_count=1, rework_tasks=2, advisory_tokens=15))
    result = comparison(rows, expected, variants, "test-conditions", runtime, "test-suite", settings_arms=settings_arms)
    metrics = result["handoff_comparison"]
    assert metrics["paired_time_delta_seconds"]["first_issue"] == {"observed": 1, "mean": -85}
    assert metrics["paired_time_delta_seconds"]["independent"] == {"observed": 1, "mean": 10}
    assert metrics["paired_rework_task_delta"] == 0 and metrics["paired_advisory_token_delta"] == 15
    assert result["pairs"][0]["handoff"]["baseline"]["review_count"] == 0
    assert result["pairs"][0]["handoff"]["candidate"]["advisory_tokens"] == 15
    assert "QA/试玩/互评" in harness_markdown(result, "运行开关")
    rows[1]["handoff_metrics"]["advisory_tokens"] = None
    result = comparison(rows, expected, variants, "test-conditions", runtime, "test-suite", settings_arms=settings_arms)
    assert result["handoff_comparison"]["paired_advisory_token_delta"] is None
    assert result["handoff_comparison"]["by_arm"]["candidate"]["advisory_tokens"] is None
    rows[0]["handoff_metrics"]["first_reports"] = {}
    result = comparison(rows, expected, variants, "test-conditions", runtime, "test-suite", settings_arms=settings_arms)
    assert result["pairs"][0]["handoff_delta"]["first_issue"] is None
    for timing in result["handoff_comparison"]["paired_time_delta_seconds"].values():
        assert timing == {"observed": 0, "mean": None}
    assert "两组均观测到问题的有 0 对" in harness_markdown(result, "运行开关")


@pytest.mark.parametrize("field,value", [
    ("harness_sha", "different"), ("runtime_sha", "different"), ("tool_schema_sha", "different"),
    ("before_revision", "different"), ("model", "different"), ("knowledge_mode", "on"),
    ("replayed", True), ("error_type", "InvalidBaseline"), ("after", {}),
    ("conditions_sha", "different"), ("suite_sha", "different"), ("timed_out", True),
    ("run_status", "interrupted"), ("run_status", "cancelled"),
    ("request_limit_hit", True),
])
def test_incompatible_trials_cannot_produce_improvement_delta(field, value):
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[1][field] = value
    result = compare(rows, expected, variants, runtime)
    assert result["recorded_complete"] and not result["complete"] and result["problems"]
    assert all(value is None for value in result["candidate_minus_baseline"].values())


def test_web_resource_identity_must_match_when_planned():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    assert compare(rows, expected, variants, runtime)["complete"]  # pre-fingerprint reports
    runtime["web_runtime_sha"] = rows[0]["web_runtime_sha"] = "same"
    for value in (None, "modified"):
        rows[1]["web_runtime_sha"] = value
        report = compare(rows, expected, variants, runtime)
        assert not report["complete"] and "Web 试玩探针" in str(report["problems"])
        assert all(n is None for n in report["candidate_minus_baseline"].values())
    rows[1]["web_runtime_sha"] = "same"
    assert compare(rows, expected, variants, runtime)["complete"]


def test_partial_duplicate_and_identical_configuration_comparisons():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    for incomplete in ([], rows[:1], rows + rows[:1]):
        result = compare(incomplete, expected, variants, runtime)
        assert not result["complete"] and result["candidate_wins"] is None
        assert result["by_arm"]["baseline"]["success_rate"] is None
    variants["candidate"]["harness_sha"] = variants["baseline"]["harness_sha"]
    rows[1]["harness_sha"] = rows[0]["harness_sha"]
    result = compare(rows, expected, variants, runtime)
    assert result["identical_content"]
    assert "两组 网页小游戏 Skill 内容相同" in harness_markdown(result, "网页小游戏 Skill")


@pytest.mark.parametrize("changes,match", [
    ({"mode": "self-check", "harness": "unused"}, "self-check"),
    ({"compare_harness": "unused", "cassette_path": "unused"}, "cassette"),
    ({"compare_harness": "unused", "knowledge": "compare"}, "knowledge"),
])
def test_invalid_combinations_fail_before_creating_output(tmp_path, changes, match):
    args = options(tmp_path, **changes)
    with pytest.raises(ValueError, match=match):
        asyncio.run(execute(args, {"model": "unused"}))
    assert not args.output.exists()


def test_invalid_candidate_is_validated_before_any_trials(tmp_path):
    candidate = bundle(tmp_path, "candidate", "TEST_CANDIDATE")
    manifest = json.loads((candidate / "harness.json").read_text("utf-8"))
    manifest["caps"]["static_chars"] = 1
    (candidate / "harness.json").write_text(json.dumps(manifest), encoding="utf-8")
    args = options(tmp_path, compare_harness=candidate)
    with pytest.raises(ValueError, match="candidate Harness 校验失败"):
        asyncio.run(execute(args, {"model": "unused"}))
    assert not args.output.exists()


def test_interruption_persists_planned_denominator_and_partial_evidence(tmp_path, monkeypatch):
    candidate = bundle(tmp_path, "candidate", "TEST_CANDIDATE")
    calls = []

    async def interrupted_runner(case, spec, output, browser, config, args, **kwargs):
        calls.append(kwargs["harness"].id)
        if len(calls) == 2:
            raise asyncio.CancelledError()
        return dict(case=case["id"], kind=case["kind"], mode="live", success=False)

    monkeypatch.setattr("ruojing.benchmark.run_case", interrupted_runner)
    args = options(tmp_path, compare_harness=candidate)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(execute(args, {"model": "unused"}))
    report = json.loads((args.output / "report.json").read_text("utf-8"))
    assert report["status"] == "interrupted" and len(report["records"]) == 1
    assert len(report["expected"]) == 2 and len(report["execution_order"]) == 2
    assert not report["harness_comparison"]["complete"]
    assert report["harness_comparison"]["candidate_minus_baseline"]["success_rate"] is None


def test_single_variant_and_self_check_remain_separate(tmp_path, monkeypatch):
    candidate = bundle(tmp_path, "candidate", "SINGLE_ONLY")
    seen = []

    async def controlled_runner(case, spec, output, browser, config, args, **kwargs):
        seen.append(kwargs["harness"])
        return dict(case=case["id"], kind=case["kind"], mode="live", success=False)

    monkeypatch.setattr("ruojing.benchmark.run_case", controlled_runner)
    args = options(tmp_path, harness=candidate)
    report = asyncio.run(execute(args, {"model": "unused"}))
    assert len(seen) == 1 and "SINGLE_ONLY" in seen[0].shared_md
    assert "harness_comparison" not in report and list(report["harnesses"]) == ["baseline"]
    assert (args.output / "create-grid-1/result.json").exists()
    assert list(freeze(options(tmp_path))[0]) == ["baseline"]

    async def fixture_oracle(*args):
        return {"passed": True, "checks": {"test-fixture": True}, "scenarios": []}

    monkeypatch.setattr("ruojing.benchmark.evaluate", fixture_oracle)
    report = asyncio.run(execute(options(tmp_path, mode="self-check", output=tmp_path / "self-check")))
    assert len(seen) == 1  # Self-check must never use the model-backed runner.
    assert report["summary"]["attempts"] == 0 and report["summary"]["success_rate"] is None
    assert report["harnesses"] == {} and "harness_comparison" not in report


def test_cli_wires_harness_directories_and_shared_budget(tmp_path, monkeypatch):
    from scripts import benchmark_web

    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda *args: None)
    captured = []
    async def controlled_execute(args, config):
        captured.append((copy.deepcopy(args), config))
        return {"records": [{"success": True}], "harness_comparison": {"complete": True}}

    monkeypatch.setattr(benchmark_web, "execute", controlled_execute)
    for name in ("URL", "MODEL", "KEY"):
        monkeypatch.setenv("RJ_TEST_" + name, "test-only")
    result = benchmark_web.main(["--mode", "live", "--output", str(tmp_path / "out"), "--browser", "unused",
        "--harness", str(tmp_path / "base"), "--compare-harness", str(tmp_path / "candidate"),
        "--max-run-tokens", "100000", "--case", "create-grid", "--execution-mode", "agent",
        "--production-route", "engine", "--quality", "high", "--max-output-tokens", "32768",
        "--no-ai-image", "--no-ai-3d"])
    assert result == 0
    assert captured[0][0].harness == tmp_path / "base" and captured[0][0].compare_harness == tmp_path / "candidate"
    assert captured[0][0].max_run_tokens == 100000
    assert captured[0][0].execution_mode == 'agent' and captured[0][0].quality == 'high'
    assert captured[0][0].generation_options == {'image': False, 'model3d': False}
    assert captured[0][1]['max_tokens'] == 32768


@pytest.mark.parametrize("limit", [255, 131073])
def test_cli_rejects_invalid_output_allowance_before_execution(tmp_path, monkeypatch, capsys, limit):
    from scripts import benchmark_web

    async def unexpected_execution(*args):
        pytest.fail("Invalid output allowance must not launch a model run")

    monkeypatch.setattr(benchmark_web, "execute", unexpected_execution)
    with pytest.raises(SystemExit) as error:
        benchmark_web.main(["--mode", "live", "--output", str(tmp_path / "out"), "--browser", "unused",
                            "--max-output-tokens", str(limit)])
    assert error.value.code == 2
    assert "max-output-tokens" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_agent_setting_comparison_runs_paired_arms_with_budget(tmp_path, monkeypatch):
    usage = {"prompt_tokens": 30, "completion_tokens": 8, "prompt_tokens_details": {"cached_tokens": 20}}

    async def controlled_model(self, messages, tools=None, **kwargs):
        if any(tool["function"]["name"] == "submit_plan" for tool in tools or []):
            return ChatResult(content="", usage=copy.deepcopy(usage), tool_calls=[call("submit_plan", summary="受控网页工程",
                tasks=[dict(id="web", role="web_engineer", title="实现", instructions="实现移动")])])
        return ChatResult(content="受控测试响应", usage=copy.deepcopy(usage))

    async def independent_failure(*args):
        return {"passed": False, "checks": {"independent-win": False}, "scenarios": []}

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", controlled_model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", independent_failure)
    args = options(tmp_path, compare_agent_settings={"max_session_resumes": 1}, repeat=2, max_requests=12,
                   production_route="auto", execution_mode="auto")
    report = asyncio.run(execute(args, {"model": "test-model"}))
    assert report["agent_settings_arms"] == {"baseline": {}, "candidate": {"max_session_resumes": 1}}
    records = report["records"]
    assert [row["arm"] for row in records] == ["baseline", "candidate", "candidate", "baseline"]
    for row in records:
        saved = json.loads((args.output / f"create-grid-{row['arm']}-{row['repetition']}/run.json").read_text("utf-8"))
        assert saved["runtime_settings"]["max_session_resumes"] == (1 if row["arm"] == "candidate" else 0)
        assert saved["runtime_settings"]["max_run_tokens"] == 80000 and saved["production_route"] == "auto"
        assert row["cached_prompt_tokens"] == 20 * row["model_responses"]
    result = report["settings_comparison"]
    assert result["complete"], result["problems"]
    assert not result["identical_content"] and len({r["harness_sha"] for r in records}) == 1
    assert result["by_arm"]["baseline"]["uncached_prompt_tokens"] == 10 * sum(
        r["model_responses"] for r in records if r["arm"] == "baseline")
    assert "运行开关 配对对照" in (args.output / "report.md").read_text("utf-8")
    records[1]["agent_overrides"] = {}
    tampered = comparison(records, report["expected"], report["harnesses"], report["conditions_sha"],
                          report["runtime"], report["suite"]["sha256"], settings_arms=report["agent_settings_arms"])
    assert not tampered["complete"] and any("运行开关" in reason for item in tampered["problems"] for reason in item["reasons"])


def test_strategy_catalog_preserves_web_comparison_defaults_and_help(capsys):
    from scripts.benchmark_web import SETTING_KEYS, main
    from ruojing.agent_features import AGENT_FEATURES
    from ruojing.config import DEFAULTS

    assert {key: DEFAULTS["agent"][key] for key in SETTING_KEYS} == {
        "on_demand_tools": False, "auto_direct_web": False, "producer_handoff_review": False, "max_session_resumes": 0,
        "session_resume_escalate_model": False, "directed_team_notes": False, "staged_run_workspace": False,
        "max_replans": 1, "max_continuations": 1, "web_wrap_up_limits": True, "reuse_regression_playtests": True,
        "status_line": False, "window_scaled_limits": False, "execution_plan": False, "native_image_input": True,
        "task_continuity": False, "deferred_mcp_tools": False, "agent_goal_loop": False,
        "inspect_run_status": False, "memory_hybrid": False, "memory_shadow": False,
        "web_key_source_locations": True, "quality_report_preview": True, "web_decision_probe": True, "web_decision_recheck": True,
        "tool_output_synopsis": True, "web_playtest_polish": True, "web_delivery_polish": True, "web_level_transfer": True,
        "web_creation_focus": True, "web_free_creation": True, "web_game_mind": False, "web_game_mind_draft": False,
        "web_game_mind_handoff": True, "web_game_mind_motion": True, "web_player_observer": False,
        "web_game_mind_art_guidance": False, "web_game_mind_preview_guidance": True, "web_art_direction": True,
    }
    with pytest.raises(SystemExit) as exited:
        main(["--help"])
    assert exited.value.code == 0
    help_text = capsys.readouterr().out
    for key, feature in AGENT_FEATURES.items():
        assert key in help_text and feature.evidence in help_text
        if feature.stage == "已移除":
            assert key not in SETTING_KEYS and key not in DEFAULTS["agent"]
            assert f"{key} (已移除)" in help_text
    for key in ("quality_report_preview", "tool_output_synopsis", "reuse_regression_playtests"):
        assert f"{key} (稳定, 默认 true)" in help_text


def test_web_wrap_up_crossover_measures_runtime_only(tmp_path, monkeypatch, scripted_playtesting):
    from scripts.benchmark_web import agent_overrides

    reminders = []

    async def browser_with_gameplay_criterion(browser, game, output, scenario, **kwargs):
        from PIL import Image
        from ruojing.playtesting import check_expectation

        result = await scripted_playtesting(browser, game, output, scenario, **kwargs)
        image = Image.new("RGB", (8, 8))
        image.putpixel((3, 3), (255, 255, 255))
        image.save(output / "frame.png")
        result.update(entry="index.html", standalone=False)
        if scenario.name == "重开流程":
            # Exercise the same restart contract in both comparison arms.
            # Labels alone must not cause the runtime to accept a route.
            before = result["initial"] = dict(state=dict(phase="playing", moves=0))
            result.update(checks=[], input_actions=[])
            for index, step in enumerate(scenario.steps):
                after = dict(state=dict(phase="won", moves=1)) if index == 0 else result["initial"]
                check = check_expectation(step.expect, before, after)
                assert check["passed"]
                result["steps"].append(dict(index=index, action=step.model_dump(), observation=after, check=check))
                result["checks"].append(dict(check, label=step.label, step=index, criterion_id="target"))
                result["input_actions"].append(step.action)
                before = after
            result["screenshots"][0]["step_index"] = 1
            return result
        for check in result["checks"]:
            check.update(criterion_id="gameplay", step=0, source="state", operator="equals")
        return result

    async def engine_check(self, pid, action, *args, **kwargs):
        return dict(ok=True, action=action, log="受控工程检查")

    monkeypatch.setattr("ruojing.services.Services.build", engine_check)

    async def scripted_model(self, messages, tools=None, **kwargs):
        if isinstance(messages[0]["content"], list):
            return reply(json.dumps(dict(observations="截图夹具", issues=[], limitations="未测真人体验")))
        if not tools:
            return reply("总结")
        system = messages[0]["content"]
        increment = "expect.area=restart" in system
        if increment:
            assert "复测相关行为" in system and "首个写入回合" not in system
        else:
            assert "首个写入回合" in system and "最小补丁" in system
        done = tool_results(messages)
        if len(done) < 2:
            step = dict(action="touch" if done else "key", label="操作")
            step.update(dict(selector="button") if done else dict(key="Enter"))
            steps = [dict(step, expect=dict(area="ending", value="won")),
                     dict(step, label="重开", expect=dict(area="restart", path="moves", value=0))] if increment else [step]
            return reply("", call("play_game", name="重开流程" if increment else "受控流程",
                                  device="mobile" if done else "desktop", steps=steps))
        if increment and len(done) == 2:
            return reply("", call("engine_validate"), call("engine_run"))
        if len(done) == (4 if increment else 2):
            return reply("", call("review_playtest", evidence_id=json.loads(done[0 if increment else 1])["id"], focus="布局"))
        reminders.append(any(message["role"] == "user" and "最多合并做一轮" in message["content"] for message in messages))
        return reply("自报完成")

    async def independent_failure(*args):
        return dict(passed=False, checks={f"{device}/core/reset-moves": False for device in ("desktop", "mobile")}, scenarios=[])

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", scripted_model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", independent_failure)
    monkeypatch.setattr("ruojing.tools.playtest.run_scenario", browser_with_gameplay_criterion)
    args = options(tmp_path, case=["create-grid", "fix-restart"], repeat=2, max_requests=12, quality="high",
                   execution_mode="agent", production_route="engine", generation_options={"image": False, "model3d": False},
                   compare_agent_settings=agent_overrides(["web_wrap_up_limits=false"]))
    report = asyncio.run(execute(args, {"model": "test"}))
    assert report["conditions"]["model"]["truncation_max_tokens"] == 32768
    compared = report["settings_comparison"]
    assert compared["complete"], compared["problems"]
    rows = report["records"]
    for case, order in [("create-grid", ["baseline", "candidate", "candidate", "baseline"]),
                        ("fix-restart", ["candidate", "baseline", "baseline", "candidate"])]:
        assert [row["arm"] for row in rows if row["case"] == case] == order
    assert reminders == [row["arm"] == "baseline" for row in rows]
    assert len({row["project_id"] for row in rows}) == 8
    # The maker requests one focused review in both cases. The completed
    # incremental route also gets its own independent review on submission.
    assert all(not row["success"] and row["play_game_calls"] == 2 for row in rows)
    assert all(row["review_playtest_calls"] == (2 if row["case"] == "fix-restart" else 1) for row in rows)
    for arm in compared["by_arm"].values():
        assert arm["play_game_calls"] == 8 and arm["review_playtest_calls"] == 6
        assert arm["cached_prompt_tokens"] is None and arm["uncached_prompt_tokens"] is None


def test_cached_input_stays_unknown_when_any_trial_lacks_provider_cache_counts():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    for row in rows:
        row.update(cached_prompt_tokens=6, session_resumes=0, agent_sessions=3)
    result = compare(rows, expected, variants, runtime)
    assert result["by_arm"]["baseline"]["uncached_prompt_tokens"] == 4
    assert result["candidate_minus_baseline"]["cached_prompt_tokens"] == 0
    rows[1]["cached_prompt_tokens"] = None
    result = compare(rows, expected, variants, runtime)
    assert result["by_arm"]["candidate"]["cached_prompt_tokens"] is None
    assert result["candidate_minus_baseline"]["uncached_prompt_tokens"] is None


@pytest.mark.parametrize("changes,match", [
    ({"compare_agent_settings": {"max_session_resumes": 1}, "max_run_tokens": 0}, "max-run-tokens"),
    ({"compare_agent_settings": {"max_session_resumes": 1}, "compare_harness": "unused"}, "固定同一个 Harness"),
    ({"compare_agent_settings": {"auto_direct_web": True}, "knowledge": "compare"}, "knowledge"),
    ({"aa_report": "unused"}, "--aa-report 需要 --compare-harness 或 --compare-agent-setting"),
])
def test_agent_setting_comparison_rejects_unbounded_or_mixed_experiments(tmp_path, changes, match):
    args = options(tmp_path, **changes)
    with pytest.raises(ValueError, match=match):
        asyncio.run(execute(args, {"model": "unused"}))
    assert not args.output.exists()


@pytest.mark.parametrize("variant", ["compare_agent_settings", "compare_harness", "compare_web_skill"])
@pytest.mark.parametrize("selected", [["add-shield-hazard"], None])
def test_comparisons_reject_missing_task_specs_before_loading_variants_or_calling_models(tmp_path, monkeypatch, variant, selected):
    def unexpected(*args, **kwargs):
        pytest.fail("Incomplete task inputs must be rejected before preparing any trials")
    monkeypatch.setattr("ruojing.benchmark.freeze", unexpected)
    monkeypatch.setattr("ruojing.benchmark.run_case", unexpected)
    value = {"auto_direct_web": True} if variant == "compare_agent_settings" else "unused"
    args = options(tmp_path, case=selected, **{variant: value})
    with pytest.raises(ValueError, match="add-shield-hazard.*--knowledge on"):
        asyncio.run(execute(args, {"model": "unused"}))
    assert not args.output.exists()


@pytest.mark.parametrize("defect", ["missing", "empty", "duplicate", "undeclared"])
def test_task_spec_dependency_is_validated_even_when_knowledge_is_on(tmp_path, monkeypatch, defect):
    spec = suite()
    case = next(c for c in spec["cases"] if c["id"] == "add-shield-hazard")
    title = case["required_knowledge"][0]
    entry = next(e for e in spec["knowledge"] if e["title"] == title)
    if defect == "missing":
        spec["knowledge"].remove(entry)
    elif defect == "empty":
        entry["content"] = "   "
    elif defect == "duplicate":
        spec["knowledge"].append(copy.deepcopy(entry))
    else:
        case.pop("required_knowledge")
    monkeypatch.setattr("ruojing.benchmark.suite", lambda: spec)
    args = options(tmp_path, case=[case["id"]], knowledge="on", compare_agent_settings={"auto_direct_web": True})
    with pytest.raises(ValueError, match="知识规范|required_knowledge"):
        asyncio.run(execute(args, {"model": "unused"}))
    assert not args.output.exists()


def test_both_comparison_arms_receive_the_same_required_knowledge(tmp_path, monkeypatch):
    async def controlled_model(self, messages, tools=None, **kwargs):
        if any(tool["function"]["name"] == "submit_plan" for tool in tools or []):
            return reply("", call("submit_plan", summary="受控护盾任务", tasks=[
                dict(id="web", role="web_engineer", title="护盾", instructions="按规范实现护盾")]))
        return reply("受控响应")

    async def grade(*args):
        return dict(passed=True, checks={"independent": True}, scenarios=[])

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", controlled_model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", grade)
    args = options(tmp_path, case=["add-shield-hazard"], knowledge="on", max_requests=12,
                   compare_agent_settings={"auto_direct_web": True}, execution_mode="auto")
    report = asyncio.run(execute(args, {"model": "fixture"}))
    assert report["schema_version"] == 3
    assert len(report["records"]) == 2
    title = "星格寻路 · 护盾补给与裂隙机关规范"
    for row in report["records"]:
        assert row["task_input"] == dict(required_knowledge=[title], missing_knowledge=[], complete=True)
        folder = args.output / f"add-shield-hazard-{row['arm']}-1"
        run = json.loads((folder / "run.json").read_text("utf-8"))
        assert title in [item["title"] for item in run["context"]["knowledge_catalog"]]
        assert row["seeded_knowledge_ids"]


def test_cli_rejects_missing_specs_before_browser_discovery_and_credentials(tmp_path, monkeypatch, capsys):
    from scripts import benchmark_web
    def unexpected(*args, **kwargs):
        pytest.fail("Input validation must precede browser discovery and execution")
    monkeypatch.setattr(benchmark_web.WebEngine, "browser", unexpected)
    monkeypatch.setattr(benchmark_web, "execute", unexpected)
    monkeypatch.delenv("RUOJING_BROWSER", raising=False)
    with pytest.raises(SystemExit) as error:
        benchmark_web.main(["--mode", "live", "--case", "add-shield-hazard",
            "--compare-agent-setting", "auto_direct_web=true", "--max-run-tokens", "80000",
            "--output", str(tmp_path / "out")])
    assert error.value.code == 2 and "--knowledge on" in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize("input_state", [
    dict(complete=False, missing_knowledge=[]),
    dict(complete=True, missing_knowledge=["护盾规范"]),
])
def test_comparison_never_claims_improvement_from_missing_task_input(input_state):
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[1]["task_input"] = input_state
    result = compare(rows, expected, variants, runtime)
    assert not result["complete"]
    assert result["candidate_minus_baseline"]["success_rate"] is None
    assert any("必需知识规范" in reason for item in result["problems"] for reason in item["reasons"])


@pytest.mark.parametrize("values,error", [
    (["auto_direct_web=true", "max_session_resumes=1"], None),
    (["session_resume_escalate_model=true", "directed_team_notes=true"], None),
    (["max_steps=40"], "KEY 可选"),
    (["auto_direct_web=1"], "true 或 false"),
    (["session_resume_escalate_model=1"], "true 或 false"),
    (["directed_team_notes=false"], "没有可比较的差异"),
    (["max_session_resumes=9"], "max_session_resumes"),
    (["max_session_resumes=0"], "没有可比较的差异"),
    (["max_replans=1", "max_replans=2"], "重复"),
])
def test_cli_parses_and_validates_agent_setting_overrides(tmp_path, monkeypatch, values, error):
    from scripts import benchmark_web

    captured = []
    async def controlled_execute(args, config):
        captured.append(copy.deepcopy(args))
        return {"records": [{"success": True}], "settings_comparison": {"complete": True}}

    monkeypatch.setattr(benchmark_web, "execute", controlled_execute)
    for name in ("URL", "MODEL", "KEY"):
        monkeypatch.setenv("RJ_TEST_" + name, "test-only")
    argv = ["--mode", "live", "--output", str(tmp_path / "out"), "--browser", "unused", "--max-run-tokens", "100000",
            "--execution-mode", "auto", "--production-route", "auto", "--case", "create-grid"]
    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda *args: None)
    for value in values:
        argv += ["--compare-agent-setting", value]
    if error is None:
        assert benchmark_web.main(argv) == 0
        expected_overrides = dict(item.split("=", 1) for item in values)
        expected_overrides = {k: (v == "true" if v in {"true", "false"} else int(v)) for k, v in expected_overrides.items()}
        assert captured[0].compare_agent_settings == expected_overrides
        assert captured[0].production_route == "auto"
        return
    with pytest.raises(SystemExit):
        benchmark_web.main(argv)
    assert not captured


def _pair(case, base_checks, cand_checks):
    from ruojing.benchmark_effects import delivery_pair

    def arm(checks):
        return dict(delivered=False, passed_checks=sum(checks.values()), checks=len(checks),
                    failed_checks=sorted(k for k, v in checks.items() if not v), requests=1, total_tokens=1,
                    harness_sha=None, project_id=None, run_id=None)
    return delivery_pair(case, 1, arm(base_checks), arm(cand_checks), True)


def test_assertion_rate_is_primary_metric_and_needs_aa_noise():
    from ruojing.benchmark_effects import assertion_effect
    pairs = [_pair("a", {"x": True, "y": False, "z": False}, {"x": True, "y": True, "z": False}),
             _pair("b", {"x": False, "y": False}, {"x": True, "y": False})]
    uncalibrated = assertion_effect(pairs, 2)
    assert uncalibrated["baseline"]["rate"] == 0.2 and uncalibrated["candidate"]["rate"] == 0.6
    assert uncalibrated["rate_delta"] == 0.4 and uncalibrated["regressed_checks"] == 0
    assert uncalibrated["verdict"] == "未校准" and not uncalibrated["promotable"]
    assert assertion_effect(pairs, 2, noise=0.1)["verdict"] == "改善"
    assert assertion_effect(pairs, 2, noise=0.5)["verdict"] == "波动内"
    lossy = pairs + [_pair("c", {"x": True}, {"x": False})]
    effect = assertion_effect(lossy, 3, noise=0.1)
    assert effect["regressed_checks"] == 1 and effect["verdict"] == "有断言退化" and not effect["promotable"]
    assert assertion_effect(pairs, 3, noise=0.1)["verdict"] == "证据不足"  # A missing pair is never a zero.


def test_delivery_uses_weighted_budget_and_independent_raw_ceiling():
    from ruojing.benchmark_effects import arm_result

    row = dict(success=True, after={"checks": {"restart": True}}, usage_complete=True,
               usage={"prompt_tokens": 650000, "completion_tokens": 20000}, model_requests=15)
    limits = dict(max_run_tokens=500000, max_requests=60)
    row["token_budget"] = dict(used=220000, limit=500000, raw_used=670000, raw_limit=2000000)
    assert arm_result(row, limits)["delivered"] is True
    row["token_budget"]["raw_used"] = 2000001
    assert arm_result(row, limits)["delivered"] is False
    row["token_budget"].update(raw_used=670000, used=500001)
    assert arm_result(row, limits)["delivered"] is False


def test_aa_run_measures_spread_and_feeds_later_ab(tmp_path, monkeypatch):
    from ruojing.harness_benchmark import aa_reference, check_options
    outcomes = iter([True, False, True, True, False, True, True, False])

    async def model(self, messages, tools=None, **kwargs):
        return ChatResult(content="受控测试响应", usage={"prompt_tokens": 30, "completion_tokens": 8})

    async def grade(*args):
        win = next(outcomes)
        return {"passed": False, "checks": {"independent-win": win, "independent-move": False}, "scenarios": []}

    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", model)
    monkeypatch.setattr("ruojing.benchmark.evaluate", grade)
    config = {"model": "test-model"}
    args = options(tmp_path, aa=True, repeat=2, max_requests=12, execution_mode="agent", creation_stage="deliver")
    report = asyncio.run(execute(args, config))
    compared = report["harness_comparison"]
    assert compared["complete"], compared["problems"]
    assert compared["identical_content"]
    assert report["harnesses"]["baseline"]["harness_sha"] == report["harnesses"]["candidate"]["harness_sha"]
    assert {row["creation_stage"] for row in report["records"]} == {"deliver"}
    effect = compared["assertion_effect"]
    assert effect["complete"] and effect["pair_spread"] == 0.25  # one pair differs by 1/2, one by 0.
    assert "AA" in (args.output / "report.md").read_text("utf-8")
    aa_report = args.output / "report.json"
    reference = aa_reference(aa_report)
    assert reference["noise"] == 0.25 and reference["conditions_sha"] == report["conditions_sha"]
    assert reference["runtime"] == report["runtime"]
    assert reference["harness_sha"] == report["harnesses"]["baseline"]["harness_sha"]
    assert reference["cases"] == [args.case[0]]

    ab = SimpleNamespace(**dict(vars(args), aa=False, aa_report=aa_report, aa_reference=reference,
                                compare_agent_settings={"execution_plan": True}, output=tmp_path / "settings-ab"))
    changed_budget = SimpleNamespace(**dict(vars(ab), max_run_tokens=100000))
    with pytest.raises(ValueError, match="波动阈值不适用"):
        asyncio.run(execute(changed_budget, config))
    assert not ab.output.exists()

    calibrated = asyncio.run(execute(ab, config))
    settings_result = calibrated["settings_comparison"]
    assert settings_result["complete"], settings_result["problems"]
    assert calibrated["conditions_sha"] != reference["conditions_sha"]
    assert all(row["conditions_sha"] == calibrated["conditions_sha"] for row in calibrated["records"])
    assert settings_result["aa_reference"] == reference
    effect = settings_result["assertion_effect"]
    assert effect["noise_threshold"] == 0.25
    assert effect["rate_delta"] == 0.5
    assert effect["verdict"] == "改善"
    markdown = (ab.output / "report.md").read_text("utf-8")
    assert "AA 波动阈值 25.0%" in markdown and "独立断言通过率）**改善**" in markdown

    compared["usage_complete"] = False
    interrupted = args.output / "interrupted-aa.json"
    interrupted.write_text(json.dumps(report), encoding="utf-8")
    with pytest.raises(ValueError, match="模型用量完整"):
        aa_reference(interrupted)
    with pytest.raises(ValueError):
        check_options(options(tmp_path, aa=True, compare_agent_settings={"x": True}))
    with pytest.raises(ValueError):
        aa_reference(args.output / "harnesses/baseline-validation.json")


def test_goal_review_comparison_preserves_unknown_metrics():
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0].update(goal_review_eligible=1, goal_review_calls=0, goal_repairs=0, goal_no_progress_stops=0)
    rows[1].update(goal_review_eligible=1, goal_review_calls=2, goal_repairs=1, goal_no_progress_stops=1)
    result = compare(rows, expected, variants, runtime)
    changes = result["candidate_minus_baseline"]
    assert [changes[key] for key in ("goal_review_eligible", "goal_review_calls", "goal_repairs", "goal_no_progress_stops")] == [0, 2, 1, 1]
    assert "| 独立目标评审请求数 | 0 | 2 | 2 |" in harness_markdown(result, "运行开关")
    del rows[0]["goal_review_calls"]
    assert compare(rows, expected, variants, runtime)["candidate_minus_baseline"]["goal_review_calls"] is None


def test_comparison_aggregates_model_switches_and_directed_notes():
    from ruojing.harness_benchmark import markdown
    rows, expected, variants, runtime = synthetic_comparison_inputs()
    rows[0].update(session_model_switches=0, directed_notes_sent=0, directed_notes_delivered=0)
    rows[1].update(session_model_switches=1, directed_notes_sent=2, directed_notes_delivered=2)
    result = compare(rows, expected, variants, runtime)
    assert result["complete"]
    assert result["candidate_minus_baseline"]["session_model_switches"] == 1
    assert result["candidate_minus_baseline"]["directed_notes_sent"] == 2
    assert result["candidate_minus_baseline"]["directed_notes_delivered"] == 2
    rendered = markdown(result, label="运行开关")
    assert "原会话切模型次数" in rendered and "定向团队笔记发送数" in rendered and "定向团队笔记实时送达数" in rendered
