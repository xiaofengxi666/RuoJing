import asyncio
import json
import os
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from pydantic import ValidationError

from conftest import creator_client
from ruojing.experience_goals import goal_progress
from ruojing.game_tuning import parse_tuning
from ruojing.play_exploration import ExploreRequest, ExploreRun, Plan
from ruojing.runtime import jiuwenswarm_team as team
from test_evolution import ORIGINAL, project_for, record, sample
from test_play_lab import REVISION


def test_rule_and_team_registry_filters_and_bills():
    doc = parse_tuning(ORIGINAL)
    request = ExploreRequest(source="swarmflow", goal="score", expected_revision=REVISION,
                             expected_snapshot="2" * 64, parameter_id="energy_reward")
    plan = Plan(request, doc, ORIGINAL, None, [])
    reference = sample(1)
    run = ExploreRun.model_construct(request=request)

    def suggest(a, b, x=30, y=20):
        run.team = team.TeamReply(proposals=[dict(value=a), dict(value=b)],
                                  calls={"minimal": x, "contrast": y}, spent=(x or 0) + y)
        return plan.candidates(run, reference)

    registry, excluded, tokens, _ = suggest(3, 3)
    assert list(registry.values()) == [(3, ["minimal", "contrast"])] and not excluded and tokens == 50
    assert len(suggest(2.5, 123)[1]) == 2
    assert suggest(3, 5, None)[0:3] == ({}, [], None)
    assert suggest(3, 5, 5000)[0:3] == ({}, [], 5020)
    for proposal in [dict(value=True), dict(value="3"), dict(value=3, file="index.html"), dict(value=float("inf"))]:
        with pytest.raises(ValidationError):
            team.Proposal.model_validate(proposal)


@contextmanager
def local_model(monkeypatch):
    barrier = threading.Barrier(2, timeout=6)
    requests = []

    class Model(BaseHTTPRequestHandler):
        def do_POST(self):
            prompt = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            requests.append(prompt)
            barrier.wait()
            body = json.dumps(dict(choices=[dict(message=dict(content='{"value": 3}'))],
                                   usage=dict(prompt_tokens=70, completion_tokens=10, total_tokens=80))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)

    with ThreadingHTTPServer(("127.0.0.1", 0), Model) as server:
        monkeypatch.setenv("RUOJING_SWARM_BASE_URL", f"http://127.0.0.1:{server.server_port}/v1")
        monkeypatch.setenv("RUOJING_SWARM_MODEL", "fixture")
        monkeypatch.delenv("RUOJING_SWARM_API_KEY", raising=False)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield requests
        finally:
            server.shutdown()
            thread.join()


@pytest.mark.skipif(not os.getenv("RUOJING_AGENT_CORE"), reason="需要独立的官方 SwarmFlow 测试环境")
def test_official_swarmflow_runs_in_parallel_against_local_responder(monkeypatch):
    with local_model(monkeypatch) as requests:
        answer = asyncio.run(team.propose("test-team", "score", parse_tuning(ORIGINAL).parameters[0],
                                           dict(won=True, lost=False, score=6), 4096))
    assert len(requests) == 2 and requests[0] != requests[1]
    assert answer.accounted() == 160 and [item.value for item in answer.proposals] == [3, 3]
    assert "星灯" not in json.dumps(requests, ensure_ascii=False)


def test_exploration_current_scope_and_auth(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, revision = project_for(services)
        url = base + "/play-exploration"
        assert client.get(url, headers={"Authorization": ""}).status_code == 401
        state = client.get(url).json()
        assert state["latest"] is None
        body = dict(expected_revision=revision, expected_snapshot=state["snapshot"], parameter_id="energy_reward")
        assert client.post(url, json={**body, "source": "external"}).status_code == 422
        assert client.post(url, json={**body, "token_budget": 1}).status_code == 422
        assert client.post(url, json={**body, "value": 4}).status_code == 422
        assert client.post(url, json={**body, "expected_snapshot": "0" * 64}).status_code == 409
        assert client.post(url, json=body).status_code == 400
        assert services.storage.game_revision(pid) == revision


def test_explore_real_browser_choice_and_proof(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        store = services.storage
        pid, base, revision = project_for(services)
        if not services.engines["web"].browser():
            pytest.skip("需要 Edge/Chrome")
        record(client, base, revision, "聚光路线", ["focus", "light"], "won")
        url = base + "/play-exploration"
        snapshot = goal_progress(store, pid).snapshot
        expected = dict(expected_revision=revision, expected_snapshot=snapshot)
        body = dict(**expected, parameter_id="energy_reward")

        async def unexpected(*args):
            raise AssertionError("already won")

        monkeypatch.setattr(team, "propose", unexpected)
        kept = client.post(url, json={**body, "source": "swarmflow"})
        assert kept.status_code == 200, kept.text
        assert kept.json()["status"] == "kept" and kept.json()["tokens"] == 0
        response = client.post(url, json={**body, "source": "local", "goal": "score"})
        assert response.status_code == 200, response.text
        compared = response.json()
        assert compared["status"] == "compared" and compared == client.get(url).json()["latest"]
        assert [t["value"] for t in compared["trials"]] == [2, 1, 3]
        choice = dict(**expected, evidence_id=compared["trials"][-1]["evidence_id"])
        assert client.post(url + "/apply", json=choice).status_code == 409
        verified = client.post(url + "/verify", json=choice)
        assert verified.status_code == 200, verified.text
        assert verified.json()["status"] == "verified" and len(verified.json()["checks"]) == 3
        report = store.project_dir(pid) / "runtime/playtests" / choice["evidence_id"] / "report.json"
        raw = report.read_bytes()
        report.write_bytes(raw + b" ")
        assert client.post(url + "/apply", json=choice).status_code == 409
        damaged = client.get(url).json()
        assert damaged["latest"] is None and damaged["warning"]
        report.write_bytes(raw)
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
        assert not (store.project_dir(pid) / "runtime/last-evolution.json").exists()
        applied = client.post(url + "/apply", json=choice)
        assert applied.status_code == 200 and applied.json()["can_undo"], applied.text
        assert client.post(url + "/apply", json=choice).status_code == 409
        undo = client.post(base + "/game-tuning/undo", json=dict(expected_revision=applied.json()["current_revision"]))
        assert undo.json()["current_revision"] == revision
        assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL


@pytest.mark.skipif(not os.getenv("RUOJING_AGENT_CORE"), reason="需要独立的官方 SwarmFlow 测试环境")
def test_browser_reuses_failed_local_observation_and_checks_team_answer(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client, local_model(monkeypatch) as requests:
        services = client.app.state.services
        store = services.storage
        pid, base, revision = project_for(services)
        if not services.engines["web"].browser():
            pytest.skip("需要 Edge/Chrome")
        record(client, base, revision, "聚光路线", ["focus", "light"], "won")
        url = base + "/play-exploration"
        state = client.get(url).json()
        assert state["team_available"]
        expected = dict(expected_revision=revision, expected_snapshot=state["snapshot"])
        body = dict(**expected, parameter_id="energy_reward", goal="score")
        local = client.post(url, json={**body, "source": "local"}).json()
        assert not requests
        response = client.post(url, json={**body, "source": "swarmflow"})
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["tokens"] == 160 and result["previous_failures"] == [1]
        assert len(requests) == 2 and all('"previous_failures":[1.0]' in r["messages"][1]["content"] for r in requests)
        assert len(result["trials"]) == 2
        candidate = result["trials"][1]
        assert candidate["sources"] == ["minimal", "contrast"] and candidate["score"] == 7
        assert candidate["tuning_sha"] == local["trials"][2]["tuning_sha"]
        assert candidate["evidence_id"] != local["trials"][2]["evidence_id"]
        choice = dict(**expected, evidence_id=candidate["evidence_id"])
        verified = client.post(url + "/verify", json=choice)
        assert verified.status_code == 200 and verified.json()["status"] == "verified", verified.text
        assert len(requests) == 2
        changed = client.put(base + "/experience-goal", json=dict(**expected, question="保持聚光路线", baseline_ids=[]))
        assert changed.status_code == 200, changed.text
        assert client.post(url + "/apply", json=choice).status_code == 409
        assert client.get(url).json()["latest"] is None
        assert store.game_revision(pid) == revision
