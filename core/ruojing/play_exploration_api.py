"""Creator-only play exploration. Every write to the game goes through apply_tuning."""
import asyncio
import uuid
from contextlib import closing, contextmanager, suppress

from fastapi import APIRouter, HTTPException, Request

from .evolution import _inputs
from .experience_goals import goal_progress
from .game_tuning import FILE, apply_tuning, read_tuning
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .play_exploration import (ExplorationState, ExploreChoice, ExploreRequest, ExploreResult, ExploreRun, Plan,
                               RunContext, TrialRecord, current_goal, index_path, load_latest, original_status,
                               share_failures, trace_of)
from .play_lab_search import LOSSES, WINS, phase, reward
from .playtest_assets import source_manifest
from .playtesting import run_scenario
from .runtime import jiuwenswarm_team
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, _write_json, safe_join
from .template_tuning import project_guide
from .tuning_trials import run_trial
from .web_artifact import public_web_files, staged_web_files

router = APIRouter(prefix="/api/projects/{pid}/play-exploration", tags=["game-tuning"])


@contextmanager
def _errors():
    try:
        yield
    except (FileConflictError, LibraryConflict, RecoveryRequired, OperationError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


def _choose(store, pid, body, goal, document, original, guide, guards):
    loaded = load_latest(store, pid, goal, document, original, guide, guards)
    if loaded:
        plan, run, result = loaded
        for trial in result.trials[1:]:
            if trial.evidence_id == body.evidence_id and not trial.problem:
                return plan, run, result, trial
    raise FileConflictError("只能选择当前版本、本轮探索中有改善的候选。")


async def _execute(services, pid, body):
    store = services.storage
    project = store.get_project(pid)
    if project["engine"] != "web":
        raise ValueError("探索玩法目前仅支持有 tuning.json 的 Web 游戏。")
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        await services.scene_observer.refresh_imports(pid)
        goal = await asyncio.to_thread(current_goal, store, pid, body)
        if isinstance(body, ExploreRequest) and goal.status == "confirmed":
            raise FileConflictError("当前体验目标已由你确认达成，保留原版。若要探索其他方向，请先更换或归档目标。")
        try:
            document, original, sha = read_tuning(store, pid)
        except FileNotFoundError:
            raise ValueError("请先添加 tuning.json 并让游戏读取参数。") from None
        guide = project_guide(store, pid, document)
        guards = store.baselines.regression_items(pid)
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("未找到可用的 Edge 或 Chrome。")
        if isinstance(body, ExploreRequest):
            plan = Plan(body, document, original, guide, guards)
            route, _ = await asyncio.to_thread(_inputs, store, pid, body)
        else:
            plan, run, _, trial = await asyncio.to_thread(
                _choose, store, pid, body, goal, document, original, guide, guards)

        files = public_web_files(store.list_game_files(pid))
        with staged_web_files(store.game_dir(pid), files) as playable:
            manifest = await asyncio.to_thread(source_manifest, playable)
            if manifest.get(FILE, {}).get("hash") != sha:
                raise FileConflictError("准备副本期间参数已改变。")

            async def play(role, scenario, payload, sources):
                metadata = plan.metadata(run, role, payload, sources)
                return await run_trial(services, pid, browser, playable, manifest, body.expected_revision,
                                       scenario, payload, "play_exploration", metadata, run_scenario)

            if isinstance(body, ExploreRequest):
                run = RunContext(id=uuid.uuid4().hex, request=body, route=route,
                                 guide_revision=plan.guide_revision, guards_sha=plan.guards_sha)
                report, receipt = await play("original", route, original, ["原版"])
                run = ExploreRun(**run.model_dump(), original=receipt)
                reference = trace_of(report)
                if body.source == "swarmflow" and not original_status(reference, body):
                    await asyncio.to_thread(share_failures, store, pid, goal, plan, run, reference)
                    end = phase(reference.final)
                    score = reference.final.get(reward(reference.final))
                    observation = dict(won=end in WINS, lost=end in LOSSES,
                                       previous_failures=run.previous_failures,
                                       score=score if type(score) in (int, float) else None)
                    try:
                        run.team = await jiuwenswarm_team.propose(
                            run.id, body.goal, plan.parameter, observation, body.token_budget)
                    except (ValueError, OSError, TimeoutError):
                        # A missing response can still be billable. Never retry or substitute a local answer.
                        run.team = None
                registry, _, _, _ = plan.candidates(run, reference)
                for value, sources in registry.values():
                    _, receipt = await play("candidate", route, plan.payload(value), sources)
                    run.trials.append(TrialRecord(value=value, sources=sources, receipt=receipt))
            else:
                run.selected, run.reviews = body.evidence_id, []
                for role, _, route, payload in plan.review_pages(run, trial):
                    _, receipt = await play(role, route, payload, [body.evidence_id])
                    run.reviews.append(receipt)
        await services.scene_observer.refresh_imports(pid, required=False)
        result = await asyncio.to_thread(plan.rebuild, store, pid, run)
        with store._lock:
            ensure_idle(store, pid)
            current_goal(store, pid, body)
            if guards != store.baselines.regression_items(pid):
                raise FileConflictError("体验锁已变化，请重新探索。")
            archive = safe_join(store.project_dir(pid), f"runtime/play-exploration/{run.id}.json")
            _write_json(archive, run.model_dump())
            _write_json(index_path(store, pid), run.model_dump())
        return result


async def _run(request, pid, body):
    storage(request, pid)
    with _errors():
        task = asyncio.create_task(_execute(request.app.state.services, pid, body))
        try:
            while not task.done():
                await asyncio.wait([task], timeout=0.5)
                if not task.done() and await request.is_disconnected():
                    raise HTTPException(499, "已停止探索。")
            return await task
        finally:
            if not task.done():
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task


@router.get("")
def exploration_state(request: Request, pid: str) -> ExplorationState:
    store = storage(request, pid)
    with _errors():
        goal = goal_progress(store, pid)
        latest = None
        warning = None
        if store.get_project(pid)["engine"] == "web" and index_path(store, pid).exists():
            try:
                document, original, _ = read_tuning(store, pid)
                loaded = load_latest(store, pid, goal, document, original,
                                     project_guide(store, pid, document), store.baselines.regression_items(pid))
                if loaded:
                    latest = loaded[2]
            except FileNotFoundError:
                pass
            except FileConflictError as error:
                warning = str(error)
        return ExplorationState(snapshot=goal.snapshot, team_available=jiuwenswarm_team.available(),
                                latest=latest, warning=warning)


@router.post("")
async def start_exploration(request: Request, pid: str, body: ExploreRequest) -> ExploreResult:
    return await _run(request, pid, body)


@router.post("/verify")
async def verify_exploration(request: Request, pid: str, body: ExploreChoice) -> ExploreResult:
    return await _run(request, pid, body)


@router.post("/apply")
def adopt_exploration(request: Request, pid: str, body: ExploreChoice):
    def recommendation(store, project_id, revision, document, original):
        goal = current_goal(store, project_id, body)
        plan, _, result, trial = _choose(store, project_id, body, goal, document, original,
                                         project_guide(store, project_id, document), store.baselines.regression_items(pid))
        if result.status != "verified" or result.selected != body.evidence_id or goal.status == "confirmed":
            raise FileConflictError("请先独立复验这个候选，并确认当前体验目标仍需调整。")
        return plan.parameter.id, plan.payload(trial.value)

    return apply_tuning(request, pid, body.expected_revision, None, recommendation=recommendation,
                        label_prefix="采用探索玩法")
