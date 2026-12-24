"""A successful play without the required counterexample must not certify the rule."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ruojing.acceptance import contract_hash
from ruojing.playtest_evidence import effective_attempts, playtest_status
from ruojing.runtime import agent_delivery, requirement_rules, rule_evidence, verification_finish, verification_next
from ruojing.runtime.free_delivery import _replay
from test_requirement_rules import BASE, RHYTHM


def report(route, run):
    scenario = route.model_dump()
    steps, checks, timing = [], [], []
    for i, action in enumerate(scenario["steps"]):
        state = {}
        if expect := action.get("expect"):
            actual = expect["value"]
            state[expect["path"]] = actual
            checks.append(dict(expect, step=i, passed=True, actual=actual, previous=0, label=action["label"]))
        steps.append(dict(index=i, action=action, observation=dict(state=state)))
        if (target := action.get("at_ms")) is not None:
            timing.append(dict(step=i, target_ms=target, actual_ms=target, late_ms=0))
    return dict(id=route.name, name=route.name, entry="index.html", revision="current", run_id=run["id"],
                report_url=route.name + ".json", contract_hash=contract_hash(run["acceptance"]), device=route.device,
                ok=True, evaluated=True, checks=checks, scenario=scenario, steps=steps, browser_runs=2,
                screenshots=[dict(file="s.png", step_index=1)],
                errors=[], input_actions=[s.action for s in route.steps if s.action in {"key", "touch"}],
                capture_environment=dict(seed=route.seed, touch_emulation_enabled=route.device == "mobile"),
                input_timing=timing, capture_trial=dict(aligned=True, input_timing=deepcopy(timing)))


@pytest.fixture
def trial(tmp_path, monkeypatch):
    project = dict(engine="web", source="created")
    run = dict(id="this", project_id="game", mode="agent", prompt=BASE + RHYTHM, creation_stage="deliver",
               remix_route=dict(kind="original"), game_production=dict(autonomous=True, gates=[]))
    run["acceptance"] = agent_delivery.game_contract(project, run)
    requirement_rules.freeze(run)
    devices = run["acceptance"]["web_coverage"]["devices"]
    groups = rule_evidence.required_routes(requirement_rules.active(run), devices)
    records = [report(route, run) for group in groups.values() for route in group]
    task = dict(id="maker", playtests=records,
                engine_checks={k: dict(ok=True, revision="current") for k in ("validate", "run")})
    store = SimpleNamespace(game_dir=lambda pid: tmp_path, game_revision=lambda pid: "current")
    # The real browser suite checks persisted bytes. Here vary one field of an otherwise valid report.
    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", lambda storage, pid, row: row)
    return store, run, task


def verdict(trial):
    store, run, task = trial
    return agent_delivery.verify_agent_delivery(store, run, [task])


@pytest.mark.parametrize("fault", ["late_input", "late_capture", "missing_capture", "misaligned", "target",
                                   "missing_probe", "old", "retired", "other_run", "other_contract", "seed",
                                   "changed_expect", "no_input", "missing_check", "no_image", "wrong_result",
                                   "device", "wrong_operator", "blocked_capture", "capture_error"])
def test_main_routes_cannot_cover_missing_or_unreliable_mobile_counterexample(trial, fault):
    store, run, task = trial
    assert verdict(trial)[0] == "completed"
    records = task["playtests"]
    probe = records[-1]
    assert probe["device"] == "mobile"
    if fault in {"late_input", "late_capture"}:
        page = probe if fault == "late_input" else probe["capture_trial"]
        last = page["input_timing"][-1]
        last.update(actual_ms=last["target_ms"] + 150, late_ms=150)
    elif fault == "missing_capture":
        probe.pop("capture_trial")
    elif fault == "misaligned":
        probe["capture_trial"]["aligned"] = False
    elif fault == "target":
        probe["input_timing"][-1]["target_ms"] += 1
    elif fault == "missing_probe":
        records.pop()
    elif fault == "old":
        probe["revision"] = "old"
    elif fault == "retired":
        run["retired_playtests"] = [probe["id"]]
    elif fault == "other_run":
        probe["run_id"] = "other"
    elif fault == "other_contract":
        probe["contract_hash"] = "old"
    elif fault == "seed":
        probe["scenario"]["seed"] += 1
    elif fault == "changed_expect":
        probe["scenario"]["steps"][-1]["expect"]["value"] = 2
    elif fault == "no_input":
        probe["input_actions"].pop()
    elif fault == "missing_check":
        probe["checks"].pop()
    elif fault == "no_image":
        probe["screenshots"] = []
    elif fault == "device":
        probe["device"] = "desktop"
    elif fault == "wrong_operator":
        probe["checks"][-1]["operator"] = "not_equals"
    elif fault == "blocked_capture":
        probe["capture_trial"]["blocked"] = True
    elif fault == "capture_error":
        probe["capture_trial"]["errors"] = ["missing frame"]
    else:
        probe["checks"][-1]["actual"] = 2
    # A scheduling log alone is never authoritative.
    task["diagnostics"] = dict(paired_play=[dict(status="passed", evidence_id=probe["id"])])
    status, detail = verdict(trial)
    assert status == "incomplete" and "首窗提前与重复输入-mobile" in detail
    assert not task["qa"]["passed"] and not task["experience"]["passed"]
    result = {r["id"]: r for r in task["qa"]["acceptance_results"]}
    assert result["rule_window_mobile"]["status"] == "unverified"
    assert result["rule_window_desktop"]["status"] == "passed"
    assert any(f["level"] == "unverified" for f in task["qa"]["findings"])
    assert not verification_finish._ready(store, run, task, "current")


@pytest.mark.parametrize("missing", [True, False])
def test_late_success_is_retried_only_with_matching_on_time_evidence(trial, missing):
    store, run, task = trial
    records = task["playtests"]
    probe = records[-1]
    clean = deepcopy(probe)
    clean.update(id="retry", report_url="retry.json")
    if missing:
        del probe["capture_trial"]
    else:
        last = probe["input_timing"][-1]
        last.update(actual_ms=last["target_ms"] + 235, late_ms=235)
    assert probe["ok"] and playtest_status(probe) == "unverified"
    assert _replay(None, "current", "mobile", records) == probe["scenario"]
    assert len(effective_attempts([probe, deepcopy(probe)])) == 2
    assert len(effective_attempts([probe, dict(clean, revision="other")])) == 2
    assert len(effective_attempts([probe, dict(clean, scenario=dict(clean["scenario"], seed=55))])) == 2
    rules = rule_evidence.results(run, records, "current")
    action, pending, _ = verification_next._next((records, records, []), ["desktop", "mobile"], {"play_game"},
                                                run["game_production"], (), rules=rules)
    assert (action, pending) == ("play_game", ["mobile"])
    records.append(clean)
    assert verdict(trial)[0] == "completed"
    assert verification_finish._ready(store, run, task, "current")
    assert probe["id"] not in task["experience"]["evidence_ids"]
    assert task["qa"]["acceptance_results"][-1]["evidence"] == ["retry.json"]


def test_genuine_failure_cannot_be_hidden_by_later_success(trial):
    _, _, task = trial
    probe = task["playtests"][-1]
    task["playtests"].append(dict(deepcopy(probe), id="retry"))
    probe["ok"] = False
    probe["checks"][-1].update(passed=False, actual=2)
    assert verdict(trial)[0] == "incomplete"
    assert task["qa"]["acceptance_results"][-1]["status"] == "failed"


@pytest.mark.parametrize("fault", ["lost", "unlinked", "swapped", "changed", "stale", "removed", "rejected"])
def test_saved_rule_rows_require_the_same_set_of_verified_reports(trial, fault):
    _, run, task = trial
    assert verdict(trial)[0] == "completed" and task["qa"]["rule_evidence_version"] == 1
    saved = [r for r in task["qa"]["acceptance_results"] if r["id"].startswith("rule_")]
    reports = task["playtests"]
    rule_evidence.verify_saved(run, reports, "current", saved)
    if fault == "lost":
        reports.pop()
    elif fault == "unlinked":
        saved.pop()
        reports.pop()
    elif fault == "swapped":
        saved[-1]["evidence"] = saved[0]["evidence"]
    elif fault == "changed":
        run["acceptance"]["goal"] += "修改得分要求"
    elif fault == "stale":
        saved[-1]["revision"] = "previous"
    elif fault == "removed":
        saved.clear()
    else:
        saved[-1]["status"] = "unverified"
    with pytest.raises(ValueError, match="玩法规则"):
        rule_evidence.verify_saved(run, reports, "current", saved)
