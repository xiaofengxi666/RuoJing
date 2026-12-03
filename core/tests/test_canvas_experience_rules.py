import json

from test_canvas import creator, remix  # noqa: F401

RULES = """
export function createState(seed, config) {
  return {t: 0, score: 0, hp: config.hp, delay: config.delay, phase: 'playing'};
}
export function step(state, action) {
  if (state.phase !== 'playing' || action !== 'wait') return state;
  const t = state.t + 1, hp = state.hp - 1;
  return {...state, t, hp, score: t >= state.delay ? state.score + 1 : state.score, phase: hp <= 0 ? 'lost' : 'playing'};
}
"""
BOTS = """
({
  profiles: ['steady'],
  secondsPerAction: 1,
  chooseAction() { return 'wait'; },
  outcome(state) { return state.phase === 'lost' ? 'lose' : null; },
  death(state, before) { return state.phase === 'lost' && before.phase !== 'lost'; },
})
"""


def target(seconds, reward_min, reward_max, loss_min=0, loss_max=0):
    return dict(seconds=seconds, reward_min=reward_min, reward_max=reward_max, loss_min=loss_min, loss_max=loss_max)


def rules_project(store, bots=BOTS):
    pid = store.create_project("Rules experience", "web", "2d")["id"]
    store.write_game_file(pid, "src/rules.js", RULES)
    store.write_game_file(pid, "src/rules.json", '{"hp": 4, "delay": 2}')
    if bots is not None:
        store.write_game_file(pid, "playtests/bots.js", bots)
    return pid


def test_rule_game_search_holdout_and_apply_only_touch_rules_json(creator):
    store = creator.app.state.services.storage
    pid = rules_project(store)
    endpoint = f"/api/projects/{pid}/canvas/experience"
    state = creator.get(endpoint).json()
    assert state["runtime"] == "rules" and state["strategies"] == ["steady"] and state["detail"] == ""
    assert {"path": "src/rules.json", "target": "hp", "value": 4} in state["properties"]

    goal = dict(strategy="steady", reward_state="score", loss_event="death", seeds=3, first_seed=5,
                points=[target(1, 0, 0), target(3, 100, 100), target(5, 100, 100, 0, 0)])
    grid = dict(file="src/rules.json", target="hp", expected=4, minimum=4, maximum=7, step=1)
    response = creator.post(endpoint, json=dict(expected_source_revision=state["source_revision"], goal=goal, parameter=grid))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["baseline"]["status"] == "missed"
    assert report["baseline"]["points"][2] == dict(seconds=5, reward=100, loss=100)
    episode = report["baseline"]["episodes"][0]
    assert episode == dict(seed=5, firstReward=2, firstDeath=4, elapsed=4, outcome="lose")
    assert [t["value"] for t in report["trials"]] == [5, 6, 7]
    assert report["best_value"] == 6 and report["best"]["status"] == report["holdout"]["status"] == "passed"
    assert [e["seed"] for e in report["holdout"]["episodes"]] == [8, 9, 10]
    assert store.read_game_bytes_snapshot(pid, "src/rules.json")[0] == b'{"hp": 4, "delay": 2}'

    applied = creator.post(f"{endpoint}/{report['id']}/apply")
    assert applied.status_code == 200, applied.text
    assert applied.json()["files"] == ["src/rules.json"] and applied.json()["version_id"]
    assert json.loads(store.read_game_bytes_snapshot(pid, "src/rules.json")[0]) == {"hp": 6, "delay": 2}
    assert store.source_revision(pid) == report["candidate_revision"]
    assert creator.post(f"{endpoint}/{report['id']}/apply").json()["files"] == []


def test_rule_game_reports_missing_inputs_and_unknown_profiles(creator):
    store = creator.app.state.services.storage
    pid = rules_project(store, bots=None)
    endpoint = f"/api/projects/{pid}/canvas/experience"
    state = creator.get(endpoint).json()
    assert state["strategies"] == [] and "playtests/bots.js" in state["detail"]

    store.write_game_file(pid, "playtests/bots.js", BOTS)
    revision = store.source_revision(pid)
    goal = dict(strategy="seek", reward_state="score", seeds=1, points=[target(3, 100, 100)])
    report = creator.post(endpoint, json=dict(expected_source_revision=revision, goal=goal)).json()
    assert report["baseline"]["status"] == "unverified" and "seek" in report["baseline"]["detail"]
    assert report["holdout"] is None

    goal = dict(goal, strategy="steady", reward_state="missing")
    report = creator.post(endpoint, json=dict(expected_source_revision=revision, goal=goal)).json()
    assert report["baseline"]["status"] == "unverified" and "missing" in report["baseline"]["detail"]

    death_without_hook = BOTS.replace("death(state, before)", "unused(state, before)")
    store.write_game_file(pid, "playtests/bots.js", death_without_hook)
    goal = dict(goal, reward_state="score", loss_event="death")
    report = creator.post(endpoint, json=dict(expected_source_revision=store.source_revision(pid), goal=goal)).json()
    assert report["baseline"]["status"] == "unverified" and "death" in report["baseline"]["detail"]


def test_dsl_goal_rejects_rule_profiles(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("DSL", "dsl", "2d")["id"]
    store.write_game_file(pid, "main.rj", "game Sample 2d\nstate score: int = 0\n")
    goal = dict(strategy="novice", reward_state="score", seeds=1, points=[target(1, 0, 100)])
    response = creator.post(f"/api/projects/{pid}/canvas/experience",
                            json=dict(expected_source_revision=store.source_revision(pid), goal=goal))
    assert response.status_code == 422 and "idle" in response.text


def test_tile_stack_example_exposes_rule_experience(creator):
    pid = remix(creator)
    endpoint = f"/api/projects/{pid}/canvas/experience"
    state = creator.get(endpoint).json()
    assert state["runtime"] == "rules" and state["strategies"] == ["novice", "skilled"], state
    assert {"path": "src/rules.json", "target": "slotLimit", "value": 7} in state["properties"]
    # 新手策略约 8 秒拿到首次消除；卡槽扩到 9 格后，两分钟内的首次受挫比例下降。
    goal = dict(strategy="novice", reward_state="score", loss_event="death", seeds=8, first_seed=1,
                points=[target(10, 100, 100, 0, 0), target(120, 100, 100, 0, 50)])
    grid = dict(file="src/rules.json", target="slotLimit", expected=7, minimum=7, maximum=9, step=1)
    response = creator.post(endpoint, json=dict(expected_source_revision=state["source_revision"], goal=goal, parameter=grid))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["baseline"]["status"] == "missed" and report["baseline"]["points"][1]["loss"] == 75
    assert report["best_value"] == 8 and report["best"]["points"][1]["loss"] == 50
    assert report["holdout"]["status"] == "passed"
