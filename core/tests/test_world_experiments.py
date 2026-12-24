"""Only a verified seeded input can be used for an isolated numeric intervention."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ruojing.world import experiments as experiments
from ruojing.playtesting import ReplayScenario, ReplayStep
from ruojing.runtime.tools import ToolContext, registry
from ruojing.world.bindings import node_bindings
from ruojing.world.model import WorldGraph
from test_canvas import creator
from test_tuning_impact import available


def test_one_recording_can_drive_a_boundary_and_its_receipt_is_diagnostic_only(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("出手距离", "web", "2d")
    if not services.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    html = """<!doctype html><meta charset="utf-8"><output>8</output><script type="module">const tag = '🪁', enemy = {dist: 2};
let hp = 8;
function swing() {
  const label = '🪁', near = 2 >= enemy.dist;
  if (near) hp--;
  document.querySelector('output').textContent = hp;
}
addEventListener('keydown', e => { if (e.code === 'Space') swing() });
window.__ruojingInspect = () => ({hp, target: enemy});
</script>"""
    store.write_game_bytes(pid, "index.html", html.replace("\n", "\r\n").encode("utf-8-sig"))
    api = f"/api/projects/{pid}"
    revision = store.game_revision(pid)
    recorded = creator.post(api + "/playtest-baselines/record", json=dict(
        name="近身命中", expected_revision=revision, seed=0, events=[dict(kind="key", code="Space", duration_ms=90)],
        expect=dict(area="progress", path="hp", value=7)))
    assert recorded.status_code == 201, recorded.text
    url = api + "/world-model"
    original = creator.get(url).json()
    body = dict(expected_revision=revision, expected_canvas_revision=None, node_id="state:hp")

    def bindings():
        response = creator.post(url + "/bindings", json=body)
        assert response.status_code == 200, response.text
        return response.json()

    data = bindings()
    assert len(data["experiments"]) == 1, data
    plan, = data["experiments"]
    assert (plan["condition"], plan["line"], plan["seed"]) == ("2 >= target.dist", 4, 0)
    assert (plan["control_value"], plan["test_value"]) == (2, 3)
    assert "_probe" not in plan and "_report" not in plan
    args = dict(body, plan_id=plan["id"])
    endpoint = url + "/experiment"
    assert creator.post(endpoint, json=args, headers={"Authorization": ""}).status_code == 401
    assert creator.post(endpoint, json=dict(args, test_value=17)).status_code == 422
    assert creator.post(endpoint, json=dict(args, expected_canvas_revision="0"*64)).status_code == 409
    assert creator.post(endpoint, json=dict(args, plan_id="0"*64)).status_code == 409
    root = store.project_dir(pid) / "runtime/playtests"
    files = {path.name for path in root.iterdir()}
    response = creator.post(endpoint, json=args)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["status"] == "changed"
    assert [(r["after"], r["true_count"], r["false_count"]) for r in result["control"]] == [(7, 1, 0)] * 2
    assert [(r["after"], r["true_count"], r["false_count"]) for r in result["variant"]] == [(8, 0, 1)] * 2
    saved = bindings()
    assert saved["experiments"][0]["result"] == result
    assert saved["transitions"] == data["transitions"] and creator.get(url).json() == original
    assert store.game_revision(pid) == revision and {path.name for path in root.iterdir()} == files
    assert not store.list_runs(pid)
    ctx = ToolContext(services, pid, role="designer")
    ok, reply = asyncio.run(registry.call(ctx, "read_project", {"world_focus": "state:hp"}, ["read_project"]))
    assert ok
    summary, = json.loads(reply.text)["world_model"]["bindings"]["boundary_experiments"]
    assert summary["control"] == [2, 7] and summary["variant"] == [3, 8]
    receipt = experiments._path(store, pid)
    receipt.write_text(receipt.read_text("utf-8").replace('"changed"', '"same"'), encoding="utf-8")
    bad = bindings()
    assert not bad["experiments"][0]["result"] and any("记录已损坏" in w for w in bad["warnings"])
    (root / plan["route"] / "report.json").write_text("changed", encoding="utf-8")
    assert creator.post(endpoint, json=args).status_code == 409
    store.write_game_file(pid, "index.html", "<p>changed</p>")
    assert creator.post(endpoint, json=args).status_code == 409


def _record(start, end):
    step = ReplayStep(action="key", key="Space", duration_ms=90, label="攻击")
    scenario = ReplayScenario(name="攻击样本", seed=0, steps=[step])
    return dict(id="pt_" + "a" * 32, name="攻击", device="desktop", scenario=scenario.model_dump(),
                report_url="/report", initial=dict(state=start),
                steps=[dict(action=step.model_dump(), observation=dict(state=end))])


def test_derived_field_drift_stops_before_input_and_does_not_save_a_result(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("联动字段", "web", "2d")
    if not services.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    store.write_game_file(pid, "index.html", """<!doctype html><output>10</output><script>
        let hp = 10, dist = 1
        addEventListener("keydown", event => {
            if (dist <= 1) hp--
            document.querySelector("output").textContent = hp
        })
        window.__ruojingInspect = () => ({hp, dist, inRange: dist <= 1})
    </script>""")
    revision = store.game_revision(pid)
    api = f"/api/projects/{pid}"
    recorded = creator.post(api + "/playtest-baselines/record", json=dict(
        name="近身命中", expected_revision=revision, seed=5, events=[dict(kind="key", code="Space")],
        expect=dict(area="progress", path="hp", value=9)))
    assert recorded.status_code == 201, recorded.text
    body = dict(expected_revision=revision, expected_canvas_revision=None, node_id="state:hp")
    plan, = creator.post(api + "/world-model/bindings", json=body).json()["experiments"]
    response = creator.post(api + "/world-model/experiment", json=dict(body, plan_id=plan["id"]))
    assert response.status_code == 400 and "其他观测值" in response.json()["detail"], response.text
    assert not experiments._path(store, pid).exists() and store.game_revision(pid) == revision


def test_plan_uses_numeric_symbol_and_prior_guard_with_no_op_and_ignores_aliases_out_of_scope(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("距离判断", "web", "2d")["id"]
    store.write_game_file(pid, "main.js", """
        let health = 5, range = 4, timer = 0
        const blocked = 4
        const trap = {get value() { return 3 }}
        function swing() {
            if (timer > 0) return
            const close = range <= 2
            if (close && trap.value >= 1 && blocked > 2) health--
        }
        function wrong(range) { if (range === 83) health-- }
        function unrelated() { if (range < 5) timer++ }
        window.__ruojingInspect = () => ({hp: health, distance: range, cooldown: timer, blocked, trap})
        throw Error("static lookup must never run this script")
    """)
    start = dict(hp=5, distance=4, cooldown=0, blocked=4, trap={"value": 3})
    report = _record(start, start.copy())
    graph = WorldGraph()
    graph.observe("recorded", report)
    model = graph.finish(store.game_revision(pid), None)

    def analyze():
        return asyncio.run(node_bindings(services, pid, model, [("recorded", report)], "state:hp"))

    data = analyze()
    assert data.comparable_count == 1
    assert not model.links and any(n.id == "state:hp" for n in model.nodes)
    assert {(p.condition, p.control_value, p.test_value) for p in data.experiments} == {
        ("cooldown > 0", 0, 1), ("distance <= 2", 4, 2)}
    assert all(p.before == p.original == 5 for p in data.experiments)
    old = data.experiments[0].id
    report["scenario"]["width"] = 640
    assert analyze().experiments[0].id != old
    report["steps"][0]["action"]["duration_ms"] = 110
    assert not analyze().experiments
    report["scenario"]["seed"] = None
    assert any("固定种子" in warning for warning in analyze().warnings)


@pytest.mark.parametrize("case", ["no_seed", "timed", "reload", "bad_state", "wrong_device", "long", "controlled",
                                  "mismatched_viewport"])
def test_ineligible_records_cannot_generate_a_control(case):
    report = _record(dict(x=0), dict(x=1))
    if case == "no_seed":
        report["scenario"]["seed"] = None
    elif case == "timed":
        report["scenario"]["steps"][0]["at_ms"] = report["steps"][0]["action"]["at_ms"] = 0
    elif case == "reload":
        report["steps"][0]["reloaded"] = True
    elif case == "bad_state":
        report["initial"]["stateError"] = "incomplete"
    elif case == "wrong_device":
        report["device"] = "mobile"
    elif case == "mismatched_viewport":
        report["capture_environment"] = dict(seed=0, width=700, height=900)
    elif case == "long":
        wait = ReplayStep(action="wait", duration_ms=20100, label="等待").model_dump()
        report["scenario"]["steps"].insert(0, wait)
        report["steps"].insert(0, dict(action=wait, observation=report["initial"]))
    elif case == "controlled":
        report["scenario"]["visual_setup"] = dict(scene="game", state="win", camera="main", time_ms=0)
    assert not list(experiments._inputs(report))


@pytest.mark.parametrize(("value", "op", "limit", "reversed", "expected"), [
    (1, "<=", 2, False, 3), (1, "<", 2, False, 2), (2, "<", 2, False, 1),
    (0, ">", 0, False, 1), (3, ">=", 2, False, 1), (3, ">", 2, False, 2),
    (1, "===", 1, False, 0), (3, "!=", 2, False, 2), (1, "!==", -1, True, -1),
    (2, ">=", 2, True, 3), (1.5, "<=", 1.5, False, 1.5000000000000002),
])
def test_proposed_number_crosses_the_literal_boundary(value, op, limit, reversed, expected):
    assert experiments._opposite(value, dict(op=op, limit=limit, reversed=reversed)) == expected


def test_check_intervention_sees_unflattened_tail_type_changes_and_derived_siblings():
    original = dict(state=dict(hero=dict(distance=2), bullets=[0] * 90, flag=False))
    before = deepcopy(original)
    ready = deepcopy(original)
    ready["state"]["hero"]["distance"] = 3
    check = experiments._check_intervention
    check(original, before, ready, "hero.distance", 3)
    ready["state"]["flag"] = 0
    with pytest.raises(ValueError, match="其他观测值"):
        check(original, before, ready, "hero.distance", 3)
    before["state"]["bullets"][-1] = 1
    with pytest.raises(ValueError, match="偏离"):
        check(original, before, ready, "hero.distance", 3)


def test_even_changed_results_need_repeated_reads_on_opposite_sides():
    def trial(after, yes, no, signature="f"):
        return experiments.WorldTrial(after=after, true_count=yes, false_count=no, state_sha=signature*64)

    a, b = trial(0, 1, 0), trial(False, 0, 1)
    status = experiments._status
    assert status([a, a], [b, b]) == "changed"
    assert status([a, a], [trial(0, 0, 1)] * 2) == "same"
    assert status([a, a], [trial(9, 1, 0)] * 2) == "not_crossed"
    assert status([a, a], [trial(9, 0, 0)] * 2) == "not_reached"
    assert status([a, a], [trial(9, 1, 1)] * 2) == "not_crossed"
    assert status([a, a], [b, trial(False, 0, 1, "a")]) == "unstable"


def test_incomplete_control_or_prefix_divergence_is_not_a_valid_result():
    report = _record(dict(hp=2), dict(hp=1))
    route, wait = experiments._routes(report, 1)
    plan = SimpleNamespace(step=1, target="hp", _report=report, path="index.html", _probe={}, rule=None, limit_field=None)
    trace = SimpleNamespace(report=lambda _: dict(complete=True), verified_load=lambda _: True)
    probe = SimpleNamespace(counts=[1, 0], issue=None, rule=None)
    page = dict(ok=True, evaluated=True, initial=deepcopy(report["initial"]), steps=deepcopy(report["steps"]),
                device="desktop", capture_environment=dict(seed=0, width=1440, height=900), input_actions=["key"])

    def check(scenario=route):
        return experiments._trial(plan, page, trace, probe, route=scenario, control=True)

    assert check().after == 1
    with pytest.raises(ValueError, match="对照方案"):
        check(wait)
    page["input_actions"] = []
    with pytest.raises(ValueError, match="对照方案"):
        check()
    page["input_actions"] = ["key"]
    page["capture_environment"]["seed"] = 1
    with pytest.raises(ValueError, match="对照方案"):
        check()
    page["capture_environment"]["seed"] = 0
    page["blocked_inputs"] = ["blocked"]
    with pytest.raises(ValueError, match="未完整执行"):
        check()
    page.pop("blocked_inputs")
    page["steps"][0]["observation"]["state"]["hp"] = True
    with pytest.raises(ValueError, match="未复现原报告"):
        check()
    page["initial"]["state"]["extra"] = False
    with pytest.raises(ValueError, match="前序步骤"):
        check()
