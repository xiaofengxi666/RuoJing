import asyncio

import pytest

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.play_lab import _checked_trace
from ruojing.playtest_diagnostics import input_intervals
from ruojing.playtesting import PlayScenario, perform, run_scenario
from scripts import benchmark_play_timing as bench
from test_play_lab import REVISION, key, summary, trial


def test_event_intervals_respect_ready_and_sample_boundaries():
    frames = [2, 4, 6, 14, 24, 33]
    press = {"step": 0, "from": 0, "to": 39, "events": [["keydown", 3, 1], ["keyup", 15, 4]], "frames": frames}
    click = dict(press, step=1, events=[["click", 5, 2]])
    assert input_intervals([press, click], {0: 32, 1: 24}) == [
        dict(step=0, action="key", dispatch_ms=3, sample_ms=29, hold_ms=12, frames=4,
             held_frames=3, release_to_sample_ms=17),
        dict(step=1, action="click", dispatch_ms=5, sample_ms=19, frames=3)]
    assert not input_intervals([press, click], {1: 3})
    assert not input_intervals([dict(press, events=press["events"][:1])], {0: 20})
    assert not input_intervals([dict(press, frames=[2] * 1200)], {0: 20})
    bad = [dict(press, events=[[]]), dict(press, to=None), dict(press, frames=[float("nan")])]
    assert input_intervals([*bad, click], {0: 32, 1: 24}) == input_intervals([click], {1: 24})


def test_comparison_requires_identical_conditions_and_counts_pairs_within_mode():
    task = bench.TASKS["courier"]
    inputs = bench.digest([bench.action_key(s) for s in bench.scenario(task, task.route).steps])

    def row(run, mode, states, ms):
        steps = [dict(step=0, action="click", requested_ms=200),
                 dict(step=1, action="key", requested_ms=1900, hold_ms=ms, release_to_sample_ms=105)]
        return dict(case="courier", run=run, mode=mode, revision="v", browser="b", seed=17, inputs=inputs,
                    states=states, first_drift=None if states == "same" else 2, steps=steps)

    rows = [row(1, "original", "same", 1902), row(1, "precise", "same", 1900),
            row(2, "precise", "different", 1904), row(2, "original", "same", 1910)]
    result = bench.summarize(rows)["courier"]
    assert result["original"]["equal_pairs"] == result["precise"]["pairs"] == 1
    assert result["precise"]["equal_pairs"] == 0
    assert result["original"]["median_hold_error_ms"] == 6
    with pytest.raises(ValueError, match="incomplete"):
        bench.summarize(rows[:-1])
    with pytest.raises(ValueError, match="duplicate"):
        bench.summarize([*rows, rows[0]])
    for field in ("seed", "inputs", "browser", "revision"):
        with pytest.raises(ValueError, match="unpaired"):
            bench.summarize([*rows[:-1], dict(rows[-1], **{field: "changed"})])
    rows[0]["steps"][1]["hold_ms"] = True
    with pytest.raises(ValueError, match="timing"):
        bench.summarize(rows)


def timing(ms):
    return dict(available=True, input_intervals=[dict(step=0, action="key", hold_ms=ms, held_frames=5,
                                                     release_to_sample_ms=103.5)])


def test_prefix_drift_explains_visible_difference_without_changing_status():
    start, playing = dict(phase="ready"), dict(phase="playing", player=dict(x=3))
    keys = [key("ArrowRight"), key("ArrowLeft")]
    ref = trial(1, keys, [start, playing, dict(phase="lost")], performance=timing(91))
    alt = trial(2, [keys[0], key("ArrowUp")],
                [start, dict(playing, player={"x": 3.000001}), dict(phase="won")], performance=timing(96))
    changed = _checked_trace(alt.report, "project", REVISION, ref)
    result = summary("win", ref, changed)
    assert result.status == "unstable" and result.best_index is None
    assert result.trials[1].problem and not result.trials[1].frame_url
    note, = result.trials[1].signals
    assert "player.x" in note and "91.0 / 96.0" in note and "5 / 5" in note
    changed.report["performance"] = timing(True)
    assert "实际按住" not in summary("win", ref, changed).trials[1].signals[0]
    changed.report.pop("performance")
    assert "player.x" in summary("win", ref, changed).trials[1].signals[0]


def test_replay_drift_uses_candidate_and_preserves_hidden_state_differences():
    start, win = dict(phase="ready"), dict(phase="won")
    ref = trial(1, [key("ArrowLeft")], [start, dict(phase="lost")], performance=timing(80))
    alt = trial(2, [key("ArrowRight")], [start, win], performance=timing(92))
    repeat = trial(3, alt.scenario.steps, [start, dict(win, tail=None)], performance=timing(94))
    outcome = summary("win", ref, alt, repeat)
    assert outcome.status == "unstable"
    note = outcome.trials[-1].signals[0]
    assert "未展开" in note and "92.0 / 94.0" in note and "第 2 页候选" in note
    exact = trial(4, alt.scenario.steps, [start, win], performance=timing(115))
    assert summary("win", ref, alt, exact).status == "confirmed"


@pytest.mark.parametrize("step", [0, 1])
def test_replay_drift_on_shared_prefix_compares_to_candidate(step):
    start, moving = dict(phase="ready", flag=False), dict(phase="playing", flag=False)
    actions = [key("ArrowLeft"), key("ArrowUp")]
    ref = trial(1, [actions[0], key("ArrowDown")], [start, moving, dict(phase="lost")], performance=timing(80))
    states = [start, moving, dict(phase="won")]
    candidate = trial(2, actions, states, performance=timing(91))
    states[step] = dict(states[step], flag=0)
    repeat = trial(3, actions, states, performance=timing(96))
    checked = _checked_trace(repeat.report, "project", REVISION, ref)
    result = summary("win", ref, candidate, checked)
    assert result.status == "unstable" and checked.drift_step == step and checked.problem
    note, = result.trials[-1].signals
    assert "第 2 页候选" in note and "flag" in note
    if step:
        assert "91.0 / 96.0" in note and "帧回调" in note
    else:
        assert "初始状态" in note and "实际按住" not in note


def test_cancelled_wait_still_releases_the_trusted_key(monkeypatch):
    events = []

    class Browser:
        async def send(self, method, params):
            events.append(params["type"])

    async def cancel(seconds):
        assert seconds == .09
        raise asyncio.CancelledError()

    monkeypatch.setattr(asyncio, "sleep", cancel)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(perform(Browser(), key("Space")))
    assert events == ["keyDown", "keyUp"]


def test_precise_wait_counts_scheduling_latency_only_once(monkeypatch):
    now, waits = [20.0], []

    async def sleep(seconds):
        now[0] += seconds + .012

    async def thread(fn, deadline):
        now[0] += .004
        fn(deadline)

    monkeypatch.setattr(bench.time, "perf_counter", lambda: now[0])
    monkeypatch.setattr(bench.time, "sleep", waits.append)
    monkeypatch.setattr(bench.asyncio, "sleep", sleep)
    monkeypatch.setattr(bench.asyncio, "to_thread", thread)
    asyncio.run(bench._precise_delay(.75))
    assert waits == [pytest.approx(.024)]
    bench._sleep_until(10)
    assert len(waits) == 1


def test_lab_probe_isolated_from_game_state_synthetic_events_and_timed_runs(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html><button id="start">Start</button><script>
    let n = 0
    addEventListener("keydown", e => {
        if (e.isTrusted) { n++; window.dispatchEvent(new KeyboardEvent("keydown")) }
    })
    window.__ruojingInspect = () => ({n, isolated: window.__measureLabInputs === undefined})
    </script>""", encoding="utf-8")
    route = PlayScenario(name="计时核对", seed=17, steps=[key("Space"), dict(
        action="click", label="点击", selector="#start", duration_ms=50)])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "lab", route, lab_timing=True))
    assert report["ok"], report["errors"]
    assert report["steps"][0]["observation"]["state"] == dict(n=1, isolated=True)
    first, last = report["performance"]["input_intervals"]
    assert first["action"] == "key" and first["sample_ms"] >= first["hold_ms"] > 0
    assert first["frames"] >= first["held_frames"] >= 0
    assert last["action"] == "click" and "hold_ms" not in last
    ordinary = asyncio.run(run_scenario(browser, game, tmp_path / "ordinary", route))
    assert ordinary["ok"] and "input_intervals" not in ordinary["performance"]
    assert ordinary["steps"][0]["observation"]["state"] == report["steps"][0]["observation"]["state"]
    combo = route.model_copy(deep=True)
    combo.steps[0].hold = ["ShiftLeft"]
    combined = asyncio.run(run_scenario(browser, game, tmp_path / "combo", combo, lab_timing=True))
    assert combined["ok"] and "input_intervals" not in combined["performance"]
    route.steps[0].at_ms = 0
    timed = asyncio.run(run_scenario(browser, game, tmp_path / "timed", route, lab_timing=True))
    assert timed["ok"] and timed["input_timing"][0]["target_ms"] == 0
    assert "input_intervals" not in timed["performance"]
