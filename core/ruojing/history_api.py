"""Creator-authenticated project history. Restores preserve a backup and use compare-and-swap."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .history import HistoryError
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError

router = APIRouter(prefix="/api/projects/{pid}", tags=["history"])


def storage(request, pid):
    store = request.app.state.services.storage
    try:
        store.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    return store


@router.get("/versions")
async def versions(request: Request, pid: str):
    store = storage(request, pid)
    try:
        return {"versions": store.history.list(pid), "current_revision": store.game_revision(pid)}
    except HistoryError as error:
        raise HTTPException(409, str(error)) from None


@router.get("/versions/{vid}")
async def version(request: Request, pid: str, vid: str):
    store = storage(request, pid)
    try:
        return store.history.diff(pid, vid)
    except KeyError:
        raise HTTPException(404, "版本不存在") from None
    except HistoryError as error:
        raise HTTPException(409, str(error)) from None


class RestoreIn(BaseModel):
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.get("/memories")
async def memories(request: Request, pid: str):
    store = storage(request, pid)
    return {"enabled": request.app.state.services.settings.get("memory.enabled", True), "items": store.memory.list(pid)}


class MemoryIn(BaseModel):
    enabled: bool


@router.patch("/memories/{mid}")
async def edit_memory(request: Request, pid: str, mid: str, body: MemoryIn):
    store = storage(request, pid)
    try:
        item = store.memory.toggle(pid, mid, body.enabled)
        request.app.state.services.bus.publish("project.memory", pid, {})
        return item
    except KeyError:
        raise HTTPException(404, "项目记忆不存在") from None


@router.post("/versions/{vid}/restore")
async def restore(request: Request, pid: str, vid: str, body: RestoreIn):
    store = storage(request, pid)
    # An interrupted run still owns checkpoints for this source; require ending it first.
    if any(r["status"] in {"queued", "planning", "running", "interrupted"} for r in store.list_runs(pid)):
        raise HTTPException(409, "请先结束或取消本项目的运行，再恢复工程版本")
    lease = None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        result = store.history.restore(pid, vid, body.expected_revision)
        store.update_project(pid, history_error="")
        services = request.app.state.services
        project = services.refresh_preview(pid)
        services.console.pop(pid, None)
        services.bus.publish("project.restored", pid, result)
        services.bus.publish("project.updated", pid, project)
        return result
    except KeyError:
        raise HTTPException(404, "版本不存在") from None
    except (FileConflictError, HistoryError, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except OSError as error:
        raise HTTPException(409, "恢复尚未完成，已保留恢复前备份；请检查工程目录的访问权限后重试") from error
    finally:
        if lease:
            lease.close()
