"""Differentiate tested choices, provisional plans and confirmed outcomes."""
from dataclasses import replace

import pytest

from ruojing.play_lab import _late_gain
from ruojing.play_lab_search import Trace, next_route
from ruojing.playtesting import PlayStep
from ruojing.turn_order import _second_plan, _supported_plan, order_variants, turn_budget
from test_play_lab import MODEL, key, summary, trial
from test_turn_order import delivery


def economy(trace):
    return turn_budget(trace.scenario, trace.states, "sent")


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_two_rounds_can_plan_more_than_one_edit_but_still_need_an_actual_replay(device):
    def replay(index, sequence):
        return delivery(index, sequence, device=device, wait=True)

    original, first, proposal, fresh = [replay(i, s) for i, s in enumerate(["12122", "21122", "21211", "21211"])]
    assert next_route([original], "score", "sent", MODEL).steps == first.scenario.steps
    plan = next_route([original, first], "score", "sent", MODEL)
    assert plan.steps == proposal.scenario.steps
    assert sum(x != y for x, y in zip(first.keys, proposal.keys)) == 3
    assert summary("score", original, first, proposal).status == "unstable"
    proof = summary("score", original, first, proposal, fresh)
    assert proof.status == "confirmed" and proof.trials[proof.best_index].score == 10
    assert "新路线 0，原路线 1" in proof.suggestion and "首次领先，5 比 1" in proof.suggestion
    assert "取舍" in proof.suggestion
    # Re-read the changed observation so the complete state signatures reflect the drift.
    fresh.report["steps"][2]["observation"]["state"]["sent"] += 1
    fresh = Trace.read(fresh.report)
    stale = summary("score", original, first, proposal, fresh)
    assert stale.status == "unstable" and "首次领先" not in stale.suggestion


def test_a_whole_round_is_not_projected_when_costs_or_actions_disagree():
    a, b = [economy(delivery(i, s)) for i, s in enumerate(["12122", "21122"])]
    assert _second_plan(b, a)
    assert not _second_plan(b, None)
    for changes in (dict(offer="future"), dict(resource="mana"), dict(initial=3), dict(amount=2),
                    dict(cost=3), dict(offers={**a.offers, 1:20}), dict(actions=a.actions[::-1]),
                    dict(limit=3, capped=True), dict(moves=[1, 2]), dict(spend=b.spend)):
        assert not _second_plan(b, replace(a, **changes)), changes
    assert not _second_plan(b, b)


def test_a_last_press_alone_says_nothing_about_future_costs_or_prices():
    a, b = [economy(delivery(i, s)) for i, s in enumerate(["12122", "12121"])]
    assert not _supported_plan(b, a, {2: 1})
    c = economy(delivery(2, "21212"))
    # Alternating routes have never tested two consecutive spends.
    assert not _supported_plan(c, b, {5: 2})
    assert _supported_plan(c, b, {1: 2, 2: 1, 3: 2, 4: 1, 5: 2})


@pytest.mark.parametrize("change", ["interim", "diverged", "time", "held", "seed", "jump", "drift", "none",
                                    "unchanged", "immediate", "shorter", "device", "drag", "round"])
def test_no_reversal_claim_for_different_or_unaligned_rounds(change):
    a, b = delivery(0, wait=True), delivery(1, "21211", wait=True)
    assert "首次领先" in _late_gain(a, b, "sent")
    if change == "interim":
        a.final["phase"] = "play"
    elif change == "diverged":
        a.report["steps"][0]["observation"]["state"]["fuel"] += 1
        a = Trace.read(a.report)
    elif change == "time":
        b.scenario.steps[3].duration_ms += 12
    elif change == "held":
        b.scenario.steps[1].hold = ["KeyA"]
    elif change == "seed":
        b.scenario.seed = 8
    elif change == "jump":
        b.scenario.steps[1].at_ms = 1000
    elif change == "drift":
        b.states[3]["sent"] = 1
    elif change == "none":
        b.states[4]["sent"] = False
    elif change == "unchanged":
        b = a
    elif change == "immediate":
        a, b = b, a
    elif change == "shorter":
        b.scenario.steps.pop()
    elif change == "device":
        b.scenario.device = "mobile"
    elif change == "drag":
        b.scenario.steps[1].end_x = 40
    elif change == "round":
        b.final["phase"] = "home"
    assert not _late_gain(a, b, "sent")


def repeated(device="desktop", menu=False, ending="end"):
    def step(code, target):
        return (key(code) if device == "desktop" else
                PlayStep(action="touch", selector="#" + target, label=target, duration_ms=90))

    def button(name, text):
        return dict(id=name, text=text, tag="button", visible=True, enabled=True, clipped=False,
                    in_viewport=True, interactable=True)

    steps = [step("Enter", "start")] if menu else []
    states = [dict(phase="home", points=0)] if menu else []
    for turn, price in enumerate((5, 6, 3, 8)):
        steps.append(step("KeyJ", "rest"))
        states.append(dict(phase="playing", supply=2 if not turn else 4, points=0, rank=turn, batch=price))
    states.append(dict(phase=ending, supply=4, rank=4, points=0))
    test = trial(0, steps, states)
    test.report["scenario"]["device"] = test.report["device"] = device
    test = Trace.read(test.report)
    assert not test.problem
    opening = [test.report["initial"], *(row["observation"] for row in test.report["steps"])]
    for obs in opening[int(menu):-1]:
        earn = "K 制作" if device == "desktop" else "制作"
        rest = "休息J" if device == "desktop" else "休息"
        obs["controls"] = [button("produce", f"{earn}\n−2 份 · 收获 {obs['state']['batch']} 颗"),
                           button("rest", rest + "\n补充"), button("help", "?")]
    return test, opening[int(menu):-1]


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize("menu", [True, False])
@pytest.mark.parametrize("ending", ["end", "lost"])
def test_repeated_no_gain_can_try_one_affordable_visible_price(device, menu, ending):
    trace, _ = repeated(device, menu, ending)
    plan = next_route([trace], "score", "points", MODEL)
    assert plan.steps[:-1] == trace.scenario.steps[:-1]
    last = plan.steps[-1]
    assert last.duration_ms == 90
    assert (last.key if device == "desktop" else last.selector) == ("KeyK" if device == "desktop" else "#produce")


@pytest.mark.parametrize("change", ["clipped", "hidden", "ambiguous", "missing", "wrong", "changed_price",
                                    "too_expensive", "no_key", "no_resource", "uncertain", "duplicate", "prefix",
                                    "unsettled", "timed", "unknown", "blocked", "unrelated", "no_value"])
def test_an_unrelated_or_ambiguous_control_cannot_supply_a_new_move(change):
    trace, obs = repeated("mobile" if change in ("prefix", "duplicate") else "desktop")
    peer, rest, help_button = obs[1]["controls"]
    if change == "clipped":
        peer["clipped"] = True
    elif change == "hidden":
        peer["visible"] = False
    elif change == "ambiguous":
        obs[1]["controls"].append(dict(peer, text="L 领取\n−2 份 · 6 颗", id="extra"))
    elif change == "missing":
        rest["enabled"] = False
    elif change == "wrong":
        peer["text"] = "K 制作\n−2 份 · 收获 15 颗"
    elif change == "changed_price":
        peer["text"] = peer["text"].replace("−2", "−1")
    elif change == "too_expensive":
        for row in obs:
            row["controls"][0]["text"] = row["controls"][0]["text"].replace("−2", "−6")
    elif change == "no_key":
        peer["text"] = peer["text"].replace("K", "OK")
    elif change == "no_resource":
        for state in trace.states:
            state.pop("supply")
    elif change == "uncertain":
        for state in trace.states:
            state["other"] = state["supply"]
    elif change == "duplicate":
        obs[1]["controls"].append(dict(peer, visible=False))
    elif change == "prefix":
        for row in obs:
            row["controls"][0]["id"] = "produce,button"
    elif change == "unsettled":
        trace.final["phase"] = "playing"
    elif change == "timed":
        trace.scenario.steps[0].at_ms = 100
    elif change == "unknown":
        peer["id"] = None
    elif change == "blocked":
        peer["interactable"] = False
    elif change == "unrelated":
        help_button["text"] = "K 加速"
    elif change == "no_value":
        for row in obs:
            row["controls"][0]["text"] = "K 制作\n−2 份 · 收获 2 颗"
    assert not list(order_variants(trace.scenario, trace.states, "points", trace.report))
