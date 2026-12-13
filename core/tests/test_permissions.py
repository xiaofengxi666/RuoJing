import asyncio
import json

import pytest

from conftest import call, creator_client, reply, tool_results
from ruojing.engines.base import Engine as EngineAdapter
from ruojing.runtime.agent import Agent
from ruojing.runtime.permissions import read_audit
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import JournalError, RecoveryRequired, SessionJournal
from ruojing.runtime.tools import ToolContext, registry


def make_native(services, monkeypatch, *, repeat=False):
    def script(messages, tools):
        if len(tool_results(messages)) < (2 if repeat else 1):
            return reply("", call("engine_run"))
        return reply("完成")
    svc = services(script)
    project = svc.storage.create_project("执行授权", "godot", "2d")
    # Only the handler is simulated; keep the capability and approval checks real.
    monkeypatch.setattr(svc.engine_for(project), "availability", lambda: (True, "合成引擎夹具"))
    calls = []
    async def handler(ctx, args):
        calls.append(ctx.project_id)
        return dict(ok=True, action="run", revision=ctx.services.storage.game_revision(ctx.project_id))
    monkeypatch.setattr(registry._tools["engine_run"], "handler", handler)
    role = Role("tester", "测试", "测试", "", ["engine_run"])
    def agent():
        ctx = ToolContext(svc, project["id"], run_id="run_permissions", task_id="task", role=role.id)
        return Agent(role, svc.model, registry, ctx, system="执行一次校验")
    return svc, project, calls, agent


def test_native_approval_survives_restart_and_is_single_call(services, monkeypatch):
    svc, project, calls, make_agent = make_native(services, monkeypatch, repeat=True)
    agent = make_agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("开始"))
    assert calls == []
    first = agent.journal.pending(registry)[0]
    assert first["reason"] == "approval" and "尚未执行" in first["message"]
    SessionJournal.existing(agent.journal.path).resolve(first["key"], "retry")
    resumed = make_agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(resumed.run("开始"))
    assert len(calls) == 1
    second = resumed.journal.pending(registry)[0]
    assert second["key"] != first["key"]
    resumed.journal.resolve(second["key"], "skip")
    assert asyncio.run(make_agent().run("开始")).status == "completed"
    assert len(calls) == 1
    audit = read_audit(svc.storage, dict(id="run_permissions", project_id=project["id"]))
    assert [r["decision"] for r in audit["records"] if r["actor"] == "user"] == ["allow", "deny"]


def test_changed_engine_project_invalidates_approval(services, monkeypatch):
    svc, project, calls, make_agent = make_native(services, monkeypatch)
    agent = make_agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("开始"))
    pending = agent.journal.pending(registry)[0]
    before = agent.journal.tool_record(pending["key"])["data"]["approval_target"]
    svc.storage.write_game_file(project["id"], "updated.gd", "extends Node\n")
    agent.journal.resolve(pending["key"], "retry")
    resumed = make_agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(resumed.run("开始"))
    assert calls == []
    assert resumed.journal.tool_record(pending["key"])["data"]["approval_target"] != before
    with pytest.raises(RecoveryRequired, match="已改变"):
        resumed.journal.resolve(pending["key"], "retry")
    resumed.journal.resolve(resumed.journal.pending(registry)[0]["key"], "retry")
    assert asyncio.run(make_agent().run("开始")).status == "completed"
    assert len(calls) == 1


def test_project_changed_while_waiting_for_engine_lane_is_not_executed(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("引擎排队", "godot", "2d")["id"]
    class Engine(EngineAdapter):
        id = "godot"
        name = "合成 Godot 引擎"
        def availability(self):
            return True, "合成引擎夹具"
        async def run(self, path):
            pytest.fail("changed project must not reach engine execution")
    monkeypatch.setattr(svc, "engine_for", lambda _: Engine(svc.settings))
    ctx = ToolContext(svc, pid, active_call_key="1:0")
    async def scenario():
        with pytest.raises(RecoveryRequired) as error:
            await registry.call(ctx, "engine_run", {}, ["engine_run"])
        ctx.approval_target = error.value.approval_target
        async with svc.lanes.use("engine"):
            waiting = asyncio.create_task(registry.call(ctx, "engine_run", {}, ["engine_run"]))
            await asyncio.sleep(0)
            assert not waiting.done()
            svc.storage.write_game_file(pid, "changed.gd", "extends Node\n")
        with pytest.raises(RecoveryRequired):
            await waiting
    asyncio.run(scenario())


@pytest.mark.parametrize("permission_mode", ["auto", "full"])
@pytest.mark.parametrize("tool,args", [
    ("write_file", {"path": "../settings.json", "content": "x"}),
    ("write_file", {"path": ".env", "content": "credential"}),
    ("write_file", {"path": "file.txt:stream", "content": "x"}),
    ("read_file", {"path": ".env.local"}),
    ("patch_files", {"files": [{"action": "add", "path": "ok.txt", "content": "x"},
                               {"action": "add", "path": ".git/config", "content": "x"}]}),
])
def test_protected_paths_fail_before_handler_even_with_approval(services, monkeypatch, tool, args, permission_mode):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("保护路径", "web", "2d")["id"]
    async def never(*_):
        pytest.fail("permission denial must happen before the handler")
    monkeypatch.setattr(registry._tools[tool], "handler", never)
    ctx = ToolContext(svc, pid, approval_target="previous-approval", permission_mode=permission_mode)
    ok, output = asyncio.run(registry.call(ctx, tool, args, [tool]))
    assert not ok and output.error_code == "PERMISSION_DENIED"
    assert not (svc.storage.game_dir(pid) / "ok.txt").exists()


def test_web_smoke_and_normal_edit_do_not_require_confirmation(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("普通制作", "web", "2d")["id"]
    monkeypatch.setattr(svc.engine_for(svc.storage.get_project(pid)), "browser", lambda: "fixture-browser")
    async def smoke(ctx, args):
        return dict(ok=True, action="run", revision=ctx.services.storage.game_revision(ctx.project_id))
    monkeypatch.setattr(registry._tools["engine_run"], "handler", smoke)
    ctx = ToolContext(svc, pid)
    for name, args in [("write_file", {"path": ".env.example", "content": "TOKEN="}), ("engine_run", {})]:
        ok, output = asyncio.run(registry.call(ctx, name, args, [name]))
        assert ok, output.text


@pytest.mark.parametrize("tool,args", [("blender_rt_do", {"code": "print('reviewed')"}),
                                      ("blender_rt_plan", {"op": "edit_begin"})])
def test_blender_channels_require_exact_operation_approval(services, monkeypatch, tool, args):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("建模授权", "web", "3d")["id"]
    config = svc.library.blender_rt()
    svc.library.toggle_blender_rt(True, config["version"])
    executed = []
    async def handler(ctx, parsed):
        executed.append(parsed.model_dump())
        return "ok"
    monkeypatch.setattr(registry._tools[tool], "handler", handler)
    ctx = ToolContext(svc, pid, active_call_key="1:0")
    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(registry.call(ctx, tool, args, [tool]))
    assert executed == []
    ctx.approval_target = error.value.approval_target
    assert asyncio.run(registry.call(ctx, tool, args, [tool]))[0]
    ctx.active_call_key = "2:0"
    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(ctx, tool, args, [tool]))
    assert len(executed) == 1


def test_full_access_executes_enabled_blender_channel_without_a_prompt(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("完全访问建模", "web", "3d")["id"]
    config = svc.library.blender_rt()
    svc.library.toggle_blender_rt(True, config["version"])

    async def handler(ctx, parsed):
        return "ok"

    monkeypatch.setattr(registry._tools["blender_rt_do"], "handler", handler)
    ctx = ToolContext(svc, pid, active_call_key="1:0", permission_mode="full")
    ok, output = asyncio.run(registry.call(ctx, "blender_rt_do", {"code": "print('full')"}, ["blender_rt_do"]))
    assert ok, output.text


def test_audit_write_failure_prevents_execution(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("审计故障", "web", "2d")["id"]
    def fail(record):
        raise JournalError("audit unavailable")
    ctx = ToolContext(svc, pid, record_permission=fail)
    with pytest.raises(JournalError):
        asyncio.run(registry.call(ctx, "write_file", {"path": "x.txt", "content": "x"}, ["write_file"]))
    assert not (svc.storage.game_dir(pid) / "x.txt").exists()


def test_permission_records_do_not_copy_tool_content(services):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("审计脱敏", "web", "2d")["id"]
    records = []
    ctx = ToolContext(svc, pid, record_permission=records.append)
    ok, output = asyncio.run(registry.call(ctx, "write_file", {"path": "note.txt", "content": "secret-marker"}, ["write_file"]))
    assert ok, output.text
    assert "secret-marker" not in json.dumps(records)
    assert records[0]["arguments_hash"] and records[0]["policy_version"]


def test_permission_api_is_authenticated_and_reconstructs_journal(services, monkeypatch):
    from ruojing.services import Services
    from ruojing.runtime.team import Team
    svc = services(lambda messages, tools: reply("done") if tool_results(messages) else
                   reply("", call("write_file", path="note.txt", content="test")))
    pid = svc.storage.create_project("审计 API", "web", "2d")["id"]
    async def start():
        team = Team(svc)
        run = team.start(pid, "写入 note", "expert", "web_engineer")
        await team.active[run["id"]]
        return run
    run = asyncio.run(start())
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: svc))
    with creator_client(monkeypatch) as http:
        response = http.get(f"/api/runs/{run['id']}/permissions")
        assert response.status_code == 200
        assert response.json()["records"][0]["tool"] == "write_file"
        assert http.get(f"/api/runs/{run['id']}/permissions", headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_run_grant_allows_later_engine_calls_after_project_changes(services, monkeypatch):
    svc, project, calls, make_agent = make_native(services, monkeypatch, repeat=True)
    grants = []
    def granted_agent():
        agent = make_agent()
        agent.ctx.run_grants = lambda: grants
        return agent
    agent = granted_agent()
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("开始"))
    pending = agent.journal.pending(registry)[0]
    assert pending["run_grantable"] and "本次运行内" in pending["message"]
    grants.append(agent.journal.resolve(pending["key"], "retry", scope="run"))
    # 工程变化会让单次批准失效，运行内授权仍然有效。
    svc.storage.write_game_file(project["id"], "updated.gd", "extends Node\n")
    assert asyncio.run(granted_agent().run("开始")).status == "completed"
    assert len(calls) == 2
    records = read_audit(svc.storage, dict(id="run_permissions", project_id=project["id"]))["records"]
    assert [r["scope"] for r in records if r["actor"] == "user"] == ["run"]
    assert [r["rule"] for r in records if r["actor"] == "policy"].count("run_grant") == 2
    # 授权绑定运行与工具：其他运行、其他引擎工具仍需确认。
    other = ToolContext(svc, project["id"], run_id="run_other", active_call_key="1:0", run_grants=lambda: grants)
    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(other, "engine_run", {}, ["engine_run"]))
    same = ToolContext(svc, project["id"], run_id="run_permissions", active_call_key="9:0", run_grants=lambda: grants)
    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(same, "engine_export", {"target": "web"}, ["engine_export"]))


def test_blender_and_direct_calls_cannot_be_granted_for_a_run(services, monkeypatch):
    svc, project, calls, make_agent = make_native(services, monkeypatch)
    agent = make_agent()  # 没有运行快照提供授权表：只能逐次确认
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("开始"))
    pending = agent.journal.pending(registry)[0]
    assert "run_grantable" not in pending
    with pytest.raises(RecoveryRequired, match="逐次确认"):
        agent.journal.resolve(pending["key"], "retry", scope="run")
    config = svc.library.blender_rt()
    svc.library.toggle_blender_rt(True, config["version"])
    ctx = ToolContext(svc, project["id"], run_id="run_permissions", active_call_key="1:0", run_grants=lambda: [])
    with pytest.raises(RecoveryRequired) as error:
        asyncio.run(registry.call(ctx, "blender_rt_do", {"code": "print(1)"}, ["blender_rt_do"]))
    assert "run_grant" not in error.value.permission


def test_declarative_policy_rules_enforce_deny_over_ask_over_allow_even_in_full_mode(services):
    from ruojing.runtime.permissions import evaluate, evaluate_policy_rules

    rules = [
        {"id": "allow-writes", "effect": "allow", "tools": ["write_file"], "path_patterns": ["src/*"]},
        {"id": "ask-config", "effect": "ask", "tools": ["write_file"], "path_patterns": ["src/config*"]},
        {"id": "deny-secrets", "effect": "deny", "tools": ["write_*"], "path_patterns": ["src/config.secret*"],
         "reason": "禁止写入敏感配置文件"},
    ]
    assert evaluate_policy_rules(rules, "write_file", {"path": "src/main.js"}).action == "allow"
    assert evaluate_policy_rules(rules, "write_file", {"path": "src/config.js"}).action == "ask"
    denied = evaluate_policy_rules(rules, "write_file", {"path": "src/config.secret.json"})
    assert denied.action == "deny" and denied.rule == "policy_rule:deny-secrets" and "敏感配置" in denied.reason

    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("策略规则", "web", "2d")["id"]
    # Even in full permission mode, a matching deny rule blocks execution.
    full_ctx = ToolContext(svc, pid, role="web_engineer", permission_mode="full",
                           state={"permission_rules": rules})
    decision = evaluate(full_ctx, "write_file", {"path": "src/config.secret.json"})
    assert decision.action == "deny" and decision.rule == "policy_rule:deny-secrets"
    ok, output = asyncio.run(registry.call(full_ctx, "write_file",
                                           {"path": "src/config.secret.json", "content": "x"}, ["write_file"]))
    assert not ok and "敏感配置" in output.text
    assert not (svc.storage.game_dir(pid) / "src/config.secret.json").exists()

    # In ask mode, an explicit allow rule permits matching writes without prompting, while ask still prompts.
    ask_ctx = ToolContext(svc, pid, role="web_engineer", permission_mode="ask",
                          state={"permission_rules": rules})
    assert evaluate(ask_ctx, "write_file", {"path": "src/main.js"}).action == "allow"
    assert evaluate(ask_ctx, "write_file", {"path": "src/config.js"}).action == "ask"


def test_shell_command_splitting_wrappers_and_protected_files(services, tmp_path):
    from ruojing.runtime.permissions import evaluate, evaluate_policy_rules, high_risk_host_command
    from ruojing.runtime.shell_rules import command_matches_patterns, parse_command_segments

    parsed = parse_command_segments("RUST_LOG=debug timeout 30 git status && env FOO=1 git diff")
    assert [seg.normalized for seg in parsed.segments] == ["git status", "git diff"]
    assert not parsed.opaque

    # Allow rules are conjunctive across all segments and reject opaque constructs.
    assert command_matches_patterns("git status && git diff", ("git *",), effect="allow")
    assert not command_matches_patterns("git status && rm -rf tmp", ("git *",), effect="allow")
    assert not command_matches_patterns("git status $(whoami)", ("git *",), effect="allow")
    assert not command_matches_patterns("env -S 'git status'", ("git *",), effect="allow")

    # Deny/ask rules are disjunctive and inspect nested -c / /c scripts.
    assert command_matches_patterns("echo ok && bash -c 'rm -rf /tmp/x'", ("rm *",), effect="deny")
    assert command_matches_patterns("sudo -u root rm -rf /tmp/x", ("rm *",), effect="deny")
    assert command_matches_patterns("runas /user:Administrator cmd /c del C:\\temp\\x",
                                    ("del *",), effect="deny")
    assert command_matches_patterns("su -c 'rm -rf /tmp/x'", ("rm *",), effect="deny")
    assert high_risk_host_command("echo ok && powershell -Command 'Remove-Item foo'")
    assert high_risk_host_command("git push --force origin feature")

    rules = [
        {"id": "deny-rm", "effect": "deny", "tools": ["host_run_command"], "command_patterns": ["rm *"]},
        {"id": "ask-push", "effect": "ask", "tools": ["host_run_command"], "command_patterns": ["git push*"]},
    ]
    assert evaluate_policy_rules(rules, "host_run_command", {"command": "ls && rm -rf x"}).action == "deny"
    assert evaluate_policy_rules(rules, "host_run_command", {"command": "git status && git push origin main"}).action == "ask"

    svc = services(lambda *_: reply("unused"))
    svc.settings.update({"llm": {"api_key": "test-key"}})
    pid = svc.storage.create_project("shell-rules", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, permission_mode="full")
    for cmd in (
        f"cat {svc.settings.path}",
        f"type {tmp_path / '.env'}",
        "Get-Content .env.local",
    ):
        decision = evaluate(ctx, "host_run_command", {"command": cmd, "cwd": str(tmp_path)})
        assert decision.action == "deny" and decision.rule == "host_credentials"
    assert evaluate(ctx, "host_run_command", {"command": "cat .env.example", "cwd": str(tmp_path)}).action == "allow"


def test_path_rules_cover_normalized_file_and_shell_paths(tmp_path):
    import os
    import subprocess
    from ruojing.runtime.permissions import evaluate_policy_rules

    root = tmp_path / "project"
    (root / "folder").mkdir(parents=True)
    rules = [{"id": "deny-private", "effect": "deny", "path_patterns": ["private.cfg"]}]
    assert evaluate_policy_rules(rules, "host_write_file", {"path": "folder/../private.cfg"},
                                 root=root).action == "deny"
    assert evaluate_policy_rules(rules, "host_run_command", {"command": "type folder/../private.cfg"},
                                 root=root, cwd=root).action == "deny"

    outside_dir = tmp_path / "outside"
    outside_dir.mkdir()
    outside = outside_dir / "blocked.cfg"
    outside.write_text("private", encoding="utf-8")
    link = root / "alias"
    if os.name == "nt":
        result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(link), str(outside_dir)],
                                capture_output=True, text=True, check=False)
        if result.returncode:
            pytest.skip("this Windows account cannot create directory junctions")
    else:
        os.symlink(outside_dir, link, target_is_directory=True)
    resolved_rule = [{"id": "deny-link-target", "effect": "deny",
                      "path_patterns": [outside.resolve().as_posix()]}]
    assert evaluate_policy_rules(resolved_rule, "host_write_file", {"path": "alias/blocked.cfg"},
                                 root=root).action == "deny"
    assert evaluate_policy_rules(resolved_rule, "host_run_command", {"command": "type alias/blocked.cfg"},
                                 root=root, cwd=root).action == "deny"


def test_path_only_allow_rule_cannot_bypass_high_risk_shell_confirmation(services, tmp_path):
    from ruojing.runtime.permissions import evaluate

    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("命令规则", "web", "2d")["id"]
    arguments = {"command": "git push --force origin main", "cwd": str(tmp_path)}
    path_ctx = ToolContext(svc, pid, permission_mode="full", state={"permission_rules": [{
        "id": "allow-paths", "effect": "allow", "tools": ["host_run_command"], "path_patterns": ["**"],
    }]})
    assert evaluate(path_ctx, "host_run_command", arguments).action == "ask"

    command_ctx = ToolContext(svc, pid, permission_mode="full", state={"permission_rules": [{
        "id": "allow-git", "effect": "allow", "tools": ["host_run_command"], "command_patterns": ["git *"],
    }]})
    assert evaluate(command_ctx, "host_run_command", arguments).action == "allow"
