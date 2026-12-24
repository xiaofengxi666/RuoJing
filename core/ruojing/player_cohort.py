"""Run and re-derive a small paired cohort from immutable browser observations."""
import asyncio
import uuid
from contextlib import closing

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .cohort_search import ROLES, CohortRequest, CohortResult, Plan, difficulty, observe, select_route, strategies
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .operations import OperationError
from .play_lab import Receipt
from .play_lab_search import LOSSES, WINS, Trace, phase, seed_route, signature
from .round_outcome import ending as round_ending
from .playtesting import PlayScenario, scenario_key
from .runtime.rollout import RecoveryRequired, RunLease
from .runtime.tools import ToolContext, ToolFailure
from .storage import FileConflictError, _write_json, safe_join
from .verification import assert_revision
from .web_artifact import DSL_ENTRY
from .world.evidence import INVALID_RECORD
from .world.model import world_snapshot

router = APIRouter(prefix="/api/projects/{pid}/player-cohort", tags=["player-cohort"])


class CohortRun(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request: CohortRequest
    group: str = Field(pattern=r"^[a-f0-9]{32}$")
    reports: list[Receipt] = Field(min_length=1, max_length=10)


def _path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/last-player-cohort.json")


def _read_trace(report, route):
    if early := report.get("early_ending"):
        size = len(report["steps"])
        if not 0 < size < len(route.steps):
            raise ValueError("提前结束的步数不符。")
        ending = round_ending(report["steps"][-1]["observation"]["state"])
        if ending not in {"lost", "won"} or early != dict(index=size - 1, planned_steps=len(route.steps), phase=ending):
            raise ValueError("提前结束的终态不符。")
        prefix = route.model_copy(update={"steps": route.steps[:size]})
        report = {**report, "scenario": prefix.model_dump()}
    trace = Trace.read(report)
    if not trace.problem and phase(trace.states[0]) in WINS | LOSSES:
        trace.problem = "初始状态已结束"
    return trace


class Study:
    def __init__(self, request, group, route):
        self.request, self.group, self.route = request, group, route
        self.plans = [Plan("reference", route)]
        self.members, self.warnings = [], []
        self.control = None

    @property
    def pending(self):
        return self.plans[len(self.members)] if len(self.members) < len(self.plans) else None

    def metadata(self):
        return dict(group=self.group, role=self.pending.role, request=self.request.model_dump())

    def take(self, pid, report):
        plan = self.pending
        if not plan or any(item.id == report["id"] for item in self.members):
            raise ValueError("群体报告重复或超过计划。")
        route = plan.route
        env = report.get("capture_environment", {})
        width, height = (390, 844) if route.device == "mobile" else (1440, 900)
        base = f'/files/{pid}/runtime/playtests/{report["id"]}'
        if (report["revision"] != self.request.expected_revision or report.get("evidence_scope") != "choice_preview"
                or report.get("preview_source") != "player_cohort" or signature(report.get("cohort")) != signature(self.metadata())
                or report["report_url"] != base + "/report.json" or report["device"] != route.device
                or any(frame["url"] != base + "/" + frame["file"] for frame in report["screenshots"])
                or scenario_key(report["scenario"]) != scenario_key(route.model_dump()) or report["scenario"].get("record")
                or env.get("visual_setup") or env.get("touch_emulation_enabled") is not (route.device == "mobile")
                or env.get("seed") != route.seed or env.get("width") != (route.width or width)
                or env.get("height") != (route.height or height)):
            raise ValueError("群体报告的来源、操作、设备或种子与计划不符。")
        trace = _read_trace(report, route)
        if plan.role == "reference":
            if trace.problem:
                raise ValueError("参照路线未完成：" + trace.problem)
            self.control = trace
            variants = strategies(trace)
            skipped = [name for role, name in ROLES.items() if role != "reference" and not any(item.role == role for item in variants)]
            if skipped:
                self.warnings.append(f"种子 {route.seed} · {'、'.join(skipped)}缺少独立的可用操作，已跳过。")
            self.plans.extend(variants)
            if route.seed == self.route.seed and self.request.rounds == 2:
                self.plans.append(Plan("reference", route.model_copy(update={"seed": (route.seed + 1) % 2**32})))
        self.members.append(observe(plan, trace, None if plan.role == "reference" else self.control))

    def result(self):
        if self.pending or not self.request.route_id:
            raise ValueError("群体报告不完整。")
        curve, hotspot, advice = difficulty(self.members)
        return CohortResult(revision=self.request.expected_revision, route_id=self.request.route_id,
            source_name=self.route.name.removeprefix("群体试玩 · "), rounds=self.request.rounds, device=self.route.device,
            members=self.members, curve=curve, hotspot=hotspot, advice=advice, warnings=self.warnings)


def load_cohort(store, pid, revision):
    from .tools.playtest import verified_playtest_report

    path = _path(store, pid)
    if not path.exists():
        return None
    try:
        run = CohortRun.model_validate_json(path.read_bytes())
        if run.request.expected_revision != revision:
            return None
        study = None
        for receipt in run.reports:
            report = verified_playtest_report(store, pid, receipt.id, receipt.report_sha, allow_preview=True)
            if study is None:
                route = PlayScenario.model_validate(report["scenario"])
                clean = seed_route(report).model_copy(update={"name": route.name})
                if (route.entry not in {"index.html", DSL_ENTRY} or route.seed is None
                        or scenario_key(clean.model_dump()) != scenario_key(route.model_dump())):
                    raise ValueError("参照路线不合规。")
                study = Study(run.request, run.group, route)
            study.take(pid, report)
        result = study.result()
    except INVALID_RECORD:
        raise FileConflictError("群体试玩的计划、原始报告或截图无法核对，请重新运行。") from None
    assert_revision(store, pid, revision)
    return result


def cohort_focus(store, pid, revision):
    result = load_cohort(store, pid, revision)
    if not result:
        return None
    return dict(scope="choice_preview", route_id=result.route_id, device=result.device, advice=result.advice,
                hotspot=result.hotspot, warnings=result.warnings,
                signals=[point.model_dump() for point in result.curve if point.lost or point.idle or point.loop],
                trials=[member.model_dump(include={"id", "role", "seed", "change", "changed_step", "outcome", "problem"})
                        for member in result.members],
                guide="预演策略，不是真人或人口统计。参照和排除项不计入曲线，未结束不算失败，不能用作交付证据。")


async def simulate(services, pid, request):
    from .tools.playtest import COHORT_PREVIEW_KEY, record_playtest, verify_playtest_files

    store, revision = services.storage, request.expected_revision
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, revision)
        model, reports = await asyncio.to_thread(world_snapshot, store, pid, include_lab=True)
        if model.revision != revision:
            raise FileConflictError("工程已变化，请刷新后重新试玩。")
        source, route = select_route(reports, request.route_id)
        study = Study(request.model_copy(update={"route_id": source}), uuid.uuid4().hex, route)
        context = ToolContext(services, pid, role="playtester", verification_revision=revision, active_call_key=COHORT_PREVIEW_KEY)
        receipts = []
        while plan := study.pending:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            context.state["cohort_trial"] = study.metadata()
            try:
                evidence, _ = await record_playtest(context, plan.route)
            except (OperationError, ToolFailure) as error:
                raise ValueError(str(error)) from None
            assert_revision(store, pid, revision)
            report = verify_playtest_files(store, pid, evidence, allow_preview=True)
            study.take(pid, report)
            receipts.append(Receipt.model_validate(evidence))
        result = study.result()
        run = CohortRun(request=study.request, group=study.group, reports=receipts)
        with store._lock:
            ensure_idle(store, pid)
            assert_revision(store, pid, revision)
            _write_json(_path(store, pid), run.model_dump())
        return result


@router.get("")
def latest_cohort(request: Request, pid: str) -> CohortResult | None:
    store = storage(request, pid)
    try:
        return load_cohort(store, pid, store.game_revision(pid))
    except (ValueError, OSError) as error:
        raise HTTPException(409, str(error)) from None


@router.post("")
async def run_cohort(request: Request, pid: str, body: CohortRequest) -> CohortResult:
    storage(request, pid)
    try:
        return await simulate(request.app.state.services, pid, body)
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
