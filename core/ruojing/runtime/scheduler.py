"""Dependency-aware concurrent task execution: ready tasks fill a bounded number of slots, those unlocking
the most downstream work first and then the longest-running, and a slot refills as soon as any expert
finishes; tasks downstream of a failure are skipped instead of guessing."""
import asyncio
from typing import Awaitable, Callable, Literal

from .rollout import JournalError, RecoveryRequired, TaskQuestion

TERMINAL = {"completed", "incomplete", "failed", "cancelled", "skipped"}


def optional_skip(task: dict) -> bool:
    """Only an explicit, preflighted optional capability skip unlocks dependents."""
    return (task.get("status") == "skipped" and task.get("optional") is True
            and task.get("termination_reason") == "capability_unavailable"
            and bool(task.get("requires_capabilities")) and bool(task.get("fallback")))


def dependency_satisfied(task: dict) -> bool:
    # Build work stopped by the verification reserve still hands its partial result to QA and playtests;
    # the task stays incomplete, so delivery is not granted.
    return (task["status"] == "completed" or optional_skip(task)
            or (task["status"] == "incomplete" and task.get("termination_reason") == "build_budget"))


def dependency_state(task: dict, by_id: dict[str, dict]) -> Literal["ready", "waiting", "blocked"]:
    """A terminal failure propagates even if another prerequisite is still pending."""
    state = "ready"
    for key in task.get("depends_on", ()):
        parent = by_id[key]
        if not dependency_satisfied(parent):
            if parent["status"] in TERMINAL:
                return "blocked"
            state = "waiting"
    return state


def can_advance(tasks: list[dict]) -> bool:
    """At restart the scheduler can either run a ready task or propagate a skip."""
    by_id = {task["id"]: task for task in tasks}
    return any(task["status"] == "pending" and dependency_state(task, by_id) != "waiting" for task in tasks)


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


def task_ancestors(tasks: list[dict]) -> dict[str, set[str]]:
    """Transitive dependencies inside an already validated plan (a replan may reference earlier tasks)."""
    dependencies = {task["id"]: task.get("depends_on", []) for task in tasks}
    memo: dict[str, set[str]] = {}

    def ancestors(node: str) -> set[str]:
        if node not in memo:
            seen = set(dependencies[node])
            for parent in dependencies[node]:
                if parent in dependencies:
                    seen.update(ancestors(parent))
            memo[node] = seen
        return memo[node]

    return {node: ancestors(node) for node in dependencies}


async def execute(tasks: list[dict], worker: Callable[[dict], Awaitable[None]], *, limit: int,
                  on_change: Callable[[dict], None] = lambda task: None,
                  preserve_on_cancel: bool = False, duration: Callable[[dict], int] = lambda task: 0,
                  on_pause: Callable[[BaseException], None] = lambda error: None,
                  pending_pause: Callable[[], RecoveryRequired | None] = lambda: None,
                  wakeup: asyncio.Event | None = None) -> None:
    """Run each task after completed dependencies or explicit optional capability skips.
    `duration` ranks expected run time: among ready tasks unlocking equal work, longer ones start first.
    `on_pause` 在第一个任务需要用户决定或外部条件恢复时调用一次：此后不再派发新任务，
    已在执行的任务不被取消，由调用方通知它们在安全边界停下，全部停下后再抛出该暂停。
    `pending_pause` 接收工作任务排空后台操作前发出的暂停，防止等待期间派发新任务。"""
    check_graph(tasks)
    by_id = {t["id"]: t for t in tasks}
    order = {t["id"]: idx for idx, t in enumerate(tasks)}
    downstream = dict.fromkeys(by_id, 0)
    for parents in task_ancestors(tasks).values():
        for parent in parents:
            downstream[parent] += 1
    expected = {t["id"]: duration(t) for t in tasks}
    max_slots = max(1, limit)
    running: dict[asyncio.Task, dict] = {}
    pause = None
    notified = None
    try:
        while True:
            if wakeup is not None:
                wakeup.clear()
            if pause is None and (requested := pending_pause()) is not None:
                pause = requested
                on_pause(pause)
            skipped = False
            ready: list[dict] = []
            in_flight = {task["id"] for task in running.values()}
            for task in tasks:
                if pause:
                    break
                if task["status"] != "pending" or task["id"] in in_flight:
                    continue
                if in_flight.intersection(task.get("depends_on", [])):
                    continue
                state = dependency_state(task, by_id)
                if state == "blocked":
                    task["status"] = "skipped"
                    failed = (key for key in task["depends_on"] if not dependency_satisfied(by_id[key]))
                    task["error"] = "上游任务未成功：" + ", ".join(failed)
                    on_change(task)
                    skipped = True
                elif state == "ready":
                    ready.append(task)
            ready.sort(key=lambda t: (-downstream[t["id"]], -expected[t["id"]], order[t["id"]]))
            for task in ready[:max_slots - len(running)]:
                task["status"] = "running"
                on_change(task)
                running[asyncio.create_task(worker(task), name=task["id"])] = task
            if not running:
                if pause:
                    raise pause
                if all(t["status"] in TERMINAL for t in tasks):
                    return
                if skipped:
                    # Plans need not be topologically sorted; propagate skips to a fixed point.
                    continue
                if any(t["status"] == "waiting_for_user" for t in tasks):
                    raise TaskQuestion("其余可执行分支已结束，等待用户回答任务问题。")
                # Pending tasks remain only when limit blocks them, which cannot happen with nothing running.
                raise PlanError("调度停滞：存在无法满足的依赖")
            watched = set(running)
            if wakeup is not None and not pause and any(t["status"] == "waiting_for_user" for t in tasks):
                notified = asyncio.create_task(wakeup.wait())
                watched.add(notified)
            done, _ = await asyncio.wait(watched, return_when=asyncio.FIRST_COMPLETED)
            if notified is not None:
                done.discard(notified)
                notified.cancel()
                notified = None
            for future in done:
                task = running.pop(future)
                if future.cancelled():
                    task["status"] = "cancelled"
                    on_change(task)
                elif future.exception() is not None:
                    if isinstance(future.exception(), JournalError):
                        # 执行记录不可信时不能让其他任务继续写入。
                        task["status"] = "pending"
                        raise future.exception()
                    if isinstance(future.exception(), RecoveryRequired):
                        if isinstance(future.exception(), TaskQuestion):
                            task.update(status="waiting_for_user", finished_at=None, waiting_calls=future.exception().pending)
                            on_change(task)
                            continue
                        # 审批、提问、预算或限流暂停：取消并行任务会白费它们在途的模型请求，
                        # 非幂等工具还会留下待核对的调用。先记下第一个暂停，等其余任务停稳。
                        task["status"] = "pending"
                        task["finished_at"] = None
                        on_change(task)
                        if pause is None:
                            pause = pending_pause() or future.exception()
                            on_pause(pause)
                        continue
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
    finally:
        if notified is not None:
            notified.cancel()
