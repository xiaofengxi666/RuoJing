"""Local creator UI endpoints for human feedback; no model calls or source edits."""
from fastapi import APIRouter, HTTPException, Request

from .history_api import storage
from .iteration import FeedbackIn, ensure_idle, feedback_draft, feedback_items, resolve_feedback, save_feedback
from .library import LibraryConflict
from .history import HistoryError
from .storage import FileConflictError
from .runtime.rollout import RecoveryRequired, RunLease

router = APIRouter(prefix="/api/projects/{pid}/iterations", tags=["iterations"])


@router.get("")
async def list_feedback(request: Request, pid: str):
    store = storage(request, pid)
    from .experience_goals import feedback_context
    with store._lock:
        items = feedback_items(store, pid)
        context = feedback_context(store, pid, store.game_revision(pid), items)
        return dict(current_revision=context.revision, experience_goal=context.target,
                    items=[dict(item, stale=not context.current(item)) for item in reversed(items)])


@router.post("", status_code=201)
async def add_feedback(request: Request, pid: str, body: FeedbackIn):
    store = storage(request, pid)
    lease = None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        item = save_feedback(store, pid, body)
    except (LibraryConflict, RecoveryRequired, HistoryError, FileConflictError) as error:
        raise HTTPException(409, str(error)) from None
    finally:
        if lease:
            lease.close()
    services = request.app.state.services
    warning = ""
    if services.settings.get("memory.enabled", True):
        try:
            store.memory.record_iteration(pid, item)
            services.bus.publish("project.memory", pid, {})
        except (OSError, ValueError, KeyError):
            warning = "反馈已保存，但项目记忆同步失败；可重试相同提交或从此反馈生成下一轮草稿。"
    services.bus.publish("project.iteration", pid, {"id": item["id"]})
    services.bus.publish("project.version", pid, {"id": item["version_id"]})
    return {**item, "memory_warning": warning}


@router.get("/{identity}/draft")
async def next_iteration(request: Request, pid: str, identity: str):
    store = storage(request, pid)
    try:
        ensure_idle(store, pid)
        item = resolve_feedback(store, pid, identity)
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    return dict(text=feedback_draft(item), feedback_id=item["id"])
