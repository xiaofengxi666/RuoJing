"""Authenticated workspace operations, shared by web, CLI and bridge adapters."""
import base64
import json
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi import Path as PathParam
from pydantic import BaseModel, ConfigDict, Field

from .always_on import ScheduleInput, SchedulePatch
from .library_api import SkillRestore, mutate
from .library import MAX_CATALOG_SKILLS
from .project_doctor import DoctorScope, DoctorTask, project_doctor
from .playtesting import PlayScenario
from .web_rules import RuleSuite, check_rules
from .preview import ordinary_file
from .runtime.tools import ToolContext, ToolFailure
from .skill_distill import distill
from .skilldev import CandidateAction, CandidateInput, EvaluationInput
from .skillpacks import preset_options
from .submissions import Submission
from .usage import UsageLedger
from .workspaces import WorkspaceSkillInput, WorkspaceUpdate

router = APIRouter(prefix="/api/projects/{pid}", tags=["workspace"])


@router.post("/rule-checks")
async def rule_checks(request: Request, pid: str, body: RuleSuite):
    svc = request.app.state.services
    mutate(lambda: svc.storage.get_project(pid))
    try:
        return await check_rules(ToolContext(svc, pid, role="qa"), body)
    except (ValueError, TimeoutError, OSError) as error:
        raise HTTPException(422, str(error) or "规则测试超时") from None


@router.post("/playtests")
async def playtest(request: Request, pid: str, body: PlayScenario, trace_dependencies: bool = False):
    from .tools.playtest import model_observation, record_ordinary_playtest

    svc = request.app.state.services
    mutate(lambda: svc.storage.get_project(pid))
    try:
        summary, observation = await record_ordinary_playtest(ToolContext(svc, pid, role="playtester"), body,
                                                              trace_dependencies=trace_dependencies)
    except (ToolFailure, ValueError) as error:
        raise HTTPException(422, str(error)) from None
    return {**summary, "last_observation": model_observation(observation)}


@router.get("/playtests/{evidence_id}/frames/{frame}")
def playtest_frame(request: Request, pid: str, evidence_id: Annotated[str, PathParam(pattern=r"^pt_[a-f0-9]{32}$")],
                   frame: Annotated[int, PathParam(ge=0, le=7)]):
    storage = request.app.state.services.storage
    mutate(lambda: storage.get_project(pid))
    root = storage.project_dir(pid)
    folder = f"runtime/playtests/{evidence_id}/"
    try:
        report = json.loads(ordinary_file(root, folder + "report.json").read_bytes())
        name = report["screenshots"][frame]["file"]
        if name != f"frame-{frame:02}.png":
            raise ValueError("截图文件名无效")
        content = ordinary_file(root, folder + name).read_bytes()
    except (IndexError, KeyError, OSError, ValueError):
        raise HTTPException(404, "未找到该次试玩的截图") from None
    return {"data": base64.b64encode(content).decode("ascii")}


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
    engine = svc.storage.get_project(pid)["engine"]
    data["skill_preset_options"] = preset_options(engine, data["skill_presets"])
    data["skill_catalog_limit"] = MAX_CATALOG_SKILLS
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
    return mutate(lambda: request.app.state.services.skilldev.failure_patterns(pid))


class FailureCandidateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


@router.post("/workspace/failure-patterns/{identity}/candidate", status_code=201)
def failure_candidate(request: Request, pid: str, identity: str, body: FailureCandidateInput):
    return mutate(lambda: request.app.state.services.skilldev.create_from_failure(pid, identity, body.expected_digest))


@router.post("/workspace/skill-candidates", status_code=201)
def create_candidate(request: Request, pid: str, body: CandidateInput):
    return mutate(lambda: request.app.state.services.skilldev.create(pid, body))


def _start_evaluation(request, pid, cid, body, *, resume=False):
    from .runtime.rollout import RecoveryRequired
    try:
        return mutate(lambda: request.app.state.services.skilldev.start(pid, cid, body, resume=resume))
    except RecoveryRequired as error:
        raise HTTPException(409, str(error)) from None


@router.post("/workspace/skill-candidates/{cid}/evaluate", status_code=202)
async def evaluate_candidate(request: Request, pid: str, cid: str, body: EvaluationInput):
    return _start_evaluation(request, pid, cid, body)


@router.post("/workspace/skill-candidates/{cid}/resume", status_code=202)
async def resume_candidate(request: Request, pid: str, cid: str, body: CandidateAction):
    return _start_evaluation(request, pid, cid, body, resume=True)


@router.get("/workspace/skill-candidates/{cid}/report")
def candidate_report(request: Request, pid: str, cid: str, evaluation_id: str | None = None):
    return mutate(lambda: request.app.state.services.skilldev.report_details(pid, cid, evaluation_id))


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
