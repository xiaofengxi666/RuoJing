import base64
import json
from itertools import permutations

import pytest

from conftest import FakeModel, enable_shared_context, reply, tool_results
from ruojing.design_experiments import _path, design_reference, independent_projects
from ruojing.iteration import FeedbackIn, save_feedback
from ruojing.runtime.tools import ToolContext
from test_canvas import creator
from test_evolution import project_for, record
from test_game_mind import read
from test_game_mind_creation import make_game
from test_iteration import feedback


def test_counts_are_independent_of_project_order_and_repeated_versions():
    pairs = [("a", "1"), ("b", "1"), ("a", "2"), ("c", "2"), ("c", "3")]
    for order in permutations(pairs):
        assert independent_projects(order) == 3
    assert independent_projects([("a", "1")] * 12) == 1
    assert independent_projects([("a", "1"), ("a", "2"), ("b", "2"), ("c", "1")]) == 2
    assert independent_projects([]) == 0


def experiment(revision, **kw):
    return dict(request_id="first", expected_revision=revision, context="回合制星灯接力", problem="新手看不懂充能",
                change="增加每次的充能", boundary="仅适用于教学关", verdict="helped", finding="普通路线可赢") | kw


def setup_pair(client):
    services = client.app.state.services
    store = services.storage
    pid, base, original = project_for(services)
    if not services.engine_for(store.get_project(pid)).browser():
        pytest.skip("需要 Edge 或 Chrome")
    record(client, base, original, "普通充能", ["light", "light"], "lost")
    changed = client.put(base + "/game-tuning", json=dict(expected_revision=original, values={"energy_reward": 3}))
    assert changed.status_code == 200, changed.text
    revision = changed.json()["current_revision"]
    url = base + "/design-experiments"
    options = client.get(url).json()
    prior, route = options["versions"][0], options["routes"][0]
    assert prior["revision"] == original and route["name"] == "普通充能"
    body = dict(version_id=prior["id"], baseline_id=route["id"], baseline_revision=route["revision"],
                expected_revision=revision)
    return pid, base, url, body


def test_compare_real_versions_and_exclude_broken_evidence(creator):
    store = creator.app.state.services.storage
    pid, base, url, body = setup_pair(creator)
    assert creator.post(url + "/compare", json={**body, "baseline_revision": 9}).status_code == 409
    comparison = creator.post(url + "/compare", json=body)
    assert comparison.status_code == 200, comparison.text[:800]
    proof = comparison.json()
    pair = proof["pair"]
    assert pair["before"]["passed"] == 1 and pair["before"]["phase"] == "lost"
    assert pair["after"]["passed"] == 0 and pair["after"]["phase"] == "won"
    assert pair["first_step"] == 2 and pair["seed"] == 0 and "score" in pair["differences"]
    assert base64.b64decode(pair["after"]["picture"])[:2] == b"\xff\xd8"
    submission = experiment(body["expected_revision"], ticket=proof["ticket"])
    assert creator.post(url, json={**submission, "pair": pair}).status_code == 422
    assert creator.post(url, json={**submission, "ticket": "a"*64}).status_code == 409
    saved = creator.post(url, json=submission)
    assert saved.status_code == 201, saved.text[:600]
    note = saved.json()["notes"][0]
    assert note["supporting_projects"] == 1 and "1/1 → 0/1" in note["replay"] and note["verdict"] == "helped"
    assert creator.get(url + "/" + note["id"] + "/proof").json() == pair
    assert creator.post(url, json=submission).json()["notes"] == [note]
    assert creator.post(url, json={**submission, "verdict": "neutral"}).status_code == 409
    assert store.game_revision(pid) == body["expected_revision"]
    path = _path(store, pid, proof["ticket"] + ".json")
    path.write_text("{}", "utf-8")
    assert creator.get(url + "/" + note["id"] + "/proof").status_code == 409
    degraded = creator.get(url).json()["notes"][0]
    assert degraded["missing"] and not degraded["replay"] and degraded["supporting_projects"] == 0
    assert creator.post(url + "/edit", json=dict(expected_revision=body["expected_revision"], id=note["id"],
                        action="remove", updates=0)).json()["notes"] == []
    assert not path.exists()


def test_shared_judgements_feedback_privacy_contradictions_and_retraction(creator):
    services = creator.app.state.services
    store = services.storage
    pid, base, revision = project_for(services)
    other, second, _ = project_for(services)
    url = base + "/design-experiments"
    other_url = second + "/design-experiments"
    assert creator.get(url, headers={"Authorization": ""}).status_code == 401
    human = save_feedback(store, pid, FeedbackIn(**feedback(revision)))
    assert creator.post(url, json=experiment(revision, feedback_id="feedback_" + "f"*12)).status_code == 409
    assert creator.post(url, json=experiment(revision, context=" ")).status_code == 422
    assert creator.post(url, json=experiment(revision, shared="true")).status_code == 422
    data = experiment(revision, feedback_id=human["id"])
    response = creator.post(url, json=data)
    assert response.status_code == 201 and human["reviewer"] not in response.text
    assert creator.get(other_url).json()["notes"] == []
    ctx = ToolContext(services, other, role="designer")
    assert "experiments" not in read(ctx, game_mind=True)["game_mind"]
    note = response.json()["notes"][0]
    edit = dict(expected_revision=revision, id=note["id"], updates=0, action="share")
    assert creator.post(url + "/edit", json=edit).status_code == 200
    assert creator.post(url + "/edit", json=edit).status_code == 409
    other_book = creator.get(other_url)
    assert other_book.json()["notes"][0]["human"]
    assert not any(value in other_book.text for value in (human["observations"], human["reviewer"], human["id"]))
    assert read(ctx, game_mind=True)["game_mind"]["experiments"]["items"][0]["finding"] == data["finding"]
    # Identical content in two projects is not another replication.
    duplicate = save_feedback(store, other, FeedbackIn(**feedback(revision)))
    same = creator.post(other_url, json=experiment(revision, feedback_id=duplicate["id"], shared=True))
    assert same.json()["notes"][0]["supporting_projects"] == 1
    store.write_game_file(other, "new.js", "let state = 1")
    newer = store.game_revision(other)
    assert creator.post(other_url, json=experiment(newer, request_id="stale", feedback_id=duplicate["id"])).status_code == 409
    latest = save_feedback(store, other, FeedbackIn(**feedback(newer, request_id="changed")))
    reverse = experiment(newer, request_id="new", verdict="hurt", feedback_id=latest["id"], shared=True)
    assert creator.post(other_url, json=reverse).json()["notes"][0]["contrasting_projects"] == 1
    assert creator.get(url).json()["notes"][0]["contrasting_projects"] == 1
    assert creator.post(url + "/edit", json={**edit, "action": "private", "updates": 1}).status_code == 200
    assert all(n["local"] for n in creator.get(other_url).json()["notes"])
    assert creator.post(url + "/edit", json={**edit, "updates": 2, "expected_revision": newer}).status_code == 409


def test_opening_prefers_supported_lessons_with_counterexample_and_excludes_local_or_broken_data(creator):
    services = creator.app.state.services
    store = services.storage
    target, _, _ = project_for(services)
    for index, verdict in enumerate(("hurt", "helped", "helped", "unclear", "neutral", "helped")):
        pid, base, _ = project_for(services)
        store.write_game_file(pid, "version.js", f"// {index}")
        revision = store.game_revision(pid)
        proof = save_feedback(store, pid, FeedbackIn(**feedback(revision)))
        submission = experiment(revision, feedback_id=proof["id"] if index != 4 else None,
                                verdict=verdict, shared=index != 5, finding=f"结果 {index}")
        assert creator.post(base + "/design-experiments", json=submission).status_code == 201
    query = "星灯接力充能"
    items = design_reference(store, target, query, opening=True)["items"]
    assert len(items) == 2
    assert {row["verdict"] for row in items} == {"hurt", "helped"}
    assert all(row["finding"] in ("结果 0", "结果 1", "结果 2") for row in items)
    assert all(row["supporting_projects"] + row["contrasting_projects"] == 3 for row in items)
    assert not design_reference(store, target, query, opening=True, shared=False)
    assert not design_reference(store, target, "月下钓鱼", opening=True)


def test_opening_omits_broken_replay_and_retracted_experiment(creator):
    services = creator.app.state.services
    store = services.storage
    pid, _, url, body = setup_pair(creator)
    target, _, _ = project_for(services)
    receipt = creator.post(url + "/compare", json=body).json()
    submission = experiment(body["expected_revision"], ticket=receipt["ticket"], shared=True)
    note = creator.post(url, json=submission).json()["notes"][0]
    assert not design_reference(store, pid, "星灯", opening=True)
    assert design_reference(store, target, "星灯", opening=True)["items"][0]["finding"] == submission["finding"]
    edit = dict(expected_revision=body["expected_revision"], id=note["id"], updates=0, action="private")
    assert creator.post(url + "/edit", json=edit).status_code == 200
    assert not design_reference(store, target, "星灯", opening=True)
    assert creator.post(url + "/edit", json={**edit, "updates": 1, "action": "share"}).status_code == 200
    _path(store, pid, receipt["ticket"] + ".json").write_text("{}", "utf-8")
    assert not design_reference(store, target, "星灯", opening=True)


@pytest.mark.parametrize("opt_in,enabled", [(True, True), (True, False), (False, True)])
def test_mind_includes_only_opted_in_design_notes_in_first_request(creator, opt_in, enabled):
    service = creator.app.state.services
    store = service.storage
    pid, base, revision = project_for(service)
    proof = save_feedback(store, pid, FeedbackIn(**feedback(revision)))
    submission = experiment(revision, shared=True, feedback_id=proof["id"], finding="绕开充能死局")
    assert creator.post(base + "/design-experiments", json=submission).status_code == 201
    service.settings.update({"agent": {"web_game_mind": True}, "memory": {"enabled": enabled}})
    service.model = FakeModel(lambda *_: reply("试制暂停。"))
    project = store.create_project("星灯", "web", "2d")
    if opt_in:
        enable_shared_context(service, project["id"])
    make_game(service, project, goal="从零制作一个星灯充能游戏。")
    first = tool_results(service.model.requests[0]["messages"])[0]
    overview = json.loads(first)["game_mind"]
    assert ("experiments" in overview) == (opt_in and enabled)
    if opt_in and enabled:
        item, = overview["experiments"]["items"]
        assert item["finding"] == "绕开充能死局" and item["verdict"] == "helped"
    assert all(field not in first for field in (proof["observations"], proof["reviewer"], proof["id"], pid))
