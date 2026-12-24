"""Run creator-requested tuning experiments on public Web copies, never on the live project."""
import asyncio
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from .evolution_search import Experiment, EvolutionApply, EvolutionRequest, EvolutionResult, candidate_bytes
from .fusion import router as fusion_router
from .game_tuning import FILE, apply_tuning, read_tuning
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .play_lab import Receipt, load_lab, select_seed
from .play_lab_search import WINS, Trace, phase, seed_route
from .playtest_assets import source_manifest
from .playtesting import PlayScenario, run_scenario, scenario_key
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, _write_json, content_revision, safe_join
from .template_tuning import project_guide
from .tuning_trials import check_trial, run_trial
from .verification import assert_revision
from .web_artifact import public_web_files, staged_web_files
from .world.evidence import INVALID_RECORD, state_fields, world_reports

router = APIRouter(prefix="/api/projects/{pid}/evolution", tags=["game-tuning"])
router.include_router(fusion_router)


class EvolutionRun(BaseModel):
    request: EvolutionRequest
    guard: PlayScenario | None
    guide_revision: str | None = None
    reports: list[Receipt] = Field(min_length=3, max_length=7)


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/last-evolution.json")


def _route(scenario):
    if scenario.entry != "index.html":
        raise ValueError("自进化需要 Web 游戏的标准入口。")
    name = scenario.name.removeprefix("自主探索 · ")
    return scenario.model_copy(update={"name": name})


def _inputs(store, pid, request):
    revision = request.expected_revision
    reports = world_reports(store, pid, revision, store.baselines.regression_items(pid), [], include_diagnostics=True)
    lab, traces = load_lab(store, pid, revision, [])
    if lab and lab.status == "confirmed":
        reports.extend(("exploration", traces[index].report) for index in (0, lab.best_index))
    route = _route(select_seed(reports, request))
    for _, report in reports:
        if phase(state_fields(report["steps"][-1]["observation"])) not in WINS:
            continue
        try:
            guard = _route(seed_route(report))
        except ValueError:
            continue
        if scenario_key(guard.model_dump(exclude={"name"})) != scenario_key(route.model_dump(exclude={"name"})):
            return route, guard
    return route, None


def _metadata(experiment, page, group):
    guard = experiment.guard
    return dict(group=group, role=page.role, tuning_sha=content_revision(experiment.payload(page)),
                request=experiment.request.model_dump(),
                guard_sha=content_revision(scenario_key(guard.model_dump()).encode()) if guard else None)


def _take(experiment, pid, report):
    if len(experiment.traces) >= len(experiment.pages):
        raise ValueError("自进化报告多于计划。")
    page = experiment.pages[len(experiment.traces)]
    group = experiment.traces[0].report["id"] if experiment.traces else report["id"]
    check_trial(report, pid, experiment.request.expected_revision, page.route, "evolution", _metadata(experiment, page, group))
    trace = Trace.read(report)
    if not trace.problem and report.get("tuning_loaded") is not True:
        trace.problem = "未确认浏览器加载本次 tuning.json，请检查游戏是否实际读取参数文件。"
    experiment.add(trace)


def _load(store, pid, revision, document=None, original=None):
    from .tools.playtest import verified_playtest_report

    path = _path(store, pid)
    if not path.exists():
        return None
    try:
        run = EvolutionRun.model_validate_json(path.read_bytes())
        if run.request.expected_revision != revision:
            return None
        if document is None:
            document, original, _ = read_tuning(store, pid)
        if len({item.id for item in run.reports}) != len(run.reports):
            raise ValueError("自进化报告重复。")
        experiment = None
        for item in run.reports:
            report = verified_playtest_report(store, pid, item.id, item.report_sha, allow_preview=True)
            if experiment is None:
                # Older experiments used the unfiltered candidate order.
                guide = project_guide(store, pid, document) if run.guide_revision else None
                if run.guide_revision and (not guide or guide["revision"] != run.guide_revision):
                    raise ValueError("自进化使用的模板规则已改变。")
                experiment = Experiment(run.request, document, original, _route(seed_route(report)), run.guard, guide)
            _take(experiment, pid, report)
        return experiment.result()
    except INVALID_RECORD:
        raise FileConflictError("自进化报告或截图无法核对，请重新对照试玩。") from None


def evolution_focus(store, pid, revision, focus):
    with store._lock:
        if not _path(store, pid).exists():
            return None
        assert_revision(store, pid, revision)
        result = _load(store, pid, revision)
    if not result or focus not in {"*", "tuning:" + result.parameter.id}:
        return None
    return dict(scope="choice_preview", parameter=result.parameter.id, original=result.parameter.value,
                status=result.status, detail=result.detail, goal=result.goal, metric=result.metric,
                seed=result.seed, device=result.device, guard=result.guard_name,
                trials=[trial.model_dump(exclude={"frame_url", "report_url"}) for trial in result.trials],
                recommendation=result.trials[result.best_index].id if result.status == "confirmed" else None,
                guide="仅为隔离副本的有限路线对照，未采用、不代表更好玩。采用由创作者确认，不能用作交付证据。")


async def _play(services, pid, browser, playable, manifest, experiment, page):
    group = experiment.traces[0].report["id"] if experiment.traces else None
    report, receipt = await run_trial(services, pid, browser, playable, manifest, experiment.request.expected_revision,
        page.route, experiment.payload(page), "evolution", _metadata(experiment, page, group), run_scenario)
    _take(experiment, pid, report)
    return receipt


async def evolve(services, pid, request):
    store = services.storage
    project = store.get_project(pid)
    if project["engine"] != "web":
        raise ValueError("自进化目前仅支持有 tuning.json 的 Web 项目。")
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        await services.scene_observer.refresh_imports(pid)
        assert_revision(store, pid, request.expected_revision)
        try:
            document, original, sha = read_tuning(store, pid)
        except FileNotFoundError:
            raise ValueError("请先添加有效的 tuning.json，并让游戏加载玩法参数。") from None
        if request.parameter_id and not any(item.id == request.parameter_id for item in document.parameters):
            raise ValueError("指定的玩法参数不存在。")
        route, guard = await asyncio.to_thread(_inputs, store, pid, request)
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("未找到 Edge/Chrome，无法对照试玩。")
        guide = project_guide(store, pid, document)
        experiment = Experiment(request, document, original, route, guard, guide)
        receipts = []
        files = public_web_files(store.list_game_files(pid))
        with staged_web_files(store.game_dir(pid), files) as playable:
            manifest = await asyncio.to_thread(source_manifest, playable)
            if manifest.get(FILE, {}).get("hash") != sha:
                raise FileConflictError("准备副本期间玩法参数改变，请刷新。")
            while len(receipts) < len(experiment.pages):
                page = experiment.pages[len(receipts)]
                receipts.append(await _play(services, pid, browser, playable, manifest, experiment, page))
        await services.scene_observer.refresh_imports(pid, required=False)
        result = experiment.result()
        run = EvolutionRun(request=request, guard=guard, reports=receipts, guide_revision=guide and guide["revision"])
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, request.expected_revision)
            _write_json(_path(store, pid), run.model_dump())
        return result


@router.get("")
def latest_evolution(request: Request, pid: str) -> EvolutionResult | None:
    store = storage(request, pid)
    try:
        with store._lock:
            if store.get_project(pid)["engine"] != "web" or not _path(store, pid).exists():
                return None
            return _load(store, pid, store.game_revision(pid))
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("")
async def run_evolution(request: Request, pid: str, body: EvolutionRequest) -> EvolutionResult:
    storage(request, pid)
    try:
        return await evolve(request.app.state.services, pid, body)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


@router.post("/apply")
def adopt_evolution(request: Request, pid: str, body: EvolutionApply):
    def recommendation(store, project_id, revision, document, original):
        result = _load(store, project_id, revision, document, original)
        if not result or result.status != "confirmed" or result.trials[result.best_index].id != body.evidence_id:
            raise FileConflictError("仅可采用本版最近一次复跑一致且无已知胜局回退的推荐候选。")
        return result.parameter.id, candidate_bytes(original, result.parameter, result.trials[result.best_index].value)

    return apply_tuning(request, pid, body.expected_revision, None, recommendation=recommendation)
