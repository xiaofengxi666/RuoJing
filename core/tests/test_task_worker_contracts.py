import asyncio
from types import SimpleNamespace

import pytest

from ruojing.runtime.agent import AgentResult
from ruojing.runtime.budget import RunBudgetPause
from ruojing.runtime.task_worker import TaskResult, TaskSpec, TaskWorker


TASK = dict(id="build", role="engineer", title="实现工程", instructions="完成功能",
            depends_on=["design"], required_artifacts=["src/main.js"])


def test_task_spec_validates_and_freezes_scheduling_inputs():
    spec = TaskSpec.from_mapping(TASK)
    assert spec.id == "build" and spec.role == "engineer"
    assert spec.depends_on == ("design",) and spec.required_artifacts == ("src/main.js",)
    with pytest.raises(ValueError, match="depends_on"):
        TaskSpec.from_mapping({**TASK, "depends_on": ["design", 1]})


def test_task_worker_returns_structured_agent_result(monkeypatch):
    agent_result = AgentResult("done", artifacts=["src/main.js"], steps=3, status="completed",
                               termination_reason="stop_tool")

    class StubAgent:
        def __init__(self, role, model, tools, ctx, **kwargs):
            assert role.id == "engineer" and kwargs["max_steps"] == 6

        async def run(self, prompt):
            assert prompt == "task brief"
            return agent_result

    monkeypatch.setattr("ruojing.runtime.task_worker.Agent", StubAgent)
    context = SimpleNamespace(state={"file_changes": [{"path": "src/main.js"}],
                                     "engine_checks": {"run": {"ok": True}},
                                     "qa": {"passed": True}})
    worker = TaskWorker(model=object(), tools=object())
    result = asyncio.run(worker.execute(TaskSpec.from_mapping(TASK), SimpleNamespace(id="engineer"), context,
        system="system", prompt="task brief", max_steps=6))
    assert isinstance(result, TaskResult)
    assert result.status == "completed" and result.result == "done"
    assert result.changes == [{"path": "src/main.js"}]
    assert result.task_fields()["qa"] == {"passed": True}
    assert result.task_fields()["engine_checks"]["run"]["ok"]


def test_worker_attaches_partial_result_to_budget_pause(monkeypatch):
    class PausedAgent:
        result = AgentResult("partial", artifacts=["src/main.js"], steps=2)

        def __init__(self, *args, **kwargs):
            pass

        async def run(self, prompt):
            raise RunBudgetPause({"used": 10, "limit": 10})

    monkeypatch.setattr("ruojing.runtime.task_worker.Agent", PausedAgent)
    context = SimpleNamespace(state={"file_changes": [{"path": "src/main.js"}]})
    worker = TaskWorker(model=object(), tools=object())
    with pytest.raises(RunBudgetPause) as paused:
        asyncio.run(worker.execute(TaskSpec.from_mapping(TASK), SimpleNamespace(id="engineer"), context,
            system="system", prompt="task brief", max_steps=6))
    assert paused.value.task_result.status == "incomplete"
    assert paused.value.task_result.steps == 2
    assert paused.value.task_result.changes == [{"path": "src/main.js"}]
