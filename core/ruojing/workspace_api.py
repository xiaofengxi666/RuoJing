"""Authenticated workspace operations, shared by web, CLI and bridge adapters."""
from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from .always_on import ScheduleInput, SchedulePatch
from .library_api import SkillRestore, mutate
from .project_doctor import DoctorScope, DoctorTask, project_doctor
from .skill_distill import distill
from .skilldev import CandidateAction, CandidateInput, EvaluationInput
from .submissions import Submission
from .usage import UsageLedger
from .workspaces import WorkspaceSkillInput, WorkspaceUpdate

router = APIRouter(prefix="/api/projects/{pid}", tags=["workspace"])


@router.get("/doctor")
async def doctor(request: Request, pid: str, task: DoctorTask = "auto", scope: DoctorScope = "expert",
                 role: str | None = Query(None, max_length=80), team_id: str | None = Query(None, max_length=80)):
    svc = request.app.state.services
    try:
        project = svc.storage.get_project(pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    try:
        return await project_doctor(svc, project, task, scope, role=role or None, team_id=team_id or None)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.get("/workspace")
async def workspace(request: Request, pid: str):
    svc = request.app.state.services
    data = mutate(lambda: svc.workspaces.get(pid))
    data.pop("skill_versions", None)
    data.pop("skill_candidates", None)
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


@router.get("/workspace/skills/{identity}/versions")
def skill_versions(request: Request, pid: str, identity: str):
    return mutate(lambda: request.app.state.services.workspaces.skill_versions(pid, identity))


@router.post("/workspace/skills/{identity}/restore")
def restore_skill(request: Request, pid: str, identity: str, body: SkillRestore):
    return mutate(lambda: request.app.state.services.workspaces.restore_skill(pid, identity, body.version, body.expected_version))


@router.get("/workspace/skill-candidates")
def skill_candidates(request: Request, pid: str):
    return mutate(lambda: request.app.state.services.skilldev.list(pid))


@router.get("/workspace/failure-patterns")
def failure_patterns(request: Request, pid: str):
    from .failure_patterns import analyze
    return mutate(lambda: analyze(request.app.state.services.storage, pid))


class FailureCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.post("/workspace/failure-patterns/{identity}/candidate", status_code=201)
def failure_candidate(request: Request, pid: str, identity: str, body: FailureCandidateInput):
    return mutate(lambda: request.app.state.services.skilldev.create_from_failure(pid, identity, body.expected_digest))


@router.post("/workspace/skill-candidates", status_code=201)
def create_candidate(request: Request, pid: str, body: CandidateInput):
    return mutate(lambda: request.app.state.services.skilldev.create(pid, body))


@router.post("/workspace/skill-candidates/{cid}/evaluate", status_code=202)
async def evaluate_candidate(request: Request, pid: str, cid: str, body: EvaluationInput):
    from .runtime.rollout import RecoveryRequired
    try:
        return mutate(lambda: request.app.state.services.skilldev.start(pid, cid, body))
    except RecoveryRequired as error:
        raise HTTPException(409, str(error)) from None


@router.get("/workspace/skill-candidates/{cid}/report")
def candidate_report(request: Request, pid: str, cid: str):
    return mutate(lambda: request.app.state.services.skilldev.report(pid, cid))


@router.post("/workspace/skill-candidates/{cid}/publish")
def publish_candidate(request: Request, pid: str, cid: str, body: CandidateAction):
    return mutate(lambda: request.app.state.services.skilldev.publish(pid, cid, body.expected_version))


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
    return {"directory": str(scheduler.reports.root(pid)), "items": list(reversed(items)),
            "pending": mutate(lambda: scheduler.report_outbox.summary(pid))}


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
