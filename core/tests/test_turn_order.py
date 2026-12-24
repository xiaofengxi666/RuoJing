"""Resource order hypotheses must be settled by ordinary independent play."""
from types import SimpleNamespace

import pytest

from ruojing.play_lab import _change
from ruojing.play_lab_search import Trace, achieved, next_route, order_variants, reward
from ruojing.playtesting import Expectation, PlayStep
from ruojing.turn_order import maker_trade
from test_play_lab import MODEL, key, summary, trial


def delivery(number, route="12121", *, device="desktop", wait=False, offers=True):
    steps, states = [key("Enter")], [dict(phase="home", fuel=1, sent=0)]
    amounts = [1, 5, 2, 4, 1]
    total, fuel = 0, 1
    for index, choice in enumerate(route):
        state = dict(phase="play", station=index + 1, fuel=fuel, sent=total)
        if offers:
            state["current"] = amounts[index]
        states.append(state)
        if index and wait:
            steps.append(PlayStep(action="wait", label="转场", duration_ms=250))
            states.append(state.copy())
        steps.append(key("Digit" + choice).model_copy(update={"duration_ms": 60 + index}))
        if choice == "1":
            total += amounts[index]
            fuel -= 1
        else:
            fuel = min(2, fuel + 1)
    states.append(dict(phase="end", fuel=fuel, sent=total))
    trace = trial(number, steps, states)
    if device == "mobile":
        trace.scenario.device = "mobile"
        trace.scenario.steps = [PlayStep(action="touch", selector="#" + s.key, label=s.label,
                                         duration_ms=s.duration_ms) if s.action == "key" else s for s in steps]
        trace.report.update(device=device, scenario=trace.scenario.model_dump(),
                            input_actions=[s.action for s in trace.scenario.steps if s.action != "wait"])
        trace.report["capture_environment"].update(width=390, height=844)
        for row, step in zip(trace.report["steps"], trace.scenario.steps, strict=True):
            row["action"] = step.model_dump()
        trace = Trace.read(trace.report)
    return trace


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize("wait", [True, False])
def test_order_search_finds_better_spending_without_extra_moves_or_retiming(device, wait):
    def play(n, route):
        return delivery(n, route, device=device, wait=wait)

    first, better, best, replay = [play(i, r) for i, r in enumerate(["12121", "21121", "21211", "21211"])]
    assert reward(first.final) == "sent"
    assert next_route([first], "score", "sent", MODEL).steps == better.scenario.steps
    assert next_route([first, better], "score", "sent", MODEL).steps == best.scenario.steps
    assert next_route([first], "score", "sent", MODEL).seed == first.scenario.seed
    assert _change(first, better).startswith("交换第")
    assert summary("score", first, better).status == "unstable"
    result = summary("score", first, better, best, replay)
    assert result.status == "confirmed" and result.best_index == 2
    assert "操作次数相同" in result.suggestion and "操作顺序" in result.suggestion
    assert [r.score for r in result.trials] == [4, 8, 10, 10]
    assert summary("score", first, better, play(4, "21121")).status == "confirmed"


def test_a_trade_is_an_observation_not_a_claim_about_an_alternative():
    first = delivery(0)
    first.scenario.steps[-1].expect = Expectation(area="progress", check_id="positive", path="sent", value=4)
    hint = maker_trade(first.scenario, first.report)
    assert hint == dict(spend_step=1, refill_step=2, resource="fuel", cost=1, metric="sent", gain=1)
    assert not maker_trade(first.scenario, dict(first.report, blocked_inputs=["missed"]))
    assert reward(dict(sent=3)) is None
    assert reward(dict(sent=2, score=0, fuel=4)) == "score"
    assert reward(dict(sent=True, fuel=3)) is None


@pytest.mark.parametrize("case", ["no_fuel", "timed", "held", "passive", "no_trade", "restart", "bad_phase",
                                  "no_gain", "goal", "wrong_device", "drag", "duplicate"])
def test_no_trade_outside_a_measured_discrete_choice(case):
    first = delivery(0, "12", wait=True)
    steps, states = first.scenario.steps, first.states
    if case == "no_fuel":
        states[1]["fuel"] = 0
    if case == "timed":
        steps[1].at_ms = 0
    if case == "held":
        steps[1].hold = ["ShiftLeft"]
    if case == "passive":
        states[2]["sent"] = 0
    if case == "no_trade":
        states[4]["fuel"] = 0
    if case == "restart":
        steps[3].expect = Expectation(area="restart", path="phase", value="play")
    if case == "bad_phase":
        states[3]["phase"] = "lost"
    if case == "no_gain":
        for s in states:
            s["sent"] = 0
    if case == "wrong_device":
        first.scenario.device = "mobile"
    if case == "drag":
        steps[1].end_x = 80
    if case == "duplicate":
        steps[3].key = steps[1].key
    if case == "goal":
        assert next_route([first], "explore", None, MODEL).steps != delivery(1, "21", wait=True).scenario.steps
    else:
        assert not list(order_variants(first.scenario, states, "sent"))


def test_matching_world_recommendation_and_unknown_offers():
    first = delivery(0, "12", offers=False)
    model = SimpleNamespace(nodes=[SimpleNamespace(id="key:KeyA")], links=[
        SimpleNamespace(kind="observed", source="key:KeyA", target="state:sent",
                        samples=[SimpleNamespace(before=1, after=6, context=dict(fuel=0))])])
    route = next_route([first], "score", "sent", model)
    assert route.steps[-1].key == "KeyA"
    swapped = next_route([first], "score", "sent", MODEL)
    assert [s.key for s in swapped.steps] == ["Enter", "Digit2", "Digit1"]


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize(("start", "next_move"), [("21221", "21211"), ("22112", "21212"), ("22211", "21211"),
                                                  ("22221", "21221"), ("21212", "21211")])
def test_spare_resources_can_fund_an_extra_delivery_or_a_saturated_swap(device, start, next_move):
    first, better, replay = [delivery(i, r, device=device, wait=True) for i, r in enumerate((start, next_move, next_move))]
    assert next_route([first], "score", "sent", MODEL).steps == better.scenario.steps
    assert first.final["sent"] < better.final["sent"]
    result = summary("score", first, better, replay)
    assert result.status == "confirmed" and "额外输入" not in result.suggestion
    assert all(state["fuel"] >= 0 for state in better.states)


@pytest.mark.parametrize("case", ["no_spend", "no_refill", "no_visible_value", "inconsistent", "passive",
                                  "third_input", "no_end", "extra_round", "different_offer", "mixed", "unaffordable"])
def test_spare_turn_requires_consistent_observed_costs_and_outcomes(case):
    # All ordinary adjacent swaps here have nonpositive value or cannot be funded.
    start = {"no_spend": "22222", "unaffordable": "21211"}.get(case, "22211")
    trace = delivery(0, start, wait=True, offers=case != "no_visible_value")
    states, steps = trace.states, trace.scenario.steps
    if case == "no_refill":
        states[1]["fuel"] = 2
    if case == "inconsistent":
        states[-1]["fuel"] = 1
    if case == "passive":
        states[2]["station"] = 1
    if case == "third_input":
        steps[3].key = "KeyA"
    if case == "no_end":
        states[-1]["phase"] = "play"
    if case == "extra_round":
        states[3]["phase"] = "home"
    if case == "different_offer":
        states[-2]["current"] = 8
        states[-3]["current"] = 8
    if case == "mixed":
        states[-1]["fuel"] = False
    assert not list(order_variants(trace.scenario, states, "sent"))


def test_different_game_scoring_input_names_and_unit_cost():
    # Four decisions in a crafting game. Replacing the first rest would leave
    # the second craft unpaid, but the last rest is affordable.
    steps = [key("KeyB"), key("Space"), key("KeyB"), key("Space")]
    states = [dict(phase="work", energy=energy, points=score, payout=payout)
              for energy, score, payout in [(4, 0, 2), (2, 2, 1), (4, 2, 7), (2, 9, 6)]]
    states.append(dict(phase="complete", energy=4, points=9))
    trace = trial(0, steps, states)
    route = next_route([trace], "score", "points", MODEL)
    assert [s.key for s in route.steps] == ["KeyB", "Space", "KeyB", "KeyB"]
    assert [s.key for s in trace.scenario.steps] == ["KeyB", "Space", "KeyB", "Space"]


@pytest.mark.parametrize("ending", ["end", "result", "finished", "complete", "结算", "OVER", "won"])
@pytest.mark.parametrize("interim", ["play", "home", "paused", None])
def test_replayed_interim_score_cannot_beat_a_settled_round(ending, interim):
    start = delivery(0)
    start.final["phase"] = ending
    alt, repeat = (delivery(n, "21121") for n in (1, 2))
    for item in (alt, repeat):
        item.final["phase"] = interim
        if interim:
            item.final["result"] = "win"  # A previous outcome can remain in an active round.
        assert not achieved(item, "score", "sent", start)
    result = summary("score", start, alt, repeat)
    assert result.status == "unstable" and result.best_index is None
    assert all(t.score is None and "结算" in t.problem for t in result.trials[1:])


@pytest.mark.parametrize("ending", ["end", "finished", "won"])
def test_other_settled_scores_are_comparable_but_partial_seeds_stay_open(ending):
    start, alt, repeat = [delivery(i, r) for i, r in enumerate(["12121", "21121", "21121"])]
    for item in (alt, repeat):
        item.final["phase"] = ending
    assert summary("score", start, alt, repeat).status == "confirmed"
    for item in (start, alt, repeat):
        item.final["phase"] = "play"
    assert summary("score", start, alt, repeat).status == "confirmed"


def test_neutral_end_does_not_spend_the_next_page_on_a_hidden_action():
    first = delivery(0, "21211", wait=True)
    assert not list(order_variants(first.scenario, first.states, "sent"))
    assert len(next_route([first], "score", "sent", MODEL).steps) == len(first.scenario.steps)
    first.final["phase"] = "play"
    assert len(next_route([first], "score", "sent", MODEL).steps) == len(first.scenario.steps) + 1


def repeated_input(device):
    trace = delivery(0, "22222", device=device, wait=True)
    if device == "mobile":
        for step in trace.scenario.steps:
            if step.action == "touch":
                step.selector = "#start" if step.selector == "#Enter" else "#k2"
    buttons = [dict(tag="button", id="k" + key, text=key + "\n选项", visible=True, enabled=True, in_viewport=True,
                    clipped=False, interactable=True) for key in "12"]
    trace.report["steps"][-2]["observation"]["controls"] = buttons
    return trace, buttons


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_zero_gain_repeated_turn_can_try_other_visible_control_at_the_last_choice(device):
    first, buttons = repeated_input(device)
    if device == "mobile":
        for button in buttons:
            button["text"] = "选项"
    plan = next_route([first], "score", "sent", MODEL)
    assert plan.steps[:-1] == first.scenario.steps[:-1] and plan.seed == first.scenario.seed
    assert plan.steps[-1].duration_ms == first.scenario.steps[-1].duration_ms
    field = "key" if device == "desktop" else "selector"
    assert getattr(plan.steps[-1], field) == ("Digit1" if device == "desktop" else "#k1")
    assert getattr(first.scenario.steps[-1], field) == ("Digit2" if device == "desktop" else "#k2")


@pytest.mark.parametrize("case", ["absent", "ambiguous", "disabled", "covered", "clipped", "key_missing",
                                  "menu", "same_id", "no_resource", "gain", "mixed", "passive", "no_end", "timed"])
def test_visible_control_experiment_rejects_ambiguous_or_unobserved_options(case):
    trace, buttons = repeated_input("desktop")
    if case == "absent":
        buttons.clear()
    if case == "ambiguous":
        buttons.append(dict(buttons[0]))
    if case == "disabled":
        buttons[0]["enabled"] = False
    if case == "covered":
        buttons[0]["interactable"] = False
    if case == "clipped":
        buttons[0]["clipped"] = True
    if case == "key_missing":
        buttons[0]["text"] = "按下 1"
    if case == "menu":
        buttons[0]["id"] = "reset"
    if case == "same_id":
        buttons[0] = dict(buttons[1])
    if case == "no_resource":
        for s in trace.states:
            s.pop("fuel")
    if case == "gain":
        trace.final["sent"] = 1
    if case == "mixed":
        trace.scenario.steps[1].key = "Digit3"
    if case == "passive":
        trace.states[2]["station"] = 7
    if case == "no_end":
        trace.final["phase"] = "play"
    if case == "timed":
        trace.scenario.steps[-1].at_ms = 480
    assert not list(order_variants(trace.scenario, trace.states, "sent", trace.report))
