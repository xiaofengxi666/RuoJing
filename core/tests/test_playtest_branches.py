import json

import pytest

from conftest import creator_client
from ruojing.playtesting import Expectation, check_expectation
from ruojing.playtest_branches import BranchComparisonIn, _compare, _trace, branch_scenarios, recheck_branch_pair
from ruojing.project_baselines import freeze_recorded_trace
from ruojing.web_artifact import DSL_ENTRY
from test_playtesting import GAME


def comparison(revision="a" * 64):
    return dict(expected_revision=revision, seed=0, fork_index=1, events=[
        dict(kind="click", selector="#start", t=100),
        dict(kind="key", code="ArrowRight", t=1000, duration_ms=100, state={"score": 9000}),
        dict(kind="key", code="ArrowRight", t=1200),
    ], replacement=dict(kind="key", code="ArrowLeft", t=5555, duration_ms=2000))


def test_branches_align_user_inputs_across_compressed_waits_and_preserve_the_tail():
    body = BranchComparisonIn(**comparison())
    (original, alternate), positions = branch_scenarios(body, "dsl")
    assert positions == [0, 2, 3]
    assert original.entry == alternate.entry == DSL_ENTRY and original.seed == alternate.seed == 0
    assert original.steps[:2] == alternate.steps[:2] and original.steps[1].duration_ms == 750
    assert alternate.steps[2].key == "ArrowLeft" and alternate.steps[2].duration_ms == 100
    assert original.steps[3:] == alternate.steps[3:]
    assert original.steps[2].key == body.events[1].code == "ArrowRight"
    assert all(not step.expect for step in original.steps + alternate.steps)
    with pytest.raises(ValueError, match="只替换一次"):
        recheck_branch_pair(dict(scenario=original.model_dump()), dict(scenario=original.model_dump()))
    alternate.seed = 1
    with pytest.raises(ValueError, match="回放条件不一致"):
        recheck_branch_pair(dict(scenario=original.model_dump()), dict(scenario=alternate.model_dump()))


def test_long_recordings_cannot_silently_lock_an_earlier_step():
    events = [dict(kind="key", code="KeyA", t=index * 100) for index in range(41)]
    with pytest.raises(ValueError, match="40 步"):
        freeze_recorded_trace("超长路线", "desktop", events, final_state={"phase": "playing"})
    with pytest.raises(ValueError, match="40 步"):
        branch_scenarios(BranchComparisonIn(**{**comparison(), "events": events}), "web")


def test_dsl_clock_is_not_a_gameplay_change_and_entity_paths_are_replayable():
    def report(clock, position):
        return dict(initial=dict(state={"time": clock, "phase": "playing"}), scenario={"entry": DSL_ENTRY},
                    steps=[dict(observation=dict(state={"time": clock + 1, "entities": [{"pos": {"x": position}}]}))],
                    screenshots=[], report_url="/report")

    pair = [report(1, 3), report(2, -4)]
    traces = [_trace(item, [0], 0) for item in pair]
    assert _compare(pair, traces, 0, 0)[:2] == ("changed", 0)
    assert traces[0]["steps"][0]["fields"] == {"entities.0.pos.x": 3}
    observation = pair[0]["steps"][0]["observation"]
    for index in ("0", "1", "-1", "missing"):
        expect = Expectation(area="progress", path=f"entities.{index}.pos.x", value=3)
        assert check_expectation(expect, {}, observation)["passed"] == (index == "0")


def test_comparison_distinguishes_false_from_zero_and_refuses_drift_before_the_fork():
    def report(start, last):
        return dict(initial=dict(state={"score": 0}), steps=[dict(observation=dict(state={"score": value}))
                    for value in (start, last)], screenshots=[], report_url="/report")

    def result(left, right):
        return _compare([left, right], [_trace(item, [0, 1], 1) for item in (left, right)], 1, 1)

    assert result(report(0, 1), report(0, 1))[:2] == ("matched", None)
    assert result(report(0, False), report(0, 0))[:2] == ("changed", 1)
    assert result(report(1, 0), report(0, 1))[:2] == ("unverified", None)
    assert result(report(0, None), report(0, None))[:2] == ("unverified", None)
    discontinuous = report(0, 1)
    discontinuous["steps"][1]["reloaded"] = True
    assert "重新加载" in result(discontinuous, report(0, 2))[2]
    assert "未稳定" in result(dict(report(0, 1), control_settle_timeouts=1), report(0, 2))[2]
    pair = [report(1, None), report(2, 3)]
    traces = [_trace(item, [0, 1], 0) for item in pair]
    assert _compare(pair, traces, 0, 0)[:2] == ("unverified", None)
    text_only = dict(initial=dict(text="标题"), steps=[dict(observation=dict(text="开始")),
                     dict(observation=dict(text="结束"))], screenshots=[], report_url="/report")
    assert result(text_only, text_only)[:2] == ("matched", None)


def test_branch_api_guards_input_and_revision_before_and_during_replay(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("分岔预演", "web", "2d")["id"]
        url = f"/api/projects/{pid}/playtest-branches"
        body = comparison(store.game_revision(pid))
        assert client.post(url, json=body, headers={"Authorization": ""}).status_code == 401
        assert client.post(url, json={**body, "seed": -1}).status_code == 422
        assert client.post(url, json={**body, "fork_index": 3}).status_code == 400
        assert client.post(url, json={**body, "replacement": body["events"][1]}).status_code == 400
        assert client.post(url, json={**body, "replacement": {"kind": "key", "code": "ControlLeft"}}).status_code == 400
        assert client.post(url, json={**body, "expected_revision": "0" * 64}).status_code == 409

        async def change_during_replay(context, scenario):
            store.write_game_file(pid, "index.html", "<p>已修改</p>")
            return {}, None

        monkeypatch.setattr("ruojing.tools.playtest.record_playtest", change_during_replay)
        assert client.post(url, json=body).status_code == 409
        assert not store.baselines.list(pid)


def test_real_branch_preview_then_lock_and_detect_a_regression(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("时光机", "web", "2d")
        if not services.engine_for(project).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        pid = project["id"]
        base = f"/api/projects/{pid}"
        game = GAME.replace("RESTART", "start")
        store.write_game_file(pid, "index.html", game)
        body = comparison(store.game_revision(pid))
        response = client.post(base + "/playtest-branches", json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "changed" and result["first_difference"] == 1
        assert result["original"]["before"]["fields"]["score"] == 0
        assert result["original"]["steps"][-1]["fields"]["phase"] == "lost"
        assert result["alternate"]["steps"][-1]["fields"]["player.x"] == 1
        assert not store.baselines.list(pid) and not store.baselines.regression_status(pid)["report"]
        world = client.get(base + "/world-model").json()
        assert [route["source"] for route in world["routes"]] == ["preview", "preview"]
        assert world["decision"]["fork_step"] == world["decision"]["first_difference"] == 2
        assert {"path": "phase", "original": "lost", "alternate": "playing"} in world["decision"]["outcomes"]
        score = next(edge for edge in world["links"] if edge["target"] == "state:score")
        assert score["source"] == "key:ArrowRight" and score["count"] == 3
        assert score["samples"][0]["step"] == 3 and score["samples"][0]["after"] == 1
        assert score["samples"][0]["context"] == {}
        for side in ("original", "alternate"):
            trial = result[side]
            assert trial["before"]["frame_url"] and trial["steps"][1]["frame_url"] and trial["steps"][-1]["frame_url"]
            path = store.project_dir(pid) / trial["report_url"].split(f"/{pid}/")[1]
            assert json.loads(path.read_text("utf-8"))["evidence_scope"] == "choice_preview"

        events = body["events"]
        events[1] = {**events[1], "code": "ArrowLeft"}
        lock = dict(name="保留分支落点", expected_revision=result["revision"], seed=result["seed"], events=events,
                    expect=dict(area="progress", path="player.x", value=1))
        endpoint = base + "/playtest-baselines/record"
        assert client.post(endpoint, json={**lock, "expect": {**lock["expect"], "value": 9000}}).status_code == 400
        assert not store.baselines.list(pid)
        saved = client.post(endpoint, json=lock)
        assert saved.status_code == 201, saved.text
        assert saved.json()["item"]["scenario"]["seed"] == 0
        assert saved.json()["verification"]["report_url"] != result["alternate"]["report_url"]
        assert [route["source"] for route in client.get(base + "/world-model").json()["routes"]] == ["preview", "preview", "recorded"]
        path.write_bytes(b"{}")
        damaged = client.get(base + "/world-model").json()
        assert damaged["decision"] is None and [route["source"] for route in damaged["routes"]] == ["recorded"]
        assert any("两条路线" in warning for warning in damaged["warnings"])
        store.write_game_file(pid, "index.html", game.replace("x++;", "x+=2;"))
        stale = client.get(base + "/world-model").json()
        assert not stale["routes"] and {edge["kind"] for edge in stale["links"]} == {"requirement"}
        assert any("旧版本" in warning for warning in stale["warnings"])
        assert client.post(endpoint, json=lock).status_code == 409
        replay = client.post(base + "/playtest-regression", json={"expected_revision": store.game_revision(pid)})
        assert replay.json()["report"]["results"][0]["status"] == "failed"
