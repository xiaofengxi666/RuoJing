"""Creator-driven goals are separate from automatic delivery and from old decisions."""
import json

import pytest

from conftest import creator_client
from ruojing.experience_goals import goal_report_path
from test_iteration import feedback
from test_playtesting import GAME
from test_project_baselines import restart_scenario, snapshot


@pytest.fixture
def setup(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "home"))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        project = store.create_project("体验目标", "web", "2d")
        pid = project["id"]
        store.write_game_file(pid, "index.html", GAME.replace("RESTART", "start"))
        yield client, store, pid, f"/api/projects/{pid}/experience-goal"


def stamp(state):
    return dict(expected_revision=state["revision"], expected_snapshot=state["snapshot"])


def edit(client, url, question="重开后能立即重新得分吗", ids=()):
    state = client.get(url).json()
    result = client.put(url, json=dict(**stamp(state), question=question, baseline_ids=list(ids)))
    assert result.status_code == 200, result.text
    return result.json()


def save(client, url, name, decision="keep", *, linked=True):
    path = url.replace("/experience-goal", "/iterations")
    current = client.get(path).json()
    body = feedback(current["current_revision"], request_id=name, decision=decision,
                    next_change="重开后引导一次操作" if decision == "adjust" else "")
    if linked:
        body["experience_goal_token"] = current["experience_goal"]["token"]
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    assert client.post(path, json=body).json()["id"] == response.json()["id"]
    return response.json()


def test_link_requires_explicit_opt_in_and_an_unchanged_goal(setup):
    client, store, pid, url = setup
    initial = client.get(url).json()
    assert initial["status"] == "empty" and not initial["goal"]
    assert client.get(url, headers={"Authorization": ""}).status_code == 401
    assert client.put(url, json={**stamp(initial), "baseline_ids": ["missing"], "question": "两步重试"}).status_code == 409
    assert client.put(url, json={**stamp(initial), "baseline_ids": ["x", "x"], "question": "两步重试"}).status_code == 422
    assert client.put(url, json={**stamp(initial), "baseline_ids": [], "question": "  "}).status_code == 422
    state = edit(client, url)
    assert state["status"] == "review" and state["revision"] == initial["revision"] == store.game_revision(pid)
    assert edit(client, url)["goal"]["id"] == state["goal"]["id"]
    assert client.post(url + "/replay", json=stamp(state)).status_code == 409
    save(client, url, "elsewhere", linked=False)
    assert client.get(url).json()["human"] is None
    first = save(client, url, "first", "adjust")
    assert client.get(url).json()["status"] == "adjust"
    assert client.post(url + "/archive", json=stamp(state)).status_code == 409
    updated = edit(client, url, "能否自行找到入口")
    assert updated["status"] == "review" and updated["human"] is None
    assert updated["history"][0]["id"] == state["goal"]["id"]
    iterations = url.replace("/experience-goal", "/iterations")
    stale = feedback(state["revision"], request_id="late", experience_goal_token=first["experience_goal_token"])
    assert client.post(iterations, json=stale).status_code == 409
    assert client.get(iterations + "/" + first["id"] + "/draft").status_code == 409
    assert client.get(iterations).json()["items"][0]["stale"]
    save(client, url, "retire", "stop")
    stopped = client.get(url).json()
    assert stopped["status"] == "stopped" and client.get(iterations).json()["experience_goal"] is None
    assert client.post(url + "/archive", json=stamp(stopped)).json()["status"] == "empty"
    assert len(client.get(url).json()["history"]) == 2
    assert store.game_revision(pid) == initial["revision"]


def test_stop_disables_previous_linked_drafts_without_hiding_the_decision(setup):
    from ruojing.game_mind import current_feedback
    from ruojing.iteration import iteration_prompt

    client, store, pid, url = setup
    state = edit(client, url, "失败后玩家能否自己找到重试")
    iterations = url.replace("/experience-goal", "/iterations")
    ordinary = save(client, url, "unlinked", "adjust", linked=False)
    previous = save(client, url, "linked", "adjust")
    draft_url = iterations + "/" + previous["id"] + "/draft"
    assert state["goal"]["question"] in client.get(draft_url).json()["text"]
    assert state["goal"]["question"] in iteration_prompt({"iteration_feedback": previous})
    stopped = save(client, url, "stop-here", "stop")
    history = client.get(iterations).json()
    assert history["experience_goal"] is None
    assert [(item["id"], item["stale"]) for item in history["items"]] == [
        (stopped["id"], False), (previous["id"], True), (ordinary["id"], False)]
    assert current_feedback(store, pid, state["revision"])["id"] == stopped["id"]
    assert current_feedback(store, pid, state["revision"], previous["id"]) is None
    assert client.get(draft_url).status_code == 409
    assert client.get(iterations + "/" + ordinary["id"] + "/draft").status_code == 200
    renewed = edit(client, url, state["goal"]["question"])
    assert renewed["goal"]["id"] != state["goal"]["id"] and renewed["human"] is None
    assert client.get(draft_url).status_code == 409


def test_damaged_goal_does_not_break_independent_observations(setup):
    client, store, pid, url = setup
    edit(client, url)
    prior = save(client, url, "linked", "adjust")
    iterations = url.replace("/experience-goal", "/iterations")
    path = store.project_dir(pid) / "experience-goal.json"
    path.write_text("{", "utf-8")
    assert client.get(url).status_code == 409
    independent = save(client, url, "independent", "adjust", linked=False)
    history = client.get(iterations).json()
    assert history["experience_goal"] is None and history["items"][1]["stale"]
    assert client.get(iterations + "/" + prior["id"] + "/draft").status_code == 409
    assert client.get(iterations + "/" + independent["id"] + "/draft").status_code == 200
    assert path.read_text("utf-8") == "{"


def test_dsl_goal_cannot_confirm_a_stale_export(setup, monkeypatch):
    from ruojing.tools import playtest
    from ruojing.web_artifact import DSL_WEB, record_web_build

    client, store, _, _ = setup
    svc = client.app.state.services
    pid = store.create_project("导出后又改版", "dsl", "2d")["id"]
    svc.ensure_scaffold(pid)
    built = store.game_dir(pid) / DSL_WEB
    built.mkdir(parents=True, exist_ok=True)
    (built / "index.html").write_text(GAME.replace("RESTART", "start"), "utf-8")
    record_web_build(store, pid, store.source_revision(pid), ["index.html"])
    lock = store.baselines.save(pid, **snapshot(store, pid))
    url = f"/api/projects/{pid}/experience-goal"
    first = edit(client, url, ids=[lock["id"]])
    store.write_game_file(pid, "main.rj", store.read_game_file(pid, "main.rj") + "\n")
    current = client.get(url).json()
    assert current["revision"] != first["revision"]
    monkeypatch.setattr(playtest, "run_scenario", lambda *args, **kwargs: pytest.fail("stale DSL export"))
    result = client.post(url + "/replay", json=stamp(current))
    assert result.status_code == 409 and "重新生成网页" in result.json()["detail"]
    assert client.get(url).json()["status"] == "pending"
    assert not goal_report_path(store, pid).exists()


@pytest.mark.parametrize("use_export_entry", [False, True])
def test_dsl_replay_checks_the_web_entry_and_build_receipt(setup, use_export_entry):
    from ruojing.web_artifact import DSL_ENTRY, DSL_WEB, record_web_build

    client, store, _, _ = setup
    svc = client.app.state.services
    project = store.create_project("网页导出", "dsl", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    built = store.game_dir(pid) / DSL_WEB
    built.mkdir(parents=True, exist_ok=True)
    (built / "index.html").write_text(GAME.replace("RESTART", "start"), "utf-8")
    record_web_build(store, pid, store.source_revision(pid), ["index.html"])
    scenario = restart_scenario()
    if use_export_entry:
        scenario["entry"] = DSL_ENTRY
    lock = store.baselines.save(pid, **snapshot(store, pid, scenario))
    url = f"/api/projects/{pid}/experience-goal"
    state = edit(client, url, ids=[lock["id"]])
    result = client.post(url + "/replay", json=stamp(state))
    assert result.status_code == 200, result.text
    assert result.json()["checks"][0]["status"] == "passed", result.json()
    assert result.json()["status"] == "review"
    assert store.baselines.list(pid)[0]["scenario"]["entry"] == scenario["entry"]
    (store.project_dir(pid) / "runtime/dsl-web-build.json").write_text("{}", "utf-8")
    lost = client.get(url).json()
    assert lost["status"] == "pending" and lost["checks"][0]["status"] == "unverified"


def test_lock_change_cannot_be_silently_substituted(setup):
    client, store, pid, url = setup
    old = store.baselines.save(pid, **snapshot(store, pid))
    state = edit(client, url, ids=[old["id"]])
    assert state["checks"][0]["status"] == "pending"
    store.baselines.save(pid, **snapshot(store, pid, restart_scenario(2)), replace_id=old["id"], expected_revision=1)
    changed = client.get(url).json()
    assert changed["checks"][0]["status"] == "changed"
    assert client.post(url + "/replay", json=stamp(state)).status_code == 409
    assert client.post(url + "/replay", json=stamp(changed)).status_code == 409
    fresh = edit(client, url, ids=[old["id"]])
    assert fresh["goal"]["id"] != state["goal"]["id"]
    assert fresh["goal"]["locks"][0]["revision"] == 2 and fresh["checks"][0]["status"] == "pending"


def test_three_revisions_replay_and_restore_do_not_inherit_a_verdict(setup):
    client, store, pid, url = setup
    if not client.app.state.services.engine_for(store.get_project(pid)).browser():
        pytest.skip("requires Chromium")
    lock = store.baselines.save(pid, **snapshot(store, pid))
    second = restart_scenario(3)
    second["name"] = "不在目标里的体验锁"
    store.baselines.save(pid, **snapshot(store, pid, second))
    v1 = edit(client, url, ids=[lock["id"]])

    def replay(state):
        result = client.post(url + "/replay", json=stamp(state))
        assert result.status_code == 200, result.text
        saved = result.json()
        assert saved == client.get(url).json()
        assert len(saved["checks"]) == 1
        return saved

    first = replay(v1)
    assert first["status"] == "review" and first["checks"][0]["status"] == "passed", first
    assert not store.baselines.replay_path(pid).exists()
    data = json.loads(goal_report_path(store, pid).read_bytes())
    assert len(data["results"]) == 1
    save(client, url, "keep-v1")
    assert client.get(url).json()["status"] == "confirmed"
    row, = data["results"]
    # Truncation, duplicate rows, or a success string without the original
    # report must never act as a substitute for observed evidence.
    for invalid in [None, [None], [{}], [row, row], [{**row, "evidence": None}]]:
        goal_report_path(store, pid).write_text(json.dumps({**data, "results": invalid}), "utf-8")
        unsafe = client.get(url).json()
        assert unsafe["status"] == "pending" and unsafe["checks"][0]["status"] == "unverified"
        assert "通过" not in unsafe["checks"][0]["detail"]
    goal_report_path(store, pid).write_text(json.dumps(data), "utf-8")
    assert client.get(url).json()["status"] == "confirmed"
    store.write_game_file(pid, "index.html", GAME.replace("RESTART", "()=>{phase='playing';render()}"))
    v2 = client.get(url).json()
    assert not v2["human"] and v2["checks"][0]["status"] == "stale"
    assert client.post(url + "/replay", json=stamp(v1)).status_code == 409
    failed = replay(v2)
    assert failed["status"] == "adjust" and failed["checks"][0]["first_failure"] == 2
    save(client, url, "keep-v2")
    assert client.get(url).json()["status"] == "adjust"  # human cannot waive a failed step
    store.write_game_file(pid, "index.html", GAME.replace("RESTART", "start") + "\n<!-- new -->")
    v3 = client.get(url).json()
    assert v3["status"] == "pending" and v3["goal"]["id"] == v1["goal"]["id"]
    assert v3["checks"][0]["first_failure"] is None and not v3["human"]
    regular = url.replace("experience-goal", "playtest-regression")
    batch = client.post(regular, json={"expected_revision": v3["revision"]})
    assert batch.status_code == 200 and len(batch.json()["report"]["results"]) == 2
    assert client.get(url).json()["status"] == "review"  # ignore the other lock
    save(client, url, "keep-v3")
    assert client.get(url).json()["status"] == "confirmed"
    frame = batch.json()["report"]["results"][0]["evidence"]
    png = store.project_dir(pid) / frame["directory"] / frame["screenshots"][0]["file"]
    png.write_bytes(b"replaced")
    invalid = client.get(url).json()
    assert invalid["status"] == "pending" and invalid["checks"][0]["status"] == "unverified"
    assert replay(invalid)["status"] == "confirmed"
    store.history.restore(pid, lock["version_id"], v3["revision"])
    restored = client.get(url).json()
    assert restored["revision"] == v1["revision"]
    assert restored["human"] is None and restored["checks"][0]["status"] == "stale"
    assert restored["snapshot"] != v1["snapshot"] and restored["status"] == "pending"
