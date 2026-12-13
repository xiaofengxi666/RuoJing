"""Offline regressions for avoidable model calls and oversized file reads."""
import asyncio
import json

import pytest

from conftest import call, reply
from ruojing.runtime.agent import Agent
from ruojing.runtime.context import ContextWindow, SUMMARY_FIELDS, SUMMARY_MAX_TOKENS, PREFIX_SUMMARY_INSTRUCTION
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry


def make_agent(services, script, run_id=""):
    svc = services(script)
    project = svc.storage.create_project("token efficiency fixture", "web", "2d")
    svc.storage.write_game_file(project["id"], "main.js", "const kept = 1;\n")
    ctx = ToolContext(svc, project["id"], role="web_engineer", task_id="build", run_id=run_id)
    return svc, Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="test fixture", max_steps=12)


def test_edit_schema_requires_complete_operations_and_legacy_calls_still_work(services):
    svc, agent = make_agent(services, lambda *_: reply("unused"))
    schema = registry.specs(["edit_file"])[0]["function"]["parameters"]
    assert set(schema["required"]) == {"path", "edits"}
    assert set(schema["properties"]) == {"path", "edits"}
    assert {"old", "new"} <= set(schema["properties"]["edits"]["items"]["required"])
    ctx = agent.ctx

    async def edit():
        assert (await registry.call(ctx, "read_file", {"path": "main.js"}, ["read_file"]))[0]
        for arguments in ({"edits": [{"old": "1", "new": "2"}]}, {"old": "2", "new": "3"}):
            ok, output = await registry.call(ctx, "edit_file", {"path": "main.js", **arguments}, ["edit_file"])
            assert ok, output.text
    asyncio.run(edit())
    assert svc.storage.read_game_file(ctx.project_id, "main.js") == "const kept = 3;\n"


def test_default_read_is_paged_and_explicit_continuation_keeps_remaining_lines(services):
    svc, agent = make_agent(services, lambda *_: reply("unused"))
    svc.storage.write_game_file(agent.ctx.project_id, "long.txt", "\n".join(f"item {i}" for i in range(800)))
    async def read():
        ok, first = await registry.call(agent.ctx, "read_file", {"path": "long.txt"}, ["read_file"])
        ok2, second = await registry.call(agent.ctx, "read_file", {"path": "long.txt", "offset": 200}, ["read_file"])
        assert ok and ok2
        assert "item 199" in first.text and "item 200" not in first.text and "600 行" in first.text
        assert "item 200" in second.text and "item 399" in second.text
    asyncio.run(read())


def test_successful_reads_do_not_renew_failed_edit_attempts(services):
    count = 0
    def script(*_):
        nonlocal count
        count += 1
        return reply("", call("edit_file", path="main.js", new="different body " + str(count)),
                     call("read_file", path="main.js"))
    svc, agent = make_agent(services, script)
    result = asyncio.run(agent.run("update an existing module"))
    assert result.termination_reason == "stalled_tool_errors" and result.status == "incomplete"
    assert len(svc.model.requests) == 4
    assert svc.storage.read_game_file(agent.ctx.project_id, "main.js") == "const kept = 1;\n"
    assert any("失败 3 次" in (m.get("content") or "") for m in svc.model.requests[-1]["messages"])


def test_successful_correction_resets_only_the_failing_tool(services):
    count = 0
    def script(*_):
        nonlocal count
        count += 1
        if count == 4:
            return reply("", call("edit_file", path="main.js", edits=[{"old": "1", "new": "2"}]))
        if count == 8:
            return reply("done")
        return reply("", call("edit_file", path="main.js", new=str(count)), call("read_file", path="main.js"))
    svc, agent = make_agent(services, script)
    result = asyncio.run(agent.run("repair a module"))
    assert result.status == "completed" and len(svc.model.requests) == 8
    assert svc.storage.read_game_file(agent.ctx.project_id, "main.js") == "const kept = 2;\n"


def test_error_stop_survives_journal_resume(services):
    count = 0
    def script(*_):
        nonlocal count
        count += 1
        if count == 3:
            raise asyncio.CancelledError()
        return reply("", call("edit_file", path="main.js", new=str(count)), call("read_file", path="main.js"))
    svc, agent = make_agent(services, script, run_id="run_cost_fixture")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(agent.run("repair"))
    resumed = Agent(agent.role, svc.model, registry, agent.ctx, system="test fixture", max_steps=12)
    result = asyncio.run(resumed.run("repair"))
    assert result.termination_reason == "stalled_tool_errors"
    assert len(result.tool_errors) == 4 and count == 5


@pytest.mark.parametrize("reason", ["stalled_tool_errors", "repeated_tool_errors", "loop_capped"])
def test_stalled_task_does_not_start_another_paid_replan(services, monkeypatch, reason):
    svc, agent = make_agent(services, lambda *_: pytest.fail("unexpected model request"))
    team = Team(svc)
    emitted = []
    monkeypatch.setattr(team, "_pending_steering", lambda _: False)
    monkeypatch.setattr(team, "_emit", lambda *args, **kwargs: emitted.append(args))
    run = {"tasks": [{"id": "build", "status": "incomplete", "termination_reason": reason}]}
    asyncio.run(team._recover(run, agent.ctx.project))
    assert run["recovery"] == {"replans": 0, "fixes": 0} and emitted


@pytest.mark.parametrize("summary_model", ["", "separate-summary-model", "same-name-different-endpoint"])
def test_summary_reuses_prefix_and_tools_only_on_the_same_model_route(services, summary_model):
    normal, summaries = [], []
    def script(messages, tools):
        if (messages[-1].get("content") or "").startswith("[运行时历史交接摘要请求]"):
            summaries.append(json.loads(json.dumps({"messages": messages, "tools": tools})))
            if not summary_model:
                assert messages[-1]["content"] == PREFIX_SUMMARY_INSTRUCTION
                prefix = messages[:-2]
                assert prefix == normal[-1]["messages"][:len(prefix)]
                heading, payload = messages[-2]["content"].split("\n", 1)
                assert messages[-2]["role"] == "user" and "工具调用回执" in heading
                receipts = json.loads(payload)
                assert [r["call_id"] for r in receipts] == [m["tool_call_id"] for m in prefix if m["role"] == "tool"]
                assert receipts and all(r["tool"] == "write_file" and r["status"] == "成功" for r in receipts)
                assert tools == normal[-1]["tools"]
            else:
                assert not tools
                assert json.loads(messages[-2]["content"])["messages"]
            return reply(json.dumps({key: "saved fixture state" for key in SUMMARY_FIELDS}))
        normal.append(json.loads(json.dumps({"messages": messages, "tools": tools})))
        if len(normal) <= 6:
            return reply("", call("write_file", path=f"part-{len(normal)}.txt", content="x" * 4000))
        return reply("done")
    svc, agent = make_agent(services, script)
    config = {"role_models": {"summary": summary_model}}
    if summary_model == "same-name-different-endpoint":
        config["expert_connections"] = [dict(role=agent.role.id, model=summary_model, base_url="http://localhost:53534/v1")]
    svc.settings.update({"llm": config})
    agent.allowed_tools = ["write_file"]
    agent.context.budget = 18000
    result = asyncio.run(agent.run("write six independent fixture documents"))
    assert result.status == "completed" and summaries
    assert len(normal) == 7
    assert all(item["max_tokens"] == SUMMARY_MAX_TOKENS for item in svc.model.requests
               if (item["messages"][-1].get("content") or "").startswith("[运行时历史交接摘要请求]"))
    assert all(item["model"] == (summary_model or svc.settings.get("llm.model"))
               for item in result.model_calls if item["purpose"] == "summary")


def test_oversized_original_summary_prefix_keeps_bounded_projection(services):
    _, agent = make_agent(services, lambda *_: reply("unused"))
    messages = [{"role": "system", "content": "fixture rules"}, {"role": "user", "content": "fixture task"},
                {"role": "assistant", "content": "old implementation details " * 600}]
    requests = []
    async def projected(history, max_tokens):
        requests.append(history)
        return reply(json.dumps({key: "fixture summary" for key in SUMMARY_FIELDS}))
    async def original(*_):
        pytest.fail("prefix summary must not exceed its input budget")
    stats = asyncio.run(ContextWindow(5000).compact(messages, None, agent.ctx, [],
                        summarize=projected, summarize_prefix=original))
    assert stats["summary_input"] == "projected" and stats["summary_mode"] == "llm"
    assert len(requests) == 1
