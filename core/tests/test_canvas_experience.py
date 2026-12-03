from pathlib import Path

import pytest

from test_canvas import creator  # noqa: F401

COINS = Path(__file__).resolve().parents[2] / "dsl/test-data/model-drafts/stage1-collect-three.fixed.rj"


def target(seconds, reward_min, reward_max, loss_min=0, loss_max=0):
    return dict(seconds=seconds, reward_min=reward_min, reward_max=reward_max, loss_min=loss_min, loss_max=loss_max)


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
