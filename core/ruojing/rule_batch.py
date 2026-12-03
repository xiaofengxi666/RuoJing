"""Run scripted Web rule episodes and search numeric configuration values."""
import json
import math
import time
from itertools import product
from pathlib import Path
from typing import Annotated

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


class RuleBatchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    seed: int = Field(ge=0, le=4294967295)
    seeds: int = Field(ge=1, le=MAX_EPISODES)
    max_steps: int = Field(ge=1, le=8192)
    profiles: dict[Name, Annotated[list[Rate], Field(min_length=2, max_length=2)]] = Field(min_length=1, max_length=8)
    parameters: dict[Name, Annotated[list[Number], Field(min_length=1, max_length=16)]] = Field(
        default_factory=dict, max_length=8,
    )

    @model_validator(mode="after")
    def validate_ranges(self):
        if any(low > high for low, high in self.profiles.values()):
            raise ValueError("通关率区间的下限必须小于或等于上限")
        return self


def _candidates(plan, config):
    if not plan.parameters or not isinstance(config, dict):
        raise ValueError(f"数值求解需要 {RULE_CONFIG} 和待搜索的 parameters")
    names, choices = [], []
    for name, values in sorted(plan.parameters.items()):
        current = config.get(name)
        if type(current) not in (int, float) or not -MAX_SAFE_INTEGER <= current <= MAX_SAFE_INTEGER:
            raise ValueError(f"{RULE_CONFIG} 中缺少可搜索的数值字段 {name}")
        names.append(name)
        choices.append(list(dict.fromkeys([current, *values])))
    if math.prod(map(len, choices)) > MAX_CANDIDATES:
        raise ValueError(f"参数组合（含当前配置）最多 {MAX_CANDIDATES} 个")
    return [
        {name: value for name, value in zip(names, values, strict=True) if value != config[name]}
        for values in product(*choices)
    ]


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
    if episodes > MAX_EPISODES or episodes * plan.max_steps > MAX_STEPS:
        raise ValueError(f"批量预算最多 {MAX_EPISODES} 局、{MAX_STEPS} 步，请缩小种子、步数或参数范围")
    report = await run_rule_worker(dict(source=source, config=config, bots=bots, candidates=candidates,
                                       profiles=sorted(plan.profiles), seed=plan.seed, seeds=plan.seeds,
                                       max_steps=plan.max_steps), batch=True)
    if source_revision(game) != revision:
        raise ValueError("批量仿真期间工程已修改，请对当前版本重新运行")

    cases = report["cases"]
    for case in cases:
        case["target_distance"] = _target_distance(case, plan)
        case["targets_met"] = case["target_distance"] == 0
    result = dict(ok=True, runtime="quickjs", revision=revision, episodes=episodes,
                  elapsed_ms=round((time.monotonic() - started) * 1000),
                  plan=plan.model_dump(), baseline=cases[0])
    if solve:
        best = min(cases, key=lambda case: (case["target_distance"], len(case["changes"])))
        diff = [dict(file=RULE_CONFIG, key=name, before=config[name], after=value)
                for name, value in best["changes"].items()]
        result.update(candidates=cases[1:], best=best, diff=diff)
    return result
