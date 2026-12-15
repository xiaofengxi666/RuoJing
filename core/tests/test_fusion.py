import asyncio
import json

import pytest

from conftest import creator_client
from ruojing.fusion import FusionRequest, _trial, variants
from ruojing.game_tuning import parse_tuning
from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools.playtest import verified_playtest_report
from test_evolution import ORIGINAL, project_for, record
from test_play_lab import REVISION, key, trial


def plan(revision=REVISION, route_id="pt_" + "1" * 32):
    return dict(expected_revision=revision, route_id=route_id, left=dict(id="energy_reward", value=3),
                right=dict(id="target", value=7))


def demo_plan(revision=REVISION):
    body = plan(revision)
    del body["route_id"]
    body["demo"] = dict(width=800, height=500, seed=0,
                        events=[dict(kind="click", selector="#" + name) for name in ("start", "light", "light")])
    return body


def test_live_demo_uses_only_one_bounded_input_source():
    body = demo_plan()
    with pytest.raises(ValueError, match="已核对的路线"):
        FusionRequest(**{**plan(), **body})
    with pytest.raises(ValueError, match="已核对的路线"):
        FusionRequest(**{**plan(), "route_id": None})
    for events in ([dict(kind="touch")], [dict(kind="key", code="Tab")], [dict(kind="click", state={"phase": "won"})],
                   [dict(kind="key", code="Enter", duration_ms=2500)] * 8):
        with pytest.raises(ValueError):
            FusionRequest(**{**body, "demo": {**body["demo"], "events": events}}).demo.route()
    route = FusionRequest(**body).demo.route()
    assert (route.width, route.height, route.seed) == (800, 500, 0)
    assert [step.selector for step in route.steps] == ["#start", "#light", "#light"]
    assert all(not step.expect for step in route.steps)


def test_live_demo_compares_without_a_baseline_or_saved_report(studio):
    client, store, pid, base, revision = studio
    if not client.app.state.services.engines["web"].browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    url = base + "/evolution/fusion"
    response = client.post(url, json=demo_plan(revision))
    assert response.status_code == 200, response.text
    result = response.json()
    assert client.get(url).json() == result and result["seed"] == 0
    assert [item["states"][-1]["phase"] for item in result["trials"]] == ["lost", "won", "lost", "lost"]
    assert not store.baselines.list(pid) and not store.history.list(pid)
    assert store.game_revision(pid) == revision
    assert not client.get(base + "/world-model").json()["routes"]


def test_template_combination_proof_is_separate_from_the_recorded_outcome(studio, monkeypatch):
    from ruojing.template_tuning import GLIDER

    client, store, *_ = studio
    if not client.app.state.services.engines["web"].browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    copy = client.post(f"/api/templates/{GLIDER}/remix", json={"name": "短航线与高气流目标"})
    assert copy.status_code == 201, copy.text
    pid = copy.json()["project"]["id"]
    revision = store.game_revision(pid)
    url = f"/api/projects/{pid}/evolution/fusion"
    moves = [dict(kind="click", selector="#start"),
             *(dict(kind="key", code="Arrow" + key) for key in ("Left", "Right", "Right", "Right"))]
    body = dict(expected_revision=revision, left=dict(id="route_length", value=4),
                right=dict(id="lift_goal", value=6), demo=dict(seed=0, width=800, height=640, events=moves))
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    comparison = response.json()
    a, b, c, d = comparison["trials"]
    assert [t["states"][-1]["phase"] for t in (a, b, c, d)] == ["playing", "won", "playing", "lost"]
    assert not b["problem"] and "无解" not in (c["problem"] or "")
    assert d["comparable"] and d["first_difference"] is not None and "已证无解" in d["problem"]
    assert client.get(url).json() == comparison
    choice = dict(expected_revision=revision, evidence_id=d["id"])
    blocked = client.post(url + "/verify", json=choice)
    assert blocked.status_code == 409 and "已证无解" in blocked.text
    assert client.post(url + "/apply", json=choice).status_code == 409
    assert store.game_revision(pid) == revision
    # A loss on one recording alone must never be described as a proof.
    monkeypatch.setattr("ruojing.fusion.project_guide", lambda *_: None)
    unbound = client.get(url).json()["trials"][3]
    assert not unbound["problem"] and unbound["states"] == d["states"]


def test_fusion_preserves_unrelated_bytes_and_checks_both_axes():
    document = parse_tuning(ORIGINAL)
    matrix = variants(document, ORIGINAL, FusionRequest(**plan()))
    assert matrix["A"] == ORIGINAL
    assert matrix["B"] == ORIGINAL.replace(b'"value":2', b'"value":3', 1)
    assert matrix["C"] == ORIGINAL.replace(b'"value":6', b'"value":7', 1)
    assert matrix["D"] == matrix["B"].replace(b'"value":6', b'"value":7', 1)
    for edit in (dict(id="unknown", value=4), dict(id="target", value=6), dict(id="target", value=7.5),
                 dict(id="target", value=11), dict(id="energy_reward", value=4), dict(id="target", value=True)):
        with pytest.raises(ValueError):
            variants(document, ORIGINAL, FusionRequest(**{**plan(), "right": edit}))


def test_first_difference_counts_the_initial_state_and_distinguishes_bool_from_int():
    def sample(initial, final, **extra):
        return trial(1, [key("Space")], [dict(flag=initial), dict(phase=final)],
                     screenshots=[dict(step_index=-1, url="initial.png")], **extra)

    reference = sample(True, "won")
    changed = _trial("D", sample(1, "won"), reference)
    assert changed.first_difference == 0 and changed.frames == {0: "initial.png"} and not changed.problem
    lost = _trial("B", sample(True, "lost"), reference)
    assert lost.comparable and lost.first_difference == 1 and "不再通关" in lost.problem
    same = _trial("C", reference, reference)
    assert same.comparable and same.problem and same.first_difference is None
    blocked = sample(False, "won", blocked_inputs=[{}])
    incomplete = _trial("C", blocked, reference)
    assert not incomplete.comparable and incomplete.first_difference is None
    assert not _trial("D", reference, blocked).comparable


@pytest.fixture
def studio(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        services = client.app.state.services
        pid, base, revision = project_for(services)
        yield client, services.storage, pid, base, revision


def test_untrusted_or_stale_requests_cannot_start_or_adopt(studio):
    client, store, pid, base, revision = studio
    url = base + "/evolution/fusion"
    body = plan(revision)
    assert client.get(url, headers={"Authorization": ""}).status_code == 401
    assert client.get(url).json() is None
    assert client.post(url, json={**body, "files": {}}).status_code == 422
    assert client.post(url, json={**body, "route_id": "unknown"}).status_code == 422
    assert client.post(url, json=plan()).status_code == 409
    assert client.post(url, json=body).status_code == 400
    choice = dict(expected_revision=revision, evidence_id=body["route_id"])
    for action in ("/verify", "/apply"):
        assert client.post(url + action, json=choice).status_code == 409
        assert client.post(url + action, json={**choice, "values": {}}).status_code == 422
    assert store.game_revision(pid) == revision and not store.history.list(pid)


def test_source_edit_during_first_trial_invalidates_entire_matrix(studio, monkeypatch):
    client, store, pid, base, revision = studio
    services = client.app.state.services
    route = trial(1, [key("Space")], [dict(score=0), dict(score=1)]).scenario
    monkeypatch.setattr("ruojing.fusion._source", lambda *_: route)
    monkeypatch.setattr(type(services.engines["web"]), "browser", lambda *_: "test-browser")

    async def edit(browser, playable, output, scenario, **options):
        assert playable != store.game_dir(pid) and (playable / "tuning.json").read_bytes() == ORIGINAL
        store.write_game_file(pid, "index.html", "new version")
        return {}

    monkeypatch.setattr("ruojing.fusion.run_scenario", edit)
    url = base + "/evolution/fusion"
    assert client.post(url, json=plan(revision)).status_code == 409
    assert client.get(url).json() is None
    assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL


def test_browser_matrix_review_guard_invalidation_tamper_and_undo(studio):
    client, store, pid, base, revision = studio
    if not client.app.state.services.engines["web"].browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    record(client, base, revision, "保留第一次聚光", ["focus"], "playing")
    pair = client.post(base + "/playtest-branches", json=dict(expected_revision=revision, seed=0,
        events=[dict(kind="click", selector="#" + item) for item in ("start", "light", "light")],
        fork_index=2, replacement=dict(kind="click", selector="#focus")))
    assert pair.status_code == 200, pair.text
    routes = client.get(base + "/world-model").json()["routes"]
    source = next(item for item in routes if item["report_url"] == pair.json()["original"]["report_url"])
    body = plan(revision, source["id"])
    body["right"] = dict(id="target", value=5)
    url = base + "/evolution/fusion"
    response = client.post(url, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result == client.get(url).json() and result["seed"] == 0 and result["review"] is None
    assert result["guard_count"] == 1 and len(result["actions"]) == 3
    original, left, right, merged = result["trials"]
    assert [item["slot"] for item in result["trials"]] == list("ABCD")
    assert [item["first_difference"] for item in result["trials"]] == [None, 2, None, 2]
    assert original["states"][-1]["phase"] == "lost" and merged["states"][-1]["phase"] == "won"
    assert set(merged["frames"]) == {"0", "1", "2", "3"}
    assert right["problem"] and not left["problem"] and not merged["problem"]

    def choose(identity):
        return dict(expected_revision=revision, evidence_id=identity)

    for item in (original, right):
        assert client.post(url + "/verify", json=choose(item["id"])).status_code == 409
    assert client.post(url + "/apply", json=choose(merged["id"])).status_code == 409
    verified = client.post(url + "/verify", json=choose(merged["id"]))
    assert verified.status_code == 200, verified.text
    review = verified.json()["review"]
    assert review["passed"] and review["slot"] == "D" and len(review["checks"]) == 3
    context = ToolContext(client.app.state.services, pid, role="designer")

    def expert(focus):
        ok, output = asyncio.run(registry.call(context, "read_project", {"world_focus": focus}, ["read_project"]))
        assert ok, output.text
        return json.loads(output.text)["world_model"]

    study = expert("tuning:energy_reward")["fusion"]
    assert study["scope"] == "choice_preview" and study["review"]["replay_id"] == review["replay_id"]
    assert study["trials"][3]["final"] == {"phase": "won", "score": 6}
    assert study["trials"][0]["final"] == {"phase": "lost", "score": 4}
    assert "report_url" not in str(study) and "fusion" not in expert("tuning:rounds")
    assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
    assert client.get(url).json()["review"] == review
    apply = choose(review["replay_id"])
    assert client.post(url + "/apply", json=choose(left["id"])).status_code == 409
    receipt = json.loads((store.project_dir(pid) / "runtime/last-fusion.json").read_bytes())
    with pytest.raises(ValueError, match="不能用于交付"):
        verified_playtest_report(store, pid, original["id"], receipt["reports"][0]["report_sha"])
    folder = store.project_dir(pid) / "runtime/playtests" / review["replay_id"]
    image = next(folder.glob("frame-*.png"))
    raw = image.read_bytes()
    image.write_bytes(b"changed")
    assert client.get(url).status_code == client.post(url + "/apply", json=apply).status_code == 409
    damaged = expert("tuning:target")
    assert "fusion" not in damaged and any("融合" in message for message in damaged["warnings"])
    image.write_bytes(raw)
    applied = client.post(url + "/apply", json=apply)
    assert applied.status_code == 200 and applied.json()["can_undo"], applied.text
    updated = store.read_game_bytes_snapshot(pid, "tuning.json")[0]
    assert updated == variants(parse_tuning(ORIGINAL), ORIGINAL, FusionRequest(**body))["D"]
    assert client.get(url).json() is None and client.post(url + "/apply", json=apply).status_code == 409
    assert "fusion" not in expert("tuning:target")
    undo = client.post(base + "/game-tuning/undo", json=dict(expected_revision=applied.json()["current_revision"]))
    assert undo.json()["current_revision"] == revision and store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
    record(client, base, revision, "两次充能仍需落败", ["light", "light"], "lost")
    assert client.get(url).json()["review"] is None
    assert expert("tuning:target")["fusion"]["review"] is None
    assert client.post(url + "/apply", json=apply).status_code == 409
    rejected = client.post(url + "/verify", json=choose(left["id"]))
    assert rejected.status_code == 200, rejected.text
    conflict = rejected.json()["review"]
    failed = conflict["checks"][-1]
    assert not conflict["passed"] and failed["device"] == "desktop"
    assert "第 3 步" in failed["problem"] and '预期等于 "lost"，实际 "won"' in failed["problem"]
    assert expert("*")["fusion"]["review"]["issues"][0]["name"] == "两次充能仍需落败"
    assert client.post(url + "/apply", json=choose(conflict["replay_id"])).status_code == 409
    assert store.read_game_bytes_snapshot(pid, "tuning.json")[0] == ORIGINAL
