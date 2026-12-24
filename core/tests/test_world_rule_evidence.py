"""Evidence for a particular input, with a separate intervention and idle control."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ruojing import world_experiments as exp
from ruojing.world_bindings import WorldExperimentRequest, node_bindings
from ruojing.world_model import WorldGraph
from scripts import verify_world_rule as dock
from test_canvas import creator
from test_tuning_impact import available
from test_world_experiments import _record


def test_two_observed_fields_and_lexical_scope(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("出手条件", "web", "2d")["id"]
    store.write_game_file(pid, "main.js", """
        let hp = 8, dist = 2, radius = 2, cooldown = 0
        function swing() {
            if (cooldown > 0) return
            if (dist <= radius) hp--
        }
        function unrelated(radius) { if (dist > radius) hp++ }
        function shadow(dist) { if (dist === radius) hp++ }
        function dynamic(data, key) { if (dist >= data[key]) hp++ }
        function noEffect() { if (dist <= dist) hp++ }
        window.__ruojingInspect = () => ({hp, distance: dist, range: radius, cooldown})
        throw Error('analysis must not execute code')
    """)
    start = dict(hp=8, distance=2, range=2, cooldown=0)
    first = _record(start, dict(start, hp=7))
    second = _record(dict(start, range=1), dict(start, range=1))
    second["id"] = "pt_" + "b" * 32
    reports = [("diagnostic", r) for r in (first, second)]
    graph = WorldGraph()
    for kind, report in reports:
        graph.observe(kind, report)
    model = graph.finish(store.game_revision(pid), None)
    result = asyncio.run(node_bindings(services, pid, model, reports, "state:hp"))
    assert {(p.condition, p.limit_value, p.test_value) for p in result.experiments} == {
        ("cooldown > 0", None, 1), ("distance <= range", 2, 3), ("distance <= range", 1, 1)}
    assert not store.list_runs(pid)


@pytest.mark.parametrize("action,condition,extra_write,linked", [
    ("purchase", "ship.balance < book.price", "", True),
    ("sail", "ship.balance < book.price", "", False),
    ("purchase", "ship.balance <= book.price", "", False),
    ("purchase", "book.saving.balance < book.price", "", False),
    ("purchase", "ship.balance < book.price || ship.balance < book.price", "", False),
    ("purchase", "ship.balance < book.price", "book = step(book, 'sail')", False),
])
def test_module_guard_needs_one_matching_action_and_operand_pair(creator, action, condition, extra_write, linked):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("货舱判断", "web", "2d")["id"]
    store.write_game_file(pid, "src/main.js", """
        import {createState, step} from './rules.js'
        let book = createState()
        function purchase() {
            const ship = book.freight
            if (ship.balance < book.price) return
            book = step(book, 'purchase')
            EXTRA_WRITE
        }
        window.__ruojingInspect = () => ({
            expanded: book.freight.expanded, freight: book.freight.balance, price: book.price
        })
    """.replace("EXTRA_WRITE", extra_write))
    store.write_game_file(pid, "src/rules.js", f"""
        export function createState() {{ return {{}} }}
        export function step(book, action) {{
            if (action === '{action}') {{
                const ship = book.freight
                if ({condition}) return book
            }}
            return book
        }}
        throw Error('static inspection must not import the module')
    """)
    start = dict(expanded=False, freight=2, price=5)
    report = _record(start, start)
    graph = WorldGraph()
    graph.observe("diagnostic", report)
    model = graph.finish(store.game_revision(pid), None)
    result = asyncio.run(node_bindings(services, pid, model, [("diagnostic", report)], "state:expanded"))
    plan, = result.experiments
    assert plan.condition == "freight < price"
    assert (plan.rule is not None) == linked
    if linked:
        assert (plan.rule.action, plan.rule.path, plan.rule.line) == ("purchase", "src/rules.js", 6)


@pytest.mark.parametrize("limit,after", [(None, None), (2, 3), (False, False), ("2", "2"), (2**53, 2**53)])
def test_unobservable_or_unstable_threshold_is_never_substituted(limit, after):
    report = _record(dict(hp=8, dist=1, reach=limit), dict(hp=7, dist=1, reach=after))
    probe = dict(field="dist", limitField="reach", op="<=", reversed=False, path="main.js", line=2, column=9)
    assert not exp.proposals(SimpleNamespace(node_id="state:hp"), [probe], [("diagnostic", report)])


def test_idle_requires_two_consistent_untouched_targets_and_no_condition_hits():
    def trial(value, hits=0):
        return exp.WorldTrial(after=value, true_count=hits, false_count=0, state_sha="a" * 64)

    unchanged = [trial(0)] * 2
    status = exp._idle_status
    assert status("changed", 0, unchanged, unchanged) == "supported"
    assert status("same", 0, unchanged, unchanged) == "counterexample"
    assert status("changed", 0, unchanged, [trial(False)] * 2) == "also_idle"
    assert status("changed", 0, unchanged, [trial(0), trial(False)]) == "unstable"
    assert status("changed", 0, unchanged, [trial(0, 1)] * 2) == "inconclusive"
    for action in ("not_crossed", "not_reached", "unstable"):
        assert status(action, 0, unchanged, unchanged) != "supported"
    request = dict(node_id="state:hp", expected_revision="a" * 64, expected_canvas_revision=None, plan_id="b" * 64)
    assert not WorldExperimentRequest(**request).compare_idle
    with pytest.raises(ValueError):
        WorldExperimentRequest(**request, compare_idle="true")


def test_receipt_rechecks_idle_status_even_with_an_updated_checksum(tmp_path):
    store = SimpleNamespace(project_dir=lambda _: tmp_path)
    path = exp._path(store, "p")
    path.parent.mkdir(exist_ok=True)
    def pair(value, yes=0, no=0):
        return [dict(after=value, true_count=yes, false_count=no, state_sha="f" * 64)] * 2

    items = [dict(plan_id="a" * 64, created_at="now", status="changed", control=pair(True, 1), variant=pair(False, 0, 1),
                  idle=dict(status="supported", control=pair(False), variant=pair(False), before=False))]
    def save():
        path.write_text(json.dumps(dict(items=items, checksum=exp._digest(items))), encoding="utf-8")

    save()
    assert exp._history(store, "p", [])[0].idle.status == "supported"
    items[0]["idle"]["variant"] = pair(True)
    save()
    warnings = []
    assert not exp._history(store, "p", warnings) and warnings


def test_browser_rejects_threshold_changed_only_during_the_comparison(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("时变范围", "web", "2d")
    if not services.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    store.write_game_file(pid, "index.html", """<!doctype html><output>8</output><script>
        let hp = 8, dist = 2, reach = 2
        addEventListener("keydown", event => {
            reach++
            if (dist <= reach) hp--
            reach--
            document.querySelector("output").textContent = hp
        })
        window.__ruojingInspect = () => ({hp, dist, reach})
    </script>""")
    revision = store.game_revision(pid)
    api = f"/api/projects/{pid}"
    recorded = creator.post(api + "/playtest-baselines/record", json=dict(
        name="出手距离", expected_revision=revision, seed=5, events=[dict(kind="key", code="Space")],
        expect=dict(area="progress", path="hp", value=7)))
    assert recorded.status_code == 201, recorded.text
    body = dict(expected_revision=revision, expected_canvas_revision=None, node_id="state:hp")
    plan, = creator.post(api + "/world-model/bindings", json=body).json()["experiments"]
    assert plan["limit_field"] == "reach" and plan["limit_value"] == 2
    response = creator.post(api + "/world-model/experiment", json=dict(body, plan_id=plan["id"], compare_idle=True))
    assert response.status_code == 400 and "实际判定" in response.json()["detail"], response.text
    assert not exp._path(store, pid).exists() and store.game_revision(pid) == revision


def test_dock_exact_price_matches_quickjs_and_no_input_in_real_browser(creator):
    available(creator)
    services = creator.app.state.services
    if not services.engine_for({"engine": "web"}).browser():
        pytest.skip("requires Chromium")
    record = asyncio.run(dock.measure(services, "exact"))
    assert dock.validate(record) == "supported"
    assert record["plan"]["condition"] == "freight < price"
    assert record["plan"]["rule"]["action"] == "purchase"
    result = record["plan"]["result"]
    assert result["control"][0]["rule"] == {"true_count": 0, "false_count": 1}
    assert result["variant"][0]["true_count"] == 1
    assert result["variant"][0]["rule"] == {"true_count": 0, "false_count": 0}
    assert record["plan"]["result"]["idle"]["control"][0]["after"] is False
    assert record["quickjs"]["control"]["expanded"] is True
    assert record["quickjs"]["variant"]["expanded"] is False
    bad = deepcopy(record)
    bad["quickjs"]["control"]["saving"] = 0
    with pytest.raises(ValueError, match="projection"):
        dock.validate(bad)
    bad = deepcopy(record)
    bad["before"]["completed"] = True
    with pytest.raises(ValueError, match="outcome"):
        dock.validate(bad)
    bad = deepcopy(record)
    for trial in bad["plan"]["result"]["variant"]:
        trial["rule"]["true_count"] = 1
    with pytest.raises(ValueError, match="browser mismatch"):
        dock.validate(bad)
