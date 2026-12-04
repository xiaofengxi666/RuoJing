import json

import pytest

from test_canvas import creator, item, node  # noqa: F401


SOURCE = """game Drift 2d
state hp: int = 100
state score: int = 0
state roll: float = rand()
entity Player {
  prop armor: int = 20
  prop stamina: int = 5
  on update {
    let direction = input.axis2("move")
    move(direction)
    if direction.x != 0 { score += 1 }
    if time >= 0.1 { self.stamina = 8 }
  }
}
spawn Player at (0, 0)
when time >= 0.25 { hp = 150; end(win, "done") }
"""


@pytest.fixture
def drift_project(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("实测对账", "dsl", "2d")["id"]
    storage.write_game_file(pid, "main.rj", SOURCE)
    canvas = f"/api/projects/{pid}/canvas"
    return storage, pid, canvas


def run_body(storage, pid, **overrides):
    return {"expected_source_revision": storage.source_revision(pid),
            "runs": 2, "seconds": 0.5, "seed": 17, **overrides}


def test_drift_reconciles_real_state_entity_ranges_and_canvas_endings(creator, drift_project):
    storage, pid, canvas = drift_project
    health = item("health", 100, key="old_hp", binding={"file": "main.rj", "target": "state.hp", "expected": 100})
    score = item("score", 0, key="score", binding={"file": "main.rj", "target": "score", "expected": 0})
    nodes = [
        node("health", "params", "生命上限", {"items": [health, score]}),
        node("player", "entity", "玩家设计", {"items": [
            item("armor", 20, key="armor"),
            item("stamina", 5, key="stamina", min=0, max=7),
            item("missing", 3, key="no_runtime_value"),
        ]}, source_key="dsl:owner:Player:2"),
        node("win_rule", "rule", "胜利条件", {"then": 'end(win, "完成")'}),
        node("lose_rule", "rule", "生命耗尽", {"then": "失败"}),
        node("bonus", "rule", "隐藏结局", {"structure": {"event": {},
            "actions": [{"id": "bonus_end", "kind": "custom", "target": "end", "value": "secret"}]}}),
        node("disabled", "rule", "停用结局", {"then": 'end(alternate, "备用")', "enabled": False}),
    ]
    saved = creator.put(canvas, json={"doc": {"nodes": nodes}})
    assert saved.status_code == 200, saved.text

    endpoint = canvas + "/drift"
    body = run_body(storage, pid)
    assert creator.get(endpoint).json() == {"source_revision": body["expected_source_revision"], "report": None}
    response = creator.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["source_revision"] == body["expected_source_revision"]
    assert (report["runs"], report["seconds"], report["seed"], report["persona"]) == (2, 0.5, 17, None)
    assert report["total_episodes"] == 6
    assert report["observed_states"]["hp"] == {"min": 100, "max": 150}
    assert report["observed_entity_properties"]["Player.stamina"] == {"min": 5, "max": 8}
    assert report["observed_endings"] == {"win": 6}
    assert report["summary"] == dict(drifted_count=2, unreachable_count=2, unchanged_count=1, aligned_count=2)

    items = {(entry["node_id"], entry["field"]): entry for entry in report["items"]}
    hp = items["health", "state.hp"]
    assert (hp["kind"], hp["status"], hp["designed"], hp["observed"]) == (
        "numeric_drift", "drifted", 100, {"min": 100, "max": 150},
    )
    assert hp["node_title"] == "生命上限"
    assert items["health", "state.score"]["status"] == "aligned"
    assert items["player", "Player.armor"]["status"] == "unchanged"
    assert items["player", "Player.stamina"]["status"] == "drifted"
    assert items["win_rule", "win"]["observed"] == 6
    for key in (("lose_rule", "lose"), ("bonus", "secret")):
        assert (items[key]["kind"], items[key]["status"], items[key]["observed"]) == (
            "ending_reachability", "unreachable", 0,
        )
    assert json.loads((storage.project_dir(pid) / "canvas-drift.json").read_text(encoding="utf-8")) == report
    assert creator.get(endpoint).json() == {"source_revision": report["source_revision"], "report": report}


def test_drift_passes_persona_seed_and_horizon_to_real_bots_without_reward_state(creator, drift_project):
    storage, pid, canvas = drift_project
    endpoint = canvas + "/drift"
    body = run_body(storage, pid, runs=1, seconds=0.15)
    baseline = creator.post(endpoint, json=body)
    assert baseline.status_code == 200, baseline.text
    normal = baseline.json()
    assert normal["observed_states"]["score"]["max"] > 0
    assert normal["observed_endings"] == {}
    assert {entry["field"]: entry["status"] for entry in normal["items"]} == {
        "win": "unreachable", "lose": "unreachable",
    }
    response = creator.post(endpoint, json={**body, "persona": {
        "preset": "novice", "reaction_delay_ms": 2000, "mistake_rate": 0, "explore_rate": 0,
    }})
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["total_episodes"] == 3
    assert report["persona"] == dict(preset="novice", reaction_delay_ms=2000, mistake_rate=0,
                                    explore_rate=0, first_screen_only=True)
    assert report["observed_states"]["score"] == {"min": 0, "max": 0}
    assert report["observed_states"]["roll"] == normal["observed_states"]["roll"]

    changed_seed = creator.post(endpoint, json={**body, "seed": 18})
    assert changed_seed.status_code == 200, changed_seed.text
    assert changed_seed.json()["observed_states"]["roll"] != normal["observed_states"]["roll"]


def test_drift_checks_revision_before_and_after_play_and_preserves_last_report(creator, drift_project, monkeypatch):
    storage, pid, canvas = drift_project
    endpoint = canvas + "/drift"
    body = run_body(storage, pid, runs=1)
    initial = creator.post(endpoint, json=body)
    assert initial.status_code == 200, initial.text
    storage.write_game_file(pid, "main.rj", SOURCE.replace("hp = 150", "hp = 175"))

    engine = creator.app.state.services.engines["dsl"]
    bots = engine.bots
    played = []

    async def change_source_during_play(snapshot, **options):
        assert snapshot != storage.game_dir(pid)
        result = await bots(snapshot, **options)
        played.append(result)
        storage.write_game_file(pid, "main.rj", SOURCE.replace("hp = 150", "hp = 200"))
        return result

    monkeypatch.setattr(engine, "bots", change_source_during_play)
    assert creator.post(endpoint, json=body).status_code == 409
    assert played == []
    response = creator.post(endpoint, json=run_body(storage, pid, runs=1))
    assert response.status_code == 409, response.text
    assert len(played) == 1 and played[0].ok
    assert creator.get(endpoint).json() == {
        "source_revision": storage.source_revision(pid), "report": initial.json(),
    }


def test_drift_rejects_unsupported_engine_and_headless_skip(creator, drift_project):
    storage, pid, canvas = drift_project
    web = storage.create_project("Web 对账", "web", "2d")["id"]
    endpoint = f"/api/projects/{web}/canvas/drift"
    for response in (creator.get(endpoint), creator.post(endpoint, json=run_body(storage, web))):
        assert response.status_code == 422, response.text
        assert "仅适用于 DSL" in response.json()["detail"]

    storage.write_game_file(pid, "main.rj", "game Skipped 2d\nextern fn external()\n")
    response = creator.post(canvas + "/drift", json=run_body(storage, pid))
    assert response.status_code == 422, response.text
    assert "extern fn" in response.json()["detail"]
    assert creator.get(canvas + "/drift").json()["report"] is None


def test_drift_rejects_a_playtest_aborted_by_runaway_spawns(creator, drift_project):
    storage, pid, canvas = drift_project
    storage.write_game_file(pid, "main.rj", """game Flood 2d
entity Player { on update { spawn(Bullet, position) } }
prefab Bullet { collider none }
spawn Player at (0, 0)
""")
    response = creator.post(canvas + "/drift", json=run_body(storage, pid, runs=1, seconds=10))
    assert response.status_code == 422, response.text
    assert "同时存活的实体" in response.json()["detail"]
    assert creator.get(canvas + "/drift").json()["report"] is None


@pytest.mark.parametrize("invalid", [{"runs": 0}, {"runs": 51}, {"seconds": 0}, {"seconds": 121},
                                     {"seed": 0}, {"seed": 4294967296}, {"runs": "2"},
                                     {"persona": {"mistake_rate": 1.1}}, {"extra": True}])
def test_drift_rejects_invalid_requests(creator, drift_project, invalid):
    storage, pid, canvas = drift_project
    response = creator.post(canvas + "/drift", json=run_body(storage, pid, **invalid))
    assert response.status_code == 422, response.text
