"""Reviewed wire contracts; update explicitly, then inspect the snapshot diff.

PowerShell: $env:RUOJING_UPDATE_SNAPSHOTS='1'; python -m pytest tests/test_runtime_snapshots.py
Remove the variable afterwards. Normal test runs never create or update baselines.
"""
import asyncio
import json
import os
from pathlib import Path

from conftest import call, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry

SNAPSHOTS = Path(__file__).with_name("snapshots")


def assert_snapshot(name, value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    text = text.rstrip() + "\n"
    path = SNAPSHOTS / name
    if os.environ.get("RUOJING_UPDATE_SNAPSHOTS") == "1":
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    assert path.exists(), f"Missing reviewed baseline: {path}"
    assert text == path.read_text("utf-8"), f"Review protocol changes before updating {path.name}"


def test_web_engineer_system_prompt_snapshot(services):
    svc = services(lambda messages, tools: reply("unused"))
    project = svc.storage.create_project("快照工程", "web", "2d")
    assert_snapshot("web_engineer_system.md", Team(svc)._system(svc.roles["web_engineer"], project))


def test_runtime_tool_schema_snapshot(services):
    services(lambda messages, tools: reply("unused"))
    names = ["read_file", "write_file", "edit_file", "patch_files", "ask_user", "view_image", "mcp_call_tool",
             "bundle_web_game", "play_game"]
    specs = registry.specs(names)
    assert len(specs) == len(names)
    assert_snapshot("runtime_tool_schemas.json", specs)


def test_write_read_events_and_messages_snapshot(services, monkeypatch):
    from ruojing import events
    monkeypatch.setattr(events, "now", lambda: "2026-10-23T00:00:00.000+00:00")

    def script(messages, tools):
        outputs = tool_results(messages)
        if not outputs:
            return reply("写入文件", call("write_file", path="note.txt", content="可回放的内容"))
        if len(outputs) == 1:
            return reply("检查文件", call("read_file", path="note.txt"))
        return reply("文件已经写入并回读确认。")

    svc = services(script)
    project = svc.storage.create_project("事件快照", "web", "2d")
    ctx = ToolContext(svc, project["id"], run_id="run_snapshot", task_id="t1", role="web_engineer")
    agent = Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="固定测试系统提示")
    result = asyncio.run(agent.run("写文件并检查"))
    assert result.status == "completed" and not result.tool_errors

    recorded = svc.bus.history("run_snapshot")
    for event in recorded:
        event["project_id"] = "prj_snapshot"
        # Real durations are deliberately excluded; payload fields and event order
        # remain checked. No real model, browser, timer or external service is used.
        if "elapsed_ms" in event["data"]:
            event["data"]["elapsed_ms"] = 0
    assert_snapshot("write_read_events.json", recorded)
    assert_snapshot("write_read_messages.json", agent.messages)
