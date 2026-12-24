import asyncio
import json
import os
import shlex
import subprocess
import sys

import pytest

from conftest import call, reply, tool_results
from ruojing.runtime.agent import Agent
from ruojing.runtime.permissions import HOST_TOOLS
from ruojing.runtime.rollout import RecoveryRequired, SessionJournal, rollout_dir
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, registry


def test_host_tools_and_public_preview_use_their_respective_game_directories(services, tmp_path):
    svc = services(lambda *_: None)
    store = svc.storage
    pid = store.create_project("正在制作", "godot", "2d")["id"]
    live = store.game_dir(pid)
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    (candidate / "main.gd").write_text("candidate")
    (live / "main.gd").write_text("playable")
    store.write_game_file(pid, "build/web/index.html", "<canvas></canvas>")
    preview = svc.refresh_preview(pid)["preview_url"]
    ctx = ToolContext(svc, pid, permission_mode="full")
    path = str(live / "main.gd")
    with store.use_game_dir(pid, candidate):
        ok, read = asyncio.run(registry.call(ctx, "host_read_file", {"path": path}, sorted(HOST_TOOLS)))
        assert ok and "1| candidate" in read.text
        ok, write = asyncio.run(registry.call(ctx, "host_write_file", {
            "path": path, "expected_revision": json.loads(read.text)["revision"], "content": "next"
        }, sorted(HOST_TOOLS)))
        assert ok, write.text
        assert svc.refresh_preview(pid)["preview_url"] == preview
    assert (candidate / "main.gd").read_text() == "next"
    assert (live / "main.gd").read_text() == "playable"


def test_host_tools_are_denied_outside_full_access_even_if_explicitly_listed(services, tmp_path):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("主机权限边界", "web", "2d")["id"]
    target = tmp_path / "outside" / "denied.txt"
    for mode in ("ask", "auto"):
        ctx = ToolContext(svc, pid, permission_mode=mode)
        ok, output = asyncio.run(registry.call(ctx, "host_write_file",
            {"path": str(target), "content": "must not exist"}, sorted(HOST_TOOLS)))
        assert not ok and output.error_code == "PERMISSION_DENIED"
        assert not target.exists()


def test_full_access_host_file_roundtrip_and_revision_guard(services, tmp_path):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("主机文件", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, permission_mode="full")
    target = tmp_path / "outside" / "note.txt"

    ok, output = asyncio.run(registry.call(ctx, "host_write_file",
        {"path": str(target), "content": "first\nsecond\n"}, sorted(HOST_TOOLS)))
    assert ok, output.text
    assert target.read_text() == "first\nsecond\n"

    ok, output = asyncio.run(registry.call(ctx, "host_read_file", {"path": str(target)}, sorted(HOST_TOOLS)))
    assert ok, output.text
    snapshot = json.loads(output.text)
    assert "1| first" in snapshot["content"] and "2| second" in snapshot["content"]

    ok, output = asyncio.run(registry.call(ctx, "host_write_file",
        {"path": str(target), "content": "unchecked"}, sorted(HOST_TOOLS)))
    assert not ok and target.read_text() == "first\nsecond\n"

    ok, output = asyncio.run(registry.call(ctx, "host_write_file",
        {"path": str(target), "content": "updated", "expected_revision": snapshot["revision"]}, sorted(HOST_TOOLS)))
    assert ok, output.text
    assert target.read_text() == "updated"


@pytest.mark.usefixtures("restricted_child_workspace")
def test_full_access_shell_runs_and_times_out_with_process_cleanup(services, tmp_path):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("主机终端", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, permission_mode="full")
    quote = subprocess.list2cmdline if sys.platform == "win32" else shlex.join
    # 参数里带空格，命令行会出现引号；引号被 Shell 弄坏时这条命令直接报语法错误。
    command = quote([sys.executable, "-c", "print('host command ok')"])
    ok, output = asyncio.run(registry.call(ctx, "host_run_command",
        {"command": command, "description": "验证隔离测试命令", "cwd": str(tmp_path)}, sorted(HOST_TOOLS)))
    assert ok, output.text
    result = json.loads(output.text)
    assert result["returncode"] == 0 and "host command ok" in result["output"]

    sleeper = quote([sys.executable, "-c", "import time; time.sleep(5)"])
    ok, output = asyncio.run(registry.call(ctx, "host_run_command",
        {"command": sleeper, "description": "验证超时清理", "timeout": 0.1}, sorted(HOST_TOOLS)))
    assert not ok and output.error_code == "TOOL_TIMEOUT" and output.timed_out


def test_host_blocks_credential_stores_aliases_and_temporary_files(services, tmp_path):
    svc = services(lambda *_: None)
    svc.settings.update({"llm": {"api_key": "only-a-test-credential"}})
    pid = svc.storage.create_project("protected", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, permission_mode="full")
    alias = tmp_path / "alias.json"
    os.link(svc.settings.path, alias)
    for protected in (svc.settings.path, alias, svc.library.path, svc.settings.path.with_suffix(".tmp"),
                      svc.library.path.with_suffix(".tmp"), tmp_path / ".env", tmp_path / "identity.pem"):
        for tool, extra in (("host_read_file", {}), ("host_write_file", {"content": "replacement"})):
            ok, output = asyncio.run(registry.call(ctx, tool, {"path": str(protected), **extra}, sorted(HOST_TOOLS)))
            assert not ok and output.error_code == "PERMISSION_DENIED"
    assert json.loads(svc.settings.path.read_text("utf-8"))["llm"]["api_key"] == "only-a-test-credential"
    ordinary = tmp_path / "game" / "settings.json"
    ok, _ = asyncio.run(registry.call(ctx, "host_write_file", {"path": str(ordinary), "content": "{}"}, sorted(HOST_TOOLS)))
    assert ok and ordinary.read_text() == "{}"


@pytest.mark.parametrize("command", ["Remove-Item -Force game.tmp", "cmd /c rd /s /q scratch",
                                    "git reset --hard", "Start-Process https://example.test", "rm scratch.tmp"])
def test_risky_host_command_needs_only_exact_call_approval(services, tmp_path, monkeypatch, command):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("approval", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_host", active_call_key="1:0", permission_mode="full")
    executed = []

    async def spy(command, **options):
        executed.append(command)
        return 0, "ok"

    monkeypatch.setattr("ruojing.tools.host_access.run_process", spy)
    args = {"command": command, "description": "test", "cwd": str(tmp_path)}
    with pytest.raises(RecoveryRequired) as first:
        asyncio.run(registry.call(ctx, "host_run_command", args, sorted(HOST_TOOLS)))
    assert "run_grant" not in first.value.permission and not executed
    ctx.approval_target = first.value.approval_target
    for patch in ({"cwd": str(svc.storage.game_dir(pid))}, {"command": command + " "}):
        with pytest.raises(RecoveryRequired):
            asyncio.run(registry.call(ctx, "host_run_command", {**args, **patch}, sorted(HOST_TOOLS)))
    ctx.active_call_key = "2:0"
    with pytest.raises(RecoveryRequired):
        asyncio.run(registry.call(ctx, "host_run_command", args, sorted(HOST_TOOLS)))
    ctx.active_call_key = "1:0"
    assert asyncio.run(registry.call(ctx, "host_run_command", args, sorted(HOST_TOOLS)))[0]
    assert executed == [command]


def test_recovered_batch_executes_only_the_reviewed_host_command(services, tmp_path, monkeypatch):
    secret = 'fixture-approval-"credential"'
    reviewed = dict(command="git reset --hard", cwd=str(tmp_path), description="fixture")
    hidden = {**reviewed, "command": reviewed["command"] + " " + secret}
    svc = services(lambda messages, _: reply("done") if tool_results(messages) else reply("",
        call("host_run_command", **reviewed), call("host_run_command", **hidden)))
    svc.settings.update({"llm": {"api_key": secret}})
    pid = svc.storage.create_project("recovery", "web", "2d")["id"]
    executed = []

    async def spy(command, **options):
        executed.append((command, options["cwd"]))
        return 0, "ok"

    def make_agent():
        ctx = ToolContext(svc, pid, run_id="run_reviewed", task_id="task", permission_mode="full")
        return Agent(Role("tester", "test", "tester", "", []), svc.model, registry, ctx, system="test")

    monkeypatch.setattr("ruojing.tools.host_access.run_process", spy)
    first = make_agent()
    ok, denied = asyncio.run(registry.call(first.ctx, "host_run_command", hidden, sorted(HOST_TOOLS)))
    assert not ok and denied.error_code == "PERMISSION_DENIED"
    with pytest.raises(RecoveryRequired):
        asyncio.run(first.run("run fixture"))
    journal = SessionJournal.existing(first.journal.path, redact=svc.redact)
    pending, = journal.pending(registry)
    assert json.loads(pending["arguments"]) == reviewed and not executed
    assert "fixture-approval" not in journal.path.read_text(encoding="utf-8")
    journal.resolve(pending["key"], "retry")
    resumed = make_agent()
    assert asyncio.run(resumed.run("run fixture")).status == "completed"
    assert executed == [(reviewed["command"], tmp_path.resolve())]
    assert "脱敏占位符" in tool_results(resumed.messages)[-1]


def test_child_process_filters_parent_env_and_applies_explicit_overrides(monkeypatch):
    from ruojing.engines.base import run_process

    monkeypatch.setenv("RJ_TEST_SECRET_VALUE", "parent-only")
    monkeypatch.setenv("RJ_ALLOWED_VALUE", "keep")
    monkeypatch.setenv("RJ_DISABLED_VALUE", "remove")
    script = "import os,json; print(json.dumps([os.getenv(name) for name in ('RJ_TEST_SECRET_VALUE','RJ_ALLOWED_VALUE','RJ_DISABLED_VALUE','RJ_EXPLICIT_TOKEN')]))"
    code, text = asyncio.run(run_process([sys.executable, "-c", script], env={"RJ_DISABLED_VALUE": None, "RJ_EXPLICIT_TOKEN": "explicit"}))
    assert code == 0 and json.loads(text) == [None, "keep", None, "explicit"]


def test_host_result_redacted_before_request_replay_events_and_offload(services, tmp_path):
    secret = 'fixture-api-secret-"quoted"\nsecond-line'
    target = tmp_path / "fixture.txt"
    target.write_bytes((secret + "\n" + "x" * 16_000 + "\n" + secret).encode("utf-8"))
    svc = services(lambda messages, _: reply("done") if tool_results(messages) else reply("", call("host_read_file", path=str(target))))
    svc.settings.update({"llm": {"api_key": secret}})
    pid = svc.storage.create_project("redaction", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, run_id="run_redact", task_id="test", permission_mode="full")
    agent = Agent(Role("tester", "test", "tester", "", []), svc.model, registry, ctx, system="test")
    assert asyncio.run(agent.run("read fixture")).status == "completed"
    assert len(ctx.state["output_references"]) == 1
    reference, relative = next(iter(ctx.state["output_references"].items()))
    stored = (svc.storage.project_dir(pid) / relative).read_text("utf-8")
    assert "[REDACTED]" in stored and "fixture-api-secret" not in stored
    assert "[REDACTED]" in ctx.read_output(reference, 0, 500)["content"]
    journal = SessionJournal.existing(next(rollout_dir(svc.storage, pid, ctx.run_id).glob("*.jsonl")))
    for records in (svc.model.requests, svc.bus.history(ctx.run_id), journal.events, agent.messages):
        text = json.dumps(records, ensure_ascii=False)
        assert "[REDACTED]" in text and "fixture-api-secret" not in text


def test_model_masks_configured_library_credentials_after_update_and_restart(services):
    from ruojing.capabilities import MCPInput
    from ruojing.knowledge_sources import SourceInput
    from ruojing.library import Library

    captured = []
    svc = services(lambda messages, tools: captured.append((messages, tools)) or reply("ok"))
    svc.library.sources.create(SourceInput(name="fixture", provider="github", url="https://github.com/example/fixture",
                                           token="fixture-source-token"))
    svc.library.save("mcps", MCPInput(name="fixture", description="fixture", url="https://example.test/mcp",
        env={"EXAMPLE_API_KEY": "fixture-child-token"}, headers={"Authorization": "Bearer fixture-header-token"}))
    original = "fixture-source-token fixture-child-token fixture-header-token"
    masked = "[REDACTED] [REDACTED] [REDACTED]"
    for key in ("fixture-first-key", "fixture-replacement-key"):
        svc.settings.update({"llm": {"api_key": key}})
        tools = [{"type": "function", "function": {"name": "fixture", "description": original}}]
        asyncio.run(svc.model.chat([{"role": "user", "content": original + " " + key}], tools))
        messages, sent_tools = captured[-1]
        assert messages[0]["content"] == masked + " [REDACTED]"
        assert sent_tools[0]["function"]["description"] == masked and tools[0]["function"]["description"] == original
    assert Library(svc.library.path.parent).redact(original) == masked


@pytest.mark.parametrize("mode", ["ask", "auto", "full"])
def test_only_full_access_execution_agents_receive_host_tools(services, mode):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("主机工具目录", "web", "2d")["id"]
    role = Role("tester", "测试", "测试", "", ["write_file"])
    ctx = ToolContext(svc, pid, role=role.id, permission_mode=mode)
    agent = Agent(role, svc.model, registry, ctx, system="测试")
    assert set(HOST_TOOLS).issubset(agent.allowed_tools) is (mode == "full")


def test_full_access_does_not_give_the_producer_host_mutation_tools(services):
    svc = services(lambda *_: None)
    pid = svc.storage.create_project("规划权限", "web", "2d")["id"]
    role = Role("producer", "制作人", "规划", "", ["submit_plan"])
    ctx = ToolContext(svc, pid, role=role.id, permission_mode="full")
    agent = Agent(role, svc.model, registry, ctx, system="规划")
    assert not set(HOST_TOOLS).intersection(agent.allowed_tools)
