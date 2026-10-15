"""Authenticated workspace operations, shared by web, CLI and bridge adapters."""
from fastapi import APIRouter, HTTPException, Query, Request

from .always_on import ScheduleInput, SchedulePatch
from pydantic import BaseModel, ConfigDict, Field

from .library_api import mutate
from .skill_distill import distill
from .submissions import Submission
from .usage import UsageLedger
from .workspaces import WorkspaceSkillInput, WorkspaceUpdate

router = APIRouter(prefix="/api/projects/{pid}", tags=["workspace"])


@router.get("/workspace")
async def workspace(request: Request, pid: str):
    svc = request.app.state.services
    data = mutate(lambda: svc.workspaces.get(pid))
    scheduler = request.app.state.always_on
    return dict(data, scheduler=dict(running=scheduler.worker is not None, error=scheduler.last_error))


@router.put("/workspace")
async def update_workspace(request: Request, pid: str, body: WorkspaceUpdate):
    return mutate(lambda: request.app.state.services.workspaces.update(pid, body))


@router.post("/workspace/skills", status_code=201)
async def add_skill(request: Request, pid: str, body: WorkspaceSkillInput):
    return mutate(lambda: request.app.state.services.workspaces.save_skill(pid, body))


@router.put("/workspace/skills/{identity}")
async def edit_skill(request: Request, pid: str, identity: str, body: WorkspaceSkillInput):
    return mutate(lambda: request.app.state.services.workspaces.save_skill(pid, body, identity))


class DistillInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    run_id: str = Field(min_length=5, max_length=80)


@router.post("/workspace/skills/distill")
async def distill_skill(request: Request, pid: str, body: DistillInput):
    svc = request.app.state.services
    mutate(lambda: svc.storage.get_project(pid))
    try:
        return await distill(svc, UsageLedger(svc.storage), pid, body.run_id)
    except KeyError:
        raise HTTPException(404, "运行不存在") from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/usage")
async def usage(request: Request, pid: str, limit: int = Query(50, ge=1, le=200)):
    svc = request.app.state.services
    return mutate(lambda: UsageLedger(svc.storage).summary(pid, limit=limit))


@router.delete("/workspace/skills/{identity}")
async def delete_skill(request: Request, pid: str, identity: str, version: int = Query(ge=1)):
    mutate(lambda: request.app.state.services.workspaces.delete_skill(pid, identity, version))
    return {"ok": True}


@router.get("/schedules")
async def schedules(request: Request, pid: str):
    return mutate(lambda: request.app.state.always_on.list(pid))


@router.post("/schedules", status_code=201)
async def create_schedule(request: Request, pid: str, body: ScheduleInput):
    return mutate(lambda: request.app.state.always_on.create(pid, body))


@router.patch("/schedules/{identity}")
async def patch_schedule(request: Request, pid: str, identity: str, body: SchedulePatch):
    return mutate(lambda: request.app.state.always_on.patch(pid, identity, body))


@router.delete("/schedules/{identity}")
async def delete_schedule(request: Request, pid: str, identity: str, version: int = Query(ge=1)):
    mutate(lambda: request.app.state.always_on.delete(pid, identity, version))
    return {"ok": True}


@router.get("/reports")
async def reports(request: Request, pid: str):
    scheduler = request.app.state.always_on
    items = mutate(lambda: scheduler.reports.list(pid))
    return {"directory": str(scheduler.reports.root(pid)), "items": list(reversed(items))}


@router.get("/reports/{name}")
async def report(request: Request, pid: str, name: str):
    try:
        return mutate(lambda: request.app.state.always_on.reports.read(pid, name))
    except HTTPException as error:
        if error.status_code == 404:
            raise HTTPException(404, "汇报不存在") from None
        raise


@router.post("/messages")
async def im_message(request: Request, pid: str, body: Submission):
    # The trusted IM bridge authenticates senders and supplies a stable message id.
    # It uses the creator credential; this is never an unauthenticated public webhook.
    if not body.request_id:
        raise HTTPException(422, "IM 消息必须包含稳定的 request_id")
    return mutate(lambda: request.app.state.team.gateway.submit(pid, body, channel="im", request_id=body.request_id))
