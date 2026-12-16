"""The parameter preview joins source, design and replay requirements without changing them."""
from pathlib import Path

import pytest

from ruojing import tuning_impact, web_navigation
from ruojing.playtesting import Expectation, PlayScenario, PlayStep
from test_canvas import creator, node
from test_canvas_runtime import edge
from test_canvas_workbench import save

STUDIO = Path(__file__).parent / "fixtures/studio"


def studio(store):
    pid = store.create_project("预查", "web", "2d")["id"]
    for path in STUDIO.iterdir():
        store.write_game_bytes(pid, path.name, path.read_bytes())
    version = store.history.capture(pid, kind="example", label="原型")
    store.baselines.install_template(pid, version, [
        PlayScenario(name="初次跳跃", seed=0, steps=[
            PlayStep(action="key", key="Space", duration_ms=300, label="空格蓄力",
                     expect=Expectation(area="ending", path="phase", value="lost")),
            PlayStep(action="inspect", label="位置", expect=Expectation(area="progress", path="player.y",
                                                                       operator="less_than", value=0)),
            PlayStep(action="inspect", label="文本", expect=Expectation(area="progress", source="text",
                                                                       path="phase", value="重试"))])])
    return pid


def change(store, pid, **kwargs):
    return dict(expected_revision=store.game_revision(pid), expected_canvas_revision=None,
                parameter="jump_speed", value=500) | kwargs


def endpoint(pid):
    return f"/api/projects/{pid}/game-mind/impact"


def available(creator):
    if not web_navigation._runtime(creator.app.state.services.settings):
        pytest.skip("requires Node and TypeScript")


def test_studio_joins_inline_reads_to_rule_and_baseline_without_writing(creator):
    available(creator)
    svc = creator.app.state.services
    store = svc.storage
    pid = studio(store)
    before = change(store, pid)
    items = store.baselines.list(pid)
    history = store.history.list(pid)
    response = creator.post(endpoint(pid), json=before)
    assert response.status_code == 200, response.text
    report = response.json()
    trajectory, landing = report["reads"]
    assert (trajectory["path"], trajectory["line"], trajectory["fields"]) == ("index.html", 34, ["player.y"])
    assert (landing["line"], landing["fields"], landing["rules"]) == (42, ["phase"], ["land"])
    assert landing["comparison"] == dict(expression="jump_speed >= 500", before=False, after=True)
    assert report["parameter"]["value"] == 450 and report["proposed"] == 500
    first = report["checks"][0]
    assert (first["input_label"], first["duration_ms"], first["seed"]) == ("按键 Space", 300, 0)
    assert [(c["field"], c["step"], c["value"], c["threshold_changed"]) for c in report["checks"]] == [
        ("phase", 1, "lost", True), ("player.y", 2, 0, False)]
    assert report["baseline_count"] == 1 and any("动态" in w for w in report["warnings"])
    assert store.baselines.list(pid) == items and store.history.list(pid) == history
    assert not store.list_runs(pid) and not store.baselines.replay_path(pid).exists()
    assert change(store, pid) == before
    lower = creator.post(endpoint(pid), json=before | dict(value=400)).json()
    assert lower["snapshot"] != report["snapshot"] and not any(c["threshold_changed"] for c in lower["checks"])


def test_scope_dynamic_key_and_original_utf16_column(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    code = """<script type="application/json">{"key":"jump_speed"}</script><script src="other.js"></script>
<script>const config = {jump_speed: 123}; console.log(config.jump_speed)</script>
<script type="module">const {parameters} = await (await fetch('./tuning.json')).json()
const config = Object.fromEntries(parameters.map(({id, value}) => [id, value]))
const ignored = config => config.jump_speed > 2
const msg = '🚄'; let result = 500 <= config["jump_speed"]
window.__ruojingInspect = () => ({phase: result})
</script>"""
    store.write_game_file(pid, "index.html", code)
    store.write_game_file(pid, "src/unused.js", "const settings={}; settings.jump_speed; // config.jump_speed")
    response = creator.post(endpoint(pid), json=change(store, pid))
    assert response.status_code == 200, response.text
    entry, = response.json()["reads"]
    prefix = code.splitlines()[5].partition('"jump_speed"')[0]
    assert (entry["line"], entry["column"]) == (6, len(prefix.encode("utf-16-le")) // 2 + 1)
    assert entry["fields"] == ["phase"] and entry["comparison"]["after"] is True


def test_import_and_external_edit_drop_old_dependencies(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    store.write_game_file(pid, "index.html", '<script type="module" src="src/main.js"></script>')
    store.write_game_file(pid, "src/main.js", """import data from '../tuning.json' with {type:'json'}
const settings = Object.fromEntries(data.parameters.map(p => [p.id, p.value]))
const phase = settings.jump_speed < 500 ? 'lost' : 'won'
window.__ruojingInspect = () => ({phase})""")
    original = change(store, pid)
    report = creator.post(endpoint(pid), json=original).json()
    assert len(report["reads"]) == 1 and report["checks"][0]["threshold_changed"]
    path = store.game_dir(pid) / "src/main.js"
    path.write_bytes(path.read_bytes().replace(b"jump_speed", b"other_name"))
    assert creator.post(endpoint(pid), json=original).status_code == 409
    updated = creator.post(endpoint(pid), json=change(store, pid)).json()
    assert not updated["reads"] and not updated["checks"] and updated["warnings"]
    assert updated["snapshot"] != report["snapshot"]


def test_bound_design_decisions_and_unavailable_runtime(creator, monkeypatch):
    svc = creator.app.state.services
    store = svc.storage
    pid = studio(store)
    monkeypatch.setattr(web_navigation, "_runtime", lambda settings: None)
    field = dict(id="jump", label="起跳", value=450,
                 binding=dict(file="tuning.json", parameter="jump_speed", expected=450))
    revision = save(creator, pid, dict(nodes=[
        node("actor", "entity", "玩家", dict(items=[field])), node("land", "rule", "落地"),
        node("old", "rule", "旧判定", dict(enabled=False))], edges=[edge("actor", "land"), edge("actor", "old")]))
    assert creator.post(endpoint(pid), json=change(store, pid)).status_code == 409
    memory = store.memory.add(pid, "tuning:jump_speed 应保留首跳失败")
    store.memory.add(pid, "tuning:jump_speed_limit")
    store.memory.add(pid, "tuning:jump_speed", "failure")
    body = change(store, pid, expected_canvas_revision=revision)
    report = creator.post(endpoint(pid), json=body).json()
    assert [row["target"] for row in report["design"]] == ["canvas:actor/jump", "canvas:land"]
    assert [row["id"] for row in report["decisions"]] == [memory["id"]]
    assert not report["reads"] and not report["checks"] and any("Node" in w for w in report["warnings"])
    svc.settings.update({"memory": {"enabled": False}})
    changed = creator.post(endpoint(pid), json=body).json()
    assert changed["decisions"] == [] and report["snapshot"] != changed["snapshot"]


def test_conflicts_and_validation(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = studio(store)
    body = change(store, pid)
    assert creator.post(endpoint(pid), json=body, headers={"Authorization": ""}).status_code == 401
    for patch, status in [({"value": False}, 422), ({"value": "500"}, 422), ({"value": 475}, 409),
                          ({"value": 450}, 409), ({"parameter": "other"}, 409), ({"owner": "test"}, 422)]:
        assert creator.post(endpoint(pid), json=body | patch).status_code == status

    async def during(*args):
        store.baselines.path(pid).write_text("[]", encoding="utf-8")
        return [], []

    monkeypatch.setattr(tuning_impact, "_analyse", during)
    assert creator.post(endpoint(pid), json=body).status_code == 409
    other = store.create_project("未提供", "dsl", "2d")["id"]
    assert creator.post(endpoint(other), json=change(store, other)).status_code == 409


def test_starter_step_exports_phase_but_hud_is_not_a_verdict(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    starter = Path(__file__).parents[1] / "ruojing/game_starters/tpl_000000001001/game"
    for path in ("index.html", "src/main.js", "tuning.json"):
        store.write_game_bytes(pid, path, (starter / path).read_bytes())
    report = creator.post(endpoint(pid), json=change(store, pid, parameter="error_limit", value=3)).json()
    assert [read["fields"] for read in report["reads"]] == [["phase"], [], []]
    assert report["checks"][0]["field"] == "phase" and not report["checks"][0]["threshold_changed"]
    direct = creator.post(endpoint(pid), json=change(store, pid, parameter="minimum_jars", value=5)).json()
    assert direct["reads"][0]["fields"] == ["phase"]


def test_cross_file_alias_and_comparison_left_operand(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    store.write_game_file(pid, "index.html", '<script type="module" src="main.js"></script>')
    store.write_game_file(pid, "settings.js", """import {loadTuning} from './vendor/ruojing-production.js'
export const values = await loadTuning()""")
    store.write_game_file(pid, "main.js", """import {values as config} from './settings.js'
const {jump_speed: speed} = config
const phase = speed >= 500 ? 'won' : 'lost'
window.__ruojingInspect = () => ({phase})""")
    report = creator.post(endpoint(pid), json=change(store, pid)).json()
    entry, = report["reads"]
    assert entry["fields"] == ["phase"] and entry["path"] == "main.js"
    assert entry["line"] == 2 and entry["column"] == 8
    assert report["checks"][0]["field"] == "phase"


def test_malformed_baseline_is_not_silently_ignored(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = studio(store)
    monkeypatch.setattr(web_navigation, "_runtime", lambda settings: None)
    store.baselines.path(pid).write_text('[{"scenario":{}}]', encoding="utf-8")
    response = creator.post(endpoint(pid), json=change(store, pid))
    assert response.status_code == 409 and "体验锁" in response.text


def test_reassigned_config_does_not_claim_a_confirmed_source(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    store.write_game_file(pid, "index.html", """<script type="module">
import {loadTuning} from './vendor/ruojing-production.js'
let config = await loadTuning()
config = {jump_speed: 500}
window.__ruojingInspect = () => ({phase: config.jump_speed >= 500 ? 'won' : 'lost'})
</script>""")
    report = creator.post(endpoint(pid), json=change(store, pid)).json()
    assert not report["reads"] and not report["checks"]
    assert any("重新赋值" in message for message in report["warnings"])
