import asyncio
import json

import pytest

from ruojing.runtime.tools import ToolContext, registry
from ruojing.tools.canvas import freeze_canvas_snapshot
from test_canvas import creator, node
from test_canvas_workbench import save
from test_creative_director import choice
from test_iteration import brief, feedback


def read(context, **args):
    ok, output = asyncio.run(registry.call(context, "read_project", args, ["read_project"]))
    assert ok, output.text
    return json.loads(output.text)


def unexpected_call(*args, **kwargs):
    pytest.fail("只读设计不应加载游戏或收集浏览器报告")


def test_empty_project_is_read_only_and_does_not_require_a_preview(creator, monkeypatch):
    services = creator.app.state.services
    store = services.storage
    project = store.create_project("纸上原型", "web", "2d")
    pid = project["id"]
    url = f"/api/projects/{pid}/game-mind"
    monkeypatch.setattr(services.preview, "grant_files", unexpected_call)
    assert creator.get(url, headers={"Authorization": ""}).status_code == 401
    response = creator.get(url)
    assert response.status_code == 200, response.text
    overview = response.json()
    assert not overview["browser_ready"] and "index.html" in overview["browser_note"]
    assert overview["plans"][0]["id"] == "direction"
    assert all(len(plan["steps"]) == 3 and plan["check"] for plan in overview["plans"])
    assert len(overview["sections"]) == 5 and not any(section["count"] for section in overview["sections"])
    assert store.get_project(pid) == project and not store.list_game_files(pid) and not store.history.list(pid)
    ctx = ToolContext(services, pid, role="designer")
    assert "game_mind" not in read(ctx)
    mind = read(ctx, game_mind=True)["game_mind"]
    assert mind["suggestion"] == overview["plans"][0]
    guide = mind["optional_web_interfaces"]
    assert "可选接口" in guide["scope"] and "__ruojingResolveRule" in guide["predicates"]
    assert "__ruojingSetTuning" in guide["motion"] and "ruojing:adapt" in guide["director"]


def test_unbuilt_dsl_supports_ideas_but_not_browser_experiments(creator):
    store = creator.app.state.services.storage
    pid = store.create_project("尚未构建", "dsl", "2d")["id"]
    store.write_game_file(pid, "main.rj", "尚在构思")
    orphan = store.game_dir(pid) / "export/web/index.html"
    orphan.parent.mkdir(parents=True, exist_ok=True)
    orphan.write_text("无构建记录", encoding="utf-8")
    revision = store.game_revision(pid)
    base = f"/api/projects/{pid}"
    overview = creator.get(base + "/game-mind").json()
    assert not overview["browser_ready"] and "网页" in overview["browser_note"]
    assert next(section for section in overview["sections"] if section["kind"] == "files")["count"] == 1
    url = base + "/creative-director"
    selection = choice(creator.get(url).json())
    assert creator.post(url + "/preview", json=selection).status_code == 200
    saved = creator.post(url + "/create", json={**selection, "request_id": "unbuilt"})
    assert saved.status_code == 201, saved.text
    assert saved.json()["engine"] == "web" and saved.json()["id"] != pid
    assert creator.post(base + "/play-lab", json={"expected_revision": revision, "budget": 3}).status_code == 409
    assert store.game_revision(pid) == revision


def test_discussion_references_are_project_scoped_and_separate_from_executable_design(creator):
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("宠物之家", "web", "2d")["id"]
    other = store.create_project("另一个项目", "web", "2d")["id"]
    save(creator, pid, {"nodes": [node("note1", "note", "玩法比较", {"text": "没有确定的备选方案"})]})
    for project_id, status, title in [(pid, "draft", "旅馆策划案"), (pid, "published", "经济设计"),
                                      (pid, "archived", "废弃方向"), (other, "draft", "其他项目的草稿"),
                                      (None, "published", "全局参考")]:
        saved = creator.post("/api/knowledge", json=dict(project_id=project_id, title=title, status=status,
                             content="仅向用户展示标题，不应展示此处正文", source="若境创作首页 · 创意对话"))
        assert saved.is_success, saved.text
    response = creator.get(f"/api/projects/{pid}/game-mind")
    assert response.status_code == 200, response.text
    mind = response.json()
    sections = {section["kind"]: section for section in mind["sections"]}
    assert sections["design"]["count"] == 0 and mind["canvas_revision"] is None
    assert sections["notes"]["items"] == [{"id": "note1", "label": "玩法比较"}]
    assert [item["label"] for item in sections["drafts"]["items"]] == ["旅馆策划案"]
    assert [item["label"] for item in sections["knowledge"]["items"]] == ["经济设计"]
    assert mind["plans"][0]["id"] == "direction"
    assert all(value not in response.text for value in ("废弃方向", "其他项目的草稿", "全局参考", "备选方案", "此处正文"))
    assert freeze_canvas_snapshot(store, pid) is None
    expert = str(read(ToolContext(services, pid, role="designer"), game_mind=True)["game_mind"])
    assert all(value not in expert for value in ("玩法比较", "旅馆策划案", "经济设计"))
    assert not store.list_game_files(pid)


def test_native_design_and_expert_use_only_permitted_context(creator, monkeypatch):
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("设计中的游戏", "godot", "2d", creation_stage="refine", validation_brief=brief())["id"]
    base = f"/api/projects/{pid}"
    store.write_game_file(pid, "main.gd", "extends Node")
    store.history.capture(pid, kind="example", label="入口脚本")
    for index in range(4):
        path = store.project_dir(pid) / f"image{index}.png"
        path.write_bytes(b"asset")
        store.add_asset(pid, "image", path, name=path.name, source="manual")
    store.memory.add(pid, "保留手绘风格")
    disabled = store.memory.add(pid, "禁用的记忆")
    store.memory.toggle(pid, disabled["id"], False)
    store.memory.add_global("全局偏好", "decision")
    frozen = save(creator, pid, {"nodes": [node("old", "level", "雨林"), node("off", "rule", "停用", {"enabled": False})]})
    snapshot = freeze_canvas_snapshot(store, pid)
    monkeypatch.setattr("ruojing.world.model.world_reports", unexpected_call)
    overview = creator.get(base + "/game-mind").json()
    assert overview["stage"] == "完善体验" and overview["question"] == brief()["question"]
    assert not overview["browser_ready"] and overview["canvas_revision"] == frozen
    sections = {section["kind"]: section for section in overview["sections"]}
    assert sections["design"]["items"] == [{"id": "old", "label": "雨林"}]
    assert sections["assets"]["count"] == 4 and len(sections["assets"]["items"]) == 3
    assert sections["assets"]["items"][0]["label"] == "image3.png"
    assert sections["history"]["items"][0]["label"] == "入口脚本"
    assert [item["label"] for item in sections["memory"]["items"]] == ["保留手绘风格"]
    services.settings.update({"memory": {"enabled": False}})
    assert "保留手绘风格" not in creator.get(base + "/game-mind").text
    world = creator.get(base + "/world-model").json()
    assert not world["routes"] and world["nodes"][0]["id"] == "canvas:old"
    assert creator.get(base + "/creative-director").status_code == 200
    save(creator, pid, {"nodes": [node("new", "entity", "旅人")]})
    state = dict(canvas_graph=snapshot, iteration=dict(creation_stage="deliver", validation_brief=None))
    context = ToolContext(services, pid, run_id="frozen", role="designer", state=state)
    assert "game_mind" not in read(context)
    output = read(context, game_mind=True, world_focus="*")
    mind = output["game_mind"]
    assert mind["revision"] == overview["revision"]
    assert "optional_web_interfaces" not in mind
    assert mind["canvas_revision"] == frozen and mind["suggestion"]["id"] == "release"
    assert mind["design_count"] == 1 and mind["design"][0]["id"] == "old"
    assert output["world_model"]["canvas_revision"] == frozen and "player_cohort" not in output["world_model"]


def test_confirmed_feedback_has_priority_but_never_follows_a_new_revision(creator):
    services = creator.app.state.services
    store = services.storage
    pid = store.create_project("确认决策", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "<h1>v1</h1>")
    revision = store.game_revision(pid)
    base = f"/api/projects/{pid}"
    saved = creator.post(base + "/iterations", json=feedback(revision)).json()
    mind = creator.get(base + "/game-mind").json()
    assert mind["browser_ready"] and mind["plans"][0]["feedback_id"] == saved["id"]
    stop = feedback(revision, request_id="stop", decision="stop", next_change="")
    assert creator.post(base + "/iterations", json=stop).is_success
    assert [plan["id"] for plan in creator.get(base + "/game-mind").json()["plans"]] == ["rethink"]
    assert read(ToolContext(services, pid, role="designer"), game_mind=True)["game_mind"]["suggestion"]["id"] == "rethink"
    context = ToolContext(services, pid, role="designer", run_id="selected", state={"iteration": {"feedback_id": saved["id"]}})
    assert read(context, game_mind=True)["game_mind"]["suggestion"]["feedback_id"] == saved["id"]
    independent = ToolContext(services, pid, role="designer", run_id="independent", state={"iteration": {"feedback_id": None}})
    assert read(independent, game_mind=True)["game_mind"]["suggestion"]["id"] == "systems"
    store.write_game_file(pid, "index.html", "<h1>v2</h1>")
    assert creator.get(base + "/game-mind").json()["plans"][0]["id"] == "systems"


def test_rejects_mixed_revision_overviews(creator, monkeypatch):
    store = creator.app.state.services.storage
    pid = store.create_project("并发写入", "web", "2d")["id"]

    def changed(*args):
        store.write_game_file(pid, "index.html", "新版本")
        return []

    monkeypatch.setattr("ruojing.game_mind.feedback_items", changed)
    assert creator.get(f"/api/projects/{pid}/game-mind").status_code == 409


@pytest.mark.parametrize("edit", [False, True])
def test_returning_from_a_note_allows_only_viewport_changes(creator, monkeypatch, edit):
    from ruojing import canvas_api

    store = creator.app.state.services.storage
    pid = store.create_project("画布定位", "web", "2d")["id"]
    design = node("game", "game", "白日小铺")
    note = node("note", "note", "营业规则", {"text": "仅白天营业"})
    before = {"nodes": [design, note]}
    after = {**before, "viewport": {"x": 150, "y": 100, "zoom": 1.2}}
    if edit:
        after["nodes"] = [design, {**note, "name": "另一个方案"}]
    versions = iter([(before, "a" * 64), (after, "b" * 64)])
    monkeypatch.setattr(canvas_api, "_read", lambda *args: next(versions))
    result = creator.get(f"/api/projects/{pid}/game-mind")
    assert result.status_code == (409 if edit else 200), result.text
    if not edit:
        assert result.json()["canvas_revision"] == "b" * 64
