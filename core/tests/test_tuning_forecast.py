from ruojing import tuning_forecast
from test_canvas import creator
from test_tuning_impact import available, studio


def _request(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)

    def run(values, **extra):
        return creator.post(f"/api/projects/{pid}/game-mind/forecast",
                            json=dict(expected_revision=store.game_revision(pid),
                                      expected_canvas_revision=None, values=values) | extra)
    return store, pid, run


def test_joint_read_only_preview_preserves_approval_and_distinguishes_unknown_physics(creator):
    store, pid, run = _request(creator)
    revision = store.game_revision(pid)
    response = run(dict(jump_speed=500, gravity=800))
    assert response.status_code == 200, response.text
    report = response.json()
    assert report["revision"] == revision == store.game_revision(pid)
    assert "snapshot" not in report and not store.list_runs(pid)
    rows = {r["line"]: r for r in report["rows"]}
    assert rows[42]["status"] == "changed" and rows[42]["before"] is False and rows[42]["after"] is True
    assert rows[42]["fields"] == ["phase"] and rows[42]["rules"] == ["land"]
    assert rows[34]["status"] == "unknown" and rows[34]["fields"] == ["player.y"]
    assert rows[34]["after_range"] is None and set(rows[34]["parameters"]) == {"jump_speed", "gravity"}
    assert [(c["field"], c["threshold_changed"]) for c in report["checks"]] == [("phase", True), ("player.y", False)]
    assert run(dict(jump_speed=500), snapshot=revision).status_code == 422
    assert creator.post(f"/api/projects/{pid}/game-mind/impact", json={"values": {"gravity": 800}}).status_code == 422


def test_ranges_imports_shadowing_and_unknown_paths(creator):
    store, pid, run = _request(creator)
    store.write_game_file(pid, "index.html", '<script src="main.js"></script>')
    store.write_game_file(pid, "load.js", """import {loadTuning} from './vendor/ruojing-production.js'
export const config = await loadTuning()
export const scale = 2""")
    store.write_game_file(pid, "main.js", """import {config,scale} from './load.js'
const {jump_speed: jump} = config
const height = jump * scale - config.gravity
const a = height >= 250
const b = height < 900
const c = 100 / (config.gravity - 800) > 2
const d = custom(jump) > 1
const e = config[window.key] < 1
const f = height === 270
const other = config => config.jump_speed > 1
window.__ruojingInspect = () => ({a,b,c,d,e,f})""")
    result = run(dict(jump_speed=[500, 550], gravity=[790, 810]))
    assert result.status_code == 200, result.text
    rows = {r["line"]: r for r in result.json()["rows"]}
    assert {k: r["status"] for k, r in rows.items()} == {
        4: "possible", 5: "unchanged", 6: "unknown", 7: "unknown", 8: "unknown", 9: "possible"}
    assert {p["path"] for p in rows[4]["hops"]} == {"load.js", "main.js"}
    assert rows[4]["fields"] == ["a"] and rows[4]["before"] is False and rows[4]["after"] is None
    assert next(r for r in run(dict(jump_speed=550, gravity=800)).json()["rows"] if r["line"] == 4)["status"] == "changed"


def test_computed_gameplay_writes_and_deletion_abstain(creator):
    store, pid, run = _request(creator)
    for statement in ("config[window.key] = 20", "delete config.jump_speed", "config.jump_speed++",
                      "window.__ruojingSetTuning = (id, value) => { config[id] = value * 2 }"):
        store.write_game_file(pid, "index.html", '<script type="module">\n'
                              "import {loadTuning} from './vendor/ruojing-production.js'\n"
                              f"const config = await loadTuning()\n{statement}\n"
                              "const win = config.jump_speed >= 500\n</script>")
        result = run(dict(jump_speed=500)).json()
        comparison, = [r for r in result["rows"] if r["comparison"]]
        assert comparison["status"] == "unknown" and comparison["after"] is None
        assert any("改写" in warning for warning in result["warnings"])


def test_joint_static_cache_separates_proposed_ranges(creator, monkeypatch):
    _, _, run = _request(creator)
    queries = []
    query = tuning_forecast.web_navigation._query

    async def counted(*args):
        queries.append(args[-1])
        return await query(*args)

    monkeypatch.setattr(tuning_forecast.web_navigation, "_query", counted)
    for value, status in [(500, "changed"), (500, "changed"), ([450, 500], "possible")]:
        report = run(dict(jump_speed=value)).json()
        assert next(r for r in report["rows"] if r["line"] == 42)["status"] == status
    assert len(queries) == 2


def test_rejects_unknown_invalid_and_changed_inputs(creator, monkeypatch):
    store, pid, run = _request(creator)
    for values in [dict(bad=20), dict(jump_speed=[500, 400]), dict(gravity=731), dict(gravity=700)]:
        assert run(values).status_code == 409
    for values in [{}, dict(gravity=True), dict(jump_speed=[450, 500, 550])]:
        assert run(values).status_code == 422
    assert run(dict(gravity=750), expected_revision="a" * 64).status_code == 409

    async def change(*args):
        store.write_game_file(pid, "changed.js", "void 0")
        return {"rows": []}
    monkeypatch.setattr(tuning_forecast, "analyze_sources", change)
    assert run(dict(gravity=750)).status_code == 409
