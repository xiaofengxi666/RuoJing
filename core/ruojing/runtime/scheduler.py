"""Dependency-aware concurrent task execution: ready tasks fill a bounded number of slots, those unlocking
the most downstream work first and then the longest-running, and a slot refills as soon as any expert
finishes; tasks downstream of a failure are skipped instead of guessing."""
import asyncio
from typing import Awaitable, Callable

from .rollout import JournalError, RecoveryRequired
from .budget import RunBudgetPause

TERMINAL = {"completed", "incomplete", "failed", "cancelled", "skipped"}


def optional_skip(task: dict) -> bool:
    """Only an explicit, preflighted optional capability skip unlocks dependents."""
    return (task.get("status") == "skipped" and task.get("optional") is True
            and task.get("termination_reason") == "capability_unavailable"
            and bool(task.get("requires_capabilities")) and bool(task.get("fallback")))


def dependency_satisfied(task: dict) -> bool:
    return task["status"] == "completed" or optional_skip(task)


class PlanError(ValueError):
    pass


def check_graph(tasks: list[dict]) -> None:
    ids = [t["id"] for t in tasks]
    if len(set(ids)) != len(ids):
        raise PlanError("任务 id 重复")
    known = set(ids)
    for task in tasks:
        missing = [d for d in task.get("depends_on", []) if d not in known]
        if missing:
            raise PlanError(f"任务 {task['id']} 依赖了不存在的任务：{', '.join(missing)}")
    state: dict[str, int] = {}
    graph = {t["id"]: t.get("depends_on", []) for t in tasks}

    def visit(node: str, trail: list[str]):
        if state.get(node) == 1:
            raise PlanError("任务依赖存在环：" + " → ".join(trail + [node]))
        if state.get(node) == 2:
            return
        state[node] = 1
        for dep in graph[node]:
            visit(dep, trail + [node])
        state[node] = 2

    for node in graph:
        visit(node, [])


def _downstream_counts(tasks: list[dict]) -> dict[str, int]:
    """Count transitive dependents so tasks unlocking more downstream work take free slots first."""
    dependents: dict[str, list[str]] = {t["id"]: [] for t in tasks}
    for task in tasks:
        for dep in task.get("depends_on", []):
            dependents[dep].append(task["id"])
    memo: dict[str, set[str]] = {}

    def reach(node: str) -> set[str]:
        if node not in memo:
            seen = set(dependents[node])
            for child in dependents[node]:
                seen |= reach(child)
            memo[node] = seen
        return memo[node]

    return {node: len(reach(node)) for node in dependents}


async def execute(tasks: list[dict], worker: Callable[[dict], Awaitable[None]], *, limit: int,
                  on_change: Callable[[dict], None] = lambda task: None,
                  preserve_on_cancel: bool = False, duration: Callable[[dict], int] = lambda task: 0) -> None:
    """Run each task after completed dependencies or explicit optional capability skips.
    `duration` ranks expected run time: among ready tasks unlocking equal work, longer ones start first."""
    check_graph(tasks)
    by_id = {t["id"]: t for t in tasks}
    order = {t["id"]: idx for idx, t in enumerate(tasks)}
    downstream = _downstream_counts(tasks)
    expected = {t["id"]: duration(t) for t in tasks}
    max_slots = max(1, limit)
    running: dict[asyncio.Task, dict] = {}
    budget_pause = None
    try:
        while True:
            skipped = False
            ready: list[dict] = []
            for task in tasks:
                if budget_pause:
                    break
                if task["status"] != "pending":
                    continue
                deps = [by_id[d] for d in task.get("depends_on", [])]
                if any(d["status"] in TERMINAL and not dependency_satisfied(d) for d in deps):
                    task["status"] = "skipped"
                    task["error"] = "上游任务未成功：" + ", ".join(d["id"] for d in deps if not dependency_satisfied(d))
                    on_change(task)
                    skipped = True
                elif all(dependency_satisfied(d) for d in deps):
                    ready.append(task)
            ready.sort(key=lambda t: (-downstream[t["id"]], -expected[t["id"]], order[t["id"]]))
            for task in ready[:max_slots - len(running)]:
                task["status"] = "running"
                on_change(task)
                running[asyncio.create_task(worker(task), name=task["id"])] = task
            if not running:
                if budget_pause:
                    raise budget_pause
                if all(t["status"] in TERMINAL for t in tasks):
                    return
                if skipped:
                    # Plans need not be topologically sorted; propagate skips to a fixed point.
                    continue
                # Pending tasks remain only when limit blocks them, which cannot happen with nothing running.
                raise PlanError("调度停滞：存在无法满足的依赖")
            done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for future in done:
                task = running.pop(future)
                if future.cancelled():
                    task["status"] = "cancelled"
                    on_change(task)
                elif future.exception() is not None:
                    if isinstance(future.exception(), RunBudgetPause):
                        task["status"] = "pending"
                        task["finished_at"] = None
                        budget_pause = future.exception()
                        on_change(task)
                        continue
                    if isinstance(future.exception(), (JournalError, RecoveryRequired)):
                        task["status"] = "pending"
                        raise future.exception()
                    task["status"] = "failed"
                    task["error"] = f"{type(future.exception()).__name__}: {future.exception()}"
                    on_change(task)
                elif task["status"] not in TERMINAL:
                    task["status"] = "incomplete"
                    task["error"] = "执行器已结束，但未提交明确的完成状态"
                    task["termination_reason"] = "missing_outcome"
                    on_change(task)
    except BaseException as error:
        for future, task in running.items():
            future.cancel()
        await asyncio.gather(*running, return_exceptions=True)
        for task in tasks:
            if task["status"] in {"pending", "running"}:
                task["status"] = ("pending" if preserve_on_cancel or isinstance(error, (JournalError, RecoveryRequired))
                                  else "cancelled")
                on_change(task)
        raise
