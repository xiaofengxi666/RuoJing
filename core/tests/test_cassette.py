import asyncio
import hashlib
import json

import pytest
from conftest import FakeModel, call, reply

from ruojing.cassette import CassetteError, CassetteMismatch, CassetteModel, read_cassette_model
from ruojing.llm import ChatResult, ToolCall

TOOLS = [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]
MESSAGES = [{"role": "user", "content": "看看文件"}]


def test_visual_review_runtime_ids_rebind_but_image_hashes_remain_significant():
    from ruojing.cassette_normalize import RequestNormalizer
    def messages(mark):
        return [dict(role="tool", tool_call_id="call", content=json.dumps(dict(
            id="vr_" + mark * 32, evidence_id="pt_" + mark * 32,
            issues=[dict(id="vi_" + mark * 32, review_id="vr_" + mark * 32, detail="button blocked")],
            frames=[dict(sha256="1" * 64)])))]
    first, second = messages("a"), messages("b")
    one, two = RequestNormalizer(first), RequestNormalizer(second)
    assert one.request(first, None, {}, "test") == two.request(second, None, {}, "test")
    altered = json.loads(second[0]["content"])
    altered["frames"][0]["sha256"] = "2" * 64
    second[0]["content"] = json.dumps(altered)
    assert one.request(first, None, {}, "test") != RequestNormalizer(second).request(second, None, {}, "test")


def run_chat(model, messages=MESSAGES, *, model_name="model-a"):
    deltas, tool_calls = [], []

    def on_delta(text):
        deltas.append(text)

    def on_tool_call(tool_call, index):
        tool_calls.append((tool_call.name, index, tool_call.arguments))

    result = asyncio.run(model.chat(messages, TOOLS, model=model_name, max_tokens=100,
                                     on_delta=on_delta, on_tool_call=on_tool_call))
    return result, deltas, tool_calls


def test_record_then_replay_restores_content_tools_usage_and_callbacks(tmp_path):
    path = tmp_path / "run.jsonl"
    recorded = CassetteModel(FakeModel(lambda messages, tools: reply("完成", call("read_file", path="a.js"))),
                             path, "record", default_model="model-a")
    first, first_deltas, first_calls = run_chat(recorded)
    assert first.content == "完成"
    assert first_deltas == ["完成"]
    assert first_calls == [("read_file", 0, call("read_file", path="a.js").arguments)]
    assert read_cassette_model(path) == "model-a"

    replayed = CassetteModel(None, path, "replay")
    second, second_deltas, second_calls = run_chat(replayed)
    assert second == first
    assert second_deltas == first_deltas
    assert second_calls == first_calls
    assert replayed.calls == 1 and replayed.responses == 1
    assert replayed.usage == {"prompt_tokens": 10, "completion_tokens": 5}
    assert replayed.remaining == 0


def test_replay_rejects_a_request_that_was_not_recorded(tmp_path):
    path = tmp_path / "run.jsonl"
    recorded = CassetteModel(FakeModel(lambda messages, tools: reply("完成")), path, "record",
                             default_model="model-a")
    run_chat(recorded)
    replayed = CassetteModel(None, path, "replay")
    with pytest.raises(CassetteMismatch):
        run_chat(replayed, [{"role": "user", "content": "另一个问题"}])


def test_replay_consumes_repeated_requests_in_order(tmp_path):
    path = tmp_path / "order.jsonl"
    count = 0

    def script(messages, tools):
        nonlocal count
        count += 1
        return reply(f"第 {count} 次")

    recorded = CassetteModel(FakeModel(script), path, "record", default_model="model-a")
    run_chat(recorded)
    run_chat(recorded)

    replayed = CassetteModel(None, path, "replay")
    assert run_chat(replayed)[0].content == "第 1 次"
    assert run_chat(replayed)[0].content == "第 2 次"
    with pytest.raises(CassetteMismatch):
        run_chat(replayed)


def test_record_refuses_to_overwrite_an_existing_cassette(tmp_path):
    path = tmp_path / "run.jsonl"
    path.write_text("", encoding="utf-8")
    with pytest.raises(CassetteError, match="已存在"):
        CassetteModel(FakeModel(lambda messages, tools: reply("完成")), path, "record")


def exchange(identity, call_id, root, *, revision="content-sha256", stamp="2026-10-23T01:00:00Z"):
    return [{"role": "user", "content": "检查截图并保留源文件"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": call_id, "type": "function", "function": {"name": "inspect", "arguments": "{}"}}]},
            {"role": "tool", "tool_call_id": call_id, "content": json.dumps({
                "id": identity, "revision": revision, "created_at": stamp,
                "path": root + "/frame.png", "ok": True}, ensure_ascii=False)}]


def test_replay_rebinds_evidence_and_paths_in_tool_arguments_and_callbacks(tmp_path):
    old, new = "pt_" + "a" * 32, "pt_" + "b" * 32
    path = tmp_path / "bindings.jsonl"
    record = CassetteModel(FakeModel(lambda messages, tools: reply("检查 " + old,
        call("review", evidence_id=old, path="C:\\record\\frame.png"))), path, "record",
        default_model="model-a", bindings={"root": "C:\\record"})
    run_chat(record, exchange(old, "old-call", "C:/record"))
    replay = CassetteModel(None, path, bindings={"root": "D:\\replay"})
    result, deltas, calls = run_chat(replay, exchange(new, "new-call", "D:/replay", stamp="2027-01-01T12:00:00Z"))
    assert result.content == "检查 " + new and deltas == [result.content]
    assert json.loads(result.tool_calls[0].arguments) == {"evidence_id": new, "path": "D:\\replay\\frame.png"}
    assert calls[0][2] == result.tool_calls[0].arguments
    assert replay.remaining == 0
    saved = path.read_text("utf-8")
    assert old not in saved and "C:\\\\record" not in saved


def test_timestamp_aliases_do_not_normalize_dates_in_source_or_user_instructions(tmp_path):
    path = tmp_path / "dates.jsonl"
    source = {"role": "user", "content": 'Keep const date = "2026-10-23T01:00:00Z" unchanged.'}
    old = exchange("pt_" + "a" * 32, "c", "/root") + [source]
    new = exchange("pt_" + "b" * 32, "d", "/root", stamp="2027-01-01T12:00:00Z") + [source]
    record = CassetteModel(FakeModel(lambda messages, tools: reply("ok")), path, "record")
    asyncio.run(record.chat(old))
    replay = CassetteModel(None, path)
    assert asyncio.run(replay.chat(new)).content == "ok"


def test_response_json_formatting_is_lossless_for_followup_requests(tmp_path):
    original = ChatResult(content='{\n "answer" : "\\u4e2d", "count": 1\n}',
        tool_calls=[ToolCall("provider-call", "write_file", '{"content":"hello",  "path":"a.txt"}')])
    path = tmp_path / "formatting.jsonl"
    record = CassetteModel(FakeModel(lambda messages, tools: original), path, "record")
    asyncio.run(record.chat(MESSAGES))
    replay = CassetteModel(None, path)
    assert asyncio.run(replay.chat(MESSAGES)) == original


@pytest.mark.parametrize("change", ["revision", "source", "tools", "model", "limit"])
def test_normalization_preserves_behavioral_changes(tmp_path, change):
    path = tmp_path / "strict.jsonl"
    messages = exchange("pt_" + "a" * 32, "one", "/root")
    messages.append({"role": "user", "content": 'const date = "2026-10-23T01:00:00Z"; // source'})
    record = CassetteModel(FakeModel(lambda messages, tools: reply("完成")), path, "record", default_model="model-a")
    asyncio.run(record.chat(messages, TOOLS, max_tokens=256))
    replay = CassetteModel(None, path)
    tools, model, limit = TOOLS, "model-a", 256
    if change == "revision":
        data = json.loads(messages[2]["content"])
        data["revision"] = "changed-source-hash"
        messages[2]["content"] = json.dumps(data)
    elif change == "source":
        messages[-1]["content"] += " modified"
    elif change == "tools":
        tools = []
    elif change == "model":
        model = "model-b"
    else:
        limit = 512
    with pytest.raises(CassetteMismatch):
        asyncio.run(replay.chat(messages, tools, model=model, max_tokens=limit))
    assert replay.remaining == 1


def test_independent_requests_replay_in_different_order_without_alias_cross_talk(tmp_path):
    async def scenario():
        path = tmp_path / "parallel.jsonl"
        record = CassetteModel(FakeModel(lambda messages, tools: reply(messages[0]["content"])), path, "record")
        a, b = [{"role": "user", "content": "任务 A"}], [{"role": "user", "content": "任务 B"}]
        await asyncio.gather(record.chat(a), record.chat(b))
        replay = CassetteModel(None, path)
        second, first = await asyncio.gather(replay.chat(b), replay.chat(a))
        assert [first.content, second.content] == ["任务 A", "任务 B"]
        assert replay.remaining == 0
    asyncio.run(scenario())


def test_identical_concurrent_requests_keep_admission_order_when_completion_reverses(tmp_path):
    class ReversedModel:
        def __init__(self):
            self.first = asyncio.Event()
            self.second = asyncio.Event()

        async def chat(self, *args, **kwargs):
            if not self.first.is_set():
                self.first.set()
                await self.second.wait()
                return reply("first")
            self.second.set()
            return reply("second")

    async def scenario():
        path = tmp_path / "reversed.jsonl"
        record = CassetteModel(ReversedModel(), path, "record")
        results = await asyncio.gather(record.chat(MESSAGES), record.chat(MESSAGES))
        assert [r.content for r in results] == ["first", "second"]
        replay = CassetteModel(None, path)
        assert (await replay.chat(MESSAGES)).content == "first"
        assert (await replay.chat(MESSAGES)).content == "second"
    asyncio.run(scenario())


def test_legacy_v1_cassette_uses_original_hash(tmp_path):
    path = tmp_path / "legacy.jsonl"
    payload = {"messages": MESSAGES, "tools": TOOLS, "options": {"model": "model-a", "max_tokens": 256}, "model": "model-a"}
    key = hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    path.write_text(json.dumps({"kind": "meta", "version": 1, "model": "model-a"}) + "\n" + json.dumps({
        "kind": "response", "key": key, "response": {"content": "old", "tool_calls": [], "usage": {}}}) + "\n", "utf-8")
    replay = CassetteModel(None, path)
    assert asyncio.run(replay.chat(MESSAGES, TOOLS, model="model-a", max_tokens=256)).content == "old"


@pytest.mark.parametrize("rows", [
    [None], [42], [{"kind": "meta", "version": 99}],
    [{"kind": "response", "key": "k", "response": {}}],
    [{"kind": "meta", "version": 2}, {"kind": "meta", "version": 2}],
    [{"kind": "meta", "version": 2}, {"kind": "response", "key": "k", "response": {"tool_calls": [1]}}],
    [{"kind": "meta", "version": 2}, {"kind": "response", "key": "k", "response": {"content": 7}}],
    [{"kind": "meta", "version": 2}, {"kind": "response", "key": "k", "response": {"usage": []}}],
])
def test_invalid_cassettes_fail_at_load(tmp_path, rows):
    path = tmp_path / "invalid.jsonl"
    path.write_text("\n".join(json.dumps(row) for row in rows), "utf-8")
    with pytest.raises(CassetteError):
        CassetteModel(None, path)


def test_real_agent_roundtrip_replays_in_a_fresh_workspace(services, tmp_path):
    from pydantic import BaseModel
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import ToolContext, ToolRegistry

    class NoArgs(BaseModel):
        pass

    class SaveArgs(BaseModel):
        evidence_id: str

    def script(messages, tools):
        outputs = [m["content"] for m in messages if m["role"] == "tool"]
        if not outputs:
            return reply("", call("inspect"))
        if len(outputs) == 1:
            return reply("", call("save", evidence_id=json.loads(outputs[0])["id"]))
        return reply("证据已保存")

    svc = services(script)
    registry = ToolRegistry()

    @registry.register("inspect", "inspect", NoArgs, parallel_safe=True)
    async def inspect(ctx, args):
        return {"id": ctx.state["evidence"], "project_id": ctx.project_id,
                "directory": str(svc.storage.game_dir(ctx.project_id)), "revision": "same-source"}

    @registry.register("save", "save", SaveArgs)
    async def save(ctx, args):
        assert args.evidence_id == ctx.state["evidence"]
        svc.storage.write_game_file(ctx.project_id, "evidence.txt", args.evidence_id)
        return "saved"

    path = tmp_path / "agent.jsonl"
    role = Role("tester", "测试", "测试", "", ["inspect", "save"])
    for index, mode in enumerate(("record", "replay")):
        project = svc.storage.create_project("same", "web", "2d")
        pid = project["id"]
        model = CassetteModel(svc.model if mode == "record" else None, path, mode, default_model="qwen-plus",
                              bindings={"root": svc.storage.game_dir(pid), "project": pid})
        ctx = ToolContext(svc, pid, run_id=f"run_test{index}", task_id="t1", role=role.id)
        ctx.state["evidence"] = "pt_" + ("a" if index == 0 else "b") * 32
        result = asyncio.run(Agent(role, model, registry, ctx, system="sys").run("保存证据"))
        assert result.status == "completed" and result.text == "证据已保存"
        assert (svc.storage.game_dir(pid) / "evidence.txt").read_text() == ctx.state["evidence"]
        if mode == "replay":
            assert model.remaining == 0
    assert len(svc.model.requests) == 3
