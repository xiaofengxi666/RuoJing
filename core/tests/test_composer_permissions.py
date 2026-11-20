"""Composer mode integration with normal file edits and isolated tool doubles."""
import asyncio
import hashlib
import json

import pytest
from pydantic import BaseModel, ValidationError

from conftest import call, reply, tool_results
from ruojing.library import LibraryConflict
from ruojing.runtime.agent import Agent
from ruojing.runtime.permissions import evaluate, read_audit
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolRegistry, registry
from ruojing.submissions import RunInput


def test_ask_mode_pauses_each_edit_and_recovers_the_approved_call(services):
    def script(messages, tools):
        count = len(tool_results(messages))
        return reply("", call("write_file", path=f"note-{count}.txt", content="reviewed")) if count < 2 else reply("完成")
    svc = services(script)
    pid = svc.storage.create_project("逐次确认", "web", "2d")["id"]
    role = Role("tester", "测试", "测试", "", ["write_file"])
    def agent():
        ctx = ToolContext(svc, pid, run_id="run_composer", task_id="task", role=role.id, permission_mode="ask")
        return Agent(role, svc.model, registry, ctx, system="写入说明")
    first = agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(first.run("开始"))
    assert not (svc.storage.game_dir(pid) / "note-0.txt").exists()
    pending = first.journal.pending(registry)[0]
    assert pending["reason"] == "approval"
    first.journal.resolve(pending["key"], "retry")
    second = agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(second.run("开始"))
    assert (svc.storage.game_dir(pid) / "note-0.txt").read_text() == "reviewed"
    assert not (svc.storage.game_dir(pid) / "note-1.txt").exists()
    pending = second.journal.pending(registry)[0]
    second.journal.resolve(pending["key"], "skip")
    assert asyncio.run(agent().run("开始")).status == "completed"
    assert not (svc.storage.game_dir(pid) / "note-1.txt").exists()


@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_local_reads_and_native_engine_approval_keep_their_meaning(services, mode):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("权限范围", "godot", "2d")["id"]
    ctx = ToolContext(svc, pid, permission_mode=mode)
    assert evaluate(ctx, "read_file", {"path": "main.gd"}).action == "allow"
    assert evaluate(ctx, "engine_run", {}).action == ("allow" if mode == "full" else "ask")
    edit = evaluate(ctx, "write_file", {"path": "notes.txt", "content": "hello"})
    assert edit.action == ("ask" if mode == "ask" else "allow")


def test_ask_mode_waits_for_committed_call_before_starting_parallel_capable_tool(services):
    svc = services(lambda messages, _: reply("done") if tool_results(messages) else reply("", call("fixture_effect")))
    pid = svc.storage.create_project("流式审批", "web", "2d")["id"]
    tools = ToolRegistry()
    executed = []
    class NoArgs(BaseModel):
        pass
    @tools.register("fixture_effect", "Isolated test operation", NoArgs, parallel_safe=True)
    async def effect(ctx, args):
        executed.append(ctx.active_call_key)
        return "finished"
    role = Role("tester", "测试", "测试", "", ["fixture_effect"])
    def agent():
        ctx = ToolContext(svc, pid, run_id="run_stream_approval", task_id="task", role="tester", permission_mode="ask")
        return Agent(role, svc.model, tools, ctx, system="执行测试操作")
    first = agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(first.run("开始"))
    pending = first.journal.pending(tools)[0]
    assert pending["reason"] == "approval"
    assert not executed
    first.journal.resolve(pending["key"], "retry")
    assert asyncio.run(agent().run("开始")).status == "completed"
    assert executed == [pending["key"].split("@approval:", 1)[0]]


def test_mode_survives_submission_and_old_default_requests_remain_idempotent(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("权限提交", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        try:
            body = RunInput(prompt="写入说明", mode="expert", role="web_engineer", permission_mode="ask")
            run = team.gateway.submit(pid, body, request_id="ask-test")
            assert run["permission_mode"] == "ask"
            assert svc.storage.find_run(run["id"])["permission_mode"] == "ask"
            assert team._ctx(run, "task", "web_engineer").permission_mode == "ask"
            assert team.gateway.submit(pid, body, request_id="ask-test") is run
            with pytest.raises(LibraryConflict):
                team.gateway.submit(pid, body.model_copy(update={"permission_mode": "auto"}), request_id="ask-test")
            # Keep the historical wire payload fixed as optional request fields are added.
            previous = dict(prompt="默认权限", mode="expert", role="web_engineer", team_id=None, skill_ids=None,
                            quality=None, review_plan=False, goal_mode=False, knowledge_enabled=True,
                            attachments=[], workflow="auto", workflow_steps=[], production_route=None)
            old = RunInput(**previous)
            expected = hashlib.sha256(json.dumps(previous, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            default = team.gateway.submit(pid, old, request_id="auto-test")
            assert default["permission_mode"] == "auto"
            assert default["submission"]["fingerprint"] == expected
            full = RunInput(prompt="访问可信主机目录", mode="expert", role="web_engineer",
                            permission_mode="full", full_access_confirmed=True)
            full_run = team.gateway.submit(pid, full, request_id="full-test")
            assert full_run["permission_mode"] == "full"
            saved_full = svc.storage.find_run(full_run["id"])
            assert saved_full["permission_mode"] == "full"
            assert saved_full["full_access_confirmation"]["channel"] == "web"
            assert team._ctx(full_run, "task", "web_engineer").permission_mode == "full"
            assert team.gateway.submit(pid, full, request_id="full-test") is full_run
            grant = next(record for record in read_audit(svc.storage, saved_full)["records"]
                         if record["rule"] == "full_access_confirmed")
            assert grant["actor"] == "user" and grant["decision"] == "allow"
            assert grant["tool"] == "permission_mode" and "web" in grant["reason"]
            assert "访问可信主机目录" not in json.dumps(grant)
            assert all(record["rule"] != "full_access_confirmed"
                       for record in read_audit(svc.storage, default)["records"])
            with pytest.raises(ValueError, match="明确确认"):
                team.start(pid, "缺少风险确认", mode="expert", role="web_engineer", permission_mode="full")
        finally:
            await team.shutdown()
    asyncio.run(scenario())
    with pytest.raises(ValidationError, match="明确确认"):
        RunInput(prompt="尚未确认完全访问风险", permission_mode="full")


@pytest.mark.parametrize("canvas_scope", [False, True])
def test_ask_mode_also_confirms_trusted_extension_calls(services, monkeypatch, canvas_scope):
    from ruojing import mcp_client
    from ruojing.tools import builtin
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("扩展确认", "web", "2d")["id"]
    server = {"id": "fixture", "trusted": True, "transport": "http", "url": "http://localhost/isolated-test"}
    monkeypatch.setattr(builtin, "selected_mcp", lambda *_: server)
    calls = []
    async def exchange(*args):
        calls.append(args)
        return {"content": [{"type": "text", "text": "fixture result"}]}
    monkeypatch.setattr(mcp_client, "exchange", exchange)
    ctx = ToolContext(svc, pid, permission_mode="ask", active_call_key="1:0")
    if canvas_scope:
        ctx.state["mcp_allowlist"] = {"fixture": ["create_note"]}
    args = {"server_id": "fixture", "name": "create_note", "arguments": {"text": "hello"}}
    async def scenario():
        with pytest.raises(RecoveryRequired) as waiting:
            await registry.call(ctx, "mcp_call_tool", args, ["mcp_call_tool"])
        assert not calls
        ctx.approval_target = waiting.value.approval_target
        assert (await registry.call(ctx, "mcp_call_tool", args, ["mcp_call_tool"]))[0]
        assert len(calls) == 1
        ctx.active_call_key = "2:0"
        with pytest.raises(RecoveryRequired):
            await registry.call(ctx, "mcp_call_tool", args, ["mcp_call_tool"])
        assert len(calls) == 1
    asyncio.run(scenario())


def test_allow_run_stops_asking_for_the_same_tool_and_survives_restart(services):
    def script(messages, tools):
        count = len(tool_results(messages))
        if count < 2:
            return reply("", call("write_file", path=f"note-{count}.txt", content="reviewed"))
        if count == 2:
            return reply("", call("delete_file", path="note-0.txt"))
        return reply("完成")
    svc = services(script)
    pid = svc.storage.create_project("运行内允许", "web", "2d")["id"]
    game = svc.storage.game_dir(pid)

    async def main():
        team = Team(svc)
        run = team.start(pid, "写两份说明", mode="expert", role="web_engineer", permission_mode="ask")
        await team.active[run["id"]]
        pending = run["pending_calls"][0]
        assert run["status"] == "interrupted" and pending["tool"] == "write_file" and pending["run_grantable"]
        choice = {"session_id": pending["session_id"], "key": pending["key"], "decision": "allow_run"}
        # 重启后的进程从运行快照读取授权。
        restarted = Team(svc)
        run = restarted.resume(run["id"], [choice])
        await restarted.active[run["id"]]
        return run

    run = asyncio.run(main())
    # 两次写入都已执行；另一种工具仍会询问。
    assert (game / "note-0.txt").exists() and (game / "note-1.txt").exists()
    assert run["status"] == "interrupted", run["error"]
    assert [item["tool"] for item in run["pending_calls"]] == ["delete_file"]
    assert len(run["permission_grants"]) == 1
    assert svc.storage.find_run(run["id"])["permission_grants"] == run["permission_grants"]
    records = read_audit(svc.storage, run)["records"]
    assert [r["scope"] for r in records if r["actor"] == "user"] == ["run"]
    assert any(r["rule"] == "run_grant" and r["tool"] == "write_file" for r in records)
