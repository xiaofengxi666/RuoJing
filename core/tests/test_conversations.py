"""Project chat continuity with isolated synthetic histories and a scripted model."""
import asyncio
import pytest

from conftest import creator_client, reply
from ruojing.conversations import conversation_prompt
from ruojing.runtime.team import Team
from ruojing.storage import Storage
from ruojing.submissions import RunInput


@pytest.fixture
def project(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("聊天测试项目", "web", "2d")["id"]
    return store, pid


def save_turn(store, pid, rid, *, cid=None, prompt="合成需求", result="合成结果", **fields):
    run = dict(id=rid, project_id=pid, prompt=prompt, summary=result, status="completed", mode="expert",
               role="designer", tasks=[], created_at="2026-11-09T00:00:00Z", finished_at=None)
    run.update(fields)
    store.conversations.bind(run, cid)
    store.save_run(run)
    return run


def test_existing_runs_are_grouped_without_rewriting_history(project):
    store, pid = project
    legacy = dict(id="run_legacy", project_id=pid, prompt="原来的游戏需求", status="completed",
                  tasks=[], created_at="2026-11-01T00:00:00Z", summary="已有角色和关卡")
    store.save_run(legacy)
    path = store.project_dir(pid) / "runs/run_legacy.json"
    before = path.read_bytes()
    chats = store.conversations.list(pid)
    assert chats["items"][0]["run_count"] == 1
    assert chats["items"][0]["last_run_id"] == "run_legacy"
    snapshot = store.conversations.snapshot(pid, chats["default_id"])
    assert "原来的游戏需求" in snapshot["text"] and "已有角色和关卡" in snapshot["text"]
    assert path.read_bytes() == before


def test_selected_chat_and_handoff_survive_restart(project):
    store, pid = project
    first = save_turn(store, pid, "run_first", prompt="像素风，主角可以二段跳", result="已经完成移动与二段跳")
    chats = store.conversations.create(pid, source_id=first["conversation_id"])
    second_id = chats["active_id"]
    assert second_id != first["conversation_id"]
    save_turn(store, pid, "run_second", cid=second_id, prompt="现在设计敌人", result="敌人使用巡逻路线")
    reopened = Storage(store.root.parent)
    assert reopened.conversations.list(pid)["active_id"] == second_id
    context = reopened.conversations.snapshot(pid, second_id)
    assert "二段跳" in context["text"] and "巡逻路线" in context["text"]
    reopened.conversations.activate(pid, first["conversation_id"])
    assert Storage(store.root.parent).conversations.list(pid)["active_id"] == first["conversation_id"]


def test_independent_chats_keep_their_own_turns_and_cursor(project):
    store, pid = project
    a = save_turn(store, pid, "run_a", prompt="角色外观")
    b_id = store.conversations.create(pid)["active_id"]
    save_turn(store, pid, "run_b", cid=b_id, prompt="音效方案")
    save_turn(store, pid, "run_a2", cid=a["conversation_id"], prompt="调整角色颜色")
    snapshot = store.conversations.snapshot(pid, a["conversation_id"])
    assert "音效方案" not in snapshot["text"]
    page = store.runs_page(pid, conversation_id=a["conversation_id"], limit=1)
    assert page["items"][0]["id"] == "run_a2"
    rest = store.runs_page(pid, conversation_id=a["conversation_id"], limit=1, cursor=page["next_cursor"])
    assert rest["items"][0]["id"] == "run_a"
    with pytest.raises(ValueError, match="游标"):
        store.runs_page(pid, conversation_id=b_id, cursor=page["next_cursor"])


def test_snapshot_only_contains_earlier_submissions_and_live_corrections(project):
    store, pid = project
    first = save_turn(store, pid, "run_z", prompt="合成旧需求", result="还没有完成关卡", status="incomplete",
                      steering=[dict(text="保留键盘操作", status="consumed"), dict(text="撤回的方案", status="withdrawn")],
                      tasks=[dict(id="level", title="第二关", status="failed", error="缺少地图")])
    current = save_turn(store, pid, "run_a", prompt="继续上一轮")
    save_turn(store, pid, "run_future", prompt="尚未执行的后续要求")
    snapshot = store.conversations.snapshot(pid, first["conversation_id"], before_sequence=current["conversation_sequence"])
    assert snapshot["source_run_ids"] == [first["id"]]
    assert "保留键盘操作" in snapshot["text"] and "撤回的方案" not in snapshot["text"]
    assert "未完成" in snapshot["text"] and "缺少地图" in snapshot["text"]
    assert "尚未执行的后续要求" not in snapshot["text"]


def test_chat_search_full_fields_paging_and_legacy_isolation(project, monkeypatch):
    store, pid = project
    chats = store.conversations
    cid = chats.active_id(pid)
    needle = "Mix_100%中文"
    text = "长文本" * 500 + needle
    for key, fields in [
        ("prompt", {"prompt": text}), ("summary", {"result": text}), ("plan", {"proposal": {"plan": {"summary": text}}}),
        ("error", {"tasks": [{"id": "t", "title": "任务", "status": "failed", "error": text}]}),
        ("steering", {"steering": [dict(text=text, status="consumed")]}),
    ]:
        save_turn(store, pid, "run_" + key, cid=cid, **fields)
    legacy = dict(id="run_legacy", project_id=pid, prompt=needle, status="completed", tasks=[], created_at="2000")
    store.save_run(legacy)
    save_turn(store, pid, "run_withdrawn", steering=[dict(text=needle, status="withdrawn")])
    other = chats.create(pid)["active_id"]
    save_turn(store, pid, "run_hidden", cid=other, result=needle)
    # Search uses only the rebuilt index and doesn't reopen source runs to produce excerpts.
    store.rebuild_run_index()
    monkeypatch.setattr(store, "_load_run_file", lambda *_a, **_kw: pytest.fail("search opened a run"))
    first = chats.page(pid, cid, search=needle.lower(), limit=2)
    with pytest.raises(ValueError, match="游标"):
        chats.page(pid, cid, search="another", cursor=first["next_cursor"])
    with pytest.raises(ValueError, match="游标"):
        chats.page(pid, other, search=needle.lower(), cursor=first["next_cursor"])
    hits = []
    page = first
    while True:
        hits.extend(page["items"])
        if not page["next_cursor"]:
            break
        page = chats.page(pid, cid, search=needle.lower(), limit=2, cursor=page["next_cursor"])
    assert [hit["id"] for hit in hits] == ["run_steering", "run_error", "run_plan", "run_summary", "run_prompt", "run_legacy"]
    assert {hit["field"] for hit in hits} == {"prompt", "summary", "plan", "error", "steering"}
    assert all(needle in hit["excerpt"] and len(hit["excerpt"]) < 180 for hit in hits)
    assert chats.page(pid, cid, search="mixA100Z中文")["items"] == []


def test_rebuilt_index_recalls_old_correction_and_drops_withdrawn_text(project):
    store, pid = project
    for index in range(7):
        run = save_turn(store, pid, f"run_{index}")
        if index == 1:
            earlier = run
            earlier["steering"] = [dict(text="保留键盘操作", status="queued")]
            store.save_run(earlier)
    cid = earlier["conversation_id"]
    # Open an older cache to exercise migration from the authoritative run files.
    with store.run_index.connect() as db:
        db.execute("PRAGMA user_version=4")
    store = Storage(store.root.parent)
    def search():
        return store.conversations.snapshot(pid, cid, query="保留键盘操作", budget=1800)
    result = search()
    assert earlier["id"] in result["source_run_ids"] and "保留键盘操作" in result["text"]
    assert len(result["text"]) <= 1800
    earlier["steering"][0]["status"] = "withdrawn"
    store.save_run(earlier)
    assert earlier["id"] not in search()["source_run_ids"]
    assert "保留键盘操作" not in search()["text"]


def test_context_has_a_budget_and_retains_recent_and_relevant_older_turns(project):
    store, pid = project
    for index in range(12):
        save_turn(store, pid, f"run_{index}", prompt="存档系统槽位" if index == 4 else f"合成需求{index}",
                  result=("存档系统保留三个槽位" if index == 4 else f"合成结果{index}") + "详细说明" * 1000)
    cid = store.conversations.list(pid)["default_id"]
    snapshot = store.conversations.snapshot(pid, cid, query="存档系统槽位", budget=4000)
    assert len(snapshot["text"]) <= 4000
    assert {"run_0", "run_4", "run_10", "run_11"} <= set(snapshot["source_run_ids"])
    assert snapshot["omitted_turns"] > 0 and snapshot["truncated"]
    assert store.find_run("run_4")["summary"].endswith("详细说明" * 1000)


def test_long_request_does_not_hide_the_result_or_latest_correction(project):
    store, pid = project
    run = save_turn(store, pid, "run_long", prompt="较长游戏需求" * 1200, result="已保存角色配色，关卡仍未完成",
                    steering=[dict(text="历史说明" * 1000, status="consumed"),
                              dict(text="最新修正：改用手柄操作", status="consumed")])
    snapshot = store.conversations.snapshot(pid, run["conversation_id"], budget=2000)
    assert len(snapshot["text"]) <= 2000
    assert "最新修正：改用手柄操作" in snapshot["text"]
    assert "已保存角色配色，关卡仍未完成" in snapshot["text"]


def test_queued_followup_reads_predecessor_result_and_saves_exact_context(services):
    svc = services(lambda *_: reply("确认使用青绿色像素主角"))
    pid = svc.storage.create_project("合成连续聊天", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        first = team.gateway.submit(pid, RunInput(prompt="设计一个像素主角", mode="expert", role="designer"), request_id="first")
        second_body = RunInput(prompt="沿用刚才的配色", mode="expert", role="designer",
                               conversation_id=first["conversation_id"])
        second = team.gateway.submit(pid, second_body, request_id="second")
        duplicate = team.gateway.submit(pid, second_body, request_id="second")
        assert duplicate["id"] == second["id"]
        assert duplicate["conversation_sequence"] == 2
        await asyncio.gather(*list(team.active.values()))
        return first, second

    first, second = asyncio.run(scenario())
    assert first["summary"] == "确认使用青绿色像素主角"
    snapshot = second["context"]["conversation"]
    assert "确认使用青绿色像素主角" in snapshot["text"]
    assert snapshot["source_run_ids"] == [first["id"]]
    assert any(conversation_prompt(snapshot) in request["messages"][0]["content"] for request in svc.model.requests)
    persisted = Storage(svc.storage.root.parent).find_run(second["id"])
    assert persisted["context"]["conversation"] == snapshot
    first["summary"] = "后来的更改"
    svc.storage.save_run(first)
    assert "后来的更改" not in persisted["context"]["conversation"]["text"]


def test_invalid_metadata_is_not_reset(project):
    store, pid = project
    store.conversations.list(pid)
    path = store.project_dir(pid) / "conversations.json"
    path.write_text('{"version":', encoding="utf-8")
    before = path.read_bytes()
    with pytest.raises(ValueError, match="未被覆盖"):
        store.conversations.list(pid)
    assert path.read_bytes() == before


def test_new_backend_continues_the_persisted_chat(services):
    original = services(lambda *_: reply("上次确认：使用三格存档，保留触屏操作"))
    pid = original.storage.create_project("合成重启续接", "web", "2d")["id"]

    async def submit(svc, prompt, cid=None):
        team = Team(svc)
        run = team.start(pid, prompt, mode="expert", role="designer", conversation_id=cid)
        await asyncio.gather(*list(team.active.values()))
        return run

    first = asyncio.run(submit(original, "确定游戏存档与操作方式"))
    restarted = services(lambda *_: reply("合成后续答复"))
    second = asyncio.run(submit(restarted, "继续实现刚才确定的方案", first["conversation_id"]))
    assert second["conversation_sequence"] == 2
    assert second["context"]["conversation"]["source_run_ids"] == [first["id"]]
    assert any("使用三格存档，保留触屏操作" in request["messages"][0]["content"]
               for request in restarted.model.requests)


def test_chat_api_switching_and_project_associations(services, monkeypatch):
    from ruojing.services import Services
    svc = services(lambda *_: reply("测试结果"))
    monkeypatch.setattr(Services, "create", lambda: svc)
    with creator_client(monkeypatch) as client:
        pid = svc.storage.create_project("合成聊天 API", "web", "2d")["id"]
        root = f"/api/projects/{pid}/conversations"
        original = client.get(root).json()["active_id"]
        save_turn(svc.storage, pid, "run_search", cid=original, prompt="历史搜索")
        assert client.get(f"{root}/{original}/search", params={"q": "搜索"}).json()["items"][0]["id"] == "run_search"
        assert client.get(f"{root}/{original}/search", params={"q": "  "}).status_code == 400
        created = client.post(root, json={"source_id": original})
        assert created.status_code == 200
        selected = created.json()["active_id"]
        assert selected != original
        assert client.post(f"{root}/{original}/activate").json()["active_id"] == original
        assert client.get(f"/api/projects/{pid}/runs/page", params={"conversation_id": selected}).json()["items"] == []
        other = svc.storage.create_project("另一个合成项目", "web", "2d")["id"]
        response = client.post(f"/api/projects/{other}/conversations/{selected}/activate")
        assert response.status_code == 400
        assert client.post(root, json={"source_id": "missing"}).status_code == 422
