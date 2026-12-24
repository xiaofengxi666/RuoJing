"""Budget, order seed and post-search bucket checks for the local benchmark."""
from copy import deepcopy
import json

import pytest

from ruojing.playtesting import LAB_CLOCK
from ruojing.world.prediction import _lookup_log, _one_step
from scripts import benchmark_coordinate_buckets as buckets
from scripts import benchmark_world_prediction as bench
from test_dsl_headless_bots import HEALTHY
from test_play_lab import key, trial


def test_new_levels_use_distinct_layouts_and_config_seeds_without_changing_the_default():
    assert bench.DEFAULT_CASES == ("ice", "touch", "courier", "coins", "fog")
    levels = list(bench.EXPANDED.values())
    sources = {bench.coin_source(HEALTHY, t.coins) for t in levels if t.coins}
    assert len(sources) == 4 and HEALTHY not in sources and bench.coin_source(HEALTHY, ()) == HEALTHY
    assert {t.order_seed for t in levels if not t.coins} == {i * 2**30 for i in range(4)}
    two = bench.EXPANDED["coins-two"]
    assert 'when score >= 2' in bench.coin_source(HEALTHY, two.coins)
    assert not bench.target(two, dict(phase="over", result="win", states=dict(score=1)))
    assert bench.target(two, dict(phase="over", result="win", states=dict(score=2)))
    with pytest.raises(ValueError, match="fixture"):
        bench.coin_source("changed", two.coins)


def expanded_pair(budget, name="coins-continue"):
    task = bench.EXPANDED[name]
    start = bench.scenario(task, task.route).steps
    keys = [bench.action_key(s) for s in start]
    winner = keys * 2 if task.coins else [*keys[:-1], bench.action_key(key("ArrowUp"))]
    played = bench.digest(winner)
    seed = dict(inputs=bench.digest(keys), recorded="s", replayed="s", first_drift=None,
                virtual_ms=[550] if task.coins else [400, 3300, 6800], browser="browser")
    inputs = bench.digest([keys, winner, winner])
    progress = dict(scores=[0, 1, 1]) if task.coins else dict(delivered=[2, 3, 3], stops=list("abcde"))
    runs = {m: dict(mode=m, seed_check=seed, success=True, pages=3, ms=7, inputs=inputs, states="b", problems=0,
                    history="h", status="confirmed", replay=True, best_page=2, decisions=[], lookups={}, drift={},
                    common_steps=[1 if task.coins else 2], winning_steps=list(map(json.loads, winner)),
                    **progress) for m in bench.MODES}
    runs["shadow"]["checks"] = [dict(page=2, off=played, played=played, prefix="s", reference="s",
                                     common_steps=runs["shadow"]["common_steps"][0])]
    runs["shadow"]["decisions"] = [dict(page=2, applied=False, proposed=1, strategy="fallback",
                                        candidate_key=played[:16])]
    return dict(case=name, device=task.device, seed=task.seed, goal="win", clock=LAB_CLOCK,
                revision="v", budget=budget, level=bench.level_spec(task), runs=runs)


def test_wins_deduplicate_over_budgets_and_keep_the_full_input():
    first, second = expanded_pair(3), expanded_pair(5)
    assert bench.summarize([first, second])["modes"]["rank"]["successes"] == 2
    routes = bench.winning_routes([first, second])
    assert len(routes) == 1
    second["runs"]["rank"]["winning_steps"][1]["duration_ms"] = 351
    assert len(bench.winning_routes([first, second])) == 2
    with pytest.raises(ValueError, match="changed"):
        bench.summarize([first, dict(expanded_pair(5), revision="other")])
    first["runs"]["rank"]["scores"][-1] = 0
    with pytest.raises(ValueError, match="required"):
        bench.summarize([first])


def test_wall_time_replay_checks_the_real_goal_and_every_distinct_input():
    pairs = [expanded_pair(3)]
    ((name, inputs), (_, revision, browser, sources)), = bench.winning_routes(pairs).items()
    final = dict(phase="over", result="win", states=dict(score=1))
    row = dict(case=name, inputs=inputs, clock="real", seed=0, states="r", device="desktop", browser=browser,
               revision=revision, sources=sources, final=final, target=True)
    assert bench.real_summary(pairs, [row]) == {"routes": 1, "passed": 1}
    for invalid in ([], [row, row], [dict(row, clock=LAB_CLOCK)], [dict(row, final=dict(final, result="lose"))]):
        with pytest.raises(ValueError):
            bench.real_summary(pairs, invalid)
    pairs[0]["runs"]["rank"]["inputs"] = "changed"
    with pytest.raises(ValueError, match="winning inputs"):
        bench.summarize(pairs)


def test_saved_courier_orders_and_inputs_must_match_the_original_search():
    pair = expanded_pair(5, "courier-0")
    assert bench.summarize([pair])["modes"]["rank"]["successes"] == 1
    ((name, inputs), (_, revision, browser, sources)), = bench.winning_routes([pair]).items()
    final = dict(phase="won", goal=3, delivered=3, activeStops=list("abcde"))
    row = dict(case=name, inputs=inputs, clock="real", seed=17, states="r", device="desktop", browser=browser,
               revision=revision, sources=sources, final=final, target=True)
    assert bench.real_summary([pair], [row])["passed"] == 1
    with pytest.raises(ValueError, match="real-time"):
        bench.real_summary([pair], [dict(row, final=dict(final, activeStops=list("abcdx")))])
    shadow = pair["runs"]["shadow"]
    shadow["checks"][0].update(off="wrong", played="wrong")
    with pytest.raises(ValueError, match="shadow page"):
        bench.summarize([pair])
    shadow["checks"][0].update(off=inputs, played=inputs, prefix="different")
    with pytest.raises(ValueError, match="prefix"):
        bench.summarize([pair])


def state(x, z=1.2, *, held=None, **fields):
    return bench.signature([dict(x=x, z=z, tx=-.6, particles=1, **fields), held or {}])


def pos(*args, **kwargs):
    return buckets.position(state(*args, **kwargs))


def test_lane_and_distance_bins_respect_negative_boundaries_and_exact_other_fields():
    same = buckets.same_cell
    assert same(pos(-.6), pos(-.31), (30, None))
    assert not same(pos(-.31), pos(-.3), (30, None))
    assert not same(pos(-.01), pos(0), (60, None))
    assert same(pos(.12, .9), pos(.12, 1.1), (None, 3))
    assert not same(pos(.12, .9), pos(.12, 1.2), (None, 3))
    assert not same(pos(.12, .9), pos(.13, 1.1), (None, 3))
    assert same(pos(.12, .9), pos(.13, 1.1), (30, 15))
    assert not same(pos(.12), pos(.13, held={"time": 1}), (30, 15))
    assert not same(pos(.12, inventory=[1]), pos(.13, inventory=[True]), (30, 15))
    for bad in [True, None, "0", .123, -1.01]:
        with pytest.raises(ValueError):
            pos(bad)


def test_distinct_routes_and_strict_successors_are_both_required():
    hit = dict(report=0, route="first", before=pos(.2), after=pos(.4))
    q = dict(start=pos(.15), matches=[hit, dict(hit, report=1)], actual=[pos(.4)])
    widths = (30, None)
    counts = buckets.count_query(q, widths)
    assert counts["multiple_reports"] and not counts["multiple_routes"] and not counts["supported"]
    q["matches"][1]["route"] = "second"
    assert buckets.count_query(q, widths)["supported_exact"] == 1
    q["actual"] = [pos(.41)]
    counts = buckets.count_query(q, widths)
    assert counts["supported_checked"] == 1 and not counts["supported_exact"]
    q["matches"][1]["after"] = pos(.41)
    counts = buckets.count_query(q, widths)
    assert counts["conflict"] and not counts["supported"] and not counts["nonspatial_conflict"]
    q["matches"][1]["after"] = pos(.4, extra=1)
    assert buckets.count_query(q, widths)["nonspatial_conflict"] == 1


def test_collector_does_not_add_the_played_result_or_cross_timing_and_state_boundaries():
    start = dict(phase="run", x=.1, z=1.2, tx=-.6, particles=1)
    left, right = key("ArrowLeft"), key("ArrowRight")
    ref = trial(1, [left], [start, dict(start, x=.2)])
    played = trial(2, [right], [start, dict(start, x=.42)])
    past = trial(3, [right], [dict(start, x=.2), dict(start, x=.41)])
    other = trial(4, [right], [dict(start, x=.2, particles=2), dict(start, x=.41)])
    later = trial(5, [right.model_copy(update={"duration_ms": 91})], [dict(start, x=.2), start])
    for t in (ref, played, past, other, later):
        t.report["capture_environment"]["virtual_clock"] = LAB_CLOCK
    reports = [("exploration", t.report) for t in (past, other, later)]
    args = ([played.scenario, played.scenario], [ref], reports, "explore", None)
    baseline = _one_step(*args)
    log = []
    token = _lookup_log.set(log)
    try:
        assert _one_step(*args) == baseline
    finally:
        _lookup_log.reset(token)
    before = deepcopy(log)
    row = dict(mode="shadow")
    buckets.collect(buckets.ROUTES["fog"], log, [ref, played], reports, row)
    assert log == before and _one_step(*args) == baseline and _lookup_log.get() is None
    query, = row["queries"]
    match, = query["matches"]
    assert match["report"] == 0 and match["after"]["x"] == .41
    assert query["actual"][0]["x"] == .42
    assert not buckets.count_query(query, (30, None))["exact"]
    with pytest.raises(ValueError, match="shadow"):
        buckets.collect(buckets.ROUTES["fog"], log, [ref, played], reports, dict(mode="rank"))


def test_coordinate_summary_rejects_future_sources_and_counts_conflicts_without_pooling_pages():
    task = bench.TASKS["fog"]
    inputs = bench.digest([bench.action_key(s) for s in bench.scenario(task, task.route).steps])
    seed = dict(browser="browser", recorded="s", replayed="s", first_drift=None, inputs=inputs, virtual_ms=[310, 710])
    query = dict(page=2, action=json.loads(bench.action_key(key("ArrowLeft"))), start=pos(.1), actual=[],
                 matches=[dict(report=0, route="r1", before=pos(.2), after=pos(.3)),
                          dict(report=1, route="r2", before=pos(.22), after=pos(.31))])
    check = dict(page=2, off="a", played="a", prefix="x", reference="x", common_steps=1)
    run = dict(seed_check=seed, checks=[check], queries=[query], mode="shadow", problems=0, drift={}, pages=2,
               decisions=[dict(page=2, applied=False)], replay=None, lookups=dict(coordinates_multiple=1))
    row = dict(case="fog", revision="version", clock=LAB_CLOCK, seed=17, device="desktop", budget=6, run=run)
    assert buckets.summarize([row])["totals"]["x30"]["conflict"] == 1
    for invalid in ([row, row], [dict(row, seed=18)], [dict(row, run=dict(run, lookups={}))],
                    [dict(row, run=dict(run, queries=[query, query]))]):
        with pytest.raises(ValueError):
            buckets.summarize(invalid)
    query["matches"][0]["report"] = 4
    with pytest.raises(ValueError, match="ineligible"):
        buckets.summarize([row])
