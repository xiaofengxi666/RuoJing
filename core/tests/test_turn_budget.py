"""Conservative transfer to previously unrecognized discrete two-action economies."""
import pytest

from ruojing.play_lab_search import achieved, next_route, variants
from ruojing.turn_order import turn_budget
from test_play_lab import MODEL, key, summary, trial


def harvest(route="ABABA", amounts=(1, 4, 3, 1, 5), *, entry=False, phase="ended", known=False, cap=4):
    states, steps = [], []
    if entry:
        states.append(dict(phase="menu"))
        steps.append(key("Enter"))
    balance, total = 2, 0
    resource, offer = ("stamina", "offer") if known else ("intermediate", "yieldNow")
    for move, count in zip(route, amounts, strict=True):
        steps.append(key("Key" + move))
        states.append(dict(phase="play", score=total, **{resource: balance, offer: count}))
        if move == "A":
            balance -= 2
            total += count
        else:
            balance = min(cap, balance + 2)
        assert balance >= 0
    states.append(dict(phase=phase, score=total, **{resource: balance}))
    return trial(0, steps, states)


def plan(trace):
    return turn_budget(trace.scenario, trace.states, "score")


@pytest.mark.parametrize("entry", [False, True])
@pytest.mark.parametrize("known", [False, True])
def test_a_new_resource_can_be_inferred_without_entry_or_specific_names(entry, known):
    trace = harvest(entry=entry, known=known)
    schedule = next_route([trace], "score", "score", MODEL)
    budget = plan(trace)
    assert not budget.capped and budget.limit == 2
    # The first route only ever holds two units. Four could still fit.
    assert not budget.affordable(int(entry) + 1, int(entry))
    assert budget.affordable(int(entry) + 1, int(entry), probe=True)
    assert schedule.steps == harvest("BAABA", entry=entry, known=known).scenario.steps
    assert trace.scenario.steps[0].key == ("Enter" if entry else "KeyA")


@pytest.mark.parametrize("reason", ["same", "account", "offer", "monotone", "clock", "absent", "loss",
                                    "inconsistent", "ambiguous", "not_whole", "reset", "hold", "nonuniform"])
def test_unclear_models_do_not_filter_ordinary_candidates(reason):
    trace = harvest()
    if reason == "same":
        trace = harvest(amounts=(2, 3, 2, 5, 2))
    elif reason == "account":
        for state in trace.states:
            state["duplicate"] = state["intermediate"]
    elif reason == "offer":
        for state in trace.states[:-1]:
            state["sameAmount"] = state["yieldNow"]
    elif reason == "monotone":
        trace = harvest(amounts=(5, 4, 3, 2, 1))
    elif reason == "clock":
        trace = harvest(amounts=(1, 2, 3, 4, 5))
    elif reason == "absent":
        trace.states[1].pop("intermediate")
    elif reason == "loss":
        trace.states[-1]["score"] = 0
    elif reason == "inconsistent":
        trace.states[-1]["intermediate"] = 1
    elif reason == "ambiguous":
        trace = harvest(known=True)
        for state in trace.states[:-1]:
            state["payout"] = state["offer"]
    elif reason == "not_whole":
        trace.states[-1]["phase"] = "play"
    elif reason == "reset":
        trace.states[3]["phase"] = "home"
    elif reason == "hold":
        trace.scenario.steps[0].hold = ["ShiftLeft"]
    elif reason == "nonuniform":
        trace.states[2]["intermediate"] = 3
    assert plan(trace) is None


def test_known_saturation_and_later_demand_limit_swaps_without_claiming_a_win():
    trace = harvest("BBABAAB", (3, 4, 2, 6, 7, 5, 4), known=True)
    budget = plan(trace)
    assert budget.capped and budget.limit == 4
    assert not budget.affordable(3, 2, probe=True)
    keys = ["".join(step.key[-1] for step in steps) for steps in variants(trace, MODEL, trace, "score", "score")]
    assert "BBBAAAB" not in keys and "BBABAAA" not in keys


def test_non_adjacent_exchange_checks_full_round_and_keeps_durations():
    trace = harvest("BBAAB", (7, 2, 1, 3, 4), known=True)
    for idx, step in enumerate(trace.scenario.steps):
        step.duration_ms = 100 + 10 * idx
    route = next_route([trace], "score", "score", MODEL)
    assert [s.duration_ms for s in route.steps] == [100, 110, 120, 130, 140]
    assert [s.key for s in route.steps] == [s.key for s in harvest("ABBAB").scenario.steps]


@pytest.mark.parametrize("ending", ["lost", "game_over", "失败"])
def test_settled_loss_does_not_turn_into_a_win_by_comparing_an_interim_score(ending):
    first = harvest(phase=ending)
    early, replay = harvest("BAABA", phase="play"), harvest("BAABA", phase="play")
    for i, item in enumerate((early, replay), 1):
        item.report["id"] = f"pt_{i:032x}"
    assert not achieved(early, "score", "score", first)
    result = summary("score", first, early, replay)
    assert result.status == "unstable" and all(t.score is None for t in result.trials[1:])
