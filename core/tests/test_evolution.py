import asyncio
import json
from pathlib import Path

import pytest

from conftest import creator_client
from ruojing.evolution_search import Experiment, EvolutionRequest, improvement_issue, neighbors
from ruojing.game_tuning import TuningParameter, parse_tuning
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import content_revision
from ruojing.tools.playtest import verified_playtest_report
from test_play_lab import REVISION, key, trial

FIXTURE = Path(__file__).parent / "fixtures/evolution"
ORIGINAL = (FIXTURE / "tuning.json").read_bytes()


def test_neighbors_stay_on_grid_and_prefer_small_changes():
    parameter = TuningParameter(id="bonus", name="连续奖励", value=0.3, min=0.1, max=0.5, step=0.1)
    assert neighbors(parameter) == [0.2, 0.4]
    assert neighbors(parameter.model_copy(update={"value": 0.5})) == [0.4, 0.3]
    assert neighbors(parameter.model_copy(update={"value": 0.1})) == [0.2, 0.3]
    assert neighbors(parameter.model_copy(update={"min": 0.3, "max": 0.4})) == [0.4]


def sample(number, outcome="playing", score=2, start=0):
    return trial(number, [key("ArrowRight")], [dict(phase="ready", score=start), dict(phase=outcome, score=score)])


def test_score_does_not_reward_higher_starting_score_or_destroyed_win():
    won = sample(1, "won")
    for other in (sample(2, "lost", 20), sample(3, "won", 4, 2), sample(4, "playing", 4)):
        assert improvement_issue(won, other, "score", "score")
    assert not improvement_issue(won, sample(5, "won", 4), "score", "score")
    assert improvement_issue(sample(6, "lost"), sample(7), "win", "score")


def test_experiment_rechecks_control_candidate_and_a_second_win():
    def check(*traces, guard=None):
        run = Experiment(EvolutionRequest(expected_revision=REVISION), parse_tuning(ORIGINAL), ORIGINAL,
                         traces[0].scenario, guard)
        for trace in traces:
            run.add(trace)
        return run.result()

    first, lower, higher, control, replay = sample(1), sample(2, score=1), sample(3, score=3), sample(4), sample(5, score=3)
    result = check(first, lower, higher, control, replay)
    assert result.status == "confirmed" and result.best_index == 2 and result.goal == "score"
    assert check(first, lower, sample(3), control).status == "not_found"
    assert check(first, lower, higher, sample(4, score=4), replay).status == "unstable"
    assert check(first, lower, higher, control, sample(5, score=3, start=1)).status == "unstable"
    with pytest.raises(ValueError, match="不完整"):
        check(first, lower, higher, control)
    loss = check(first, lower, higher, control, replay, sample(6, "won"), sample(7, "lost"), guard=first.scenario)
    assert loss.status == "regression"


def project_for(services):
    store = services.storage
    project = store.create_project("星灯接力", "web", "2d")
    pid = project["id"]
    for path in FIXTURE.iterdir():
        store.write_game_bytes(pid, path.name, path.read_bytes())
    return pid, f"/api/projects/{pid}", store.game_revision(pid)


def record(client, base, revision, name, selectors, phase):
    events = [dict(kind="click", selector="#" + selector) for selector in ["start", *selectors]]
    response = client.post(base + "/playtest-baselines/record", json=dict(name=name, device="desktop", seed=0,
        expected_revision=revision, events=events, expect=dict(area="ending", path="phase", value=phase)))
    assert response.status_code == 201, response.text


def test_evolution_only_accepts_verified_routes_and_known_parameters(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, revision = project_for(services)
        url = base + "/evolution"
        body = dict(expected_revision=revision)
        assert client.get(url, headers={"Authorization": ""}).status_code == 401
        assert client.get(url).json() is None
        for invalid in [dict(values={"energy_reward": 5}), dict(parameter_id="../game"), dict(goal="fun"), dict(route_id="id")]:
            assert client.post(url, json={**body, **invalid}).status_code == 422
        assert client.post(url, json=dict(expected_revision=REVISION)).status_code == 409
        assert client.post(url, json=body).status_code == 400
        assert client.post(url, json={**body, "parameter_id": "missing"}).status_code == 400
        fake = {**body, "evidence_id": "pt_" + "1" * 32}
        assert client.post(url + "/apply", json=fake).status_code == 409
        assert client.post(url + "/apply", json={**fake, "value": 5}).status_code == 422
        assert services.storage.game_revision(pid) == revision


def test_edit_during_experiment_discards_the_staged_result(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        pid, base, revision = project_for(services)
        monkeypatch.setattr("ruojing.evolution._inputs", lambda *_: (sample(1).scenario, None))
        monkeypatch.setattr(type(services.engine_for(store.get_project(pid))), "browser", lambda *_: "test-browser")

        async def changed(browser, playable, output, route, **options):
            assert playable != store.game_dir(pid) and (playable / "tuning.json").read_bytes() == ORIGINAL
            store.write_game_file(pid, "index.html", "<p>用户新版本</p>")
            return {}

        monkeypatch.setattr("ruojing.evolution.run_scenario", changed)
        response = client.post(base + "/evolution", json=dict(expected_revision=revision))
        assert response.status_code == 409 and "已变化" in response.json()["detail"]
        assert not (store.project_dir(pid) / "runtime/last-evolution.json").exists()
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL


def test_static_embedded_settings_are_not_treated_as_loaded_tuning(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        pid, base, _ = project_for(services)
        if not services.engine_for(store.get_project(pid)).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        html = (FIXTURE / "index.html").read_text("utf-8")
        store.write_game_file(pid, "index.html", html.replace("fetch('tuning.json').then(response => response.json())",
            "Promise.resolve(" + ORIGINAL.decode("utf-8") + ")"))
        revision = store.game_revision(pid)
        record(client, base, revision, "内置参数", ["light", "light"], "lost")
        response = client.post(base + "/evolution", json=dict(expected_revision=revision))
        assert response.status_code == 400 and "加载本次 tuning.json" in response.json()["detail"]
        assert client.get(base + "/evolution").json() is None


def test_builtin_sorting_game_can_recover_a_loss_without_changing_its_inputs(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        if not services.engines["web"].browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        copy = client.post("/api/templates/tpl_000000001001/remix", json={"name": "果酱分拣对照"})
        assert copy.status_code == 201, copy.text
        pid = copy.json()["project"]["id"]
        base = f"/api/projects/{pid}"
        revision = services.storage.game_revision(pid)
        events = [dict(kind="click", selector="#start"), *[dict(kind="key", code="Digit" + digit) for digit in "123321"]]
        baselines = services.storage.baselines.list(pid)
        paired = client.post(base + "/playtest-branches", json=dict(expected_revision=revision, events=events,
            fork_index=5, replacement=dict(kind="key", code="Digit1")))
        assert paired.status_code == 200, paired.text
        assert paired.json()["status"] == "changed"
        routes = client.get(base + "/world-model").json()["routes"]
        source = next(item["id"] for item in routes if item["report_url"] == paired.json()["original"]["report_url"])
        response = client.post(base + "/evolution", json=dict(expected_revision=revision, goal="win",
            route_id=source, parameter_id="error_limit"))
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "confirmed", result
        assert [(item["value"], item["phase"]) for item in result["trials"]] == [
            (2, "lost"), (1, "lost"), (3, "won"), (2, "lost"), (3, "won"), (2, "won"), (3, "won")]
        assert services.storage.game_revision(pid) == revision
        assert services.storage.baselines.list(pid) == baselines


def test_real_evolution_stages_replays_adopts_and_undoes_exact_bytes(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        pid, base, revision = project_for(services)
        if not services.engine_for(store.get_project(pid)).browser():
            pytest.skip("需要已安装的 Chromium/Edge/Chrome")
        record(client, base, revision, "普通充能", ["light", "light"], "lost")
        record(client, base, revision, "聚光路线", ["focus", "light"], "won")
        url = base + "/evolution"
        body = dict(expected_revision=revision)
        response = client.post(url, json=body)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "confirmed" and result["goal"] == "win" and result["seed"] == 0
        assert result["parameter"]["id"] == "energy_reward" and result["guard_name"] == "聚光路线"
        trials = result["trials"]
        assert [item["value"] for item in trials] == [2, 1, 3, 2, 3, 2, 3]
        assert [item["phase"] for item in trials] == ["lost", "lost", "won", "lost", "won", "won", "won"]
        assert all(item["frame_url"] for item in trials)
        assert client.get(url).json() == result
        assert store.game_revision(pid) == revision and not store.history.list(pid)
        assert len(client.get(base + "/world-model").json()["routes"]) == 2
        best = trials[result["best_index"]]
        context = ToolContext(services, pid, role="designer")

        def expert(focus):
            ok, output = asyncio.run(registry.call(context, "read_project", {"world_focus": focus}, ["read_project"]))
            assert ok, output.text
            return json.loads(output.text)["world_model"]

        preview = expert("tuning:energy_reward")["evolution"]
        assert preview["recommendation"] == best["id"] and preview["scope"] == "choice_preview"
        assert "evolution" not in expert("tuning:rounds")
        adopt = {**body, "evidence_id": best["id"]}
        assert client.post(url + "/apply", json={**adopt, "evidence_id": trials[1]["id"]}).status_code == 409
        runtime = store.project_dir(pid) / "runtime"
        path = runtime / "last-evolution.json"
        saved = path.read_bytes()
        receipt = json.loads(saved)
        receipt["reports"].pop()
        path.write_text(json.dumps(receipt), "utf-8")
        assert client.post(url + "/apply", json=adopt).status_code == 409
        path.write_bytes(saved)
        folder = runtime / "playtests" / best["id"]
        raw = (folder / "report.json").read_bytes()
        with pytest.raises(ValueError, match="交付"):
            verified_playtest_report(store, pid, best["id"], content_revision(raw))
        frame = folder / json.loads(raw)["screenshots"][-1]["file"]
        pixels = frame.read_bytes()
        frame.write_bytes(b"broken")
        assert client.get(url).status_code == 409
        assert "evolution" not in expert("*")
        assert client.post(url + "/apply", json=adopt).status_code == 409
        frame.write_bytes(pixels)
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
        applied = client.post(url + "/apply", json=adopt)
        assert applied.status_code == 200, applied.text
        assert applied.json()["parameters"][0]["value"] == 3 and applied.json()["can_undo"]
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL.replace(b'"value":2', b'"value":3', 1)
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[1] == json.loads(raw)["evolution"]["tuning_sha"]
        assert client.get(url).json() is None and client.post(url + "/apply", json=adopt).status_code == 409
        assert store.history.list(pid)[0]["kind"] == "game_tuning"
        undo = client.post(base + "/game-tuning/undo", json=dict(expected_revision=applied.json()["current_revision"]))
        assert undo.json()["current_revision"] == revision
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
        assert len(store.baselines.list(pid)) == 2
