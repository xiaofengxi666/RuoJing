"""Temporal coverage is observational. Preserve checks, input order and the 4-frame budget."""
import asyncio
from types import SimpleNamespace

import pytest

from ruojing.mind_motion import _plan, capture_tail, idle_window
from ruojing.playtesting import PlayScenario, run_scenario


def test_sampling_uses_only_a_plausibly_related_finite_clock():
    # A small HUD pulse, an old animation and a long background effect
    # cannot override the transition associated with this press.
    clocks = [[100, 340], [800, 1100], [200, 820], [1, 9999]]
    assert _plan(clocks, 300, 1050) == ("animation", [690, 980])
    for unusable in ([], {}, [[True, 750]], [["1", 800]], [[-1, 900]], [[900, 820]], [[10, None]]):
        assert _plan(unusable, 300, 1050) == ("wait", [630, 976])
    assert _plan([[100, 820]], 220, 400)[0] == "wait"
    assert _plan([], 300, 5000)[1][-1] < 2400


@pytest.mark.parametrize("updates,reload", [
    (dict(action="inspect"), None), (dict(action="touch"), None),
    (dict(hold=["KeyA"]), None), (dict(duration_ms=399), None),
    (dict(at_ms=0), None), ({}, "settle"),
])
def test_no_delayed_samples_across_input_reload_or_short_wait(updates, reload):
    step = dict(action="wait", label="settle", duration_ms=850, at_ms=None, hold=[])
    assert idle_window([None, SimpleNamespace(**step)], 0, None)
    assert not idle_window([None], 0, None)
    assert not idle_window([None, SimpleNamespace(**{**step, **updates})], 0, reload)


def test_missing_clock_or_delayed_exposure_is_never_certified(monkeypatch):
    class Clock:
        seconds = .2
        def monotonic(self):
            return self.seconds
        async def sleep(self, seconds):
            self.seconds += seconds

    class Page:
        async def evaluate(self, _):
            raise ValueError("unavailable")

    async def trial(late, wait=1000):
        clock = Clock()
        monkeypatch.setattr("ruojing.mind_motion.time", clock)
        monkeypatch.setattr("ruojing.mind_motion.asyncio", clock)
        frames = [dict(elapsed_ms=0)]
        async def capture(number):
            if late and number == 3:
                clock.seconds += late
            return dict(elapsed_ms=round(clock.seconds * 1000))
        info = await capture_tail(Page(), frames, wait, 0., capture)
        assert info["source"] == "wait" and len(frames) == 4
        assert info["coverage"] == ("missed" if late else "estimated")
        return info["samples_ms"]

    assert asyncio.run(trial(0)) == [0, 200, 600, 930]
    assert asyncio.run(trial(.18)) == [0, 200, 780, 930]
    # Within tolerance of both targets, but the last two exposures coincide.
    assert asyncio.run(trial(.08, 400)) == [0, 200, 320, 372]


@pytest.mark.parametrize("enabled,loop,timed,wait", [
    (True, "delivery", False, True), (False, "delivery", False, True),
    (True, None, False, True), (True, "delivery", True, True), (True, "delivery", False, False),
])
def test_real_transition_and_opt_out(services, tmp_path, enabled, loop, timed, wait):
    from PIL import Image
    svc = services(None)
    project = svc.storage.create_project("转场", "web", "2d")
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("No Chromium")
    svc.storage.write_game_file(project["id"], "index.html", """<!doctype html>
        <style>body{background:white}</style><button id="stage">Go</button>
        <script>
          let phase='ready';
          window.__ruojingInspect=()=>({phase});
          document.onkeydown=()=>{
            phase='playing';
            stage.animate([{opacity:1},{opacity:.4}],{duration:1100});
            document.body.style.background='blue';
            setTimeout(()=>document.body.style.background='red',550);
            setTimeout(()=>document.body.style.background='green',1100);
          };
        </script>""")
    action = dict(action="key", key="Digit1", purpose="core", duration_ms=50, label="开始", burst=True,
                  expect=dict(source="state", area="controls", path="phase", value="playing", operator="equals"))
    if timed:
        action.update(at_ms=0)
    steps = [action, dict(action="wait", duration_ms=1250, label="收尾")] if wait else [action]
    scenario = PlayScenario(name="交接", steps=steps)
    folder = tmp_path / "frames"
    report = asyncio.run(run_scenario(browser, svc.storage.game_dir(project["id"]), folder, scenario,
        production=True, extra_pages=0, split_timing=False, require_performance=False, require_audio=False,
        mind_loop=loop, mind_motion=enabled))
    assert report["ok"], report["errors"]
    assert report.get("browser_runs", 1) == 1 and report["checks"][0]["passed"]
    frames = report["burst"]["sequence"]
    assert len(frames) == 4 and len(report["steps"]) == len(steps)
    if not enabled or not loop or timed:
        assert "motion_sampling" not in report
    elif not wait:
        assert report["motion_sampling"]["coverage"] == "missed"
    else:
        timing = report["motion_sampling"]
        assert timing["source"] == "animation" and timing["step_index"] == 0
        assert timing["samples_ms"] == [f["elapsed_ms"] - frames[0]["elapsed_ms"] for f in frames]
        for frame, color in zip(frames[2:], [(255, 0, 0), (0, 128, 0)]):
            with Image.open(folder / frame["file"]) as png:
                assert png.convert("RGB").getpixel((80, 80)) == color
