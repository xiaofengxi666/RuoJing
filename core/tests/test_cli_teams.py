import asyncio
import base64
import json
from pathlib import Path

import pytest

from ruojing.llm import LLMError
from ruojing.runtime.agent import AgentResult
from ruojing.runtime.claude_code import ClaudeCodeAgent, ClaudeCodeError
from ruojing.runtime.codex_agent import CodexAgent
from ruojing.runtime.codex_app_server import CodexAppServerError
from ruojing.runtime.rollout import RecoveryRequired, SessionJournal, rollout_dir
from ruojing.runtime.task_approval import start_task_revision
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolOutput, registry
from ruojing.submissions import RunInput


@pytest.fixture(params=["codex", "claude_code"])
def runtime(request):
    return request.param


@pytest.fixture
def team_cli(services, team_cli_peer):
    return services(lambda *_: pytest.fail("CLI team called a native model"))


def test_cli_tool_selection_needs_no_native_session(services, runtime, monkeypatch):
    from ruojing.runtime.agent import Agent

    svc = services(lambda *_: pytest.fail("unexpected model call"))
    pid = svc.storage.create_project("工具权限", "web", "2d")["id"]
    role = svc.roles["web_engineer"]

    def context():
        return ToolContext(svc, pid, role=role.id, tool_ceiling=frozenset({"read_file"}))

    expected = Agent(role, svc.model, registry, context(), system="s").allowed_tools
    monkeypatch.setattr(Agent, "__init__", lambda *_args, **_kwargs: pytest.fail("created a native session"))
    adapter = CodexAgent if runtime == "codex" else ClaudeCodeAgent
    runner = adapter(registry, context(), role, system="s", max_steps=1, command=("unused",))
    assert runner.allowed_tools == expected == ["read_file"]


@pytest.mark.parametrize("journaled,try_new_call", [(True, False), (False, False), (True, True)])
def test_cli_retransmits_tool_receipts_at_step_limit(team_cli, runtime, journaled, try_new_call, monkeypatch):
    service = team_cli
    pid = service.storage.create_project("重发同一工具请求", "web", "2d")["id"]
    service.storage.write_game_file(pid, "sample.txt", "original")
    ctx = ToolContext(service, pid, run_id="run_retry" if journaled else None, role="web_engineer")
    adapter = CodexAgent if runtime == "codex" else ClaudeCodeAgent
    runner = adapter(registry, ctx, service.roles[ctx.role], system="", max_steps=1)
    executed = []
    original = registry.call

    async def call(*args):
        executed.append(args[1])
        result = await original(*args)
        if len(executed) == 1 and args[1] == "read_file":
            service.storage.write_game_file(pid, "sample.txt", "changed after first receipt")
        return result

    monkeypatch.setattr(registry, "call", call)
    if try_new_call:
        with pytest.raises(RecoveryRequired, match="步数上限"):
            asyncio.run(runner.run("检查工具重发，检查新调用上限"))
    else:
        result = asyncio.run(runner.run("检查工具重发"))
        assert (result.status, result.text) == ("completed", "已收到原回执")
    assert runner.result.steps == 1
    assert executed == ["read_file"]
    if journaled:
        events = SessionJournal.existing(runner.journal.path).events
        assert [e["type"] for e in events if e["type"].startswith("tool.")] == ["tool.started", "tool.completed"]


def test_cli_receipts_survive_reopen_and_distinguish_redacted_arguments(team_cli, runtime, monkeypatch):
    service = team_cli
    pid = service.storage.create_project("恢复重发回执", "web", "2d")["id"]
    ctx = ToolContext(service, pid, run_id="run_reopen", session_id="task", role="web_engineer")
    root = rollout_dir(service.storage, pid, ctx.run_id)
    identity = dict(project_id=pid, run_id=ctx.run_id, session_id=ctx.session_id, role=ctx.role)
    session = "fixture-session"
    prefix = "codex:fixture-turn" if runtime == "codex" else f"claude_code:{session}"
    adapter = CodexAgent if runtime == "codex" else ClaudeCodeAgent

    def reopen():
        runner = adapter(registry, ctx, service.roles[ctx.role], system="", max_steps=2)
        runner.journal = SessionJournal(root, identity, redact=service.redact)
        runner._restore_journal_state()
        return runner

    def redact(text):
        return text.replace("fixture-A", "[REDACTED]").replace("fixture-B", "[REDACTED]")

    executions = []

    async def execute(ctx, name, args, allowed):
        executions.append(args)
        return True, ToolOutput("saved")

    monkeypatch.setattr(service, "redact", redact)
    monkeypatch.setattr(registry, "call", execute)
    legacy = dict(key=f"{prefix}:old", call=dict(id="old", name="read_file", arguments='{"limit":1,"path":"old.txt"}'))
    journal = SessionJournal(root, identity)
    journal.append("tool.started", legacy)
    journal.append("tool.completed", {**legacy, "ok": False, "text": "file missing"})

    async def scenario():
        runner = reopen()
        ok, output = await runner._run_cli_tool(legacy["key"], session, "old", "read_file", {"path": "old.txt", "limit": 1})
        assert not ok and output.text == "file missing" and runner.result.steps == 1
        key = f"{prefix}:new"
        args = {"path": "fixture-A"}
        ok, output = await runner._run_cli_tool(key, session, "new", "read_file", args)
        assert ok and output.text == "saved"
        restored = reopen()
        assert "[REDACTED]" in restored.journal.tool_record(key)["data"]["call"]["arguments"]
        for incoming_session, incoming_args in [(session, {"path": "fixture-B"}), ("other-session", args)]:
            ok, output = await restored._run_cli_tool(key, incoming_session, "new", "read_file", incoming_args)
            assert not ok and output.error_code == "CALL_ID_CONFLICT"
        ok, output = await restored._run_cli_tool(key, session, "new", "read_file", args)
        assert ok and output.text == "saved" and restored.result.steps == 2

    asyncio.run(scenario())
    assert executions == [{"path": "fixture-A"}]


@pytest.mark.parametrize("disconnect", [False, True], ids=["graceful", "cli-exit"])
def test_cli_team_plans_revises_waits_for_write_approval_and_verifies(team_cli, runtime, monkeypatch, disconnect):
    service = team_cli
    if disconnect:
        monkeypatch.setenv("RUOJING_FIXTURE_EXIT_AFTER_RECEIPT", "1")
    service.settings.update({"llm": {"team_fusion": {"enabled": True, "lead_model": "native-lead",
                                                      "executor_model": "native-worker"}}})
    project = service.storage.create_project("CLI 专家团", "web", "2d")
    pid = project["id"]
    team = Team(service)
    field = "codex_thread_id" if runtime == "codex" else "claude_code_session_id"
    path = service.storage.game_dir(pid) / "coins.json"

    async def scenario():
        run = team.gateway.submit(pid, RunInput(prompt="编写金币配置", mode="team", runtime=runtime,
            permission_mode="ask", review_plan=True, quality="low", expert_roles=["web_engineer", "qa"],
            game_wiki_enabled=False))
        rid = run["id"]
        async with asyncio.timeout(20):
            for round_no, action in [(1, "revise"), (2, "approve")]:
                while run["status"] != "awaiting_approval" or run["proposal"]["round"] != round_no:
                    assert rid in team.active, run["error"]
                    await asyncio.sleep(0.01)
                assert not path.exists()
                team.decide_plan(rid, action, "明确金币数量" if action == "revise" else "")
            await team.active[rid]
            paused = team.get(rid)
            assert paused["status"] == "interrupted", paused["error"]
            [pending] = paused["pending_calls"]
            assert (pending["reason"], pending["tool"]) == ("approval", "write_file")
            assert not path.exists()
            session_id = next(t for t in paused["tasks"] if t["id"] == "config")[field]
            with pytest.raises(RecoveryRequired, match="Token 总上限"):
                team.resume(rid, max_run_tokens=5000)
            with pytest.raises(RecoveryRequired, match="阶段 Token 上限"):
                team.resume(rid, stage_tokens={"config": 1000})
            team.resume(rid, [dict(session_id=pending["session_id"], key=pending["key"], decision="retry")])
            await team.active[rid]
        return service.storage.find_run(rid), session_id

    run, paused_session = asyncio.run(scenario())
    assert run["status"] == "completed", (run["error"], [(t["id"], t["error"]) for t in run["tasks"]])
    assert run["runtime"] == runtime and "team_fusion" not in run
    assert set(run["producer_sessions"]) == {"plan", "plan:r2"}
    maker, qa = run["tasks"]
    assert maker[field] == paused_session
    assert len({*run["producer_sessions"].values(), maker[field], qa[field]}) == 4
    assert json.loads(path.read_text("utf-8")) == {"coins": 3}
    assert maker["artifacts"] == ["coins.json"] and maker["steps"] == 1
    assert qa["depends_on"] == [maker["id"]] and qa["qa"]["passed"]
    assert qa["qa"]["acceptance_results"][0]["evidence"] == ["coins.json"]
    calls = run["session_model_calls"]
    assert {key: len(items) for key, items in calls.items()} == {
        "plan": 1, "plan:r2": 1, "task:config": 2, "task:check": 1}
    if disconnect and runtime == "claude_code":
        # Only the resumed worker sent the CLI's aggregate usage result.
        assert run["usage"] == {"prompt_tokens": 11, "completion_tokens": 5}
        for key in ("plan", "plan:r2", "task:check"):
            assert calls[key][0]["prompt_tokens"] is None and calls[key][0]["completion_tokens"] is None
    else:
        assert run["usage"] == {"prompt_tokens": 55, "completion_tokens": 25}
    source = "codex_app_server" if runtime == "codex" else "claude_code_cli"
    assert {record["source"] for records in calls.values() for record in records} == {source}
    assert not service.model.requests
    completed = [e["data"]["tool"] for e in run["events"] if e["type"] == "tool.completed" and e["data"]["ok"]]
    assert completed == ["submit_plan", "submit_plan", "write_file", "read_file", "report_qa"]


@pytest.mark.parametrize("followup", ["replan", "steer"])
def test_cli_team_replaces_unfinished_work_and_delegates_read_only(team_cli, runtime, followup):
    service = team_cli
    pid = service.storage.create_project("补救计划", "web", "2d")["id"]
    team = Team(service)

    async def scenario():
        with service.bus.subscribe(pid) as events:
            run = team.gateway.submit(pid, RunInput(prompt="补齐未交付的金币配置", mode="team", runtime=runtime,
                permission_mode="auto", quality="low", expert_roles=["web_engineer", "qa"], game_wiki_enabled=False))
            rid = run["id"]
            async with asyncio.timeout(30):
                if followup == "steer":
                    while (await events.get())["type"] != "plan.created":
                        pass
                    team.steer(rid, "补齐文件，并请工程师委派一次只读核对", "inspect-coins")
                await team.active[rid]
        return service.storage.find_run(rid)

    run = asyncio.run(scenario())
    assert run["status"] == "completed", (run["error"], [(t["id"], t["error"]) for t in run["tasks"]])
    assert set(run["producer_sessions"]) == {"plan", f"{followup}:1"}
    first, skipped, maker, qa = run["tasks"]
    assert (first["termination_reason"], skipped["status"]) == ("missing_artifacts", "skipped")
    assert first["superseded"] and skipped["superseded"]
    if followup == "replan":
        assert run["replans"][0]["replaced"] == [first["id"], skipped["id"]]
    else:
        assert run["steering"][0]["tasks"] == [maker["id"], qa["id"]]
    [child] = maker["subagents"]
    assert child["status"] == "completed" and child["result"] == "coins.json 包含 3 个金币"
    field = "codex_thread_id" if runtime == "codex" else "claude_code_session_id"
    assert len({*run["producer_sessions"].values(), first[field], maker[field], child[field], qa[field]}) == 6
    assert qa["qa"]["passed"] and qa["qa"]["acceptance_results"][0]["evidence"] == ["coins.json"]
    assert run["session_usage"][child["session_id"]] == {"prompt_tokens": 11, "completion_tokens": 5}
    assert run["usage"] == {"prompt_tokens": 66, "completion_tokens": 30}
    assert not service.model.requests


@pytest.mark.parametrize("tool,role,state_key", [("submit_plan", "producer", "plan"), ("report_qa", "qa", "qa")])
def test_completed_cli_receipt_finalizes_without_starting_cli(services, runtime, tool, role, state_key):
    service = services(lambda *_: None)
    project = service.storage.create_project("恢复提交回执", "web", "2d")
    ctx = ToolContext(service, project["id"], run_id="run_receipt", session_id="session", role=role)
    journal = SessionJournal(rollout_dir(service.storage, project["id"], ctx.run_id),
                             dict(project_id=ctx.project_id, run_id=ctx.run_id, session_id=ctx.session_id, role=role))
    data = dict(key=f"{runtime}:turn:call", call=dict(id="call", name=tool, arguments="{}"))
    journal.append("tool.started", data)
    journal.append("tool.completed", {**data, "ok": True, "text": "已提交", "state": {state_key: {"summary": "已验证"}}})
    agent_class = CodexAgent if runtime == "codex" else ClaudeCodeAgent
    agent = agent_class(registry, ctx, service.roles[role], system="", max_steps=3,
                        stop_tools={tool}, command=("must-not-start-a-process",))
    result = asyncio.run(agent.run("恢复本次提交"))
    assert (result.status, result.termination_reason, result.text, result.steps) == ("completed", "stop_tool", "已提交", 1)
    assert ctx.state[state_key] == {"summary": "已验证"}
    assert SessionJournal.existing(journal.path).finished()["result"]["steps"] == 1


def test_cli_revisions_get_a_new_session(services, runtime, monkeypatch):
    service = services(lambda *_: None)
    team = Team(service)
    pid = service.storage.create_project("复验", "web", "2d")["id"]
    field = "codex_thread_id" if runtime == "codex" else "claude_code_session_id"
    task = team._task("check", "qa", "验收", "核对配置")
    task[field] = "original"
    start_task_revision(task, dict(feedback="更正说明"))
    assert field not in task and task["review_history"][0][field] == "original"
    task[field] = "reviewed"
    run = dict(id="run_reverify", project_id=pid, tasks=[task], acceptance={}, final_qa_id="check",
               playtest_checkpoint=dict(task_id="check", contract_hash="old",
                   reports=[dict(device="desktop", name="配置", id="play", revision="old")]))
    monkeypatch.setattr(team, "_save", lambda _: True)
    team._resume_playtest_checks(run)
    assert field not in task and task["verification_attempt"] == 1


def test_cli_team_rejects_budget_before_planning(services, runtime):
    service = services(lambda *_: pytest.fail("budget rejection called the native provider"))
    team = Team(service)
    project = service.storage.create_project("有限预算", "web", "2d")
    brief = dict(question="规则易懂吗", features=["金币数量"], keep_if="数量正确", change_if="数量有误", max_tokens=800)
    with pytest.raises(ValueError, match="Token 总上限"):
        RunInput(prompt="配置金币", mode="team", runtime=runtime, validation_brief=brief)
    with pytest.raises(ValueError, match="阶段 Token 上限"):
        team.start(project["id"], "配置金币", mode="team", runtime=runtime,
                   canvas_plan={"tasks": [{"max_stage_tokens": 400}]})
    assert not team.active and not service.model.requests


@pytest.mark.parametrize("fail", [False, True])
def test_cli_review_sends_ordered_evidence_and_accounts_for_failure(services, runtime, fail, monkeypatch):
    service = services(lambda *_: pytest.fail("vision request called a native model"))
    pid = service.storage.create_project("双图对照", "web", "2d")["id"]
    records, paths = [], []
    ctx = ToolContext(service, pid, role="qa", session_id="task:check", active_call_key="compare",
                      review_runtime=runtime, record_model_call=records.append)
    raw = [b"reference image bytes", b"current image bytes"]
    parts = []
    for label, data in zip(["reference", "current"], raw):
        url = "data:image/png;base64," + base64.b64encode(data).decode()
        parts.extend([dict(type="text", text=label), dict(type="image_url", image_url=dict(url=url))])

    async def run(agent, prompt):
        assert agent.allowed_tools == []
        assert [part["text"] for part in prompt[::2]] == ["reference", "current"]
        if runtime == "codex":
            assert [part["type"] for part in prompt[1::2]] == ["localImage"] * 2
            paths.extend(Path(part["path"]) for part in prompt[1::2])
            assert [path.read_bytes() for path in paths] == raw
        else:
            assert [part["source"]["media_type"] for part in prompt[1::2]] == ["image/png"] * 2
            assert [base64.b64decode(part["source"]["data"]) for part in prompt[1::2]] == raw
        if fail:
            raise (CodexAppServerError if runtime == "codex" else ClaudeCodeError)("CLI disconnected")
        return AgentResult(text="参考图与当前图一致", status="completed",
            usage={"prompt_tokens": 5, "completion_tokens": 3}, model_calls=[dict(
                model=runtime, request_id="vision", status="completed", prompt_tokens=5, completion_tokens=3)])

    monkeypatch.setattr(CodexAgent if runtime == "codex" else ClaudeCodeAgent, "run", run)
    request = ctx.chat([dict(role="system", content="对照图片"), dict(role="user", content=parts)], role_purpose="vision")
    if fail:
        with pytest.raises(LLMError, match="CLI disconnected"):
            asyncio.run(request)
    else:
        assert asyncio.run(request).content == "参考图与当前图一致"
    assert not any(path.exists() for path in paths)
    [record] = records
    assert (record["purpose"], record["status"], record["prompt_tokens"]) == (
        "vision", "failed" if fail else "completed", None if fail else 5)
