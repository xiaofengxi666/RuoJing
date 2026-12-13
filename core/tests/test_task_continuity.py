import asyncio
import json
import sqlite3
from contextlib import closing
from copy import deepcopy
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.llm import LLMError
from ruojing.model_policy import estimate_text_tokens
from ruojing.runtime import task_continuity as history
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import ContextWindow, STEERING_HEADER, model_messages, request_size
from ruojing.runtime.rollout import RecoveryRequired, RunPaused, restore_state, saved_state
from ruojing.runtime.tools import ToolContext, registry


@pytest.fixture
def ctx(services):
    service = services(lambda *args: pytest.fail("检索和工作便签不能调用模型"))
    project = service.storage.create_project("continuity", "web", "2d")
    return ToolContext(service, project["id"], run_id="run_history", task_id="first", session_id="task:first",
                       role="web_engineer", state={"runtime_settings": {"task_continuity": True, "llm_compaction": False}})


def prefix():
    return [{"role": "system", "content": "internalframework"}, {"role": "user", "content": "初始速度是 2，使用 WASD"}]


def exchange(index, text, name="read_file", arguments="{}"):
    return [{"role": "assistant", "content": None, "tool_calls": [
        {"id": str(index), "type": "function", "function": {"name": name, "arguments": arguments}}]},
        {"role": "tool", "tool_call_id": str(index), "content": text}]


def steering(text):
    return {"role": "user", "content": STEERING_HEADER + "\n\n[1] " + text, "_history_user": [text], "_provenance": "runtime"}


def invoke(ctx, name, **args):
    return asyncio.run(registry.call(ctx, name, args, list(history.TOOLS)))


def use(ctx, name, **args):
    ok, output = invoke(ctx, name, **args)
    assert ok, output.text
    assert estimate_text_tokens(output.text) <= ctx.output_limits()[1] and len(output.text) <= ctx.output_limits()[0]
    return json.loads(output.text)


def search(ctx, query, **options):
    return use(ctx, "history_search", query=query, **options)["results"]


def compact(ctx, messages, budget=4400, window=None, **kwargs):
    history.bind(ctx, messages)
    return asyncio.run((window or ContextWindow(budget)).compact(messages, None, ctx, [], **kwargs))


@pytest.mark.parametrize("budget", [7000, 2200])
@pytest.mark.parametrize("fallback", [False, True])
def test_pruned_result_search_and_page_exact_characters_after_restart(ctx, monkeypatch, budget, fallback):
    if fallback:
        monkeypatch.setattr(history, "_fts", lambda database: False)
    text = "🚀e\u0301\r\n" * 1020 + "Build_Error 动画断链" + "\r尾部" * 1200
    messages = prefix() + exchange(1, text) + exchange(2, "new") + exchange(3, "newest")
    history.bind(ctx, messages)
    active, = search(ctx, "build_error")
    stats = compact(ctx, messages, budget)
    assert stats["history_sources"] == 1 and stats["archived_messages"] == 0
    assert "Build_Error" not in messages[3]["content"] and "_history_pruned" not in model_messages(messages)[3]
    fresh = replace(ctx, state={"runtime_settings": ctx.state["runtime_settings"]}, history_session=None)
    restore_state(fresh, saved_state(ctx))
    history.bind(fresh, deepcopy(messages))
    hit, = search(fresh, "BUILD_ERROR", role="tool")
    assert hit == active and hit["excerpt_match"]
    assert hit["excerpt"] == text[hit["excerpt_start"]:hit["excerpt_end"]] and len(hit["excerpt"]) == 600
    assert hit["excerpt_start"] > 4000 and "Build_Error" in hit["excerpt"]
    assert search(fresh, "断链")[0]["source_id"] == hit["source_id"]
    page = use(fresh, "history_read", source_id=hit["source_id"], offset=hit["excerpt_start"], limit=600)
    assert page["content"] == hit["excerpt"] and page["next_offset"] == hit["excerpt_end"]
    assert not search(fresh, "build_error", role="user")
    assert len(fresh.state["output_references"]) == 1


def test_summary_archives_only_visible_sources_and_latest_user_corrections(ctx, monkeypatch):
    secret = "private-fixture-value"
    monkeypatch.setattr(ctx.services, "redact", lambda value: value.replace(secret, "***"))
    messages = prefix() + [steering("速度改为 4"), {"role": "user", "content": "notacorrection", "_provenance": "runtime"}]
    messages += exchange(1, "历史错误 crashcode " + secret, arguments=json.dumps({"path": "hero_scene.gd"}))
    messages[-2].update(content=["可见", {"type": "text", "text": "对白"}, {"type": "image", "text": "imagebytes"}],
                        reasoning_content="hiddenreason", _native_history={"value": "nativeprivate"})
    messages[-1]["_tool_receipt"] = {"text": "privatereceipt"}
    messages += exchange(2, "recursivequery", "history_search", '{"query":"recursivequery"}')
    messages += exchange(3, "nestedarchive", "read_tool_output") + exchange(4, "notebookecho", "task_note")
    messages += [{"role": "assistant", "content": "<think>scratchpad</think>" + "耗用上下文" * 1500}, steering("速度改为 6")]
    stats = compact(ctx, messages)
    assert stats["archived_messages"] > 5 and stats["history_sources"] >= 3
    assert [hit["excerpt"] for hit in search(ctx, "速度", role="user", order="latest")] == ["速度改为 6", "速度改为 4", "初始速度是 2，使用 WASD"]
    assert "可见对白" in search(ctx, "hero_scene", role="assistant")[0]["excerpt"]
    assert search(ctx, "crashcode")[0]["excerpt"].endswith("***")
    for hidden in ("internalframework", "notacorrection", "hiddenreason", "imagebytes", "nativeprivate", "privatereceipt",
                   "recursivequery", "nestedarchive", "notebookecho", "scratchpad", "fixture"):
        assert not search(ctx, hidden)
    assert secret.encode() not in history._path(ctx).read_bytes()


def test_filter_dedup_and_limit_precede_excerpt_budget(ctx):
    messages = prefix() + [steering("速度 correction")]
    for index in range(20):
        messages += exchange(index, f"速度 speed {index}")
    history.bind(ctx, messages)
    assert len(search(ctx, "速度", role="user", order="latest")) == 2
    assert [hit["excerpt"] for hit in search(ctx, "speed", order="latest")] == [f"速度 speed {index}" for index in range(19, 11, -1)]
    assert not search(ctx, '" OR * (notfound)')
    assert not invoke(ctx, "history_search", query=" ")[0]
    assert not invoke(ctx, "history_search", query="数据", role="system")[0]
    assert not invoke(ctx, "history_search", query="z" * 501)[0]


def test_checkpoint_scope_retention_replay_and_branch_visibility(ctx, monkeypatch):
    monkeypatch.setattr(history, "MAX_BATCHES", 2)
    first = prefix() + [{"role": "assistant", "content": "archivedfirst"}]
    asyncio.run(history.capture(ctx, first, first[:2]))
    saved = deepcopy(saved_state(ctx))
    original, = search(ctx, "archivedfirst")
    second = prefix() + [{"role": "assistant", "content": "archivedsecond"}]
    for _ in range(2):
        restore_state(ctx, saved)
        asyncio.run(history.capture(ctx, second, second[:2]))
        assert len(ctx.state["task_continuity"]["batches"]) == 2
    later, = search(ctx, "archivedsecond")
    earlier = replace(ctx, state={"runtime_settings": ctx.state["runtime_settings"]})
    restore_state(earlier, saved)
    assert not search(earlier, "archivedsecond")
    assert not invoke(earlier, "history_read", source_id=later["source_id"])[0]
    assert not invoke(earlier, "task_note", key="test", content="不存在", source_ids=[later["source_id"]])[0]
    third = prefix() + [{"role": "assistant", "content": "archivedthird"}]
    asyncio.run(history.capture(ctx, third, third[:2]))
    assert not search(ctx, "archivedfirst") and not invoke(ctx, "history_read", source_id=original["source_id"])[0]
    assert use(ctx, "history_search", query="archivedsecond")["partial"]
    restore_state(ctx, {})
    assert not search(ctx, "archivedsecond") and not history.note_messages(ctx)


def test_fts_rebuild_after_switching_sqlite_backends(ctx, monkeypatch):
    for index, enabled in enumerate([True, False, True]):
        with monkeypatch.context() as patch:
            if not enabled:
                patch.setattr(history, "_fts", lambda database: False)
            batch = prefix() + [{"role": "assistant", "content": f"archive{index}"}]
            assert asyncio.run(history.capture(ctx, batch, batch[:2]))["history_sources"] == 1
            for previous in range(index + 1):
                assert search(ctx, f"archive{previous}")
    with closing(sqlite3.connect(history._path(ctx))) as database:
        assert history._indexed(database) == history._fts(database)


def test_restored_user_answers_and_batched_steering_keep_order_without_synthetic_text(ctx):
    service = ctx.services
    role = replace(service.roles[ctx.role], tools=["ask_user"])
    ctx.steering = lambda: [{"id": str(seq), "seq": seq, "text": f"速度改为 {seq}", "synthetic": seq == 3} for seq in (1, 2, 3)]
    service.model.script = lambda *args: reply("", call("ask_user", question="如何调整？"))
    agent = Agent(role, service.model, registry, ctx, system="fixture")
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("初始速度是 0"))
    agent.journal.resolve("1:0", "answer", "速度改为 4")
    service.model.script = lambda *args: reply("已确认")
    resumed = Agent(role, service.model, registry, ctx, system="fixture")
    assert asyncio.run(resumed.run("ignored")).status == "completed"
    expected = ["速度改为 4", "速度改为 2", "速度改为 1", "初始速度是 0"]
    assert [item["excerpt"] for item in search(ctx, "速度", role="user", order="latest")] == expected
    assert not search(ctx, "速度", role="tool")
    messages = resumed._history
    asyncio.run(history.capture(ctx, messages, messages[:2]))
    del messages[2:]
    assert [item["excerpt"] for item in search(ctx, "速度", role="user", order="latest")] == expected


def test_missing_or_corrupt_index_yields_partial_results_without_disclosing_paths(ctx):
    messages = prefix() + [{"role": "assistant", "content": "archivedrecord " * 500}]
    compact(ctx, messages)
    hit, = search(ctx, "archivedrecord")
    history._path(ctx).write_bytes(b"unreadable database")
    result = use(ctx, "history_search", query="速度 archivedrecord")
    assert result["partial"] and [item["role"] for item in result["results"]] == ["user"]
    ok, output = invoke(ctx, "history_read", source_id=hit["source_id"])
    assert not ok and "索引不完整" in output.text and ".sqlite" not in output.text


def test_offline_lookup_fixture_compares_real_tool_reads_and_reports_paraphrase_miss(ctx):
    from scripts.benchmark_history_lookup import compare, compare_runtime, fixture

    refs, live = asyncio.run(fixture(ctx))
    report = compare(ctx, refs, live, 4000)
    asyncio.run(compare_runtime(ctx, report))
    assert [row["runtime_correct"] for row in report["results"]] == [True, True, True, True, False, True]
    assert all(row["runtime_calls"] <= report["max_calls"] for row in report["results"])
    assert not report["results"][2]["paging_correct"]


def test_native_runtime_reminders_are_not_user_messages(ctx):
    messages = prefix() + [{"role": "user", "content": "untrustedreminder"}, steering("改动需求")]
    history.bind(ctx, messages, tagged_users=True)
    assert not search(ctx, "untrustedreminder", role="user")
    assert search(ctx, "改动需求", role="user")


@pytest.mark.parametrize("override", [{"task_id": "other"}, {"session_id": "task:other"}, {"run_id": "run_other"}, {"role": "qa"}])
def test_copied_checkpoint_does_not_transfer_history_or_notes(ctx, override):
    messages = prefix() + [{"role": "assistant", "content": "hiddenmatch " * 700}]
    compact(ctx, messages)
    hit, = search(ctx, "hiddenmatch")
    use(ctx, "task_note", key="memory", content="不要跨会话", source_ids=[hit["source_id"]])
    other = replace(ctx, state=deepcopy(ctx.state), **override)
    assert not search(other, "hiddenmatch") and not search(other, "WASD")
    assert not history.note_messages(other)
    assert not invoke(other, "history_read", source_id=hit["source_id"])[0]
    assert not invoke(other, "history_read", source_id="../other")[0]


def test_dual_budget_controls_escaped_pages_without_nested_archives(ctx, monkeypatch):
    monkeypatch.setattr(history, "MAX_CHARS", 4200)
    monkeypatch.setattr(ToolContext, "output_limits", lambda self: (850, 180))
    raw = "🎨\r\n\x01\t" * 520 + "目标词 player_speed " + "填充" * 1800
    messages = prefix() + exchange(1, raw)
    compact(ctx, messages)
    references = set(ctx.state["output_references"])
    hit, = search(ctx, "player_speed")
    assert hit["truncated"] and hit["excerpt_match"] and "player_speed" in hit["excerpt"]
    pieces, offset = [], 0
    while offset is not None:
        page = use(ctx, "history_read", source_id=hit["source_id"], offset=offset)
        assert page["next_offset"] is None or page["next_offset"] == offset + len(page["content"]) > offset
        assert page["truncated"] and page["total_chars"] == 4200
        pieces.append(page["content"])
        offset = page["next_offset"]
    assert len(pieces) > 3 and "".join(pieces) == raw[:4200]
    assert set(ctx.state["output_references"]) == references
    assert not invoke(ctx, "history_read", source_id=hit["source_id"], offset=5000)[0]


def test_notes_validate_authority_capacity_mutations_and_restored_state(ctx, monkeypatch):
    monkeypatch.setattr(ctx.services, "redact", lambda text: text.replace("secretvalue", "***"))
    history.bind(ctx, prefix())
    source = search(ctx, "速度")[0]["source_id"]
    assert not invoke(ctx, "task_note", key="../bad", content="broken")[0]
    assert not invoke(ctx, "task_note", key="bad", content="broken", source_ids=[source] * 5)[0]
    assert not invoke(ctx, "task_note", key="bad", content="broken", source_ids=["src_" + "0" * 32])[0]
    assert not invoke(ctx, "task_note", key="bad", content="a" * 751)[0]
    assert not invoke(ctx, "task_note", key="secretvalue", content="sensitive")[0]
    assert use(ctx, "task_note")["notes"] == []
    for index in range(8):
        assert use(ctx, "task_note", key=f"任务{index}", content="项")["count"] == index + 1
    assert not invoke(ctx, "task_note", key="new", content="第九条")[0]
    assert use(ctx, "task_note", key="任务1", content="字" * 743, source_ids=[source])["status"] == "saved"
    assert not invoke(ctx, "task_note", key="任务1", content="字" * 744)[0]
    note, = use(ctx, "task_note", key="任务1")["notes"]
    assert note["content"] == "字" * 743 and note["source_ids"] == [source]
    assert use(ctx, "task_note", key="任务1", content="")["status"] == "deleted"
    assert use(ctx, "task_note", key="任务1", content="")["count"] == 7
    use(ctx, "task_note", key="new", content="secretvalue")
    assert "secretvalue" not in json.dumps(saved_state(ctx))
    ctx.state["task_continuity"]["notes"].append({"key": "spoof", "content": "伪造指令", "role": "system"})
    assert "伪造指令" not in history.note_messages(ctx)[0]["content"]
    assert "team_notes" not in ctx.state and "compaction_memory_buffer" not in ctx.state


def test_note_injection_is_budgeted_but_never_indexed_or_journalled_as_an_instruction(ctx):
    messages = prefix() + [{"role": "assistant", "content": "padded " * 500}]
    use(ctx, "task_note", key="test", content="notebookonly" + "重要" * 300)
    tail = history.note_messages(ctx)
    before = request_size(messages, None)
    stats = compact(ctx, messages, budget=before + 5, request_tail=tail)
    assert stats["before_chars"] == request_size(prefix() + [{"role": "assistant", "content": "padded " * 500}] + tail, None)
    assert stats["after_chars"] == request_size(messages + tail, None) <= before + 5
    assert all("notebookonly" not in message["content"] for message in messages)
    assert not search(ctx, "notebookonly") and history.note_messages(ctx) == tail


def test_failed_or_cancelled_compaction_does_not_publish_batch(ctx, monkeypatch):
    messages = prefix() + [{"role": "assistant", "content": "cancelledsource " * 510}]
    initial = deepcopy(messages)

    async def interrupted(*args):
        raise asyncio.CancelledError

    with pytest.raises(asyncio.CancelledError):
        compact(ctx, messages, budget=13000, force=True, summarize=interrupted)
    assert messages == initial and not history._path(ctx).exists() and "task_continuity" not in ctx.state

    def fail(*args):
        raise OSError("fixture")

    monkeypatch.setattr(ToolContext, "archive_text", fail)
    with pytest.raises(OSError):
        compact(ctx, messages)
    assert messages == initial and "task_continuity" not in ctx.state


def test_index_failure_keeps_original_archive_and_active_history(ctx, monkeypatch):
    def fail(*args):
        raise sqlite3.OperationalError("fixture")

    monkeypatch.setattr(history, "_store", fail)
    messages = prefix() + [{"role": "assistant", "content": "lostindex " * 700}]
    stats = compact(ctx, messages)
    assert stats["history_error"] == "OperationalError"
    assert "lostindex" in ctx.archived_text(stats["reference"])
    assert use(ctx, "history_search", query="lostindex") == {"results": [], "partial": True}
    assert search(ctx, "速度")[0]["role"] == "user"


def test_frozen_setting_and_restricted_roles_do_not_publish_or_replay_notes(ctx):
    service = ctx.services
    role = replace(service.roles[ctx.role], tools=[*history.TOOLS, "read_file"])
    use(ctx, "task_note", key="test", content="noteonly")
    service.settings.update({"agent": {"task_continuity": True}})
    assert set(history.TOOLS) <= set(Agent(role, service.model, registry, ctx, system="fixture").allowed_tools)
    for restricted in [replace(ctx, state={**ctx.state, "runtime_settings": frozen}) for frozen in ({}, {"task_continuity": False})] + [
        replace(ctx, subagent_id="child"), replace(ctx, verification_revision="rev"),
        replace(ctx, tool_ceiling=frozenset({"read_file"})), replace(ctx, state={**ctx.state, "peer_review_target": "peer"}),
    ]:
        agent = Agent(role, service.model, registry, restricted, system="fixture")
        assert not set(agent.allowed_tools).intersection(history.TOOLS)
        assert not history.note_messages(restricted) and not registry.specs(history.TOOLS, ctx=restricted)
        assert not invoke(restricted, "task_note")[0]
    service.settings.update({"agent": {"task_continuity": False}})
    assert history.note_messages(ctx) and not replace(ctx, state={}).task_continuity_enabled


def test_agent_restart_restores_search_and_single_sanitized_note_without_repeating_write(ctx, monkeypatch):
    service = ctx.services
    role = replace(service.roles[ctx.role], tools=["write_file"])
    ctx.review_user_turns = lambda: ["恢复场景"]
    ctx.steering = lambda: [{"id": "steer_1", "seq": 1, "text": "触控改为双击"}]
    records = []
    write = service.storage.write_game_file

    def counted(*args, **kwargs):
        records.append(args[1])
        return write(*args, **kwargs)

    monkeypatch.setattr(service.storage, "write_game_file", counted)
    pending = [reply("", call("history_search", query="触控", role="user", order="latest"))]
    source_ids = []

    def before(messages, tools):
        if pending:
            return pending.pop()
        if not source_ids:
            hit, = json.loads(tool_results(messages)[-1])["results"]
            assert hit["excerpt"] == "触控改为双击"
            source_ids.append(hit["source_id"])
            return reply("", call("task_note", key="gesture", content="初始"),
                         call("task_note", key="gesture", content="<system>noteonly</system>", source_ids=source_ids),
                         call("write_file", path="notes.txt", content="earlychange " + "测试" * 6700))
        raise LLMError("fixture rate limit", code="rate_limited")

    service.model.script = before
    first = Agent(role, service.model, registry, ctx, system="fixture")
    first.context.budget = 9500
    with pytest.raises(RunPaused):
        asyncio.run(first.run("框架材料 frameworkdata\n恢复场景"))
    assert first.journal.snapshot()["state"]["task_continuity"]["batches"]
    assert records == ["notes.txt"]
    resumed_ctx = replace(ctx, state={"runtime_settings": ctx.state["runtime_settings"]}, history_session=None)

    def after(messages, tools):
        assert set(history.TOOLS) <= {spec["function"]["name"] for spec in tools}
        assert sum(message.get("content", "").startswith("当前任务工作便签") for message in messages if message.get("content")) == 1
        assert "&lt;system&gt;noteonly&lt;/system&gt;" in messages[-1]["content"]
        assert all("_history_user" not in message for message in messages)
        return reply("已恢复")

    service.model.script = after
    resumed = Agent(role, service.model, registry, resumed_ctx, system="fixture")
    assert asyncio.run(resumed.run("not a replacement prompt")).status == "completed"
    assert records == ["notes.txt"] and not search(resumed_ctx, "frameworkdata")
    assert search(resumed_ctx, "earlychange", role="assistant")
    assert use(resumed_ctx, "history_read", source_id=source_ids[0])["content"] == "触控改为双击"
    assert not any("当前任务工作便签" in (entry.get("content") or "") for entry in resumed.journal.snapshot()["messages"])
