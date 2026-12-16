"""Advice for failed configured audio trials must not replace a real replay."""
import asyncio
from types import SimpleNamespace

import pytest

from ruojing import playtesting as play
from ruojing.runtime import mind_delivery


def example(device="desktop"):
    def move(button, area=None, value=None):
        step = dict(action="key", key=button) if device == "desktop" else dict(action="touch", selector="#" + button)
        if area:
            path = "score" if area in {"controls", "progress"} else "phase"
            step.update(expect=dict(area=area, path=path, value=value))
        return step

    main = [move("Enter", "start", "playing"), move("Digit2", "progress", 1),
            dict(move("Digit1", "controls", 2), purpose="core"), move("Digit3", "progress", 3),
            dict(action="wait", duration_ms=200), move("Digit3", "progress", 4), move("Digit2", "progress", 5),
            dict(action="inspect", expect=dict(area="ending", path="phase", value="won")),
            move("Enter", "restart", "playing")]
    rearm = [move("Digit3"), dict(action="wait"), move("Digit2"), move("Enter"), move("Digit2")]
    for i, step in enumerate([*main, *rearm]):
        step["label"] = f"操作 {i}"
    scenario = play.PlayScenario(name="复测", device=device, steps=main, audio_check=dict(rearm_steps=rearm))
    index, route = scenario.audio_route()

    def observed(steps):
        rows = []
        for i, s in enumerate(steps):
            row = dict(index=i, action=s.model_dump())
            if s.expect:
                row["check"] = dict(s.expect.model_dump(), passed=True, actual=s.expect.value,
                                    previous={"start": "ready", "restart": "won"}.get(s.expect.area, 0))
            if s.purpose == "muted_core":
                row["check"].update(actual=2, previous=1)
                row.update(runtime=dict(audio_peak=dict(music=0, sfx=0)))
            rows.append(row)
        return rows

    main, trial = observed(scenario.steps), observed(route.steps)
    trial[-1]["check"].update(actual=4, previous=4, passed=False)
    return scenario, main, index, trial


@pytest.mark.parametrize("device", ["mobile", "desktop"])
def test_failed_trial_locates_only_the_missing_input(tmp_path, monkeypatch, device):
    scenario, main, _, trial = example(device)
    original = scenario.model_dump()
    if device == "mobile":
        trial = trial[:-3]
        trial[-1]["error"] = "重开尚不可用"
    pages = iter([dict(ok=True, steps=main), dict(ok=False, steps=trial, errors=["重开尚不可用"])])

    async def run_page(*args, **kwargs):
        return next(pages)

    monkeypatch.setattr(play, "_run_page", run_page)
    report = asyncio.run(play.run_scenario("", tmp_path, tmp_path, scenario, production=True, require_audio=True,
                                           require_performance=False, extra_pages=1))
    check = report["audio_trial"]
    assert not check["ok"] and report["browser_runs"] == 2 and original == scenario.model_dump()
    issue = check["issue"]
    assert issue["reason"] == "input_unconfirmed" and issue["next_action"] == "replay"
    expected = dict(action="touch", selector="#Digit3") if device == "mobile" else dict(action="key", key="Digit3")
    assert issue["rearm_gap"] == dict(source_step=5, before_rearm_step=2, restart_step=8, input=expected)
    assert "rearm_steps[2]" in issue["detail"] and "Digit3" in issue["detail"]
    report.update(device=device, scenario=original)
    candidate = play.audio_recheck(scenario, report)
    assert candidate and scenario.model_dump() == original and candidate.steps == scenario.steps
    assert candidate.audio_route()[0] == scenario.audio_route()[0]
    inserted = candidate.audio_check.rearm_steps.pop(2)
    assert inserted.action == expected["action"] and not inserted.expect and not inserted.purpose
    assert not inserted.capture and not inserted.burst and not inserted.framing
    assert candidate == scenario
    assert not play.audio_recheck(scenario, dict(report, evidence_scope="choice_preview"))
    issue["reason"] = "unexpected_level"
    assert not play.audio_recheck(scenario, report)
    issue["reason"] = "input_unconfirmed"
    issue["rearm_gap"]["source_step"] = 3
    assert not play.audio_recheck(scenario, report)


def test_gap_cannot_raise_the_combined_step_limit():
    scenario, main, index, trial = example()
    while len(scenario.steps) + len(scenario.audio_route()[1].steps) < 40:
        scenario.steps.append(play.PlayStep(action="wait", label="等待"))
        main.append(dict(index=len(main), action=scenario.steps[-1].model_dump()))
    issue = dict(reason="input_unconfirmed", rearm_gap=play._rearm_gap(scenario, main, index, trial))
    report = dict(device="desktop", ok=True, steps=main, scenario=scenario.model_dump(),
                  audio_trial=dict(device="desktop", mode="configured", ok=False, issue=issue,
                                   steps=trial, source_step=index))
    with pytest.raises(ValueError, match="41 步"):
        play.audio_recheck(scenario, report)


@pytest.mark.parametrize("case", ["replay", "leak", "budget", "time", "permission"])
def test_runtime_rechecks_both_devices_once_and_keeps_the_original_reports(monkeypatch, case):
    ctx = SimpleNamespace(state=dict(game_production=dict(game_mind=True, gates=["audio", "performance"]),
                                     used_playtest_pages=9 if case == "budget" else 8))
    calls, routes, reports = [], [], {}
    agent = SimpleNamespace(ctx=ctx, max_task_seconds=22 if case == "time" else 300, _elapsed=lambda: 0,
                            _checkpoint=lambda: None)
    for device in ("mobile", "desktop"):
        route, main, index, trial = example(device)
        routes.append(route)
        gap = play._rearm_gap(route, main, index, trial)
        reports[play.scenario_key(route.model_dump())] = dict(
            id=device, device=device, steps=main, scenario=route.model_dump(), ok=True,
            audio_trial=dict(device=device, ok=False, mode="configured", source_step=index, steps=trial,
                             issue=dict(reason="input_unconfirmed", detail="漏步", rearm_gap=gap)))

    def existing(ctx, revision, route):
        return reports.get(play.scenario_key(route.model_dump()))

    async def verified(agent, route, entry):
        return entry

    async def call(agent, revision, tool, args, *, retry_id):
        if case == "permission":
            raise ValueError("权限")
        assert tool == "play_game" and retry_id == args["device"]
        assert ctx.state["mind_page_hold"] == (2 if retry_id == "mobile" else 0)
        route = play.PlayScenario.model_validate(args)
        calls.append(route)
        ctx.state["used_playtest_pages"] += 2
        first = existing(ctx, revision, routes[len(calls) - 1])
        index, audio = route.audio_route()
        rows = [dict(action=s.model_dump(), runtime=dict(target=True)) for s in audio.steps]
        for s in rows:
            purpose = s["action"]["purpose"]
            if purpose in ("muted_core", "core"):
                s["check"] = dict(passed=True, previous=1, actual=2)
                level = 1 if purpose == "core" or case == "leak" else 0
                s["runtime"]["audio_peak"] = dict(music=level, sfx=level)
        reports[play.scenario_key(route.model_dump())] = dict(
            first, id="new-" + retry_id, scenario=route.model_dump(),
            audio_trial=dict(device=route.device, mode="configured", ok=True, steps=rows, source_step=index))

    monkeypatch.setattr(mind_delivery, "_existing", existing)
    monkeypatch.setattr(mind_delivery, "_verified_report", verified)
    monkeypatch.setattr(mind_delivery, "_current", lambda *_: True)
    monkeypatch.setattr(mind_delivery, "_call", call)

    def run():
        diag = dict(routes=[mind_delivery._summary(existing(ctx, "r", route)) for route in routes], status="played")
        asyncio.run(mind_delivery._retry_audio(agent, "r", routes, diag))
        assert diag["status"] == ("played" if case == "replay" else "repair")
        return diag["routes"]

    if case == "permission":
        with pytest.raises(ValueError, match="权限"):
            run()
        assert "mind_page_hold" not in ctx.state
        return
    rows = run()
    assert "mind_page_hold" not in ctx.state
    if case in {"budget", "time"}:
        assert not calls and all(row["audio_skipped"] for row in rows)
    else:
        assert rows == run() and len(calls) == 2
        assert all(row["audio_recheck"]["ok"] is (case == "replay") for row in rows)
        assert all(("audio_replay" in row) is (case == "leak") for row in rows)
        assert all(not existing(ctx, "r", route)["audio_trial"]["ok"] for route in routes)


@pytest.mark.parametrize("case", ["missing_end", "missing_restart", "timed", "bad_target", "correct", "extra",
                                  "different", "no_change", "invalid_restart", "early_error", "failed_muted", "leak",
                                  "unmute", "restored_change", "restored_error", "no_failure"])
def test_rearm_advice_requires_a_verified_single_gap(case):
    scenario, main, index, trial = example()
    rearm = scenario.audio_check.rearm_steps
    if case == "missing_end":
        main[7]["check"]["area"] = "progress"
    if case == "missing_restart":
        main[8]["check"]["area"] = "start"
    if case == "timed":
        scenario.steps[5].at_ms = 1200
    if case == "bad_target":
        main[5]["blocked_input"] = True
    if case == "correct":
        rearm.insert(2, rearm[0])
    if case == "extra":
        rearm.extend(rearm[:3])
    if case == "different":
        rearm[0].key = "KeyA"
    if case == "no_change":
        main[5]["check"]["previous"] = 4
    if case == "invalid_restart":
        main[8]["check"]["previous"] = "paused"
    if case == "early_error":
        trial[4]["error"] = "无法操作"
    if case == "failed_muted":
        trial[3]["check"]["passed"] = False
    if case == "leak":
        trial[3]["runtime"]["audio_peak"]["music"] = .04
    if case == "unmute":
        trial[-2]["error"] = "声音按钮不可见"
    if case == "restored_change":
        trial[-1]["check"]["actual"] = 5
    if case == "restored_error":
        trial[-1]["error"] = "控件不可用"
    if case == "no_failure":
        trial[-1]["check"].update(previous=1, actual=2, passed=True)
    assert play._rearm_gap(scenario, main, index, trial) is None
