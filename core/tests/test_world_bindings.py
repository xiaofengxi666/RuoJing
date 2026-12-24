"""Static references belong to the requested game snapshot, separate from real observations."""
import asyncio
import json

from ruojing import web_navigation
from ruojing.runtime.tools import ToolContext, registry
from ruojing.world_bindings import node_bindings
from ruojing.world_model import WorldGraph
from test_canvas import creator
from test_tuning_impact import available, studio
from test_world_model import _report


def lookup(client, pid, node, **extra):
    url = f"/api/projects/{pid}/world-model"
    model = client.get(url).json()
    return client.post(url + "/bindings", json=dict(node_id=node, expected_revision=model["revision"],
                       expected_canvas_revision=model["canvas_revision"]) | extra)


def test_inline_parameter_and_state_links_do_not_mutate_the_graph(creator):
    available(creator)
    store = creator.app.state.services.storage
    pid = studio(store)
    url = f"/api/projects/{pid}/world-model"
    before = creator.get(url).json()
    response = lookup(creator, pid, "tuning:jump_speed")
    assert response.status_code == 200, response.text
    config, trajectory, landing = response.json()["sites"]
    assert config["path"] == "tuning.json" and config["kind"] == "config"
    assert (trajectory["path"], trajectory["line"], trajectory["fields"]) == ("index.html", 34, ["player.y"])
    assert (landing["line"], landing["fields"], landing["rules"]) == (42, ["phase"], ["land"])
    positions = lookup(creator, pid, "state:player.y").json()["sites"]
    assert {p["line"] for p in positions if p["kind"] == "write"} == {20, 34}
    keys = lookup(creator, pid, "key:Space").json()["sites"]
    assert [(s["event"], s["line"], s["kind"]) for s in keys] == [
        ("keydown", 26, "key"), ("keyup", 40, "key")]
    assert creator.get(url).json() == before and not store.list_runs(pid)
    assert not store.baselines.replay_path(pid).exists()


def test_symbol_identity_aliases_conditions_and_handler_scope(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = studio(store)
    store.write_game_file(pid, "index.html", '<script type="module" src="src/main.js"></script>')
    store.write_game_file(pid, "src/main.js", """let mode = 'playing', distance = 0, delay = 0
const hero = {pos: {y: 0}}, enemy = {pos: {y: 0}}
function miss(mode) { mode = 'lost'; enemy.pos.y++ }
function hit() {
  if (delay > 0) return
  if (distance < 3) mode = 'won'
  const tag = '🪁'; hero.pos.y++
}
function fire(e) { if (e.code === 'Space') hit() }
window.addEventListener('keydown', fire)
window.addEventListener('keyup', e => { if (e.code === 'KeyA') miss() })
window.__ruojingInspect = () => ({ phase: mode, player: hero.pos, cooldown: delay, distance })
throw Error("never execute the game")
""")
    store.write_game_file(pid, "src/other.js", "let mode; mode = 'lost'; // mode = 'won'")
    data = lookup(creator, pid, "state:phase").json()
    write, = [s for s in data["sites"] if s["kind"] == "write"]
    assert write["symbol"] == "hit" and write["line"] == 6
    assert set(write["fields"]) == {"cooldown", "distance"}
    assert not data["transitions"]
    key, = lookup(creator, pid, "key:Space").json()["sites"]
    assert key["event"] == "keydown" and key["symbol"] == "fire"
    entry, = [s for s in lookup(creator, pid, "state:player.y").json()["sites"] if s["kind"] == "write"]
    assert entry["line"] == 7 and entry["column"] == len("  const tag = '🪁'; hero.pos.".encode("utf-16-le")) // 2 + 1
    ctx = ToolContext(services, pid, role="designer")
    ok, result = asyncio.run(registry.call(ctx, "read_project", {"world_focus": "state:phase"}, ["read_project"]))
    assert ok and "never execute" not in result.text
    assert write in json.loads(result.text)["world_model"]["bindings"]["sites"]


def test_binding_skips_unreadable_sources_and_rejects_unknown_or_stale_nodes(creator, monkeypatch):
    svc = creator.app.state.services
    store = svc.storage
    pid = studio(store)
    url = f"/api/projects/{pid}/world-model/bindings"
    body = dict(expected_revision=store.game_revision(pid), expected_canvas_revision=None, node_id="state:phase")
    assert creator.post(url, json=body, headers={"Authorization": ""}).status_code == 401
    assert creator.post(url, json=body | dict(node_id="state:made_up")).status_code == 409
    assert creator.post(url, json=body | dict(expected_revision="0"*64)).status_code == 409
    assert creator.post(url, json=body | dict(expected_canvas_revision="0"*64)).status_code == 409
    with monkeypatch.context() as patch:
        patch.setattr(web_navigation, "_runtime", lambda settings: None)
        data = creator.post(url, json=body).json()
        assert not data["sites"] and data["warnings"]
    available(creator)

    async def change(*args):
        store.write_game_file(pid, "index.html", "<p>changed</p>")
        return dict(sites=[], warnings=[])

    monkeypatch.setattr(web_navigation, "_query", change)
    assert creator.post(url, json=body).status_code == 409


def test_transition_counts_use_original_attempts_with_site_inputs_and_no_op_outcomes(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("出手", "web", "2d")["id"]
    store.write_game_file(pid, "game.ts", """
let hp = 8, distance = 0, cooldown = 0
function swing() {
  const canHit = distance <= 2
  if (cooldown > 0) return
  if (canHit) hp--
}
window.__ruojingInspect = () => ({hp, distance, cooldown})
""")
    graph, reports = WorldGraph(), []
    for i in range(12):
        start = dict(hp=8, distance=3 if i == 9 else 1, cooldown=0, phase="playing")
        if i == 10:
            del start["distance"]
        if i == 11:
            del start["hp"]
        end = dict(start, hp=7 if i == 3 else 8)
        report = _report(f"r{i}", start, end)
        graph.observe("task", report)
        reports.append(("task", report))
    model = graph.finish(store.game_revision(pid), None)
    result = asyncio.run(node_bindings(services, pid, model, reports, "state:hp"))
    assert result.comparable_count == 11 and result.unknown_count == 1
    common, far, missing = result.transitions
    assert (common.action, common.device, common.duration_ms) == ("key:Space", "desktop", 90)
    assert common.context == dict(phase="playing", distance=1, cooldown=0)
    assert [(o.after, o.count, o.route, o.step) for o in common.outcomes] == [(8, 8, "r0", 1), (7, 1, "r3", 1)]
    assert far.context["distance"] == 3 and missing.missing == ["distance"]
    assert any("不同结果" in s for s in result.warnings)
    assert result.contrast is None


def test_only_matched_inputs_with_one_code_backed_difference_can_suggest_a_replay(creator):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("命中距离", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", """<script>
    let hp = 10, dist = 0, cooldown = 0
    function swing() { if (cooldown === 0 && dist <= 2) hp-- }
    window.__ruojingInspect = () => ({hp, dist, cooldown})
    </script>""")
    graph, reports = WorldGraph(), []
    for i in (2, 3):
        start = dict(dist=i, cooldown=0, hp=10)
        report = _report(f"r{i}", start, dict(start, hp=9 if i == 2 else 10))
        graph.observe("task", report)
        reports.append(("task", report))
    model = graph.finish(store.game_revision(pid), None)

    def inspect():
        return asyncio.run(node_bindings(services, pid, model, reports, "state:hp"))

    view = inspect()
    assert view.contrast.model_dump() == dict(field="dist", seed=7, first=0, second=1)
    assert view.expert_view()["contrast_field"] == "dist"
    report["scenario"]["seed"] = 0
    assert inspect().contrast is None
    report["scenario"]["seed"] = 7
    report["initial"]["state"]["cooldown"] = 3
    assert inspect().contrast is None


def test_selector_identity_and_agent_file_permissions(creator, monkeypatch):
    available(creator)
    services = creator.app.state.services
    store = services.storage
    pid = studio(store)
    store.write_game_file(pid, "private.js", """let phase = 'playing'
function secretSwing() { phase = 'won' }
window.__ruojingInspect = () => ({ phase })
""")
    store.write_game_file(pid, "index.html", """<script>
const start = document.querySelector('[data-action=start]')
start.addEventListener('click', begin)
document.querySelector('[data-action=restart]').onclick = begin
function begin() {}
</script>""")
    report = _report("click", dict(phase="ready"), dict(phase="playing"))
    report["steps"][0]["action"] = dict(action="click", selector='[data-action="start"]')
    report["scenario"]["steps"] = [report["steps"][0]["action"]]
    graph = WorldGraph()
    graph.observe("task", report)
    model = graph.finish(store.game_revision(pid), None)
    node, = model.action_stats
    result = asyncio.run(node_bindings(services, pid, model, [("task", report)], node))
    site, = result.sites
    assert (site.path, site.line, site.symbol, site.event) == ("index.html", 5, "begin", "click")
    assert "secretSwing" in lookup(creator, pid, "state:phase").text
    from ruojing.runtime import permissions
    original = permissions.evaluate

    def scoped(ctx, name, args):
        if name == "read_file" and args.get("path") == "private.js":
            return permissions.Decision("deny", "excluded", "test")
        return original(ctx, name, args)

    monkeypatch.setattr(permissions, "evaluate", scoped)
    ctx = ToolContext(services, pid, role="designer")
    ok, result = asyncio.run(registry.call(ctx, "read_project", {"world_focus": "state:phase"}, ["read_project"]))
    assert ok and not json.loads(result.text)["world_model"]["bindings"]["sites"]
    assert "secretSwing" not in result.text and not ctx.state.get("file_revisions")
