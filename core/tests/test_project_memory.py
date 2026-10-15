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
