"""Project-local experience goal controls. Only an explicit replay opens a browser."""
from fastapi import APIRouter, HTTPException, Request
from starlette.concurrency import run_in_threadpool

from .experience_goals import ExperienceProgress, GoalSnapshot, UpdateExperienceGoal, change_goal, goal_progress
from .history_api import storage
from .library import LibraryConflict
from .project_baselines import replay_project_baselines
from .runtime.rollout import RecoveryRequired, RunLease

router = APIRouter(prefix="/api/projects/{pid}/experience-goal", tags=["iterations"])
_CONFLICT = (LibraryConflict, RecoveryRequired, OSError, ValueError)


@router.get("")
def progress(request: Request, pid: str) -> ExperienceProgress:
    store = storage(request, pid)
    try:
        return goal_progress(store, pid)
    except _CONFLICT as error:
        raise HTTPException(409, str(error)) from None


def _save(request, pid, body):
    store = storage(request, pid)
    lease = None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        change_goal(store, pid, body)
    except _CONFLICT as error:
        raise HTTPException(409, str(error)) from None
    finally:
        if lease:
            lease.close()
    request.app.state.services.bus.publish("project.iteration", pid, {})
    return progress(request, pid)


@router.put("")
def set_goal(request: Request, pid: str, body: UpdateExperienceGoal) -> ExperienceProgress:
    return _save(request, pid, body)


@router.post("/archive")
def archive(request: Request, pid: str, body: GoalSnapshot) -> ExperienceProgress:
    return _save(request, pid, body)


@router.post("/replay")
async def replay(request: Request, pid: str, body: GoalSnapshot) -> ExperienceProgress:
    storage(request, pid)
    try:
        await replay_project_baselines(request.app.state.services, pid, body.expected_revision, goal_snapshot=body)
    except _CONFLICT as error:
        raise HTTPException(409, str(error)) from None
    return await run_in_threadpool(progress, request, pid)
