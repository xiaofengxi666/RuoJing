import copy

import pytest

from ruojing.tools.canvas import freeze_canvas_snapshot
from ruojing.world.design import rule_differences
from ruojing.world.model import world_focus, world_snapshot
from test_canvas import creator
from test_canvas_runtime import field, runtime_doc
from test_canvas_workbench import save


def _state(count, score):
    return dict(state=dict(canvasInputs=dict(controls=dict(jump=count)), canvasState=dict(stats=dict(score=score))))


def _report(score=0):
    action = dict(action="key", key="Space", duration_ms=90)
    return dict(id="pt_" + "a"*32, name="跳跃", device="desktop", scenario=dict(steps=[action]), report_url="/report",
                initial=_state(0, 0), steps=[dict(action=action, observation=_state(1, score))])


def test_rule_discrepancy_requires_an_observed_trigger_even_if_score_is_unchanged(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("跳跃计分", "web", "2d")["id"]
    save(creator, pid, runtime_doc())
    report = _report()
    monkeypatch.setattr("ruojing.world.model.world_reports", lambda *args, **kwargs: [("diagnostic", report)])
    model, _ = world_snapshot(store, pid)
    change, = model.rule_differences
    assert (change.rule, change.field, change.before, change.expected, change.actual) == (
        "scoreRule", "canvasState.stats.score", 0, 1, 0)
    assert change.route == report["id"] and change.step == 1
    assert world_focus(model, "canvas:scoreRule")["rule_differences"] == [change.model_dump()]
    assert world_focus(model, "state:canvasState.stats.score")["rule_differences"]
    assert not any(edge.kind == "observed" and edge.target.endswith(".score") for edge in model.links)
    assert creator.get(f"/api/projects/{pid}/world-model").json()["rule_differences"][0]["expected"] == 1

    snapshot = freeze_canvas_snapshot(store, pid)
    for row in (_report(1), _report(False), _report(None)):
        assert not rule_differences(snapshot, [("task", row)])
    for change in (dict(observation=_state(0, 0)), dict(observation=_state(2, 0)), dict(reloaded=True),
                   dict(action={"action": "wait"}), dict(observation={"state": {"score": 0}})):
        row = _report()
        row["steps"][0].update(change)
        assert not rule_differences(snapshot, [("task", row)])


def test_conditions_else_and_ambiguous_or_delayed_writes(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("门槛", "web", "2d")["id"]
    doc = runtime_doc()
    rule = next(n for n in doc["nodes"] if n["id"] == "scoreRule")["data"]["structure"]
    rule["conditions"] = [dict(id="positive", field="分数", field_ref=field("stats", "score"), operator=">", value="0")]
    rule["else_actions"] = [dict(id="otherwise", kind="set", target_ref=field("stats", "score"), value="3")]
    save(creator, pid, doc)
    snapshot = freeze_canvas_snapshot(store, pid)
    trigger = next(n for n in snapshot["nodes"] if n["id"] == "scoreRule")
    check = trigger["data"]["structure"]
    reports = [("recorded", _report())]
    assert rule_differences(snapshot, reports)[0].expected == 3
    check["else_actions"][0]["delay_ms"] = 100
    assert not rule_differences(snapshot, reports)
    check["else_actions"][0]["delay_ms"] = 0
    other = copy.deepcopy(trigger)
    other["id"] = "other"
    other["data"]["structure"]["event"] = {"kind": "timer"}
    snapshot["nodes"].append(other)
    assert not rule_differences(snapshot, reports)


def test_game_report_compares_design_without_creating_acceptance(creator):
    svc = creator.app.state.services
    project = svc.storage.create_project("计分错位", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    save(creator, pid, runtime_doc())
    svc.storage.write_game_file(pid, "index.html", """<!doctype html><output>0</output><script>
    let jump = 0, score = 0;
    addEventListener('keydown', e=>{if(e.code==='Space'&&!e.repeat){jump++;score+=2}});
    window.__ruojingInspect=()=>({canvasInputs:{controls:{jump}},canvasState:{stats:{score}}});
    </script>""")
    api = f"/api/projects/{pid}"
    response = creator.post(api + "/playtests", json=dict(name="得分检查",
        steps=[dict(action="key", key="Space", label="跳", duration_ms=90)]))
    assert response.status_code == 200 and response.json()["ok"], response.text
    graph = creator.get(api + "/world-model").json()
    result, = graph["rule_differences"]
    assert (result["expected"], result["actual"], result["route"]) == (1, 2, response.json()["id"])
    assert not svc.storage.list_runs(pid) and not svc.storage.baselines.regression_items(pid)
