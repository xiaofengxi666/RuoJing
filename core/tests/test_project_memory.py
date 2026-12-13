import asyncio
import json

from conftest import call, creator_client, reply, tool_results
from ruojing.library import KnowledgeInput, context_prompt
from ruojing.project_memory import memory_prompt
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.storage import Storage
import pytest


def history_run(pid):
    return dict(id="run_previous", project_id=pid, status="completed", version_id="ver_123456789abc", notes=[
        dict(kind="decision", text="棋盘使用蓝色，保留高对比度", task_id="design"),
        dict(kind="rejected", text="否定三消玩法：会破坏原有双卡配对规则", task_id="design"),
        dict(kind="issue", text="重开后计步未归零，重置 moves 后解决", task_id="build")],
        steering=[dict(id="steer_1", text="保持中文按钮，不需要英文版")],
        tasks=[dict(id="qa", title="验收", qa=dict(issues=[dict(detail="结算按钮不能点击")]))])


def test_withdrawn_steering_is_not_collected_or_recalled(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory withdrawal", "web", "2d")["id"]
    run = dict(id="run_withdrawal", project_id=pid, status="completed", notes=[], tasks=[], steering=[
        dict(id="withdrawn", text="按钮改成蓝色", status="withdrawn"),
        dict(id="accepted", text="保留中文按钮", status="scheduled"),
        dict(id="legacy", text="保留键盘操作"),
    ])
    first = store.memory.collect(run)
    assert {item["source"] for item in first} == {"steering:accepted", "steering:legacy"}
    assert store.memory.collect(run) == first
    recalled = Storage(tmp_path).memory.retrieve(pid, "蓝色按钮")
    assert all(item["source"] != "steering:withdrawn" for item in recalled)
    assert "按钮改成蓝色" not in memory_prompt(recalled)


def test_steering_lifetime_reaches_the_model_and_history_search(services):
    service = services(lambda *_: reply("安排已记录。"))
    store = service.storage
    pid = store.create_project("scope", "web", "2d")["id"]
    one_run = "仅本次录屏用半速播放。"
    lasting = "本项目始终保留键盘操作。"
    manual = "试玩时使用旁白甲。"
    withdrawn = "换成橙紫色按钮。"

    async def scenario():
        team = Team(service)
        first = team.start(pid, "安排屏幕录制", mode="expert", role="web_engineer")
        rid = first["id"]
        team.steer(rid, one_run + lasting, "mixed")
        team.steer(rid, manual, "override", memory_scope="project")
        team.update_steering(rid, "override", manual, memory_scope="run")
        team.steer(rid, withdrawn, "withdraw")
        team.withdraw_steering(rid, "withdraw")
        with pytest.raises(ValueError, match="标识"):
            team.steer(rid, manual, "override", memory_scope="project")
        await team.active[rid]
        assert first["status"] == "completed"
        assert any(one_run + lasting in str(req["messages"]) for req in service.model.requests)
        cid = first["conversation_id"]
        assert store.conversations.page(pid, cid, search=one_run)["items"]
        handoff = store.conversations.create(pid, source_id=cid)["active_id"]
        for chat_id in [cid, handoff]:
            service.model.requests.clear()
            later = team.start(pid, "给结算页提一条背景音乐建议", mode="expert", role="web_engineer",
                               conversation_id=chat_id)
            await team.active[later["id"]]
            assert later["status"] == "completed" and service.model.requests
            messages = str(service.model.requests[0]["messages"])
            assert lasting in messages
            assert all(value not in messages for value in [one_run, manual, withdrawn])

    asyncio.run(scenario())


def test_old_steering_fragments_are_filtered_without_rewriting_memory(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("older memory", "web", "2d")["id"]
    parts = ["仅本次" + "临时说明" * 299 + "。", "录屏结束。整个项目保留键盘操作。"]
    path = store.memory.path(pid)
    original = json.dumps([dict(id=f"old_{i}", kind="correction", source="steering:s1",
                                text=text, created_at="2026-01-01", enabled=True, run_status="completed",
                                project_id=pid, run_id="run_old", task_id=None)
                           for i, text in enumerate(parts)], ensure_ascii=False)
    path.write_text(original, encoding="utf-8")
    recalled = store.memory.retrieve(pid, "录屏")
    assert [item["text"] for item in recalled] == ["整个项目保留键盘操作。"]
    manifest = store.memory.build_manifest(pid)
    assert "录屏" not in manifest and "临时说明" not in manifest and "键盘操作" in manifest
    assert path.read_text(encoding="utf-8") == original
    store.memory.toggle(pid, "old_0", False)
    store.memory.toggle(pid, "old_0", True)
    assert "临时说明" not in store.memory.build_manifest(pid)
    store.memory.update(pid, "old_0", text="仅本次是这个关卡的正式名称。", expected_revision=3)
    assert "正式名称" in memory_prompt(store.memory.retrieve(pid, "关卡"))
    store.memory.update(pid, "old_0", restore_revision=1, expected_revision=4)
    assert "临时说明" not in store.memory.build_manifest(pid)


def test_explicit_project_scope_and_run_only_attachments(tmp_path):
    from ruojing.run_index import active_corrections
    from ruojing.steering_memory import project_steering_text

    store = Storage(tmp_path)
    pid = store.create_project("overrides", "web", "2d")["id"]
    run = dict(id="run_scope", project_id=pid, status="completed", steering=[
        dict(id="explicit", text="仅本次是游戏内的一项道具名。", memory_scope="project"),
        dict(id="picture", text="", memory_scope="run", attachments=[dict(ref="asset_demo", name="演示图")]),
    ])
    assert project_steering_text(dict(text="只在这次演示中使用。")) is None
    assert project_steering_text(dict(text="only for this run use half speed")) is None
    assert project_steering_text(dict(text="以后都保留手柄输入；只在本轮显示辅助线。")) == "以后都保留手柄输入；"
    assert active_corrections(run, project_only=True) == [run["steering"][0]["text"]]
    store.memory.collect(run)
    assert "道具名" in memory_prompt(Storage(tmp_path).memory.retrieve(pid, "项目"))


def test_persistent_attributed_idempotent_project_isolation(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory", "web", "2d")["id"]
    run = history_run(pid)
    first = store.memory.collect(run)
    assert len(first) == 5
    assert {m["kind"] for m in first} == {"decision", "correction", "rejected", "failure"}
    assert store.memory.collect(run) == first
    restarted = Storage(tmp_path)
    assert restarted.memory.list(pid) == first
    other = restarted.create_project("other", "web", "2d")["id"]
    assert restarted.memory.retrieve(other, "重开") == []
    assert all(m["run_id"] == run["id"] and m["version_id"] == run["version_id"] for m in first)


def test_retrieval_matches_chinese_failures_and_suppresses_disabled(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory", "web", "2d")["id"]
    items = store.memory.collect(history_run(pid))
    selected = store.memory.retrieve(pid, "修复重开计步")
    assert any("重置 moves" in m["text"] for m in selected)
    assert not any(m["kind"] == "rejected" for m in selected)
    entry = next(m for m in items if "重置 moves" in m["text"])
    store.memory.toggle(pid, entry["id"], False)
    store.memory.collect(history_run(pid))
    assert not any(m["id"] == entry["id"] for m in store.memory.retrieve(pid, "重开计步"))
    assert "优先级低于当前用户需求" in memory_prompt(selected)
    assert "历史问题不代表现在仍有故障" in memory_prompt(selected)


def test_long_correction_retrieves_tail_with_bounded_context(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory", "web", "2d")["id"]
    run = history_run(pid)
    run["steering"][0]["text"] = "通用说明" * 800 + "结算必须保留重开按钮"
    store.memory.collect(run)
    selected = store.memory.retrieve(pid, "结算重开按钮", budget=2400)
    assert any("结算必须" in m["text"] for m in selected)
    assert sum(len(m["text"]) for m in selected) <= 2400


def test_knowledge_retrieves_relevant_passage_beyond_first_6000(services):
    service = services(lambda *_: reply("done"))
    project = service.storage.create_project("memory", "web", "2d")
    content = "无关的美术参考。" * 1100 + "\n暂停时必须冻结物理步进，保留 pauseState 并在继续时复位计时器。"
    item = service.library.save("knowledge", KnowledgeInput(title="设计笔记", content=content,
        source="测试", status="published", project_id=project["id"]))
    snapshot = service.library.snapshot(project, "修复暂停 pauseState", service.settings, [])
    # 超出常驻预算的本项目知识转入目录，专家按关注点读取原文任意位置的相关段落。
    assert snapshot["knowledge"] == [] and snapshot["knowledge_catalog"][0]["id"] == item["id"]
    assert f"- {item['id']} v1「本项目」：设计笔记" in context_prompt(snapshot, "web_engineer")
    ctx = ToolContext(service, project["id"], task_id="fix", role="web_engineer", session_id="task:fix")
    ctx.state.update(knowledge_catalog=snapshot["knowledge_catalog"])
    ok, output = asyncio.run(registry.call(ctx, "read_knowledge", json.dumps(
        {"knowledge_id": item["id"], "focus": "暂停 pauseState"}), ["read_knowledge"]))
    assert ok and "冻结物理步进" in output.text and len(ctx.state["knowledge_reads"][0]["ranges"]) > 1
    assert any(start > 6000 for start, _ in ctx.state["knowledge_reads"][0]["ranges"])


def test_next_queued_run_receives_prior_run_memory_and_records_rejected(services):
    def script(messages, _tools):
        if tool_results(messages):
            return reply("完成")
        return reply("", call("post_note", kind="rejected", text="不用自动翻牌：会破坏玩家记忆挑战"))
    service = services(script)
    pid = service.storage.create_project("memory", "web", "2d")["id"]
    async def scenario():
        team = Team(service)
        first = team.start(pid, "评估自动翻牌", mode="expert", role="web_engineer")
        second = team.start(pid, "继续调整翻牌", mode="expert", role="web_engineer")
        await asyncio.gather(team.active[first["id"]], team.active[second["id"]])
        assert first["status"] == second["status"] == "completed"
        chosen = second["context"]["project_memories"]
        assert chosen and chosen[0]["run_id"] == first["id"]
        assert any("本项目的历史记忆" in req["messages"][0]["content"] for req in service.model.requests)
        service.settings.update({"memory": {"enabled": False}})
        third = team.start(pid, "再评估翻牌", mode="expert", role="web_engineer")
        count = len(service.storage.memory.list(pid))
        await team.active[third["id"]]
        assert third["context"]["project_memories"] == []
        assert len(service.storage.memory.list(pid)) == count
    asyncio.run(scenario())


def test_memory_api_preview_and_disable(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("memory", "web", "2d")["id"]
        store.memory.collect(history_run(pid))
        url = f"/api/projects/{pid}/memories"
        items = client.get(url).json()["items"]
        entry = items[0]
        response = client.patch(url + "/" + entry["id"], json={"enabled": False})
        assert response.status_code == 200 and not response.json()["enabled"]
        selected = client.post("/api/context/preview", json=dict(project_id=pid, prompt="重开计步")).json()["project_memories"]
        assert all(m["id"] != entry["id"] for m in selected)
        assert any("重置 moves" in m["text"] for m in selected)
        assert client.get(url, headers={"Authorization": ""}).status_code == 401


def test_memory_lifecycle_preserves_history_and_reactivation(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory states", "web", "2d")["id"]
    items = store.memory.collect(history_run(pid))
    decision = next(m for m in items if m["kind"] == "decision")
    failure = next(m for m in items if "重置 moves" in m["text"])
    snapshot = store.memory.retrieve(pid, "蓝色 重开计步")
    store.memory.update(pid, decision["id"], state="superseded")
    store.memory.update(pid, failure["id"], state="resolved")
    store.memory.collect(history_run(pid))  # An old run cannot reactivate retired memories.
    selected = Storage(tmp_path).memory.retrieve(pid, "蓝色 重开计步")
    assert not {decision["id"], failure["id"]} & {m["id"] for m in selected}
    assert len(store.memory.list(pid)) == len(items)
    assert all(m.get("state", "active") == "active" for m in snapshot)
    assert {decision["id"], failure["id"]} <= {m["id"] for m in snapshot}
    store.memory.update(pid, failure["id"], state="active")
    assert failure["id"] in {m["id"] for m in store.memory.retrieve(pid, "重开计步")}
    with pytest.raises(ValueError, match="历史问题"):
        store.memory.update(pid, decision["id"], state="resolved")


def test_memory_lifecycle_api_validation_and_preview(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("memory api", "web", "2d")["id"]
        items = store.memory.collect(history_run(pid))
        entry = next(m for m in items if m["kind"] == "decision")
        url = f"/api/projects/{pid}/memories/{entry['id']}"
        assert client.patch(url, json={}).status_code == 422
        assert client.patch(url, json={"state": "deleted"}).status_code == 422
        assert client.patch(url, json={"state": "resolved"}).status_code == 400
        assert client.patch(url, json={"state": "superseded"}).status_code == 200
        selected = client.post("/api/context/preview", json=dict(project_id=pid, prompt="蓝色棋盘")).json()["project_memories"]
        assert entry["id"] not in {m["id"] for m in selected}
        assert client.patch(url, json={"state": "active", "enabled": True}).json()["state"] == "active"


def restored_project(store):
    """v0 → 运行 run_previous 产出 v1（带记忆）→ 恢复到 v0。返回 (pid, v0, 恢复结果, 记忆)。"""
    pid = store.create_project("memory lineage", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "v0\n")
    base = store.history.capture(pid, kind="run_start", label="运行前")
    store.memory.add(pid, "棋盘必须保留高对比度配色", "decision")
    store.write_game_file(pid, "index.html", "v1\n")
    run = history_run(pid)
    run["version_id"] = store.history.capture(pid, kind="run_end", label="蓝色棋盘", parent_id=base["id"])["id"]
    items = store.memory.collect(run)
    assert store.memory.version_flags(pid, items) == (set(), set())
    result = store.history.restore(pid, base["id"], store.game_revision(pid))
    return pid, base, result, items


def test_restore_marks_undone_decisions_stale_and_failures_may_recur(tmp_path):
    store = Storage(tmp_path)
    pid, base, result, items = restored_project(store)
    stale, recur = store.memory.version_flags(pid, store.memory.list(pid))
    previous = [m for m in items if m["run_id"] == "run_previous"]
    # 被撤回版本的设计决定待核对，历史问题可能复发；否定方案、用户修正和手动记录不随源码回退。
    assert stale == {m["id"] for m in previous if m["kind"] == "decision"}
    assert recur == {m["id"] for m in previous if m["kind"] == "failure"}
    decision = next(m for m in items if m["text"].startswith("棋盘使用蓝色"))
    failure = next(m for m in items if "重置 moves" in m["text"])
    selected = store.memory.retrieve(pid, "棋盘蓝色")
    ids = [m["id"] for m in selected]
    assert decision["id"] in ids and next(m for m in selected if m["id"] == decision["id"])["stale"]
    # 不作为常驻约束，排在有效记忆之后，并在提示词中注明待核对。
    assert all(not m.get("stale") for m in selected[:ids.index(decision["id"])])
    assert decision["id"] not in {m["id"] for m in store.memory.retrieve(pid, "无关需求")}
    assert "待核对" in memory_prompt(selected)
    assert "待核对" not in memory_prompt([m for m in selected if not m.get("stale")])
    # 历史问题保持原有优先级：紧随常驻约束、排在相关记忆最前，只提示可能复发。
    selected = store.memory.retrieve(pid, "修复重开计步")
    index = [m["id"] for m in selected].index(failure["id"])
    assert selected[index]["may_recur"] and not selected[index].get("stale")
    assert all(m["kind"] in {"correction", "decision"} and not m.get("stale") for m in selected[:index])
    prompt = memory_prompt([selected[index]])
    assert "可能复发" in prompt and "记录此问题时所在的版本已被撤回" in prompt and "待核对" not in prompt
    # 恢复回撤回前的状态，标记自动解除，不改写 memory.json。
    store.history.restore(pid, result["backup_id"], store.game_revision(pid))
    assert store.memory.version_flags(pid, store.memory.list(pid)) == (set(), set())
    assert all(m["revision"] == 1 for m in store.memory.list(pid))


def test_confirm_reanchors_stale_decision_and_dream_skips_it(tmp_path):
    store = Storage(tmp_path)
    pid, base, result, items = restored_project(store)
    decision = next(m for m in items if m["text"].startswith("棋盘使用蓝色"))
    failure = next(m for m in items if "重置 moves" in m["text"])
    store.memory.add(pid, "棋盘使用蓝色，保留高对比度", "decision")  # 与待核对记录近似重复
    batch = store.memory.dream(pid)
    assert decision["id"] not in {c["memory_id"] for c in batch["changes"]}
    # 历史问题不待核对，无需确认；改写内容也不解除可能复发。
    with pytest.raises(ValueError, match="设计决定"):
        store.memory.update(pid, failure["id"], confirm=True)
    rewritten = store.memory.update(pid, failure["id"], text="重开后计步需归零", expected_revision=failure["revision"])
    assert "confirmed_versions" not in rewritten
    assert failure["id"] in store.memory.version_flags(pid, store.memory.list(pid))[1]
    confirmed = store.memory.update(pid, decision["id"], confirm=True)
    assert confirmed["action"] == "confirm" and confirmed["confirmed_versions"] == [result["version"]["id"]]
    edited = store.memory.update(pid, decision["id"], text="棋盘使用蓝色", expected_revision=confirmed["revision"])
    assert edited["confirmed_versions"] == [result["version"]["id"]]
    assert decision["id"] not in store.memory.version_flags(pid, store.memory.list(pid))[0]
    # 回滚到更早修订不算重新认可。
    rolled = store.memory.update(pid, decision["id"], restore_revision=1, expected_revision=edited["revision"])
    assert rolled["action"] == "restore"
    # 再恢复到比确认时更早的版本，确认随之失效。
    store.write_game_file(pid, "index.html", "v2\n")
    later = store.history.capture(pid, kind="run_end", label="之后")
    store.history.restore(pid, base["id"], later["revision"])
    assert decision["id"] in store.memory.version_flags(pid, store.memory.list(pid))[0]


def test_resolved_failure_resurfaces_when_fix_version_is_undone(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("memory recur", "web", "2d")["id"]
    store.write_game_file(pid, "index.html", "bug\n")
    base = store.history.capture(pid, kind="run_start", label="修复前")
    failure = store.memory.add(pid, "重开后计步未归零", "failure")
    store.write_game_file(pid, "index.html", "fixed\n")
    fixed = store.history.capture(pid, kind="run_end", label="修复计步", parent_id=base["id"])
    resolved = store.memory.update(pid, failure["id"], state="resolved")
    assert resolved["resolved_version"] == fixed["id"]
    assert store.memory.retrieve(pid, "重开计步") == []
    # 恢复到修复之前：修复随之撤回，已解决的问题按原有优先级重新参与检索。
    result = store.history.restore(pid, base["id"], store.game_revision(pid))
    selected = store.memory.retrieve(pid, "重开计步")
    assert [m["id"] for m in selected] == [failure["id"]] and selected[0]["may_recur"]
    assert "标记已解决时所在的版本已被撤回" in memory_prompt(selected)
    # 恢复回修复后的版本自动解除；在当前版本上再次标记已解决也会解除。
    store.history.restore(pid, result["backup_id"], store.game_revision(pid))
    assert store.memory.retrieve(pid, "重开计步") == []
    store.history.restore(pid, base["id"], store.game_revision(pid))
    assert failure["id"] in store.memory.version_flags(pid, store.memory.list(pid))[1]
    again = store.memory.update(pid, failure["id"], state="resolved")
    assert again["resolved_version"] not in {None, fixed["id"]}
    assert store.memory.retrieve(pid, "重开计步") == []
    # 重新作为参考时清除解决版本；回滚到已解决的修订会恢复当时的锚点。
    reopened = store.memory.update(pid, failure["id"], state="active")
    assert "resolved_version" not in reopened
    rolled = store.memory.update(pid, failure["id"], restore_revision=resolved["revision"],
                                 expected_revision=reopened["revision"])
    assert rolled["state"] == "resolved" and rolled["resolved_version"] == fixed["id"]
    assert failure["id"] in store.memory.version_flags(pid, store.memory.list(pid))[1]


def test_memory_api_reports_version_flags_and_confirms(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid, _, _, items = restored_project(store)
        url = f"/api/projects/{pid}/memories"
        listed = {m["id"]: m for m in client.get(url).json()["items"]}
        decision = next(m for m in items if m["text"].startswith("棋盘使用蓝色"))
        failure = next(m for m in items if "重置 moves" in m["text"])
        assert listed[decision["id"]]["stale"] and not listed[decision["id"]]["may_recur"]
        assert listed[failure["id"]]["may_recur"] and not listed[failure["id"]]["stale"]
        assert not all(m["stale"] or m["may_recur"] for m in listed.values())
        assert client.patch(f"{url}/{failure['id']}", json={"confirm": True}).status_code == 400
        preview = client.post("/api/context/preview", json=dict(project_id=pid, prompt="重开计步")).json()
        assert next(m for m in preview["project_memories"] if m["id"] == failure["id"])["may_recur"]
        assert client.patch(f"{url}/{decision['id']}", json={"confirm": False}).status_code == 422
        assert client.patch(f"{url}/{decision['id']}", json={"confirm": True, "restore_revision": 1}).status_code == 422
        assert client.patch(f"{url}/{decision['id']}", json={"confirm": True}).status_code == 200
        assert not {m["id"]: m["stale"] for m in client.get(url).json()["items"]}[decision["id"]]
        preview = client.post("/api/context/preview", json=dict(project_id=pid, prompt="棋盘蓝色")).json()
        assert not any(m.get("stale") for m in preview["project_memories"] if m["id"] == decision["id"])


def test_global_scope_and_bounded_memory_manifest_with_slug_tail(tmp_path):
    from ruojing.project_memory import build_memory_manifest

    store = Storage(tmp_path)
    pid = store.create_project("双作用域记忆", "web", "2d")["id"]
    store.memory.add(pid, "本项目的关卡按钮使用圆角蓝底", "decision")
    g1 = store.memory.add_global("所有游戏默认提供静音按钮与键盘暂停快捷键", "decision")
    assert g1["scope"] == "global" and len(store.memory.list_global()) == 1

    combined = store.memory.retrieve_with_global(pid, "静音按钮和暂停快捷键")
    scopes = {item["scope"] for item in combined}
    assert scopes == {"project", "global"}
    prompt = memory_prompt(combined)
    assert "来源：全局偏好" in prompt and "静音按钮" in prompt

    # Build a byte-bounded manifest with full lines up to 3/4 budget, then compact slug tail.
    many = [
        {"id": f"mem_{i:02d}", "scope": "global" if i == 0 else "project", "kind": "decision",
         "text": f"第 {i} 条较长的项目规范说明，用于验证索引字节预算和尾部压缩表现"}
        for i in range(20)
    ]
    manifest = build_memory_manifest(many, max_bytes=700)
    assert manifest.startswith("# 记忆索引")
    assert "[全局/设计决定]" in manifest
    assert "- 其余条目：" in manifest
    assert "超出索引预算未展开" in manifest
    assert len(manifest.encode("utf-8")) <= 760

    project_manifest = store.memory.build_manifest(pid, max_bytes=2048)
    assert "[项目/设计决定]" in project_manifest and "[全局/设计决定]" in project_manifest


def test_context_preview_includes_global_memories_when_present(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        pid = client.post("/api/projects", json={"name": "全局预览", "engine": "web", "dimension": "2d"}).json()["id"]
        store = client.app.state.services.storage
        store.memory.add(pid, "关卡使用像素字体", "decision")
        store.memory.add_global("所有作品必须支持键盘暂停", "decision")
        preview = client.post("/api/context/preview", json={"project_id": pid, "prompt": "键盘暂停与字体"}).json()
        scopes = {item.get("scope") for item in preview["project_memories"]}
        assert scopes == {"project", "global"}


def test_memory_temporal_decay_staleness_note_mmr_and_pre_compaction_flush(tmp_path):
    from datetime import datetime, timedelta, timezone
    from ruojing.project_memory import temporal_decay_factor
    from ruojing.runtime.context import STEERING_HEADER, extract_pre_compaction_memories

    store = Storage(tmp_path)
    pid = store.create_project("decay-mmr", "web", "2d")["id"]
    old_dt = datetime(2026, 1, 1, tzinfo=timezone.utc)
    now_dt = old_dt + timedelta(days=60)
    items = [
        dict(id="m_old", kind="failure", text="跳跃碰撞判定在边缘会穿透地板", source="qa:1",
             run_id="r1", run_status="completed", task_id="qa", version_id=None, enabled=True,
             state="active", created_at=old_dt.isoformat(), revision=1, history=[]),
        dict(id="m_new_1", kind="failure", text="跳跃碰撞判定在平台边缘会穿透地板", source="qa:2",
             run_id="r2", run_status="completed", task_id="qa", version_id=None, enabled=True,
             state="active", created_at=(now_dt - timedelta(hours=12)).isoformat(), revision=1, history=[]),
        dict(id="m_new_dup", kind="failure", text="跳跃碰撞判定在平台边缘会穿透地板问题", source="qa:3",
             run_id="r3", run_status="completed", task_id="qa", version_id=None, enabled=True,
             state="active", created_at=(now_dt - timedelta(days=1)).isoformat(), revision=1, history=[]),
        dict(id="m_diverse", kind="failure", text="跳跃音效在落地碰撞时重复触发两次", source="qa:4",
             run_id="r4", run_status="completed", task_id="qa", version_id=None, enabled=True,
             state="active", created_at=(now_dt - timedelta(days=2)).isoformat(), revision=1, history=[]),
    ]
    store.memory.path(pid).write_text(json.dumps(items, ensure_ascii=False), encoding="utf-8")
    assert temporal_decay_factor(old_dt.isoformat(), now_dt=now_dt) < 0.3

    recalled = store.memory.retrieve(pid, "跳跃 碰撞", limit=4, now_dt=now_dt, mmr_lambda=0.6)
    assert recalled[0]["id"] == "m_new_1"
    assert recalled[1]["id"] == "m_diverse"
    old_entry = next(item for item in recalled if item["id"] == "m_old")
    assert old_entry["age_days"] >= 60 and "时效提示" in memory_prompt([old_entry])

    flushed = extract_pre_compaction_memories([
        {"role": "user", "content": STEERING_HEADER + "\n\n保留键盘方向键和 WASD"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "post_note", "arguments": json.dumps(
                {"kind": "decision", "text": "关卡地图使用 32x32 瓦片尺寸"}, ensure_ascii=False)}},
        ]},
        {"role": "tool", "tool_call_id": "c2", "content": "err", "_tool_outcome": {"ok": False, "summary": "Canvas 尺寸未初始化"}},
    ])
    assert {(item["kind"], item["text"]) for item in flushed} == {
        ("correction", "保留键盘方向键和 WASD"),
        ("decision", "关卡地图使用 32x32 瓦片尺寸"),
        ("failure", "Canvas 尺寸未初始化"),
    }
