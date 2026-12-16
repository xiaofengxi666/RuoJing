"""Local experiments on the archived, unedited cable car pair. No model calls."""
import argparse
import asyncio
import base64
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "mind-delivery-20261214"))
from replay import DEFAULT_BROWSER, ROOT, VIEWPORTS, read, save, sha, source, source_revision
from ruojing.playtesting import PlayScenario, PlayStep, game_server, perform, probe_page, run_scenario

ARCHIVE = ROOT / ".validation/rq02"
NAME = "tram1"


def trial_plan(scenario, repair):
    # After 2,1 the recorded route goes through stations 3,4,5 and restarts.
    # The separate audio plan omitted the first of these three actions.
    options = scenario.audio_check
    core, _ = scenario.audio_route()
    actions = [s for s in scenario.steps[core + 1:] if s.action in ("touch", "key")]
    key = (lambda s: s.key) if scenario.device == "desktop" else (lambda s: s.selector)
    assert core == 3 and actions[3].expect.area == "restart"
    assert [key(s) for s in options.rearm_steps[:3]] == [key(s) for s in actions[1:4]]
    assert key(actions[0]) == key(actions[1])
    if not repair:
        return scenario
    first = actions[0].model_copy(update=dict(expect=None, purpose=None, capture=False, burst=False))
    revised = scenario.model_dump()
    revised["audio_check"]["rearm_steps"].insert(0, first.model_dump())
    return PlayScenario.model_validate(revised)


async def audio(out):
    folder = ARCHIVE / "mind" / NAME
    game = source(folder, "mind", NAME)
    revision = source_revision(game)
    rows = []
    for path in sorted((game.parent / "runtime/playtests").glob("*/report.json")):
        old = read(path)
        if old["revision"] != revision or "audio_trial" not in old:
            continue
        assert not old["audio_trial"]["ok"]
        scenario = PlayScenario.model_validate(old["scenario"])
        for case in ("original", "extra_input"):
            plan = trial_plan(scenario, case == "extra_input")
            assert plan.steps == scenario.steps
            dest = out / scenario.device / case
            report = await run_scenario(str(DEFAULT_BROWSER), game, dest, plan, production=True,
                                        require_audio=True, require_performance=True, extra_pages=1,
                                        mind_loop="delivery", narrow_layout=scenario.device == "mobile")
            save(dest / "report.json", report)
            assert source_revision(game) == revision and report["ok"], report["errors"]
            assert all(c["passed"] for c in report["checks"])
            assert [s["action"] for s in report["steps"]] == [s["action"] for s in old["steps"]]
            trial = report["audio_trial"]
            inputs = [dict(purpose=s["action"]["purpose"], before=s["check"]["previous"],
                           after=s["check"]["actual"], peaks=s["runtime"]["audio_peak"])
                      for s in trial["steps"] if s["action"]["purpose"] in ("muted_core", "core")
                      and "check" in s]
            row = dict(device=plan.device, variant=case, pages=report["browser_runs"],
                       passed=trial["ok"], reason=(trial.get("issue") or {}).get("reason"),
                       inputs=inputs, main_checks=len(report["checks"]), report=sha(dest / "report.json"))
            rows.append(row)
            print(row, flush=True)
    assert len(rows) == 4
    from ruojing import playtesting
    save(out / "audio.json", dict(revision=revision, runner=sha(Path(playtesting.__file__)), rows=rows))


async def action_frames(out, arm, width, choice):
    game = source(ARCHIVE / arm / NAME, arm, NAME)
    rev = source_revision(game)
    device, height = VIEWPORTS[width]
    touch = device == "mobile"

    async def prepare(page):
        await page.send("Emulation.setDeviceMetricsOverride", dict(
            width=width, height=height, deviceScaleFactor=1, mobile=touch))
        await page.send("Emulation.setTouchEmulationEnabled", dict(enabled=touch, maxTouchPoints=1))

    with game_server(game) as origin:
        async with probe_page(str(DEFAULT_BROWSER), origin + "/index.html",
                              local_only=True, prepare=prepare) as page:
            async def press(key, selector):
                action = dict(action="touch", selector="#" + selector) if touch else dict(action="key", key=key)
                blocked = await perform(page, PlayStep(label=selector, duration_ms=55, **action))
                assert not blocked

            async def capture(name):
                # Timestamp the interval containing the capture, not an inferred animation frame.
                timing = "Math.round(performance.now() - window.__sampleAt)"
                before = await page.evaluate(timing) if name != "before" else None
                shot = await page.send("Page.captureScreenshot", {"format": "png"})
                after = await page.evaluate(timing) if name != "before" else None
                path = out / f"{arm}-{width}-{choice}-{name}.png"
                path.write_bytes(base64.b64decode(shot["data"]))
                return dict(file=path.name, sha256=sha(path), ms=[before, after])

            for _ in range(150):
                if await page.evaluate("document.readyState==='complete' && !!document.getElementById('start') "
                                       "&& window.__ruojingReady!==false && document.fonts.status==='loaded'"):
                    break
                await asyncio.sleep(.05)
            else:
                raise RuntimeError("Game did not become ready")
            await press("Enter", "start")
            await asyncio.sleep(.55)
            frames = {"before": await capture("before")}
            event = "click" if touch else "keydown"
            await page.evaluate(f"""addEventListener('{event}', e => {{
              if (e.isTrusted) window.__sampleAt = performance.now()
            }}, {{capture:true,once:true}}); true""")
            await press("Digit" + choice, "k" + choice)
            assert await page.evaluate("Number.isFinite(window.__sampleAt)")
            frames["early"] = await capture("early")
            await asyncio.sleep(max(0, (1000 - frames["early"]["ms"][1]) / 1000))
            frames["late"] = await capture("late")
            # Complete the route through public controls. Left first misses just one leaf.
            for digit in "1332":
                await press("Digit" + digit, "k" + digit)
                await asyncio.sleep(.40)
            await asyncio.sleep(.5)
            label = "收集5片" if choice == "2" else "收集4片"
            assert label in "".join((await page.evaluate("document.body.innerText")).split())
            assert not page.errors and not page.blocked and source_revision(game) == rev
            print(arm, width, choice, frames["early"]["ms"], frames["late"]["ms"], label, flush=True)
            return dict(arm=arm, revision=rev, width=width, action=choice, end=label, frames=frames)


async def frames(out):
    rows = []
    for width in (390, 1440):
        for choice in ("2", "1"):
            for arm in ("mind", "codex"):
                rows.append(await action_frames(out, arm, width, choice))
                save(out / "frames.json", rows)


async def routes(out):
    """Repeat the independent score sweep on this separate set of four high builds."""
    sys.path.insert(0, str(HERE.parent / "mind-acceptance-20261215"))
    import choices
    choices.ARCHIVE = ARCHIVE
    choices.GAMES = ("cloud2", "snow1")
    for name in choices.GAMES:
        for width in choices.WIDTHS:
            for arm in choices.ARMS:
                await choices.sweep(name, arm, width, out)
    save(out / "routes.json", choices.audit(out))


async def main():
    if not __debug__:
        raise RuntimeError("Enable assertions")
    parser = argparse.ArgumentParser()
    parser.add_argument("experiment", choices=["audio", "frames", "routes"])
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=False)
    await {"audio": audio, "frames": frames, "routes": routes}[args.experiment](args.out)


if __name__ == "__main__":
    asyncio.run(main())
