import json

import pytest

from conftest import FakeModel, reply


@pytest.fixture
def creator(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "creator"))
    monkeypatch.delenv("RUOJING_ORDERS_DIR", raising=False)
    from conftest import creator_client
    with creator_client(monkeypatch) as client:
        yield client


def test_office_preview_error_leaves_canvas_untouched(creator):
    pid = remix(creator)
    endpoint = f"/api/projects/{pid}/canvas"
    before = creator.get(endpoint).json()
    for filename in ("damaged.docx", "old.xls"):
        response = creator.post(endpoint + "/office-preview", params={"filename": filename}, content=b"document")
        assert response.status_code == 422
    assert creator.get(endpoint).json() == before


def remix(creator, example="tile-stack"):
    return creator.post(f"/api/examples/{example}/remix").json()["id"]


def node(id, type, name="节点", data=None, **extra):
    return {"id": id, "type": type, "name": name, "x": 0, "y": 0, "data": data or {}, **extra}


def item(id, value, anchor=None, file="src/main.js", **extra):
    return {"id": id, "label": id, "kind": "number", "value": value,
            "binding": {"file": file, "anchor": anchor} if anchor else None, **extra}


@pytest.fixture
def anchor_project(creator):
    storage = creator.app.state.services.storage
    pid = storage.create_project("锚点测试", "web", "2d")["id"]
    storage.write_game_file(pid, "src/main.js", "const TRIAL_SECONDS = 30\nconst player = { speed: 420 }\n"
                                                "const a = { score: 0 }\nconst b = { score: 0 }\n")
    return pid


def test_canvas_round_trip_with_revision_check(creator):
    pid = remix(creator)
    assert creator.get(f"/api/projects/{pid}/canvas").json() == {"doc": None, "revision": None}
    doc = {"nodes": [node("g", "game", "流星", {"summary": "躲避"}), node("r", "rule", data={"when": "撞到", "then": "失败"})],
           "edges": [{"id": "e1", "from": "r", "to": "g"}, {"id": "e2", "from": "r", "to": "missing"}]}
    saved = creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc})
    assert saved.status_code == 200
    loaded = creator.get(f"/api/projects/{pid}/canvas").json()
    assert loaded["revision"] == saved.json()["revision"]
    assert loaded["doc"]["edges"] == [{"id": "e1", "from": "r", "to": "g", "kind": "legacy"}]
    assert loaded["doc"]["nodes"][1]["data"] == {"when": "撞到", "then": "失败", "enabled": True}
    # 第二个窗口用旧版本覆盖会被拒绝。
    doc["nodes"][1]["data"]["then"] = "另一个窗口的规则"
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 409
    # canvas.json 不属于游戏工程。
    assert "canvas.json" not in creator.app.state.services.storage.list_game_files(pid)


def test_save_retry_after_lost_response_is_idempotent_but_never_overwrites_new_edits(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    body = {"doc": {"nodes": [node("r", "rule", data={"then": "已提交"})]}, "expected_revision": None}
    saved = creator.put(url, json=body)
    assert saved.status_code == 200
    retry = creator.put(url, json=body)
    assert retry.status_code == 200 and retry.json() == saved.json()
    latest = creator.put(url, json={"doc": {"nodes": [node("r", "rule", data={"then": "后续修改"})]},
                                   "expected_revision": saved.json()["revision"]})
    assert latest.status_code == 200
    assert creator.put(url, json=body).status_code == 409
    assert creator.get(url).json()["doc"]["nodes"][0]["data"]["then"] == "后续修改"


def test_stale_execution_reports_conflict_before_compiling_a_deleted_selection(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    first = creator.put(url, json={"doc": {"nodes": [node("r", "rule")]}}).json()["revision"]
    current = creator.put(url, json={"doc": {"nodes": []}, "expected_revision": first}).json()["revision"]
    for endpoint in ("compile", "run"):
        result = creator.post(f"{url}/{endpoint}", json={"node_ids": ["r"], "expected_revision": first})
        assert result.status_code == 409, result.text
        assert creator.post(f"{url}/{endpoint}", json={"expected_revision": current}).status_code == 400
    assert creator.get(f"/api/projects/{pid}/runs").json() == []


def test_direct_write_checks_canvas_revision_before_touching_source(creator, anchor_project):
    pid = anchor_project
    url = f"/api/projects/{pid}/canvas"
    first = creator.put(url, json={"doc": {"nodes": [node("r", "rule")]}}).json()["revision"]
    latest = creator.put(url, json={"doc": {"nodes": [node("r", "rule", data={"then": "另一窗口"})]},
                                  "expected_revision": first}).json()["revision"]
    body = {"changes": [{"id": "speed", "file": "src/main.js", "anchor": "speed: 420", "kind": "number", "value": 500}],
            "expected_revision": first}
    storage = creator.app.state.services.storage
    before = storage.read_game_file_snapshot(pid, "src/main.js")
    rejected = creator.post(f"{url}/apply", json=body)
    assert rejected.status_code == 409, rejected.text
    assert storage.read_game_file_snapshot(pid, "src/main.js") == before
    body["expected_revision"] = latest
    result = creator.post(f"{url}/apply", json=body)
    assert result.status_code == 200 and result.json()["results"][0]["ok"]


def test_canvas_rejects_bad_nodes(creator):
    pid = remix(creator)
    bad_value = {"nodes": [node("p", "params", data={"items": [{"id": "a", "label": "a", "kind": "number", "value": "fast"}]})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": bad_value}).status_code == 422
    unknown = {"nodes": [node("p", "rule", data={"when": "x", "script": "rm -rf"})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": unknown}).status_code == 422
    assert creator.get("/api/projects/prj_missing/canvas").status_code == 404


def test_playtest_nodes_require_one_game_input_and_have_no_output(creator):
    pid = remix(creator)
    endpoint = f"/api/projects/{pid}/canvas"
    game = node("game", "game", data={"summary": "收集金币"})
    second_game = node("other_game", "game", data={"summary": "躲避障碍"})
    test = node("test", "playtest")
    rule = node("rule", "rule", data={"when": "碰撞", "then": "扣血"})

    accepted = creator.put(endpoint, json={"doc": {"nodes": [game, test], "edges": [
        {"id": "game_test", "from": game["id"], "to": test["id"], "kind": "influence"},
    ]}})
    assert accepted.status_code == 200, accepted.text

    multiple_games = creator.put(endpoint, json={"doc": {"nodes": [game, second_game, test], "edges": [
        {"id": "game_test", "from": game["id"], "to": test["id"], "kind": "influence"},
        {"id": "second_test", "from": second_game["id"], "to": test["id"], "kind": "influence"},
    ]}})
    assert multiple_games.status_code == 422
    non_game = creator.put(endpoint, json={"doc": {"nodes": [rule, test], "edges": [
        {"id": "rule_test", "from": rule["id"], "to": test["id"], "kind": "influence"},
    ]}})
    assert non_game.status_code == 422
    outgoing = creator.put(endpoint, json={"doc": {"nodes": [test, rule], "edges": [
        {"id": "test_rule", "from": test["id"], "to": rule["id"], "kind": "influence"},
    ]}})
    assert outgoing.status_code == 422
    dependency = creator.put(endpoint, json={"doc": {"nodes": [game, test], "edges": [
        {"id": "game_test", "from": game["id"], "to": test["id"], "kind": "dependency"},
    ]}})
    assert dependency.status_code == 422


def test_canvas_playtest_endpoint_uses_saved_node_game_and_revision(creator, monkeypatch):
    import json

    from ruojing import canvas_playtest

    pid = remix(creator)
    endpoint = f"/api/projects/{pid}/canvas"
    game = node("game", "game", data={"summary": "收集金币"})
    test = node("test", "playtest")
    saved = creator.put(endpoint, json={"doc": {"nodes": [game, test], "edges": [
        {"id": "game_test", "from": game["id"], "to": test["id"], "kind": "influence"},
    ]}})
    assert saved.status_code == 200, saved.text
    store = creator.app.state.services.storage
    game_revision = store.game_revision(pid)
    calls = []

    async def replay(services, project_id, revision, *, baseline_id, report_path, game_node_id):
        calls.append((project_id, revision, baseline_id, game_node_id))
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps({
            "id": "isolated_report", "revision": revision, "completed_at": "2026-12-09T00:00:00Z",
            "results": [], "game_node_id": game_node_id, "baseline_id": baseline_id,
        }), encoding="utf-8")

    monkeypatch.setattr(canvas_playtest, "replay_project_baselines", replay)
    url = f"/api/projects/{pid}/canvas/playtests/{test['id']}"
    stale = creator.post(url, json={"expected_revision": "0" * 64, "game_revision": game_revision, "action": "replay"})
    assert stale.status_code == 409
    assert not calls

    replayed = creator.post(url, json={"expected_revision": saved.json()["revision"],
                                       "game_revision": game_revision, "action": "replay"})
    assert replayed.status_code == 200, replayed.text
    assert calls == [(pid, game_revision, None, game["id"])]
    assert replayed.json()["current_revision"] == game_revision
    assert replayed.json()["report"]["game_node_id"] == game["id"]
    assert creator.get(url).json()["report"] == replayed.json()["report"]


def test_execution_rejects_stale_canvas_before_starting_any_run(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    doc = {"nodes": [node("r", "rule", data={"when": "碰撞", "then": "旧规则"})]}
    first = creator.put(url, json={"doc": doc}).json()["revision"]
    doc["nodes"][0]["data"]["then"] = "最新规则"
    latest = creator.put(url, json={"doc": doc, "expected_revision": first}).json()["revision"]
    for endpoint in ("compile", "run"):
        rejected = creator.post(f"{url}/{endpoint}", json={"expected_revision": first})
        assert rejected.status_code == 409, rejected.text
        assert creator.post(f"{url}/{endpoint}", json={"expected_revision": None}).status_code == 409
    rejected = creator.post(f"/api/projects/{pid}/runs", json={
        "prompt": "同步画布", "mode": "expert", "expected_canvas_revision": first,
    })
    assert rejected.status_code == 409
    assert creator.get(f"/api/projects/{pid}/runs").json() == []
    compiled = creator.post(f"{url}/compile", json={"expected_revision": latest}).json()
    assert compiled["doc_revision"] == latest
    assert "最新规则" in compiled["tasks"][0]["instructions"]


def test_expert_execution_accepts_saved_canvas_revision_without_forwarding_guard_to_team(creator, monkeypatch):
    pid = remix(creator)
    revision = creator.put(f"/api/projects/{pid}/canvas", json={
        "doc": {"nodes": [node("r", "rule", data={"when": "碰撞", "then": "扣血"})]},
    }).json()["revision"]
    captured = {}

    def start(project_id, **kwargs):
        captured.update(kwargs)
        return {"id": "run_test", "status": "queued"}

    monkeypatch.setattr(creator.app.state.team, "start", start)
    response = creator.post(f"/api/projects/{pid}/runs", json={
        "prompt": "同步画布", "mode": "expert", "expected_canvas_revision": revision,
    })
    assert response.status_code == 200, response.text
    assert captured["prompt"] == "同步画布"
    assert "expected_canvas_revision" not in captured


def test_apply_rewrites_bound_literals_and_records_version(creator, anchor_project):
    pid = anchor_project
    storage = creator.app.state.services.storage
    changes = [
        {"id": "nabc.a", "file": "src/main.js", "anchor": "const TRIAL_SECONDS = 30", "kind": "number", "value": 45},
        {"id": "b", "file": "src/main.js", "anchor": "speed: 420", "kind": "number", "value": 512.5},
        {"id": "c", "file": "src/main.js", "anchor": "const NOT_THERE = 1", "kind": "number", "value": 2},
        {"id": "d", "file": "src/nope.js", "anchor": "x = 1", "kind": "number", "value": 2},
    ]
    result = creator.post(f"/api/projects/{pid}/canvas/apply", json={"changes": changes}).json()
    by_id = {r["id"]: r for r in result["results"]}
    assert by_id["nabc.a"] == {"id": "nabc.a", "ok": True, "anchor": "const TRIAL_SECONDS = 45"}
    assert by_id["b"]["anchor"] == "speed: 512.5"
    assert not by_id["c"]["ok"] and not by_id["d"]["ok"]
    text = (storage.game_dir(pid) / "src" / "main.js").read_text("utf-8")
    assert "const TRIAL_SECONDS = 45\n" in text and "speed: 512.5 }" in text
    assert result["files"] == ["src/main.js"] and result["version_id"]
    assert storage.history.list(pid)[0]["kind"] == "canvas"


def test_canvas_sync_of_tuning_values_can_be_undone_through_game_tuning(creator):
    pid = creator.post("/api/projects", json={"name": "画布玩法数值撤销", "engine": "web", "dimension": "2d"}).json()["id"]
    storage = creator.app.state.services.storage
    tuning = {"version": 1, "parameters": [
        {"id": "slide_limit", "name": "滑行额度", "unit": "步", "value": 14, "min": 1, "max": 24, "step": 1},
        {"id": "glide_range", "name": "单次滑距上限", "unit": "格", "value": 9, "min": 1, "max": 9, "step": 1},
        {"id": "wall_cost", "name": "撞岸消耗", "unit": "步", "value": 0, "min": 0, "max": 2, "step": 0.25},
        {"id": "long_slide_bonus", "name": "长滑减免", "unit": "步", "value": 0, "min": 0, "max": 0.75, "step": 0.25},
    ]}
    storage.write_game_file(pid, "tuning.json", json.dumps(tuning, ensure_ascii=False, indent=2))
    anchor = '"value": 9'

    saved = creator.post(f"/api/projects/{pid}/canvas/apply", json={
        "label": "画布数值同步（1 项）",
        "changes": [{"id": "params.glide", "file": "tuning.json", "anchor": anchor, "kind": "number", "value": 1}],
    })
    assert saved.status_code == 200, saved.text
    assert storage.history.get(pid, saved.json()["version_id"])["kind"] == "game_tuning"
    current = creator.get(f"/api/projects/{pid}/game-tuning").json()
    assert current["can_undo"]
    assert next(item["value"] for item in current["parameters"] if item["id"] == "glide_range") == 1

    undone = creator.post(f"/api/projects/{pid}/game-tuning/undo", json={"expected_revision": current["current_revision"]})
    assert undone.status_code == 200, undone.text
    assert next(item["value"] for item in undone.json()["parameters"] if item["id"] == "glide_range") == 9
    assert storage.history.list(pid)[0]["kind"] == "game_tuning_undo"


def test_published_template_parameters_bind_by_id_and_undo_to_the_actual_pre_edit_file(creator):
    svc = creator.app.state.services
    svc.model = FakeModel(lambda messages, tools: reply("{}"))
    project = creator.post("/api/templates/tpl_00000000100e/remix", json={"name": "冰湖滑行"}).json()["project"]
    pid = project["id"]
    url = f"/api/projects/{pid}/canvas"
    first = creator.post(url + "/production", json={"parameters_only": True}).json()
    assert [n["type"] for n in first["nodes"]] == ["game", "params"]
    assert first["source"] == "scan" and not svc.model.requests
    assert not (svc.storage.project_dir(pid) / "runtime" / "canvas-production.json").exists()
    graph = creator.post(url + "/production", json={}).json()
    params = next(n for n in graph["nodes"] if n.get("source_key") == "json:tuning.json:parameters")
    assert graph["source_revision"] == first["source_revision"]
    assert params == first["nodes"][1] and len(svc.model.requests) == 1
    fields = {row["key"]: row for row in params["data"]["items"]}
    assert len(fields) == 4
    glide = fields["glide_range"]
    assert (glide["label"], glide["unit"], glide["min"], glide["max"], glide["step"]) == ("单次滑距上限", "格", 1, 9, 1)
    assert glide["binding"] == {"file": "tuning.json", "parameter": "glide_range", "expected": 9}
    assert fields["wall_cost"]["value"] == fields["long_slide_bonus"]["value"] == 0
    saved = creator.put(url, json={"doc": {"nodes": [{**params, "x": 0, "y": 0, "synced": params["data"]}]}})
    assert saved.status_code == 200, saved.text
    revision = saved.json()["revision"]

    # A creator edited and reformatted the file after the template's version was captured.
    source = json.loads(svc.storage.read_game_bytes_snapshot(pid, "tuning.json")[0])
    source["parameters"].reverse()
    source["parameters"][2]["value"] = 5
    source["parameters"][0]["name"] = '提示里有 "value": 3'
    before = json.dumps(source, ensure_ascii=True, sort_keys=True, indent=4).replace("\n", "\r\n").encode()
    svc.storage.write_game_bytes(pid, "tuning.json", before)
    checks = creator.post(url + "/bindings", json={"expected_revision": revision}).json()["items"]
    stale = next(c for c in checks if c["item_id"] == glide["id"])
    assert not stale["ok"] and stale["value"] == 5
    rebound = creator.post(url + "/binding", json={"binding": {"file": "tuning.json", "parameter": "glide_range"}, "kind": "number"})
    assert rebound.json()["binding"] == {**glide["binding"], "expected": 5}

    def sync(changes):
        response = creator.post(url + "/apply", json={"expected_revision": revision, "changes": changes})
        assert response.status_code == 200, response.text
        return response.json()

    change = {**glide["binding"], "id": "table.glide", "kind": "number", "value": 1}
    cost = {**fields["wall_cost"]["binding"], "id": "table.cost", "kind": "number", "value": .25}
    for bad in [change, {**change, "expected": 5, "value": 1.5}]:
        rejected = sync([cost, bad])
        assert not any(row["ok"] for row in rejected["results"]) and not rejected["files"]
        assert svc.storage.read_game_bytes_snapshot(pid, "tuning.json")[0] == before
    applied = sync([{**change, "expected": 5}, cost])
    assert applied["results"][0]["binding"] == {**glide["binding"], "expected": 1}
    version = svc.storage.history.get(pid, applied["version_id"])
    assert version["kind"] == "game_tuning"
    assert svc.storage.history.get(pid, version["parent_id"])["kind"] == "game_tuning_before"
    after = svc.storage.read_game_bytes_snapshot(pid, "tuning.json")[0]
    assert b"\r\n" in after
    values = {p["id"]: p["value"] for p in json.loads(after)["parameters"]}
    assert values == {"glide_range": 1, "slide_limit": 14, "long_slide_bonus": 0, "wall_cost": .25}
    undone = creator.post(f"/api/projects/{pid}/game-tuning/undo", json={"expected_revision": svc.storage.game_revision(pid)})
    assert undone.status_code == 200 and not undone.json()["can_undo"]
    assert svc.storage.read_game_bytes_snapshot(pid, "tuning.json")[0] == before


def test_apply_refuses_ambiguous_or_partial_anchors(creator):
    from ruojing.canvas_api import anchor_pattern, format_value
    assert not anchor_pattern("speed: 42").search("maxspeed: 4200")
    assert anchor_pattern("speed: 42").search("{ speed: 42 }")
    assert format_value(3.0, "number", "2.5") == "3.0" and format_value(3, "number", "2") == "3"
    assert format_value(False, "boolean", "True") == "False"
    pid = remix(creator)
    storage = creator.app.state.services.storage
    storage.write_game_file(pid, "src/extra.js", "const a = { size: 3 }\nconst b = { size: 3 }\n")
    result = creator.post(f"/api/projects/{pid}/canvas/apply", json={"changes": [
        {"id": "a", "file": "src/extra.js", "anchor": "size: 3", "kind": "number", "value": 9}]}).json()
    assert result["results"][0]["ok"] is False and "多处" in result["results"][0]["error"]
    assert result["files"] == []
    escape = creator.post(f"/api/projects/{pid}/canvas/apply", json={"changes": [
        {"id": "a", "file": "../project.json", "anchor": "x: 1", "kind": "number", "value": 9}]}).json()
    assert escape["results"][0]["ok"] is False


def test_dsl_numeric_canvas_reads_compiles_and_refreshes_the_web_preview(creator, monkeypatch):
    svc = creator.app.state.services
    pid = creator.post("/api/projects", json={"name": "DSL 画布", "engine": "dsl", "dimension": "2d"}).json()["id"]
    endpoint = f"/api/projects/{pid}/canvas"
    main = "game Canvas 2d\nstate lives: int = 3\nstate limit: int = 1 + 2\n"
    source = "\ufeff// 同名属性\r\nentity Rival { prop speed: float = 6 }\r\nentity Player { prop speed: float = (-6) }\r\n"
    svc.storage.write_game_file(pid, "main.rj", main)
    svc.storage.write_game_bytes(pid, "actors.rj", source.encode())
    monkeypatch.setattr("ruojing.canvas_api._ask", lambda *a, **k: pytest.fail("数值读取调用了模型"))
    extraction = creator.post(endpoint + "/extract", json={"numeric_only": True}).json()
    assert extraction["source"] == "scan" and extraction["usage"] is None
    rows = {i["binding"]["target"]: i for n in extraction["nodes"] for i in n["data"].get("items", [])}
    assert set(rows) == {"lives", "Player.speed", "Rival.speed"}
    player = rows["Player.speed"]
    doc = {"nodes": [node("p", "params", data={"items": [player]})]}
    revision = creator.put(endpoint, json={"doc": doc}).json()["revision"]
    assert creator.post(endpoint + "/bindings", json={"expected_revision": revision}).json()["items"][0]["ok"]
    changes = [dict(id=key.replace(".", "_"), kind="number", value=value, **rows[key]["binding"])
               for key, value in [("Player.speed", 7), ("lives", 5)]]
    # One ill-typed state rejects the other file in the same batch.
    refused = creator.post(endpoint + "/apply", json={"changes": [changes[0], {**changes[1], "value": 3.5}]})
    assert refused.status_code == 422 and "RJD" in refused.text
    assert svc.storage.read_game_bytes_snapshot(pid, "actors.rj")[0] == source.encode()
    assert svc.storage.read_game_file(pid, "main.rj") == main
    published_previews = []
    publish = svc.bus.publish

    def record_preview(event, project_id, *args, **kwargs):
        if project_id == pid and event == "file.updated":
            published_previews.append(svc.storage.get_project(pid)["preview_url"])
        return publish(event, project_id, *args, **kwargs)

    monkeypatch.setattr(svc.bus, "publish", record_preview)
    applied = creator.post(endpoint + "/apply", json={"changes": changes, "expected_revision": revision})
    assert applied.status_code == 200, applied.text
    result = applied.json()
    assert result["version_id"] and set(result["files"]) == {"actors.rj", "main.rj"}
    assert not result.get("preview_error"), result
    assert result["results"][0]["binding"] == {**player["binding"], "expected": 7}
    assert svc.storage.read_game_bytes_snapshot(pid, "actors.rj")[0] == source.replace("(-6)", "(7)").encode()
    assert svc.storage.read_game_file(pid, "main.rj") == main.replace("lives: int = 3", "lives: int = 5")
    preview = svc.storage.get_project(pid)["preview_url"]
    assert preview.endswith("export/web/index.html") and published_previews == [preview, preview]
    assert (svc.storage.game_dir(pid) / "export/web/index.html").is_file()
    # A stale window keeps its unsaved edit and can validate a fresh binding.
    assert creator.post(endpoint + "/apply", json={"changes": changes}).status_code == 422
    check = creator.post(endpoint + "/bindings", json={"expected_revision": revision}).json()["items"][0]
    assert not check["ok"] and check["value"] == 7
    refreshed = creator.post(endpoint + "/binding", json={"kind": "number", "binding": player["binding"]})
    assert refreshed.json()["binding"]["expected"] == 7
    wrong_file = {**changes[0], "expected": 7, "value": 8, "file": "main.rj"}
    assert creator.post(endpoint + "/apply", json={"changes": [wrong_file]}).status_code == 422
    assert creator.get(f"/api/projects/{pid}/runs").json() == []


def test_dsl_balance_uses_completed_rounds_and_rechecks_source(creator, monkeypatch):
    svc = creator.app.state.services
    pid = creator.post("/api/projects", json={"name": "平衡性", "engine": "dsl", "dimension": "2d"}).json()["id"]
    url = f"/api/projects/{pid}/canvas/balance"
    source = ('game Trial 2d\nstate score: int = 0\nentity Player { prop speed: float = 4 }\n'
              'spawn Player at (0, 0)\nwhen time >= 1 { end(win, "done") }\n')
    svc.storage.write_game_file(pid, "main.rj", source)
    assert creator.get(url).json() is None
    assert creator.post(url, json={"seeds": 0}).status_code == 422
    response = creator.post(url, json={"seeds": 2})
    assert response.status_code == 200, response.text
    first = response.json()
    assert first["seeds"] == 2 and first["source_revision"] == svc.storage.source_revision(pid)
    assert sum(s["win"] for s in first["strategies"].values()) == len(first["settled_seconds"]) == 6
    assert all(1 <= t < 1.1 for t in first["settled_seconds"])
    assert first["ranges"]["Player.speed"] == {"min": 4, "max": 4}
    assert not first["stale"] and creator.get(url).json() == first

    engine = svc.engines["dsl"]
    bots = engine.bots

    async def edit_during_run(snapshot, **options):
        assert snapshot != svc.storage.game_dir(pid)
        svc.storage.write_game_file(pid, "main.rj", source.replace(">= 1", ">= 2"))
        return await bots(snapshot, **options)

    monkeypatch.setattr(engine, "bots", edit_during_run)
    assert creator.post(url, json={"seeds": 1}).status_code == 409
    assert creator.get(url).json() == {**first, "stale": True}
    assert creator.get(f"/api/projects/{pid}/runs").json() == []


def test_extract_with_model_validates_bindings(creator, anchor_project):
    pid = anchor_project
    answer = {"nodes": [
        {"type": "game", "name": "流星闪避", "data": {"summary": "左右移动躲避流星", "goal": "坚持更久"}},
        {"type": "entity", "name": "飞船", "data": {"description": "玩家", "items": [
            {"key": "speed", "label": "移动速度", "kind": "number", "value": 999, "binding": {"file": "src/main.js", "anchor": "speed: 420"}},
            {"key": "score", "label": "分数", "kind": "number", "value": 0, "binding": {"file": "src/main.js", "anchor": "score: 0"}},
            {"key": "ghost", "label": "幽灵", "kind": "number", "value": 1, "binding": {"file": "src/none.js", "anchor": "ghost: 1"}},
        ]}},
        {"type": "rule", "name": "碰撞", "data": {"when": "撞到流星", "then": "游戏结束", "eval": "x"}},
        {"type": "unknown", "name": "?", "data": {}},
    ], "edges": [[1, 2], [2, 0], [3, 0]]}
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps(answer, ensure_ascii=False)))
    result = creator.post(f"/api/projects/{pid}/canvas/extract").json()
    assert result["source"] == "ai"
    types = [n["type"] for n in result["nodes"]]
    assert types == ["game", "entity", "rule"]
    items = result["nodes"][1]["data"]["items"]
    # 有效锚点保留并以源码真实值为准；重复或不存在的锚点被去掉。
    assert items[0]["binding"] == {"file": "src/main.js", "anchor": "speed: 420"} and items[0]["value"] == 420
    assert items[1]["binding"] is None and items[2]["binding"] is None
    assert result["nodes"][2]["data"] == {"when": "撞到流星", "then": "游戏结束", "enabled": True}
    assert [1, 2] in result["edges"] and [2, 0] in result["edges"]
    prompt = creator.app.state.services.model.requests[0]["messages"][0]["content"]
    assert "src/main.js" in prompt and "trial/" not in prompt


def test_extract_falls_back_to_constant_scan(creator):
    pid = remix(creator, "merge-drop")
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply("抱歉，我无法处理"))
    result = creator.post(f"/api/projects/{pid}/canvas/extract").json()
    assert result["source"] == "scan" and result["warning"]
    assert result["nodes"][0]["type"] == "game"
    keys = {i["key"]: i for n in result["nodes"] for i in n["data"].get("items", [])}
    assert keys["DANGER_TICKS"]["value"] == 75 and keys["DANGER_TICKS"]["binding"]["anchor"] == "export const DANGER_TICKS = 75"
    assert "TRIAL" not in keys
    assert all(edge[1] == 0 for edge in result["edges"])


@pytest.mark.parametrize("model_reply", ["{}", json.dumps({"nodes": [
    {"type": "rule", "name": "受伤反击", "data": {"when": "受伤", "then": "开放反击窗口"}},
    {"type": "entity", "name": "旅人", "data": {"description": "模型摘要"}},
]}, ensure_ascii=False)])
def test_extract_reads_static_gameplay_tables_even_with_a_partial_model_reply(creator, model_reply):
    from ruojing.engines.web_bundle import bundled_node, esbuild_module

    svc = creator.app.state.services
    node_paths = (bundled_node(), svc.engines["web"].node())
    if not any(node and esbuild_module(node) for node in node_paths):
        pytest.skip("JavaScript table extraction uses the bundled Babel parser")
    project = svc.storage.create_project("山谷", "web", "3d", "游览山谷")
    pid = project["id"]
    sources = {
        "src/config.ts": """
export const heroes = Object.freeze([{id:'traveler', name:'旅人', hp:95, speed:.5, active:true}]) as const;
export const scenes = [{id:'camp', name:'林间营地', heroes:['traveler']}];
export const questSteps = [['探访营地', '找到营地的信件']];
export const rules = {gate:{name:'营门开启', when:'出示通行证', then:'打开营门', enabled:false}};
export function createInitialState() { return {stamina:80, stage:0, marker:new Map()}; }
throw new Error('game code must never run during extraction');
""",
        "vendor/three/GLTFLoader.js": "const BINARY_EXTENSION_HEADER_LENGTH = 12;",
        "third_party/framework.js": "const START_LIVES = 20;",
        "src/appearance.js": "const SIZE = 256;\nconst MAX_PARTICLES = 60;",
        "data/items.json": '{"items":[{"id":"pass","name":"通行证"}]}',
    }
    for file, content in sources.items():
        svc.storage.write_game_file(pid, file, content)
    svc.model = FakeModel(lambda messages, tools: reply(model_reply))
    result = creator.post(f"/api/projects/{pid}/canvas/extract")
    assert result.status_code == 200, result.text
    graph = result.json()
    nodes = {n["name"]: (i, n) for i, n in enumerate(graph["nodes"])}
    assert set(nodes) == {"山谷", "通行证", "旅人", "林间营地", "探访营地", "营门开启", "初始数值"} | (
        {"受伤反击"} if graph["source"] == "ai" else set())
    assert len(nodes) == len(graph["nodes"])
    hero_index, hero = nodes["旅人"]
    assert hero["source_key"] == "code:src/config.ts:heroes:traveler"
    hp, speed, active = hero["data"]["items"]
    assert (hp["label"], hp["value"], hp["binding"]["anchor"]) == ("生命值", 95, "hp:95")
    assert speed["value"] == .5 and speed["binding"] is None
    assert active["value"] is True and active["binding"]["anchor"] == "active:true"
    assert [hero_index, nodes["林间营地"][0]] in graph["edges"]
    assert nodes["营门开启"][1]["data"]["enabled"] is False
    assert nodes["探访营地"][1]["data"]["then"] == "找到营地的信件"
    assert [item["key"] for item in nodes["初始数值"][1]["data"]["items"]] == ["stamina"]
    prompt = svc.model.requests[0]["messages"][0]["content"]
    assert "src/config.ts" in prompt and "GLTFLoader.js" not in prompt and "third_party/framework.js" not in prompt


def test_production_canvas_publishes_only_finished_source_and_reuses_its_graph(creator):
    svc = creator.app.state.services
    project = svc.storage.create_project("药草谷", "web", "2d", "寻找药草")
    pid = project["id"]
    api = f"/api/projects/{pid}/canvas"
    svc.model = FakeModel(lambda messages, tools: reply("{}"))
    svc.ensure_scaffold(pid)
    assert creator.post(api + "/production", json={}).json() is None
    assert not svc.model.requests
    game = {"params": {"difficulty": 2}, "characters": [{"id": "hero", "name": "药师", "stats": {"hp": 80}}],
            "items": [{"id": "potion", "name": "药水", "heal": 20}],
            "levels": [{"id": "valley", "name": "药草谷", "time": 60, "characters": ["hero"], "items": ["potion"]}]}
    svc.storage.write_game_file(pid, "data/world.json", json.dumps(game, ensure_ascii=False))
    run = {"id": "run_canvas", "project_id": pid, "status": "completed"}
    published = svc.storage.history.capture(pid, kind="run_end", label="第一版", run=run)
    cache = svc.storage.project_dir(pid) / "runtime" / "canvas-production.json"
    cache.parent.mkdir(exist_ok=True)
    cache.write_text(json.dumps({"source_revision": published["revision"], "nodes": []}), encoding="utf-8")
    result = creator.post(api + "/production", json={}).json()
    assert result["source_revision"] == published["revision"]
    by_name = {n["name"]: (i, n) for i, n in enumerate(result["nodes"])}
    for name, kind, key, value in [("全局数值", "params", "difficulty", 2), ("药师", "entity", "hp", 80),
                                    ("药水", "entity", "heal", 20), ("药草谷", "level", "time", 60)]:
        _, node_ = by_name[name]
        stat, = node_["data"]["items"]
        assert (node_["type"], stat["key"], stat["value"], stat["binding"]["file"]) == (kind, key, value, "data/world.json")
    assert [by_name["药水"][0], by_name["药草谷"][0]] in result["edges"]
    assert creator.post(api + "/production", json={}).json() == result
    assert creator.post(api + "/production", json={"known_revision": published["revision"]}).json() is None
    assert len(svc.model.requests) == 1
    game["items"][0]["heal"] = 25
    svc.storage.write_game_file(pid, "data/world.json", json.dumps(game, ensure_ascii=False))
    assert creator.post(api + "/production", json={}).json() is None
    assert creator.put(api, json={"doc": {"nodes": []}, "expected_source_revision": published["revision"]}).status_code == 409
    assert creator.get(api).json()["doc"] is None
    svc.storage.history.capture(pid, kind="run_end", label="失败", run={**run, "status": "failed"})
    assert creator.post(api + "/production", json={}).json() is None
    svc.storage.history.capture(pid, kind="run_end", label="第二版", run=run)
    next_graph = creator.post(api + "/production", json={"known_revision": published["revision"]}).json()
    potion = next(n for n in next_graph["nodes"] if n["name"] == "药水")
    assert potion["id"] == by_name["药水"][1]["id"] and potion["data"]["items"][0]["value"] == 25


def test_production_discards_a_read_when_the_source_changes_during_inference(creator):
    pid = remix(creator)
    svc = creator.app.state.services

    def revise_source(messages, tools):
        svc.storage.write_game_file(pid, "src/config.js", "export const START_LIVES = 8")
        return reply("{}")

    svc.model = FakeModel(revise_source)
    response = creator.post(f"/api/projects/{pid}/canvas/production", json={})
    assert response.status_code == 200 and response.json() is None
    assert not (svc.storage.project_dir(pid) / "runtime" / "canvas-production.json").exists()


def test_game_table_fallback_accepts_wrapped_files_and_binds_only_unique_fields():
    from ruojing.canvas_source import game_tables
    rows, _ = game_tables([("data/items.json", '\ufeff{"items":[{"id":"a","heal":2,"rare":true},{"id":"b","heal":2}]}')])
    assert [n["name"] for n in rows] == ["a", "b"]
    heal, rare = rows[0]["data"]["items"]
    assert heal["binding"] is None and rows[1]["data"]["items"][0]["binding"] is None
    assert rare["binding"] == {"file": "data/items.json", "anchor": '"rare":true'}


def test_assist_only_changes_selected_nodes_and_keeps_bindings(creator):
    pid = remix(creator)
    params = node("p", "params", "数值", {"items": [item("speed", 420, "speed: 420", min=100, max=800)]})
    answer = {"summary": "加快节奏", "changes": [
        {"id": "p", "data": {"items": [
            {"id": "speed", "label": "speed", "kind": "number", "value": 520, "binding": {"file": "src/evil.js", "anchor": "x"}},
            {"id": "spawn", "label": "生成间隔", "kind": "number", "value": 0.6, "unit": "秒"}]}},
        {"id": "other", "data": {"when": "x", "then": "y"}},
    ], "new_nodes": [{"type": "rule", "name": "连击", "data": {"when": "连续躲避 10 颗", "then": "分数翻倍"}},
                     {"type": "game", "name": "x", "data": {}}]}
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps(answer, ensure_ascii=False)))
    result = creator.post(f"/api/projects/{pid}/canvas/assist", json={"instruction": "让节奏更快", "nodes": [params]}).json()
    assert result["summary"] == "加快节奏"
    assert [c["id"] for c in result["changes"]] == ["p"]
    speed, spawn = result["changes"][0]["data"]["items"]
    assert speed["value"] == 520 and speed["binding"] == {"file": "src/main.js", "anchor": "speed: 420"}
    assert spawn["binding"] is None
    assert [n["type"] for n in result["new_nodes"]] == ["rule"]
    assert "让节奏更快" in creator.app.state.services.model.requests[0]["messages"][0]["content"]


@pytest.mark.parametrize("new_nodes", [
    [],
    [{"type": "rule", "name": "连击", "data": {"when": "连续躲过三颗流星", "then": "得分翻倍"}}],
])
def test_assist_without_selected_nodes_answers_and_can_propose_additions(creator, new_nodes):
    pid = remix(creator)
    endpoint = f"/api/projects/{pid}/canvas"
    existing = node("r", "rule", "流星计分", {"when": "躲过流星", "then": "得一分"})
    creator.put(endpoint, json={"doc": {"nodes": [existing]}}).raise_for_status()
    before = creator.get(endpoint).json()
    answer = {"summary": "连续躲过三颗流星可以触发奖励。", "changes": [{"id": "r", "data": {"then": "得两分"}}],
              "new_nodes": new_nodes}
    model = FakeModel(lambda messages, tools: reply(json.dumps(answer, ensure_ascii=False)))
    creator.app.state.services.model = model
    result = creator.post(endpoint + "/assist", json={"instruction": "有什么连击玩法？", "nodes": [],
                                                      "context": "流星计分：躲过流星得一分。"})
    assert result.status_code == 200
    assert result.json()["summary"] == answer["summary"] and result.json()["changes"] == []
    assert [n["name"] for n in result.json()["new_nodes"]] == [n["name"] for n in new_nodes]
    assert "流星计分" in model.requests[0]["messages"][0]["content"]
    assert creator.get(endpoint).json() == before


def test_design_package_uses_the_saved_revision(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    game = node("g", "game", data={"summary": "收集钥匙"})
    saved = creator.put(url, json={"doc": {"nodes": [game]}}).json()
    request = {"game_id": "g", "expected_revision": saved["revision"], "node_ids": ["g"], "prompt": "收集钥匙"}
    game["data"]["goal"] = "打开密室"
    updated = creator.put(url, json={"doc": {"nodes": [game]}, "expected_revision": saved["revision"]})
    assert updated.status_code == 200
    assert creator.post(url + "/design-package", json=request).status_code == 409
    assert creator.post(url + "/design-package", json={**request, "expected_revision": updated.json()["revision"],
                                                       "node_ids": ["other"]}).status_code == 422


def test_design_package_includes_readable_design_documents(creator):
    import csv
    import io
    import zipfile
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    hero = {"role": "protagonist", "identity": "星航员之女", "personality": "倔强", "motivation": "寻找父亲",
            "portrait": None, "relations": [{"target": "guild", "label": "委托人"}]}
    guild = {"role": "faction", "identity": "星航公会", "motivation": "", "portrait": None, "relations": []}
    captain = {"role": "mentor", "identity": "老船长", "motivation": "", "portrait": None, "relations": []}
    nodes = [
        node("g", "game", "星之旅", {"summary": "跑图收集"}),
        node("hero", "entity", "米诺", {"character": hero}),
        node("guild", "entity", "公会", {"character": guild}),
        node("captain", "entity", "白川", {"character": captain}),
        node("q1", "rule", "启程", {"when": "收到来信", "then": "前往港口 | 领取船票",
                                   "quest": {"lane": "main", "next": ["q2"], "status": "implemented"}}),
        node("q2", "rule", "夜航", {"when": "持有船票", "then": "抵达灯塔", "quest": {"lane": "side", "next": []}}),
        node("port", "level", "港口", {"description": "海风", "location": {"x": 70, "y": 30, "quest_id": "q1"}}),
        node("map", "level", "世界地图", {"tilemap": {"cols": 8, "rows": 8, "tiles": "g" * 63 + "w", "stamps": []}}),
        node("craft", "rule", "工具配方", {"when": "合成", "then": "得到工具", "recipe": {
            "ingredients": [{"name": "木板", "quantity": 2}], "product": {"name": "工具", "quantity": 1}}}),
        node("plank", "rule", "木板配方", {"when": "合成", "then": "得到木板", "recipe": {
            "ingredients": [{"name": "原木", "quantity": 1}], "product": {"name": "木板", "quantity": 4}}}),
        node("p", "params", "数值", {"items": [item("speed", 3.0), {**item("fly", True), "kind": "boolean", "label": "飞行"}]}),
    ]
    saved = creator.put(url, json={"doc": {"nodes": nodes}}).json()
    response = creator.post(url + "/design-package", json={
        "game_id": "g", "expected_revision": saved["revision"], "node_ids": [n["id"] for n in nodes], "prompt": "制作说明"})
    assert response.status_code == 200
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        read = lambda name: archive.read(name).decode("utf-8-sig")  # noqa: E731
        assert {"设计说明.md", "design.json", "README.md", "文档/角色设定.md", "文档/任务线.md", "文档/开发进度.md",
                "文档/世界与地图.md", "文档/合成配方.md", "数据/数值表.csv"} <= names
        assert read("设计说明.md") == "制作说明"
        characters = read("文档/角色设定.md")
        assert "## 米诺（主角）" in characters and "性格：倔强" in characters and "委托人 → 公会" in characters
        assert "## 公会（势力）" in characters and "性格：未填写" in characters
        assert "## 白川（导师）" in characters
        quests = read("文档/任务线.md")
        assert "| 启程 | 已实装 | 收到来信 | 前往港口 \\| 领取船票 | 夜航 | 港口 |" in quests
        assert "## 支线" in quests and "| 夜航 | 草案 |" in quests
        assert "任务实装度：50%" in read("文档/开发进度.md")
        world = read("文档/世界与地图.md")
        assert "港口（横 70.0%，纵 30.0%） · 关联任务：启程 · 共享地点：世界地图（第 5 列第 2 行） — 海风" in world and "~" in world
        recipes = read("文档/合成配方.md")
        assert "- 原材料：原木" in recipes and "- 中间产物：木板" in recipes and "- 最终产物：工具" in recipes
        assert archive.read("数据/数值表.csv").startswith(b"\xef\xbb\xbf")
        rows = list(csv.reader(io.StringIO(read("数据/数值表.csv"))))
        assert rows[0][:4] == ["节点", "类型", "数值项", "值"]
        assert ["数值", "数值表", "speed", "3"] == rows[1][:4] and rows[2][3] == "开启"
        assert "`文档/任务线.md`" in read("README.md")


def test_design_assist_preserves_character_links_and_story_branches(creator):
    pid = remix(creator)
    character = {"identity": "水手", "motivation": "寻家", "portrait": "picture",
                 "relations": [{"target": "friend", "label": "盟友"}]}
    quest = {"lane": "side", "next": ["hidden"]}
    nodes = [node("hero", "entity", data={"character": character}),
             node("task", "rule", data={"when": "一把钥匙", "then": "开门", "quest": quest})]
    changes = [{"id": "hero", "data": {"character": {"identity": "领航员", "portrait": "invented"}}},
               {"id": "task", "data": {"when": "两把钥匙", "quest": {"next": []}}}]
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps({"changes": changes})))
    response = creator.post(f"/api/projects/{pid}/canvas/assist", json={"instruction": "修改身份与触发条件", "nodes": nodes})
    assert response.status_code == 200
    hero, task = response.json()["changes"]
    # 旧角色卡/任务缺少定位、性格与进度字段时按默认值补齐。
    assert hero['data']['character'] == {**character, 'identity': '领航员', 'role': 'supporting', 'personality': ''}
    assert task['data']['quest'] == {**quest, 'status': 'draft'}
    assert task['data']['then'] == '开门' and task['data']['when'] == '两把钥匙'


def test_assist_reports_unconfigured_model(creator):
    pid = remix(creator)
    from ruojing.llm import LLMError

    def fail(messages, tools):
        raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
    creator.app.state.services.model = FakeModel(fail)
    response = creator.post(f"/api/projects/{pid}/canvas/assist",
                            json={"instruction": "平衡", "nodes": [node("r", "rule", data={"when": "a", "then": "b"})]})
    assert response.status_code == 502 and "API Key" in response.json()["detail"]


def test_assist_uses_canvas_model_context_and_usage(creator):
    pid = remix(creator)
    services = creator.app.state.services
    from conftest import enable_shared_context
    from ruojing.library import SkillInput
    from ruojing.usage import UsageLedger
    enable_shared_context(services, pid)
    services.library.save("skills", SkillInput(name="画布测试技能", description="测试用", instructions="画布技能正文必须在提示词中",
                                              roles=["designer"], engines=["web"], enabled=True, activation="always"))
    services.settings.update({"llm": {"role_models": {"canvas": "canvas-model"}}})
    answer = {"summary": "加快节奏", "changes": [{"id": "r", "data": {"when": "a", "then": "b2"}}]}
    services.model = FakeModel(lambda messages, tools: reply(json.dumps(answer, ensure_ascii=False)))
    result = creator.post(f"/api/projects/{pid}/canvas/assist",
                          json={"instruction": "更快", "nodes": [node("r", "rule", data={"when": "a", "then": "b"})],
                                "model_policy": "quality"}).json()
    assert result["changes"][0]["data"]["then"] == "b2"
    assert services.model.requests[0]["model"] == "canvas-model"
    assert "画布技能正文必须在提示词中" in services.model.requests[0]["messages"][0]["content"]
    assert result["usage"]["status"] == "completed" and result["usage"]["prompt_tokens"] == 10
    ledger = UsageLedger(services.storage).list(pid)
    assert ledger[-1]["purpose"] == "canvas_assist" and ledger[-1]["model"] == "canvas-model"


def test_compile_groups_canvas_nodes_into_task_dag(creator):
    pid = remix(creator)
    doc = {"nodes": [
        node("g", "game", "流星", {"summary": "躲避流星", "goal": "坚持更久"}),
        node("p", "params", "基础数值", {"items": [item("speed", 420, "speed: 420")]}, exec={"group": "balance"}),
        node("r", "rule", "碰撞", {"when": "撞到流星", "then": "游戏结束"}, exec={"group": "rules"}),
        node("r2", "rule", "得分", {"when": "收集金币", "then": "分数 +10"}, exec={"group": "score", "role": "designer"}),
        node("n", "note", "想法", {"text": "以后再做"}),
    ], "edges": [{"id": "e1", "from": "p", "to": "r"}, {"id": "e2", "from": "r", "to": "r2"},
                 {"id": "e3", "from": "r2", "to": "g"}]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 200
    result = creator.post(f"/api/projects/{pid}/canvas/compile", json={"node_ids": ["p", "r", "r2", "n"]}).json()
    assert len(result["tasks"]) == 3
    balance = next(task for task in result["tasks"] if "基础数值" in task["title"])
    rules = next(task for task in result["tasks"] if "碰撞" in task["title"])
    score = next(task for task in result["tasks"] if "得分" in task["title"])
    assert balance["role"] == "web_engineer" and balance["depends_on"] == []
    assert rules["depends_on"] == [balance["id"]]
    assert score["role"] == "designer" and score["depends_on"] == [rules["id"]]
    assert "speed=420" in balance["instructions"] and "躲避流星" in balance["instructions"]
    assert "便签" in " ".join(result["warnings"])
    assert result["doc_revision"] and result["game_node_id"] == "g"


def test_canvas_run_starts_team_plan_and_keeps_node_mapping(creator):
    pid = remix(creator)
    doc = {"nodes": [node("r", "rule", "碰撞", {"when": "撞到", "then": "游戏结束"}, exec={"group": "rules"})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 200
    response = creator.post(f"/api/projects/{pid}/canvas/run", json={"node_ids": ["r"], "review_plan": True})
    assert response.status_code == 200
    payload = response.json()
    assert payload["canvas"]["tasks"] == [{"id": "canvas-0-0", "node_ids": ["r"]}]
    rid = payload["run_id"]
    import time
    for _ in range(100):
        run = creator.get(f"/api/runs/{rid}").json()
        if run["status"] == "awaiting_approval":
            break
        time.sleep(0.02)
    assert run["status"] == "awaiting_approval", run
    assert run["canvas"]["doc_revision"] == payload["canvas"]["doc_revision"]
    assert run["proposal"]["plan"]["tasks"][0]["canvas_node_ids"] == ["r"]
    assert creator.post(f"/api/runs/{rid}/plan", json={"action": "approve"}).status_code == 200
    for _ in range(100):
        run = creator.get(f"/api/runs/{rid}").json()
        if run["tasks"]:
            break
        time.sleep(0.02)
    assert run["tasks"][0]["id"] == "canvas-0-0" and run["tasks"][0]["canvas_node_ids"] == ["r"]
    assert any(task["role"] == "qa" for task in run["tasks"])
    assert any(event["type"] == "task.status" and event["data"].get("canvas_node_ids") == ["r"]
               for event in run.get("events", []))
    assert creator.post(f"/api/runs/{rid}/cancel").status_code == 200


def test_canvas_run_joins_the_chat_selected_in_the_app(creator):
    pid = remix(creator)
    doc = {"nodes": [node("r", "rule", "碰撞", {"when": "撞到", "then": "游戏结束"}, exec={"group": "rules"})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 200
    chats = creator.post(f"/api/projects/{pid}/conversations", json={}).json()
    selected = chats["active_id"]
    assert selected != chats["default_id"]
    body = {"node_ids": ["r"], "review_plan": True, "request_id": "chat-canvas"}
    rid = creator.post(f"/api/projects/{pid}/canvas/run", json=body).json()["run_id"]
    run = creator.get(f"/api/runs/{rid}").json()
    assert run["conversation_id"] == selected and run["conversation_sequence"] == 1
    page = creator.get(f"/api/projects/{pid}/runs/page", params={"conversation_id": selected}).json()
    assert [item["id"] for item in page["items"]] == [rid]
    # 重复提交返回原运行；之后切换聊天不会把它移走。
    assert creator.post(f"/api/projects/{pid}/conversations/{chats['default_id']}/activate").status_code == 200
    assert creator.post(f"/api/projects/{pid}/canvas/run", json=body).json()["run_id"] == rid
    assert creator.get(f"/api/runs/{rid}").json()["conversation_id"] == selected
    assert creator.post(f"/api/runs/{rid}/cancel").status_code == 200


def test_canvas_submission_retry_keeps_original_snapshot_after_canvas_changes(creator, monkeypatch):
    from ruojing.app import app
    from ruojing.events import now
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    first = creator.put(url, json={"doc": {"nodes": [node("r", "rule", data={"then": "原始规则"})]}}).json()
    started = []
    def start(project_id, prompt, **kwargs):
        run = dict(id=kwargs["identity"], project_id=project_id, prompt=prompt, status="completed", tasks=[],
                   created_at=now(), submission=kwargs["submission"], canvas=kwargs["canvas"])
        started.append(run)
        app.state.services.storage.save_run(run)
        return run
    monkeypatch.setattr(app.state.team, "start", start)
    body = dict(node_ids=["r"], expected_revision=first["revision"], request_id="canvas-retry")
    original = creator.post(url + "/run", json=body)
    assert original.status_code == 200
    changed = creator.put(url, json={"doc": {"nodes": [node("r", "rule", data={"then": "后来修改"})]},
                                    "expected_revision": first["revision"]})
    assert changed.status_code == 200
    repeated = creator.post(url + "/run", json=body)
    assert repeated.status_code == 200 and repeated.json() == original.json()
    assert len(started) == 1
    conflict = creator.post(url + "/run", json={**body, "prompt": "不同要求"})
    assert conflict.status_code == 409
    # A new request still has to satisfy the current canvas revision guard.
    stale = creator.post(url + "/run", json={**body, "request_id": "new-canvas-request"})
    assert stale.status_code == 409 and len(started) == 1


def test_canvas_approval_compiles_and_stops_before_agent_execution(creator, monkeypatch):
    import time
    from ruojing.app import app
    async def never(*args, **kwargs):
        pytest.fail("画布阶段尚未获批，不得调用模型")
    monkeypatch.setattr(app.state.services.model, "chat", never)
    pid = remix(creator)
    doc = {"nodes": [
        node("one", "rule", "风格", {"when": "开始", "then": "显示暖色界面"}, exec={"group": "style", "approval": True, "max_stage_tokens": 1}),
        node("two", "rule", "反馈", {"when": "点击", "then": "高亮"}, exec={"group": "style", "review_after": True, "max_stage_tokens": 1000}),
    ], "edges": [{"id": "style-link", "from": "one", "to": "two"}]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 200
    compiled = creator.post(f"/api/projects/{pid}/canvas/compile", json={}).json()
    assert len(compiled["tasks"]) == 1 and compiled["tasks"][0]["approval"] is True
    assert compiled["tasks"][0]["max_stage_tokens"] == 1 and compiled["tasks"][0]["review_after"]
    response = creator.post(f"/api/projects/{pid}/canvas/run", json={})
    assert response.status_code == 200
    rid = response.json()["run_id"]
    for _ in range(100):
        run = creator.get(f"/api/runs/{rid}").json()
        if run["status"] == "interrupted":
            break
        time.sleep(0.02)
    assert run["status"] == "interrupted", run
    assert run["pending_calls"][0]["tool"] == "approve_task"
    assert all(task["status"] == "pending" for task in run["tasks"])
    pending = run["pending_calls"][0]
    resumed = creator.post(f"/api/runs/{rid}/resume", json={"resolutions": [
        {"session_id": pending["session_id"], "key": pending["key"], "decision": "retry"}]})
    assert resumed.status_code == 200, resumed.text
    for _ in range(100):
        run = creator.get(f"/api/runs/{rid}").json()
        if run.get("pause_reason") == "run_token_budget":
            break
        time.sleep(0.02)
    assert run.get("pause_reason") == "run_token_budget" and run["status"] == "interrupted", {k: run.get(k) for k in ("status", "error", "pending_calls", "token_budget")}
    assert run["token_budget"]["stages"][compiled["tasks"][0]["id"]]["blocked"]
    assert creator.post(f"/api/runs/{rid}/cancel").status_code == 200


def test_compile_rejects_empty_canvas_and_unknown_role_falls_back(creator):
    pid = remix(creator)
    assert creator.post(f"/api/projects/{pid}/canvas/compile").status_code == 400
    first = creator.put(f"/api/projects/{pid}/canvas", json={"doc": {"nodes": [node("g", "game", "流星", {"summary": "躲避"})]}})
    only_game = creator.post(f"/api/projects/{pid}/canvas/compile").json()
    assert only_game["tasks"] == [] and only_game["warnings"]
    doc = {"nodes": [node("r", "rule", "规则", {"when": "a", "then": "b"}, exec={"role": "wizard"})]}
    creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc, "expected_revision": first.json()["revision"]})
    result = creator.post(f"/api/projects/{pid}/canvas/compile").json()
    assert result["tasks"][0]["role"] == "web_engineer"
    assert "wizard" in " ".join(result["warnings"])


def test_compile_drops_skills_and_tools_that_do_not_apply(creator):
    pid = remix(creator)
    services = creator.app.state.services
    from ruojing.library import SkillInput

    def skill(name, **extra):
        return services.library.save("skills", SkillInput(name=name, description="测试", instructions="正文", **extra))["id"]

    usable = skill("网页技能", roles=["web_engineer"], engines=["web"])
    wrong_engine = skill("Godot 技能", roles=["godot_engineer"], engines=["godot"])
    wrong_role = skill("设计技能", roles=["designer"], engines=["web"])
    disabled = skill("停用技能", enabled=False)
    doc = {"nodes": [node("r", "rule", "规则", {"when": "a", "then": "b"}, exec={
        "skill_ids": [usable, wrong_engine, wrong_role, disabled, "missing"],
        "tools": ["engine_validate", "rm_rf", "mcp:blender/*"]})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 200
    result = creator.post(f"/api/projects/{pid}/canvas/compile").json()
    task = result["tasks"][0]
    assert task["role"] == "web_engineer"
    assert task["skill_ids"] == [usable]
    assert task["tools"] == ["engine_validate", "mcp:blender/*"]
    warnings = " ".join(result["warnings"])
    for ignored in (wrong_engine, wrong_role, disabled, "missing", "rm_rf"):
        assert ignored in warnings


@pytest.mark.parametrize('disabled', [False, True])
def test_canvas_team_preset_is_local_to_matching_preview_and_run(creator, disabled):
    pid = remix(creator)
    url = f'/api/projects/{pid}/canvas'
    method = 'gamedev-threejs-scene-setup'
    team = creator.post('/api/teams', json=dict(name='三维场景小组', description='场景编辑', engine='web',
                        members=[dict(role=role) for role in ['producer', 'web_engineer', 'qa']],
                        skill_presets=['web-threejs'])).json()
    entry = node('scene', 'rule', '场景', {'when': '开始', 'then': '显示场景'},
                 exec={'role': 'godot_engineer', 'skill_ids': [method]})
    creator.put(url, json={'doc': {'nodes': [entry]}}).raise_for_status()
    assert not creator.post(url + '/compile').json()['tasks'][0]['skill_ids']
    preview = creator.post(url + '/compile', params={'team_id': team['id']}).json()
    assert preview['tasks'][0]['skill_ids'] == [method]
    assert preview['tasks'][0]['role'] == 'web_engineer'
    options = dict(team_id=team['id'], review_plan=True)
    if disabled:
        options['skill_ids'] = []
    launch = creator.post(url + '/run', json=options)
    launch.raise_for_status()
    run = creator.get('/api/runs/' + launch.json()['run_id']).json()
    assert run['skill_ids'] == ([] if disabled else [method])
    assert [item['id'] for item in run['context']['skills']] == run['skill_ids']
    assert not any(item.get('team_presets') for item in creator.app.state.services.library.skills())


def test_tilemap_round_trip_and_validation(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    tilemap = {"cols": 8, "rows": 8, "tiles": "g" * 64, "stamps": [{"kind": "tree", "x": 6, "y": 1}]}
    doc = {"nodes": [node("m", "level", "世界地图", {"description": "", "tilemap": tilemap}),
                     node("p", "level", "港口", {"location": {"x": 70, "y": 30, "quest_id": None}})]}
    assert creator.put(url, json={"doc": doc}).status_code == 200
    nodes = creator.get(url).json()["doc"]["nodes"]
    assert nodes[0]["data"]["tilemap"] == tilemap
    assert "tilemap" not in nodes[1]["data"] and nodes[1]["data"]["location"]["x"] == 70

    def bad(patch):
        data = {**tilemap, **patch}
        body = {"doc": {"nodes": [node("m", "level", "世界地图", {"tilemap": data})]}}
        return creator.put(url, json=body).status_code

    assert bad({"tiles": "g" * 63}) == 422
    assert bad({"tiles": "g" * 63 + "z"}) == 422
    assert bad({"elevations": "0" * 63}) == 422
    assert bad({"elevations": "0" * 63 + "5"}) == 422
    assert bad({"stamps": [{"kind": "tree", "x": 8, "y": 0}]}) == 422
    assert bad({"stamps": [{"kind": "tree", "x": 1, "y": 1}, {"kind": "boat", "x": 1, "y": 1}]}) == 422
    assert bad({"stamps": [{"kind": "rock", "x": 1, "y": 1}]}) == 422
    assert bad({"labels": [{"text": "码头", "x": 8, "y": 0}]}) == 422
    assert bad({"labels": [{"text": "码头", "x": 1, "y": 1}, {"text": "后厨", "x": 1, "y": 1}]}) == 422
    assert bad({"labels": [{"text": "   ", "x": 1, "y": 1}]}) == 422
    assert bad({"labels": [{"text": "超过十二个字的一个很长很长的地名", "x": 1, "y": 1}]}) == 422
    assert bad({"labels": [{"text": f"地{i}", "x": i % 8, "y": i // 8} for i in range(61)]}) == 422


def test_tilemap_place_names_round_trip_and_stay_absent_on_old_maps(creator):
    pid = remix(creator)
    url = f"/api/projects/{pid}/canvas"
    labels = [{"text": "码头", "x": 7, "y": 7}, {"text": "后厨", "x": 1, "y": 2}]
    named = {"cols": 8, "rows": 8, "tiles": "g" * 64, "stamps": [], "labels": labels, "elevations": "0" * 63 + "3"}
    empty = {"cols": 8, "rows": 8, "tiles": "g" * 64, "stamps": [], "labels": []}
    doc = {"nodes": [node("a", "level", "港区", {"tilemap": named}), node("b", "level", "空地", {"tilemap": empty})]}
    assert creator.put(url, json={"doc": doc}).status_code == 200
    nodes = creator.get(url).json()["doc"]["nodes"]
    assert nodes[0]["data"]["tilemap"]["labels"] == labels
    assert nodes[0]["data"]["tilemap"]["elevations"] == named["elevations"]
    # 没有地名的地图不写 labels 字段，旧画布保存后内容不变。
    assert "labels" not in nodes[1]["data"]["tilemap"]


def test_node_brief_includes_tilemap_grid_matching_frontend_format():
    from ruojing.canvas_api import _node_brief

    tiles = list("g" * 64)
    for y, xs in ((1, (1, 2, 3, 4)), (2, (1, 4)), (3, (1, 2, 3, 4))):
        for x in xs:
            tiles[y * 8 + x] = "x"
    tiles[2 * 8 + 2] = tiles[2 * 8 + 3] = "f"
    for y in (6, 7):
        for x in (5, 6, 7):
            tiles[y * 8 + x] = "w"
    tilemap = {"cols": 8, "rows": 8, "tiles": "".join(tiles), "stamps": [{"kind": "tree", "x": 6, "y": 1}]}
    expected = (
        "图块地图「测试」8×8（每个字符一格，左上角为第 0 列第 0 行）：\n"
        "图例：. 草地 ~ 水面 = 道路 # 墙 _ 地板 + 门 T 树 P 松树 * 花丛 i 路灯 O 水井 B 船 C 木箱 ! 危险\n"
        "........\n"
        ".####.T.\n"
        ".#__#...\n"
        ".####...\n"
        "........\n"
        "........\n"
        ".....~~~\n"
        ".....~~~"
    )
    brief = _node_brief({"type": "level", "name": "测试", "data": {"description": "", "tilemap": tilemap}})
    assert brief == expected
    # 与前端 tests/canvas-tilemap.test.ts 的地名用例逐字一致。
    labels = [{"text": "后厨", "x": 1, "y": 2}, {"text": "码头", "x": 7, "y": 7}]
    named = _node_brief({"type": "level", "name": "测试", "data": {"description": "", "tilemap": {**tilemap, "labels": labels}}})
    assert named == expected + "\n地名：后厨（第 1 列第 2 行）、码头（第 7 列第 7 行）"


def test_assist_preserves_tilemap_untouched(creator):
    pid = remix(creator)
    tilemap = {"cols": 8, "rows": 8, "tiles": "g" * 64, "stamps": [{"kind": "tree", "x": 1, "y": 1}]}
    nodes = [node("m", "level", "世界地图", {"description": "主城", "tilemap": tilemap})]
    changes = [{"id": "m", "data": {"description": "海边小镇", "tilemap": {"cols": 8, "rows": 8, "tiles": "w" * 64}}}]
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply(json.dumps({"changes": changes})))
    response = creator.post(f"/api/projects/{pid}/canvas/assist", json={"instruction": "改描述", "nodes": nodes})
    assert response.status_code == 200
    change = response.json()["changes"][0]
    assert change["data"]["description"] == "海边小镇" and change["data"]["tilemap"] == tilemap
