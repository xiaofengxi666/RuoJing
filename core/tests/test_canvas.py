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
    assert loaded["doc"]["edges"] == [{"id": "e1", "from": "r", "to": "g"}]
    assert loaded["doc"]["nodes"][1]["data"] == {"when": "撞到", "then": "失败", "enabled": True}
    # 第二个窗口用旧版本覆盖会被拒绝。
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": doc}).status_code == 409
    # canvas.json 不属于游戏工程。
    assert "canvas.json" not in creator.app.state.services.storage.list_game_files(pid)


def test_canvas_rejects_bad_nodes(creator):
    pid = remix(creator)
    bad_value = {"nodes": [node("p", "params", data={"items": [{"id": "a", "label": "a", "kind": "number", "value": "fast"}]})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": bad_value}).status_code == 422
    unknown = {"nodes": [node("p", "rule", data={"when": "x", "script": "rm -rf"})]}
    assert creator.put(f"/api/projects/{pid}/canvas", json={"doc": unknown}).status_code == 422
    assert creator.get("/api/projects/prj_missing/canvas").status_code == 404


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


def test_assist_reports_unconfigured_model(creator):
    pid = remix(creator)
    from ruojing.llm import LLMError

    def fail(messages, tools):
        raise LLMError("尚未配置 LLM API Key（设置 → 大模型）")
    creator.app.state.services.model = FakeModel(fail)
    response = creator.post(f"/api/projects/{pid}/canvas/assist",
                            json={"instruction": "平衡", "nodes": [node("r", "rule", data={"when": "a", "then": "b"})]})
    assert response.status_code == 502 and "API Key" in response.json()["detail"]
