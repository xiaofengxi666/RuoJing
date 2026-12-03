"""Evaluate time-indexed experience goals on isolated DSL builds."""
import math
import tempfile
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

from . import dsl_properties
from .runtime.rollout import RunLease
from .storage import FileConflictError, _write_json, new_id


class ExperienceModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


Percent = Annotated[float, Field(ge=0, le=100)]
Revision = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class ExperiencePoint(ExperienceModel):
    seconds: float = Field(gt=0, le=600)
    reward_min: Percent
    reward_max: Percent
    loss_min: Percent
    loss_max: Percent

    @model_validator(mode="after")
    def ordered(self):
        if self.reward_min > self.reward_max or self.loss_min > self.loss_max:
            raise ValueError("目标下限须小于或等于上限")
        return self


class ExperienceGoal(ExperienceModel):
    strategy: Literal["idle", "random", "seek"]
    reward_state: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*$")
    loss_event: Literal["lose", "death"] = "lose"
    points: list[ExperiencePoint] = Field(min_length=1, max_length=12)
    seeds: int = Field(ge=1, le=20)
    first_seed: int = Field(default=1, ge=1, le=4294967295)

    @model_validator(mode="after")
    def ordered(self):
        if any(a.seconds >= b.seconds for a, b in zip(self.points, self.points[1:])):
            raise ValueError("曲线时间点须严格递增")
        if self.first_seed + 2 * self.seeds - 1 > 4294967295:
            raise ValueError("搜索及复验种子范围超出 uint32")
        return self


class ExperienceGrid(ExperienceModel):
    target: str = Field(pattern=dsl_properties.TARGET, max_length=200)
    file: str = Field(min_length=1, max_length=240)
    expected: float
    minimum: float
    maximum: float
    step: float = Field(gt=0)

    def values(self):
        low, high, step = (Fraction(str(x)) for x in (self.minimum, self.maximum, self.step))
        count = (high - low) / step
        if not 0 <= count <= 11 or count.denominator != 1:
            raise ValueError("范围两端须落在步长上，每次可比较 1 至 12 个刻度")
        return [float(low + index * step) for index in range(int(count) + 1)]

    @model_validator(mode="after")
    def bounded(self):
        self.values()
        return self


class ExperienceRunIn(ExperienceModel):
    expected_source_revision: Revision
    goal: ExperienceGoal
    parameter: ExperienceGrid | None = None


class ExperienceEpisode(ExperienceModel):
    seed: int
    firstReward: float | None = Field(ge=0)
    firstDeath: float | None = Field(default=None, ge=0)
    elapsed: float = Field(ge=0)
    outcome: Literal["win", "lose", "unfinished"]


class MeasuredPoint(ExperienceModel):
    seconds: float
    reward: Percent
    loss: Percent


class ExperienceSample(ExperienceModel):
    status: Literal["passed", "missed", "unverified"]
    first_seed: int
    episodes: list[ExperienceEpisode] = Field(default_factory=list)
    points: list[MeasuredPoint] = Field(default_factory=list)
    distance: float | None = None
    detail: str = ""


class ExperienceTrial(ExperienceModel):
    value: float
    status: Literal["passed", "missed", "unverified"]
    distance: float | None
    detail: str


class ExperienceReport(ExperienceModel):
    id: str
    source_revision: Revision
    candidate_revision: Revision
    goal: ExperienceGoal
    parameter: ExperienceGrid | None
    baseline: ExperienceSample
    best_value: float | None
    best: ExperienceSample
    holdout: ExperienceSample | None
    trials: list[ExperienceTrial]


class ExperienceProperty(ExperienceModel):
    path: str
    target: str
    value: float


class ExperienceState(ExperienceModel):
    source_revision: Revision
    properties: list[ExperienceProperty]
    goal: ExperienceGoal | None
    report: ExperienceReport | None


class SavedExperience(ExperienceModel):
    goal: ExperienceGoal | None = None
    report: ExperienceReport | None = None


def saved(storage, pid):
    path = storage.project_dir(pid) / "canvas-experience.json"
    if not path.is_file():
        return SavedExperience()
    data = path.read_bytes()
    try:
        return SavedExperience.model_validate_json(data)
    except ValidationError:
        report = ExperienceReport.model_validate_json(data)
        return SavedExperience(goal=report.goal, report=report)


def _save(storage, pid, state):
    _write_json(storage.project_dir(pid) / "canvas-experience.json", state.model_dump())


def save_goal(storage, pid, goal):
    with (closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-experience")), storage._lock):
        _save(storage, pid, SavedExperience(goal=goal, report=saved(storage, pid).report))
    return goal


def require_revision(storage, pid, revision):
    if storage.source_revision(pid) != revision:
        raise FileConflictError("工程源码已改变，请重新测量当前版本")


def evaluate(goal, first_seed, episodes):
    points, distance = [], 0.0
    loss_times = [e.firstDeath if goal.loss_event == "death" else (e.elapsed if e.outcome == "lose" else None)
                  for e in episodes]
    for point in goal.points:
        limit = point.seconds + 1e-9
        reward = 100 * sum(e.firstReward is not None and e.firstReward <= limit for e in episodes) / len(episodes)
        loss = 100 * sum(t is not None and t <= limit for t in loss_times) / len(episodes)
        distance += max(0, point.reward_min - reward, reward - point.reward_max)
        distance += max(0, point.loss_min - loss, loss - point.loss_max)
        points.append(MeasuredPoint(seconds=point.seconds, reward=reward, loss=loss))
    return ExperienceSample(status="passed" if distance == 0 else "missed", first_seed=first_seed,
                            distance=distance, points=points, episodes=episodes)


async def sample(engine, root, goal, first_seed):
    horizon = max(1, math.ceil(goal.points[-1].seconds * 60 - 1e-9)) / 60
    result = await engine.bots(root, seeds=goal.seeds, first_seed=first_seed, seconds=horizon,
                               reward_state=goal.reward_state, strategy=goal.strategy)
    detail = result.log
    if result.ok and not result.details.get("bots", {}).get("skipped"):
        try:
            raw = result.details.get("episodes")
            episodes = TypeAdapter(list[ExperienceEpisode]).validate_python(raw)
            seeds = [e.seed for e in episodes]
            if (result.details["balance"]["truncated"] is False and seeds == list(range(first_seed, first_seed + goal.seeds))
                    and all("firstDeath" in entry for entry in raw)
                    and all(e.elapsed <= horizon + 1e-9 and (e.outcome != "unfinished" or e.elapsed >= horizon - 1e-9)
                            and all(t is None or t <= e.elapsed for t in (e.firstReward, e.firstDeath)) for e in episodes)):
                return evaluate(goal, first_seed, episodes)
            detail = "试玩提前结束或对局不完整"
        except (ValidationError, KeyError, TypeError):
            detail = "缺少有效的逐局事件，请核对 DSL 编译器版本"
    return ExperienceSample(status="unverified", first_seed=first_seed, detail=detail[:1500])


async def run(storage, engine, pid, body):
    goal, grid, revision = body.goal, body.parameter, body.expected_source_revision
    with closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-experience")):
        with storage._lock:
            require_revision(storage, pid, revision)
            sources = dsl_properties.read_sources(storage, pid)
        if grid:
            properties = await dsl_properties.property_values(engine, storage, pid)
            if not any(p["path"] == grid.file and p["target"] == grid.target and p["value"] == grid.expected
                       for p in properties):
                raise FileConflictError("搜索参数的绑定或初值已改变，请重新读取工程")
        with tempfile.TemporaryDirectory(prefix="rj-experience-") as folder:
            root = Path(folder)
            for name, data in sources.items():
                (root / name).write_bytes(data)
            baseline = await sample(engine, root, goal, goal.first_seed)
            best, best_value, replacements, trials = baseline, grid.expected if grid else None, {}, []
            if grid and baseline.distance is not None:
                original = sources.get(grid.file)
                if original is None:
                    raise ValueError("指定的参数文件不在当前 DSL 源码中")
                for value in grid.values():
                    if value == grid.expected:
                        continue
                    edit = dict(path=grid.file, target=grid.target, expected=grid.expected, value=value)
                    try:
                        [(name, _, data)] = await dsl_properties.plan_source_edits(engine, root, sources, [edit])
                    except dsl_properties.PropertyError as error:
                        trials.append(ExperienceTrial(value=value, status="unverified", distance=None, detail=str(error)))
                        continue
                    (root / name).write_bytes(data)
                    attempt = await sample(engine, root, goal, goal.first_seed)
                    trials.append(ExperienceTrial(value=value, status=attempt.status, distance=attempt.distance, detail=attempt.detail))
                    if attempt.distance is not None and attempt.distance < best.distance:
                        best, best_value, replacements = attempt, value, {name: data}
                (root / grid.file).write_bytes(replacements.get(grid.file, original))
            holdout = await sample(engine, root, goal, goal.first_seed + goal.seeds) if best.distance is not None else None
        with storage._lock:
            require_revision(storage, pid, revision)
            report = ExperienceReport(id=new_id("experience"), source_revision=revision,
                candidate_revision=storage.source_revision(pid, replacements=replacements), goal=goal, parameter=grid,
                baseline=baseline, best=best, best_value=best_value, holdout=holdout, trials=trials)
            _save(storage, pid, SavedExperience(goal=goal, report=report))
        return report
