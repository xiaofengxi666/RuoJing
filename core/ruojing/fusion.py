"""Four-way, within-route tuning comparisons with creator-selected regression checks."""
import asyncio
from contextlib import closing, contextmanager
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from .canvas_tuning import TuningChange, apply_parameter_changes
from .example_tuning import TuningRevision
from .game_tuning import FILE, apply_tuning, parse_tuning, read_tuning
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .play_lab import Receipt
from .play_lab_search import WINS, Trace, action_name, phase, seed_route, signature
from .playtest_assets import source_manifest
from .playtesting import PlayScenario, run_scenario
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, _write_json, content_revision, safe_join
from .template_tuning import project_guide, solution
from .tuning_trials import TuningDemo, check_trial, guard_problem, guard_scenario, run_trial
from .verification import assert_revision
from .web_artifact import public_web_files, staged_web_files
from .world_evidence import INVALID_RECORD
from .world_model import world_snapshot

router = APIRouter(prefix="/fusion")
Slot = Literal["A", "B", "C", "D"]
Candidate = Literal["B", "C", "D"]


class ParameterEdit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    value: float = Field(strict=True, allow_inf_nan=False)


class FusionRequest(TuningRevision):
    route_id: str | None = Field(None, pattern=r"^pt_[a-f0-9]{32}$")
    demo: TuningDemo | None = None
    left: ParameterEdit
    right: ParameterEdit

    @model_validator(mode="after")
    def independent(self):
        if (self.route_id is None) == (self.demo is None):
            raise ValueError("请选择一条已核对的路线，或提交一条现场示范。")
        if self.left.id == self.right.id:
            raise ValueError("请选择两个不同的参数。")
        return self


class FusionChoice(TuningRevision):
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


class FusionTrial(BaseModel):
    slot: Slot
    id: str
    report_url: str
    frames: dict[int, str]
    states: list[dict[str, str | int | float | bool]]
    comparable: bool
    first_difference: int | None
    problem: str | None


class FusionCheck(BaseModel):
    name: str
    device: Literal["desktop", "mobile"]
    report_url: str
    problem: str | None


class FusionReview(BaseModel):
    slot: Candidate
    replay_id: str
    checks: list[FusionCheck]
    passed: bool


class FusionResult(BaseModel):
    request: FusionRequest
    source_name: str
    device: str
    seed: int
    actions: list[str]
    trials: list[FusionTrial]
    guard_count: int
    review: FusionReview | None


class ReviewReceipt(BaseModel):
    slot: Candidate
    guards_sha: str
    reports: list[Receipt] = Field(min_length=2)


class FusionRun(BaseModel):
    request: FusionRequest
    route: PlayScenario
    reports: list[Receipt] = Field(min_length=4, max_length=4)
    review: ReviewReceipt | None = None


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/last-fusion.json")


def variants(document, original, body):
    parameters = {item.id: item for item in document.parameters}
    changes = []
    for edit in (body.left, body.right):
        parameter = parameters.get(edit.id)
        if not parameter or edit.value == parameter.value:
            raise ValueError("请选择两个已存在的参数，且候选值不能与原值相同。")
        changes.append(TuningChange(id=edit.id, file=FILE, kind="number", parameter=edit.id,
                                    expected=parameter.value, value=edit.value))
    text = original.decode("utf-8")
    return {"A": original, "B": apply_parameter_changes(text, changes[:1]).encode(),
            "C": apply_parameter_changes(text, changes[1:]).encode(), "D": apply_parameter_changes(text, changes).encode()}


def _source(store, pid, body):
    if body.demo:
        route = body.demo.route()
    else:
        model, reports = world_snapshot(store, pid, include_lab=True)
        if model.revision != body.expected_revision:
            raise FileConflictError("工程已变化，请重新选择路线。")
        source = next((report for _, report in reports if report["id"] == body.route_id), None)
        if not source:
            raise ValueError("找不到本版已核对的试玩路线，请刷新世界模型。")
        route = seed_route(source)
        if route.entry != "index.html":
            raise ValueError("请选择从 index.html 开始的普通路线。")
        route.name = route.name.removeprefix("自主探索 · ")
    last = len(route.steps) - 1
    for index in {round(last * fraction / 6) for fraction in range(7)}:
        route.steps[index].capture = True
    return route


def _metadata(body, group, role, payload, guards_sha=None):
    return dict(group=group, role=role, tuning_sha=content_revision(payload), request=body.model_dump(exclude_none=True), guards_sha=guards_sha)


def _trace(report):
    trace = Trace.read(report)
    if not trace.problem and report.get("tuning_loaded") is not True:
        trace.problem = "未确认游戏加载了本页 tuning.json。"
    return trace


def _trial(slot, trace, reference):
    report = trace.report
    problem = trace.problem or ("原版观测不完整，无法比较。" if reference.problem else None)
    comparable = not problem
    first = None
    if comparable and slot != "A":
        first = next((index for index, (before, after) in enumerate(zip(reference.states, trace.states, strict=True))
                      if signature(before) != signature(after)), None)
        if first is None:
            problem = "本路线未见状态差异，请换一条操作路线。"
        elif phase(reference.final) in WINS and phase(trace.final) not in WINS:
            problem = "这条路线不再通关，不能采用。"
    return FusionTrial(slot=slot, id=report["id"], report_url=report["report_url"], states=trace.states,
                       frames={shot["step_index"] + 1: shot["url"] for shot in report["screenshots"] if not shot.get("sequence")},
                       comparable=comparable, first_difference=first, problem=problem)


def _guards_sha(guards):
    return content_revision(signature(guards).encode())


def _review_pages(route, selected, guards):
    yield "control", "A", route
    yield "replay", selected, route
    for baseline in guards:
        yield "guard:" + baseline["id"], selected, guard_scenario(baseline)


def _check(name, report, problem):
    return FusionCheck(name=name, device=report["device"], report_url=report["report_url"], problem=problem)


def _rebuild(store, pid, run, payloads, guards):
    from .tools.playtest import verified_playtest_report

    route, body = run.route, run.request
    group = run.reports[0].id
    seen = set()

    def read(receipt, role, slot, scenario, digest=None):
        if receipt.id in seen:
            raise ValueError("重复使用了同一份试玩报告。")
        seen.add(receipt.id)
        report = verified_playtest_report(store, pid, receipt.id, receipt.report_sha, allow_preview=True)
        metadata = _metadata(body, group, role, payloads[slot], digest)
        check_trial(report, pid, body.expected_revision, scenario, "fusion", metadata)
        return report

    traces = {slot: _trace(read(item, slot, slot, route)) for slot, item in zip(payloads, run.reports, strict=True)}
    trials = [_trial(slot, trace, traces["A"]) for slot, trace in traces.items()]
    # Keep the observed comparison, including a losing combination. A bound
    # template proof can exclude it even when the chosen route ends early.
    guide = project_guide(store, pid, parse_tuning(payloads["A"]))
    if guide:
        for trial in trials[1:]:
            values = {p.id: p.value for p in parse_tuning(payloads[trial.slot]).parameters}
            if trial.comparable and solution(guide, values) is None:
                trial.problem = "本版模板的参数组合已证无解，不能采用。"
    review = None
    saved = run.review
    if (saved and saved.guards_sha == _guards_sha(guards)
            and not next(item for item in trials if item.slot == saved.slot).problem):
        checks = []
        pages = _review_pages(route, saved.slot, guards)
        for (role, slot, scenario), item in zip(pages, saved.reports, strict=True):
            report = read(item, role, slot, scenario, saved.guards_sha)
            if role.startswith("guard:"):
                checks.append(_check(scenario.name, report, guard_problem(report, scenario)))
            else:
                repeat = _trace(report)
                problem = repeat.problem or traces[slot].problem
                if not problem and signature(repeat.states) != signature(traces[slot].states):
                    problem = "独立复跑的逐步状态与首次对照不一致。"
                checks.append(_check(slot + " · 独立复跑", report, problem))
        review = FusionReview(slot=saved.slot, checks=checks, replay_id=saved.reports[1].id,
                              passed=not any(check.problem for check in checks))
    return FusionResult(request=body, source_name=route.name, device=route.device, seed=route.seed,
                        actions=[f"{action_name(step)} · {step.duration_ms}ms" for step in route.steps],
                        trials=trials, guard_count=len(guards), review=review)


def _load(store, pid, revision, document, original, guards):
    path = _path(store, pid)
    if not path.exists():
        return None
    try:
        run = FusionRun.model_validate_json(path.read_bytes())
        if run.request.expected_revision != revision:
            return None
        payloads = variants(document, original, run.request)
        return run, _rebuild(store, pid, run, payloads, guards), payloads
    except INVALID_RECORD:
        raise FileConflictError("融合对照报告或截图无法核对，请重新对照。") from None


@contextmanager
def _operation():
    try:
        yield
    except (FileConflictError, LibraryConflict, OperationError, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


async def _execute(services, pid, body):
    store, revision = services.storage, body.expected_revision
    project = store.get_project(pid)
    if project["engine"] != "web":
        raise ValueError("参数融合仅适用于有 tuning.json 的 Web 游戏。")
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        await services.scene_observer.refresh_imports(pid)
        assert_revision(store, pid, revision)
        try:
            document, original, sha = read_tuning(store, pid)
        except FileNotFoundError:
            raise ValueError("请先让游戏加载工程根目录的 tuning.json。") from None
        guards = store.baselines.regression_items(pid)
        group = digest = None
        if isinstance(body, FusionRequest):
            payloads = variants(document, original, body)
            route = await asyncio.to_thread(_source, store, pid, body)
            plan = body
            pages = [(slot, slot, route) for slot in payloads]
        else:
            saved = await asyncio.to_thread(_load, store, pid, revision, document, original, guards)
            if not saved:
                raise FileConflictError("请先在本版工程运行四组对照。")
            run, result, payloads = saved
            candidate = next((item for item in result.trials[1:] if item.id == body.evidence_id), None)
            if not candidate:
                raise FileConflictError("只能复验本轮有可观测变化且没有丢失胜局的候选。")
            if candidate.problem:
                raise FileConflictError(candidate.problem)
            plan, group, digest = run.request, run.reports[0].id, _guards_sha(guards)
            pages = list(_review_pages(run.route, candidate.slot, guards))
        browser = services.engine_for(project).browser()
        if not browser:
            raise ValueError("未找到 Edge/Chrome，无法对照试玩。")
        files = public_web_files(store.list_game_files(pid))
        receipts = []
        with staged_web_files(store.game_dir(pid), files) as playable:
            manifest = await asyncio.to_thread(source_manifest, playable)
            if manifest.get(FILE, {}).get("hash") != sha:
                raise FileConflictError("准备副本期间参数已改变，请重新对照。")
            for role, slot, scenario in pages:
                payload = payloads[slot]
                metadata = _metadata(plan, group, role, payload, digest)
                _, receipt = await run_trial(services, pid, browser, playable, manifest, revision, scenario,
                                             payload, "fusion", metadata, run_scenario)
                group = group or receipt.id
                receipts.append(receipt)
        if isinstance(body, FusionRequest):
            run = FusionRun(request=body, route=route, reports=receipts)
        else:
            run.review = ReviewReceipt(slot=candidate.slot, guards_sha=digest, reports=receipts)
        await services.scene_observer.refresh_imports(pid, required=False)
        result = await asyncio.to_thread(_rebuild, store, pid, run, payloads, guards)
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            if store.baselines.regression_items(pid) != guards:
                raise FileConflictError("对照期间体验锁已变化，请重新复验。")
            _write_json(_path(store, pid), run.model_dump())
        return result


def _current(store, pid, expected_revision=None):
    with store._lock:
        if store.get_project(pid)["engine"] != "web" or not _path(store, pid).exists():
            return None
        revision = store.game_revision(pid)
        if expected_revision is not None and revision != expected_revision:
            raise FileConflictError("世界模型对应的工程已改变。")
        try:
            document, original, _ = read_tuning(store, pid)
        except FileNotFoundError:
            return None
        result = _load(store, pid, revision, document, original, store.baselines.regression_items(pid))
        return result[1] if result else None


def fusion_focus(store, pid, revision, focus):
    """Bounded, rechecked evidence for read_project, without preview URLs or a raw input transcript."""
    result = _current(store, pid, revision)
    if not result:
        return None
    plan = result.request
    if focus not in {"*", "tuning:" + plan.left.id, "tuning:" + plan.right.id}:
        return None
    final = [trial.states[-1] if trial.comparable else {} for trial in result.trials]
    observed = [state for state in final if state]
    fields = sorted(set().union(*observed), key=lambda key: (key not in {"phase", "status", "result", "score"}, key))
    changed = [key for key in fields if len({signature(state.get(key)) for state in observed}) > 1][:5]
    trials = [dict(slot=trial.slot, id=trial.id, comparable=trial.comparable, first_difference=trial.first_difference,
                   final={key: state[key] for key in changed if key in state}, problem=trial.problem)
              for trial, state in zip(result.trials, final)]
    review = result.review
    return dict(scope="choice_preview", route=plan.route_id, source=result.source_name, device=result.device,
                seed=result.seed, steps=len(result.actions), B=plan.left.model_dump(), C=plan.right.model_dump(),
                trials=trials, guard_count=result.guard_count,
                review=dict(slot=review.slot, replay_id=review.replay_id, passed=review.passed,
                            issues=[dict(name=check.name, device=check.device, problem=check.problem)
                                    for check in review.checks if check.problem]) if review else None,
                guide="A 为原版，B/C 各改一项，D 同时改两项。差异步 0 指初始状态，结尾仅列变化字段。"
                      "comparable 为假时观测不完整，不可归因。只有 review 中的候选进行过独立复跑和回归。"
                      "实验不代表已采用或通过交付，不得自动改动工程或放宽体验锁。")


@router.get("")
def latest_fusion(request: Request, pid: str) -> FusionResult | None:
    with _operation():
        return _current(storage(request, pid), pid)


@router.post("")
async def compare_fusion(request: Request, pid: str, body: FusionRequest) -> FusionResult:
    storage(request, pid)
    with _operation():
        return await _execute(request.app.state.services, pid, body)


@router.post("/verify")
async def verify_fusion(request: Request, pid: str, body: FusionChoice) -> FusionResult:
    storage(request, pid)
    with _operation():
        return await _execute(request.app.state.services, pid, body)


@router.post("/apply")
def apply_fusion(request: Request, pid: str, body: FusionChoice):
    def recommendation(store, project_id, revision, document, original):
        saved = _load(store, project_id, revision, document, original, store.baselines.regression_items(project_id))
        review = saved[1].review if saved else None
        if not review or not review.passed or review.replay_id != body.evidence_id:
            raise FileConflictError("只能采用本轮独立复跑一致、且当前全部体验锁通过的候选，请重新复验。")
        plan = saved[0].request
        edits = {"B": [plan.left], "C": [plan.right], "D": [plan.left, plan.right]}[review.slot]
        label = review.slot + " · " + " / ".join(f"{edit.id}={edit.value:g}" for edit in edits)
        return label, saved[2][review.slot]

    return apply_tuning(request, pid, body.expected_revision, None, recommendation=recommendation, label_prefix="平行对照")
