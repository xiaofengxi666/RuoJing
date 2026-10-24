import asyncio

import pytest
from conftest import call, reply, tool_results

from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import RecoveryRequired, restore_state, saved_state
from ruojing.runtime.tools import ToolContext, registry
from ruojing.task_changes import read_changes


def test_tool_context_collects_and_dedupes_file_changes(services):
    svc = services(lambda messages, tools: None)
    project = svc.storage.create_project("变更", "web", "2d")
    ctx = ToolContext(svc, project["id"], task_id="task_1")

    ctx.emit("file.changed", {"path": "src/a.js", "size": 10})
    ctx.emit("file.changed", {"path": "src/a.js", "size": 20})
    ctx.emit("file.changed", {"path": "src/b.js", "deleted": True})

    assert ctx.state["file_changes"] == [
        {"path": "src/a.js", "deleted": False, "size": 20, "edits": 2},
        {"path": "src/b.js", "deleted": True, "size": 0, "edits": 1},
    ]

    restored = ToolContext(svc, project["id"], task_id="task_2")
    restore_state(restored, saved_state(ctx))
    assert restored.state["file_changes"] == ctx.state["file_changes"]
    assert restored.state["file_changes"] is not ctx.state["file_changes"]


def test_replay_restores_changes_from_a_completed_write_before_a_question(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="note.txt", content="hello"),
                         call("ask_user", question="继续吗？"))
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("变更恢复", "web", "2d")
    role = svc.roles["web_engineer"]
    agent = Agent(role, svc.model, registry,
                  ToolContext(svc, project["id"], run_id="run_change_replay", task_id="t1", role=role.id),
                  system="sys")
    with pytest.raises(RecoveryRequired):
        asyncio.run(agent.run("写文件并提问"))

    ask = next(item for item in agent.journal.pending(registry) if item["tool"] == "ask_user")
    agent.journal.resolve(ask["key"], "answer", "好")
    resumed_ctx = ToolContext(svc, project["id"], run_id="run_change_replay", task_id="t1", role=role.id)
    result = asyncio.run(Agent(role, svc.model, registry, resumed_ctx, system="sys").run("写文件并提问"))

    assert result.status == "completed"
    assert resumed_ctx.state["file_changes"] == [
        {"path": "note.txt", "deleted": False, "size": 5, "edits": 1}]
    changes = read_changes(svc.storage, project["id"], "run_change_replay", "t1")["changes"]
    assert len(changes) == 1 and changes[0]["status"] == "added"
    assert "+hello\n" in changes[0]["diff"]
