"""Preview neighboring settings and check a selected outcome before saving the edit."""
import asyncio
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .evolution_search import candidate_bytes, choose_parameter, neighbors
from .example_tuning import TuningRevision
from .game_tuning import FILE, TuningParameter, apply_tuning, read_tuning
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .playtest_assets import source_manifest
from .playtest_dependencies import DependencyTrace
from .playtesting import Expectation, run_scenario
from .project_baselines import RecordedTraceIn, freeze_recorded_trace
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError
from .template_tuning import project_guide
from .tuning_trials import check_demo_inputs, guard_problem, guard_scenario
from .verification import assert_revision
from .web_artifact import public_web_files, staged_web_files

router = APIRouter(prefix="/api/projects/{pid}/co-play", tags=["game-tuning"])


class CoPlayRequest(TuningRevision):
    parameter_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")


class CoPlayVersion(BaseModel):
    value: float
    url: str


class CoPlayVariants(BaseModel):
    revision: str
    parameter: TuningParameter
    versions: list[CoPlayVersion]
    guard_count: int


class CoPlayAdopt(RecordedTraceIn, CoPlayRequest):
    seed: int = Field(ge=0, le=4294967295, strict=True)
    value: float = Field(strict=True, allow_inf_nan=False)
    path: str = Field(min_length=1, max_length=120)
    observed: str | bool | int | float


def _prepare(store, pid, body):
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("平行参数试玩仅适用于有 tuning.json 的 Web 游戏。")
    ensure_idle(store, pid)
    assert_revision(store, pid, body.expected_revision)
    document, original, _ = read_tuning(store, pid)
    parameter, _ = choose_parameter(document.parameters, body.parameter_id, "win")
    candidates = neighbors(parameter, document, project_guide(store, pid, document))
    return parameter, original, store.baselines.regression_items(pid), candidates


@router.post("/variants")
def variants(request: Request, pid: str, body: CoPlayRequest) -> CoPlayVariants:
    store = storage(request, pid)
    preview = request.app.state.services.preview
    try:
        with store._lock:
            parameter, original, guards, candidates = _prepare(store, pid, body)
            versions = []
            for value in [parameter.value, *candidates]:
                overrides = None if not versions else {FILE: candidate_bytes(original, parameter, value)}
                snapshot = preview.snapshot(pid, "index.html", request.state.creator_origin, overrides=overrides)
                if snapshot["revision"] != body.expected_revision:
                    raise FileConflictError("准备平行版本时工程已更改，请重新加载。")
                versions.append(CoPlayVersion(value=value, url=snapshot["url"]))
            return CoPlayVariants(revision=body.expected_revision, parameter=parameter, versions=versions, guard_count=len(guards))
    except (LibraryConflict, OSError, ValueError) as error:
        raise HTTPException(409, str(error)) from None


def _demonstration(body):
    if body.device != "desktop":
        raise ValueError("共创示范只接受桌面键盘和点击操作。")
    check_demo_inputs(body.events)
    if isinstance(body.observed, str) and len(body.observed) > 120:
        raise ValueError("请选择较短的状态值。")
    return freeze_recorded_trace("共创示范", body.device, body.events, seed=body.seed, width=body.width, height=body.height,
                                 expect=Expectation(area="progress", path=body.path, value=body.observed))


async def _verify(services, pid, body, updated, guards):
    store = services.storage
    routes = [_demonstration(body), *(guard_scenario(baseline) for baseline in guards)]
    browser = services.engine_for(store.get_project(pid)).browser()
    if not browser:
        raise ValueError("未找到 Edge/Chrome，无法复验，未保存。")
    files = public_web_files(store.list_game_files(pid))
    with staged_web_files(store.game_dir(pid), files) as playable, TemporaryDirectory() as output:
        (playable / FILE).write_bytes(updated)
        manifest = await asyncio.to_thread(source_manifest, playable)
        for index, scenario in enumerate(routes):
            dependencies = DependencyTrace(manifest)
            async with services.lanes.use("engine"):
                ensure_idle(store, pid)
                assert_revision(store, pid, body.expected_revision)
                report = await run_scenario(browser, playable, Path(output) / str(index), scenario,
                                            allowed_files=manifest, dependency_trace=dependencies, source_locations=False,
                                            capture_frames=False, require_performance=False)
            report["tuning_loaded"] = dependencies.verified_load(FILE)
            if detail := guard_problem(report, scenario):
                device = "手机" if scenario.device == "mobile" else "桌面"
                raise ValueError(f"「{scenario.name}」{device}复验未通过，保留原版。{detail}")


@router.post("/adopt")
async def adopt(request: Request, pid: str, body: CoPlayAdopt):
    store = storage(request, pid)
    services = request.app.state.services
    try:
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            await services.scene_observer.refresh_imports(pid)
            with store._lock:
                parameter, original, guards, candidates = _prepare(store, pid, body)
            if body.value not in candidates:
                raise ValueError("请选择当前版本的相邻参数候选。")
            updated = candidate_bytes(original, parameter, body.value)
            await _verify(services, pid, body, updated, guards)
            await services.scene_observer.refresh_imports(pid, required=False)

        def checked_candidate(storage, project_id, revision, document, current):
            if current != original or storage.baselines.regression_items(project_id) != guards:
                raise FileConflictError("复验期间参数或体验锁已改变，请重新对照。")
            return f"{parameter.name} {parameter.value:g} → {body.value:g}", updated

        tuning = apply_tuning(request, pid, body.expected_revision, None, recommendation=checked_candidate, label_prefix="共创保留")
        return dict(tuning=tuning, verified=len(guards) + 1)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
