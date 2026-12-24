import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import creator_client
from ruojing.play_lab import LabRequest, LabRun, _checked_trace, select_seed, summarize
from ruojing.play_lab_search import Trace, choose_goal, next_route, reward, seed_route
from ruojing.playtesting import Expectation, PlayScenario, PlayStep
from ruojing.world.model import world_focus, world_model
from test_playtesting import GAME

REVISION = "a" * 64
MODEL = SimpleNamespace(nodes=[], links=[])


def trial(number, steps, states, **extra):
    scenario = PlayScenario(name="自主探索 · 示例", steps=steps, seed=0)
    identity = f"pt_{number:032x}"
    report = dict(id=identity, revision=REVISION, scenario=scenario.model_dump(), device="desktop", ok=True,
                  evidence_scope="choice_preview", preview_source="play_lab",
                  report_url=f"/files/project/runtime/playtests/{identity}/report.json",
                  capture_environment=dict(width=1440, height=900, seed=0), initial=dict(state=states[0]),
                  input_actions=[step.action for step in steps if step.action != "wait"], screenshots=[{}],
                  steps=[dict(action=step.model_dump(), observation=dict(state=state))
                         for step, state in zip(steps, states[1:], strict=True)])
    report.update(extra)
    return Trace.read(report)


def key(code):
    return PlayStep(action="key", key=code, label=code, duration_ms=90)


def summary(goal, *traces):
    run = LabRun(request=LabRequest(expected_revision=REVISION), goal=goal,
                 reports=[dict(id=trace.report["id"], report_sha="a" * 64) for trace in traces])
    return summarize(run, list(traces))


@pytest.mark.parametrize("ending", [
    {"phase": "playing", "result": "win"}, {"status": "paused", "outcome": "won"},
    {"phase": "won", "result": "lost"}, {"phase": "over", "result": "win", "outcome": "lose"},
    {"phase": "playing", "status": "won"}, {"mode": "win", "screen": "lost"},
])
def test_stale_or_conflicting_results_cannot_confirm_a_win(ending):
    start = dict(phase="playing")
    first = trial(1, [key("ArrowLeft")], [start, dict(phase="lost")])
    result = summary("win", first, *(trial(i, [key("ArrowRight")], [start, ending]) for i in (2, 3)))
    assert result.status == "not_found" and result.best_index is None
    assert result.trials[1].phase not in {"won", "win"}


@pytest.mark.parametrize("change", [{"target": None}, {"target": []}, {"target": {}}])
def test_confirmation_compares_raw_states_even_when_projection_is_not_clipped(change):
    start, won = dict(phase="playing"), dict(phase="won")
    first = trial(1, [key("ArrowLeft")], [start, dict(phase="lost")])
    candidate = trial(2, [key("ArrowRight")], [start, won])
    repeat = trial(3, [key("ArrowRight")], [start, dict(won, **change)])
    assert summary("win", first, candidate, repeat).status == "unstable"
    repeat = trial(4, [key("ArrowRight")], [start, dict(won, time=2, event_seq=3)])
    assert summary("win", first, candidate, repeat).status == "confirmed"


def test_search_learns_from_a_partial_route_and_deduplicates_inputs():
    route = [key("ArrowRight")]
    fields = [dict(score=score) for score in range(4)]
    first = trial(1, route, fields[:2])
    assert choose_goal("auto", first, MODEL) == "score"
    assert reward(dict(score=True, stars=2)) == "stars"
    second = next_route([first], "score", "score", MODEL)
    assert second.steps == route * 2 and second.seed == 0
    better = trial(2, second.steps, fields[:3])
    third = next_route([first, better], "score", "score", MODEL)
    assert third.steps == route * 3
    best = trial(3, third.steps, fields)
    confirmation = trial(4, third.steps, fields)
    result = summary("score", first, better, best, confirmation)
    assert result.status == "confirmed" and result.best_index == 2 and result.trials[2].score == 3
    assert "第 2 步" in result.trials[2].discovery and "score: 1 → 2" in result.trials[2].discovery
    assert result.trials[0].discovery is None
    assert summary("score", first, better, best, trial(5, third.steps, [fields[0], fields[0], *fields[2:]])).status == "unstable"
    assert summary("score", first, better, best).status == "unstable"
    with pytest.raises(ValueError, match="重复"):
        summary("score", first, better, better)


@pytest.mark.parametrize("ending", [
    {"phase": "over", "result": "win"}, {"status": "ended", "outcome": " WIN "},
    {"result": "win"}, {"phase": "won"},
])
def test_automatic_victory_locks_recheck_the_same_observation(ending):
    from ruojing.playtesting import check_expectation, scenario_key

    expected = Expectation.victory(ending)
    restored = Expectation.model_validate(expected.model_dump())
    assert check_expectation(restored, {}, dict(state=ending))["passed"]
    assert not check_expectation(restored, {}, dict(state=dict(ending, phase="playing")))["passed"]
    assert not check_expectation(restored, {}, dict(state=dict(ending, result="lost")))["passed"]
    if len(ending) == 2:
        assert not check_expectation(restored, {}, dict(state={expected.path: expected.value}))["passed"]
    manual = Expectation(area="ending", path=expected.path, value=expected.value)
    assert "win_guard" not in manual.model_dump()
    assert scenario_key(manual.model_dump()) != scenario_key(restored.model_dump())
    assert check_expectation(manual, {}, dict(state={manual.path: manual.value}))["passed"]


def test_world_recommends_a_reward_input_only_in_a_matching_context():
    first = trial(1, [key("ArrowRight")], [dict(score=0, level=1), dict(score=1, level=2)])
    sample = SimpleNamespace(before=1, after=4, context={"level": 2})
    model = SimpleNamespace(nodes=[SimpleNamespace(id="key:Space")], links=[SimpleNamespace(
        kind="observed", target="state:score", source="key:Space", samples=[sample])])
    assert next_route([first], "score", "score", model).steps[-1].key == "Space"
    sample.context["level"] = 1
    assert next_route([first], "score", "score", model).steps[-1].key == "ArrowRight"


def test_search_continues_after_surviving_the_last_failed_input():
    right, down = key("ArrowRight"), key("ArrowDown")
    alive = [dict(phase="playing", moves=number) for number in range(4)]
    first = trial(1, [right, down], [*alive[:2], dict(phase="lost", moves=2)])
    detour = next_route([first], "win", None, MODEL)
    assert detour.steps == [right, right]
    second = trial(2, detour.steps, alive[:3])
    route = next_route([first, second], "win", None, MODEL)
    assert route.steps == [right, right, down]
    third = trial(3, route.steps, alive)
    assert next_route([first, second, third], "win", None, MODEL).steps == [right, right, down, down]


def test_search_joins_verified_steps_at_matching_states_and_rejects_conflicts():
    opening = dict(phase="playing", x=0)
    middle = dict(phase="playing", x=1, inventory=list(range(60)))
    ending = dict(phase="won", x=2)
    start = trial(1, [key("ArrowLeft")], [opening, dict(phase="lost", x=-1)])
    first = trial(2, [key("ArrowRight")], [opening, middle])
    second = trial(3, [key("Space")], [middle, ending])
    def plan(*sources):
        return [s.key for s in next_route([start], "win", None, MODEL,
                reports=[("diagnostic", item.report) for item in sources]).steps]

    expected = ["ArrowRight", "Space"]
    assert plan(first, second) == expected
    conflict = trial(4, [key("Space")], [middle, dict(phase="lost", x=2)])
    assert plan(first, second, conflict) != expected
    different = trial(5, [key("Space")], [dict(middle, inventory=[*range(59), 100]), ending])
    assert plan(first, different) != expected
    second.report["scenario"]["seed"] = 111
    assert plan(first, second) != expected
    second.report["scenario"]["seed"] = 0
    second.report["scenario"]["width"] = 992
    assert plan(first, second) != expected


def test_lab_filters_drift_incomplete_inputs_and_time_only_state():
    first = trial(1, [key("ArrowRight")], [dict(time=0, active=0), dict(time=1, active=0)])
    assert choose_goal("auto", first, MODEL) == "explore"
    assert first.signals() == ["第 1 步操作后未见字段变化"]
    same = trial(2, [key("ArrowLeft")], [dict(active=0), dict(time=20, active=0)])
    assert summary("explore", first, same).status == "not_found"
    drift = trial(3, [key("ArrowUp")], [dict(active=False), dict(active=1)])
    assert _checked_trace(drift.report, "project", REVISION, first).problem
    prefix = trial(8, [key("ArrowRight"), key("ArrowUp")], [dict(active=0), dict(active=2), dict(active=3)])
    assert "改动前" in _checked_trace(prefix.report, "project", REVISION, first).problem
    missing = trial(4, [key("ArrowUp")], [dict(active=0), dict(time=1)])
    assert missing.problem
    incomplete = trial(5, [key("ArrowUp")], [dict(active=0), dict(active=1)], blocked_requests=["missing"])
    assert summary("explore", first, incomplete).status == "unstable"
    loop = trial(6, [key("ArrowUp"), key("ArrowDown")], [dict(active=0), dict(active=True), dict(active=0)])
    assert loop.signals() == ["第 2 步回到初始状态"]
    assert summary("explore", first, loop, trial(7, loop.scenario.steps, loop.states)).status == "confirmed"
    with pytest.raises(ValueError, match="范围"):
        _checked_trace({**first.report, "evidence_scope": None}, "project", REVISION)
    with pytest.raises(ValueError, match="范围"):
        _checked_trace({**first.report, "preview_source": None}, "project", REVISION)


def test_seed_prefers_failed_route_preserves_waits_and_strips_old_checks():
    steps = [key("ArrowRight"), PlayStep(action="wait", duration_ms=345, label="等待"), key("ArrowDown")]
    steps[-1].expect = Expectation(area="ending", value="lost")
    steps[-1].capture = steps[-1].burst = True
    won, lost = [trial(number, steps, [dict(phase=value) for value in ("menu", "playing", "playing", phase)])
                 for number, phase in enumerate(("won", "lost"), 1)]
    reports = [("recorded", won.report), ("recorded", lost.report)]
    won.report["scenario"]["seed"] = 1
    request = LabRequest(expected_revision=REVISION)
    source = select_seed(reports, request)
    assert source.seed == 0 and source.steps[1].duration_ms == 345
    assert not any(step.expect or step.capture or step.burst for step in source.steps)
    assert select_seed(reports, request.model_copy(update={"route_id": won.report["id"]})).seed == 1
    assert choose_goal("auto", lost, MODEL) == "win"
    assert summary("win", won).status == "already_won"
    won.report["scenario"]["steps"] = [dict(action="wait", duration_ms=5000, label="等待")] * 5 + [steps[0].model_dump()]
    with pytest.raises(ValueError, match="20 秒"):
        seed_route(won.report)


def test_lab_requires_creator_current_revision_real_observations_and_bounded_budget(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("探索边界", "web", "2d")["id"]
        url = f"/api/projects/{pid}/play-lab"
        body = dict(expected_revision=store.game_revision(pid))
        assert client.post(url, json=body, headers={"Authorization": ""}).status_code == 401
        for invalid in [dict(budget=2), dict(budget=7), dict(goal="unknown"), dict(steps=[]), dict(route_id="other")]:
            assert client.post(url, json={**body, **invalid}).status_code == 422
        assert client.post(url, json={**body, "expected_revision": REVISION}).status_code == 409
        assert client.post(url, json=body).status_code == 400
        assert not store.baselines.list(pid)

        async def changed(context, scenario):
            store.write_game_file(pid, "index.html", "<p>编辑中</p>")
            return {}, None

        source = trial(1, [key("ArrowRight")], [dict(score=0), dict(score=1)])
        monkeypatch.setattr("ruojing.world.model.world_snapshot", lambda *_: (MODEL, [("recorded", source.report)]))
        monkeypatch.setattr("ruojing.tools.playtest.record_playtest", changed)
        assert client.post(url, json=body).status_code == 409
        assert not (store.project_dir(pid) / "runtime/last-play-lab.json").exists()


def test_real_touch_search_increases_score_and_pins_the_verified_metric(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("触控探索", "web", "2d")
        if not services.engine_for(project).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        pid = project["id"]
        base = f"/api/projects/{pid}"
        store.write_game_file(pid, "index.html", GAME.replace("RESTART", "start").replace("score>=2", "score>=4"))
        revision = store.game_revision(pid)
        events = [dict(kind="touch", selector=selector) for selector in ("#start", "#move")]
        response = client.post(base + "/playtest-baselines/record", json=dict(name="点一次", device="mobile",
                               events=events, expected_revision=revision, expect=dict(area="progress", path="score", value=1)))
        assert response.status_code == 201, response.text
        response = client.post(base + "/play-lab", json=dict(expected_revision=revision, budget=4))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "confirmed" and result["goal"] == "score" and result["seed"] == 123
        assert result["device"] == "mobile" and [item["score"] for item in result["trials"]] == [1, 2, 3, 3]
        pin = dict(expected_revision=revision, evidence_id=result["trials"][result["best_index"]]["id"])
        locked = client.post(base + "/play-lab/pin", json=pin)
        assert locked.status_code == 201, locked.text
        scenario = locked.json()["scenario"]
        assert all(step["action"] == "touch" for step in scenario["steps"])
        assert scenario["steps"][-1]["expect"]["path"] == "score" and scenario["steps"][-1]["expect"]["value"] == 3
        assert client.post(base + "/play-lab/pin", json=pin).status_code == 409


def test_split_victory_pins_a_single_observation_and_rejects_a_stale_result(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("结算与重开", "web", "2d")
        if not services.engine_for(project).browser():
            pytest.skip("需要 Chromium")
        pid = project["id"]
        base = f"/api/projects/{pid}"
        html = """<!doctype html><output>start</output><script>
let phase='playing', result='';
window.__ruojingInspect=()=>({phase,result});
addEventListener('keydown', e=>{
  if(e.repeat) return;
  phase='over'; result=e.code==='ArrowLeft'?'lose':'win';
  document.querySelector('output').textContent=result;
});
</script>"""
        store.write_game_file(pid, "index.html", html)
        revision = store.game_revision(pid)
        play = client.post(base + "/playtests", json=dict(name="向左", seed=0, steps=[key("ArrowLeft").model_dump()]))
        assert play.json()["ok"], play.text
        args = dict(expected_revision=revision, budget=3, goal="win", route_id=play.json()["id"])
        result = client.post(base + "/play-lab", json=args).json()
        assert result["status"] == "confirmed"
        pin = dict(expected_revision=revision, evidence_id=result["trials"][result["best_index"]]["id"])
        response = client.post(base + "/play-lab/pin", json=pin)
        assert response.status_code == 201, response.text
        locked = response.json()["item"]["scenario"]["steps"][-1]["expect"]
        assert locked["path"] == "result" and locked["value"] == "win" and locked["win_guard"] == {"phase": "over"}
        store.write_game_file(pid, "index.html", html.replace("phase='over'", "phase='playing'"))
        replay = client.post(base + "/playtest-regression", json=dict(expected_revision=store.game_revision(pid)))
        assert replay.status_code == 200, replay.text
        row, = replay.json()["report"]["results"]
        assert row["status"] == "failed" and row["evidence"]["checks"][0]["actual"] == "win"
        assert row["evidence"]["checks"][0]["observed_guard"] == {"phase": "playing"}
        assert "playing" in row["detail"] and "over" in row["detail"]
        hint, = client.get(base + "/play-lab/hints").json()["items"]
        assert (hint["source"], hint["check_path"], hint["id"]) == ("regression", "result", row["evidence"]["id"])


def test_real_lab_discovers_win_from_only_a_loss_rechecks_and_pins_separately(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("自主探索", "web", "2d")
        if not services.engine_for(project).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        pid = project["id"]
        base = f"/api/projects/{pid}"
        fixture = Path(__file__).resolve().parents[1] / "benchmarks/fixtures/grid"
        for path in fixture.rglob("*"):
            if path.is_file():
                store.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
        revision = store.game_revision(pid)
        events = [dict(kind="click", selector='[data-action="start"]'), dict(kind="key", code="ArrowRight"),
                  *[dict(kind="key", code="ArrowDown")] * 3]
        recorded = client.post(base + "/playtest-baselines/record", json=dict(name="绕路前", events=events, seed=0,
                               expected_revision=revision, expect=dict(area="ending", path="phase", value="lost")))
        assert recorded.status_code == 201, recorded.text
        assert len(world_model(store, pid).routes) == 1
        response = client.post(base + "/play-lab", json=dict(expected_revision=revision, budget=3))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "confirmed" and result["goal"] == "win" and result["seed"] == 0
        reference, best, replay = result["trials"]
        assert [item["phase"] for item in result["trials"]] == ["lost", "won", "won"]
        assert "第 3 步：ArrowDown → ArrowRight" in best["change"] and best["actions"] == replay["actions"]
        assert len(store.baselines.list(pid)) == 1 and not store.baselines.regression_status(pid)["report"]
        model = world_model(store, pid)
        assert model.lab.model_dump() == result and model.decision is None
        assert [item.source for item in model.routes] == ["recorded", "exploration", "exploration"]
        assert world_focus(model, "*")["exploration"]["replay"] == replay["id"]
        pin_url = base + "/play-lab/pin"
        pin = dict(expected_revision=revision, evidence_id=best["id"])
        assert client.post(pin_url, json={**pin, "evidence_id": reference["id"]}).status_code == 409
        saved = client.post(pin_url, json=pin)
        assert saved.status_code == 201, saved.text
        assert saved.json()["item"]["scenario"]["steps"][-1]["expect"]["value"] == "won"
        assert saved.json()["item"]["evidence_id"] not in {item["id"] for item in result["trials"]}
        assert len(store.baselines.list(pid)) == 2
        folder = store.project_dir(pid) / "runtime/playtests" / replay["id"]
        report = json.loads((folder / "report.json").read_bytes())
        assert report["evidence_scope"] == "choice_preview"
        (folder / report["screenshots"][0]["file"]).write_bytes(b"changed")
        damaged = world_model(store, pid)
        assert not damaged.lab and not any(item.source == "exploration" for item in damaged.routes)
        assert client.post(pin_url, json=pin).status_code == 409
        store.write_game_file(pid, "index.html", "<p>新版本</p>")
        assert any("自主探索属于旧版本" in warning for warning in world_model(store, pid).warnings)
        assert client.post(pin_url, json=pin).status_code == 409
