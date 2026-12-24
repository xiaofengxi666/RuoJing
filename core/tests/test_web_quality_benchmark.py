import asyncio
import base64
import hashlib
import json
from pathlib import Path

import pytest

from ruojing.benchmark import save
from ruojing.playtest_assets import source_revision
from ruojing.web_quality_benchmark import (
    SUITE, calibration, case_prompt, compare_choices, observed_choice, read_json, route_specs, rubric_pass, verified_scores,
)

from conftest import FakeModel, call, reply, tool_results


def test_quality_suite_has_independent_observable_choices():
    spec = read_json(SUITE)
    cases = spec["cases"]
    assert len(cases) == len({c["id"] for c in cases}) == 10
    assert {c["dimension"] for c in cases} == {"2d", "3d"}
    for case in cases:
        assert case["metric"] in case_prompt(case) and case["choice"] in case_prompt(case)
        assert "climax_label" in case_prompt(case)
        assert case["relation"] in {"different", "greater", "less"}
    assert compare_choices(["story-a", "story-b"], "different")
    assert not compare_choices([2, 4], "greater")
    assert not compare_choices([True, 2], "less")
    assert not compare_choices([None, None], "different")


@pytest.mark.parametrize("mismatch,resume", [(None, False), (None, True), ("recovery", True), ("switch", False),
                                             ("model", False), ("limit", False), ("initial", False),
                                             ("requests", False), ("seed", False)])
def test_polish_pairing_freezes_once_and_rejects_mismatched_workers(tmp_path, monkeypatch, mismatch, resume):
    import sys
    from ruojing import web_quality_benchmark as bench

    out = tmp_path / "experiment"
    jobs, snapshots = [], []
    monkeypatch.setenv("RJ_TEST_MODEL", "scripted")
    monkeypatch.setenv("RJ_TEST_URL", "http://localhost.invalid")
    monkeypatch.setenv("RJ_TEST_KEY", "fixture")
    monkeypatch.setattr(bench.benchmark_snapshot, "capture", lambda root, dest: snapshots.append(dest))
    monkeypatch.setattr(bench, "source_hash", lambda path: "same-source")
    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--mode", "live", "--compare-playtest-polish",
        "--repeat", "1", "--case", "frozen-lake", "--max-run-tokens", "150000", "--timeout", "120",
        "--browser", "fixture-browser", "--output", str(out), *(["--resume-incomplete-stream"] if resume else [])])

    async def evaluate(folder, job, case, source, rubric, judge, model_config):
        assert model_config == dict(base_url="http://localhost.invalid", api_key="fixture", model="scripted")
        assert not job["direct"] and judge.config["use_environment_proxy"]
        assert job["resume_incomplete_stream"] is resume and judge.limit == 1 and not judge.retry_transient
        jobs.append((source, job))
        enabled = job["playtest_polish"]
        generation = dict(initial_revision="initial", model="scripted", max_requests=job["max_requests"],
                          usage_complete=True, usage=dict(prompt_tokens=30, completion_tokens=10),
                          task_limits=dict(max_run_tokens=150000, max_task_seconds=120, budget_cost_weighted=False),
                          playtest_polish=dict(enabled=enabled, seed=job["seed"], cards=int(enabled), comparisons=int(enabled)))
        if resume:
            generation["stream_recovery"] = dict(enabled=True, failed_request=3, resumed=True, continued=True)
            generation["usage_complete"] = False
        if not enabled:
            if mismatch == "recovery":
                generation.pop("stream_recovery")
            elif mismatch == "switch":
                generation["playtest_polish"]["enabled"] = True
            elif mismatch == "limit":
                generation["task_limits"]["max_task_seconds"] = 121
            elif mismatch == "initial":
                generation["initial_revision"] = "other"
            elif mismatch == "model":
                generation["model"] = "other"
            elif mismatch == "requests":
                generation["max_requests"] += 1
            elif mismatch == "seed":
                generation["playtest_polish"]["seed"] += 1
        return dict(case=case["id"], generation=generation, gates=dict.fromkeys(bench.GATES, enabled),
                    delivery=dict(accepted=enabled, repaired=False),
                    scores={key: dict(score=2) for key in rubric}, passed=enabled)

    monkeypatch.setattr(bench, "evaluate_arm", evaluate)
    assert bench.main() == int(bool(mismatch))
    assert len(snapshots) == 1 and len(jobs) == 2 and jobs[0][0] == jobs[1][0] == snapshots[0]
    assert {job["playtest_polish"] for _, job in jobs} == {False, True}
    assert {**jobs[0][1], "playtest_polish": True} == {**jobs[1][1], "playtest_polish": True}
    result = read_json(out / "report.json")
    assert result["polish_arms"] == {"candidate": True, "baseline": False}
    assert result["evaluation_protocol"] == (9 if resume else 8)
    assert result["summary"]["candidate"]["first_delivery"]["accepted"] == 1
    assert result["summary"]["baseline"]["first_delivery"]["rate"] == 0
    assert result["summary"]["baseline"]["usage"]["generation_tokens"] == (None if resume else 40)
    if resume:
        assert result["summary"]["candidate"]["stream_recovery"] == dict(interrupted=1, resumed=1, continued=1, accepted=1)
        assert result["summary"]["baseline"]["stream_recovery"]["accepted"] == 0
        assert "重新收到完整主模型响应 1 次" in (out / "report.md").read_text("utf-8")
    assert result["summary"]["baseline"]["usage"]["tokens_per_pass"] is None
    assert "单次运行正式交付 1/1" in (out / "report.md").read_text("utf-8")
    assert result["summary"]["candidate"]["comparison_runs"] == 1 and result["summary"]["baseline"]["polish_runs"] == 0
    pair, = result["pairs"]
    assert pair["comparable"] is (mismatch is None)
    assert pair["score_delta"] == (None if mismatch else 0)
    assert result["polish_comparison"]["unverified" if mismatch else "enabled_only"] == 1
    assert "不代表玩家偏好" in (out / "report.md").read_text("utf-8")


@pytest.mark.parametrize("mismatch", [None, "switch", "seed", "requests", "unexpected_recheck"])
def test_recheck_pairing_retains_failure_cost_and_independent_verdict(tmp_path, monkeypatch, mismatch):
    import sys
    from ruojing import web_quality_benchmark as bench

    out = tmp_path / "experiment"
    jobs, snapshots = [], []
    monkeypatch.setenv("RJ_TEST_MODEL", "scripted")
    monkeypatch.setenv("RJ_TEST_URL", "http://localhost.invalid")
    monkeypatch.setenv("RJ_TEST_KEY", "fixture")
    monkeypatch.setattr(bench.benchmark_snapshot, "capture", lambda root, dest: snapshots.append(dest))
    monkeypatch.setattr(bench, "source_hash", lambda path: "same-source")
    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--mode", "live", "--compare-decision-recheck",
        "--repeat", "2", "--case", "frozen-lake", "--max-run-tokens", "150000", "--timeout", "120",
        "--browser", "fixture-browser", "--output", str(out)])

    async def evaluate(folder, job, case, source, rubric, judge, model_config):
        jobs.append((source, job))
        enabled = job["decision_recheck"]
        trial = dict(enabled=enabled, seed=job["seed"])
        generation = dict(initial_revision="initial", final_revision="final", model="scripted", decision_recheck=trial,
                          max_requests=job["max_requests"], usage_complete=True, usage=dict(prompt_tokens=80, completion_tokens=20),
                          task_limits=dict(max_run_tokens=150000, max_task_seconds=120, budget_cost_weighted=False))
        keys = {"desktop-A": "wait", "desktop-B": "now"}
        if job["seed"] == 123:
            trial.update(first_failure=dict(relation_failed=True, keys=keys), edited=True)
            if enabled or mismatch == "unexpected_recheck":
                trial["recheck"] = dict(status="passed")
            if not enabled:
                if mismatch == "switch":
                    trial["enabled"] = True
                if mismatch == "seed":
                    trial["seed"] = 124
                if mismatch == "requests":
                    generation["max_requests"] += 1
        passed = enabled or job["seed"] == 124
        return dict(case=case["id"], generation=generation, replay_revision="final", decision_keys=keys,
                    gates=dict.fromkeys(bench.GATES, passed), scores={key: dict(score=2) for key in rubric}, passed=passed)

    monkeypatch.setattr(bench, "evaluate_arm", evaluate)
    assert bench.main() == int(bool(mismatch))
    assert len(snapshots) == 1 and len(jobs) == 4 and all(source == snapshots[0] for source, job in jobs)
    assert [job["decision_recheck"] for source, job in jobs] in ([False, True, True, False], [True, False, False, True])
    for index in (0, 2):
        assert {**jobs[index][1], "decision_recheck": True} == {**jobs[index + 1][1], "decision_recheck": True}
    report = read_json(out / "report.json")
    assert report["recheck_arms"] == {"candidate": True, "baseline": False}
    assert report["recheck_comparison"]["unverified" if mismatch else "enabled_only"] == 1
    assert report["recheck_comparison"]["both"] == 1
    baseline = report["summary"]["baseline"]["recheck"]
    candidate = report["summary"]["candidate"]["recheck"]
    assert baseline["defects"] == candidate["defects"] == 1
    assert baseline["repair_rate"] == 0 and candidate["repair_rate"] == 1
    assert baseline["tokens_per_pass"] == 200 and candidate["tokens_per_pass"] == 100
    assert candidate["cost_per_pass"] is None and candidate["rechecks"] == 1
    assert "独立验证修复 1/1" in (out / "report.md").read_text("utf-8")


@pytest.mark.parametrize("condition", ["continued", "no_failure", "no_budget", "baseline_only", "unverified", "wrong_switch",
                                       "unexpected_resume", "wrong_seed", "no_polish", "no_recheck", "wrong_judge", "lost_usage"])
def test_stream_pairing_compares_one_switch_and_counts_only_observed_recoveries(tmp_path, monkeypatch, condition):
    import sys
    from ruojing import web_quality_benchmark as bench

    out = tmp_path / "experiment"
    jobs, snapshots = [], []
    config = tmp_path / "models.env"
    config.write_text("RJ_TEST_MODEL=scripted\nRJ_TEST_URL=https://localhost.invalid\nRJ_TEST_KEY=fixture\n", "utf-8")
    monkeypatch.setattr(bench.benchmark_snapshot, "capture", lambda root, dest: snapshots.append(dest))
    monkeypatch.setattr(bench, "source_hash", lambda path: "same-source")
    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--mode", "live", "--compare-stream-resume",
        "--repeat", "1", "--case", "frozen-lake", "--max-run-tokens", "1700000", "--timeout", "1500",
        "--browser", "fixture-browser", "--env-file", str(config), "--direct", "--output", str(out)])

    async def evaluate(folder, job, case, source, rubric, judge, model_config):
        jobs.append(job)
        assert source == snapshots[0] and job["seed"] == 123 and job["compare_stream_resume"]
        assert job["playtest_polish"] is job["decision_recheck"] is True
        assert judge.limit == 1 and not judge.retry_transient and judge.default_model == "scripted"
        enabled = job["resume_incomplete_stream"]
        failed = condition != "no_failure" and not (enabled and condition == "baseline_only")
        resumed = enabled and failed and condition != "no_budget"
        recovery = dict(enabled=enabled, main_interruptions=int(failed), resumed=resumed, continued=resumed)
        if failed:
            recovery["failed_request"] = 19
        generation = dict(initial_revision="initial", model="scripted", vision_model="scripted", max_requests=90,
                          task_limits=dict(max_run_tokens=1700000, max_task_seconds=1500, budget_cost_weighted=False),
                          stream_recovery=recovery, playtest_polish=dict(enabled=True, seed=123),
                          decision_recheck=dict(enabled=True, seed=123), usage_complete=not failed,
                          usage=dict(prompt_tokens=80, completion_tokens=20))
        if not enabled:
            if condition == "unverified":
                generation.pop("stream_recovery")
            elif condition == "wrong_switch":
                recovery["enabled"] = True
            elif condition == "unexpected_resume":
                recovery["resumed"] = True
            elif condition == "wrong_seed":
                generation["decision_recheck"]["seed"] += 1
            elif condition == "no_polish":
                generation["playtest_polish"]["enabled"] = False
            elif condition == "no_recheck":
                generation.pop("decision_recheck")
            elif condition == "wrong_judge":
                generation["vision_model"] = "other"
            elif condition == "lost_usage":
                generation["usage_complete"] = True
        passed = not failed or resumed
        return dict(case=case["id"], generation=generation, gates=dict.fromkeys(bench.GATES, passed),
                    delivery=dict(accepted=passed, repaired=False), scores={key: dict(score=2) for key in rubric}, passed=passed)

    monkeypatch.setattr(bench, "evaluate_arm", evaluate)
    comparable = condition in {"continued", "no_failure", "no_budget", "baseline_only"}
    assert bench.main() == int(not comparable or condition == "no_budget")
    assert len(snapshots) == 1 and len(jobs) == 2
    assert {job["resume_incomplete_stream"] for job in jobs} == {False, True}
    assert {**jobs[0], "resume_incomplete_stream": True} == {**jobs[1], "resume_incomplete_stream": True}
    report = read_json(out / "report.json")
    assert report["evaluation_protocol"] == 10 and "resume_incomplete_stream" not in report["limits"]
    assert report["stream_resume_arms"] == dict(baseline=False, candidate=True)
    assert report["pairs"][0]["comparable"] is comparable
    assert report["stream_resume_comparison"]["unverified"] == int(not comparable)
    observed = int(condition == "continued")
    triggered = int(condition in {"continued", "no_budget"})
    assert report["stream_resume_evidence"] == dict(comparable=int(comparable), both_interrupted=triggered,
        candidate_interrupted=triggered, resumed=observed, continued=observed, accepted=observed)
    assert ("不能据此判断恢复收益" in (out / "report.md").read_text("utf-8")) is (not observed)
    if condition == "no_failure":
        assert report["stream_resume_comparison"]["both"] == 1
        assert report["summary"]["candidate"]["first_delivery"]["accepted"] == 1
    if condition == "continued":
        assert report["summary"]["candidate"]["usage"]["generation_tokens"] is None
        assert report["summary"]["baseline"]["stream_recovery"]["main_interruptions"] == 1


def test_preview_polish_counts_only_distinct_successful_previews_in_this_run(tmp_path):
    from scripts.benchmark_web_quality import preview_polish_counts

    events = []
    for index, changes in enumerate([{}, {"run_id": "other"}, {"evidence_scope": None}, {"ok": False},
                                     {"id": "mismatch"}, {"polish": None}, {"polish": True},
                                     {"polish": {"burst": {"step": 1}}}]):
        identity = f"pt_{index:032x}"
        folder = tmp_path / "runtime/playtests" / identity
        folder.mkdir(parents=True)
        report = dict(id=identity, run_id="current", ok=True, evidence_scope="choice_preview", polish={"comparison": {}})
        save(folder / "report.json", {**report, **changes})
        events.append(dict(type="playtest.executed", data=dict(evidence_id=identity)))
    events.append(dict(type="playtest.executed", data=dict(evidence_id="pt_" + "f" * 32)))
    assert preview_polish_counts(events * 2, tmp_path, "current") == dict(preview_cards=2, preview_comparisons=1)


def test_live_env_file_is_isolated_for_worker_and_judge(tmp_path, monkeypatch):
    import os
    import sys
    from types import SimpleNamespace
    from ruojing import web_quality_benchmark as bench

    output = tmp_path / "results"
    config = tmp_path / ".env.rj-test.local"
    config.write_text("RJ_TEST_URL=https://local.invalid\nRJ_TEST_KEY='fixture-only=abc'\nRJ_TEST_MODEL=creator\n"
                      "RJ_TEST_JUDGE_MODEL=ignore\nUNRELATED_KEY=ignore", encoding="utf-8-sig")
    for name in ("RJ_TEST_URL", "RJ_TEST_KEY", "RJ_TEST_MODEL", "RJ_TEST_JUDGE_MODEL", "UNRELATED_KEY"):
        monkeypatch.setenv(name, "parent")
    monkeypatch.setattr(bench.benchmark_snapshot, "capture", lambda *_: None)
    monkeypatch.setattr(bench, "source_hash", lambda *_: "fixture")
    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--mode", "live", "--env-file", str(config),
        "--direct", "--case", "frozen-lake", "--repeat", "1", "--browser", "fixture", "--output", str(output)])
    calls = []

    def worker(command, *, env, **options):
        assert env["RJ_TEST_URL"] == "https://local.invalid" and env["RJ_TEST_KEY"] == "fixture-only=abc"
        assert env["RJ_TEST_JUDGE_MODEL"] == env["RJ_TEST_MODEL"] == "creator"
        assert "UNRELATED_KEY" not in env and "fixture-only" not in str(command)
        assert read_json(Path(command[-1]) / "job.json")["direct"] is True
        calls.append("worker")
        return SimpleNamespace(returncode=1)

    metered_model = bench.MeteredModel

    def judge(settings, limit):
        assert settings["model"] == "creator" and settings["api_key"] == "fixture-only=abc"
        assert settings["use_environment_proxy"] is False and limit == 1
        calls.append("judge")
        return metered_model(settings, limit)

    monkeypatch.setattr(bench, "MeteredModel", judge)
    monkeypatch.setattr(bench.subprocess, "run", worker)
    monkeypatch.setattr(bench.platform, "platform", lambda: "fixture")
    assert bench.main() == 1
    assert calls == ["judge", "worker"] and os.environ["RJ_TEST_KEY"] == "parent"
    assert read_json(output / "report.json")["direct"] is True
    for path in output.rglob("*"):
        if path.is_file():
            text = path.read_text("utf-8")
            assert "fixture-only" not in text and "local.invalid" not in text and config.name not in text


@pytest.mark.parametrize("entry", ["", "RJ_TEST_KEY=", "RJ_TEST_KEY=first\nRJ_TEST_KEY=second"])
def test_live_incomplete_file_never_uses_parent_key(tmp_path, monkeypatch, entry):
    import sys
    from ruojing import web_quality_benchmark as bench

    output = tmp_path / "uncreated"
    config = tmp_path / "config"
    config.write_text(f"RJ_TEST_URL=https://local.invalid\nRJ_TEST_MODEL=creator\n{entry}", encoding="utf-8")
    monkeypatch.setenv("RJ_TEST_KEY", "parent")
    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--mode", "live", "--env-file", str(config),
                                      "--output", str(output)])
    with pytest.raises(SystemExit) as stopped:
        bench.main()
    assert stopped.value.code == 2 and not output.exists()


def test_live_model_error_is_redacted_before_saving(tmp_path, monkeypatch):
    from ruojing import web_quality_benchmark as bench

    def failed(*args):
        raise bench.LLMError("test failure: fixture-only-secret")

    monkeypatch.setattr(bench, "run_generator", failed)
    row = asyncio.run(bench.evaluate_arm(tmp_path, {}, {"id": "test"}, tmp_path, {}, None,
                                         {"api_key": "fixture-only-secret"}))
    assert row["errors"] == ["test failure: [REDACTED]"]
    assert "fixture-only-secret" not in (tmp_path / "result.json").read_text("utf-8")


def test_repair_needs_original_inputs_an_edit_and_current_independent_proof():
    from ruojing.web_quality_benchmark import repair_outcome, recheck_summary

    keys = {"mobile-A": "wait", "mobile-B": "now"}
    trial = dict(edited=True, recheck=dict(status="passed"))
    row = dict(generation=dict(decision_recheck=trial, final_revision="final"), replay_revision="final",
               gates=dict(choice=True), decision_keys=keys, passed=False, cost=None)
    assert repair_outcome(row) is None
    summary = recheck_summary([row])
    assert summary["repair_rate"] is None and summary["generation_tokens"] is None and summary["tokens_per_pass"] is None
    trial["first_failure"] = dict(keys=keys, relation_failed=False)
    assert repair_outcome(row) is None
    trial["first_failure"]["relation_failed"] = True
    for change in (dict(replay_revision="old"), dict(decision_keys={**keys, "mobile-B": "different"}),
                   dict(gates=dict(choice=False)), dict(decision_keys={})):
        assert not repair_outcome({**row, **change})["verified"]
    trial["edited"] = False
    assert not repair_outcome(row)["verified"]


@pytest.mark.parametrize("flag", ["--compare-playtest-polish", "--compare-decision-recheck", "--compare-stream-resume"])
@pytest.mark.parametrize("options", [["--mode", "live"], ["--mode", "score-blind"], ["--baseline-source", "old"]])
def test_feature_experiment_rejects_ambiguous_or_unbounded_comparison(tmp_path, monkeypatch, flag, options):
    import sys
    from ruojing import web_quality_benchmark as bench

    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--output", str(tmp_path / "uncreated"),
                                      flag, *options])
    with pytest.raises(SystemExit) as exit_status:
        bench.main()
    assert exit_status.value.code == 2 and not (tmp_path / "uncreated").exists()


@pytest.mark.parametrize("options", [["--mode", "live"], ["--mode", "prepare-blind", "--max-run-tokens", "500000"],
                                     ["--compare-stream-resume", "--max-run-tokens", "500000"],
                                     ["--baseline-source", "old", "--max-run-tokens", "500000"]])
def test_stream_resume_requires_a_bounded_same_source_job(tmp_path, monkeypatch, options):
    import sys
    from ruojing import web_quality_benchmark as bench

    monkeypatch.setattr(sys, "argv", ["benchmark_web_quality", "--output", str(tmp_path / "uncreated"),
                                      "--resume-incomplete-stream", *options])
    with pytest.raises(SystemExit) as failure:
        bench.main()
    assert failure.value.code == 2 and not (tmp_path / "uncreated").exists()


def test_first_delivery_requires_a_bound_verdict_and_counts_failures_in_the_plan():
    from ruojing.web_quality_benchmark import delivery_observation, first_delivery_summary

    baseline = dict(id="base", revision=1, evidence_id="original")
    result = dict(status="passed", run_id="run", revision="final", baseline_revision=1,
                  evidence_id="new", report_url="replay.json")
    run = dict(id="run", status="completed", project_baselines=[baseline], baseline_results={"base": result},
               tasks=[dict(diagnostics=dict(baseline_repair=dict(revision="old")))])
    verdict = dict(run_id="run", current_revision="final", checked_revision="final", accepted=True)
    observed = delivery_observation(run, "final", verdict)
    assert observed["accepted"] and observed["repaired"] and observed["passed"] == 1
    for change in (dict(accepted=False), dict(run_id="another"), dict(checked_revision="old"), dict(current_revision="other")):
        assert not delivery_observation(run, "final", {**verdict, **change})["accepted"]
    assert not delivery_observation({**run, "status": "incomplete"}, "final", verdict)["accepted"]
    for change in (dict(revision="old"), dict(run_id="another"), dict(baseline_revision=2), dict(evidence_id="original")):
        stale = delivery_observation({**run, "baseline_results": {"base": {**result, **change}}}, "final", verdict)
        assert not stale["accepted"] and not stale["repaired"] and stale["unverified"] == 1
    result["status"] = "failed"
    failed = delivery_observation(run, "final", verdict)
    assert not failed["accepted"] and not failed["repaired"] and failed["failed"] == 1
    run["tasks"][0]["superseded"] = True
    assert not delivery_observation(run, "final", verdict)["repair_revision"]
    accepted = dict(delivery=observed, gates=dict(completed=True, delivery_evidence=True))
    rows = [accepted, {**accepted, "delivery": failed}, {**accepted, "gates": dict(completed=True, delivery_evidence=False)},
            dict(gates=dict(completed=False))]
    summary = first_delivery_summary(rows, planned=4)
    assert summary == dict(planned=4, accepted=1, rate=.25, offered=3, repaired=2, recovery_rate=2 / 3, accepted_after_repair=1)
    assert first_delivery_summary(rows[-1:], planned=1)["recovery_rate"] is None


def test_review_prefers_ending_and_never_substitutes_burst_or_restart():
    from ruojing.web_quality_benchmark import review_frames

    frames = [dict(label=label, step_index=index - 1) for index, label in enumerate(
        ["initial", "wait-turn", "choice-result", "climax", "ending", "after", "restart"])]
    burst = dict(label="choice-result", step_index=1, sequence=["1", "2", "3", "4"])
    checks = [dict(step=3, area="ending", passed=True), dict(step=5, area="restart", passed=True)]
    report = dict(screenshots=[*frames, burst], checks=checks)
    assert review_frames(report) == [*frames[:3], frames[4]]
    report["screenshots"] = [*frames[:4], frames[-1], burst]
    assert review_frames(report) == [*frames[:3], frames[3]]
    report["screenshots"] = [*frames[:2], burst]
    assert review_frames(report) == []


def test_ending_frame_precedes_incidental_checks_within_capture_budget():
    from ruojing.playtesting import PlayStep, planned_captures

    areas = ["start", "controls", "progress", "progress", "progress", "progress", "progress", "ending", "restart"]
    steps = [PlayStep(action="inspect", label=str(index), capture=index in (2, 5, 6),
                      expect=dict(area=area, path="turn", value=index)) for index, area in enumerate(areas)]
    assert planned_captures(steps, reserved=(0, 1, 2)) == {0, 1, 2, 5, 6, 7, 8}
    steps[3].capture = True
    assert planned_captures(steps, reserved=(0, 1, 2)) == {0, 1, 2, 3, 5, 6, 8}


def test_quality_routes_require_real_choice_markers(tmp_path):
    routes = {device: {branch: [dict(action="inspect", label="choice-result", capture=True,
        expect=dict(area="progress", path="wrong", operator="changed"))] for branch in ("A", "B")}
        for device in ("desktop", "mobile")}
    save(tmp_path / "quality-routes.json", routes)
    with pytest.raises(ValueError, match="cargoShield"):
        route_specs(tmp_path, {"metric": "cargoShield"}, seed=55)


def test_quality_routes_accept_audio_options_without_moving_choice_markers(tmp_path):
    routes = {}
    for device in ("desktop", "mobile"):
        action = "click" if device == "desktop" else "touch"
        def steps(selector):
            return [dict(action=action, selector=selector, label="choice-result", purpose="core", capture=True,
                         expect=dict(area="progress", path="shield", operator="changed"))]
        routes[device] = {"A": dict(steps=steps("#build"), audio_check={}), "B": steps("#upgrade")}
    save(tmp_path / "quality-routes.json", routes)
    loaded = route_specs(tmp_path, {"metric": "shield"}, seed=55)
    assert loaded["desktop-A"].audio_route()[0] == 0 and loaded["mobile-A"].steps[0].label == "choice-result"
    assert loaded["desktop-B"].audio_check is None


@pytest.mark.parametrize(("change", "message"), [
    ("early", "slide input"), ("passive", "真实按键"), ("different", "inputs must match"),
    ("duplicate", "wait-turn"), ("blocked", "真实按键"), ("crowded", "预留关键帧"),
])
def test_frozen_lake_rejects_invalid_choice_inputs(tmp_path, change, message):
    from ruojing.quality_routes import requested_routes

    case = next(case for case in read_json(SUITE)["cases"] if case["id"] == "frozen-lake")
    start = dict(action="click", selector="#start", label="开始")
    wait = dict(action="click", selector="#wait", label="wait-turn")
    slide = dict(action="click", selector="#right", capture=True, label="choice-result",
                 expect=dict(area="progress", path="tileId", operator="changed"))
    pair = dict(A=[start, wait, slide], B=[start, slide.copy()])
    if change == "early":
        pair["A"] = [start, dict(slide, action="wait"), dict(slide, label="右滑")]
    elif change == "passive":
        wait.update(action="wait")
    elif change == "different":
        slide.update(selector="#left")
    elif change == "duplicate":
        pair["A"].insert(1, wait)
    elif change == "blocked":
        wait.update(allow_blocked=True, expect=dict(area="controls", path="tileId", operator="unchanged"))
    elif change == "crowded":
        pair["A"].extend(dict(label="关键帧", action="inspect", capture=True) for _ in range(6))
    save(tmp_path / "quality-routes.json", {"desktop": pair})
    legacy = requested_routes('桌面手机 A/B 路线，A 多等一次（wait-turn），expect.path="tileId"')
    for requirement in (case, requested_routes(case_prompt(case)), legacy):
        with pytest.raises(ValueError, match=message):
            route_specs(tmp_path, requirement, seed=123, devices=("desktop",))


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_wait_route_reports_mismatched_hold_time_without_changing_the_route(tmp_path, device):
    case = next(case for case in read_json(SUITE)["cases"] if case["id"] == "frozen-lake")
    action = "click" if device == "desktop" else "touch"
    start = dict(action=action, selector="#start", label="开始")
    wait = dict(action=action, selector="#wait", label="wait-turn")
    slide = dict(action=action, selector="#right", label="choice-result", duration_ms=350, capture=True,
                 expect=dict(area="controls", path="tileId", operator="changed"))
    immediate = [start.copy(), dict(slide, duration_ms=250)]
    pair = dict(A=dict(steps=[start, wait, slide]), B=immediate)
    file = tmp_path / "quality-routes.json"
    save(file, {device: pair})
    with pytest.raises(ValueError, match=rf"{device} choice-result.*duration_ms.*A=350.*B=250"):
        route_specs(tmp_path, case, 123, devices=(device,))
    assert read_json(file) == {device: pair}
    immediate[1]["duration_ms"] = 350
    immediate[0]["duration_ms"] = 80
    save(file, {device: pair})
    with pytest.raises(ValueError, match=r"开局第 1 个输入.*duration_ms.*A=150.*B=80"):
        route_specs(tmp_path, case, 123, devices=(device,))
    immediate[0]["duration_ms"] = 150
    save(file, {device: pair})
    assert len(route_specs(tmp_path, case, 123, devices=(device,))) == 2


def test_rooftop_choices_require_the_expected_route_at_delivery():
    case = next(case for case in read_json(SUITE)["cases"] if case["id"] == "rooftop-platformer")
    marker = dict(label="choice-result", area="progress", passed=True, step=0, actual=5)
    ending = dict(label="deliver-letter", area="ending", passed=True, step=1)
    state = dict(route="safe", delivered=True, deliveryTime=18)
    record = dict(checks=[marker, ending], steps=[{}, {"observation": {"state": state}}])

    assert "delivered=true" in case_prompt(case)
    assert observed_choice(record, case, "B") == (18, "")
    seconds, error = observed_choice(record, case, "A")
    assert seconds == 18 and "express" in error
    state.update(route="express", deliveryTime=15)
    assert observed_choice(record, case, "A") == (15, "")
    assert compare_choices([15, 18], case["relation"])
    state["delivered"] = False
    assert observed_choice(record, case, "A")[0] is None
    ending["passed"] = False
    assert observed_choice(record, case, "A")[0] is None


def test_design_counts_alternate_branch_assertions(tmp_path):
    from ruojing.web_quality_benchmark import measure_production

    game = Path(__file__).resolve().parents[1] / "ruojing/game_starters/tpl_00000000100e/game"
    revision = source_revision(game)
    design = read_json(game / "game-design.json")
    first, second, third = [dict(check_id=item["check_id"], passed=True) for item in design["failure_conditions"]]
    playable = dict(revision=revision, entry="index.html", ok=True, checks=[first, second],
                    screenshots=[dict(file="climax.png", step_index=0, label=design["climax_label"], blank_canvas=False)],
                    steps=[dict(index=0, action=dict(action="inspect", purpose="climax"), check=first)])
    evidence = {"desktop-A": "desktop-A.json", "mobile-B": "mobile-B.json"}
    save(tmp_path / evidence["desktop-A"], dict(playable, device="desktop"))
    # B proves the third design condition, but its input timings cannot replace the measured mobile A run.
    alternate = dict(playable, device="mobile", checks=[third], screenshots=[], steps=[dict(index=0,
        action=dict(action="touch"), runtime=dict(response_ms=12),
        check=dict(third, previous=0, actual=1, area="controls"))])
    policy = dict(mode="agent", capabilities={}, silent=True)
    for overrides, expected in (({}, "passed"), ({"revision": "old"}, "failed"),
                                ({"ok": False}, "failed"), ({"checks": [dict(third, passed=False)]}, "failed")):
        save(tmp_path / evidence["mobile-B"], {**alternate, **overrides})
        rows = {r["id"]: r for r in measure_production(game, tmp_path, evidence, policy)}
        assert rows["production_design"]["status"] == expected
        assert (evidence["mobile-B"] in rows["production_design"]["evidence"]) == (
            overrides.get("revision", revision) == revision and overrides.get("ok", True))
        assert rows["production_input"]["status"] == "unverified"
        assert evidence["mobile-B"] not in rows["production_input"]["evidence"]


def test_design_reports_expected_and_observed_climax_labels(tmp_path):
    from ruojing.web_quality_benchmark import measure_production

    game = Path(__file__).resolve().parents[1] / "ruojing/game_starters/tpl_00000000100e/game"
    design = read_json(game / "game-design.json")
    checks = [dict(check_id=item["check_id"], passed=True) for item in design["failure_conditions"]]
    report = dict(revision=source_revision(game), entry="index.html", device="desktop", ok=True, checks=checks,
                  screenshots=[dict(file="climax.png", step_index=0, label="收齐冲旗", blank_canvas=False)],
                  steps=[dict(index=0, action=dict(action="inspect", purpose="climax"), check=checks[1])])
    save(tmp_path / "desktop-A.json", report)
    rows = measure_production(game, tmp_path, {"desktop-A": "desktop-A.json"},
                              dict(mode="agent", capabilities={}, silent=True))
    result = next(row for row in rows if row["id"] == "production_design")
    assert result["status"] == "failed"
    assert design["climax_label"] in result["detail"] and "实测 climax 标签：收齐冲旗" in result["detail"]


def test_judge_requires_evidence_and_keeps_unverified_items():
    rubric = read_json(SUITE)["rubric"]
    scores = {k: dict(score=2, frame="screen", reason="visible") for k in rubric}
    assert rubric_pass(verified_scores(scores, rubric, {"screen"}))
    with pytest.raises(ValueError, match="帧标签"):
        verified_scores(scores, rubric, {"another"})
    scores["assets"]["score"] = None
    assert rubric_pass(verified_scores(scores, rubric, {"screen"})) is None
    scores["assets"]["score"] = 0
    assert rubric_pass(verified_scores(scores, rubric, {"screen"})) is False
    scores["assets"]["score"] = True
    with pytest.raises(ValueError):
        verified_scores(scores, rubric, {"screen"})


def test_judge_verifies_each_frame_in_a_comparison():
    rubric = read_json(SUITE)["rubric"]
    scores = {name: dict(score=2, frame="before", reason="visible") for name in rubric}
    frames = {"before", "after"}
    scores["feedback"]["frame"] = ["before", "after"]
    assert verified_scores(scores, rubric, frames)["feedback"]["frame"] == ["before", "after"]
    for invalid in ([], ["before", "unknown"], [["before"]], [None], {"label": "before"}):
        scores["feedback"]["frame"] = invalid
        with pytest.raises(ValueError, match="feedback.*帧标签"):
            verified_scores(scores, rubric, frames)


def test_calibration_checks_number_of_distinct_samples_and_human_adjudication(tmp_path):
    rubric = read_json(SUITE)["rubric"]
    labels = []
    for i in range(20):
        folder = tmp_path / str(i)
        folder.mkdir()
        content = str(i).encode()
        (folder / "review.jpg").write_bytes(content)
        score = 2 if i < 10 else 0
        save(folder / "result.json", dict(review_sha256=hashlib.sha256(content).hexdigest(),
             review_frames=["frame"], scores={k: dict(score=score, frame="frame", reason="fixture") for k in rubric}))
        vote = i < 14
        labels.append(dict(result=f"{i}/result.json", reviewers={"a": vote, "b": vote}))
    path = tmp_path / "labels.json"
    save(path, labels[:19])
    assert not calibration(path, rubric)["accepted"]
    save(path, labels)
    result = calibration(path, rubric)
    assert result["accepted"] and result["agreement"] == .8 and result["false_block"] == 4
    labels[0]["reviewers"]["b"] = False
    save(path, labels)
    with pytest.raises(ValueError, match="裁决"):
        calibration(path, rubric)
    labels[0]["adjudicated"] = True
    save(path, [*labels, labels[0]])
    with pytest.raises(ValueError, match="重复"):
        calibration(path, rubric)


def test_failed_template_install_reports_the_error_and_zero_model_requests(tmp_path, monkeypatch):
    from ruojing import web_quality_benchmark as bench

    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("<html><title>Ice</title></html>", encoding="utf-8")
    spec = read_json(SUITE)
    case = next(c for c in spec["cases"] if c["id"] == "frozen-lake")
    error = "模板文件校验失败：game.js"
    generated = dict(status="failed", error=error, requests=0, game="game")
    monkeypatch.setattr(bench, "run_generator", lambda *_: generated)
    monkeypatch.setattr(bench, "inspect_delivery", lambda *_: (False, None))
    row = asyncio.run(bench.evaluate_arm(tmp_path, dict(browser="", seed=123), case, tmp_path, spec["rubric"], None))
    assert row["errors"][0] == error and row["gates"]["completed"] is False

    row.update(repeat=1, arm="candidate", folder="failed", judge_requests=0, score_total=None, cost=None)
    missing_worker = {**row, "folder": "missing-worker", "generation": {}}
    bench.write_report(tmp_path, dict(mode="live", records=[row, missing_worker], planned=2, rubric=spec["rubric"],
                                     routing=bench.routing_report(spec)))
    report = (tmp_path / "report.md").read_text("utf-8")
    table = [line.strip("| ").split(" | ") for line in report.splitlines() if line.startswith("|")]
    for column, expected in (("制作请求", ["0", "未知"]), ("裁判请求", ["0", "0"])):
        assert [values[table[0].index(column)] for values in table[2:]] == expected
    assert "计划 2 次，已记录 2 次" in report and "真实生成 2 次" not in report


@pytest.mark.parametrize(("timeout", "task_seconds"), [(3600, 3600), (1, 60)])
def test_worker_applies_timeout_to_isolated_agent(tmp_path, monkeypatch, timeout, task_seconds):
    from ruojing.runtime.team import Team
    from scripts.benchmark_web_quality import generate

    async def finish_project(self, run):
        if timeout == 1:
            await asyncio.sleep(2)  # A one-second outer deadline must cancel this run.
        self._set_status(run, "completed")

    monkeypatch.setattr(Team, "_execute_project", finish_project)
    save(tmp_path / "job.json", dict(case="timeout-control", prompt="测试任务时限", dimension="2d", fixture=True,
                                    browser="", max_requests=1, max_run_tokens=1700000, timeout=timeout))
    asyncio.run(generate(tmp_path))
    result = read_json(tmp_path / "generation.json")
    run = read_json(tmp_path / result["run_file"])
    assert run["runtime_settings"]["max_task_seconds"] == task_seconds
    assert run["runtime_settings"]["max_run_tokens"] == 1700000
    assert run["runtime_settings"]["budget_cost_weighted"] is False
    assert result["task_limits"] == dict(max_task_seconds=task_seconds, max_run_tokens=1700000,
                                         budget_cost_weighted=False)
    assert result["status"] == ("cancelled" if timeout == 1 else "completed")
    assert result.get("timed_out", False) == (timeout == 1)
    assert result["requests"] == 0


@pytest.mark.parametrize("stop", ["token_budget", "pending", "tool", "cancel"])
def test_worker_does_not_resume_blocked_or_cancelled_streams(monkeypatch, stop):
    from types import SimpleNamespace
    from scripts import benchmark_web_quality as worker

    async def execute():
        paused = asyncio.get_running_loop().create_future()
        paused.set_result(None)
        failure = dict(error_code="incomplete_stream", request_id="failed", source="tool" if stop == "tool" else "agent")
        run = dict(id="run", status="interrupted", pause_reason="model_connection", tasks=[dict(id="task", steps=1)],
                   pending_calls=[dict(resumable=True)] if stop == "pending" else [], session_model_calls={"task:task": [failure]},
                   token_budget=dict(limit=500, used=500 if stop == "token_budget" else 300,
                                     remaining=0 if stop == "token_budget" else 200))
        meter = SimpleNamespace(calls=1, limit=2, call_records=[dict(error_code="incomplete_stream", request_number=1)])
        job = dict(timeout=60, max_run_tokens=500)
        result = dict(stream_recovery=dict(enabled=True, resumed=False, continued=False))
        cancelled = []

        async def cancel(rid):
            cancelled.append(rid)

        team = SimpleNamespace(active={"run": paused}, cancel=cancel)
        monkeypatch.setattr(worker, "STREAM_RESUME_DELAY", 30)
        waiting = asyncio.create_task(worker.wait_for_generation(team, run, meter, job, result))
        if stop == "cancel":
            await asyncio.sleep(0)
            waiting.cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting
            assert cancelled == ["run"]
        else:
            assert await waiting is run and not cancelled
            assert result["stream_recovery"]["stop_reason"] == ("token_budget" if stop == "token_budget" else "unsafe_checkpoint")
        assert not result["stream_recovery"]["resumed"]

    asyncio.run(execute())


@pytest.mark.parametrize("fault,free_creation", [
    *(pytest.param(fault, True, id=fault) for fault in
      ("recover", "twice", "disabled", "request_limit", "deadline", "malformed")),
    pytest.param("recover", False, id="recover-guided"),
    pytest.param("twice", False, id="twice-guided"),
])
def test_worker_resumes_only_one_truncated_main_response(tmp_path, monkeypatch, fault, free_creation):
    import httpx
    from ruojing.llm import OpenAICompatible
    from scripts import benchmark_web_quality as worker

    monkeypatch.setenv("RJ_TEST_URL", "http://localhost/v1")
    monkeypatch.setenv("RJ_TEST_KEY", "private-fixture-key")
    monkeypatch.setenv("RJ_TEST_MODEL", "scripted")
    monkeypatch.setattr(worker, "STREAM_RESUME_DELAY", 90 if fault == "deadline" else 0)
    enabled = fault != "disabled"
    limit = 3 if fault == "request_limit" else 12
    save(tmp_path / "job.json", dict(case="stream-control", prompt="把屋顶送信的创意做成一款完整的平台跳跃游戏",
        dimension="2d", browser="", max_requests=limit, max_run_tokens=1700000, timeout=60, free_creation=free_creation,
        resume_incomplete_stream=enabled, compare_stream_resume=fault in {"disabled", "recover", "twice"}))
    requests = []

    def tool(index, identity, name, arguments):
        return dict(index=index, id=identity, type="function", function=dict(name=name, arguments=arguments))

    def respond(request):
        requests.append(json.loads(request.content))
        number = len(requests)
        if number == 1:
            delta = dict(tool_calls=[tool(0, "read", "read_file", '{"path":"index.html"}')])
        elif number == 2:
            delta = dict(tool_calls=[tool(0, "once", "write_file", '{"path":"index.html","content":"<html>once</html>"}')])
        elif number == 3 or number == 4 and fault == "twice":
            if fault == "malformed":
                return httpx.Response(200, text="data: invalid\n\n")
            delta = dict(content="discard-this-fragment", tool_calls=[
                tool(0, "discard", "write_file", '{"path":"discard.js","content":"not committed"}'),
                tool(1, "partial", "write_file", '{"path":"partial.js",')])
            return httpx.Response(200, text="data: " + json.dumps(dict(choices=[dict(delta=delta)])) + "\n\n")
        else:
            delta = dict(content="Done.")
        response = dict(choices=[dict(delta=delta, finish_reason="tool_calls" if "tool_calls" in delta else "stop")],
                        usage=dict(prompt_tokens=100, completion_tokens=10))
        return httpx.Response(200, text="data: " + json.dumps(response) + "\n\n")

    async def execute():
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(OpenAICompatible, "_client", lambda self: client)
            await worker.generate(tmp_path)

    asyncio.run(execute())
    result = read_json(tmp_path / "generation.json")
    recovery = result["stream_recovery"]
    assert result["free_creation"]["enabled"] is free_creation
    run = read_json(tmp_path / result["run_file"])
    game = tmp_path / result["game"]
    assert (game / "index.html").read_text("utf-8") == "<html>once</html>"
    assert not any((game / path).exists() for path in ("discard.js", "partial.js"))
    events = [json.loads(line) for line in (tmp_path / result["run_file"]).with_suffix(".events.jsonl").read_text("utf-8").splitlines()]
    assert sum(event["type"] == "tool.started" and event["data"]["tool"] == "write_file" for event in events) == 1
    assert not result["usage_complete"] and result["requests"] == len(requests) <= limit
    assert recovery["enabled"] is enabled
    assert recovery["resumed"] is (fault in {"recover", "twice"})
    assert recovery["continued"] is (fault == "recover")
    assert run.get("resume_count", 0) == int(recovery["resumed"])
    assert result["token_budget"]["unknown_requests"] == (2 if fault == "twice" else 1)
    assert result["token_budget"]["used"] == result["token_budget"]["estimated_tokens"] + sum(result["usage"].values())
    if fault in {"disabled", "recover", "twice"}:
        assert recovery["main_interruptions"] == (2 if fault == "twice" else 1)
        assert result["vision_model"] == "scripted"
    audit = read_json(tmp_path / "requests.json")
    assert len(audit) == len(requests) and all(row["network_attempts"] == 1 for row in audit)
    assert audit[2]["prompt_tokens"] is audit[2]["completion_tokens"] is None
    assert "private-fixture-key" not in json.dumps(audit) and "discard-this-fragment" not in json.dumps(audit)
    if recovery["resumed"]:
        assert [event["data"]["step"] for event in events if event["type"] == "agent.resumed"] == [recovery["step"]] == [3]
        assert recovery["failed_request"] == 3 and result["token_budget"]["used"] > recovery["used_before_resume"]
        assert "discard-this-fragment" not in json.dumps(requests[3])
        # Runtime reads already present on the first turn must survive exactly once, just like the
        # two committed model calls. Neither a duplicated preload nor a partial call may slip in.
        def tool_ids(request):
            return [item["tool_call_id"] for item in request["messages"] if item["role"] == "tool"]

        opening = tool_ids(requests[0])
        # Both modes preload only the editable scaffold. Vendor APIs are looked up on demand.
        assert opening == ["rj_starter_project", "rj_starter_0", "rj_starter_1", "rj_starter_2"]
        reads = [call["function"] for message in requests[0]["messages"]
                 for call in message.get("tool_calls", []) if call["function"]["name"] == "read_file"]
        assert [json.loads(read["arguments"])["path"] for read in reads] == ["index.html", "style.css", "src/main.js"]
        assert tool_ids(requests[2]) == tool_ids(requests[3]) == [*opening, "read", "once"]
    if fault == "recover":
        assert result["status"] == "incomplete" and result["pause_reason"] is None
    elif fault == "malformed":
        assert len(requests) == 3 and audit[-1]["error_code"] == "invalid_stream"
    else:
        assert result["status"] == "interrupted" and result["pause_reason"] == "model_connection"
        assert len(requests) == (4 if fault == "twice" else 3)
        if fault in {"deadline", "request_limit"}:
            assert recovery["stop_reason"] == fault


def test_live_arm_replays_the_saved_game_and_attaches_judge_to_its_frames(tmp_path, monkeypatch):
    from ruojing import web_quality_benchmark as bench
    from ruojing.runtime.team import Team
    from ruojing.services import Services

    calls = [call("engine_validate"), call("engine_run")]
    for device in bench.DEVICES:
        calls.append(call("play_game", **bench.scenarios(device, ["core"])[0].model_dump()))

    def script(messages, _tools):
        count = len(tool_results(messages))
        return reply("", calls[count]) if count < len(calls) else reply("完成")

    folder = tmp_path / "arm"
    svc = Services.create(folder / "home", model=FakeModel(script))
    case = dict(id="grid-control", dimension="2d", prompt="制作一个完整小游戏", choice="比较两条路线的横坐标",
                metric="x", relation="greater")
    project = svc.storage.create_project(case["id"], "web", "2d")
    pid = project["id"]
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    svc.ensure_scaffold(pid)
    game = svc.storage.game_dir(pid)
    bench.seed_game(game, "base")
    bench.fixture_routes(game)
    rubric = read_json(SUITE)["rubric"]

    class ScriptedJudge:
        requests = 0

        async def chat(self, messages):
            self.requests += 1
            assert messages[0]["content"][1]["image_url"]["url"].startswith("data:image/jpeg;base64,")
            content = messages[0]["content"]
            assert len(content) == 8
            for heading, photo in zip(content[2::2], content[3::2], strict=True):
                label = heading["text"].split("：")[-1]
                assert label.startswith("mobile-") and label in content[0]["text"]
                assert base64.b64decode(photo["image_url"]["url"].split(",")[1]) == (folder / label).read_bytes()
            return reply(json.dumps({k: dict(score=2, frame="desktop-A/frame-00.png", reason="fixture")
                                     for k in rubric}))

    async def check():
        team = Team(svc)
        run = team.start(pid, case_prompt(case), mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        generated = dict(status=run["status"], run_id=run["id"], final_revision=svc.storage.game_revision(pid),
                         game=game.relative_to(folder).as_posix(), run_file=f"home/projects/{pid}/runs/{run['id']}.json")
        monkeypatch.setattr(bench, "run_generator", lambda *_: generated)
        judge = ScriptedJudge()
        row = await bench.evaluate_arm(folder, dict(browser=browser, seed=42), case, tmp_path, rubric, judge)
        assert all(row["gates"][gate] is True for gate in ("validate", "desktop", "mobile", "choice", "visual")), row
        # The playable grid has no production design, tuning, or measured gameplay route.
        assert not row["passed"]
        assert row["gates"]["production_design"] is False
        assert row["gates"]["production_input"] is None
        assert row["choices"] == {"desktop": [1, 0], "mobile": [1, 0]}
        assert row["review_sha256"] == hashlib.sha256((folder / "review.jpg").read_bytes()).hexdigest()
        assert judge.requests == 1 and row["visual_input_version"] == 2
        assert [item["frame"] for item in row["review_originals"]] == [row["review_frames"][index] for index in (9, 10, 14)]
        labels = folder / "votes.json"
        save(labels, [dict(result="result.json", reviewers={"one": True, "two": True})])
        assert calibration(labels, rubric)["correct"] == 1
        row["review_originals"][0]["sha256"] = "wrong"
        save(folder / "result.json", row)
        with pytest.raises(ValueError, match="手机原图"):
            calibration(labels, rubric)
    try:
        asyncio.run(check())
    finally:
        svc.preview.close()


def test_template_routing_on_generation_suite_and_theme_contrasts():
    from ruojing.web_quality_benchmark import routing_report

    report = routing_report(read_json(SUITE))
    assert (report["correct"], report["total"]) == (23, 23), report["cases"]
    assert report["matches"] == report["matching_cases"] == 12
    assert report["false_matches"] == 0


def test_blind_review_uses_public_slots_and_keeps_ties_and_missing_votes_in_denominator(tmp_path):
    from ruojing.playtest_assets import source_revision
    from ruojing.quality_blind_review import prepare_blind, score_blind

    report, package = tmp_path / "live", tmp_path / "blind"
    arms = ("baseline", "candidate")
    cases, records = [], []
    for index in range(20):
        case = f"game-{index}"
        cases.append(dict(case=case, repeat=1, comparable=True))
        for arm in arms:
            folder = f"{case}-{arm}"
            game = report / folder / "game"
            game.mkdir(parents=True)
            (game / "index.html").write_text(f"<title>Game {index}</title>", encoding="utf-8")
            records.append(dict(case=case, repeat=1, arm=arm, folder=folder, cost=0,
                                generation=dict(game="game", final_revision=source_revision(game))))
    source = report / "report.json"
    save(source, dict(mode="live", completed=True, planned=40, records=records, pairs=cases))
    assert prepare_blind(source, package, 220) == 20
    public = read_json(package / "review/pairs.json")
    key = package / "blind-key.json"
    private = read_json(key)
    assert {pair["candidate_slot"] for pair in private} == {"A", "B"}
    for row in public:
        assert set(row) == {"id", "case", "games"}
        assert all((package / "review" / entry).is_file() for entry in row["games"].values())

    path = package / "votes.json"
    votes = {pair["id"]: dict(first="tie", second=pair["candidate_slot"], third=pair["candidate_slot"])
             for pair in private[:14]}
    votes.update({pair["id"]: dict(first="A", second="B", third="tie") for pair in private[14:-1]})
    save(path, votes)
    grade = score_blind(key, path)
    assert (grade["win_rate"], grade["tie"], grade["unreviewed"], grade["accepted"]) == (.7, 5, 1, False)
    votes[private[-1]["id"]] = dict(first="tie", second="A", third="B")
    save(path, votes)
    assert score_blind(key, path)["accepted"]
