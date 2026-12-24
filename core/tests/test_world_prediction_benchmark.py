"""The benchmark may explain a lookup but cannot influence a choice or a verdict."""
from types import SimpleNamespace

import pytest

from ruojing.world.prediction import _lookup_log, _one_step
from scripts.benchmark_world_prediction import MODES, TASKS, check_shadow, classify, first_drift, outcome, summarize, target
from test_play_lab import MODEL, key, trial


START = dict(phase="run", x=0, z=1.2, tx=0, inventory=[1])
WON = dict(START, phase="won", reached=True, position=16)


def lookups(*others, template="fog"):
    ref = trial(1, [key("ArrowLeft")], [START, dict(START, tx=-.6)])
    route = trial(2, [key("ArrowRight")], [START, WON]).scenario
    longer = route.model_copy(update={"steps": [*route.steps, key("Space")]})
    reports = [("diagnostic", t.report) for t in others]
    args = ([route, longer], [ref], reports, "win", None)
    plain = _one_step(*args)
    log = []
    token = _lookup_log.set(log)
    try:
        assert _one_step(*args) == plain
    finally:
        _lookup_log.reset(token)
    assert _lookup_log.get() is None
    assert len(log) == 2
    return plain, classify(TASKS[template], log)


def observation(number, state=START, end=WON):
    return trial(number, [key("ArrowRight")], [state, end])


def test_lookup_distinguishes_action_duration_and_eligible_support():
    a = observation(2)
    assert lookups()[1] == {"unseen_input": 1}
    assert lookups(a, a)[1] == {"one_report": 1}
    assert lookups(a, observation(3))[1] == {"multiple_reports": 1}
    assert lookups(a, observation(3, end=START))[1] == {"conflict": 1}
    a.report["scenario"]["seed"] = 9
    assert lookups(a)[1] == {"unseen_input": 1}
    delayed = key("ArrowRight").model_copy(update={"duration_ms": 91})
    assert lookups(trial(2, [delayed], [START, WON]))[1] == {"different_duration": 1}


def test_coordinate_diagnostics_never_add_support_or_transfer_between_games():
    a, b = observation(2, dict(START, z=1.5)), observation(3, dict(START, z=1.8))
    assert lookups(a, a)[1] == {"coordinates_one": 1}
    result, counts = lookups(a, b)
    assert counts == {"coordinates_multiple": 1}
    assert result[:3] == (None, 0, 0)
    assert lookups(a, b, template="ice")[1] == {"other_state": 1}
    assert lookups(a, observation(4))[1] == {"one_report": 1}


@pytest.mark.parametrize("extra", [
    {"inventory": [True]}, {"inventory": [1, 2]}, {"other": None}, {"tx": 1},
    {"phase": "ready"}, {"x": None}, {"x": False},
])
def test_coordinate_diagnostics_preserve_non_spatial_state_and_types(extra):
    state = dict(START, z=1.5, **extra)
    assert lookups(observation(2, state))[1] == {"other_state": 1}


def test_known_tail_and_wait_are_not_failed_input_lookups():
    ref = trial(1, [key("ArrowLeft"), key("ArrowUp")], [START, START, START])
    shorter = ref.scenario.model_copy(update={"steps": ref.scenario.steps[:1]})
    wait = key("Space").model_copy(update={"action": "wait"})
    waiting = ref.scenario.model_copy(update={"steps": [*shorter.steps, wait]})
    log = []
    token = _lookup_log.set(log)
    try:
        _one_step([shorter, waiting], [ref], [], "win", None)
    finally:
        _lookup_log.reset(token)
    assert classify(TASKS["ice"], log) == {"known_prefix": 1, "not_input": 1}


def test_success_requires_the_extra_goal_and_two_independent_consistent_reports():
    ref, first, repeat = trial(1, [key("ArrowLeft")], [START, START]), observation(2), observation(3)
    result = SimpleNamespace(status="confirmed", best_index=1)

    def check(*traces):
        return outcome(TASKS["ice"], ref, result, [ref, *traces])

    assert check(first, repeat)["success"]
    assert not check(first)["success"]
    assert not check(first, first)["success"]
    changed = observation(4, end=dict(WON, z=1.200001))
    assert check(first, changed)["drift"] == {"replay": 1}
    assert not check(first, changed)["success"]
    wrong = dict(WON, position=17)
    assert not check(observation(5, end=wrong), observation(6, end=wrong))["success"]
    result.status = "unstable"
    assert not check(first, repeat)["success"]
    result.best_index = None
    assert check(first)["replay"] is None


def test_unfinished_delivery_and_stale_victory_are_not_successes():
    assert not target(TASKS["courier"], dict(phase="playing", goal=3, delivered=1))
    assert not target(TASKS["coins"], dict(phase="playing", result="win", states={"score": 1}))
    assert target(TASKS["coins"], dict(phase="over", result="win", states={"score": 1}))
    assert not target(TASKS["coins"], dict(phase="over", result="win", states={"score": True}))
    assert not target(TASKS["coins"], dict(phase="over", result="win", states=None))


def test_shadow_check_uses_only_available_history_and_detects_an_unreported_change():
    ref = trial(1, [key("ArrowLeft")], [START, dict(START, phase="lost")])
    changed = observation(2)
    replay = observation(3)
    result = SimpleNamespace(goal="win", metric=None, decisions=[SimpleNamespace(page=2, applied=False)])
    row, = check_shadow(result, [ref, changed, replay], MODEL, [])
    assert row["off"] == row["played"] and "first_drift" not in row
    wrong = trial(4, [key("ArrowUp")], [START, WON])
    with pytest.raises(RuntimeError, match="shadow changed"):
        check_shadow(result, [ref, wrong], MODEL, [])
    assert first_drift(ref, wrong) is None
    assert first_drift(ref, observation(5, dict(START, x=1))) == 0
    same_action = trial(6, [key("ArrowLeft")], [START, dict(START, z=1.3)])
    assert first_drift(ref, same_action) == 1


def test_paired_summary_includes_failed_tasks_without_counting_rank_lookups_twice():
    def pair(budget, winner):
        rows = {}
        for mode in MODES:
            passed = mode == winner
            rows[mode] = dict(mode=mode, success=passed, status="confirmed" if passed else "unstable",
                              pages=3, ms=10, drift={}, inputs="a", states="b", history="c", problems=0,
                              replay=passed, decisions=[], lookups={} if mode == "off" else {"other_state": 4})
        return dict(case="ice", device="desktop", seed=0, budget=budget, runs=rows)

    good, bad = pair(3, "rank"), pair(5, "off")
    summary = summarize([good, bad])
    assert summary["modes"]["rank"]["tasks"] == 2
    assert summary["modes"]["rank"]["successes"] == 1
    assert summary["shadow_lookups"] == {"other_state": 8}
    assert summary["paired"]["rank_gains"] == summary["paired"]["rank_losses"] == 1
    with pytest.raises(ValueError, match="duplicate"):
        summarize([good, good])
    good["runs"]["rank"]["history"] = "different"
    with pytest.raises(ValueError, match="unpaired"):
        summarize([good])
    bad["runs"]["shadow"]["decisions"] = [dict(applied=True)]
    with pytest.raises(ValueError, match="invalid mode"):
        summarize([bad])
