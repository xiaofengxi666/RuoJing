"""GameMind joins declarations with observed media without promoting them to acceptance."""
import asyncio
import json
import os
from copy import deepcopy

import pytest

from ruojing import asset_delivery, mind_media
from ruojing.mind_assets import MindAsset, MotionClip
from scripts.mind_assets_fixture import animated, install_flight
from test_asset_delivery import setup
from test_canvas import creator, node
from test_canvas_runtime import edge, field, runtime_doc
from test_canvas_workbench import save
from test_experience_goals import edit as set_goal, save as save_feedback, stamp


def test_authoring_projection_is_read_only_and_revision_guarded(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("素材空项目", "web", "2d")["id"]
    url = f"/api/projects/{pid}/game-mind/assets"
    params = dict(expected_revision=store.game_revision(pid))
    assert creator.get(url, params=params, headers={"Authorization": ""}).status_code == 401
    assert creator.get(url, params={**params, "fps": 0}).status_code == 422
    assert creator.get(url, params=dict(expected_revision="xxx")).status_code == 422
    empty = creator.get(url, params=params)
    assert empty.status_code == 200, empty.text
    assert not empty.json()["assets"] and not empty.json()["routes"] and not empty.json()["warnings"]
    assert not store.list_game_files(pid)
    monkeypatch.setattr(store, "has_active_runs", lambda *args, **kw: True)
    assert creator.get(url, params=params).status_code == 409
    monkeypatch.setattr(store, "has_active_runs", lambda *args, **kw: False)
    snapshots = iter([None, {"revision": "later"}])
    monkeypatch.setattr(mind_media, "media_canvas", lambda *_: next(snapshots))
    assert creator.get(url, params=params).status_code == 409


def test_preserved_timestamp_cannot_keep_old_asset_revision(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("等长改写", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<script>let hp=8</script>")
    url = f"/api/projects/{pid}/game-mind/assets"
    old = store.game_revision(pid)
    assert creator.get(url, params=dict(expected_revision=old)).status_code == 200
    path = store.game_dir(pid) / "index.html"
    stamp = path.stat()
    path.write_bytes(path.read_bytes().replace(b"hp=8", b"hp=9"))
    os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
    assert path.stat().st_size == stamp.st_size
    assert creator.get(url, params=dict(expected_revision=old)).status_code == 409
    current = store.game_revision(pid, verify_content=True)
    assert current != old
    response = creator.get(url, params=dict(expected_revision=current))
    assert response.status_code == 200 and response.json()["revision"] == current


def test_glb_timeline_dependency_and_canvas(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("风筝", "web", "3d")["id"]
    url = f"/api/projects/{pid}/game-mind/assets"
    store.write_game_bytes(pid, "art/kite.glb", animated(images=["cloth.png", "lost.png", "https://invalid/remote.png"],
                                                        extra_events=[dict(event="late", time_ms=1200)]))
    store.write_game_bytes(pid, "art/cloth.png", b"illustrative test data")
    store.write_game_file(pid, "src/game.js", 'fetch("http://[bad.png");\nloadModel("./art/kite.glb", scene)')
    slot = dict(id="kite", path="art/kite.glb", kind="model", priority="P0", source="original",
                license="original artwork", gameplay_label="起飞")
    store.write_game_file(pid, "game-assets.json", json.dumps(dict(version=1, slots=[slot])))
    store.write_game_file(pid, "MODEL_DELIVERY.json", json.dumps(dict(schema=1, models=[
        dict(target="art/kite.glb", animations=["Rise", "Fall"], max_materials=1)])))
    doc = runtime_doc()
    source = store.new_asset_path(pid, "model", ".glb", "test")
    source.write_bytes(animated())
    model_id = store.add_asset(pid, "model", source, name="风筝", source="test")["id"]
    doc["nodes"].append(node("kite", "model3d", data=dict(asset_id=model_id)))
    doc["edges"].append(edge("kite", "anim"))
    doc["nodes"].append(node("anim", "animation", "升空", dict(states=[
        dict(id="still", name="待机"), dict(id="rise", name="起飞", clip="Rise", fps=24, frames=24)],
        transitions=[dict(from_state="still", to_state="rise", input_ref=field("controls", "jump"))])))
    canvas = save(creator, pid, doc)
    params = dict(expected_revision=store.game_revision(pid))
    response = creator.get(url, params=params)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["canvas_revision"] == canvas
    rise = data["animations"][1]
    assert rise["source_id"] == model_id and rise["source_type"] == "model3d"
    assert rise["triggers"] == ["待机 → controls/jump"] and rise["fps"] == 24
    model = data["assets"][0]
    assert model["slots"] == ["P0 · kite"] and model["references"] == [dict(file="src/game.js", line=2)]
    assert model["dependencies"] == ["art/cloth.png", "art/lost.png"]
    assert model["budgets"][0]["status"] == "unmeasured"
    assert "remote.png" not in response.text
    for warning in ("Fall", "外部", "缺少依赖", "超出片段时长"):
        assert warning in "".join(model["warnings"])
    clip, = model["clips"]
    assert clip == dict(name="Rise", nodes=["Kite"], duration_ms=1000, keyframes_ms=[0, 1000],
                        keyframe_count=2, markers=[dict(event="lift", time_ms=250)])
    store.write_game_bytes(pid, "art/kite.glb", b"damaged replacement")
    assert creator.get(url, params=params).status_code == 409
    graph = mind_media.asset_graph(store, pid, store.game_revision(pid))
    assert not graph.assets[0].clips and graph.assets[0].warnings


def test_godot_resource_names_and_missing_declared_files_still_link_to_source(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("场景资源", "godot", "3d")["id"]
    store.write_game_file(pid, "scene/main.tscn", '[ext_resource path="res://models/kite.glb"]')
    store.write_game_file(pid, "MODEL_DELIVERY.json", json.dumps(dict(schema=1, models=[
        dict(target="models/kite.glb", max_triangles=10)])))
    graph = mind_media.asset_graph(store, pid, store.game_revision(pid))
    assert not graph.routes and not graph.assets[0].sha256
    assert graph.assets[0].references[0].file == "scene/main.tscn"
    assert graph.assets[0].budgets[0].status == "unmeasured"


def test_only_fresh_archived_model_facts_supply_budgets(services, monkeypatch):
    svc, pid, asset, path = setup(services, monkeypatch, max_triangles=11, max_materials=1)
    store = svc.storage
    revision = store.game_revision(pid)
    assert all(b.status == "unmeasured" for b in mind_media.asset_graph(store, pid, revision).assets[0].budgets)
    result = asyncio.run(asset_delivery.inspect_models(svc, pid))
    model = mind_media.asset_graph(store, pid, revision).assets[0]
    assert model.origin == "current" and model.asset_id == asset["id"]
    assert model.source_sha256 == model.imported_sha256 == model.sha256
    assert model.measurement_url == result["report_url"]
    assert [(b.measured, b.status) for b in model.budgets] == [(12, "over"), (1, "within")]
    (store.project_dir(pid) / result["report_url"].split(f"/{pid}/")[1]).write_bytes(b"{}")
    graph = mind_media.asset_graph(store, pid, revision)
    assert graph.warnings and not graph.assets[0].measurement_url
    assert all(b.status == "unmeasured" for b in graph.assets[0].budgets)
    path.write_bytes(animated())
    with pytest.raises(ValueError, match="来源"):
        mind_media.asset_graph(store, pid, revision)
    model = mind_media.asset_graph(store, pid, store.game_revision(pid)).assets[0]
    assert model.origin == "stale" and not model.measurement_url


@pytest.mark.parametrize("count,p95,task,status", [
    (59, 15, 0, "unmeasured"), (59, 15, 200, "unmeasured"), (60, 16.7, 199, "within"), (60, 16.8, 10, "over"),
    (60, 12, 200, "over"), (60, None, 0, "unmeasured"), (60, 10, None, "unmeasured")])
def test_frame_budget(count, p95, task, status):
    sample = dict(available=True, max_long_task_ms=task,
                  frames=dict(sample_count=count, sufficient_sample=True, p95_frame_ms=p95))
    report = dict(performance=sample, steps=[dict(action=dict(purpose="peak"))])
    assert mind_media.frame_budget(report, 60).status == status
    assert mind_media.frame_budget(report, None).status != "within"
    sample["source_step"] = 0
    assert mind_media.frame_budget(report, 60).sampling == "peak"
    report["performance_trial"] = dict(source_step=0, ok=True, performance=sample)
    peak = mind_media.frame_budget(report, 60)
    assert (peak.status, peak.source_step, peak.sampling) == (status, 1, "peak_replay")
    report["performance_trial"]["ok"] = False
    assert mind_media.frame_budget(report, 60).status == "unmeasured"


def test_only_link_drawn_model_to_confirmed_event_at_explicit_step():
    clip = MotionClip(name="Rise", duration_ms=1000, nodes=[], keyframe_count=2, keyframes_ms=[0, 1000],
                      markers=[dict(event="lift", time_ms=250)])
    asset = MindAsset(path="kite.glb", sha256="a" * 64, kind="model", clips=[clip])
    assets = {asset.path: asset}
    model = dict(target=asset.path, attached=True, rendered=True, sha256=asset.sha256)
    event = dict(seq=1, event="lift", time_ms=250, clip="Rise", target=asset.path)
    sample = dict(schema=1, models=[model])
    report = dict(model_observations=[sample], initial=dict(state=dict(event_seq=0)), screenshots=[],
                  steps=[dict(action=dict(action="key", key="Space"), index=0, runtime=dict(audio_peak=dict(sfx=.25)),
                              observation=dict(state=dict(event_seq=1, events=[event])))])
    warnings = []

    def step():
        return mind_media._steps(report, assets, warnings)[1]

    assert step().events[0].marker == "unlinked" and warnings
    sample["step_index"] = 0
    assert step().events[0].marker == "matched" and step().audio_peak == {"sfx": .25}
    event["time_ms"] = 249
    assert step().events[0].marker == "mismatch"
    model["sha256"] = "b" * 64
    assert not step().rendered_models and step().events[0].marker == "unlinked"
    event["seq"] = 2
    assert not step().events and "不连续" in warnings[-1]


def test_burst_frames_and_per_step_image_audio_observations():
    art = MindAsset(path="kite.png", kind="image", sha256="a" * 64)

    def shot(name, ms):
        return dict(file=name, sha256="b" * 64, elapsed_ms=ms)

    report = dict(initial={}, report_url="/files/example/runtime/playtests/example/report.json",
                  steps=[dict(index=0, action=dict(action="wait"), observation={}, runtime=dict(
                      audio_peak=dict(music=0, sfx=.12, other=22)))],
                  screenshots=[dict(step_index=0, blank_canvas=False, runtime=dict(assets=["kite.png", "missing.png"]),
                                    **shot("frame.png", 200)),
                               dict(file="burst.png", step_index=0, before=shot("before.png", 50),
                                    sequence=[shot("burst-1.png", 70), shot("frame.png", 200)])])
    step = mind_media._steps(report, {art.path: art}, [])[1]
    assert [f.elapsed_ms for f in step.frames] == [50, 70, 200]
    assert step.frame_assets == ["kite.png"] and step.audio_peak == {"sfx": .12, "music": 0}
    report["screenshots"][0]["blank_canvas"] = True
    assert not mind_media._steps(report, {art.path: art}, [])[1].frame_assets


def test_dsl_requires_verified_export_to_show_browser_reports(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("未导出", "dsl", "2d")["id"]
    monkeypatch.setattr(mind_media, "world_reports", lambda *_a, **_k: pytest.fail("no verified build"))
    graph = mind_media.asset_graph(store, pid, store.game_revision(pid))
    assert not graph.routes and any("导出" in w for w in graph.warnings)


def test_real_glb_recording_replay_and_evidence_integrity(creator):
    svc = creator.app.state.services
    store = svc.storage
    project = store.create_project("起飞实测", "web", "3d")
    if not svc.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    install_flight(svc, pid)
    api = f"/api/projects/{pid}"
    rev = store.game_revision(pid)
    recorded = creator.post(api + "/playtest-baselines/record", json=dict(
        name="起飞", expected_revision=rev, seed=0, events=[dict(kind="key", code="Space", duration_ms=1600)],
        expect=dict(area="progress", path="score", value=1)))
    assert recorded.status_code == 201, recorded.text
    original_id = recorded.json()["item"]["evidence_id"]

    def read():
        result = creator.get(api + "/game-mind/assets", params=dict(expected_revision=store.game_revision(pid), fps=60))
        assert result.status_code == 200, result.text
        return result.json()

    first = read()
    assert len(first["routes"]) == 1, first["warnings"]
    route, = first["routes"]
    assert route["id"] == original_id and route["source"] == "recorded" and route["seed"] == 0
    initial, end = route["steps"]
    assert end["events"][0]["marker"] == "matched" and end["rendered_models"] == ["kite.glb"]
    assert initial["frames"] and end["frames"] and "score" in end["changes"][0]
    assert creator.get(end["frames"][0]["url"]).status_code == 200
    goal_url = api + "/experience-goal"
    goal = set_goal(creator, goal_url, "起飞反馈足够清楚吗", ids=[route["baseline_id"]])
    result = creator.post(goal_url + "/replay", json=stamp(goal))
    assert result.status_code == 200, result.text
    save_feedback(creator, goal_url, "flight-note")
    with_goal = read()
    assert with_goal["goal"] == "起飞反馈足够清楚吗" and with_goal["human"]["decision"] == "keep"
    assert any(r["goal_check"] and r["source"] == "goal" for r in with_goal["routes"])
    source = store.new_asset_path(pid, "model", ".glb", "replacement")
    source.write_bytes(animated(duration=.8))
    model = store.add_asset(pid, "model", source, name="新版风筝", source="test")
    svc.import_asset(pid, model["id"], "kite.glb", expected_revision=first["assets"][0]["sha256"])
    stale = read()
    assert not stale["routes"] and not stale["human"]
    replay = creator.post(api + "/playtest-regression", json=dict(expected_revision=store.game_revision(pid)))
    assert replay.status_code == 200, replay.text
    current = read()
    assert len(current["routes"]) == 1, current["warnings"]
    new, = current["routes"]
    assert new["source"] == "regression" and new["goal_check"] and new["comparison"]["baseline_revision"] == rev
    assert new["comparison"]["comparable"] == (new["comparison"]["p95_delta_ms"] is not None)
    folder = store.project_dir(pid) / "runtime/playtests"
    after = json.loads((folder / new["id"] / "report.json").read_bytes())
    baseline, = store.baselines.regression_items(pid)
    for key in ("seed", "width"):
        altered = deepcopy(after)
        altered["scenario" if key == "seed" else "capture_environment"][key] = 13
        result = mind_media._comparison(store, pid, baseline, altered)
        assert not result.comparable and any(("场景" if key == "seed" else "视口") in r for r in result.reasons)
    (folder / original_id / "report.json").write_text("{}", encoding="utf-8")
    assert not read()["routes"][0]["comparison"]["comparable"]
    (folder / new["id"] / end["frames"][0]["url"].split("/")[-1]).write_bytes(b"changed")
    assert not read()["routes"]
