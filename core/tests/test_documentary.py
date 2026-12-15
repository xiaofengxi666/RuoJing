import base64
import json
from io import BytesIO

from PIL import Image

from ruojing.iteration import FeedbackIn, save_feedback
from ruojing.play_lab_search import reported_phase
from test_canvas import creator
from test_design_experiments import experiment, setup_pair
from test_evolution import project_for, record
from test_iteration import feedback


def test_edit_film_from_real_snapshots_and_sources(creator):
    store = creator.app.state.services.storage
    pid, base, url, body = setup_pair(creator)
    rev = body["expected_revision"]
    proof = creator.post(url + "/compare", json=body).json()
    assert creator.post(url, json=experiment(rev, ticket=proof["ticket"])).status_code == 201
    record(creator, base, rev, "两次点亮", ["light", "light"], "won")
    human = save_feedback(store, pid, FeedbackIn(**feedback(rev)))
    version = store.history.list(pid)[0]
    path = store.history.root(pid) / "versions" / (version["id"] + ".json")
    data = json.loads(path.read_bytes())
    data["evidence"]["tasks"] = [{"qa": {"issues": [{"detail": "重试按钮难以辨认"}]}}]
    path.write_text(json.dumps(data), encoding="utf-8")
    film_url = base + "/documentary"
    response = creator.post(film_url, json=dict(expected_revision=rev))
    assert response.status_code == 200, response.text[:500]
    film = response.json()
    assert human["observations"] not in response.text and human["reviewer"] not in response.text
    assert store.game_revision(pid) == rev
    chapters = {chapter["kind"]: chapter for chapter in film["chapters"]}
    assert list(chapters) == ["idea", "prototype", "issue", "play", "failure", "experiment", "evolution", "showcase"]
    assert "历史版复跑" in chapters["failure"]["source"]
    assert chapters["failure"]["images"] == chapters["experiment"]["images"][:1]
    assert any("仅适用于教学关" in item["detail"] for item in film["diagnostics"])
    assert "重试按钮" in film["diagnostics"][0]["detail"]
    assert "星灯充能从 2 变为 3" in chapters["evolution"]["caption"]
    assert "lost → won" in chapters["experiment"]["caption"] and chapters["experiment"]["comparison"]
    assert len(chapters["experiment"]["images"]) == 2
    assert "1/1" in chapters["showcase"]["caption"] and len(chapters["showcase"]["images"]) > 1
    for key in ("prototype", "play", "experiment", "showcase"):
        image = Image.open(BytesIO(base64.b64decode(chapters[key]["images"][0])))
        assert image.format == "JPEG" and image.width <= 960 and image.height <= 540
    # A damaged evidence image cannot be reused when the original report is intact.
    entry = store.baselines.list(pid)[-1]
    folder = store.project_dir(pid) / "runtime" / "playtests" / entry["evidence_id"]
    shot = json.loads((folder / "report.json").read_bytes())["screenshots"][0]
    (folder / shot["file"]).write_bytes(b"changed")
    second = creator.post(film_url, json=dict(expected_revision=rev, capture_game=False, include_experiments=False,
                                               include_feedback=True))
    assert human["observations"] in second.text and human["reviewer"] not in second.text
    assert all(not c["images"] and c["kind"] not in ("play", "experiment", "failure") for c in second.json()["chapters"])
    assert any("核对" in w for w in second.json()["warnings"])


def test_recorded_loss_is_labelled_as_playtest_and_not_a_human_story(creator):
    pid, base, rev = project_for(creator.app.state.services)
    record(creator, base, rev, "第一次尝试", ["light", "light"], "lost")
    response = creator.post(base + "/documentary", json=dict(expected_revision=rev, capture_game=False))
    assert response.status_code == 200
    shot = next(c for c in response.json()["chapters"] if c["kind"] == "failure")
    assert "录制路线复跑" in shot["source"] and "lost" in shot["caption"]
    assert not any(c["kind"] == "feedback" for c in response.json()["chapters"])


def test_split_result_reaches_the_recorded_scene_and_the_new_capture(creator):
    assert reported_phase({"phase": "playing", "result": "lose"}) == "playing"
    assert reported_phase({"phase": "over", "result": "WIN"}) == "win"
    assert reported_phase({"phase": "over", "result": ""}) == "over"
    assert reported_phase({"status": "ended", "outcome": "lost"}) == "lost"
    assert not reported_phase({"mode": "win", "screen": "lost"})
    store = creator.app.state.services.storage
    pid, base, _ = project_for(creator.app.state.services)
    page = store.read_game_bytes_snapshot(pid, "index.html")[0]
    updated = page.replace(b"({ phase, score, turn })", b"""({
        phase: phase === 'lost' ? 'over' : phase,
        result: phase === 'lost' ? 'lose' : '', score, turn
    })""")
    assert updated != page
    store.write_game_bytes(pid, "index.html", updated)
    rev = store.game_revision(pid)
    record(creator, base, rev, "星灯未亮", ["light", "light"], "over")
    response = creator.post(base + "/documentary", json=dict(expected_revision=rev))
    assert response.status_code == 200, response.text[:500]
    chapters = {c["kind"]: c for c in response.json()["chapters"]}
    assert "观测到 lose" in chapters["failure"]["caption"]
    assert "观测到 lose" in chapters["showcase"]["caption"]
    assert "1/1" in chapters["showcase"]["caption"]


def test_card_fallback_native_project_and_revision_checks(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("演示", "godot", "2d", r"河边垂钓 D:\folder\secret.txt")["id"]
    rev = store.game_revision(pid)
    url = "/api/projects/" + pid + "/documentary"
    assert creator.post(url, json=dict(expected_revision=rev), headers={"Authorization": ""}).status_code == 401
    assert creator.post(url, json=dict(expected_revision="b"*64)).status_code == 409
    assert creator.post(url, json=dict(expected_revision=rev, images=[])).status_code == 422
    response = creator.post(url, json=dict(expected_revision=rev))
    assert response.status_code == 200 and "secret" not in response.text
    assert [c["kind"] for c in response.json()["chapters"]] == ["idea", "showcase"]
    assert response.json()["warnings"] and not store.history.list(pid)
    pid, base, rev = project_for(creator.app.state.services)

    async def mutate(*args, **options):
        store.write_game_file(pid, "new.js", "throw Error('modified')")
        raise ValueError("unavailable")

    monkeypatch.setattr("ruojing.documentary.capture", mutate)
    assert creator.post(base + "/documentary", json=dict(expected_revision=rev)).status_code == 409
