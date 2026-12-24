import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing.cohort_search import Plan, difficulty, observe, select_route, strategies
from ruojing.playtesting import PlayStep
from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools.playtest import verified_playtest_report
from ruojing.world.model import world_model
from test_canvas import creator
from test_play_lab import REVISION, key, trial
from test_playtesting import GAME


def test_strategies_keep_start_timing_device_and_one_change_per_player():
    steps = [key("Enter"), key("ArrowRight"), key("ArrowRight"), key("ArrowDown"), key("ArrowRight")]
    steps[3].duration_ms = 330
    states = [dict(phase="menu"), *[dict(phase="playing", score=score, energy=energy)
              for score, energy in [(0, 3), (1, 2), (2, 2), (2, 2)]], dict(phase="won")]
    trace = trial(1, steps, states)
    plans = {plan.role: plan for plan in strategies(trace)}
    assert set(plans) == {"novice", "explorer", "cautious", "bold"}
    for plan in plans.values():
        assert plan.route.device == "desktop" and plan.route.seed == 0
        assert [number for number, (before, after) in enumerate(zip(steps, plan.route.steps), 1) if before != after] == [plan.step]
        assert plan.route.step_budget_ms() == trace.scenario.step_budget_ms()
    assert plans["novice"].route.steps[2].key == "ArrowDown"
    assert plans["explorer"].route.steps[1].key == "ArrowLeft"
    assert plans["cautious"].route.steps[1].action == "wait"
    assert plans["bold"].route.steps[3].key == "ArrowRight" and "score" in plans["bold"].change


def test_single_action_skips_duplicate_or_empty_variants_and_preserves_seed_zero():
    steps = [key("Enter"), key("Space")]
    start = [dict(phase="menu"), dict(phase="playing")]
    lost = trial(1, steps, [*start, dict(phase="lost")], name="失败")
    won = trial(2, steps, [*start, dict(phase="won")], name="成功")
    reports = [("recorded", lost.report), ("recorded", won.report)]
    identity, route = select_route(reports, None)
    assert identity == won.report["id"] and route.seed == 0
    assert select_route(reports, lost.report["id"])[0] == lost.report["id"]
    assert [plan.role for plan in strategies(lost)] == ["novice", "bold"]
    assert strategies(lost)[1].route.steps[1].duration_ms == 180
    assert [plan.role for plan in strategies(trial(3, steps[1:], start[1:] + [dict(phase="lost")]))] == ["bold"]
    with pytest.raises(ValueError, match="连续状态"):
        select_route([("recorded", trial(4, steps[:1], start, name="仅启动").report)], None)
    idle = trial(5, [key("ArrowDown")], [dict(phase="idle", row=0), dict(phase="idle", row=1)])
    assert [plan.role for plan in strategies(idle)] == ["explorer", "bold"]


def test_curve_counts_actual_arrivals_ignores_waits_and_excludes_drift_and_blocked_actions():
    steps = [key("KeyA"), PlayStep(action="wait", label="停手"), key("KeyD"), key("Space")]
    states = [dict(pos=number) for number in (0, 1, 1, 0, 0)]
    control = trial(1, steps, states)
    changed = [*steps[:2], key("KeyS"), steps[-1]]
    plan = Plan("explorer", control.scenario.model_copy(update={"steps": changed}), "绕行", 3)
    reference = observe(Plan("reference", control.scenario), control)
    opened = observe(plan, trial(2, changed, states), control)
    assert opened.outcome == "open" and opened.events == {3: "loop", 4: "idle"}
    lost = observe(plan, trial(3, changed, [*states[:3], dict(phase="lost"), dict(phase="won")]), control)
    assert lost.outcome == "lost" and len(lost.actions) == 3
    drift = observe(plan, trial(4, changed, [states[0], dict(pos=9), *states[2:]]), control)
    blocked = observe(plan, trial(5, changed, states, blocked_inputs=[{}]), control)
    missing = observe(plan, trial(6, changed, [*states[:-1], dict(time=4)]), control)
    assert "第 1 步" in drift.problem and "连续" in missing.problem
    assert all(item.outcome == "excluded" and not item.events for item in (drift, blocked, missing))
    curve, peak, advice = difficulty([reference, opened, lost, drift, blocked, missing])
    assert [point.reached for point in curve] == [2, 2, 2, 1]
    assert peak == 3 and curve[2].loop == curve[2].lost == curve[3].idle == 1 and "2 局到达" in advice
    assert "原路参照也未通关" in advice
    assert "改动前" in difficulty([opened.model_copy(update={"changed_step": 4})])[2]
    assert difficulty([reference, blocked])[:2] == ([], None)


def test_cohort_requires_verified_source_creator_fixed_revision_and_small_budget(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("群体边界", "web", "2d")["id"]
    url = f"/api/projects/{pid}/player-cohort"
    revision = store.game_revision(pid)
    body = dict(expected_revision=revision)
    assert creator.get(url, headers={"Authorization": ""}).status_code == 401
    assert creator.post(url, json=body, headers={"Authorization": ""}).status_code == 401
    for invalid in [dict(rounds=0), dict(rounds=3), dict(rounds=True), dict(members=[]), dict(route_id="other")]:
        assert creator.post(url, json={**body, **invalid}).status_code == 422
    assert creator.post(url, json=dict(expected_revision=REVISION)).status_code == 409
    assert creator.post(url, json=body).status_code == 400
    source = trial(1, [key("ArrowRight")], [dict(score=0), dict(score=1)], name="起点")
    monkeypatch.setattr("ruojing.player_cohort.world_snapshot", lambda *args, **kwargs:
                        (SimpleNamespace(revision=revision), [("recorded", source.report)]))

    async def changed(context, scenario):
        store.write_game_file(pid, "index.html", "<p>编辑中</p>")
        return {}, None

    monkeypatch.setattr("ruojing.tools.playtest.record_playtest", changed)
    assert creator.post(url, json={**body, "route_id": "pt_" + "f" * 32}).status_code == 400
    assert creator.post(url, json=body).status_code == 409
    assert creator.get(url).json() is None


def test_mobile_cohort_skips_duplicate_plans_and_wraps_seed_without_inventing_failures(creator):
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("触控群体", "web", "2d")
    if not services.engine_for(project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    pid = project["id"]
    store.write_game_file(pid, "index.html", GAME.replace("RESTART", "start"))
    revision = store.game_revision(pid)
    base = f"/api/projects/{pid}"
    events = [dict(kind="touch", selector=selector) for selector in ("#start", "#move")]
    maximum = 2**32 - 1
    recorded = creator.post(base + "/playtest-baselines/record", json=dict(name="触控一步", events=events,
        device="mobile", seed=maximum, expected_revision=revision, expect=dict(area="progress", path="score", value=1)))
    assert recorded.status_code == 201, recorded.text
    response = creator.post(base + "/player-cohort", json=dict(expected_revision=revision, rounds=2))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["device"] == "mobile" and len(result["warnings"]) == 2
    assert [(item["seed"], item["role"], item["score"]) for item in result["members"]] == [
        (maximum, "reference", 1), (maximum, "novice", 0), (0, "reference", 1), (0, "novice", 0)]
    assert all(item["outcome"] == "open" and not item["events"] for item in result["members"])
    assert result["hotspot"] is None and "延长" in result["advice"]
    assert creator.get(base + "/player-cohort").json() == result


def test_real_cohort_pairs_seeds_stops_at_loss_rederives_and_never_enters_delivery(creator):
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("群体绕路", "web", "2d")
    if not services.engine_for(project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    pid = project["id"]
    base = f"/api/projects/{pid}"
    fixture = Path(__file__).resolve().parents[1] / "benchmarks/fixtures/grid"
    for path in fixture.rglob("*"):
        if path.is_file():
            store.write_game_bytes(pid, path.relative_to(fixture).as_posix(), path.read_bytes())
    revision = store.game_revision(pid)
    events = [dict(kind="click", selector='[data-action="start"]'),
              *[dict(kind="key", code=code) for code in ("ArrowRight", "ArrowRight", "ArrowDown", "ArrowDown")]]
    recorded = creator.post(base + "/playtest-baselines/record", json=dict(name="绕过障碍", events=events, seed=0,
        expected_revision=revision, expect=dict(area="ending", path="phase", value="won")))
    assert recorded.status_code == 201, recorded.text
    original = world_model(store, pid).routes
    baselines = store.baselines.list(pid)
    url = base + "/player-cohort"
    response = creator.post(url, json=dict(expected_revision=revision, rounds=2, route_id=original[0].id))
    assert response.status_code == 200, response.text
    result = response.json()
    members = result["members"]
    assert [item["seed"] for item in members] == [0] * 5 + [1] * 5
    assert [item["outcome"] for item in members] == ["won", "lost", "lost", "open", "open"] * 2
    assert len(members[1]["actions"]) == 3 and members[1]["events"] == {"3": "lost"}
    assert all(item["frame_url"] for item in members)
    assert result["hotspot"] == 4
    assert "探路型从第 2 步" in result["advice"]
    assert result["curve"][3] == dict(step=4, reached=6, lost=2, idle=2, won=0, loop=0)
    assert creator.get(url).json() == result
    assert store.game_revision(pid) == revision and world_model(store, pid).routes == original
    assert store.baselines.list(pid) == baselines and not store.history.list(pid)
    context = ToolContext(services, pid, role="designer")
    ok, output = asyncio.run(registry.call(context, "read_project", {"world_focus": "*"}, ["read_project"]))
    assert ok, output.text
    focus = json.loads(output.text)["world_model"]["player_cohort"]
    assert focus["scope"] == "choice_preview" and focus["hotspot"] == 4 and len(focus["trials"]) == 10
    assert [point["step"] for point in focus["signals"]] == [2, 3, 4]
    runtime = store.project_dir(pid) / "runtime"
    path = runtime / "last-player-cohort.json"
    saved = path.read_bytes()
    run = json.loads(saved)
    assert set(run) == {"request", "group", "reports"}
    receipt = run["reports"][1]
    with pytest.raises(ValueError, match="交付"):
        verified_playtest_report(store, pid, receipt["id"], receipt["report_sha"])
    for reports in (run["reports"][:-1], [run["reports"][0], *run["reports"][:9]], list(reversed(run["reports"]))):
        path.write_text(json.dumps({**run, "reports": reports}), encoding="utf-8")
        assert creator.get(url).status_code == 409
    path.write_bytes(saved)
    folder = runtime / "playtests" / receipt["id"]
    report = json.loads((folder / "report.json").read_bytes())
    assert report["early_ending"] == dict(index=2, planned_steps=5, phase="lost")
    (folder / report["screenshots"][0]["file"]).write_bytes(b"changed")
    assert creator.get(url).status_code == 409
    store.write_game_file(pid, "index.html", "<p>新版</p>")
    assert creator.get(url).json() is None
