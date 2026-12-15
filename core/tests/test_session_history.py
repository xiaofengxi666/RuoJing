import pytest

from ruojing.runtime.context import ContextWindow
from ruojing.runtime.rollout import JournalError, SessionJournal
from ruojing.runtime.session_history import SessionHistory
from ruojing.runtime.tools import ToolContext


IDENTITY = dict(project_id="p", run_id="r", session_id="task:t", role="agent")


def history():
    return SessionHistory(ContextWindow(8000), ToolContext(None, "p"), system="system", task="task", tag_user_turns=False)


def test_failed_checkpoint_does_not_advance_history_prefix(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    transcript = history()
    transcript.checkpoint(journal, {"execution": {}})
    stale = SessionJournal.existing(journal.path)
    journal.append("model.call", {"request_id": "next"})
    transcript.messages[1]["content"] = "edited"
    transcript.messages.append({"role": "assistant", "content": "answer"})
    with pytest.raises(JournalError):
        transcript.checkpoint(stale, {"execution": {}})
    transcript.checkpoint(journal, {"execution": {}})
    assert journal.latest("checkpoint")["base"] == 1
    assert SessionJournal.existing(journal.path).snapshot()["messages"] == transcript.messages


def test_restore_preserves_checkpoint_identity_and_persists_inferred_legacy_outcome(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    message = dict(role="user", content="identical")
    call = dict(id="a", name="read_file", arguments="{}")
    journal.append("tool.completed", dict(key="1:0", call=call, ok=True, text="read", state={}))
    journal.append("checkpoint", dict(messages=[
        message, message, dict(role="assistant", tool_calls=[dict(id="a", function=dict(name="read_file"))]),
        dict(role="tool", tool_call_id="a", content="read"),
    ], summary={"goal": "build"}, checkpoint_index=1, execution={}))
    transcript = history()
    original_list = transcript.messages
    transcript.restore(journal, journal.snapshot())
    assert transcript.messages is original_list
    assert transcript.window.checkpoint is transcript.messages[1]
    assert transcript.window.summary == {"goal": "build"}
    transcript.checkpoint(journal, {"execution": {}})
    assert journal.latest("checkpoint")["checkpoint_index"] == 1
    assert journal.latest("checkpoint")["base"] == 3
    assert journal.snapshot()["tool_outcomes"][3]["status"] == "成功"


def test_restore_applies_only_post_checkpoint_usage_and_latest_completed_state(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("model.call", dict(request_id="already-accounted"))
    journal.append("checkpoint", dict(messages=[]))
    for index in (1, 0):
        journal.append("tool.completed", dict(key=f"2:{index}", state={"file_revisions": {"file": index}}))
        journal.append("model.call", dict(request_id=f"request-{index}"))
    journal = SessionJournal.existing(journal.path)
    ctx = ToolContext(None, "p")
    calls = []
    journal.restore_after_checkpoint(ctx, calls)
    assert calls == [{"request_id": "request-1"}, {"request_id": "request-0"}]
    assert ctx.state["file_revisions"] == {"file": 0}
    ctx.state.clear()
    journal.restore_batch_state(ctx, step=2, count=2)
    assert ctx.state["file_revisions"] == {"file": 0}
