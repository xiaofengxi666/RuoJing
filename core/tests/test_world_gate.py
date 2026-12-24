"""First-gate timing, hidden reward and evidence checks without stored browser reports."""
import asyncio
from copy import deepcopy

import pytest

from ruojing.rule_worker import simulate
from scripts import verify_fog_gate as gate
from scripts import verify_fog_steering as fog


@pytest.fixture(scope="module")
def rule():
    return fog.read_steering(fog.TEMPLATE)


def right(fork=101):
    return dict(phase="run", screen="play", trial=False, paused=False, picks=0,
                gatesPassed=[], x=.6, tx=.6, z=3 * fork / 10, squad=6)


@pytest.mark.parametrize("remaining,prior,at_gate,centered", [
    (5, "right", "right", False), (6, "right", "left", False), (7, "left", "left", False),
    (11, "left", "left", False), (12, "left", "left", True),
])
def test_crossing_uses_the_position_after_moving_on_the_gate_tick(rule, remaining, prior, at_gate, centered):
    start = right(107 - remaining)
    plans = gate.routes()
    left, wait = (plans["six/" + arm].steps[-2] for arm in ("left", "wait"))
    assert rule.estimate(start, left, remaining) is None
    assert rule.gate_crossing(start, left, remaining - 1) is None
    # Extra time following the gate must not count towards the crossing.
    bound = rule.gate_crossing(start, left, remaining + 7)
    assert bound["ticks"] == remaining
    assert bound["prior"]["side"] == prior and bound["prior"]["reach"] is False
    assert bound["crossing"]["side"] == at_gate and bound["crossing"]["reach"] is centered
    idle = rule.gate_crossing(start, wait, remaining)["crossing"]
    assert idle["side"] == "right" and idle["reach"] is True


def test_abstain_on_ambiguous_frame_side_or_centre_and_unmapped_inputs(rule, monkeypatch):
    plan = gate.routes()["six/left"]
    left = plan.steps[-2]
    assert rule.gate_crossing(dict(right(), z=31.7), left, 6) is None
    assert rule.gate_crossing(dict(right(), x=.64), left, 6)["crossing"]["side"] is None
    assert rule.gate_crossing(dict(right(96), x=.57), left, 11)["crossing"]["reach"] is None
    for ticks in (False, 0, 6.1, 108):
        assert rule.gate_crossing(right(), left, ticks) is None
    for fields in (dict(key="Space"), dict(at_ms=100), dict(hold=["ArrowRight"]), dict(allow_blocked=True)):
        assert rule.gate_crossing(right(), left.model_copy(update=fields), 6) is None
    assert rule.gate_crossing(dict(right(), gatesPassed=["left"]), left, 6) is None
    monkeypatch.setattr(fog, "LAB_CLOCK", "real")
    with pytest.raises(ValueError, match="clock"):
        list(fog.sample_plan(plan, rule))


def test_gate_event_requires_first_crossing_side_and_both_counts():
    prior = {"t": 106, "gates.0.passed": None, "squad": 6, "gates.0.left.value": 5, "gates.0.right.value": 2}
    after = {"t": 107, "x": 0, "gates.0.passed": "right", "squad": 12, "events.0.type": "gate",
             "events.0.index": 0, "events.0.side": "right", "events.0.before": 6, "events.0.after": 12}
    gate.check_event(prior, after)
    for key, value in (("events.0.index", 1), ("events.0.side", "left"), ("events.0.type", "gate-hit"),
                       ("events.0.before", 7), ("events.0.after", 11), ("x", -.01), ("t", 108)):
        with pytest.raises(ValueError, match="event"):
            gate.check_event(prior, {**after, key: value})
    with pytest.raises(ValueError, match="reward"):
        gate.check_event(prior, {**after, "squad": 11, "events.0.after": 11})


def test_gate_sample_rejects_incorrect_public_reward_side_or_position(rule):
    raw = dict(phase="run", t=107, tx=-.6, x=-.04000000000000012, z=32.10000000000005,
               squad=11, peak=11, kills=4, pulseTicks=0)
    view = dict(right(), x=-.04, tx=-.6, z=32.1, squad=11, peak=11, kills=4, pulseTicks=0,
                gatesPassed=["left"], particles=49)
    raw["gates.0.passed"] = "left"
    gate.check_sample(view, raw, rule)
    for change in (dict(squad=15), dict(gatesPassed=["right"]), dict(x=-.6), dict(trial=True)):
        with pytest.raises(ValueError, match="disagreement"):
            gate.check_sample(dict(view, **change), raw, rule)


def test_charge_changes_reward_for_two_normal_histories_and_only_when_entering_left(rule):
    plans = gate.routes(follow_up=True)
    states = asyncio.run(gate.projections(plans, rule))
    # The right key after tick 65 changes the target immediately, but the
    # player remains on the left and can charge the door for five more ticks.
    field = "gates.0.left.value"
    charged = "charged/left"
    assert states[charged, 65][field] == pytest.approx(8 + 14 / 15)
    assert states[charged, 101][field] == pytest.approx(states[charged, 65][field] + 5 / 15)
    assert states["six/left", 65][field] == states["six/left", 101][field] == 5
    for name in ("six/left", "charged/left"):
        assert [states[name, 101][k] for k in ("x", "tx", "squad", "kills")] == [.6, .6, 6, 3]
        assert states[name, 106]["x"] > 0 > states[name, 107]["x"]
        assert states[name, 107]["gates.0.passed"] == "left"
        assert states[name, 180]["hordes.0.count"] == 0
    for case, count, survivors in (("early", 14, 13), ("six", 11, 4), ("charged", 15, 15)):
        assert [states[case + "/left", tick]["squad"] for tick in (107, 180)] == [count, survivors]
        assert [states[case + "/wait", tick]["squad"] for tick in (107, 180)] == [12, 7]

    # Exercise the intervention with matching public samples, then perturb one.
    pages = {name: [right(), {}, {}] for name in ("six/left", "charged/left")}
    original = gate.routes()
    swapped = asyncio.run(gate.swap_charges(original, pages, states, rule))
    assert {k: (v["original"], v["swapped"]) for k, v in swapped.items()} == {
        "six/left": (11, 15), "charged/left": (15, 11), "six/wait": (12, 12), "charged/wait": (12, 12)}
    pages["charged/left"][0]["particles"] = 0
    with pytest.raises(ValueError, match="public start"):
        asyncio.run(gate.swap_charges(original, pages, states, rule))


def test_sweep_keeps_javascript_truncation_and_fire_order(rule):
    result = asyncio.run(gate.sweep(rule))
    assert result["wait"] == 12 and result["trials"] == 96
    assert [(r["first"], r["last"], r["gain"]) for r in result["ranges"]] == [
        (11, 18, 3), (19, 33, 2), (34, 48, 1), (49, 63, 0), (64, 101, -1), (102, 106, 0)]
    samples = result["transition"]
    assert [samples[t]["gate_hit"] for t in (54, 55, 84, 85)] == [False, True, True, False]
    assert samples[84]["horde_gap"] > 30 > samples[85]["horde_gap"]
    assert samples[84]["left_value"] == samples[85]["left_value"] == result["near_integers"][49] < 7
    assert [int(v) for v in result["near_integers"].values()] == [8, 7, 6, 5]


def test_validate_viewport_cross_batch_prefixes_and_independent_reports(rule):
    name = "six/left"
    plan = gate.routes()[name]
    plans = {name: plan}
    states = [dict(index=i) for i in range(len(plan.steps) + 1)]

    def record(run):
        return dict(name=name, run=run, revision=fog.REVISION, browser="test", files=fog.source_hashes(fog.TEMPLATE),
                    clock=fog.LAB_CLOCK, seed=plan.seed, device=plan.device, viewport=[640, 400],
                    report_sha=fog.digest([run, name]), inputs=fog.digest([fog.action_key(s) for s in plan.steps]),
                    virtual_ms=[t for t, _ in fog.sample_plan(plan, rule)], states=deepcopy(states),
                    signatures=fog.digest([fog.state_signature(dict(state=s)) for s in states]))

    rows = [record(1), record(2)]
    prefixes = {}
    fog.checked_pages(rows, plans, rule, prefixes=prefixes)
    for change in (dict(viewport=[1440, 900]), dict(report_sha=rows[0]["report_sha"]), dict(virtual_ms=[])):
        with pytest.raises(ValueError, match="invalid"):
            fog.checked_pages([rows[0], dict(rows[1], **change)], plans, rule)
    states[2]["particles"] = 42
    with pytest.raises(ValueError, match="drift"):
        fog.checked_pages([record(1), record(2)], plans, rule, prefixes=prefixes)


def test_worker_observations_are_optional_and_cannot_change_checks_or_expose_unstable_results():
    source = """
    export function createState() { return {doors:[{passed:null}], count:0} }
    export function step(s) { return {...s, count:s.count + 1} }
    """
    route = dict(name="sample", actions=["tick"], expect=dict(count=2))
    payload = dict(source=source, suite=dict(seed=17, routes=[route]))
    for count in (1, 2):
        route["expect"]["count"] = count
        original, = simulate(payload)
        assert "observed" not in original and original["passed"] is (count == 1)
        row, = simulate(dict(payload, observe=["doors.0.passed", "doors.1", "doors.length", "count"]))
        assert row.pop("observed") == {"doors.0.passed": None, "doors.length": 1, "count": 1}
        assert row == original
    unstable = "let n=0; export function createState(){return {count:++n}} export function step(s){return s}"
    row, = simulate(dict(payload, source=unstable, observe=["count"]))
    assert not row["repeatable"] and not row["passed"] and "observed" not in row


@pytest.mark.parametrize("paths", [None, "squad", [1], [""], ["gates..left"], ["x" * 121], ["x"] * 25])
def test_worker_diagnostic_paths_have_the_same_bounds_as_checks(paths):
    with pytest.raises(ValueError, match="observation paths"):
        simulate(dict(suite={}, observe=paths))
