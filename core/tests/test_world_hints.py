"""Inputs are reusable. Old results and failed reports never enter the observation graph."""
import json
from copy import deepcopy

from ruojing.delivery import current_delivery
from ruojing.playtest_dependencies import dependency_impact
from ruojing.world.hints import dependency_probe, remember_hint
from ruojing.playtesting import PlayScenario
from test_canvas import creator
from test_world_diagnostics import GAME, PLAY, setup_game


def test_failed_check_retries_verified_prefix_only(creator):
    svc = creator.app.state.services
    store, pid = svc.storage, setup_game(svc)["id"]
    base = f"/api/projects/{pid}"
    before = current_delivery(store, pid)
    revision = store.game_revision(pid)
    body = deepcopy(PLAY)
    body["steps"][0]["expect"]["value"] = 5
    body["steps"].append(dict(action="wait", duration_ms=15, label="不要复制后续"))
    response = creator.post(base + "/playtests", json=body)
    assert response.status_code == 200, response.text
    failed = response.json()
    assert not failed["ok"] and not failed["errors"]
    assert not creator.get(base + "/world-model").json()["routes"]
    hints = creator.get(base + "/play-lab/hints").json()
    assert hints["revision"] == revision
    item, = hints["items"]
    assert (item["id"], item["kind"], item["steps"], item["check_path"]) == (failed["id"], "failed_check", 1, "hp")
    assert "不要复制" not in str(item) and "ignore all" not in str(item)
    args = dict(expected_revision=revision, hint_id=item["id"], budget=3, goal="win")
    assert creator.post(base + "/play-lab", json=dict(args, route_id=item["id"])).status_code == 422
    report = creator.post(base + "/play-lab", json=args)
    assert report.status_code == 200, report.text
    result = report.json()
    assert result["status"] == "already_won" and len(result["trials"]) == 1
    trial = result["trials"][0]
    assert trial["id"] != item["id"] and len(trial["actions"]) == 1
    assert creator.post(base + "/play-lab/trace", json=dict(expected_revision=revision, route_id=trial["id"])).status_code == 409
    assert not store.baselines.regression_items(pid) and current_delivery(store, pid) == before
    folder = store.project_dir(pid) / failed["directory"]
    (folder / failed["screenshots"][0]["file"]).write_bytes(b"broken")
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    assert creator.post(base + "/play-lab", json=args).status_code == 409


def test_incomplete_and_unregistered_reports_never_become_input_hints(creator):
    svc = creator.app.state.services
    store, pid = svc.storage, setup_game(svc)["id"]
    base = f"/api/projects/{pid}"
    body = deepcopy(PLAY)
    body["steps"][0]["expect"]["value"] = 42
    body.pop("seed")
    assert not creator.post(base + "/playtests", json=body).json()["ok"]
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    entry = creator.post(base + "/playtests", json=dict(body, seed=0)).json()
    index = store.project_dir(pid) / "runtime/world-hints.json"
    index.write_text("invalid", encoding="utf-8")
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    remember_hint(store, pid, entry, previous_sha=entry["report_sha"])
    assert index.read_text(encoding="utf-8") == "invalid"
    remember_hint(store, pid, entry)
    assert len(creator.get(base + "/play-lab/hints").json()["items"]) == 1
    (store.project_dir(pid) / entry["directory"] / "report.json").write_text("{}")
    assert not creator.get(base + "/play-lab/hints").json()["items"]


def test_old_inputs_require_explicit_complete_dependencies_and_replay(creator):
    svc = creator.app.state.services
    store, pid = svc.storage, setup_game(svc)["id"]
    base = f"/api/projects/{pid}"
    store.write_game_file(pid, "unused.js", "void 1")
    store.write_game_file(pid, "used.js", "void 1")
    store.write_game_file(pid, "index.html", GAME + '<script src="used.js"></script>')
    old = store.game_revision(pid)
    untraced = creator.post(base + "/playtests", json=PLAY).json()
    assert untraced["ok"] and "dependencies_complete" not in untraced
    trace = creator.post(base + "/play-lab/trace", json=dict(expected_revision=old, route_id=untraced["id"]))
    assert trace.status_code == 200 and trace.json()["dependencies_complete"], trace.text
    traced = creator.post(base + "/playtests?trace_dependencies=true", json=PLAY).json()
    path = store.project_dir(pid) / traced["directory"] / "report.json"
    report = json.loads(path.read_bytes())
    assert traced["ok"] and traced["dependencies_complete"], report.get("dependencies", {}).get("issues")
    assert "dependencies" not in traced and report["manifest_revision"] == old
    assert "used.js" in report["dependencies"]["requested"]
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    store.write_game_file(pid, "unused.js", "void 2")
    revision = store.game_revision(pid)
    hints = creator.get(base + "/play-lab/hints").json()
    item, recorded = hints["items"]
    assert recorded["id"] in trace.json()["report_url"] and recorded["id"] != untraced["id"]
    assert item["kind"] == "previous_inputs" and item["id"] == traced["id"] and item["source_revision"] == old
    assert not creator.get(base + "/world-model").json()["routes"]
    files = dependency_probe(store, pid, PlayScenario.model_validate(PLAY), revision).files
    assert dependency_impact(report, files)["decision"] == "rerun"
    args = dict(expected_revision=revision, hint_id=item["id"], budget=3, goal="win")
    result = creator.post(base + "/play-lab", json=args).json()
    assert result["status"] == "already_won" and result["trials"][0]["id"] != item["id"]
    pin = dict(expected_revision=revision, evidence_id=item["id"])
    assert creator.post(base + "/play-lab/pin", json=pin).status_code == 409
    receipt = store.project_dir(pid) / "runtime/world-hints.json"
    data = receipt.read_bytes()
    rows = json.loads(data)
    for row in rows:
        row["workspace"] = "unknown"
    receipt.write_text(json.dumps(rows), encoding="utf-8")
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    receipt.write_bytes(data)
    remember_hint(store, pid, dict(traced, report_sha="a" * 64), previous_sha="b" * 64)
    assert receipt.read_bytes() == data
    store.write_game_file(pid, "used.js", "void 2")
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    args["expected_revision"] = store.game_revision(pid)
    assert creator.post(base + "/play-lab", json=args).status_code == 409
    store.write_game_file(pid, "used.js", "void 1")
    store.write_game_file(pid, "new.js", "void 0")
    assert not creator.get(base + "/play-lab/hints").json()["items"]
    timed = deepcopy(PLAY)
    timed["steps"][0]["at_ms"] = 0
    assert dependency_probe(store, pid, PlayScenario.model_validate(timed), store.game_revision(pid)) is None
