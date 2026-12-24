"""Creator-authenticated admission to version-frozen verification, without making changes."""
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .acceptance import AcceptanceContract, normalize_contract
from .capabilities import BROWSER_ENGINES
from .delivery import current_delivery
from .game_health import GameHealthReport, game_health
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .runtime.rollout import RecoveryRequired
from .storage import FileConflictError
from .verification import assert_revision
from .world_bindings import WorldBindings, WorldBindingsRequest, WorldExperimentRequest, inspect_bindings
from .world_experiments import WorldExperimentResult, run_experiment
from .world_godot import GodotObservation, GodotObservationRequest, observe_native
from .world_model import WorldModel, world_model
from .world_rules import WorldRules, WorldRulesRequest, world_rules
from .world_source import WorldSourceRequest, WorldSourceResult, trace_world_step

router = APIRouter(prefix="/api/projects/{pid}", tags=["delivery"])


class VerificationIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    acceptance: AcceptanceContract
    source_run_id: str | None = Field(None, pattern=r"^run_[a-f0-9]{12,32}$")
    max_run_tokens: int | None = Field(None, strict=True, ge=1, le=100_000_000)


@router.get("/delivery")
async def delivery(request: Request, pid: str):
    try:
        return current_delivery(request.app.state.services.storage, pid)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.get("/game-health")
def health(request: Request, pid: str) -> GameHealthReport:
    try:
        return game_health(request.app.state.services.storage, pid)
    except KeyError:
        raise HTTPException(404, "项目或交付记录不存在") from None
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.get("/world-model")
def inspect_world(request: Request, pid: str) -> WorldModel:
    try:
        return world_model(request.app.state.services.storage, pid)
    except KeyError:
        raise HTTPException(404, "项目或所需记录不存在") from None
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("/world-model/rules")
async def inspect_world_rules(request: Request, pid: str, body: WorldRulesRequest) -> WorldRules:
    try:
        return await world_rules(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    except (FileConflictError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/world-model/bindings")
async def locate_world_bindings(request: Request, pid: str, body: WorldBindingsRequest) -> WorldBindings:
    try:
        return await inspect_bindings(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "项目或所需记录不存在") from None
    except (FileConflictError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/world-model/experiment")
async def experiment(request: Request, pid: str, body: WorldExperimentRequest) -> WorldExperimentResult:
    try:
        return await run_experiment(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "项目或所需记录不存在") from None
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/world-model/godot")
async def observe_godot_scene(request: Request, pid: str, body: GodotObservationRequest) -> GodotObservation:
    try:
        return await observe_native(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "项目或所需场景记录不存在") from None
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except (ValueError, RuntimeError, OverflowError, TypeError) as error:
        raise HTTPException(400, str(error)) from None


@router.post("/world-model/source")
async def locate_world_source(request: Request, pid: str, body: WorldSourceRequest) -> WorldSourceResult:
    try:
        return await trace_world_step(request.app.state.services, pid, body)
    except KeyError:
        raise HTTPException(404, "项目或所需记录不存在") from None
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/verifications", status_code=201)
async def verify(request: Request, pid: str, body: VerificationIn):
    svc, team = request.app.state.services, request.app.state.team
    store = svc.storage
    try:
        project = store.get_project(pid)
        if project["engine"] not in BROWSER_ENGINES:
            raise ValueError("显式版本验证目前仅支持 Web 项目与 DSL 网页产物")
        contract = normalize_contract(body.acceptance.model_dump(), project["engine"])
        # Both tasks run for every verification. Even a presentation declares its
        # actual interaction/layout coverage; no implied full-game certification.
        if not contract.get("web_coverage"):
            raise ValueError("请明确选择至少一种设备和一项实际试玩覆盖范围")
        if body.source_run_id:
            source = store.find_run(body.source_run_id, include_events=False)
            if source["project_id"] != pid:
                raise ValueError("原始创作运行不属于本项目")
        def start(metadata, identity):
            ensure_idle(store, pid)
            assert_revision(store, pid, body.expected_revision)
            return team.start(pid, "验证当前版本：" + contract["goal"][:1950],
                mode="team", expert_roles=["playtester", "qa"], production_route="engine",
                persist_project_settings=False, knowledge_enabled=False, skill_ids=[],
                max_run_tokens=body.max_run_tokens, submission=metadata, identity=identity,
                verification=dict(expected_revision=body.expected_revision, acceptance=contract,
                                  source_run_id=body.source_run_id))
        return team.gateway.start_once(pid, body.model_dump(exclude={"request_id"}),
            channel="verification", request_id=body.request_id, start=start)
    except KeyError:
        raise HTTPException(404, "项目或原始创作运行不存在") from None
    except (FileConflictError, LibraryConflict, RecoveryRequired) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
