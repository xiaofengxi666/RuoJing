"""Test the rule projection, calibration, abstention and counterexamples independently of the study files."""
import asyncio
from copy import deepcopy
from hashlib import sha256
from types import SimpleNamespace

import pytest

from ruojing.world.steering import read_steering
from scripts import verify_fog_boundary as boundary
from scripts import verify_fog_steering as fog


@pytest.fixture
def rule():
    return read_steering(fog.TEMPLATE)


def start(x=.53):
    return dict(phase="run", screen="play", paused=False, trial=False, picks=0, gatesPassed=[],
                x=x, tx=.6, z=3.6, particles=1)


def test_rule_is_bound_to_the_reviewed_input_and_movement_sources(rule, tmp_path):
    assert (rule.hz, rule.speed, rule.precision, rule.first_gate) == (30, 3.2, 100, 32)
    assert rule.targets == {"ArrowRight": .6, "ArrowLeft": -.6}
    for site in rule.sources.values():
        lines = (fog.TEMPLATE / site["path"]).read_text("utf-8").splitlines()
        assert site["expression"].splitlines()[0] in lines[site["line"] - 1]
    (tmp_path / "src").mkdir()
    for name in ("src/main.js", "src/rules.js"):
        path = tmp_path / name
        data = (fog.TEMPLATE / name).read_bytes()
        path.write_bytes(data + b"\nthrow Error('never execute changed modules')")
        with pytest.raises(ValueError, match="unreviewed"):
            read_steering(tmp_path)
        path.write_bytes(data)


def test_reach_uses_the_new_target_and_a_bound_for_both_rounding_errors(rule):
    plans = fog.routes()
    left = plans[boundary.ACTION].steps[-1]
    wait = plans[boundary.IDLE].steps[-1]
    assert rule.estimate(start(.43), left, 10)["reach"] is True
    assert rule.estimate(start(), left, 10)["reach"] is False
    assert rule.estimate(start(), left, 11)["reach"] is True
    assert rule.estimate(start(), wait, 10)["target"] == .6
    for raw in (.466, .474):
        shown = fog.displayed(raw, rule.precision)
        assert shown == .47 and rule.estimate(start(shown), left, 10)["reach"] is None
    # .32 of movement, .33 of displayed gap. A miss can still round to a hit.
    assert rule.estimate(start(-.27), left, 3)["reach"] is None
    assert rule.estimate(start(-.26), left, 3)["reach"] is False


@pytest.mark.parametrize("changed", [
    dict(phase="pick"), dict(paused=True), dict(screen="title"), dict(trial=True), dict(picks=False),
    dict(gatesPassed=["right"]), dict(x=True), dict(tx=None), dict(x=.333), dict(z=3.66), dict(z=29),
])
def test_unmapped_state_or_possible_gate_crossing_abstains(rule, changed):
    action = fog.routes()[boundary.ACTION].steps[-1]
    assert rule.estimate(dict(start(), **changed), action, 10) is None


def test_tick_schedule_includes_post_step_time_and_rejects_unmapped_actions(rule):
    plans = fog.routes()
    assert len(plans) == 23
    plan = plans[boundary.ACTION]
    assert list(fog.sample_plan(plan, rule)) == [(360, 7), (520, 5), (850, 10)]
    step = plan.steps[-1]
    for fields in (dict(hold=["Space"]), dict(at_ms=500), dict(key="Space"), dict(action="click")):
        assert rule.estimate(start(), step.model_copy(update=fields), 10) is None
    with pytest.raises(ValueError, match="unmapped"):
        list(fog.sample_plan(plan.model_copy(update=dict(device="mobile")), rule))


def measurements(plans, rule):
    rows = []
    for run, names in enumerate((plans, reversed(plans)), 1):
        for name in names:
            plan = plans[name]
            states = [dict(phase="title")]
            for job in fog.replay_plan(plan, rule):
                raw = job["expect"]
                states.append(dict(start(), x=fog.displayed(raw["x"], 100), tx=raw["tx"],
                                   z=fog.displayed(raw["z"], 10)))
            rows.append(dict(name=name, run=run, revision=fog.REVISION, files=fog.source_hashes(fog.TEMPLATE),
                             clock=fog.LAB_CLOCK, browser="test", device=fog.TASK.device, seed=fog.TASK.seed,
                             inputs=fog.digest([fog.action_key(s) for s in plan.steps]), report_sha=fog.digest([run, name]),
                             virtual_ms=[t for t, _ in fog.sample_plan(plan, rule)], states=states,
                             signatures=fog.digest([fog.state_signature(dict(state=s)) for s in states])))
    return rows


def test_unmodified_quickjs_and_bucket_counterexamples(rule):
    summary = asyncio.run(fog.verify(measurements(fog.routes(), rule)))
    assert summary["quickjs_prefixes"] == 32 and summary["rule_matches"] == 18
    assert summary["cases"]["continue"]["same_as_wait"]
    assert not summary["cases"]["reverse-short"]["same_as_wait"]
    assert not summary["buckets"]["x10"]
    for width in ("x30", "x60"):
        counts = summary["buckets"][width]
        assert (counts["supported"], counts["conflict"], counts["supported_exact"]) == (5, 1, 3)


def test_other_state_differences_cannot_supply_lane_support(rule):
    plans = fog.routes()
    pages = fog.checked_pages(measurements(plans, rule), plans, rule)
    for delta in (dict(z=3.9), dict(tx=0), dict(particles=2)):
        changed = deepcopy(pages)
        changed["continue/0"][-2].update(delta)
        counts = fog.analyze_case("continue", plans, changed, rule)["buckets"]["x30"]
        assert counts["hits"] and not counts["multiple_reports"]


def test_reject_mixed_pages_or_drift_even_if_a_signature_is_recomputed(rule):
    plans = fog.routes()
    rows = measurements(plans, rule)
    for change in (dict(report_sha=rows[0]["report_sha"]), dict(clock="real"), dict(revision="different"),
                   dict(virtual_ms=[360, 520, 849]), dict(inputs="other")):
        with pytest.raises(ValueError):
            fog.checked_pages([*rows[:-1], dict(rows[-1], **change)], plans, rule)
    rows[-1]["states"][-1]["particles"] += 1
    rows[-1]["signatures"] = fog.digest([fog.state_signature(dict(state=s)) for s in rows[-1]["states"]])
    with pytest.raises(ValueError, match="drift"):
        fog.checked_pages(rows, plans, rule)


def test_probe_requires_a_single_field_change_in_raw_and_public_state():
    before = dict(view=start(), raw=dict(t=12, x=8/15, other=[True]))
    ready = dict(view=start(.47), raw=dict(before["raw"], x=.466))
    probe = SimpleNamespace(value=.466, before=before, ready=ready, end=dict(view=start(-.6), raw=dict(t=22, x=-.6)))
    assert boundary.arm_record(probe, start())["view"]["x"] == .47
    ready["raw"]["other"] = [1]
    with pytest.raises(ValueError, match="other internal"):
        boundary.arm_record(probe, start())
    ready["raw"]["other"] = [True]
    ready["view"]["particles"] = 2
    with pytest.raises(ValueError, match="单变量"):
        boundary.arm_record(probe, start())


def test_boundary_recheck_distinguishes_hidden_positions_and_rejects_a_changed_repeat(rule):
    plans = fog.routes()
    pages = fog.checked_pages(measurements(plans, rule), plans, rule)
    rules = fog.source_hashes(fog.TEMPLATE)["src/rules.js"]
    entry = sha256((fog.TEMPLATE / "src/main.js").read_bytes() + boundary.PROBE).hexdigest()
    left_after = {None: -.5333333333333334, .466: -.6, .474: -.5926666666666668}
    rows = []
    for i, (name, value) in enumerate(boundary.ORDER):
        after = left_after[value] if name == boundary.ACTION else .6
        view = dict(pages[name][-2], x=.53 if value is None else .47)
        final = dict(pages[name][-1], x=round(after, 2))
        rows.append(dict(index=i, name=name, value=value, revision=fog.REVISION, clock=fog.LAB_CLOCK,
                         original="f" * 64, browser="test", entry=entry, rules=rules, virtual_ms=[360, 520, 850],
                         prefix=fog.digest(pages[name][:-1]),
                         inputs=fog.digest([fog.action_key(s) for s in plans[name].steps]),
                         original_x=8/15, x=8/15 if value is None else value, t=12, final_t=22,
                         view=view, final=final, final_x=after))
    result = asyncio.run(boundary.verify(rows, plans, pages, "test", rule))
    assert [r["reach"] for r in result["action"]] == [False, None, None]
    assert [r["shown_end"] for r in result["action"]] == [-.53, -.6, -.59]
    assert all(r["reach"] for r in result["wait"])
    rows[-2]["final"]["particles"] += 1
    with pytest.raises(ValueError, match="intervention"):
        boundary.validate(rows, plans, pages, "test", rule)
