"""Analytical input hints are revision-scoped static evidence, not runtime results."""
import json
from pathlib import Path

from ruojing import web_navigation
from test_canvas import creator
from test_tuning_impact import available, studio


def read(client, pid, **options):
    url = f"/api/projects/{pid}/world-model"
    revision = client.app.state.services.storage.game_revision(pid)
    return client.post(url + "/rules", json=dict(expected_revision=revision, expected_canvas_revision=None) | options)


def test_jump_reads_and_real_rule_are_separate_and_read_only(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    revision, baselines = store.game_revision(pid), store.baselines.list(pid)
    response = read(creator, pid)
    assert response.status_code == 200, response.text
    input_by_slot = {item["slot"]: item for item in response.json()["sources"]}
    assert set(input_by_slot) == {"vx", "lift", "gravity"}
    jump = input_by_slot["lift"]
    assert jump["value"] == 450 and jump["tuning"]["step"] == 50
    trajectory, landing = jump["sites"]
    assert trajectory["path"] == "index.html" and trajectory["line"] == 34 and not trajectory["comparison"]
    assert landing["line"] == 42
    assert landing["comparison"] == dict(operator=">=", limit=500, reversed=False)
    assert store.game_revision(pid) == revision and store.baselines.list(pid) == baselines and not store.list_runs(pid)


def test_resource_reads_in_starter_and_static_damage_symbols(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = store.create_project("燃料", "web", "2d")["id"]
    fixture = Path(__file__).parents[1] / "ruojing/game_starters/tpl_00000000100f/game"
    for file in ("src/main.js", "tuning.json"):
        store.write_game_bytes(pid, file, (fixture / file).read_bytes())
    store.write_game_file(pid, "src/fight.js", """
        const ATTACK_DAMAGE = 30, enemyHp = 80, attackIntervalMs = 200
        const GRAVITY = 100 * 2, armor = 100, OTHER = 41
        function unrelated(ATTACK_DAMAGE) { return ATTACK_DAMAGE < 999 }
        function swing() { return [enemyHp - ATTACK_DAMAGE, attackIntervalMs, 20 < ATTACK_DAMAGE] }
        throw Error('must never run')
    """)
    response = read(creator, pid)
    assert response.status_code == 200, response.text
    values = {item["slot"]: item for item in response.json()["sources"]}
    assert set(values) == {"stock", "cost", "power", "hp", "interval"}
    assert (values["stock"]["value"], values["cost"]["value"]) == (12, 1)
    assert values["stock"]["sites"][0]["line"] == 20 and values["cost"]["sites"][0]["line"] == 94
    damage = values["power"]
    assert damage["symbol"] == "ATTACK_DAMAGE" and not damage["tuning"] and damage["value"] == 30
    assert [s["line"] for s in damage["sites"]] == [2, 5, 5]
    assert damage["sites"][-1]["comparison"] == dict(operator="<", reversed=True, limit=20)


def test_units_filter_hints_and_comparisons_keep_the_original_seconds(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = store.create_project("计时", "web", "2d")["id"]
    values = [("attack_interval", "秒", 0.3), ("speed", "格/帧", 1), ("armor", "%", 5),
              ("action_count", "次", 1.5), ("gravity", "px/s²", 0)]
    params = [dict(id=name, name=name, min=0, max=10, step=0.1, value=value, unit=unit)
              for name, unit, value in values]
    store.write_game_file(pid, "tuning.json", json.dumps(dict(version=1, parameters=params)))
    store.write_game_file(pid, "src/main.js", """
        import { loadTuning } from '../vendor/ruojing-production.js'
        const config = await loadTuning()
        const faster = config.attack_interval < 0.25
        const attackInterval = 2
        console.log(faster, attackInterval)
    """)
    response = read(creator, pid)
    assert response.status_code == 200, response.text
    timer, = response.json()["sources"]
    assert (timer["slot"], timer["factor"], timer["value"]) == ("interval", 1000, 0.3)
    assert timer["sites"][0]["comparison"] == dict(operator="<", reversed=False, limit=0.25)


def test_rejects_stale_or_unauthenticated_queries_and_degrades_without_typescript(creator, monkeypatch):
    svc = creator.app.state.services
    store = svc.storage
    pid = studio(store)
    args = dict(expected_revision=store.game_revision(pid), expected_canvas_revision=None)
    assert creator.post(f"/api/projects/{pid}/world-model/rules", json=args, headers={"Authorization": ""}).status_code == 401
    assert read(creator, pid, expected_revision="0"*64).status_code == 409
    assert read(creator, pid, expected_canvas_revision="1"*64).status_code == 409
    assert read(creator, pid, script="fake").status_code == 422
    with monkeypatch.context() as patch:
        patch.setattr(web_navigation, "_runtime", lambda _: None)
        body = read(creator, pid).json()
        assert body["warnings"] and len(body["sources"]) == 3 and all(not s["sites"] for s in body["sources"])
    available(creator)

    async def change(*args):
        store.write_game_file(pid, "src/new.js", "const x = 2")
        return dict(warnings=[])

    monkeypatch.setattr(web_navigation, "_query", change)
    assert read(creator, pid).status_code == 409
