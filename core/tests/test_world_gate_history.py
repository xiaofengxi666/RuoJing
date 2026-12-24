"""Prefix-only gate reconstruction and independent evidence checks, without the saved study files."""
import asyncio
from copy import deepcopy
from hashlib import sha256

import pytest

from ruojing.world import gate_history as history
from scripts import verify_fog_gate as gate
from scripts import verify_fog_history as study
from scripts import verify_fog_steering as fog


def sample(z, x=0, **fields):
    title = z == 0
    state = dict(phase="title" if title else "run", screen="title" if title else "play",
                 trial=False, trialEnded=False, paused=False, squad=6, peak=6, kills=0,
                 z=z, x=x, tx=x, picks=0, taken=[], options=[], stars=0, boss=9000, gatesPassed=[],
                 pulseTicks=0, cooldownTicks=0, pulseGuard=False, sound=True, music=True, particles=1, quality=0)
    return dict(state, **fields)


def inputs(name="plain"):
    plans = study.routes()
    left, wait = plans[name + "/left"], plans[name + "/wait"]
    prefix = left.model_copy(update=dict(steps=left.steps[:-1]))
    states = {
        "plain": [sample(2.7), sample(17.7, .6), sample(30, .6, kills=3)],
        "prior": [sample(2.7), sample(17.7, -.6), sample(30, .6, kills=3)],
        "late": [sample(2.7), sample(17.7, -.6), sample(30.6, .6, kills=3)],
        "grow": [sample(3.6), sample(11.4, .6)],
        "edge": [sample(3.9), sample(11.4, -.6), sample(27.9, .6, kills=1)],
        "active": [sample(2.4), sample(10.5, .6), sample(16.8, .6, pulseTicks=39, cooldownTicks=339, pulseGuard=True)],
    }
    return dict(game=fog.TEMPLATE, prefix=prefix, revision=fog.REVISION, clock=fog.LAB_CLOCK,
                states=[sample(0), *states[name]],
                virtual_ms=[t for t, _ in fog.sample_plan(prefix, fog.read_steering(fog.TEMPLATE))],
                candidates=(left.steps[-1], wait.steps[-1]))


def reconstruct(data):
    return asyncio.run(history.reconstruct_gate(**data))


def test_new_histories_never_reuse_gate_trials_or_each_other():
    old = [*gate.routes().values(), *gate.routes(edges=True).values(), *gate.routes(follow_up=True).values()]
    seen = {fog.action_key(plan.steps[0]) for plan in old}
    plans = study.routes()
    assert len(plans) == 16 and all(fog.action_key(p.steps[0]) not in seen for p in plans.values())
    assert len({tuple(map(fog.action_key, plan.steps[:-1])) for plan in plans.values()}) == 8


def test_identical_public_starts_different_histories_and_no_dependency_on_future_results():
    plain, prior = inputs(), inputs("prior")
    assert plain["states"][-1] == prior["states"][-1] and plain["candidates"] == prior["candidates"]
    a, b = reconstruct(plain), reconstruct(prior)
    assert a.tick == b.tick == 100 and a.history_sha256 != b.history_sha256 and a.trace_sha256 != b.trace_sha256
    assert (a.left_bonus, b.left_bonus) == (5, 8)
    assert [[o.squad for o in h.outcomes] for h in (a, b)] == [[11, 12], [14, 12]]
    prefix_only = reconstruct(dict(prior, candidates=()))
    assert not prefix_only.outcomes
    assert (prefix_only.left_value, prefix_only.history_sha256, prefix_only.trace_sha256) == (
        b.left_value, b.history_sha256, b.trace_sha256)


@pytest.mark.parametrize("name,current,after,side,squad", [
    ("late", 8, 8, "right", 12), ("edge", 6, 6, "left", 12),
    ("grow", 5, 7, "left", 13), ("active", 5, 8, "left", 14),
])
def test_remaining_fire_pulse_truncation_and_too_late_to_change_lanes(name, current, after, side, squad):
    result = reconstruct(inputs(name))
    moved, idle = result.outcomes
    assert (result.left_bonus, int(moved.left_value), moved.side, moved.squad) == (current, after, side, squad)
    assert idle == history.GateOutcome("right", result.left_value, 12)
    if name == "edge":
        assert result.left_value == 6.999999999999993


@pytest.mark.parametrize("change", [
    dict(seed=18), dict(device="mobile"), dict(width=641), dict(entry="other.html"), dict(standalone=True),
])
def test_unreviewed_environment_abstains(change):
    data = inputs()
    data["prefix"] = data["prefix"].model_copy(update=change)
    with pytest.raises(history.GateAbstention):
        reconstruct(data)


def test_incomplete_inputs_wrong_clock_and_wrong_source_abstain_before_running_rules(tmp_path, monkeypatch):
    async def unexpected(*args, **kwargs):
        pytest.fail("unmapped prefix should not execute")

    monkeypatch.setattr(history, "run_rule_worker", unexpected)
    data = inputs()
    prefix = data["prefix"]
    for change in (dict(revision="other"), dict(clock="real"), dict(game=tmp_path),
                   dict(states=data["states"][1:]), dict(virtual_ms=[420, 2087, 3455]),
                   dict(virtual_ms=data["virtual_ms"][:-1]), dict(states=[*data["states"], sample(32.1)])):
        with pytest.raises(history.GateAbstention):
            reconstruct(dict(data, **change))
    for change in (dict(key="Escape"), dict(hold=["Space"]), dict(at_ms=0), dict(allow_blocked=True)):
        steps = prefix.steps.copy()
        steps[1] = steps[1].model_copy(update=change)
        with pytest.raises(history.GateAbstention):
            reconstruct(dict(data, prefix=prefix.model_copy(update=dict(steps=steps))))
    with pytest.raises(history.GateAbstention):
        reconstruct(dict(data, prefix=study.routes()["plain/left"],
                         virtual_ms=[*data["virtual_ms"], 3687], states=[*data["states"], sample(32.1)]))


@pytest.mark.parametrize("delta", [dict(x=-.6), dict(trial=True), dict(pulseTicks=False), dict(kills=1),
                                   dict(gatesPassed=["left"]), dict(taken=["extra"]), dict(tx=.59)])
def test_reconcile_every_public_sample_not_only_the_final_one(delta):
    data = inputs()
    data["states"][2].update(delta)
    with pytest.raises(history.GateAbstention, match="public state"):
        reconstruct(data)


def test_reject_missing_render_field_or_estimate_after_event_and_unrepeatable_rule(monkeypatch):
    data = inputs()
    del data["states"][1]["particles"]
    with pytest.raises(history.GateAbstention):
        reconstruct(data)
    data = inputs()
    late = data["candidates"][0].model_copy(update={"duration_ms": 500})
    with pytest.raises(history.GateAbstention, match="crossing"):
        reconstruct(dict(data, candidates=(late,)))

    original = history.run_rule_worker

    async def unstable(*args, **kwargs):
        result = await original(*args, **kwargs)
        result["routes"][0]["repeat_sha256"] = "bad"
        return result

    monkeypatch.setattr(history, "run_rule_worker", unstable)
    with pytest.raises(history.GateAbstention, match="unverified"):
        reconstruct(data)


def test_future_public_state_and_probe_cannot_supply_a_prediction(monkeypatch):
    monkeypatch.setattr(study, "HISTORIES", {"plain": study.HISTORIES["plain"]})
    plans = study.routes()
    data = inputs()
    rows = [dict(run=1, name="plain/left", revision=fog.REVISION, clock=fog.LAB_CLOCK,
                 virtual_ms=[*data["virtual_ms"], 3687])]
    pages = {key: [*data["states"], {"squad": 999}] for key in plans}
    first = asyncio.run(study.predict(rows, plans, pages))
    pages["plain/left"][-1] = {"invalid": True}
    assert first == asyncio.run(study.predict(rows, plans, pages))
    assert first["plain"]["outcomes"][0]["squad"] == 11


def test_probe_validation_binds_both_arms_to_original_states_and_retains_disagreements(monkeypatch):
    monkeypatch.setattr(study, "HISTORIES", {"plain": study.HISTORIES["plain"]})
    plans, data = study.routes(), inputs()
    pages, records = {}, []
    for name, plan in plans.items():
        left = name.endswith("/left")
        side, squad = ("left", 11) if left else ("right", 12)
        final = sample(32.1, -.15 if left else .6, tx=-.6 if left else .6, squad=squad, peak=squad,
                       gatesPassed=[side], kills=4)
        pages[name] = [*data["states"], final]
        event = dict(type="gate", index=0, side=side, before=6, after=squad)
        records.append(dict(name=name, revision=fog.REVISION, clock=fog.LAB_CLOCK, device="desktop", seed=17,
                            browser="test", viewport=[640, 400], virtual_ms=[*data["virtual_ms"], 3687],
                            entry=sha256((fog.TEMPLATE / "src/main.js").read_bytes() + study.PROBE).hexdigest(),
                            rules=fog.source_hashes(fog.TEMPLATE)["src/rules.js"],
                            inputs=fog.digest([fog.action_key(s) for s in plan.steps]), public=fog.digest(pages[name]),
                            before=dict(t=100, left=5, right=2, passed=None, events=[], raw_sha256="b"*64),
                            after=dict(t=107, left=5, right=2, passed=side, events=[event], raw_sha256="a"*64)))
    reads = study.validate_probes(records, plans, pages, "test")
    for key, value in (("entry", "x"), ("public", "x"), ("clock", "real"), ("inputs", "x"),
                       ("viewport", [600, 400]), ("browser", "new")):
        with pytest.raises(ValueError):
            study.validate_probes([records[0], dict(records[1], **{key: value})], plans, pages, "test")
    for point, field, value in (("before", "raw_sha256", "c"*64), ("after", "events", []), ("before", "left", 6)):
        changed = deepcopy(records)
        changed[1][point][field] = value
        with pytest.raises(ValueError):
            study.validate_probes(changed, plans, pages, "test")
    forecast = study.asdict(reconstruct(data))
    forecast["left_value"] = 5.000000000000001
    forecast["outcomes"][0]["squad"] += 1
    result = study.compare({"plain": forecast}, reads, pages)["totals"]
    assert result["covered"] == 1 and result["current_exact"] == result["gain_exact"] == 0
    assert result["squad_exact"] == 1
    result = study.compare({"plain": {"abstention": "unknown"}}, reads, pages)["totals"]
    assert result["abstained"] == 1 and result["covered"] == 0
