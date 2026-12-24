"""The trial clock is opt-in, uses trusted inputs and cannot supply delivery evidence."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.play_lab import LabPin, LabRequest, Receipt, _checked_trace, explore, load_lab, pin_exploration
from ruojing.playtesting import LAB_CLOCK, PlayScenario, _LabClock, perform, run_scenario
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.storage import FileConflictError
from ruojing.tools.playtest import PLAY_LAB_PREVIEW_KEY, record_playtest, verified_playtest_report
from scripts import benchmark_world_prediction as bench
from test_play_lab import REVISION, key, trial


def test_clock_is_private_and_cannot_mix_with_real_previews():
    with pytest.raises(ValueError):
        LabRequest(expected_revision=REVISION, virtual_clock=True)
    states = [dict(phase="run", x=0), dict(phase="run", x=1)]
    real = trial(1, [key("ArrowRight")], states)
    virtual = trial(2, [key("ArrowRight")], states)
    virtual.report["capture_environment"]["virtual_clock"] = LAB_CLOCK
    with pytest.raises(ValueError, match="时钟"):
        _checked_trace(virtual.report, "project", REVISION)
    with pytest.raises(ValueError, match="时钟"):
        _checked_trace(virtual.report, "project", REVISION, real, virtual_clock=True)
    with pytest.raises(ValueError, match="时钟"):
        _checked_trace(real.report, "project", REVISION, virtual, virtual_clock=True)
    exact = _checked_trace(virtual.report, "project", REVISION, virtual_clock=True)
    changed = trial(3, [key("ArrowRight")], [states[0], dict(states[1], x=1.000001)])
    changed.report["capture_environment"]["virtual_clock"] = LAB_CLOCK
    assert _checked_trace(changed.report, "project", REVISION, exact, virtual_clock=True).drift_step == 1


def test_clock_rejects_ordinary_delivery_and_timed_routes_before_launch(tmp_path):
    route = PlayScenario(name="边界", steps=[key("Space")], seed=0)
    ctx = SimpleNamespace(active_call_key=None, run_id=None, verification_revision=REVISION)
    with pytest.raises(ToolFailure, match="自主探索"):
        asyncio.run(record_playtest(ctx, route, lab_virtual_clock=True))
    ctx.active_call_key = PLAY_LAB_PREVIEW_KEY
    with pytest.raises(ToolFailure, match="自主探索"):
        asyncio.run(record_playtest(ctx, route, ordinary=True, lab_virtual_clock=True))
    for options in ({}, {"production": True, "lab_timing": True}):
        with pytest.raises(ValueError, match="虚拟时钟"):
            asyncio.run(run_scenario("", tmp_path, tmp_path, route, lab_virtual_clock=True, **options))
    route.steps[0].at_ms = 0
    with pytest.raises(ValueError, match="虚拟时钟"):
        asyncio.run(run_scenario("", tmp_path, tmp_path, route, lab_timing=True, lab_virtual_clock=True))


def test_incomplete_clock_advance_fails_and_releases_keys():
    events = []

    class Browser:
        async def send(self, method, params):
            events.append(params["type"])

        async def evaluate(self, expression, *, await_promise):
            assert await_promise
            return {"at": 90, "frames": 0}

    browser = Browser()
    with pytest.raises(ValueError, match="60 Hz"):
        asyncio.run(perform(browser, key("ArrowLeft"), clock=_LabClock(browser)))
    assert events == ["keyDown", "keyUp"]


def test_clock_comparison_checks_route_and_independent_signatures():
    task = bench.TASKS["coins"]
    inputs = bench.digest([bench.action_key(s) for s in bench.scenario(task, task.route).steps])
    seed = dict(browser="Edge", inputs=inputs, recorded="v", replayed="v", first_drift=None)
    check = dict(page=2, off="a", played="a", common_steps=1, prefix="a", reference="a")
    virtual = dict(case="coins", device=task.device, seed=task.seed, budget=3, revision=REVISION, clock=LAB_CLOCK,
                   seed_check=dict(seed, virtual_ms=[950, 1550]), checks=[check],
                   decisions=[dict(page=2, applied=False)], drift={}, replay=None, status="not_found")
    real = dict(virtual, clock="real", seed_check=dict(seed, recorded="r", replayed="s", first_drift=1),
                checks=[dict(check, first_drift=1, prefix="b")], drift=dict(seed=1, prefix=1))
    result = bench.compare_clocks([virtual, real])["coins/3"]
    assert result[LAB_CLOCK]["prefix"] == result[LAB_CLOCK]["seed"] == 0
    assert result["real"]["seed"] == result["real"]["prefix"] == 1
    for rows in ([real], [real, real], [virtual, dict(real, revision="changed")], [real, dict(virtual, seed_check=seed)],
                 [virtual, dict(real, drift={})], [virtual, dict(real, checks=[dict(check, first_drift=1)])]):
        with pytest.raises(ValueError):
            bench.compare_clocks(rows)


def test_browser_clock_starts_before_game_and_drives_trusted_input_and_frames(tmp_path):
    browser = WebEngine(Settings(tmp_path / "settings.json")).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html><button id="start">Start</button><script>
    const origin = performance.now(), events = [];
    let frames = 0, last = origin, gap = 0, ticks = 0, fired = false;
    setInterval(() => ticks++, 50);
    setTimeout(() => fired = true, 310);
    function frame(t) { frames++; gap = Math.max(gap, t - last); last = t; requestAnimationFrame(frame) }
    requestAnimationFrame(frame);
    for (const type of ['click', 'keydown', 'keyup']) {
      addEventListener(type, e => events.push([type, e.isTrusted, performance.now()]));
    }
    window.__ruojingInspect = () => ({
      origin, frames, gap, ticks, fired, events, date: Date.now() - Date.UTC(2026, 0, 1),
      virtual: typeof window.__rjAdvanceLabClock === 'function',
      ruleHook: typeof window.__ruojingResolveRule === 'function',
    });
    </script>""", encoding="utf-8")
    route = PlayScenario(name="时钟验证", seed=17, steps=[
        dict(action="click", selector="#start", label="开始", duration_ms=110),
        dict(action="key", key="ArrowRight", label="向右", duration_ms=750),
        dict(action="wait", label="保持", hold=["ShiftLeft"], duration_ms=50),
    ])

    def play(name, virtual):
        report = asyncio.run(run_scenario(browser, game, tmp_path / name, route,
                                          lab_timing=virtual, lab_virtual_clock=virtual))
        assert report["ok"], report["errors"]
        assert "input_intervals" not in report["performance"]
        return report

    first, repeat = play("first", True), play("repeat", True)
    assert first["capture_environment"]["virtual_clock"] == LAB_CLOCK
    assert first["initial"]["state"]["origin"] == 0
    assert first["initial"]["state"]["frames"] == 6
    assert not first["initial"]["state"]["fired"]
    assert first["steps"][0]["observation"]["state"]["fired"]
    assert [s["virtual_ms"] for s in first["steps"]] == [310, 1160, 1410]
    states = [s["observation"]["state"] for s in first["steps"]]
    assert states == [s["observation"]["state"] for s in repeat["steps"]]
    last = states[-1]
    assert last["virtual"] and not last["ruleHook"]
    assert last["date"] == 1410 and last["ticks"] == 28 and last["frames"] == 84
    assert last["gap"] == pytest.approx(1000 / 60) and last["gap"] < 50
    assert last["events"] == [["click", True, 100], ["keydown", True, 310], ["keyup", True, 1060],
                              ["keydown", True, 1160], ["keyup", True, 1310]]
    ordinary = play("real", False)
    assert not ordinary["initial"]["state"]["virtual"]
    assert "virtual_clock" not in ordinary["capture_environment"]
    assert all("virtual_ms" not in s for s in ordinary["steps"])


@pytest.mark.parametrize("name", ["courier", "coins", "fog"])
def test_fixed_route_clock_sources(tmp_path, monkeypatch, name):
    """Audit a separate page. Instrumentation never runs on a measured search page."""
    if not WebEngine(Settings(tmp_path / "settings.json")).browser():
        pytest.skip("Chromium unavailable")
    if name == "coins":
        from ruojing.engines.dsl import DSL_DIR, DslEngine
        if not DslEngine({}).compiler_cmd() or not (DSL_DIR / "dist" / "rjc.mjs").is_file():
            pytest.skip("requires a built DSL compiler")

    readings = {}
    install, sleep = _LabClock.install, _LabClock.sleep

    async def audit(clock):
        await install(clock)
        await clock.cdp.send("Page.addScriptToEvaluateOnNewDocument", {"source": """(() => {
          const counts = {audio: 0, workers: 0, frames: 0, maxGap: 0};
          for (const [name, field] of [['Worker','workers'], ['SharedWorker','workers'],
                                      ['AudioContext','audio'], ['webkitAudioContext','audio']]) {
            if (typeof window[name] !== 'function') continue;
            window[name] = new Proxy(window[name], {construct(target, args, ctor) {
              counts[field]++;
              return Reflect.construct(target, args, ctor);
            }});
          }
          let last;
          const raf = window.requestAnimationFrame;
          window.requestAnimationFrame = fn => raf(t => {
            if (t !== last) {
              if (last !== undefined) counts.maxGap = Math.max(counts.maxGap, t - last);
              last = t;
              counts.frames++;
            }
            return fn.call(window, t);
          });
          window.__clockAudit = counts;
        })()"""})

    async def read(clock, seconds):
        await sleep(clock, seconds)
        readings.update(await clock.cdp.evaluate("window.__clockAudit"))

    monkeypatch.setattr(_LabClock, "install", audit)
    monkeypatch.setattr(_LabClock, "sleep", read)

    async def run():
        async with bench.sandbox() as services:
            task = bench.TASKS[name]
            pid, revision = await bench.install(services, task)
            ctx = ToolContext(services, pid, role="playtester", verification_revision=revision,
                              active_call_key=PLAY_LAB_PREVIEW_KEY)
            summary, _ = await record_playtest(ctx, bench.scenario(task, task.route), lab_virtual_clock=True)
            receipt = Receipt.model_validate(summary)
            store = services.storage
            with pytest.raises(ValueError, match="不能用于交付"):
                verified_playtest_report(store, pid, receipt.id, receipt.report_sha)
            return bench.evidence(store, pid, (receipt,))[3]

    trace = asyncio.run(run())
    assert not trace.problem and readings["workers"] == 0
    assert readings["frames"] > 1 and readings["maxGap"] == pytest.approx(1000 / 60)
    if name == "coins":
        assert readings["maxGap"] < 50 and readings["frames"] == 93
        assert trace.states[1]["entities.0.pos.x"] == pytest.approx(3)
        assert trace.final["entities.0.pos.y"] == pytest.approx(-2)
    print("CLOCK_AUDIT", json.dumps(dict(case=name, revision=trace.report["revision"],
          browser=trace.report["performance"]["environment"]["browser"], inputs=bench.digest(trace.keys),
          states=bench.digest(trace.state_keys), **readings)))


def test_confirmed_virtual_win_cannot_be_pinned_or_enter_ordinary_history():
    async def run():
        async with bench.sandbox() as services:
            store = services.storage
            project = store.create_project("时钟隔离", "web", "2d")
            if not services.engine_for(project).browser():
                pytest.skip("Chromium unavailable")
            pid = project["id"]
            store.write_game_file(pid, "index.html", """<!doctype html><output>play</output><script>
              let phase = 'playing';
              addEventListener('keydown', e => {
                phase = e.code === 'ArrowLeft' ? 'lost' : 'won';
                document.querySelector('output').textContent = phase;
              });
              window.__ruojingInspect = () => ({phase, ticks: Math.floor(performance.now())});
            </script>""")
            revision = store.game_revision(pid)
            ctx = ToolContext(services, pid, role="playtester", verification_revision=revision,
                              active_call_key=PLAY_LAB_PREVIEW_KEY)
            route = PlayScenario(name="向左", seed=0, steps=[key("ArrowLeft")])
            seed, _ = await record_playtest(ctx, route, lab_virtual_clock=True)
            request = LabRequest(expected_revision=revision, route_id=seed["id"], goal="win", budget=3)
            result = await explore(services, pid, request, virtual_history=(Receipt.model_validate(seed),))
            assert result.status == "confirmed"
            assert load_lab(store, pid, revision, [], virtual_clock=True)[0] == result
            assert load_lab(store, pid, revision, []) == (None, [])
            assert not bench.world_snapshot(store, pid, include_lab=True)[1]
            pin = LabPin(expected_revision=revision, evidence_id=result.trials[result.best_index].id)
            with pytest.raises(FileConflictError):
                await pin_exploration(services, pid, pin)
            assert not store.baselines.regression_items(pid)

    asyncio.run(run())
