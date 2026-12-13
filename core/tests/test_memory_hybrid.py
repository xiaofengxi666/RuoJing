import asyncio
import json
from datetime import datetime, timezone

import pytest

from conftest import creator_client, reply
from ruojing.harness import memory as policy
from ruojing.project_memory import _hybrid_priority
from ruojing.runtime.team import Team
from ruojing.storage import Storage


def seed(store, pid):
    primary = store.memory.add(pid, "冲刺冷却由体力决定", "correction")
    for index in range(4):
        store.memory.add(pid, f"菜单背景使用浅色 {index}")
    return primary


def test_hybrid_uses_explicit_confirmation_not_metadata_and_limits_heat():
    now_dt = datetime(2026, 12, 12, tzinfo=timezone.utc)
    item = dict(id="one", revision=3, source="team_note", kind="decision", action="edit",
                created_at="2026-01-01", updated_at="2026-11-12", history=[])
    edited = _hybrid_priority(item, {}, now_dt)
    assert edited == pytest.approx(0.65 + 0.25 / 2)
    item["history"].append(dict(action="edit", updated_at=item["updated_at"]))
    item.update(action="toggle", revision=4, updated_at=now_dt.isoformat())
    assert _hybrid_priority(item, {("one", 3): 100}, now_dt) == edited
    assert _hybrid_priority(item, {("one", 4): 100}, now_dt) == pytest.approx(edited + 0.10)
    assert policy.priority(1, 1, 8) == pytest.approx(1.0)


def test_persisted_toggle_and_state_only_edits_never_refresh_confirmation(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    pid = store.create_project("确认时间", "web", "2d")["id"]
    memory = store.memory
    now_dt = datetime(2026, 12, 12, tzinfo=timezone.utc)
    monkeypatch.setattr("ruojing.project_memory.now", lambda: "2026-11-12T00:00:00+00:00")
    original = memory.add(pid, "保持手柄输入")
    identity = original["id"]
    initial = _hybrid_priority(original, {}, now_dt)
    monkeypatch.setattr("ruojing.project_memory.now", now_dt.isoformat)
    memory.toggle(pid, identity, False)
    memory.toggle(pid, identity, True)
    memory.update(pid, identity, state="superseded")
    memory.update(pid, identity, state="active")
    item, = memory.list(pid)
    assert item["action"] == "state" and item["history"][1]["action"] == "toggle"
    assert _hybrid_priority(item, {}, now_dt) == initial == pytest.approx(0.775)
    for entry in [*item["history"][1:], item]:
        entry["action"] = "edit"
    assert _hybrid_priority(item, {}, now_dt) == initial
    confirmed = memory.update(pid, identity, confirm=True)
    assert _hybrid_priority(confirmed, {}, now_dt) == pytest.approx(0.90)


def test_shadow_is_read_only_and_preserves_classic_ranking_and_limits(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("影子对照", "web", "2d")["id"]
    primary = seed(store, pid)
    mem = store.memory
    before = mem.path(pid).read_bytes()
    baseline = mem.retrieve(pid, "冲刺冷却")
    assert primary["id"] != baseline[0]["id"]
    actual, shadow = mem.recall(pid, "冲刺冷却", {"memory_shadow": True})
    assert actual == baseline and shadow["applied"] == "classic" and shadow["reordered"]
    assert shadow["hybrid"][0] == primary["id"] and "冲刺" not in json.dumps(shadow, ensure_ascii=False)
    hybrid, report = mem.recall(pid, "冲刺冷却", {"memory_hybrid": True, "memory_shadow": True})
    assert report == {**shadow, "applied": "hybrid"} and hybrid[0]["id"] == primary["id"]
    assert mem.recall(pid, "冲刺冷却", {"memory_hybrid": True}) == (hybrid, None)
    assert mem.retrieve(pid, "冲刺冷却", limit=1, budget=len(primary["text"]), references={}) == [hybrid[0]]
    assert mem.path(pid).read_bytes() == before and not mem._recall_history(pid)
    mem.toggle(pid, primary["id"], False)
    assert primary["id"] not in mem.recall(pid, "冲刺冷却", {"memory_shadow": True})[1]["hybrid"]


def test_heat_is_bounded_per_project_run_and_revision_and_excludes_global(tmp_path, monkeypatch):
    store = Storage(tmp_path)
    pid, other = [store.create_project(name, "web", "2d")["id"] for name in ("本地", "隔离")]
    mem = store.memory
    first = mem.add(pid, "跳跃动画一")
    last = mem.add(pid, "跳跃动画二")
    shared = mem.add_global("跳跃音效")
    monkeypatch.setattr(policy, "HISTORY_LIMIT", 2)
    mem.record_recall(pid, "run_0", [last])
    for rid in ("run_1", "run_2"):
        mem.record_recall(pid, rid, [first, shared])
        mem.record_recall(pid, rid, [last])
    history = Storage(tmp_path).memory._recall_history(pid)
    assert history == {rid: {first["id"]: 1} for rid in ("run_1", "run_2")}
    assert not mem._recall_history(other)
    selected, report = mem.recall(pid, "跳跃动画", {"memory_hybrid": True, "memory_shadow": True})
    assert selected[0]["id"] == first["id"] and selected[-1]["scope"] == "global"
    assert shared["id"] not in report["hybrid"] + report["classic"]
    assert policy.reference_counts(history)[(first["id"], 1)] == 2


def test_run_freezes_only_selected_revisions_and_handles_bad_statistics(services):
    service = services(lambda *_: reply("完成"))
    service.settings.update({"agent": {"memory_shadow": True}})
    store = service.storage
    pid = store.create_project("影子运行", "web", "2d")["id"]
    primary = seed(store, pid)

    async def scenario():
        team = Team(service)
        first = team.start(pid, "冲刺冷却", mode="expert", role="designer")
        service.settings.update({"agent": {"memory_hybrid": True}})
        await team.active[first["id"]]
        assert first["status"] == "completed" and len(service.model.requests) == 1
        diagnostic = first["memory_evaluation"]
        assert diagnostic["applied"] == "classic" and diagnostic["hybrid"][0] == primary["id"]
        assert diagnostic["classic"] == [item["id"] for item in first["context"]["project_memories"]]
        assert list(store.memory._recall_history(pid)[first["id"]]) == diagnostic["classic"]
        assert "hybrid-v1" not in str(service.model.requests)
        sidecar = store.project_dir(pid) / "memory_recall.json"
        sidecar.write_text("invalid", encoding="utf-8")
        second = team.start(pid, "冲刺冷却", mode="expert", role="designer")
        await team.active[second["id"]]
        assert second["status"] == "completed" and second["memory_evaluation"]["applied"] == "hybrid"
        assert second["context"]["project_memories"][0]["id"] == primary["id"]
        assert sidecar.read_text("utf-8") == "invalid" and len(service.model.requests) == 2

    asyncio.run(scenario())


def test_preview_does_not_warm_heat_or_count_as_a_shadow_run(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        service = client.app.state.services
        service.settings.update({"agent": {"memory_shadow": True}})
        pid = service.storage.create_project("预览", "web", "2d")["id"]
        seed(service.storage, pid)
        data = client.post("/api/context/preview", json=dict(project_id=pid, prompt="冲刺冷却")).json()
        assert data["memory_evaluation"]["reordered"] and not service.storage.memory._recall_history(pid)
        url = f"/api/projects/{pid}/memories"
        assert client.get(url).json()["memory_shadow"]["samples"] == 0
        service.storage.save_run(dict(project_id=pid, id="run_shadow", prompt="冲刺冷却", status="completed",
                                      created_at="2026-12-01", tasks=[], memory_evaluation=data["memory_evaluation"]))
        service.storage.save_run(dict(project_id=pid, id="run_partial", prompt="旧报告", status="completed",
                                      created_at="2026-12-02", tasks=[], memory_evaluation={"version": "hybrid-v1", "classic": ["one"]}))
        assert client.get(url).json()["memory_shadow"]["reordered"] == 1
