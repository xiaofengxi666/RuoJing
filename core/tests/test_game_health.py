import asyncio

import pytest

from ruojing.acceptance import contract_hash, normalize_contract
from ruojing.game_health import _design_checks, game_health
from ruojing.runtime.team import Team
from test_api import client
from test_verification import project, qa_model, start


def checks(report):
    assert len({item.id for item in report.checks}) == len(report.checks)
    return {item.id: item for item in report.checks}


def verify(svc, pid):
    async def run():
        team = Team(svc)
        value = start(team, pid)
        await team.active[value["id"]]
        return value

    return asyncio.run(run())


def test_design_observations_are_advisory_deduplicated_and_exclude_research_replays():
    from test_level_transfer import lamps, trace

    _, route = lamps()
    for index, step in enumerate(route.steps[1:4]):
        route.steps[5 + index].selector = step.selector
    route.steps[7].expect = route.steps[8].expect
    del route.steps[8]
    report = trace()
    del report["steps"][7]
    report.update(id="pt_design", scenario=route.model_dump(),
                  polish=dict(rhythm=dict(kind="unchanged_inputs", step=1, end_step=3, actions=3),
                              focus=dict(kind="late_state", step=5, response_ms=310)),
                  visual_review=dict(style_check=dict(status="review", concerns=["ui"], layers=dict(ui=dict(frame="ice.png")))))
    policy = dict(decision_probe=dict(level_transfer=True), playtest_polish=True)
    rows = list(_design_checks(policy, [report, report]))
    assert len(rows) == 4 and all(row.status == "unverified" and row.next_step for row in rows)
    assert "2 关" in rows[0].detail and "操作节奏" in rows[1].title and "310 ms" in rows[2].detail and "ice.png" in rows[3].detail
    assert not list(_design_checks({}, [report]))
    assert not list(_design_checks(policy, [dict(report, evidence_scope="decision_observation")]))


def test_health_api_is_read_only_project_scoped_and_handles_empty_projects(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        store = http.app.state.services.storage
        pid = store.create_project("空白", "web", "2d")["id"]
        other = store.create_project("另一个项目", "web", "2d")["id"]
        store.write_game_file(other, "index.html", "<title>另一个项目</title>")
        url = f"/api/projects/{pid}/game-health"
        response = http.get(url)
        assert response.status_code == 200, response.text
        data = response.json()
        assert data["state"] == "unverified" and data["run_id"] is None
        assert {item["status"] for item in data["checks"]} == {"unverified"}
        assert store.list_game_files(pid) == store.list_runs(pid) == []
        assert http.get("/api/projects/prj_ffffffffffff/game-health").status_code == 404
        store.write_game_file(pid, "src/main.js", "void 0")
        assert http.get(url).json()["checks"][0]["status"] == "failed"
        assert http.get(f"/api/projects/{other}/game-health").json()["checks"][0]["status"] == "passed"


def test_health_recomputes_formal_traces_without_a_maker_card_and_retains_an_earlier_art_warning():
    from test_playtest_polish import repeated, report

    loop = repeated([1, 0, 1, 0], "abab")
    loop["visual_review_history"] = [dict(style_check=dict(concerns=["ui"], layers=dict(ui=dict(frame="frame-01.png"))))]
    loop["visual_review"] = dict(style_check=dict(status="unverified"))
    response = report()
    response["id"] = "pt_late"
    response["steps"][0]["runtime"].update(response_ms=315, target=dict(width=32, height=32))
    checks = list(_design_checks(dict(playtest_polish=True), [loop, response]))
    assert [item.id for item in checks] == ["rhythm_first", "style_first", "response_pt_late"]
    assert "frame-01.png" in checks[1].detail and "315 ms" in checks[2].detail
    assert "polish" not in loop and "polish" not in response


def test_checked_artifacts_and_limits_are_visible_without_model_calls(services, scripted_playtesting):
    svc = services(qa_model)
    pid = project(svc)
    value = verify(svc, pid)
    requests = len(svc.model.requests)
    report = game_health(svc.storage, pid)
    rows = checks(report)
    assert report.run_id == value["id"] and report.state == "passed"
    assert report.current_revision == report.checked_revision == svc.storage.game_revision(pid)
    assert all(rows[key].status == "passed" for key in ("validate", "run", "play_desktop", "play_mobile", "visual_mobile", "visual_desktop"))
    assert rows["human"].status == "unverified" and "真人" in rows["human"].detail
    assert rows["visual_desktop"].source.startswith("pt_")
    record = next(task["experience"] for task in value["tasks"] if task.get("experience"))["evidence"][0]
    folder = svc.storage.project_dir(pid) / record["directory"]
    (folder / record["screenshots"][0]["file"]).write_bytes(b"changed")
    incomplete = game_health(svc.storage, pid)
    assert incomplete.state == "incomplete"
    changed = checks(incomplete)
    assert changed["visual_desktop"].status == changed["play_desktop"].status == "unverified"
    assert changed["play_mobile"].status == "passed"
    assert len(svc.model.requests) == requests


@pytest.mark.parametrize("restore", [True, False])
def test_old_pass_does_not_survive_edits_or_identical_restore(services, scripted_playtesting, restore):
    svc = services(qa_model)
    pid = project(svc)
    value = verify(svc, pid)
    if restore:
        svc.storage.history.restore(pid, value["version_id"], svc.storage.game_revision(pid))
    else:
        svc.storage.write_game_file(pid, "index.html", "<title>新版本</title>")
    report = game_health(svc.storage, pid)
    assert report.state == "stale" and report.goal is None
    assert (report.checked_revision == report.current_revision) == restore
    rows = checks(report)
    assert {rows[key].status for key in ("validate", "run", "play_desktop", "visual_mobile")} == {"stale"}
    assert not any("pt_" in item.source for item in rows.values())


def test_new_failure_replaces_previous_pass_and_reports_reproduction(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    svc = services(qa_model)
    pid = project(svc)
    verify(svc, pid)

    async def broken(*args, **kwargs):
        result = await scripted_playtesting(*args, **kwargs)
        if result["device"] == "mobile":
            result.update(ok=False, errors=["restart failed"])
            result["checks"][-1]["passed"] = False
        return result

    monkeypatch.setattr(playtest, "run_scenario", broken)
    failure = verify(svc, pid)
    report = game_health(svc.storage, pid)
    assert report.run_id == failure["id"] and report.state == "failed"
    rows = checks(report)
    assert rows["play_mobile"].status == "failed" and rows["play_mobile"].next_step
    assert rows["visual_mobile"].status == "unverified"
    assert any("重开" in item.detail and item.status == "failed" for item in rows.values())
    svc.storage.write_game_file(pid, "index.html", "<title>已经修改</title>")
    assert not any(row.id.startswith("issue_") for row in game_health(svc.storage, pid).checks)


def test_native_engine_keeps_manual_gates_and_does_not_infer_gameplay(services):
    store = services(qa_model).storage
    pid = store.create_project("非网页", "godot", "2d")["id"]
    store.write_game_file(pid, "project.godot", "config_version=5")
    revision = store.game_revision(pid)
    contract = normalize_contract(dict(goal="检查关卡", criteria=[
        dict(id="comfort", description="真机舒适度", method="human_review", procedure="在目标设备走完整段运镜"),
        dict(id="rules", description="游戏规则", method="source_review", procedure="核对结束条件"),
    ]), "godot")
    verdict = dict(passed=False, contract_hash=contract_hash(contract), issues=[], checks={
        "run": dict(ok=False, error_code="NOT_CONFIGURED", revision=revision),
        "validate": dict(ok=False, revision=revision, log="工程解析失败"),
    }, acceptance_results=[dict(**contract["criteria"][1], status="passed", revision="old", detail="历史结论")])
    store.save_run(dict(id="run_0123456789ab", project_id=pid, prompt="验收关卡", mode="team", acceptance=contract,
                        tasks=[dict(id="final", role="qa", qa=verdict)], final_qa_id="final", delivery_revision=revision,
                        status="incomplete", created_at="2026-12-01T00:00:00+00:00", finished_at=None))
    rows = checks(game_health(store, pid))
    assert rows["browser"].status == "not_applicable" and "play_mobile" not in rows
    assert rows["criterion_comfort"].status == rows["run"].status == "unverified"
    assert rows["criterion_rules"].status == "stale" and "历史结论" not in rows["criterion_rules"].detail
    assert rows["validate"].status == "failed" and "解析失败" in rows["validate"].detail


def test_dsl_requires_current_build_before_browser_verification(services):
    store = services(qa_model).storage
    pid = store.create_project("规则", "dsl", "2d")["id"]
    store.write_game_file(pid, "game.json", "{}")
    rows = checks(game_health(store, pid))
    assert rows["files"].status == "unverified" and "网页" in rows["files"].next_step
    assert rows["play_desktop"].status == "unverified"


def test_feedback_is_counted_by_revision_without_republishing_player_text(services):
    from ruojing.iteration import FeedbackIn, save_feedback
    from test_iteration import feedback

    svc = services(qa_model)
    pid = project(svc)
    store = svc.storage
    save_feedback(store, pid, FeedbackIn(**feedback(store.game_revision(pid), observations="匿名观察原话不进草稿")))
    report = game_health(store, pid)
    row = checks(report)["human"]
    assert row.status == "unverified" and "1 条需要提示" in row.detail
    assert "匿名观察原话" not in report.model_dump_json()
    store.write_game_file(pid, "index.html", "<title>修改后</title>")
    assert "还没有" in checks(game_health(store, pid))["human"].detail
