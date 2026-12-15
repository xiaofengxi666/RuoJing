"""Deterministic single-parameter experiments over a fixed browser input trace."""
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from .canvas_tuning import TuningChange, apply_parameter_changes
from .example_tuning import TuningRevision
from .game_tuning import FILE, TuningParameter
from .play_lab_search import LOSSES, WINS, Trace, action_name, phase, phase_field, reward, signature
from .playtesting import PlayScenario
from .template_tuning import solution

Goal = Literal["win", "score"]
Role = Literal["original", "candidate", "control_replay", "replay", "guard_before", "guard_after"]
KEYWORDS = {
    "win": ("lives", "health", "energy", "limit", "cost", "delay", "speed", "生命", "体力", "步数", "时限", "消耗", "速度"),
    "score": ("score", "reward", "bonus", "points", "coin", "倍率", "奖励", "得分", "积分", "金币"),
}


class EvolutionRequest(TuningRevision):
    route_id: str | None = Field(None, pattern=r"^pt_[a-f0-9]{32}$")
    parameter_id: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,39}$")
    goal: Literal["auto", "win", "score"] = "auto"


class EvolutionApply(TuningRevision):
    evidence_id: str = Field(pattern=r"^pt_[a-f0-9]{32}$")


class EvolutionTrial(BaseModel):
    id: str
    role: Role
    value: float
    report_url: str
    frame_url: str | None
    phase: str | None
    score: int | float | None
    problem: str | None


class EvolutionResult(BaseModel):
    revision: str
    source_name: str
    device: str
    seed: int
    actions: list[str]
    goal: Goal
    metric: str | None
    parameter: TuningParameter
    rationale: str
    guard_name: str | None
    status: Literal["confirmed", "not_found", "unstable", "regression"]
    detail: str
    best_index: int | None
    trials: list[EvolutionTrial]


def neighbors(parameter, document=None, guide=None):
    lower, step, start = (Decimal(str(value)) for value in (parameter.min, parameter.step, parameter.value))
    position = ((start - lower) / step).to_integral_value()
    settings = {p.id: p.value for p in document.parameters} if guide else {}
    values = []
    for offset in (-1, 1, -2, 2):
        value = float(lower + (position + offset) * step)
        if not parameter.accepts(value):
            continue
        if guide and solution(guide, {**settings, parameter.id: value}) is None:
            continue
        values.append(value)
        if len(values) == 2:
            break
    if guide and not values:
        raise ValueError(f"{parameter.name}附近的可选值均已证无解，请换一个参数。")
    return values


def candidate_bytes(original, parameter, value):
    change = TuningChange(id=parameter.id, file=FILE, kind="number", parameter=parameter.id,
                          expected=parameter.value, value=value)
    return apply_parameter_changes(original.decode("utf-8"), [change]).encode("utf-8")


def choose_parameter(parameters, requested, goal):
    if requested:
        for item in parameters:
            if item.id == requested:
                return item, "按你指定的参数试验。"
        raise ValueError("指定的玩法参数不存在，请刷新后再试。")
    for word in KEYWORDS[goal]:
        for item in parameters:
            if word in (item.id + " " + item.name).casefold():
                return item, f"参数名含「{word}」，优先检验它对{'通关' if goal == 'win' else '得分'}的影响。"
    return parameters[0], "没有匹配目标的参数名，从参数表首项开始探测。"


def score_of(trace, metric):
    value = trace.final.get(metric)
    return value if type(value) in (int, float) else None


def improvement_issue(reference, trace, goal, metric):
    if trace.problem:
        return trace.problem
    outcome = phase(trace.final)
    if phase(trace.states[0]) in WINS:
        return "初始状态已获胜"
    if outcome in LOSSES or (phase(reference.final) in WINS and outcome not in WINS):
        return "路线以失败结束或丢失原有胜局"
    if goal == "win":
        return None if outcome in WINS else "没有观察到通关"
    if phase(reference.final) and not outcome:
        return "缺少可对照的结束状态"
    if trace.states[0].get(metric) != reference.states[0].get(metric):
        return "起始分数不同，无法比较操作收益"
    score = score_of(trace, metric)
    if score is None or score <= reference.final[metric]:
        return "终值得分没有提高"
    return None


@dataclass(frozen=True)
class Page:
    role: Role
    route: PlayScenario
    value: float | None = None


class Experiment:
    """Rebuild the exact same page sequence on execution, inspection and adoption."""

    def __init__(self, request, document, original, route, guard, guide=None):
        self.request, self.document, self.original = request, document, original
        self.guide = guide
        self.route, self.guard = route, guard
        self.pages = [Page("original", route)]
        self.traces: list[Trace] = []
        self.best = None

    def payload(self, page):
        if page.value is None:
            return self.original
        return candidate_bytes(self.original, self.parameter, page.value)

    def _propose(self, reference):
        if reference.problem:
            raise ValueError("原版无法对照：" + reference.problem)
        self.metric = reward(reference.final)
        outcome = phase(reference.final)
        self.goal = self.request.goal
        if self.goal == "auto":
            self.goal = "win" if outcome in LOSSES or not self.metric else "score"
        if self.goal == "win" and (not outcome or outcome in WINS):
            raise ValueError("原版没有可识别的结束状态或已经通关，请换一条未胜路线或尝试提分。")
        if self.goal == "score" and not self.metric:
            raise ValueError("原版没有可比较的得分字段，请检查 __ruojingInspect() 或尝试通关。")
        self.parameter, self.rationale = choose_parameter(self.document.parameters, self.request.parameter_id, self.goal)
        candidates = neighbors(self.parameter, self.document, self.guide)
        if self.guide and candidates != neighbors(self.parameter):
            self.rationale += "已跳过从新局无法通关的参数组合。"
        self.pages.extend(Page("candidate", self.route, value) for value in candidates)
        self.pages.append(Page("control_replay", self.route))

    def _rank(self, index):
        score = score_of(self.traces[index], self.metric) if self.goal == "score" else 0
        return score, -abs(self.pages[index].value - self.parameter.value)

    def add(self, trace):
        page = self.pages[len(self.traces)]
        self.traces.append(trace)
        if page.role == "original":
            self._propose(trace)
        elif page.role == "control_replay":
            eligible = [index for index, candidate in enumerate(self.traces[1:-1], 1)
                        if not improvement_issue(self.traces[0], candidate, self.goal, self.metric)]
            if eligible:
                self.best = max(eligible, key=self._rank)
                value = self.pages[self.best].value
                self.pages.append(Page("replay", self.route, value))
                if self.guard:
                    self.pages.extend([Page("guard_before", self.guard), Page("guard_after", self.guard, value)])

    def _verdict(self):
        control = next(index for index, page in enumerate(self.pages) if page.role == "control_replay")
        for original, replay, name in [(0, control, "原版"), (self.best, control + 1, "候选")]:
            if original is not None and (self.traces[replay].problem or
                    signature(self.traces[original].states) != signature(self.traces[replay].states)):
                return "unstable", f"{name}独立复跑时输入不完整或逐步状态不一致，不能推荐。"
        if self.best is None:
            if all(trace.problem for trace in self.traces[1:control]):
                return "unstable", "没有可对照的候选，请核对输入、参数加载与观测状态。"
            return "not_found", "本轮没有达到目标的候选，保留原版。可以换一个参数或起点再试。"
        if self.guard:
            before, after = self.traces[-2:]
            if any(trace.problem or phase(trace.states[0]) in WINS for trace in (before, after)) or phase(before.final) not in WINS:
                return "unstable", "另一条胜局的对照不完整或原版未能再次通关，不能推荐。"
            if phase(after.final) not in WINS:
                return "regression", "候选改善了目标路线，却丢失另一条原有胜局，不推荐采用。"
        effect = "未胜变为通关" if self.goal == "win" else (
            f"{self.metric} 从 {self.traces[0].final[self.metric]} 提高到 {self.traces[self.best].final[self.metric]}")
        guard = "另一条胜局仍能通关。" if self.guard else "没有其他可复测的胜局。"
        return "confirmed", f"同一组操作下，{effect}。原版和候选各自复跑一致。{guard}"

    def result(self):
        if len(self.traces) != len(self.pages):
            raise ValueError("自进化报告不完整。")
        status, detail = self._verdict()
        trials = []
        for page, trace in zip(self.pages, self.traces):
            report = trace.report
            frame = next((item["url"] for item in report["screenshots"]
                          if item.get("step_index") == len(page.route.steps) - 1), None)
            problem = trace.problem
            if page.role == "candidate":
                problem = improvement_issue(self.traces[0], trace, self.goal, self.metric)
            trials.append(EvolutionTrial(id=report["id"], role=page.role, report_url=report["report_url"],
                frame_url=frame, value=self.parameter.value if page.value is None else page.value,
                phase=trace.final.get(phase_field(trace.final)), score=score_of(trace, self.metric), problem=problem))
        return EvolutionResult(revision=self.request.expected_revision, source_name=self.route.name,
            device=self.route.device, seed=self.route.seed, goal=self.goal, metric=self.metric, parameter=self.parameter,
            actions=[f"{action_name(step)} · {step.duration_ms}ms" for step in self.route.steps],
            rationale=self.rationale, guard_name=self.guard.name if self.guard and self.best is not None else None,
            status=status, detail=detail, best_index=self.best, trials=trials)
