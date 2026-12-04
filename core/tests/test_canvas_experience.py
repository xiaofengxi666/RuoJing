import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from ruojing.canvas_experience import ExperienceGoal, saved
from test_canvas import creator  # noqa: F401
from test_canvas_experience_rules import rules_project

COINS = Path(__file__).resolve().parents[2] / "dsl/test-data/model-drafts/stage1-collect-three.fixed.rj"


def target(seconds, reward_min, reward_max, loss_min=0, loss_max=0):
    return dict(seconds=seconds, reward_min=reward_min, reward_max=reward_max, loss_min=loss_min, loss_max=loss_max)


def test_save_experience_goal_expands_persona_preset_with_explicit_overrides(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("Experience persona", "dsl", "2d")["id"]
    endpoint = f"/api/projects/{pid}/canvas/experience"
    goal = dict(strategy="seek", reward_state="score", seeds=1, points=[target(1, 0, 100)],
                persona=dict(preset="novice", mistake_rate=0, first_screen_only=False))
    response = creator.put(endpoint, json=goal)
    assert response.status_code == 200, response.text
    assert response.json()["persona"] == dict(preset="novice", reaction_delay_ms=300, mistake_rate=0,
                                              explore_rate=0.12, first_screen_only=False)


@pytest.mark.parametrize(("persona", "expected"), [
    ({}, (0, 0, 0, False)),
    ({"preset": "novice"}, (300, 0.18, 0.12, True)),
    ({"preset": "casual"}, (150, 0.07, 0.10, False)),
    ({"preset": "skilled"}, (50, 0, 0, False)),
    ({"preset": "explorer"}, (120, 0.04, 0.45, False)),
    ({"reaction_delay_ms": 2000, "mistake_rate": 1, "explore_rate": 1, "first_screen_only": True},
     (2000, 1, 1, True)),
])
def test_experience_persona_resolves_preset_values_and_accepts_bounds(persona, expected):
    goal = ExperienceGoal.model_validate(dict(strategy="seek", reward_state="score", seeds=1,
                                              points=[target(1, 0, 100)], persona=persona))
    config = goal.persona
    assert config.preset == persona.get("preset")
    assert (config.reaction_delay_ms, config.mistake_rate, config.explore_rate, config.first_screen_only) == expected


@pytest.mark.parametrize(("field", "value"), [
    ("preset", "unknown"),
    ("preset", []),
    ("reaction_delay_ms", -1),
    ("reaction_delay_ms", 2001),
    ("reaction_delay_ms", 1.5),
    ("reaction_delay_ms", True),
    ("mistake_rate", -0.01),
    ("mistake_rate", 1.01),
    ("mistake_rate", "0.1"),
    ("explore_rate", 1.01),
    ("explore_rate", True),
    ("first_screen_only", 1),
    ("unexpected", 0),
])
def test_experience_persona_rejects_invalid_fields(field, value):
    with pytest.raises(ValidationError) as error:
        ExperienceGoal.model_validate(dict(strategy="seek", reward_state="score", seeds=1,
                                           points=[target(1, 0, 100)], persona={field: value}))
    assert error.value.errors()[0]["loc"] == ("persona", field)


@pytest.mark.parametrize("wrapped", [False, True])
def test_legacy_experience_file_loads_and_resaves_with_the_same_goal(creator, wrapped):
    store = creator.app.state.services.storage
    pid = store.create_project("Legacy experience", "dsl", "2d")["id"]
    revision = store.source_revision(pid)
    goal = dict(strategy="seek", reward_state="score", loss_event="lose", seeds=1, first_seed=1,
                points=[target(1, 100, 100)])
    sample = dict(status="passed", first_seed=1, distance=0, detail="",
                  points=[dict(seconds=1, reward=100, loss=0)],
                  episodes=[dict(seed=1, firstReward=0.5, firstDeath=None, elapsed=1, outcome="unfinished")])
    report = dict(id="experience_legacy", source_revision=revision, candidate_revision=revision, goal=goal,
                  parameter=None, baseline=sample, best_value=None, best=sample, holdout=None, trials=[])
    state_file = store.project_dir(pid) / "canvas-experience.json"
    state_file.write_text(json.dumps(dict(goal=goal, report=report) if wrapped else report), encoding="utf-8")
    loaded = saved(store, pid)
    assert loaded.goal.persona is None and loaded.goal == loaded.report.goal
    assert loaded.report.id == "experience_legacy"

    response = creator.put(f"/api/projects/{pid}/canvas/experience", json=goal)
    assert response.status_code == 200, response.text
    assert response.json() == goal
    assert json.loads(state_file.read_text(encoding="utf-8")) == dict(goal=goal, report=report)


@pytest.mark.parametrize("method", ["PUT", "POST"])
def test_rules_experience_rejects_persona(creator, method):
    store = creator.app.state.services.storage
    pid = rules_project(store)
    endpoint = f"/api/projects/{pid}/canvas/experience"
    goal = dict(strategy="steady", reward_state="score", seeds=1, points=[target(2, 100, 100)], persona={})
    body = goal if method == "PUT" else dict(expected_source_revision=store.source_revision(pid), goal=goal)
    response = creator.request(method, endpoint, json=body)
    assert response.status_code == 422 and "玩家画像" in response.json()["detail"]
    assert saved(store, pid).goal is None


def test_persona_delays_first_reward_in_real_dsl_experience(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("Experience reaction delay", "dsl", "2d")["id"]
    store.write_game_bytes(pid, "main.rj", COINS.read_bytes())
    endpoint = f"/api/projects/{pid}/canvas/experience"
    revision = store.source_revision(pid)
    goal = dict(strategy="seek", reward_state="score", seeds=1, first_seed=11, points=[target(1, 100, 100)])
    legacy = creator.post(endpoint, json=dict(expected_source_revision=revision, goal=goal))
    assert legacy.status_code == 200, legacy.text
    legacy_report = legacy.json()
    assert "persona" not in legacy_report["goal"]
    assert legacy_report["baseline"]["episodes"][0]["firstReward"] == pytest.approx(19 / 60)

    goal["persona"] = dict(reaction_delay_ms=2000)
    measured = creator.post(endpoint, json=dict(expected_source_revision=revision, goal=goal))
    assert measured.status_code == 200, measured.text
    report = measured.json()
    assert report["goal"]["persona"]["reaction_delay_ms"] == 2000
    for part, seed in [("baseline", 11), ("holdout", 12)]:
        assert report[part]["status"] == "missed"
        assert report[part]["episodes"] == [dict(seed=seed, firstReward=None, firstDeath=None, elapsed=pytest.approx(1),
                                                 outcome="unfinished")]
    state = creator.get(endpoint).json()
    assert state["goal"] == report["goal"] and state["report"] == report
    assert state["source_revision"] == report["candidate_revision"] == revision


def test_search_leaves_source_in_place_until_a_revision_pinned_application(creator):
    service = creator.app.state.services
    store = service.storage
    pid = store.create_project("Experience", "dsl", "2d")["id"]
    source = COINS.read_bytes()
    store.write_game_bytes(pid, "main.rj", source)
    endpoint = f"/api/projects/{pid}/canvas/experience"
    initial = creator.get(endpoint).json()
    assert initial["goal"] is None and initial["report"] is None
    assert {"path": "main.rj", "target": "Player.speed", "value": 4} in initial["properties"]
    goal = dict(strategy="seek", reward_state="score", seeds=3, first_seed=11,
                points=[target(0.5, 0, 0), target(0.7, 100, 100), target(3, 100, 100)])
    saved = creator.put(endpoint, json=goal)
    assert saved.status_code == 200, saved.text
    assert creator.get(endpoint).json()["goal"] == saved.json()

    grid = dict(file="main.rj", target="Player.speed", expected=4, minimum=2, maximum=4, step=1)
    measured = creator.post(endpoint, json=dict(expected_source_revision=initial["source_revision"], goal=goal, parameter=grid))
    assert measured.status_code == 200, measured.text
    report = measured.json()
    assert report["baseline"]["status"] == "missed" and report["baseline"]["points"][0]["reward"] == 100
    assert report["best_value"] == 2 and report["best"]["status"] == report["holdout"]["status"] == "passed"
    assert [trial["value"] for trial in report["trials"]] == [2, 3]
    for part, seeds, reward in [("baseline", [11, 12, 13], 19 / 60), ("best", [11, 12, 13], 0.6),
                                ("holdout", [14, 15, 16], 0.6)]:
        episodes = report[part]["episodes"]
        assert [e["seed"] for e in episodes] == seeds
        for episode in episodes:
            assert episode["firstReward"] == pytest.approx(reward)
            assert episode["outcome"] == "win" and episode["firstDeath"] is None
    assert store.read_game_bytes_snapshot(pid, "main.rj")[0] == source
    assert store.source_revision(pid) == report["source_revision"]

    apply_url = f'{endpoint}/{report["id"]}/apply'
    assert creator.put(endpoint, json={**goal, "strategy": "idle"}).status_code == 200
    assert creator.post(apply_url).status_code == 409
    assert creator.put(endpoint, json=goal).status_code == 200
    drifted = source + b"\n// edited after search\n"
    store.write_game_bytes(pid, "main.rj", drifted)
    assert creator.post(apply_url).status_code == 409
    assert store.read_game_bytes_snapshot(pid, "main.rj")[0] == drifted
    store.write_game_bytes(pid, "main.rj", source)
    applied = creator.post(apply_url)
    assert applied.status_code == 200, applied.text
    assert applied.json()["version_id"] and "preview_error" not in applied.json(), applied.text
    assert store.read_game_bytes_snapshot(pid, "main.rj")[0] == source.replace(b"float = 4", b"float = 2")
    assert store.source_revision(pid) == report["candidate_revision"]
    assert creator.post(apply_url).json()["files"] == []


def test_death_is_measured_even_when_a_round_is_unfinished(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("Experience death", "dsl", "2d")["id"]
    store.write_game_file(pid, "main.rj", '''game Sample 2d
state score: int = 0
entity Hero {
  on start { score += 1 }
  on update {
    move(input.axis2("move"))
    if time >= 0.25 { destroy(self) }
  }
}
spawn Hero at (0, 0)
''')
    endpoint = f"/api/projects/{pid}/canvas/experience"
    goal = dict(strategy="idle", reward_state="score", loss_event="death", seeds=1,
                points=[target(0.5, 100, 100, 100, 100)])
    response = creator.post(endpoint, json=dict(expected_source_revision=store.source_revision(pid), goal=goal))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["baseline"]["status"] == report["holdout"]["status"] == "passed"
    episode, = report["baseline"]["episodes"]
    assert episode["outcome"] == "unfinished" and episode["elapsed"] == pytest.approx(0.5)
    assert episode["firstReward"] == 0 and episode["firstDeath"] == pytest.approx(16 / 60)
