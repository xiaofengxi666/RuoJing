import json
from urllib.parse import urljoin
from urllib.request import urlopen

import pytest

from conftest import creator_client
from test_evolution import ORIGINAL, project_for, record


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, revision = project_for(services)
        yield client, services.storage, pid, base, dict(expected_revision=revision, parameter_id="energy_reward")


def route(body, value, observed):
    return dict(**body, value=value, path="phase", observed=observed, seed=0,
                events=[dict(kind="click", selector=selector) for selector in ["#start", "#light", "#light"]])


def read(url):
    with urlopen(url, timeout=5) as response:
        return response.read()


def test_variants_are_frozen_and_only_opt_in_previews_get_the_bridge(studio):
    client, store, pid, base, body = studio
    endpoint = base + "/co-play/variants"
    assert client.post(endpoint, json=body, headers={"Authorization": ""}).status_code == 401
    assert client.post(endpoint, json={**body, "parameter_id": "absent"}).status_code == 409
    assert client.post(endpoint, json={**body, "files": {}}).status_code == 422
    response = client.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    versions = response.json()["versions"]
    assert [item["value"] for item in versions] == [2, 1, 3]
    assert store.game_revision(pid) == body["expected_revision"] and not store.history.list(pid)
    store.write_game_file(pid, "index.html", "new build")
    for item in versions:
        url = item["url"]
        assert json.loads(read(urljoin(url, "tuning.json")))["parameters"][0]["value"] == item["value"]
        assert b"co-play.js" not in read(url)
        assert b'co-play.js" data-seed="0"' in read(url + "?__ruojing_coplay=0")
        assert b"co-play.js" not in read(url + "?__ruojing_coplay=4294967296")
    assert client.post(endpoint, json=body).status_code == 409
    assert client.post(base + "/co-play/adopt", json=route(body, 3, "won")).status_code == 409


def test_adoption_rejects_unknown_settings_and_incomplete_traces(studio):
    client, store, pid, base, body = studio
    for change in [dict(value=5), dict(value=2), dict(events=[dict(kind="key", code="Tab")]), dict(device="mobile")]:
        response = client.post(base + "/co-play/adopt", json={**route(body, 3, "won"), **change})
        assert response.status_code == 400, response.text
    assert store.game_revision(pid) == body["expected_revision"]


def test_guard_set_is_rechecked_under_the_write_lock(studio, monkeypatch):
    client, store, pid, base, body = studio

    async def changed(*args):
        monkeypatch.setattr(store.baselines, "regression_items", lambda project_id: [{"id": "added"}])

    monkeypatch.setattr("ruojing.co_play._verify", changed)
    result = client.post(base + "/co-play/adopt", json=route(body, 3, "won"))
    assert result.status_code == 409 and "体验锁" in result.text
    assert store.game_revision(pid) == body["expected_revision"]


def test_browser_checks_candidate_and_existing_lock_before_writing(studio):
    client, store, pid, base, body = studio
    if not client.app.state.services.engines["web"].browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    record(client, base, body["expected_revision"], "保留聚光解法", ["focus", "light"], "won")
    history = store.history.list(pid)
    endpoint = base + "/co-play/adopt"
    mismatch = client.post(endpoint, json=route(body, 3, "lost"))
    assert mismatch.status_code == 400 and "共创示范" in mismatch.text, mismatch.text
    conflict = client.post(endpoint, json=route(body, 1, "lost"))
    assert conflict.status_code == 400 and "保留聚光解法" in conflict.text, conflict.text
    assert store.history.list(pid) == history and store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
    applied = client.post(endpoint, json=route(body, 3, "won"))
    assert applied.status_code == 200, applied.text
    assert applied.json()["verified"] == 2
    assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL.replace(b'"value":2', b'"value":3', 1)
    assert store.baselines.regression_status(pid)["report"] is None
    assert len(store.baselines.list(pid)) == 1
    undo = client.post(base + "/game-tuning/undo", json={"expected_revision": applied.json()["tuning"]["current_revision"]})
    assert undo.json()["current_revision"] == body["expected_revision"]
