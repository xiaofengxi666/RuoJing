import asyncio

import pytest

from ruojing.runtime.plan_tasks import new_task, task_session_id
from ruojing.runtime.rollout import RecoveryRequired, SessionJournal, TaskQuestion
from ruojing.runtime.run_recovery import resolve_calls, restore_tasks
from ruojing.runtime.scheduler import execute


@pytest.mark.parametrize("parent,depends_on,expected", [
    (dict(status="completed"), ["build"], "completed"),
    (dict(status="incomplete", termination_reason="build_budget"), ["build"], "completed"),
    (dict(status="skipped", termination_reason="capability_unavailable", optional=True,
          requires_capabilities=["image"], fallback="use existing art"), ["build"], "completed"),
    (dict(status="skipped", optional=True), ["build"], "skipped"),
    (dict(status="failed"), ["question", "build"], "skipped"),
    (dict(status="completed"), ["question", "build"], "pending"),
])
def test_recovery_and_dispatch_agree_while_a_question_is_parked(parent, depends_on, expected):
    question = new_task("question", "artist", "title", "")
    question.update(status="running", verification_attempt=2)
    build = new_task("build", "engineer", "title", "")
    build.update(parent)
    review = new_task("review", "qa", "title", "", depends_on)
    tasks = [question, build, review]
    pending = [dict(session_id=task_session_id(question), key="1:0", scope="task")]
    reason = restore_tasks(dict(tasks=tasks, phase="tasks"), [], pending)
    assert question["status"] == "waiting_for_user" and question["waiting_calls"] == pending
    assert reason == ("等待用户回答任务问题。" if expected == "pending" else None)

    started = []

    async def worker(task):
        started.append(task["id"])
        task["status"] = "completed"

    with pytest.raises(TaskQuestion):
        asyncio.run(execute(tasks, worker, limit=1))
    assert review["status"] == expected
    assert started == (["review"] if expected == "completed" else [])


def test_invalid_second_answer_leaves_both_session_journals_untouched(tmp_path):
    journals, pending, answers = [], [], []
    for session in ("task:a", "task:b"):
        journal = SessionJournal(tmp_path, dict(project_id="p", run_id="r", session_id=session, role="artist"))
        journal.append("tool.started", dict(key="1:0", call=dict(id="ask", name="ask_user", arguments="{}")))
        journals.append(journal)
        pending.append(dict(session_id=session, key="1:0"))
        answers.append(dict(session_id=session, key="1:0", decision="answer", value="blue"))
    before = [journal.path.read_bytes() for journal in journals]
    answers[1]["value"] = " "
    with pytest.raises(RecoveryRequired, match="回答不能为空"):
        resolve_calls({}, journals, pending, answers)
    assert [journal.path.read_bytes() for journal in journals] == before


def test_unconfirmed_run_call_blocks_even_an_independent_branch():
    task = new_task("build", "engineer", "title", "")
    run = dict(tasks=[task], phase="tasks")
    reason = restore_tasks(run, [], [dict(session_id=task_session_id(task), key="1:0")])
    assert reason and "未确认" in reason
    assert task["status"] == "pending"
