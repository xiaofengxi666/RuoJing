import asyncio
import json
from types import SimpleNamespace

import pytest

from ruojing.benchmark import expected_check_names, suite, summarize, validate_task_inputs
from ruojing.benchmark_data import GRID_RUNTIME_FEATURES
from ruojing.harness_benchmark import conditions
from ruojing.llm import ChatResult
from scripts import benchmark_runtime_ab, benchmark_web, price_runtime_matrix
from scripts.benchmark_runtime_ab import ARMS, EXPERIMENTS, SETTINGS, compare_controlled, experiment_settings


def comparison_inputs():
    case_id = "fix-restart"
    cases = {case["id"]: case for case in suite()["cases"]}
    plan = [(case_id, 1, arm) for arm in ARMS]
    fingerprints = dict(runtime_sha="frozen", conditions_sha="fixed", memory_fixture_sha="same")
    checks = dict.fromkeys(expected_check_names(["core"]), True)
    before = {key: not key.endswith("reset-moves") for key in checks}
    rows = [dict(**fingerprints, arm=arm, case=case_id, repetition=1, kind="fix", mode="controlled",
                 run_status="completed", success=True, agent_overrides=SETTINGS[arm], before_revision="seed",
                 before=dict(checks=before, evaluated=True, passed=False), static=dict(ok=True),
                 after=dict(checks=dict(checks), evaluated=True, passed=True), model_responses=3, model_requests=3,
                 usage_complete=True, usage=dict(prompt_tokens=100 + index, completion_tokens=10), task_steps=3,
                 status_queries=index, memory_shadow_runs=index, memory_selection_changes=0, memory_recalled=8,
                 memory_fixture_selection=list(range(1, 9)))
            for index, arm in enumerate(ARMS)]
    return rows, plan, cases, fingerprints


def test_controlled_totals_are_separate_from_live_and_unknown_prices_stay_unknown():
    rows, plan, cases, fingerprints = comparison_inputs()
    report = compare_controlled(rows, plan, cases, fingerprints)
    assert report["complete"] and report["candidate_minus_baseline"]["total_tokens"] == 1
    assert report["by_arm"]["candidate"]["task_steps"] == 3
    assert report["candidate_minus_baseline"]["estimated_cost"] is None
    assert summarize(rows)["attempts"] == 0
    rows[1].update(run_status="incomplete", success=False)
    report = compare_controlled(rows, plan, cases, fingerprints)
    assert report["complete"] and report["candidate_minus_baseline"]["success_rate"] == -1


@pytest.mark.parametrize("fault", ["missing", "duplicate", "stale", "incomplete_usage", "missing_assertion", "false_green",
                                    "missing_steps", "replay", "wrong_mode", "no_shadow", "no_inspection"])
def test_controlled_comparison_rejects_incomplete_or_changed_evidence(fault):
    rows, plan, cases, fingerprints = comparison_inputs()
    candidate = rows[-1]
    if fault == "missing":
        rows.pop()
    elif fault == "duplicate":
        rows.append(candidate)
    elif fault == "missing_assertion":
        candidate["after"]["checks"].popitem()
    elif fault == "false_green":
        candidate["after"]["checks"]["mobile/core/reset-moves"] = False
    else:
        candidate.update({"stale": dict(before_revision="different"), "incomplete_usage": dict(usage_complete=False),
                          "missing_steps": dict(task_steps=None), "replay": dict(replayed=True), "wrong_mode": dict(mode="live"),
                          "no_shadow": dict(memory_shadow_runs=0), "no_inspection": dict(status_queries=0)}[fault])
    report = compare_controlled(rows, plan, cases, fingerprints)
    assert not report["complete"] and report["problems"]
    assert all(value is None for value in report["candidate_minus_baseline"].values())


@pytest.mark.parametrize("experiment", EXPERIMENTS)
def test_controlled_arms_distinguish_selected_memory_from_shadow_samples(experiment):
    rows, plan, cases, fingerprints = comparison_inputs()
    settings = experiment_settings(experiment)
    assert not any(settings["baseline"].values())
    enabled = {key for key, state in settings["candidate"].items() if state}
    assert enabled == {"aa": set(), "combined": {"inspect_run_status", "memory_hybrid", "memory_shadow"}}.get(experiment, {experiment})
    candidate = rows[1]
    candidate.update(agent_overrides=settings["candidate"], status_queries=int("inspect_run_status" in enabled),
                     memory_shadow_runs=int("memory_shadow" in enabled))
    if "memory_hybrid" in enabled:
        candidate["memory_fixture_selection"][-1] = 9
    report = compare_controlled(rows[::-1], plan[::-1], cases, fingerprints, experiment)
    assert report["complete"], report["problems"]
    pair, = report["pairs"]
    assert pair["token_delta"] == 1
    assert pair["selection_changed"] == ("memory_hybrid" in enabled)
    assert pair["added"] == ([9] if "memory_hybrid" in enabled else [])
    assert pair["removed"] == ([8] if "memory_hybrid" in enabled else [])
    candidate["agent_overrides"] = dict(settings["candidate"], memory_shadow="memory_shadow" not in enabled)
    assert not compare_controlled(rows, plan, cases, fingerprints, experiment)["complete"]


@pytest.mark.parametrize("selection", [None, [], [1] * 8, [None] * 8, list(range(2, 10)), list(range(8, 0, -1))])
def test_shadow_only_must_not_change_applied_memory(selection):
    rows, plan, cases, fingerprints = comparison_inputs()
    rows[1].update(agent_overrides=experiment_settings("memory_shadow")["candidate"],
                   status_queries=0, memory_fixture_selection=selection)
    report = compare_controlled(rows, plan, cases, fingerprints, "memory_shadow")
    assert not report["complete"] and not report["pairs"]
    assert report["candidate_minus_baseline"]["total_tokens"] is None


def test_fixed_history_needs_matching_cases_and_paired_arms():
    options = SimpleNamespace(mode="live", case=["fix-restart"], memory_fixture="grid-v1")
    with pytest.raises(ValueError, match="AA"):
        validate_task_inputs(suite(), options)
    options.aa = True
    assert [case["id"] for case in validate_task_inputs(suite(), options)] == ["fix-restart"]
    options.case.append("add-pause")
    with pytest.raises(ValueError, match="fix-mobile-layout"):
        validate_task_inputs(suite(), options)


def test_controlled_matrix_preserves_partial_reports_and_stops_on_an_invalid_comparison(tmp_path, monkeypatch):
    async def run(output, browser, repeat, input_price, output_price, experiment):
        assert output.name == experiment and output.is_dir()
        problems = [] if experiment == "aa" else ["丢失断言"]
        return dict(complete=not problems, problems=problems, by_arm={}, candidate_minus_baseline={})

    monkeypatch.setattr(benchmark_runtime_ab, "run", run)
    report = asyncio.run(benchmark_runtime_ab.run_matrix(tmp_path, "unused", 1, None, None))
    assert report == json.loads((tmp_path / "report.json").read_text("utf-8"))
    assert not report["complete"] and report["problems"] == ["inspect_run_status: 丢失断言"]
    assert list(report["experiments"]) == ["aa", "inspect_run_status"]


@pytest.mark.parametrize("extra,reason", [([], "需要 --mode live"), (["--mode", "live"], "--max-run-tokens"),
    (["--mode", "live", "--max-run-tokens", "1", "--aa"], "自动管理"),
    (["--mode", "live", "--max-run-tokens", "1", "--case", "add-pause"], "fix-restart"),
    (["--mode", "live", "--max-run-tokens", "1", "--compare-agent-setting", "memory_shadow=true"], "不能同时"),
    (["--mode", "live", "--max-run-tokens", "1"], "RJ_TEST_URL")])
def test_live_matrix_preflight_never_launches_or_creates_output(tmp_path, monkeypatch, capsys, extra, reason):
    for key in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda *args: pytest.fail("unexpected launch"))
    output = tmp_path / "matrix"
    with pytest.raises(SystemExit) as error:
        benchmark_web.main(["--runtime-matrix", "--output", str(output), "--browser", "unused", *extra])
    assert error.value.code == 2 and reason in capsys.readouterr().err
    assert not output.exists()


@pytest.mark.parametrize("path,direct", [("/", True), ("/compatible/v1", False)])
def test_live_matrix_uses_only_explicit_file_config(tmp_path, monkeypatch, capsys, path, direct):
    for name in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY"):
        monkeypatch.setenv(name, "parent-marker")
    env_file = tmp_path / "model.env"
    env_file.write_text(f'RJ_TEST_URL=https://benchmark.invalid{path}\nRJ_TEST_MODEL="file-model"\n'
                        "RJ_TEST_KEY='file-only-marker='\n", encoding="utf-8-sig")
    argv = ["--runtime-matrix", "--mode", "live", "--browser", "unused", "--output", str(tmp_path / "matrix"),
            "--max-run-tokens", "400000", "--env-file", str(env_file)]
    if direct:
        argv.append("--direct")
    launched = []

    async def inspect_config(args, config):
        assert config["base_url"] == "https://benchmark.invalid" + ("/v1" if path == "/" else path)
        assert config["model"] == "file-model" and config["api_key"] == "file-only-marker="
        assert config.get("use_environment_proxy", True) is not direct
        frozen = conditions(config, args)
        assert frozen["model"].get("use_environment_proxy", True) is not direct
        assert "file-only-marker" not in json.dumps(frozen)
        return {"complete": True, "experiments": {"aa": {"all_delivered": True}}}

    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda script, output, args: launched.extend(args))
    monkeypatch.setattr(benchmark_web, "run_runtime_matrix", inspect_config)
    assert benchmark_web.main(argv) == 0
    captured = capsys.readouterr()
    assert launched == argv and "file-only-marker" not in str(launched) + captured.out + captured.err


@pytest.mark.parametrize("extra,model_line,reason", [
    ([], "", "不能用于自检"),
    (["--mode", "live", "--replay-cassette", "unused"], "", "不能用于自检"),
    (["--mode", "live"], "", "RJ_TEST_MODEL"),
    (["--mode", "live"], "RJ_TEST_MODEL=one\nRJ_TEST_MODEL=two", "重复"),
])
def test_file_preflight_rejects_invalid_inputs_without_launch(tmp_path, monkeypatch, capsys, extra, model_line, reason):
    env_file = tmp_path / "model.env"
    env_file.write_text(f"RJ_TEST_URL=https://benchmark.invalid\nRJ_TEST_KEY=file-only-marker\n{model_line}", "utf-8")
    monkeypatch.setenv("RJ_TEST_MODEL", "parent-marker")
    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda *args: pytest.fail("unexpected launch"))
    output = tmp_path / "matrix"
    with pytest.raises(SystemExit) as error:
        benchmark_web.main(["--output", str(output), "--browser", "unused", "--env-file", str(env_file), *extra])
    captured = capsys.readouterr()
    assert error.value.code == 2 and reason in captured.err
    assert "file-only-marker" not in captured.out + captured.err and not output.exists()


def test_live_file_must_stay_outside_frozen_inputs_and_direct_requires_live(tmp_path, capsys):
    output = tmp_path / "unused"
    for options, reason in [(["--mode", "live", "--env-file", benchmark_web.__file__], "冻结源码"),
                            (["--direct"], "不能用于自检"),
                            (["--mode", "live", "--direct", "--replay-cassette", "unused"], "回放")]:
        with pytest.raises(SystemExit) as error:
            benchmark_web.main(["--output", str(output), *options])
        assert error.value.code == 2 and reason in capsys.readouterr().err
    assert not output.exists()


def test_offline_pricing_counts_only_recorded_arms_and_preserves_unknowns(tmp_path, capsys):
    arms = {arm: dict(recorded_attempts=1, expected_attempts=1, model_requests=2, prompt_tokens=100,
                      completion_tokens=10, cached_prompt_tokens=40) for arm in ARMS}
    report = dict(mode="live", experiment="matrix", planned_trials=8, complete=False, status="incomplete",
                  stopped_after="aa", experiments={"aa": dict(complete=False, usage_complete=False, by_arm=arms)})
    path = tmp_path / "report.json"
    original = json.dumps(report)
    path.write_text(original, "utf-8")
    price_runtime_matrix.main([str(path), "--input-price", "2", "--output-price", "4", "--cached-input-price", "1"])
    priced = json.loads(capsys.readouterr().out)
    assert path.read_text("utf-8") == original
    assert not priced["matrix_complete"] and priced["recorded"]["recorded_attempts"] == 2
    assert priced["recorded_estimated_cost"] == .0004
    assert priced["estimated_cost_by_stage"]["aa"]["candidate_minus_baseline"] is None
    report["experiments"]["aa"].update(complete=True, usage_complete=True, assertion_effect={"complete": False})
    arms["candidate"]["cached_prompt_tokens"] = None
    rates = dict(input_price=2, output_price=4)
    flat = price_runtime_matrix.price_matrix(report, **rates)
    assert flat["recorded_estimated_cost"] == .00048
    assert flat["estimated_cost_by_stage"]["aa"]["candidate_minus_baseline"] is None
    assert price_runtime_matrix.price_matrix(report, **rates, cached_input_price=1)["recorded_estimated_cost"] is None
    arms["candidate"]["prompt_tokens"] = None
    assert price_runtime_matrix.price_matrix(report, **rates)["recorded_estimated_cost"] is None
    arms["candidate"]["recorded_attempts"] = 0
    with pytest.raises(ValueError, match="分组记录"):
        price_runtime_matrix.price_matrix(report, **rates)


@pytest.mark.parametrize("overrides,rates", [({"mode": "controlled"}, {}), ({"status": "running"}, {}),
    ({"status": "interrupted"}, {}), ({}, {"input_price": 1}), ({}, {"cached_input_price": 1}),
    ({}, {"input_price": float("nan"), "output_price": 0}), ({}, {"input_price": 0, "output_price": -1})])
def test_offline_pricing_rejects_unfinished_inputs_or_invalid_prices(overrides, rates):
    report = dict(mode="live", experiment="matrix", planned_trials=8, status="completed", complete=True)
    with pytest.raises(ValueError):
        price_runtime_matrix.price_matrix({**report, **overrides}, **rates)


@pytest.mark.parametrize("metered", [False, True])
def test_live_matrix_calibrates_before_single_feature_trials(tmp_path, monkeypatch, metered):
    async def scripted(self, messages, tools=None, **kwargs):
        usage = dict(prompt_tokens=31, completion_tokens=7) if metered else {}
        return ChatResult(content="测试结束，不声明已修复。", usage=usage)

    async def oracle(*args):
        checks = {f"{device}/core/reset-moves": False for device in ("desktop", "mobile")}
        return dict(passed=False, evaluated=True, checks=checks, scenarios=[])

    monkeypatch.setenv("RJ_TEST_URL", "https://benchmark.invalid/v1")
    monkeypatch.setenv("RJ_TEST_MODEL", "local-test")
    monkeypatch.setenv("RJ_TEST_KEY", "synthetic-only-marker")
    monkeypatch.setattr("ruojing.llm.OpenAICompatible.chat", scripted)
    monkeypatch.setattr("ruojing.benchmark.evaluate", oracle)
    monkeypatch.setattr(benchmark_web.benchmark_snapshot, "launch", lambda *args: None)
    output = tmp_path / "matrix"
    status = benchmark_web.main(["--runtime-matrix", "--mode", "live", "--browser", "unused", "--output", str(output),
                                 "--max-run-tokens", "400000", "--case", "fix-restart", "--execution-mode", "expert",
                                 "--production-route", "engine", "--no-ai-image", "--no-ai-3d"])
    raw = (output / "report.json").read_text("utf-8")
    report = json.loads(raw)
    assert status == 1 and "synthetic-only-marker" not in raw
    assert price_runtime_matrix.price_matrix(report)["recorded_estimated_cost"] is None
    tariff = price_runtime_matrix.price_matrix(report, input_price=1, output_price=3)
    assert tariff["recorded_estimated_cost"] == (.000416 if metered else None)
    assert report["planned_trials"] == 8 and report["complete"] is metered
    if not metered:
        assert report["stopped_after"] == "aa" and list(report["experiments"]) == ["aa"]
        assert not (output / "inspect_run_status").exists()
        return
    assert list(report["experiments"]) == ["aa", *GRID_RUNTIME_FEATURES]
    for feature in GRID_RUNTIME_FEATURES:
        result = json.loads((output / feature / "report.json").read_text("utf-8"))
        assert result["agent_settings_arms"] == {"baseline": {}, "candidate": {feature: True}}
        assert result["settings_comparison"]["aa_reference"]["path"] == str((output / "aa/report.json").resolve())
        assert result["settings_comparison"]["assertion_effect"]["noise_threshold"] == 0
        assert result["settings_comparison"]["candidate_minus_baseline"]["estimated_cost"] is None
        assert not report["experiments"][feature]["all_delivered"]
