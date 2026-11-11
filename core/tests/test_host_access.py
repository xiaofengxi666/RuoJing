import asyncio
import json
import shlex
import subprocess
import sys

import pytest

from ruojing.runtime.agent import Agent
from ruojing.runtime.permissions import HOST_TOOLS
from ruojing.runtime.roles import Role
from ruojing.runtime.tools import ToolContext, registry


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
