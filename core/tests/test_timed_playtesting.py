"""Regression coverage for real-time inputs. No game clock or game code is rewritten."""
import asyncio

import pytest

from ruojing import playtesting
from ruojing.playtesting import PlayScenario, PlayStep, ReplayScenario, _InputTimeline, scenario_key
from ruojing.quality_routes import _player_input
from ruojing.route_rehearsal import Rehearsal


def strike(at, **extra):
    return dict(action="key", key="Space", duration_ms=40, label="起拍" if not at else f"敲{at}", at_ms=at, **extra)


def song(*times):
    return PlayScenario(name="合拍", steps=[strike(t) for t in times])


def test_timed_input_is_optional_and_scenario_identity_includes_timing():
    a, b = song(None), song(0)
    assert "at_ms" not in a.model_dump()["steps"][0]
    assert scenario_key(a.model_dump()) == scenario_key(dict(a.model_dump(), steps=[dict(a.steps[0].model_dump(), at_ms=None)]))
    assert scenario_key(a.model_dump()) != scenario_key(b.model_dump())
    assert _player_input(a.steps[0]) != _player_input(b.steps[0])
    assert song(None, 0, 1400, 1600, None).step_budget_ms() == 190 + 1600 + 380
    assert song(0, 50, 120).step_budget_ms() == 3 * 190
    long = [strike(0), strike(60000)]
    with pytest.raises(ValueError, match="操作时长"):
        PlayScenario(name="长曲", steps=long)
    assert ReplayScenario(name="长曲", steps=long).step_budget_ms() == 60190
    with pytest.raises(ValueError, match="操作时长"):
        ReplayScenario(name="长曲", steps=[strike(0), strike(210000)])


@pytest.mark.parametrize("times", [(400,), (None, 1400), (0, 1000, 900), (0, None, 0), (0, True), (0, 1.2), (0, "30")])
def test_requires_one_real_anchor_and_integer_increasing_targets(times):
    with pytest.raises(ValueError, match="at_ms"):
        song(*times)


@pytest.mark.parametrize("change", [dict(action="wait"), dict(action="inspect"), dict(hold=["ShiftLeft"]),
                                     dict(action="touch", selector="#x", allow_blocked=True)])
def test_disallow_ambiguous_scheduled_inputs(change):
    with pytest.raises(ValueError, match="at_ms"):
        PlayStep(**dict(strike(0), **change))


def test_cannot_pass_offline_relative_timing_as_a_timed_trial():
    with pytest.raises(ValueError, match="at_ms"):
        Rehearsal(scenario=song(0, 800), seed=1, inputs={"start": ["Space"]})


def test_timed_audio_uses_next_matching_input_and_preserves_combined_budget():
    core = strike(1200, purpose="core", expect=dict(area="controls", path="hits", operator="changed"))
    scenario = PlayScenario(name="鼓点", steps=[strike(0), core, dict(strike(1700), key="Enter"),
                                               dict(strike(1850), action="click"), strike(2200)])
    index, route = scenario.audio_route()
    assert index == 1 and [s.at_ms for s in route.steps] == [0, None, 1200, None, 2200]
    assert route.steps[2].purpose == "muted_core" and route.steps[-1].purpose == "core"
    assert route.steps[-1].expect.path == "hits"
    with pytest.raises(ValueError, match="相同目标"):
        PlayScenario(name="缺拍", steps=scenario.steps[:-1]).audio_route()
    with pytest.raises(ValueError, match="合计"):
        PlayScenario(name="过长", steps=[strike(0), core, strike(30000)]).audio_route()


def test_timed_audio_toggle_shares_only_the_last_unasserted_idle_gap():
    core = strike(1500, purpose="core", expect=dict(area="controls", path="hits", operator="changed"))
    wait = dict(action="wait", label="看清时机", duration_ms=600, capture=True)
    steps = [strike(0), wait, core, strike(2700)]
    scenario = PlayScenario(name="节奏", steps=steps)
    index, replay = scenario.audio_route()
    assert index == 2 and [s.at_ms for s in replay.steps] == [0, None, 1500, None, 2700]
    assert scenario.steps[1].capture and scenario.steps[1].action == "wait"
    wait["expect"] = dict(area="controls", path="hits", value=0)
    checked = PlayScenario(name="节奏", steps=steps)
    assert checked.audio_route()[1].steps[1].expect.path == "hits"


def test_dense_beats_preserve_requested_frames_and_core_views():
    scenario = song(0, 400, 800, 1200, 1600)
    for step in scenario.steps:
        step.expect = playtesting.Expectation(area="progress", operator="changed", path="hits")
    scenario.steps[0].capture = True
    scenario.steps[2].purpose = "core"
    assert playtesting.planned_captures(scenario.steps) == {0, 2, 4}


def test_timed_aim_waits_for_real_time_after_target_resolution_and_reports_late_inputs(monkeypatch):
    now = [42.0]
    seen = []

    class Browser:
        async def evaluate(self, expression):
            now[0] += .012
            return dict(interactable=True, width=80, height=80, x=0, y=0)

        async def send(self, method, params):
            if params["type"] in {"touchStart", "keyDown", "mousePressed"}:
                seen.append((params["type"], round(1000 * (now[0] - 42.0))))

    class Clock:
        @staticmethod
        def perf_counter():
            return now[0]

    async def tick(seconds):
        assert seconds >= 0
        now[0] += seconds

    async def run():
        timeline = _InputTimeline()
        offsets = []
        for name, target in (("key", 0), ("touch", 1100), ("click", 1200), ("key", 2000)):
            args = dict(strike(target), action=name, selector="#note" if name != "key" else "")
            step = PlayStep(**args)
            entry = dict(action=step.model_dump())
            await timeline.wait(target, lead=.08)
            await playtesting.perform(Browser(), step, before_dispatch=lambda: timeline.dispatch(entry))
            offsets.append(entry["dispatch"]["late_ms"])
        return offsets

    monkeypatch.setattr(playtesting, "time", Clock)
    monkeypatch.setattr(playtesting.asyncio, "sleep", tick)
    assert asyncio.run(run()) == [0, 0, 64, 0]
    assert seen == [("keyDown", 0), ("touchStart", 1100), ("mousePressed", 1264), ("keyDown", 2000)]


def test_animation_wait_leaves_time_to_observe_before_the_next_scheduled_press(monkeypatch):
    now = [42.0]

    class Clock:
        @staticmethod
        def perf_counter():
            return now[0]

    class Browser:
        async def evaluate(self, expression):
            assert expression == playtesting.CONTROL_ANIMATING
            return True

    async def tick(seconds):
        assert 0 < seconds <= .05
        now[0] += seconds

    monkeypatch.setattr(playtesting, "time", Clock)
    monkeypatch.setattr(playtesting.asyncio, "sleep", tick)
    timeline = _InputTimeline()
    steps = song(0, 400, 933, 1167, None, 2200).steps
    assert timeline.sample_deadline(steps, 0) is None
    timeline.origin = now[0]
    assert all(timeline.sample_deadline(steps, i) is None for i in (3, 4, 5))
    cutoff = timeline.sample_deadline(steps, 2)
    now[0] += 1.05
    assert asyncio.run(playtesting.settle_controls(Browser(), sample_by=cutoff)) is None
    assert now[0] == pytest.approx(42 + 1.167 - timeline.observation_lead)
    assert asyncio.run(playtesting.settle_controls(Browser(), sample_by=cutoff)) is None
    assert now[0] == cutoff
    assert asyncio.run(playtesting.settle_controls(Browser())) is False
    assert now[0] >= cutoff + playtesting.CONTROL_SETTLE_SECONDS


@pytest.mark.parametrize("production", [True, False])
def test_browser_timed_burst_archives_four_distinct_captures_with_one_shared_still(services, tmp_path, production):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("节拍", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "index.html").write_text("""<!doctype html><p data-rj-hud style="font-size:17px">Ready</p>
        <small>tip</small><button hidden>hidden</button><button><kbd style="font-size:11px">Enter</kbd></button>
        <script>
        let presses=0;
        window.__ruojingInspect=()=>({presses});
        addEventListener("keydown", e=>{
          if(e.code!=="Space" || !e.isTrusted)return;
          document.body.style.background=++presses%2 ? "navy" : "gold";
          document.querySelector("p").textContent="Press "+presses;
        });
        </script>""", "utf8")
    scenario = PlayScenario(name="定时连拍", steps=[
        strike(0, capture=True), strike(1000, burst=True, capture=True, purpose="core",
        expect=dict(path="presses", area="controls", operator="changed"))])
    output = tmp_path / "timed"
    result = asyncio.run(playtesting.run_scenario(browser, game, output, scenario, production=production,
                                                 require_performance=False, require_audio=False))
    assert result["ok"], (result["errors"], result["checks"])
    assert [s["target_ms"] for s in result["input_timing"]] == [0, 1000]
    assert result["input_timing"][-1]["actual_ms"] >= 1000
    assert result["checks"][-1]["previous"] == 1 and result["checks"][-1]["actual"] == 2
    burst = result["burst"]
    files = [s["file"] for s in burst["sequence"]]
    assert len(files) == len(set(files)) == 4
    assert all((output / name).is_file() for name in files)
    assert files[1] == result["steps"][-1]["screenshot"]
    if production:
        assert result["browser_runs"] == 2
        assert result["capture_trial"]["aligned"]
        assert len(result["capture_trial"]["input_timing"]) == 2
        assert result["steps"][-1]["text_changed"]
        sample = result["screenshots"][0]["desktop_type"]
        assert sample["sampled"] == 1 and sample["primary"] == dict(px=17, text="Ready", id="")
        assert burst["before"]["file"] not in files
        assert burst["changed_pixel_fraction"] > .9
    else:
        assert "before" not in burst


def test_timed_press_cannot_take_credit_for_progress_before_the_input(services, tmp_path, monkeypatch):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("计时器", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "index.html").write_text("""<!doctype html><p>start</p>
        <script>
        let elapsed=0;
        window.__ruojingInspect=()=>({elapsed});
        window.nextBeat=()=>{document.querySelector("p").textContent="later";elapsed++};
        </script>""", "utf8")
    real = playtesting.perform

    async def tick_before_press(cdp, step, **options):
        # Deterministically place one independent tick between arming the probe and dispatching.
        if step.at_ms:
            await cdp.evaluate("nextBeat()")
        return await real(cdp, step, **options)

    monkeypatch.setattr(playtesting, "perform", tick_before_press)
    scenario = PlayScenario(name="迟到", steps=[strike(0), strike(600,
        expect=dict(path="elapsed", area="controls", operator="changed"))])
    report = asyncio.run(playtesting.run_scenario(browser, game, tmp_path / "tick", scenario, production=True,
                                                 require_performance=False, require_audio=False))
    assert not report["ok"] and not report["errors"]
    check = report["checks"][-1]
    assert check["previous"] == check["actual"] == 1 and not check["passed"]
    assert not report["steps"][-1]["text_changed"]


def test_timed_capture_is_independent_and_cannot_overrule_a_divergent_route(tmp_path, monkeypatch):
    scenario = song(0, 980)
    scenario.steps[1].burst = True
    scenario.seed = 17
    calls = []

    async def page(browser, game, out, route, **opts):
        shots = opts.get("capture_frames", True)
        calls.append((shots, route.seed, opts["file_hashes"]))
        return dict(ok=True, errors=[], steps=[dict(observation={"state": {"phase": "playing"}})] * 2,
                    input_timing=[dict(step=1, target_ms=980, actual_ms=990, late_ms=10)],
                    checks=[dict(step=1, path="score", passed=True, actual=2 if shots else 1)],
                    screenshots=[{"file": "capture.png"}] if shots else [])

    monkeypatch.setattr(playtesting, "_run_page", page)
    with pytest.raises(ValueError, match="定时"):
        asyncio.run(playtesting.run_scenario("", tmp_path, tmp_path, scenario, production=True, extra_pages=0))
    assert not calls
    report = asyncio.run(playtesting.run_scenario("", tmp_path, tmp_path, scenario, production=True))
    assert calls == [(False, 17, {}), (True, 17, {})]
    assert not report["ok"] and report["browser_runs"] == 2
    assert not report["capture_trial"]["aligned"] and not report["screenshots"]
    assert report["checks"][0]["actual"] == 1


def test_first_capture_difference_controls_retry_even_when_the_assertions_pass():
    from ruojing.playtest_evidence import failure_kind

    def trial(score, late_step):
        return dict(ok=True, errors=[], checks=[], screenshots=[],
                    steps=[dict(observation=dict(state=dict(phase="playing", score=s, elapsed=clock)))
                           for clock, s in enumerate([0, score, 2])],
                    input_timing=[dict(step=late_step, late_ms=180)])

    for index, kind in ((1, "capture"), (2, "gameplay")):
        inputs = trial(1, 2)
        playtesting._join_timed_pages(inputs, trial(True, index))
        assert not inputs["ok"] and inputs["capture_trial"]["first_difference"] == 1
        assert failure_kind(inputs) == kind


def test_capture_disconnect_requires_identical_observed_prefix_and_a_full_retry():
    from ruojing.playtest_evidence import effective_attempts, failure_kind

    route = song(0, 980).model_dump()
    times = [dict(step=i, target_ms=s["at_ms"], actual_ms=s["at_ms"] + 3, late_ms=3)
             for i, s in enumerate(route["steps"])]

    def play():
        return dict(ok=True, errors=[], checks=[dict(step=0, actual=1, passed=True)],
                    scenario=route, input_actions=["key", "key"], input_timing=times, screenshots=[],
                    steps=[dict(observation=dict(state=dict(score=n))) for n in (1, 2)])

    frames = play()
    frames.update(ok=False, errors=["Page.captureScreenshot：试玩浏览器连接中断（ConnectionClosedError: closed）"],
                  input_actions=["key"])
    frames["steps"][1] = {"index": 1}
    original = play()
    playtesting._join_timed_pages(original, frames)
    assert failure_kind(original) == "browser" and not original["screenshots"]
    retry = play()
    retry["screenshots"] = [{"file": "a.png"}]
    assert effective_attempts([original, retry]) == [original, retry]
    retry["capture_trial"] = dict(aligned=True, input_timing=[dict(t, actual_ms=None) for t in times])
    assert effective_attempts([original, retry]) == [original, retry]
    retry["capture_trial"] = dict(aligned=True, input_timing=times)
    assert effective_attempts([original, retry]) == [retry]

    for change in (dict(checks=[dict(step=0, actual=0, passed=False)]),
                   dict(steps=[dict(observation=dict(state=dict(score=3)))]),
                   dict(input_actions=["touch"]), dict(blocked_inputs=[dict(step=0)]),
                   dict(errors=["页面观测失败：试玩浏览器连接中断"])):
        broken = play()
        playtesting._join_timed_pages(broken, dict(frames, **change))
        assert failure_kind(broken) == "gameplay"
        assert effective_attempts([broken, retry]) == [broken, retry]


def test_timed_audio_and_capture_share_the_generated_seed(tmp_path, monkeypatch):
    route = PlayScenario(name="合拍", audio_check={}, steps=[
        strike(0), strike(1200, purpose="core", expect=dict(area="controls", path="hits", operator="changed")),
        strike(2200)])
    seen = []

    async def page(browser, game, output, scenario, **opts):
        seen.append((scenario.seed, opts.get("capture_frames", True)))
        return dict(ok=True, errors=[], checks=[], screenshots=[], steps=[{}] * len(scenario.steps))

    monkeypatch.setattr(playtesting, "_run_page", page)
    monkeypatch.setattr(playtesting, "trial_issue", lambda *_: None)
    result = asyncio.run(playtesting.run_scenario("", tmp_path, tmp_path, route, production=True))
    assert result["browser_runs"] == 3 and result["ok"] and route.seed is None
    assert seen == [(123, False), (123, True), (123, False)]
