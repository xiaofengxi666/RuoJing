"""Evaluate time-indexed experience goals on isolated DSL builds or Web rule modules."""
import json
import math
import re
import tempfile
from contextlib import closing
from fractions import Fraction
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_serializer, model_validator

from . import dsl_properties
from .runtime.rollout import RunLease
from .rule_batch import BOT_FILE, MAX_SAFE_INTEGER
from .storage import FileConflictError, _write_json, new_id
from .web_rules import RULE_CONFIG, read_rule_file, read_rules, run_rule_worker

DSL_STRATEGIES = ("idle", "random", "seek")
_PERSONA_PRESETS = {
    "novice": dict(reaction_delay_ms=300, mistake_rate=0.18, explore_rate=0.12, first_screen_only=True),
    "casual": dict(reaction_delay_ms=150, mistake_rate=0.07, explore_rate=0.10, first_screen_only=False),
    "skilled": dict(reaction_delay_ms=50, mistake_rate=0, explore_rate=0, first_screen_only=False),
    "explorer": dict(reaction_delay_ms=120, mistake_rate=0.04, explore_rate=0.45, first_screen_only=False),
}
_RULE_PERSONA_UNSUPPORTED = "Web 规则游戏暂不支持玩家画像，请使用脚本定义的试玩策略"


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


class ExperiencePersona(ExperienceModel):
    preset: Literal["novice", "casual", "skilled", "explorer"] | None = None
    reaction_delay_ms: int = Field(default=0, ge=0, le=2000)
    mistake_rate: float = Field(default=0.0, ge=0, le=1)
    explore_rate: float = Field(default=0.0, ge=0, le=1)
    first_screen_only: bool = False

    def dsl_options(self) -> dict[str, int | float | bool]:
        return dict(reactionDelayMs=self.reaction_delay_ms, mistakeRate=self.mistake_rate,
                    exploreRate=self.explore_rate, firstScreenOnly=self.first_screen_only)

    @model_validator(mode="before")
    @classmethod
    def resolve_preset(cls, data):
        if isinstance(data, dict):
            preset = data.get("preset")
            if isinstance(preset, str) and preset in _PERSONA_PRESETS:
                return {**_PERSONA_PRESETS[preset], **data}
        return data


class ExperienceGoal(ExperienceModel):
    # DSL 工程使用内置的 idle/random/seek；Web 规则游戏使用 playtests/bots.js 导出的 profiles。
    strategy: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_-]{0,39}$")
    reward_state: str = Field(min_length=1, max_length=120, pattern=r"^[A-Za-z_一-鿿][A-Za-z_0-9一-鿿]*$")
    loss_event: Literal["lose", "death"] = "lose"
    points: list[ExperiencePoint] = Field(min_length=1, max_length=12)
    seeds: int = Field(ge=1, le=20)
    first_seed: int = Field(default=1, ge=1, le=4294967295)
    persona: ExperiencePersona | None = None

    @model_validator(mode="after")
    def ordered(self):
        if any(a.seconds >= b.seconds for a, b in zip(self.points, self.points[1:])):
            raise ValueError("曲线时间点须严格递增")
        if self.first_seed + 2 * self.seeds - 1 > 4294967295:
            raise ValueError("搜索及复验种子范围超出 uint32")
        return self

    @model_serializer(mode="wrap")
    def serialize(self, handler):
        data = handler(self)
        if self.persona is None:
            data.pop("persona", None)
        return data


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
    runtime: Literal["dsl", "rules"] = "dsl"
    strategies: list[str] = Field(default_factory=lambda: list(DSL_STRATEGIES))
    detail: str = ""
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
        if goal.persona is not None and is_rules(storage, pid):
            raise ValueError(_RULE_PERSONA_UNSUPPORTED)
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
    measured, _ = await sample_with_result(engine, root, goal, first_seed)
    return measured


async def sample_with_result(engine, root, goal, first_seed):
    """Use the same episode validation and curve for consumers that also need the bot report."""
    horizon = max(1, math.ceil(goal.points[-1].seconds * 60 - 1e-9)) / 60
    options = dict(seeds=goal.seeds, first_seed=first_seed, seconds=horizon,
                   reward_state=goal.reward_state, strategy=goal.strategy)
    if goal.persona is not None:
        options["persona"] = goal.persona.dsl_options()
    result = await engine.bots(root, **options)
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
                return evaluate(goal, first_seed, episodes), result
            detail = "试玩提前结束或对局不完整"
        except (ValidationError, KeyError, TypeError):
            detail = "缺少有效的逐局事件，请核对 DSL 编译器版本"
    return ExperienceSample(status="unverified", first_seed=first_seed, detail=detail[:1500]), result


async def run(storage, engine, pid, body):
    if is_rules(storage, pid):
        return await run_rules(storage, pid, body)
    if body.goal.strategy not in DSL_STRATEGIES:
        raise ValueError("DSL 工程的输入策略只能是 idle、random 或 seek")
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


# ---- Web 规则游戏 ----------------------------------------------------------------------------------
# 规则游戏把 src/rules.js 的 createState/step 当作环境，playtests/bots.js 提供策略与时间刻度。
def is_rules(storage, pid):
    return storage.get_project(pid)["engine"] == "web"


def rule_inputs(storage, pid):
    game = storage.game_dir(pid)
    for name in ("src/rules.js", RULE_CONFIG, BOT_FILE):
        if not (game / name).is_file():
            raise ValueError(f"体验曲线需要 {name}：规则模块、数值配置和试玩策略缺一不可")
    source, config = read_rules(game)
    if not isinstance(config, dict):
        raise ValueError(f"{RULE_CONFIG} 须是 JSON 对象")
    return source, config, read_rule_file(game, BOT_FILE, 65536)


def _numeric(value):
    return type(value) in (int, float) and -MAX_SAFE_INTEGER <= value <= MAX_SAFE_INTEGER


def rule_properties(config):
    return [ExperienceProperty(path=RULE_CONFIG, target=key, value=value) for key, value in config.items()
            if _numeric(value) and len(key) <= 200 and re.fullmatch(dsl_properties.TARGET, key)]


def _typed(original, value):
    return int(value) if isinstance(original, int) and float(value).is_integer() else value


def config_bytes(config, name, value):
    updated = {**config, name: _typed(config[name], value)}
    return (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode()


def rule_candidate(storage, pid, grid, value):
    """Rebuild the rules.json bytes a report was measured with; callers hold the storage lock."""
    data, file_revision = storage.read_game_bytes_snapshot(pid, RULE_CONFIG)
    config = json.loads(data.decode("utf-8-sig"))
    if not isinstance(config, dict) or config.get(grid.target) != grid.expected or not _numeric(config[grid.target]):
        raise FileConflictError("搜索参数的初值已改变，请重新测量")
    return config_bytes(config, grid.target, value), file_revision


async def rule_state(storage, pid):
    with storage._lock:
        revision = storage.source_revision(pid)
        state = saved(storage, pid)
        try:
            _, config, bots = rule_inputs(storage, pid)
        except ValueError as error:
            return ExperienceState(source_revision=revision, runtime="rules", strategies=[], detail=str(error)[:1500],
                                   properties=[], goal=state.goal, report=state.report)
    try:
        strategies, detail = (await run_rule_worker(dict(bots=bots), mode="describe"))["profiles"], ""
    except ValueError as error:
        strategies, detail = [], str(error)
    with storage._lock:
        if storage.source_revision(pid) != revision:
            raise FileConflictError("读取体验目标期间源码已改变，请刷新")
    return ExperienceState(source_revision=revision, runtime="rules", strategies=strategies, detail=detail[:1500],
                           properties=rule_properties(config), goal=state.goal, report=state.report)


def _rule_sample(goal, first_seed, case):
    if "error" in case:
        return ExperienceSample(status="unverified", first_seed=first_seed, detail=case["error"][:1500])
    try:
        episodes = TypeAdapter(list[ExperienceEpisode]).validate_python(case["episodes"])
    except ValidationError:
        return ExperienceSample(status="unverified", first_seed=first_seed, detail="规则执行器返回的对局记录无效")
    return evaluate(goal, first_seed, episodes)


async def _rule_cases(goal, inputs, candidates, first_seed):
    source, config, bots = inputs
    payload = dict(source=source, config=config, bots=bots, candidates=candidates, profile=goal.strategy,
                   reward_state=goal.reward_state, loss_event=goal.loss_event, seconds=goal.points[-1].seconds,
                   seeds=goal.seeds, first_seed=first_seed)
    try:
        cases = (await run_rule_worker(payload, mode="experience"))["cases"]
    except ValueError as error:
        cases = [dict(changes=change, error=str(error)) for change in candidates]
    return [_rule_sample(goal, first_seed, case) for case in cases]


async def run_rules(storage, pid, body):
    goal, grid, revision = body.goal, body.parameter, body.expected_source_revision
    if goal.persona is not None:
        raise ValueError(_RULE_PERSONA_UNSUPPORTED)
    with closing(RunLease(storage.project_dir(pid) / "runtime" / "canvas-experience")):
        with storage._lock:
            require_revision(storage, pid, revision)
            inputs = rule_inputs(storage, pid)
        config = inputs[1]
        values = []
        if grid:
            if grid.file != RULE_CONFIG or not _numeric(config.get(grid.target)) or config[grid.target] != grid.expected:
                raise FileConflictError("搜索参数的绑定或初值已改变，请重新读取工程")
            values = [value for value in grid.values() if value != grid.expected]
        candidates = [{}, *({grid.target: _typed(config[grid.target], value)} for value in values)]
        baseline, *attempts = await _rule_cases(goal, inputs, candidates, goal.first_seed)
        best, best_value, changes, trials = baseline, grid.expected if grid else None, {}, []
        for value, change, attempt in zip(values, candidates[1:], attempts):
            trials.append(ExperienceTrial(value=value, status=attempt.status, distance=attempt.distance,
                                          detail=attempt.detail))
            if attempt.distance is not None and (best.distance is None or attempt.distance < best.distance):
                best, best_value, changes = attempt, value, change
        holdout = None
        if best.distance is not None:
            [holdout] = await _rule_cases(goal, inputs, [changes], goal.first_seed + goal.seeds)
        with storage._lock:
            require_revision(storage, pid, revision)
            replacements = {RULE_CONFIG: config_bytes(config, grid.target, best_value)} if changes else {}
            report = ExperienceReport(id=new_id("experience"), source_revision=revision,
                candidate_revision=storage.source_revision(pid, replacements=replacements), goal=goal, parameter=grid,
                baseline=baseline, best=best, best_value=best_value, holdout=holdout, trials=trials)
            _save(storage, pid, SavedExperience(goal=goal, report=report))
        return report
