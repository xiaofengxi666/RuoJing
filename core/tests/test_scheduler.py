import asyncio
import time

import pytest

from ruojing.runtime.scheduler import PlanError, check_graph, execute


def task(task_id, *deps):
    return {"id": task_id, "depends_on": list(deps), "status": "pending", "error": ""}


def test_independent_tasks_run_concurrently():
    tasks = [task("a"), task("b"), task("c", "a", "b")]
    started = {}

    async def worker(t):
        started[t["id"]] = time.perf_counter()
        await asyncio.sleep(0.2)
        t["status"] = "completed"

    begin = time.perf_counter()
    asyncio.run(execute(tasks, worker, limit=4))
    assert abs(started["a"] - started["b"]) < 0.1
    assert started["c"] - begin >= 0.2
    assert time.perf_counter() - begin < 0.55
    assert all(t["status"] == "completed" for t in tasks)


def test_limit_bounds_parallelism():
    tasks = [task(f"t{i}") for i in range(6)]
    running, peak = 0, 0

    async def worker(t):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1
        t["status"] = "completed"

    asyncio.run(execute(tasks, worker, limit=2))
    assert peak == 2


def test_failure_skips_dependents():
    tasks = [task("a"), task("b", "a"), task("c", "b"), task("d")]

    async def worker(t):
        if t["id"] == "a":
            raise RuntimeError("boom")
        t["status"] = "completed"

    asyncio.run(execute(tasks, worker, limit=4))
    assert [t["status"] for t in tasks] == ["failed", "skipped", "skipped", "completed"]
    assert "boom" in tasks[0]["error"]


def test_incomplete_skips_dependents_even_in_reverse_plan_order():
    tasks = [task("c", "b"), task("b", "a"), task("a"), task("independent")]
    started = []

    async def worker(t):
        started.append(t["id"])
        t["status"] = "incomplete" if t["id"] == "a" else "completed"

    asyncio.run(execute(tasks, worker, limit=4))
    assert set(started) == {"a", "independent"}
    assert [t["status"] for t in tasks] == ["skipped", "skipped", "incomplete", "completed"]


def test_return_without_an_outcome_cannot_leave_running_task():
    tasks = [task("a"), task("b", "a")]

    async def worker(t):
        return

    asyncio.run(execute(tasks, worker, limit=2))
    assert [t["status"] for t in tasks] == ["incomplete", "skipped"]
    assert tasks[0]["termination_reason"] == "missing_outcome"


def test_worker_exception_overrides_premature_success():
    tasks = [task("a"), task("b", "a")]

    async def worker(t):
        t["status"] = "completed"
        raise RuntimeError("failed while finishing")

    asyncio.run(execute(tasks, worker, limit=2))
    assert [t["status"] for t in tasks] == ["failed", "skipped"]
    assert "failed while finishing" in tasks[0]["error"]


def test_cycles_and_unknown_dependencies_are_rejected():
    with pytest.raises(PlanError, match="环"):
        check_graph([task("a", "b"), task("b", "a")])
    with pytest.raises(PlanError, match="不存在"):
        check_graph([task("a", "zzz")])


def test_cancel_marks_unfinished_tasks():
    tasks = [task("a"), task("b", "a")]

    async def worker(t):
        await asyncio.sleep(10)

    async def main():
        runner = asyncio.create_task(execute(tasks, worker, limit=2))
        await asyncio.sleep(0.05)
        runner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await runner

    asyncio.run(main())
    assert [t["status"] for t in tasks] == ["cancelled", "cancelled"]
