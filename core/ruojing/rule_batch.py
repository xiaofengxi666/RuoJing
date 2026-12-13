"""Run scripted Web rule episodes and search numeric configuration values."""
import json
import math
import time
from itertools import product
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .playtest_assets import read_json, source_revision
from .web_rules import RULE_CONFIG, read_rule_file, read_rules, run_rule_worker

PLAN_FILE = "playtests/balance.json"
BOT_FILE = "playtests/bots.js"
MAX_CANDIDATES = 32
MAX_EPISODES = 8192
MAX_STEPS = 2_000_000
MAX_SAFE_INTEGER = (1 << 53) - 1

Name = Annotated[str, Field(min_length=1, max_length=80)]
Rate = Annotated[float, Field(ge=0, le=1)]
Number = Annotated[int | float, Field(ge=-MAX_SAFE_INTEGER, le=MAX_SAFE_INTEGER)]
Action = Annotated[str, Field(max_length=40, pattern=r"^[a-zA-Z0-9_-]+$")]
Button = Annotated[str, Field(max_length=81, pattern=r"^#[a-zA-Z_][a-zA-Z0-9_-]*$")]


class EvolutionBrowser(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    device: Literal["mobile", "desktop"] = "mobile"
    start: Button
    controls: dict[Action, Button] = Field(min_length=2, max_length=4)
    win_text: str | None = Field(default=None, min_length=1, max_length=80)


class EvolutionPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    key: Action
    mechanics: list[Action] = Field(min_length=1, max_length=4)
    locked: list[Annotated[int, Field(ge=0, lt=24)]] = Field(default_factory=list, max_length=24)
    generations: int = Field(default=2, ge=1, le=4)
    width: int = Field(default=4, ge=1, lt=MAX_CANDIDATES)
    browser: EvolutionBrowser | None = None


class DifficultyProbe(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    actions: list[Action] = Field(default_factory=list, max_length=4)
    period: int = Field(default=1, ge=1, le=4)
    score_key: Name | None = None
    evolution: EvolutionPlan | None = None


class RuleBatchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    seed: int = Field(ge=0, le=4294967295)
    seeds: int = Field(ge=1, le=MAX_EPISODES)
    max_steps: int = Field(ge=1, le=8192)
    profiles: dict[Name, Annotated[list[Rate], Field(min_length=2, max_length=2)]] = Field(min_length=1, max_length=8)
    parameters: dict[Name, Annotated[list[Number], Field(min_length=1, max_length=16)]] = Field(
        default_factory=dict, max_length=8,
    )
    difficulty: DifficultyProbe | None = None

    @model_validator(mode="after")
    def validate_ranges(self):
        if any(low > high for low, high in self.profiles.values()):
            raise ValueError("通关率区间的下限必须小于或等于上限")
        if self.difficulty and (search := self.difficulty.evolution):
            if self.parameters:
                raise ValueError("关卡进化不能同时指定数值 parameters")
            if not self.difficulty.actions or self.difficulty.period != self.max_steps:
                raise ValueError("关卡进化需要 actions 且 period 覆盖完整局长 max_steps")
            if 1 + search.generations * search.width > MAX_CANDIDATES:
                raise ValueError(f"关卡进化含原版最多计划 {MAX_CANDIDATES} 个配置")
            if len(set(search.mechanics)) != len(search.mechanics) or len(set(search.locked)) != len(search.locked):
                raise ValueError("mechanics 和 locked 各自不能有重复项")
            if browser := search.browser:
                buttons = [browser.start, *browser.controls.values()]
                if set(browser.controls) != set(self.difficulty.actions) or len(set(buttons)) != len(buttons):
                    raise ValueError("browser.controls 需要逐一对应 actions，开始和操作按钮不能重复")
                if browser.win_text and (not self.difficulty.score_key or browser.win_text.count("{score}") != 1):
                    raise ValueError("win_text 需要 score_key 和一个 {score} 占位符")
        return self


def _candidates(plan, config, *, single_change=False):
    if not plan.parameters or not isinstance(config, dict):
        raise ValueError(f"数值求解需要 {RULE_CONFIG} 和待搜索的 parameters")
    names, choices = [], []
    for name, values in sorted(plan.parameters.items()):
        current = config.get(name)
        if type(current) not in (int, float) or not -MAX_SAFE_INTEGER <= current <= MAX_SAFE_INTEGER:
            raise ValueError(f"{RULE_CONFIG} 中缺少可搜索的数值字段 {name}")
        names.append(name)
        choices.append(list(dict.fromkeys([current, *values])))
    if single_change:
        changes = [{}] + [{name: value} for name, values in zip(names, choices, strict=True) for value in values[1:]]
        if len(changes) > MAX_CANDIDATES:
            raise ValueError(f"单参数候选（含当前配置）最多 {MAX_CANDIDATES} 个")
        return changes
    if math.prod(map(len, choices)) > MAX_CANDIDATES:
        raise ValueError(f"参数组合（含当前配置）最多 {MAX_CANDIDATES} 个")
    return [
        {name: value for name, value in zip(names, values, strict=True) if value != config[name]}
        for values in product(*choices)
    ]


def check_batch_budget(episodes, max_steps):
    if episodes > MAX_EPISODES or episodes * max_steps > MAX_STEPS:
        raise ValueError(f"批量预算最多 {MAX_EPISODES} 局、{MAX_STEPS} 步，请缩小种子、步数或参数范围")


def _target_distance(case, plan):
    distance = 0.0
    for profile, (low, high) in plan.profiles.items():
        rate = case["profiles"][profile]["win_rate"]
        distance += max(low - rate, rate - high, 0)
    return distance


async def run_rule_batch(game: Path, plan_path: Path | None = None, *, solve: bool = False) -> dict:
    started = time.monotonic()
    revision = source_revision(game)
    raw = (read_json(plan_path, limit=65536) if plan_path is not None
           else json.loads(read_rule_file(game, PLAN_FILE, 65536)))
    plan = RuleBatchPlan.model_validate(raw)
    source, config = read_rules(game)
    bots = read_rule_file(game, BOT_FILE, 65536)
    candidates = _candidates(plan, config) if solve else [{}]
    episodes = len(candidates) * len(plan.profiles) * plan.seeds
    check_batch_budget(episodes, plan.max_steps)
    report = await run_rule_worker(dict(source=source, config=config, bots=bots, candidates=candidates,
                                       profiles=sorted(plan.profiles), seed=plan.seed, seeds=plan.seeds,
                                       max_steps=plan.max_steps, paired=plan.difficulty is not None), batch=True)
    if source_revision(game) != revision:
        raise ValueError("批量仿真期间工程已修改，请对当前版本重新运行")

    cases = report["cases"]
    for case in cases:
        case["target_distance"] = _target_distance(case, plan)
        case["targets_met"] = case["target_distance"] == 0
    result = dict(ok=True, runtime="quickjs", revision=revision, episodes=episodes,
                  elapsed_ms=round((time.monotonic() - started) * 1000),
                  plan=plan.model_dump(exclude_none=True), baseline=cases[0])
    if solve:
        best = min(cases, key=lambda case: (case["target_distance"], len(case["changes"])))
        diff = [dict(file=RULE_CONFIG, key=name, before=config[name], after=value)
                for name, value in best["changes"].items()]
        result.update(candidates=cases[1:], best=best, diff=diff)
    return result
