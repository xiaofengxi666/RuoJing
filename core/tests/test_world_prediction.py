"""Candidate proposals must stay separate from confirmed browser runs."""
import asyncio
import json
import shutil
from types import SimpleNamespace

import pytest

from ruojing.play_lab import LabRequest
from ruojing.play_lab_search import Trace, action_key, next_route
from ruojing.playtesting import PlayStep
from ruojing.web_artifact import record_web_build
from ruojing.web_rules import run_rule_worker
from ruojing.world.forward import _STARTERS, _commands, _rules
from ruojing.world.prediction import _one_step, ordered_candidate
from test_canvas import creator
from test_dsl_headless_bots import HEALTHY
from test_play_lab import MODEL, REVISION, key, trial

START = {"phase": "playing", "score": 0}
LOST = {"phase": "lost", "score": 0}


def _route(code):
    return trial(1, [key(code)], [START, LOST]).scenario


def test_current_observations_require_independent_reports_same_seed_and_unambiguous_ends():
    assert action_key(key("ArrowUp")) == action_key(PlayStep.model_validate(key("ArrowUp").model_dump()))
    ref = trial(1, [key("ArrowLeft")], [START, LOST])
    routes = [_route("ArrowRight"), _route("ArrowUp")]
    a = trial(2, routes[1].steps, [START, dict(START, score=2)])
    b = trial(3, routes[1].steps, [START, dict(START, score=2)])

    def rank(*examples):
        return _one_step(routes, [ref], [("diagnostic", x.report) for x in examples], "score", "score")

    assert rank(a, a)[0] is None
    assert rank(a, b)[:3] == (1, 2, 0)
    b.report["scenario"]["seed"] = 1
    assert rank(a, b)[0] is None
    b.report["scenario"]["seed"] = 0
    b.report["steps"][0]["observation"]["state"]["score"] = 0
    assert rank(a, b)[:3] == (None, 0, 1)
    b.report["initial"] = dict(state=dict(START, inventory=None))
    assert rank(a, b)[2] == 0
    routes[1].steps[0].duration_ms += 1
    assert rank(a, b)[0] is None


def test_shadow_keeps_original_rank_changes_order_and_timeout_recovers(monkeypatch, tmp_path):
    ref = trial(1, [key("ArrowLeft")], [START, dict(LOST, score=2)])
    request = LabRequest(expected_revision=REVISION, ordering="shadow")
    services = SimpleNamespace(storage=SimpleNamespace(game_dir=lambda pid: tmp_path))
    default = next_route([ref], "score", "score", MODEL)
    reports = [("diagnostic", trial(i, [key("ArrowUp")], [START, dict(START, score=1)]).report) for i in (2, 3)]
    # The exact join always takes precedence. Use a nonterminal gain below the reference final score.

    def run():
        return asyncio.run(ordered_candidate(services, "p", request, [ref], "score", "score", MODEL, reports))
    route, decision = run()
    assert route == default and decision.strategy == "one_step" and decision.proposed > 1 and not decision.applied
    request.ordering = "rank"
    route, applied = run()
    assert route.steps[0].key == "ArrowUp" and applied.applied and applied.candidate_key == decision.candidate_key
    async def timeout(*args):
        raise TimeoutError
    monkeypatch.setattr("ruojing.world.forward.predict", timeout)
    route, decision = run()
    assert route == default and decision.strategy == "fallback" and "超时" in decision.reason


def test_old_full_actions_are_opt_in_and_cannot_displace_a_current_exact_path(monkeypatch, tmp_path):
    services = SimpleNamespace(storage=SimpleNamespace(game_dir=lambda pid: tmp_path))
    ref = trial(1, [key("ArrowLeft")], [START, LOST])
    request = LabRequest(expected_revision=REVISION, ordering="rank")
    history = [_route("ArrowUp")]
    monkeypatch.setattr("ruojing.world.prediction.previous_routes", lambda *args: history)

    def choose(reports=()):
        return asyncio.run(ordered_candidate(services, "p", request, [ref], "win", "score", MODEL, reports))

    assert choose()[0].steps[0].key == "ArrowRight"
    request.prefer_previous = True
    route, choice = choose()
    assert choice.strategy == "previous_inputs" and route.steps[0].key == "ArrowUp"
    history[0].seed = 1
    assert choose()[0].steps[0].key == "ArrowRight"
    history[0].seed = 0
    won = trial(3, [key("ArrowDown")], [START, dict(START, phase="won")])
    route, choice = choose([("diagnostic", won.report)])
    assert choice.strategy == "observed" and route.steps[0].key == "ArrowDown"


def test_distinct_tails_do_not_multiply_the_number_of_supporting_reports():
    ref = trial(1, [key("ArrowLeft")], [START, LOST])
    reports = [("diagnostic", trial(i, [key("ArrowUp")], [START, dict(START, score=1)]).report) for i in (2, 3)]
    routes = [_route("ArrowRight"), _route("ArrowUp"), _route("ArrowUp")]
    routes[-1].steps.append(key("Space"))
    assert _one_step(routes, [ref], reports, "score", "score")[:3] == (1, 2, 0)


def _template(svc, suffix):
    project = svc.storage.create_project("探索试点", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    game = svc.storage.game_dir(pid)
    shutil.copytree(_STARTERS / ("tpl_00000000" + suffix) / "game", game, dirs_exist_ok=True)
    return pid, game


def test_courier_real_browser_prefers_delivery_but_cannot_confirm_without_replay(creator):
    svc = creator.app.state.services
    pid, game = _template(svc, "d311")
    api = f"/api/projects/{pid}"
    body = dict(name="原地向左", seed=17, steps=[
        dict(action="click", selector="#start", label="出发", duration_ms=200),
        dict(action="key", key="ArrowLeft", label="左", duration_ms=1900)])
    ordinary = creator.post(api + "/playtests", json=body)
    assert ordinary.status_code == 200 and ordinary.json()["ok"], ordinary.text
    args = dict(expected_revision=svc.storage.game_revision(pid), goal="win", ordering="rank", budget=3)
    response = creator.post(api + "/play-lab", json=args)
    assert response.status_code == 200, response.text
    result = response.json()
    choice, = result["decisions"]
    assert choice["strategy"] == "quickjs" and choice["applied"], result
    assert choice["logic_seed"] == 3668339987 and result["seed"] == 17 and choice["hz"] == 30
    assert result["status"] != "confirmed" and len(result["trials"]) == 2
    assert "ArrowUp" in result["trials"][1]["actions"][-1]
    report = game.parent / "runtime/playtests" / result["trials"][1]["id"] / "report.json"
    assert json.loads(report.read_bytes())["steps"][-1]["observation"]["state"]["delivered"] == 1
    assert not svc.storage.baselines.regression_items(pid)
    assert creator.get(api + "/world-model").json()["lab"]["decisions"] == result["decisions"]
    (game / "src/main.js").write_text("// changed", encoding="utf-8")
    with pytest.raises(ValueError):
        _rules(game, 17, {})


def test_courier_pending_held_and_single_boost():
    root = _STARTERS / "tpl_00000000d311/game"
    payload, _ = _rules(root, 17, {})
    steps = [PlayStep(action="click", selector="#start", label="start", duration_ms=100),
             key("ArrowUp").model_copy(update={"duration_ms": 0}), key("Space"),
             PlayStep(action="wait", label="wait", duration_ms=2000),
             key("ArrowRight").model_copy(update={"duration_ms": 2200})]
    commands = _commands("courier", SimpleNamespace(steps=steps))
    path, = asyncio.run(run_rule_worker(dict(payload, routes=[commands]), mode="lab"))["paths"]
    assert path[0]["phase"] == "ready" and path[1]["phase"] == "playing"
    assert path[3]["boosts"] == 1 and path[4]["node"] == "orchard" and path[4]["delivered"] == 1
    assert path[5]["node"] == "spring" and path[5]["moving"] and path[5]["delivered"] == 2
    assert _commands("courier", SimpleNamespace(steps=[key("Enter")])) is None


def test_harbor_uses_live_tuning_and_stage_for_the_same_script(tmp_path):
    game = tmp_path / "harbor"
    shutil.copytree(_STARTERS / "tpl_00000000ad01/game", game)
    route = json.loads((game / "playtests/rules.json").read_bytes())["routes"][0]
    values = []
    for power, pressure in [(100, 100), (70, 150)]:
        file = game / "tuning.json"
        config = json.loads(file.read_bytes())
        for parameter in config["parameters"]:
            if parameter["id"] in ("power", "pressure"):
                parameter["value"] = dict(power=power, pressure=pressure)[parameter["id"]]
        file.write_text(json.dumps(config), encoding="utf-8")
        payload, metadata = _rules(game, 1, dict(stage=0, portrait=False))
        assert (payload["config"]["power"], payload["config"]["pressure"]) == (power, pressure)
        assert payload["config"]["stage"] == 0 and metadata["hz"] == 10
        actions = [a for a, times in zip(route["actions"], route["repetitions"]) for _ in range(times)]
        from ruojing.rule_worker import load_rules
        run = load_rules(payload["source"])
        run(payload["seed"], json.dumps(payload["config"]))
        for action in actions:
            final = json.loads(run(None, json.dumps(action)))
        values.append((final["phase"], final["kills"], final["life"], metadata["config_sha"]))
    assert values[0][:3] == ("won", 29, 3) and values[1][:3] != values[0][:3]
    assert values[0][3] != values[1][3]


def test_harbor_browser_start_select_aim_deploy_matches_rule_worker(creator):
    from ruojing.world.forward import _web
    svc = creator.app.state.services
    pid, game = _template(svc, "ad01")
    steps = json.loads((game / "playtests/desktop.json").read_bytes())["steps"][:4]
    body = dict(name="开局部署", seed=73, steps=[{k: v for k, v in step.items() if k in
                {"label", "action", "selector", "key"}} for step in steps])
    response = creator.post(f"/api/projects/{pid}/playtests", json=body)
    assert response.status_code == 200 and response.json()["ok"], response.text
    path = svc.storage.project_dir(pid) / response.json()["directory"] / "report.json"
    ref = Trace.read(json.loads(path.read_bytes()))
    assert ref.final["count"] == 3 and ref.final["phase"] == "run"
    metadata, batches, checked = asyncio.run(_web(game, ref, [ref.scenario]))
    assert (metadata["logic_seed"], metadata["hz"], metadata["mapping"]) == (73, 10, "harbor-v1")
    assert checked[2]["selected"] == 2 and checked[3]["aim"] and all(s[-1]["count"] == 3 for s in batches[0])
    ref.report["steps"][-1]["observation"]["state"]["count"] = 0
    with pytest.raises(ValueError, match="browser disagrees"):
        asyncio.run(_web(game, ref, [ref.scenario]))


def test_dsl_collection_requires_build_and_uses_only_compiled_trace(creator):
    from ruojing.world.dsl_prediction import predict_coins
    from ruojing.world.forward import _evaluate
    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("拾币", "dsl", "2d")
    engine, pid = svc.engine_for(project), project["id"]
    if not engine.compiler_cmd() or not engine.browser():
        pytest.skip("requires rjc and Chromium")
    svc.ensure_scaffold(pid)
    store.write_game_file(pid, "main.rj", HEALTHY)
    build = asyncio.run(engine.export(store.game_dir(pid), target="web"))
    assert build.ok, build.log
    record_web_build(store, pid, store.source_revision(pid), build.details["web_files"])
    steps = [key("ArrowRight").model_copy(update={"duration_ms": 750}),
             key("ArrowDown").model_copy(update={"duration_ms": 500})]
    response = creator.post(f"/api/projects/{pid}/playtests", json=dict(name="向下", seed=0,
                           steps=[s.model_dump() for s in steps]))
    assert response.status_code == 200 and response.json()["ok"], response.text
    report = store.project_dir(pid) / response.json()["directory"] / "report.json"
    ref = Trace.read(json.loads(report.read_bytes()))
    up = ref.scenario.model_copy(update={"steps": [steps[0], steps[1].model_copy(update={"key": "ArrowUp"})]})
    async def run():
        return await predict_coins(svc, pid, ref, [ref.scenario, up])
    metadata, paths, checked = asyncio.run(run())
    assert metadata["hz"] == 60 and paths[0][0][-1]["score"] == 0
    assert paths[1][0][-1] == dict(score=1, phase="over", result="win")
    choice = _evaluate(metadata, paths, "win", None, checked)
    assert choice["strategy"] == "dsl" and choice["index"] == 1
    (store.project_dir(pid) / "runtime/dsl-web-build.json").write_text("{}")
    with pytest.raises(ValueError):
        asyncio.run(run())
