import json
import re

import pytest

from test_canvas import creator, item, node  # noqa: F401


WIN = 'end(win, "完成")'
LOSE = 'end(lose, "失败")'
SOURCE = """game Contract 2d
state hp: int = 100
state score: int = 0
state roll: float = rand()
when time >= 0.1 { hp = 80; score = 1 }
when time >= 0.3 { if roll < 0.5 { end(win, "done") } else { end(lose, "lost") } }
"""
GOAL = {
    "strategy": "idle", "reward_state": "score", "seeds": 2, "first_seed": 17,
    "points": [{"seconds": 0.2, "reward_min": 100, "reward_max": 100, "loss_min": 0, "loss_max": 0}],
    "persona": {"preset": "novice", "mistake_rate": 0, "explore_rate": 0},
}


@pytest.fixture
def project(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("游戏交付契约", "dsl", "2d")["id"]
    storage.write_game_file(pid, "main.rj", SOURCE)
    return storage, pid, f"/api/projects/{pid}/canvas"


def gameplay_nodes():
    return [
        node("health", "params", "生命值", {"items": [item(
            "health_max", 100, key="hp", binding={"file": "main.rj", "target": "hp", "expected": 100},
        )]}),
        node("victory", "rule", "胜利条件", {"when": "到达出口", "then": WIN}),
        node("defeat", "rule", "失败条件", {"when": "触发警报", "then": LOSE}),
    ]


def save_canvas(creator, canvas, nodes, revision=None):
    response = creator.put(canvas, json={"expected_revision": revision, "doc": {"nodes": nodes}})
    assert response.status_code == 200, response.text
    return response.json()["revision"]


def measure(creator, canvas, revision):
    drift = creator.post(canvas + "/drift", json={
        "expected_source_revision": revision, "runs": 8, "seconds": 0.5, "seed": 17,
    })
    assert drift.status_code == 200, drift.text
    experience = creator.post(canvas + "/experience", json={"expected_source_revision": revision, "goal": GOAL})
    assert experience.status_code == 200, experience.text
    assert experience.json()["baseline"]["status"] == "passed"
    return drift.json()


def test_http_contract_evaluates_real_drift_and_experience(creator, project):
    storage, pid, canvas = project
    revision = storage.source_revision(pid)
    response = creator.get(canvas + "/contract")
    assert response.status_code == 200, response.text
    assert response.json() == {"source_revision": revision, "contract": None, "evaluation": None}

    save_canvas(creator, canvas, gameplay_nodes())
    goal = creator.put(canvas + "/experience", json=GOAL)
    assert goal.status_code == 200, goal.text
    compiled = creator.post(canvas + "/contract/compile")
    assert compiled.status_code == 200, compiled.text
    result = compiled.json()
    contract = result["contract"]
    by_target = {row["target"]: row for row in contract["items"]}
    assert set(by_target) == {"state.hp", "ending.win", "ending.lose", "experience.idle"}
    assert by_target["experience.idle"]["expected"] == goal.json()
    assert by_target["ending.lose"]["source_node_ids"] == ["defeat"]
    assert contract["source_revision"] == revision and contract["engine"] == "dsl"
    assert result["evaluation"]["deliverable"] is False
    assert all(row["status"] == "unverified" for row in result["evaluation"]["statuses"])
    assert json.loads((storage.project_dir(pid) / "contract.json").read_text(encoding="utf-8")) == contract

    drift = measure(creator, canvas, revision)
    assert set(drift["observed_endings"]) == {"win", "lose"}
    assert drift["observed_states"]["hp"] == {"min": 80, "max": 100}
    latest = creator.get(canvas + "/contract")
    assert latest.status_code == 200, latest.text
    assert latest.json()["contract"] == contract
    evaluation = latest.json()["evaluation"]
    assert evaluation["source_revision"] == revision and evaluation["contract_hash"] == contract["contract_hash"]
    assert evaluation["deliverable"] is True and evaluation["red_queue"] == []
    statuses = {status["item_id"]: status for status in evaluation["statuses"]}
    assert set(statuses) == {entry["id"] for entry in contract["items"]}
    assert {status["status"] for status in statuses.values()} == {"passed"}
    assert statuses[by_target["state.hp"]["id"]]["evidence_source"] == "canvas-drift.json"
    assert statuses[by_target["experience.idle"]["id"]]["evidence_source"] == "canvas-experience.json"

    # A changed bound must be checked even when the source and designed value are unchanged.
    canvas_revision = creator.get(canvas).json()["revision"]
    changed_nodes = gameplay_nodes()
    changed_nodes[0]["data"]["items"][0]["min"] = 90
    save_canvas(creator, canvas, changed_nodes, canvas_revision)
    tightened = creator.post(canvas + "/contract/compile").json()
    assert tightened["contract"]["contract_hash"] != contract["contract_hash"]
    assert tightened["evaluation"]["deliverable"] is False
    [group] = tightened["evaluation"]["red_queue"]
    [red] = group["items"]
    assert (red["item_id"], red["status"]) == (by_target["state.hp"]["id"], "failed")


def test_compile_contract_ids_and_hash_ignore_layout_and_order(creator, project):
    from ruojing.game_contract import compile_contract

    storage, pid, canvas = project
    nodes = gameplay_nodes() + [node("jump", "rule", "二段跳", {"then": "离地后可再跳一次"})]
    canvas_revision = save_canvas(creator, canvas, nodes)
    first = compile_contract(storage, pid)
    path = storage.project_dir(pid) / "contract.json"
    mtime = path.stat().st_mtime_ns
    assert compile_contract(storage, pid) == first
    assert path.stat().st_mtime_ns == mtime
    for entry in first.items:
        assert re.fullmatch(r"[a-z][a-z0-9_]{0,63}", entry.id)

    moved = list(reversed([{**entry, "x": 400, "y": -30, "collapsed": True} for entry in nodes]))
    canvas_revision = save_canvas(creator, canvas, moved, canvas_revision)
    assert compile_contract(storage, pid) == first
    moved[0]["data"]["then"] = "离地后可连续跳两次"
    save_canvas(creator, canvas, moved, canvas_revision)
    changed = compile_contract(storage, pid)
    assert [entry.id for entry in changed.items] == [entry.id for entry in first.items]
    assert changed.contract_hash != first.contract_hash


def test_drift_and_stale_evidence_enter_the_red_queue(creator, project):
    storage, pid, canvas = project
    broken = SOURCE.replace("hp = 80", "hp = 150").replace(
        'if roll < 0.5 { end(win, "done") } else { end(lose, "lost") }', 'end(win, "done")',
    )
    storage.write_game_file(pid, "main.rj", broken)
    revision = storage.source_revision(pid)
    save_canvas(creator, canvas, gameplay_nodes())
    drift = measure(creator, canvas, revision)
    assert drift["observed_endings"] == {"win": 24}
    response = creator.post(canvas + "/contract/compile")
    assert response.status_code == 200, response.text
    result = response.json()
    ids = {entry["target"]: entry["id"] for entry in result["contract"]["items"]}
    evaluation = result["evaluation"]
    assert evaluation["deliverable"] is False
    [owner] = evaluation["red_queue"]
    assert owner["assigned_role"] == "dsl_engineer" and owner["original_roles"] == ["dsl_engineer"]
    failed = {entry["item_id"]: entry for entry in owner["items"]}
    assert set(failed) == {ids["state.hp"], ids["ending.lose"]}
    assert all(entry["status"] == "failed" for entry in failed.values())
    assert "150" in failed[ids["state.hp"]]["summary"] and ids["ending.lose"] in owner["instructions"]

    storage.write_game_file(pid, "main.rj", SOURCE)
    latest = creator.get(canvas + "/contract").json()
    assert latest["source_revision"] == storage.source_revision(pid) != revision
    assert latest["contract"] == result["contract"]
    assert latest["evaluation"]["deliverable"] is False
    assert {s["status"] for s in latest["evaluation"]["statuses"]} == {"stale"}
    assert {i["item_id"] for g in latest["evaluation"]["red_queue"] for i in g["items"]} == set(ids.values())


def test_red_queue_routes_specialists_and_falls_back_when_they_are_absent(creator, project):
    from ruojing.game_contract import compile_contract, evaluate_contract

    storage, pid, canvas = project
    save_canvas(creator, canvas, [
        node("fail", "rule", "硬性失败条件：暂停仍可移动", {"when": "暂停", "then": "拦截方向输入"}),
        node("design", "rule", "二段跳", {"then": "离地后可再跳一次"}),
        node("feel", "rule", "攻击判定时序", {"then": "挥击后二十帧命中"}),
        node("sound", "rule", "受伤音效", {"then": "受伤后播放提示音"}),
        node("path", "rule", "关卡交接", {"then": "出口触发下一关"}, exec={"role": "level_designer"}),
        node("sprite", "image", "受伤图标", {"prompt": "红色破碎盾牌"}),
        node("spark", "effect", "命中特效", {"description": "弱光短闪"}),
        node("disabled", "rule", "未采用的规则", {"enabled": False, "then": "改变结算"}),
    ])
    contract = compile_contract(storage, pid)
    by_node = {row.source_node_ids[0]: row for row in contract.items if row.source_node_ids}
    assert set(by_node) == {"fail", "design", "feel", "sound", "path", "sprite", "spark"}
    assert {row.target for row in contract.items if row.category == "ending"} == {"ending.win", "ending.lose"}
    assert (by_node["fail"].category, by_node["fail"].verification, by_node["fail"].owner_role) == (
        "hard_fail", "state_assertion", "dsl_engineer",
    )
    assert by_node["sprite"].category == "visual" and by_node["sprite"].verification == "visual_rubric"
    evaluation = evaluate_contract(storage, pid, contract)
    groups = {g.assigned_role: g for g in evaluation.red_queue}
    expected = {"design": "designer", "feel": "motion_designer", "sound": "sound_designer",
                "path": "level_designer", "sprite": "artist", "spark": "vfx_engineer"}
    for key, assigned in expected.items():
        assert [entry.item_id for entry in groups[assigned].items] == [by_node[key].id]
    assert evaluation.deliverable is False

    fallback = evaluate_contract(storage, pid, contract, available_roles={"designer", "dsl_engineer"})
    groups = {g.assigned_role: g for g in fallback.red_queue}
    assert groups["designer"].original_roles == ["designer", "level_designer"]
    assert groups["dsl_engineer"].original_roles == ["artist", "dsl_engineer", "motion_designer", "sound_designer", "vfx_engineer"]
    assert "重新" in groups["dsl_engineer"].instructions and all(row.status == "unverified" for row in fallback.statuses)

    optional = contract.model_copy(update={"items": [entry.model_copy(update={"required": False}) for entry in contract.items]})
    result = evaluate_contract(storage, pid, optional)
    assert result.deliverable is True and result.red_queue


@pytest.mark.parametrize(("engine", "role"), [("web", "web_engineer"), ("godot", "godot_engineer")])
def test_empty_canvas_compiles_basic_endings_for_current_engine(creator, engine, role):
    storage = creator.app.state.services.storage
    pid = storage.create_project("基础契约", engine, "2d")["id"]
    compiled = creator.post(f"/api/projects/{pid}/canvas/contract/compile")
    assert compiled.status_code == 200, compiled.text
    value = compiled.json()
    assert {row["target"] for row in value["contract"]["items"]} == {"ending.win", "ending.lose"}
    assert {row["owner_role"] for row in value["contract"]["items"]} == {role}
    assert value["evaluation"]["red_queue"][0]["assigned_role"] == role


def test_experience_evidence_requires_the_compiled_goal_and_current_candidate(creator, project):
    from ruojing.canvas_experience import ExperienceGoal, ExperienceReport, ExperienceSample, SavedExperience
    from ruojing.game_contract import compile_contract, evaluate_contract
    from ruojing.storage import _write_json

    storage, pid, canvas = project
    revision = storage.source_revision(pid)
    goal = ExperienceGoal.model_validate(GOAL)
    sample = ExperienceSample(status="missed", first_seed=goal.first_seed, distance=1)
    report = ExperienceReport(id="test_experience", source_revision=revision, candidate_revision="f" * 64, goal=goal,
                              parameter=None, best_value=None, baseline=sample, best=sample.model_copy(update={"status": "passed"}),
                              holdout=None, trials=[])
    path = storage.project_dir(pid) / "canvas-experience.json"

    def save(goal, report):
        _write_json(path, SavedExperience(goal=goal, report=report).model_dump())

    save(goal, report)
    compiled = compile_contract(storage, pid)
    experience = next(entry for entry in compiled.items if entry.category == "experience")

    def status():
        return next(row for row in evaluate_contract(storage, pid, compiled).statuses if row.item_id == experience.id)

    assert status().status == "failed"
    report = report.model_copy(update={"candidate_revision": revision})
    save(goal, report)
    assert status().status == "passed"
    changed = goal.model_copy(update={"persona": goal.persona.model_copy(update={"reaction_delay_ms": 2000})})
    save(changed, report)
    assert status().status == "unverified"
    assert "目标" in status().detail
