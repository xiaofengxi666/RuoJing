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


def test_hunk_attribution_distinguishes_agent_and_external_edits():
    from ruojing.task_changes import (attribute_file_hunks, make_change, parse_diff_hunks,
                                      summarize_hunk_attribution)

    baseline = "const speed = 1;\nconst jump = 5;\nconst gravity = 9;\n"
    after_agent = "const speed = 2;\nconst jump = 5;\nconst gravity = 9;\n"
    rec = {
        **make_change("src/config.js", baseline.encode(), after_agent.encode()),
        "index": 1, "task_id": "t1", "role": "web_engineer", "tool": "edit_file",
    }
    parsed = parse_diff_hunks(rec["diff"])
    assert len(parsed) == 1 and parsed[0]["added"] == ["const speed = 2;"]

    # User manually tweaks gravity after the agent updated speed.
    current = "const speed = 2;\nconst jump = 5;\nconst gravity = 12;\n"
    hunks = attribute_file_hunks(baseline, current, [rec])
    assert len(hunks) == 2
    assert hunks[0]["source"] == "agent" and hunks[0]["role"] == "web_engineer" and hunks[0]["change_index"] == 1
    assert hunks[1]["source"] == "external_on_agent_file" and "role" not in hunks[1]

    summary = summarize_hunk_attribution(hunks)
    assert summary == {
        "total_hunks": 2, "agent_hunks": 1, "external_hunks": 1,
        "agent_lines_added": 1, "external_lines_added": 1, "by_role": {"web_engineer": 1},
    }

    # Untouched file modified externally is attributed as pure external.
    ext = attribute_file_hunks(baseline, after_agent, [])
    assert len(ext) == 1 and ext[0]["source"] == "external"

