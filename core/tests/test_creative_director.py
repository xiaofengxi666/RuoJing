import asyncio
import json
from itertools import product
from urllib.request import urlopen

import pytest

from ruojing.creative_director import directions
from ruojing.runtime.tools import ToolContext, registry
from ruojing.world_model import WorldGraph
from test_canvas import creator, node
from test_canvas_workbench import save
from test_evolution import project_for, record
from test_play_lab import REVISION, key, trial


def choice(deck, idea="rewind"):
    return dict(idea_id=idea, expected_revision=deck["revision"], fingerprint=deck["fingerprint"])


def winning_inputs(course):
    stations, goal, limit = course["stations"], course["goal"], course["limit"]
    if course["mechanic"] == "rewind":
        return ["right" if side else "left" for side in stations]
    for moves in product((0, 1), repeat=len(stations)):
        if course["mechanic"] == "switch":
            changes = sum(left != right for left, right in zip(moves, moves[1:]))
            score = sum(move == target for move, target in zip(moves, stations))
            if changes <= limit and score >= goal:
                return ["right" if side else "left" for side in moves]
        else:
            load = score = 0
            for bank, amount in zip(moves, stations):
                if bank:
                    score += load
                    load = 0
                else:
                    load = load + amount if load + amount <= limit else 0
            if score + load == goal:
                return ["right" if bank else "left" for bank in moves]
    pytest.fail(f"没有可通关路线：{course}")


def test_director_uses_trace_order_and_only_complete_observations():
    graph = WorldGraph()
    steps = [key("ArrowRight"), key("ArrowLeft"), key("ArrowLeft")]
    trace = trial(1, steps, [dict(x=position) for position in (0, 1, 0, 0)], name="往返")
    graph.observe("recorded", trace.report)
    model = graph.finish(REVISION, None)
    ideas, courses = directions(model, [("recorded", trace.report)])
    assert ideas[0].id == "switch" and ideas[0].cue.kind == "loop" and ideas[0].cue.step == 2
    assert ideas[0].cue.route.seed == 0 and courses["switch"]["focus"] == 2
    assert courses["rewind"]["stations"][:3] == [1, 0, 0]
    assert courses["cargo"]["stations"][0:2] == [1, 1]
    assert not any(item.cue for item in ideas[1:])
    assert directions(model, [("recorded", trace.report)]) == (ideas, courses)
    trace.report["initial"] = {}
    fallback, _ = directions(model, [("recorded", trace.report)])
    assert all(item.cue is None for item in fallback)


def test_long_route_keeps_the_input_window_around_the_failure_and_repeated_actions():
    graph = WorldGraph()
    steps = [key("ArrowLeft")] * 8 + [key("ArrowRight")] * 4
    trace = trial(2, steps, [dict(phase="playing", turn=turn) for turn in range(12)] + [dict(phase="lost")], name="长路线")
    graph.observe("recorded", trace.report)
    ideas, courses = directions(graph.finish(REVISION, None), [("recorded", trace.report)])
    assert ideas[0].cue.step == 12
    assert courses["rewind"]["stations"] == [0, 0, 0, 0, 1, 1, 1, 1]
    assert courses["cargo"]["stations"][:4] == [1, 2, 3, 3]
    assert all(winning_inputs(course) for course in courses.values())


def test_procedural_courses_have_attainable_targets_and_real_tradeoffs():
    variants = set()
    for number in range(32):
        model = WorldGraph().finish(f"{number:064x}", None)
        _, courses = directions(model, [])
        for course in courses.values():
            assert winning_inputs(course)
        lanes = courses["switch"]["stations"]
        assert sum(left != right for left, right in zip(lanes, lanes[1:])) > courses["switch"]["limit"]
        assert courses["cargo"]["goal"] > 0 and sum(courses["cargo"]["stations"]) > courses["cargo"]["limit"]
        variants.add(tuple(courses["cargo"]["stations"]))
    assert len(variants) > 8


def test_preview_and_keep_rebuild_trusted_files_and_preserve_source(creator):
    services = creator.app.state.services
    store = services.storage
    source = store.create_project("<script>untrusted</script>", "web", "2d")
    pid = source["id"]
    store.write_game_file(pid, "index.html", "<p>原工程</p>")
    base = f"/api/projects/{pid}/creative-director"
    assert creator.get(base, headers={"Authorization": ""}).status_code == 401
    deck = creator.get(base).json()
    assert deck == creator.get(base).json() and len(deck["ideas"]) == 3
    assert all(not item["cue"] for item in deck["ideas"])
    body = choice(deck)
    for invalid in [dict(idea_id="../game"), dict(files={}), dict(course={}), dict(verified=True)]:
        assert creator.post(base + "/preview", json={**body, **invalid}).status_code == 422
    assert creator.post(base + "/preview", json={**body, "fingerprint": "a" * 64}).status_code == 409
    preview = creator.post(base + "/preview", json=body)
    assert preview.status_code == 200, preview.text
    url = preview.json()["url"]
    with urlopen(url.replace("index.html", "course.json"), timeout=5) as response:
        assert json.load(response)["mechanic"] == "rewind"
    frozen = services.preview.frozen[url.split("/")[-2]][1]
    assert len(store.list_projects()) == 1 and all(b"untrusted" not in data for data in frozen.values())
    keep = {**body, "request_id": "once"}
    response = creator.post(base + "/create", json=keep)
    assert response.status_code == 201, response.text
    child = response.json()
    assert child["id"] != pid and child["engine"] == "web" and child["creation_stage"] == "prototype"
    assert child["validation_brief"] == deck["ideas"][0]["brief"]
    assert child["director_source"]["project_id"] == pid and child["preview_url"]
    assert store.history.list(child["id"])[0]["accepted"] is False and not store.baselines.list(child["id"])
    assert {name: store.read_game_bytes_snapshot(child["id"], name)[0] for name in store.list_game_files(child["id"])} == frozen
    assert creator.post(base + "/create", json=keep).json()["id"] == child["id"]
    assert creator.post(base + "/create", json={**keep, "idea_id": "switch"}).status_code == 409
    assert store.game_revision(pid) == deck["revision"] and not store.history.list(pid)
    save(creator, pid, {"nodes": [node("island", "level", "新岛屿")]})
    assert store.game_revision(pid) == deck["revision"]
    assert creator.post(base + "/create", json={**keep, "request_id": "stale"}).status_code == 409
    latest = choice(creator.get(base).json())
    store.write_game_file(pid, "index.html", "<p>新版本</p>")
    assert creator.post(base + "/preview", json=latest).status_code == 409
    assert len(store.list_projects()) == 2


def test_failed_copy_is_removed(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("孤岛", "web", "2d")["id"]
    base = f"/api/projects/{pid}/creative-director"
    body = choice(creator.get(base).json())

    def fail(*args, **kwargs):
        raise OSError("无法写入")

    monkeypatch.setattr(store.history, "capture", fail)
    assert creator.post(base + "/create", json={**body, "request_id": "failed"}).status_code == 409
    assert [project["id"] for project in store.list_projects()] == [pid]


def test_real_loss_and_gain_generate_replayable_independent_games(creator):
    services = creator.app.state.services
    store = services.storage
    if not services.engines["web"].browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    pid, base, revision = project_for(services)
    url = base + "/creative-director"
    before = creator.get(url).json()
    record(creator, base, revision, "普通充能", ["light", "light"], "lost")
    baselines = store.baselines.list(pid)
    deck = creator.get(url).json()
    assert deck["revision"] == before["revision"] and deck["fingerprint"] != before["fingerprint"]
    assert creator.post(url + "/preview", json=choice(before)).status_code == 409
    first, second, last = deck["ideas"]
    assert first["cue"]["kind"] == "lost" and first["cue"]["step"] == 3
    assert second["cue"]["kind"] == "gain" and second["cue"]["step"] == 2 and not last["cue"]
    context = ToolContext(services, pid, role="designer")
    ok, result = asyncio.run(registry.call(context, "read_project", {"world_focus": "*"}, ["read_project"]))
    assert ok and json.loads(result.text)["world_model"]["creative_hypotheses"][0]["clue"]["step"] == 3
    for idea in deck["ideas"]:
        response = creator.post(url + "/create", json={**choice(deck, idea["id"]), "request_id": idea["id"]})
        assert response.status_code == 201, response.text
        child = response.json()["id"]
        course = json.loads(store.read_game_bytes_snapshot(child, "course.json")[0])
        inputs = winning_inputs(course)
        if idea["id"] == "rewind":
            pivot = course["focus"] - 1
            inputs[pivot:pivot] = ["left" if inputs[pivot] == "right" else "right", "rewind"]
        record(creator, f"/api/projects/{child}", store.game_revision(child), "原型通关", inputs, "won")
    assert store.baselines.list(pid) == baselines and store.game_revision(pid) == revision
    report = first["cue"]["route"]["id"]
    (store.project_dir(pid) / "runtime" / "playtests" / report / "report.json").write_bytes(b"{}")
    assert creator.post(url + "/create", json={**choice(deck), "request_id": "tampered"}).status_code == 409
    assert not any(idea["cue"] for idea in creator.get(url).json()["ideas"])
