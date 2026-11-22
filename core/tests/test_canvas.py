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


def remix(creator, example="meteor-dodge"):
    return creator.post(f"/api/examples/{example}/remix").json()["id"]


def node(id, type, name="节点", data=None, **extra):
    return {"id": id, "type": type, "name": name, "x": 0, "y": 0, "data": data or {}, **extra}


def item(id, value, anchor=None, file="src/main.js", **extra):
    return {"id": id, "label": id, "kind": "number", "value": value,
            "binding": {"file": file, "anchor": anchor} if anchor else None, **extra}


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


def test_direct_write_checks_canvas_revision_before_touching_source(creator):
    pid = remix(creator)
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


def test_apply_rewrites_bound_literals_and_records_version(creator):
    pid = remix(creator)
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


def test_extract_with_model_validates_bindings(creator):
    pid = remix(creator)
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
    pid = remix(creator, "neon-breakout")
    creator.app.state.services.model = FakeModel(lambda messages, tools: reply("抱歉，我无法处理"))
    result = creator.post(f"/api/projects/{pid}/canvas/extract").json()
    assert result["source"] == "scan" and result["warning"]
    assert result["nodes"][0]["type"] == "game"
    keys = {i["key"]: i for n in result["nodes"] for i in n["data"].get("items", [])}
    assert keys["START_LIVES"]["value"] == 3 and keys["START_LIVES"]["binding"]["anchor"] == "const START_LIVES = 3"
    assert "TRIAL" not in keys
    assert all(edge[1] == 0 for edge in result["edges"])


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
    assert hero['data']['character'] == {**character, 'identity': '领航员'}
    assert task['data']['quest'] == quest and task['data']['then'] == '开门' and task['data']['when'] == '两把钥匙'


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
