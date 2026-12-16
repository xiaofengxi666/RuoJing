"""Shared, replayable evidence for opt-in local and SwarmFlow proposals."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .evolution_search import Goal, candidate_bytes, improvement_issue, neighbors, score_of
from .experience_goals import GoalSnapshot, goal_progress
from .game_tuning import TuningParameter
from .play_lab import Receipt
from .play_lab_search import WINS, Trace, phase, reward, signature
from .playtesting import PlayScenario
from .runtime.jiuwenswarm_team import ROLES, TeamReply
from .storage import FileConflictError, content_revision, safe_join
from .template_tuning import require_playable
from .tuning_trials import check_trial, guard_problem, guard_scenario
from .world_evidence import INVALID_RECORD


class ExploreRequest(GoalSnapshot):
    source: Literal["check", "local", "swarmflow"] = "check"
    parameter_id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    goal: Goal = "win"
    route_id: str | None = Field(None, pattern=r"^pt_[a-f0-9]{32}$")
    token_budget: int = Field(4096, ge=2048, le=16000, strict=True)


class ExploreChoice(GoalSnapshot):
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


class TrialRecord(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    value: float
    sources: list[str] = Field(min_length=1, max_length=2)
    receipt: Receipt


class RunContext(BaseModel):
    id: str = Field(pattern=r"^[a-f0-9]{32}$")
    request: ExploreRequest
    route: PlayScenario
    guide_revision: str | None
    guards_sha: str
    team: TeamReply | None = None
    previous_id: str | None = Field(None, pattern=r"^[a-f0-9]{32}$")
    previous_failures: list[float] = Field(default_factory=list, max_length=2)


class ExploreRun(RunContext):
    original: Receipt
    trials: list[TrialRecord] = Field(default_factory=list, max_length=2)
    selected: str | None = None
    reviews: list[Receipt] = Field(default_factory=list)


class ExploreTrial(BaseModel):
    evidence_id: str
    tuning_sha: str
    value: float
    sources: list[str]
    phase: str | None
    score: float | None
    problem: str | None
    report_url: str
    frame_url: str | None


class ExploreCheck(BaseModel):
    name: str
    problem: str | None
    report_url: str


class ExploreResult(BaseModel):
    id: str
    request: ExploreRequest
    parameter: TuningParameter
    route_name: str
    seed: int
    device: str
    metric: str | None
    status: Literal["kept", "checked", "undecided", "compared", "blocked", "verified"]
    detail: str
    tokens: int | None
    previous_failures: list[float]
    trials: list[ExploreTrial]
    excluded: list[str]
    guard_count: int
    selected: str | None
    checks: list[ExploreCheck]


class ExplorationState(BaseModel):
    snapshot: str
    team_available: bool
    latest: ExploreResult | None
    warning: str | None = None


def current_goal(store, pid, request):
    current = goal_progress(store, pid)
    if current.revision != request.expected_revision or current.snapshot != request.expected_snapshot:
        raise FileConflictError("工程、体验目标或体验锁已改变，请重新打开探索玩法。")
    if current.status == "stopped":
        raise FileConflictError("你已停止这个体验目标，请先更换或归档。")
    if any(check.status == "changed" for check in current.checks):
        raise FileConflictError("请先更新体验目标中已改变的体验锁。")
    return current


def index_path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/play-exploration/latest.json")


def digest(data):
    return content_revision(signature(data).encode())


def trace_of(report):
    trace = Trace.read(report)
    if report.get("tuning_loaded") is not True:
        trace.problem = "没有确认游戏实际读取了本次 tuning.json。"
    return trace


def original_status(trace, request):
    if trace.problem:
        return "undecided", trace.problem
    if request.goal == "win":
        if phase(trace.states[0]) in WINS or not phase(trace.final):
            return "undecided", "原版开局已胜或结局状态不可识别，无法比较。"
        if phase(trace.final) in WINS:
            return "kept", "这条路线在原版已经通关，保留原版。"
    elif not reward(trace.final):
        return "undecided", "原版没有可比较的得分字段。"
    if request.source == "check":
        return "checked", "已记录原版表现，本次没有生成候选。"
    return None


class Plan:
    def __init__(self, request, document, original, guide, guards):
        self.request, self.document, self.original = request, document, original
        self.guide, self.guards = guide, guards
        self.parameter = next((p for p in document.parameters if p.id == request.parameter_id), None)
        if self.parameter is None:
            raise ValueError("请选择当前 tuning.json 中的一项参数。")
        self.guide_revision = guide and guide["revision"]
        self.guards_sha = digest(guards)

    def payload(self, value):
        if value == self.parameter.value:
            return self.original
        updated = self.document.with_values({self.parameter.id: value})
        require_playable(self.guide, updated)
        return candidate_bytes(self.original, self.parameter, value)

    def candidates(self, run, reference):
        """Both sources enter one content-addressed registry. Never accept patches."""
        status = original_status(reference, self.request)
        if status:
            return {}, [], 0, status
        tokens = 0
        if self.request.source == "local":
            proposals = [("本地规则", value) for value in neighbors(self.parameter)]
        else:
            reply = run.team
            tokens = reply.accounted() if reply else None
            if tokens is None:
                return {}, [], None, ("undecided", "团队调用失败或用量不完整，未采纳提案。请检查模型与独立环境。")
            if tokens > self.request.token_budget:
                return {}, [], tokens, ("undecided", "模型报告的用量超出预算，未采纳提案。")
            if len(reply.proposals) != len(ROLES) or not all(reply.proposals):
                return {}, [], tokens, ("undecided", "未收到两份完整的结构化提案。")
            proposals = [(role, item.value) for role, item in zip(ROLES, reply.proposals)]
        registry, excluded = {}, []
        for source, value in proposals:
            if value == self.parameter.value or not self.parameter.accepts(value):
                excluded.append(f"{source} 的 {value:g} 与原版相同或不在允许刻度上。")
                continue
            try:
                key = content_revision(self.payload(value))
            except ValueError as error:
                excluded.append(f"{source} 的 {value:g} 被规则排除。{error}")
                continue
            registry.setdefault(key, (value, []))[1].append(source)
        if not registry:
            return {}, excluded, tokens, ("undecided", "没有可试玩的不同候选，保留原版。")
        return registry, excluded, tokens, ("compared", "只比较同一条路线。选择一个有改善的候选复验。")

    def metadata(self, run, role, payload, sources):
        return dict(group=run.id, role=role, sources=sources, tuning_sha=content_revision(payload),
                    request=self.request.model_dump(), guards_sha=self.guards_sha, guide_revision=self.guide_revision,
                    team_sha=digest([run.team.model_dump(), run.previous_id, run.previous_failures])
                    if run.team and role != "original" else None)

    def review_pages(self, run, trial):
        yield "control", "原版复跑", run.route, self.original
        candidate = self.payload(trial.value)
        yield "repeat", "候选复跑", run.route, candidate
        for lock in self.guards:
            route = guard_scenario(lock)
            yield "guard:" + lock["id"], route.name, route, candidate

    def rebuild(self, store, pid, run):
        from .tools.playtest import verified_playtest_report

        if run.guards_sha != self.guards_sha or run.guide_revision != self.guide_revision:
            raise FileConflictError("回归基线或模板规则已变化，请重新探索。")
        seen = set()

        def read(receipt, role, route, payload, sources):
            if receipt.id in seen:
                raise ValueError("重复的试玩回执。")
            seen.add(receipt.id)
            report = verified_playtest_report(store, pid, receipt.id, receipt.report_sha, allow_preview=True)
            check_trial(report, pid, self.request.expected_revision, route, "play_exploration",
                        self.metadata(run, role, payload, sources))
            return report

        reference = trace_of(read(run.original, "original", run.route, self.original, ["原版"]))
        metric = reward(reference.final)
        registry, excluded, tokens, (status, detail) = self.candidates(run, reference)

        def row(trace, value, sources, problem):
            report = trace.report
            frame = next((f["url"] for f in reversed(report["screenshots"])
                          if f.get("step_index") == len(run.route.steps) - 1), None)
            return ExploreTrial(evidence_id=report["id"], tuning_sha=report["play_exploration"]["tuning_sha"],
                                value=value, sources=sources, phase=phase(trace.final), score=score_of(trace, metric),
                                problem=problem, report_url=report["report_url"], frame_url=frame)

        trials = [row(reference, self.parameter.value, ["原版"], reference.problem)]
        eligible = {}
        for (value, sources), item in zip(registry.values(), run.trials, strict=True):
            if value != item.value or sources != item.sources:
                raise ValueError("候选内容或来源改变。")
            trace = trace_of(read(item.receipt, "candidate", run.route, self.payload(value), sources))
            problem = improvement_issue(reference, trace, self.request.goal, metric)
            trials.append(row(trace, value, sources, problem))
            if not problem:
                eligible[item.receipt.id] = (item, trace)
        if run.trials and not eligible:
            status, detail = "undecided", "本轮没有可确认的改善，保留原版。"
        checks = []
        if run.selected is not None:
            item, trace = eligible[run.selected]
            for (role, name, route, payload), receipt in zip(self.review_pages(run, item), run.reviews, strict=True):
                report = read(receipt, role, route, payload, [run.selected])
                if role.startswith("guard:"):
                    problem = guard_problem(report, route)
                else:
                    repeat = trace_of(report)
                    first = reference if role == "control" else trace
                    problem = repeat.problem
                    if not problem and signature(first.states) != signature(repeat.states):
                        problem = "逐步状态与首次对照不一致。"
                checks.append(ExploreCheck(name=name, problem=problem, report_url=report["report_url"]))
            if any(check.problem for check in checks):
                status, detail = "blocked", "复跑或回归未通过，不能采用。"
            else:
                status, detail = "verified", f"原版与候选各自复跑一致，已通过 {len(self.guards)} 条回归。"
        elif run.reviews:
            raise ValueError("复验记录缺少候选。")
        return ExploreResult(id=run.id, request=self.request, parameter=self.parameter, route_name=run.route.name,
            seed=run.route.seed, device=run.route.device, metric=metric, status=status, detail=detail, tokens=tokens,
            previous_failures=run.previous_failures,
            trials=trials, excluded=excluded, guard_count=len(self.guards), selected=run.selected, checks=checks)


def load_latest(store, pid, goal, document, original, guide, guards):
    path = index_path(store, pid)
    if not path.exists():
        return None
    try:
        run = ExploreRun.model_validate_json(path.read_bytes())
        if run.request.expected_revision != goal.revision or run.request.expected_snapshot != goal.snapshot:
            return None
        plan = Plan(run.request, document, original, guide, guards)
        return plan, run, plan.rebuild(store, pid, run)
    except INVALID_RECORD:
        raise FileConflictError("探索记录、报告或截图无法核对，请重新探索。") from None


def share_failures(store, pid, goal, plan, run, reference):
    """Supply negative observations as hints only. Each new proposal still needs a fresh trial."""
    from .tools.playtest import verified_playtest_report

    try:
        previous = load_latest(store, pid, goal, plan.document, plan.original, plan.guide, plan.guards)
        if not previous:
            return
        _, prior, result = previous
        if (prior.route != run.route or prior.request.goal != run.request.goal
                or prior.request.parameter_id != run.request.parameter_id):
            return

        def read(item):
            return trace_of(verified_playtest_report(store, pid, item.id, item.report_sha, allow_preview=True))

        if signature(read(prior.original).states) != signature(reference.states):
            return
        failures = [item.value for item, row in zip(prior.trials, result.trials[1:], strict=True)
                    if row.problem and not read(item.receipt).problem]
        if failures:
            run.previous_failures = failures
            run.previous_id = prior.id
    except INVALID_RECORD:
        # A bad older record must not disable a fresh experiment.
        return
