import asyncio
import json

import pytest

from conftest import creator_client, reply
from ruojing.conversations import conversation_prompt
from ruojing.events import now
from ruojing.library import LibraryConflict
from ruojing.memory_rules import pending_changes
from ruojing.project_memory import memory_prompt
from ruojing.runtime.team import Team
from ruojing.storage import Storage


def track(store, pid, text="跳跃高度为 2 格", key="跳跃高度"):
    item = store.memory.add(pid, text)
    return store.memory.update(pid, item["id"], rule_key=key, expected_revision=1)


def collect(store, pid, prompt="继续开发", steering=(), notes=()):
    run = dict(id="run_rule_test", project_id=pid, prompt=prompt, created_at=now(), status="completed",
               steering=list(steering), notes=list(notes), tasks=[])
    store.conversations.bind(run)
    store.save_run(run)
    store.memory.collect(run)
    return run


def proposals(store, pid):
    runs = {run["id"]: run for run in store.list_runs(pid, include_events=False)}
    return pending_changes(pid, store.memory.list(pid), runs)


def review(store, pid, rule, proposal, action, **options):
    return store.memory.update(pid, rule["id"], expected_revision=rule["revision"], rule_change=dict(
        proposal_id=proposal["id"], action=action, source_quote=proposal["source_quote"], **options))


def test_proposal_holds_only_the_changed_clause_and_replays_once(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("规则", "web", "2d")["id"]
    rule = track(store, pid)
    frozen = store.memory.retrieve(pid, "跳跃高度")
    proposed = "跳跃高度改为 3.5 格。"
    run = collect(store, pid, steering=[
        dict(id="temp", text="跳跃高度改为 42 格。", memory_scope="run"),
        dict(id="withdrawn", text="跳跃高度改为 43 格。", status="withdrawn"),
        dict(id="internal", text="跳跃高度改为 44 格。", synthetic=True),
        dict(id="actual", text="仅本轮跳跃高度改为 42 格。整个项目保留中文。" + proposed * 2 + "保留存档。")],
        notes=[dict(kind="decision", text=proposed, task_id="design"), dict(kind="decision", text="键鼠操作", task_id="ui")])
    store = Storage(tmp_path)
    before = store.memory.list(pid)
    assert store.memory.collect(run) == before
    proposal, = proposals(store, pid)
    assert proposal["source_quote"] == proposed and proposal["source"] == "steering:actual"
    assert proposal["rule_id"] == rule["id"] and proposal["rule_revision"] == 2
    assert {item["text"] for item in before} == {rule["text"], "整个项目保留中文。保留存档。", "键鼠操作"}
    selected = store.memory.retrieve(pid, "跳跃高度 3.5 格")
    assert selected[0]["id"] == rule["id"] and "rule_proposals" not in selected[0]
    assert proposed not in memory_prompt(selected) + store.memory.build_manifest(pid)
    assert store.memory.dream(pid)["changes"] == []
    adopted = review(store, pid, rule, proposal, "replace", replacement="跳跃高度改为 3.5 格")
    assert adopted["revision"] == 3 and adopted["rule_key"] == "跳跃高度"
    assert adopted["rule_origin"]["run_id"] == run["id"] and adopted["rule_origin"]["effective_at"]
    assert adopted["history"][-1]["text"] == frozen[0]["text"] == rule["text"]
    assert "rule_proposals" not in adopted["history"][-1]
    store.memory.collect(run)
    assert not proposals(store, pid)
    current = store.memory.retrieve(pid, "跳跃高度")
    assert current[0]["text"] == "跳跃高度改为 3.5 格"
    rendered = memory_prompt(current)
    assert "追踪主题：跳跃高度" in rendered and "来源：run_rule_test / steering:actual" in rendered
    assert adopted["rule_origin"]["effective_at"] in rendered and "规则变更：" not in memory_prompt(frozen)
    restored = store.memory.update(pid, rule["id"], restore_revision=2, expected_revision=3)
    assert restored["text"] == rule["text"] and "rule_origin" not in restored
    assert restored["revision"] == 4 and not proposals(store, pid)


@pytest.mark.parametrize("action", ["ignore", "withdraw"])
def test_dismiss_or_withdraw_stays_decided_and_does_not_rewrite_chat(tmp_path, action):
    store = Storage(tmp_path)
    pid = store.create_project("手感", "web", "2d")["id"]
    rule = track(store, pid)
    run = collect(store, pid, "取消跳跃高度限制，保留手柄操作。")
    proposal, = proposals(store, pid)
    assert proposal["source"] == "prompt" and proposal["source_quote"] == "取消跳跃高度限制"
    result = review(store, pid, rule, proposal, action)
    assert result["state"] == ("active" if action == "ignore" else "superseded")
    assert result["text"] == rule["text"]
    assert bool(store.memory.retrieve(pid, "跳跃高度")) == (action == "ignore")
    store.memory.collect(run)
    with pytest.raises(LibraryConflict):
        review(store, pid, result, proposal, action)
    assert not proposals(store, pid)
    assert store.find_run(run["id"])["prompt"] == run["prompt"]
    child = store.conversations.create(pid, source_id=run["conversation_id"])["active_id"]
    for cid in (run["conversation_id"], child):
        rendered = conversation_prompt(store.conversations.snapshot(pid, cid))
        assert "保留手柄操作" in rendered and proposal["source_quote"] not in rendered


def test_restore_reinstates_tracking_but_not_closed_proposals_or_echoed_notes(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("回滚", "web", "2d")["id"]
    rule = track(store, pid)
    run = collect(store, pid, "取消跳跃高度限制。跳跃高度改为 6 格。",
                  notes=[dict(kind="decision", text="跳跃高度为 6 格", task_id="design")])
    first, second = proposals(store, pid)
    result = review(store, pid, rule, first, "withdraw")
    assert "rule_key" not in result and not proposals(store, pid)
    assert store.memory.collect(run) == [result]
    another = track(store, pid, "跳跃高度为 8 格")
    with pytest.raises(LibraryConflict):
        store.memory.update(pid, rule["id"], expected_revision=3, restore_revision=2)
    assert store.memory.list(pid)[0] == result
    store.memory.update(pid, another["id"], expected_revision=2, rule_key="")
    restored = store.memory.update(pid, rule["id"], expected_revision=3, restore_revision=2)
    assert restored["rule_key"] == rule["rule_key"] and "rule_origin" not in restored
    with pytest.raises(LibraryConflict):
        review(store, pid, restored, second, "replace")
    original = store.memory.update(pid, rule["id"], expected_revision=4, restore_revision=1)
    assert "rule_key" not in original and not proposals(store, pid)


def test_chat_filters_scope_before_masking_proposal_and_preserves_independent_sources(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("作用范围", "web", "2d")["id"]
    track(store, pid)
    quote = "整个项目跳跃高度改为 7 格。"
    mixed = "仅本轮显示调试面板。" + quote + "保留手柄输入。"
    run = collect(store, pid, steering=[dict(id="mixed", text=mixed, attachments=[dict(name="调试图", ref="asset_tmp")]),
                                      dict(id="other", text="保留键盘。", attachments=[dict(name="手柄图", ref="asset_pad")])])
    proposal, = proposals(store, pid)
    assert proposal["source_quote"] == quote
    run["summary"] = "结果：" + quote
    store.save_run(run)
    rendered = conversation_prompt(store.conversations.snapshot(pid, run["conversation_id"]))
    assert "保留手柄输入" in rendered and "保留键盘" in rendered and "asset_pad" in rendered
    assert all(fragment not in rendered for fragment in ("调试面板", "asset_tmp", "7 格"))
    assert store.find_run(run["id"])["steering"][0]["text"] == mixed


def test_nonconflicting_team_note_can_reference_a_tracked_topic(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("团队记录", "web", "2d")["id"]
    track(store, pid)
    note = dict(kind="interface", text="在手柄设置中显示跳跃高度预览", task_id="ui")
    collect(store, pid, "检查跳跃高度", notes=[note])
    assert not proposals(store, pid)
    assert store.memory.list(pid)[-1]["text"] == note["text"]


@pytest.mark.parametrize("change", [dict(status="withdrawn"), dict(memory_scope="run"), dict(synthetic=True),
                                     dict(text="跳跃高度改为 9 格。")])
def test_unverifiable_source_cannot_replace_or_retire_rule(tmp_path, change):
    store = Storage(tmp_path)
    pid = store.create_project("原话", "web", "2d")["id"]
    rule = track(store, pid)
    run = collect(store, pid, steering=[dict(id="new", text="跳跃高度改为 3 格。")])
    proposal, = proposals(store, pid)
    run["steering"][0].update(change)
    store.save_run(run)
    assert proposals(store, pid)[0]["source_quote"] is None
    for action in ("replace", "withdraw"):
        with pytest.raises(LibraryConflict):
            review(store, pid, rule, proposal, action)
    assert store.memory.list(pid)[0]["revision"] == 2
    review(store, pid, rule, proposal, "ignore")
    assert not proposals(store, pid)


def test_rule_keys_and_trigger_scope_are_explicit(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("隔离", "web", "2d")["id"]
    failure = store.memory.add(pid, "跳跃高度测试失败", "failure")
    with pytest.raises(ValueError):
        store.memory.update(pid, failure["id"], rule_key="跳跃高度", expected_revision=1)
    rule = track(store, pid, "jump_height = 2", "jump_height")
    with pytest.raises(LibraryConflict):
        track(store, pid, "JUMP_HEIGHT = 3", "JUMP_HEIGHT")
    with pytest.raises(ValueError):
        store.memory.update(pid, rule["id"], expected_revision=2, rule_key="不存在的主题")
    collect(store, pid, "看看 jump_height。Set max_jump_height = 2. Is jump_height = 3? 仅本轮 jump_height = 4。")
    assert proposals(store, pid) == []
    store.memory.update(pid, rule["id"], expected_revision=2, rule_key="")
    assert all(not item.get("rule_key") for item in store.memory.list(pid))


def test_review_api_rechecks_revision_source_and_exact_excerpt(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        store = client.app.state.services.storage
        pid = store.create_project("规则审核", "web", "2d")["id"]
        other = store.create_project("另一个项目", "web", "2d")["id"]
        url = f"/api/projects/{pid}/memories"
        item = client.post(url, json={"text": "冲刺冷却 4 秒"}).json()
        patch = url + "/" + item["id"]
        assert client.patch(patch, json=dict(rule_key="冲刺冷却")).status_code == 422
        assert client.patch(patch, json=dict(rule_key="冲刺冷却", expected_revision=1)).json()["revision"] == 2
        collect(store, pid, "冲刺冷却改为 1 秒。")
        response = client.get(url).json()
        proposal, = response["pending_rule_changes"]
        assert "rule_proposals" not in response["items"][0]
        assert not client.get(f"/api/projects/{other}/memories").json()["pending_rule_changes"]
        body = dict(proposal_id=proposal["id"], action="replace", source_quote=proposal["source_quote"])
        assert client.patch(patch, json=dict(expected_revision=2, rule_change=body, enabled=False)).status_code == 422
        for change, code in [({"source_quote": "冲刺冷却 0 秒"}, 409), ({"replacement": "冲刺冷却 0 秒"}, 400)]:
            assert client.patch(patch, json=dict(expected_revision=2, rule_change={**body, **change})).status_code == code
        assert client.patch(patch, json=dict(expected_revision=2, text="冲刺冷却 5 秒")).is_success
        assert client.patch(patch, json=dict(expected_revision=2, rule_change=body)).status_code == 409
        assert client.patch(patch, json=dict(expected_revision=3, rule_change=body)).json()["text"] == "冲刺冷却改为 1 秒。"
        assert client.get(url).json()["pending_rule_changes"] == []
        preview = client.post("/api/context/preview", json=dict(project_id=pid, prompt="冲刺冷却")).json()
        assert "冲刺冷却改为 1 秒" in json.dumps(preview["project_memories"], ensure_ascii=False)


def test_relevant_correction_survives_tail_and_character_pressure(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("保护", "web", "2d")["id"]
    correction = store.memory.add(pid, "跳跃时禁止连按", "correction")
    for index in range(11):
        store.memory.add(pid, f"跳跃高度关卡配置 {index}")
    top = store.memory.retrieve(pid, "跳跃高度", limit=1)[0]
    assert top["kind"] == "decision"
    budget = len(top["text"]) + len(correction["text"])
    for limit in (2, 8):
        selected = store.memory.retrieve(pid, "跳跃高度", limit=limit, budget=budget)
        assert [entry["id"] for entry in selected] == [top["id"], correction["id"]]
    assert not store.memory.retrieve(pid, "跳跃高度", limit=0)
    assert len(store.memory.retrieve(pid, "跳跃高度", limit=2, budget=budget - 1)) == 1
    store.memory.toggle(pid, correction["id"], False)
    assert all(item["id"] != correction["id"] for item in store.memory.retrieve(pid, "跳跃高度"))


def test_dream_never_merges_distinct_user_corrections_or_tracked_decisions(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("不同数值", "web", "2d")["id"]
    texts = [f"主角跳跃高度必须固定为 {value} 格" for value in (2, 3, 3)]
    collect(store, pid, steering=[dict(id=str(index), text=text) for index, text in enumerate(texts)],
            notes=[dict(kind="decision", text="横向移动速度为 4 格", task_id="design")])
    decision = store.memory.list(pid)[0]
    store.memory.update(pid, decision["id"], rule_key="横向移动速度", expected_revision=1)
    store.memory.add(pid, "横向移动速度为 4 格")
    batch = store.memory.dream(pid)
    assert len(batch["changes"]) == 1
    active = [entry for entry in store.memory.list(pid) if entry["state"] == "active"]
    assert {entry["text"] for entry in active if entry["kind"] == "correction"} == set(texts)
    assert decision["id"] in {entry["id"] for entry in active}


def test_real_team_followup_sees_only_accepted_rule_and_retains_other_requirements(services):
    service = services(lambda *_: reply("已记录"))
    store = service.storage
    pid = store.create_project("接续任务", "web", "2d")["id"]
    rule = track(store, pid)

    async def scenario():
        team = Team(service)
        first = team.start(pid, "完善跳跃动画", mode="expert", role="web_engineer")
        team.steer(first["id"], "跳跃高度改为 7 格。保留键盘操作。", "steer_one")
        await team.active[first["id"]]
        proposal, = proposals(store, pid)
        for accepted in (False, True):
            if accepted:
                review(store, pid, rule, proposal, "replace")
            service.model.requests.clear()
            run = team.start(pid, "检查跳跃高度", mode="expert", role="web_engineer")
            await team.active[run["id"]]
            assert run["status"] == "completed", run.get("error")
            request, = service.model.requests
            text = str(request["messages"])
            assert "保留键盘操作" in text
            assert ("跳跃高度改为 7 格" in text) == accepted
            assert (rule["text"] in text) != accepted
        assert first["context"]["project_memories"][0]["text"] == rule["text"]

    asyncio.run(scenario())
