"""Offline route rehearsal: replay a play_game scenario against src/rules.js on the browser's timing model.

Calibrating a real-time route (how long to hold right, when to jump) used to take one full browser
playtest per guess. This module converts the same scenario into logical ticks, replays it in QuickJS
under several timing jitters and parameter sweeps, and reports where the route breaks. It is not
playtest evidence: the final route still runs once through play_game.
"""
import itertools
import json
import random
import time
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .playtesting import (HOLD_LEAD_MS, KEYS, POST_STEP_MS, PlayScenario, check_expectation,
                          expectation_holds, planned_captures)
from .round_outcome import PHASE_FIELDS
from .web_rules import Scalar, StatePath, read_rule_file, read_rules, run_rule_worker

# Measured on the rooftop pilots (2026-11-30, 269 desktop steps): game time a step consumed beyond
# its own input windows. Sample 0 uses the medians; other samples draw uniformly from the ranges.
OVERHEAD_MS = (30, 50, 70)
AFTER_SCREENSHOT_MS = (140, 300, 400)
FieldName = Annotated[str, Field(min_length=1, max_length=40, pattern=r"^[\w-]+$")]
Selector = Annotated[str, Field(min_length=1, max_length=200)]


class InputMap(BaseModel):
    model_config = ConfigDict(extra="forbid")
    keys: dict[str, FieldName] = Field(default_factory=dict, max_length=16,
        description="按住的键 → 动作字段，如 {\"ArrowRight\":\"right\",\"Space\":\"jump\"}；按住期间该字段为 true")
    buttons: dict[Selector, FieldName] = Field(default_factory=dict, max_length=8,
        description="手机触屏按钮选择器 → 动作字段；touch 按住期间为 true")
    clicks: dict[Selector, dict[str, Scalar]] = Field(default_factory=dict, max_length=16,
        description="点击选择器 → 只在点击那一个 tick 发送的动作对象")
    start: list[str] = Field(min_length=1, max_length=4,
        description="开始或重开一局的选择器或键名；触发时以 seed 和 config 调用 createState")
    state_paths: dict[StatePath, StatePath] = Field(default_factory=dict, max_length=24,
        description="断言路径 → 规则状态路径；__ruojingInspect 字段名与规则状态不同时填写")

    @model_validator(mode="after")
    def known_keys(self):
        if unknown := set(self.keys) - set(KEYS):
            raise ValueError("keys 只能填试玩支持的键名：" + "、".join(sorted(unknown)))
        return self


class SweepAxis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    step: int = Field(ge=0, le=39, description="要试不同时长的步骤序号（从 0 开始）")
    values: list[Annotated[int, Field(ge=0, le=5000)]] = Field(min_length=2, max_length=16,
        description="依次尝试的 duration_ms")


class Rehearsal(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: PlayScenario = Field(description="与 play_game 相同的场景，可直接复制")
    seed: int = Field(ge=0, le=4294967295, description="游戏开局传给 createState 的种子，须与 main.js 一致")
    inputs: InputMap
    watch: list[StatePath] = Field(default_factory=list, max_length=6, description="每步额外显示的规则状态字段，如 player.x")
    samples: int = Field(8, ge=1, le=16, description="计时扰动样本数；第 0 个为中位时序")
    sweep: list[SweepAxis] = Field(default_factory=list, max_length=2, description="按步骤试多组时长，找出稳定通过的取值")
    tick_seconds: float | None = Field(None, gt=0, le=1, description="规则模块未导出 DT 时填写每 tick 秒数")
    config: Literal["auto", "tuning.json", "src/rules.json", "none"] = Field("auto",
        description="传给 createState 的 config 来源；auto 优先 src/rules.json，没有时用 tuning.json 的 value")

    @model_validator(mode="after")
    def bounded(self):
        if any(step.at_ms is not None for step in self.scenario.steps):
            raise ValueError("at_ms 依赖实时时钟，需用 play_game 实测，离线排练只支持相对时长")
        steps = len(self.scenario.steps)
        if any(axis.step >= steps for axis in self.sweep):
            raise ValueError("sweep.step 超出场景步骤范围")
        if len({axis.step for axis in self.sweep}) != len(self.sweep):
            raise ValueError("同一步骤只能有一个 sweep")
        for axis in self.sweep:
            step = self.scenario.steps[axis.step]
            if step.action not in {"key", "wait", "touch", "click"}:
                raise ValueError("sweep 只能调整 key/wait/touch/click 步骤的时长")
        combos = 1
        for axis in self.sweep:
            combos *= len(axis.values)
        if combos * self.samples > 512:
            raise ValueError("sweep 组合数 × samples 不能超过 512")
        return self


def _held(names, inputs: InputMap) -> dict:
    return {inputs.keys[name]: True for name in names if name in inputs.keys}


def _step_segments(step, inputs: InputMap, phase: float, unmapped: set) -> list:
    """[ms, action, reset_phase, first_tick_action] windows in the order play_game dispatches them."""
    held = list(step.hold)
    unmapped.update(f"键 {key}" for key in held if key not in inputs.keys)
    if step.end_x is not None or step.button == "right" or step.allow_blocked:
        unmapped.add(f"未模拟操作 {step.label}")
    segments = [[HOLD_LEAD_MS, _held(held, inputs), None, None]] if held else []
    base = _held(held, inputs)
    target = step.key if step.action == "key" else step.selector
    if step.action == "key" and step.key in inputs.start or step.action in {"click", "touch"} and target in inputs.start:
        segments.append([step.duration_ms, base, phase, None])
    elif step.action == "key":
        if step.key not in inputs.keys:
            unmapped.add(f"键 {step.key}")
        segments.append([step.duration_ms, _held([*held, step.key], inputs), None, None])
    elif step.action == "touch" and target in inputs.buttons:
        segments.append([step.duration_ms, {**base, inputs.buttons[target]: True}, None, None])
    elif step.action in {"click", "touch"} and target in inputs.clicks:
        segments.append([step.duration_ms, base, None, {**base, **inputs.clicks[target]}])
    elif step.action in {"click", "touch"}:
        unmapped.add(f"{step.action} {target or f'({step.x:g}, {step.y:g})'}")
        segments.append([step.duration_ms, base, None, None])
    elif step.action == "wait":
        segments.append([step.duration_ms, base, None, None])
    return segments


def build_variant(steps, inputs: InputMap, durations: dict, rng: random.Random | None, unmapped: set) -> list:
    """rng=None gives the median timing; otherwise overheads and the start phase are drawn per step."""
    def pick(low_mid_high):
        low, mid, high = low_mid_high
        return mid if rng is None else rng.uniform(low, high)

    shots = planned_captures(steps)
    variant, carry = [], 0.0
    for index, step in enumerate(steps):
        if index in durations:
            step = step.model_copy(update={"duration_ms": durations[index]})
        phase = .5 if rng is None else rng.random()
        segments = ([[carry, {}, None, None]] if carry else []) + _step_segments(step, inputs, phase, unmapped)
        overhead = pick(OVERHEAD_MS)
        segments.append([POST_STEP_MS + overhead, {}, None, None])
        variant.append(segments)
        carry = max(0.0, pick(AFTER_SCREENSHOT_MS) - overhead) if index in shots else 0.0
    return variant


def judge(steps, inputs: InputMap, rows: list) -> list:
    """Evaluate each state assertion on rule state at the step's observation point."""
    results, previous = [], {}
    for index, (step, row) in enumerate(zip(steps, rows, strict=True)):
        values = row["values"] if row else {}
        expect = step.expect
        if expect is None:
            result = None
        elif expect.source != "state":
            result = dict(status="unmodeled", reason="已确认事件需要真实试玩" if expect.source == "event" else "文本断言需要真实页面")
        else:
            path = inputs.state_paths.get(expect.path, expect.path)
            cell = values.get(path)
            if row is None or cell is None or cell.get("missing"):
                result = dict(status="unmodeled", path=path,
                              reason="本局尚未开始" if row is None else f"规则状态没有 {path}")
            elif expect.win_guard is not None:
                fields = {key: item["value"] for key in PHASE_FIELDS
                          if (item := values.get(inputs.state_paths.get(key, key))) and "value" in item}
                if not expect.win_guard.keys() <= fields.keys():
                    result = dict(status="unmodeled", path=path, reason="规则状态缺少获胜锁要求的结算阶段")
                else:
                    passed = check_expectation(expect, {}, {"state": fields})["passed"]
                    result = dict(status="passed" if passed else "failed", path=path, actual=cell["value"])
            elif expect.operator in {"changed", "unchanged"} and "value" not in previous.get(path, {}):
                result = dict(status="unmodeled", path=path, reason="缺少可比的上一步规则状态")
            else:
                actual = cell["value"]
                prior = previous.get(path) or {}
                before = prior.get("value") if not prior.get("missing") else None
                passed = expectation_holds(expect.operator, expect.value, actual, before, tolerance=expect.tolerance,
                                           previous_null="value" in prior and not prior.get("missing") and before is None)
                result = dict(status="passed" if passed else "failed", path=path, actual=actual, previous=before)
        results.append(result)
        previous = values
    return results


def load_config(game: Path, choice: str | None):
    """The config the browser passes to createState: src/rules.json, or the values in tuning.json."""
    def tuning():
        data = json.loads(read_rule_file(game, "tuning.json", 65536))
        params = data.get("parameters") if isinstance(data, dict) else None
        if not isinstance(params, list) or not all(isinstance(p, dict) and isinstance(p.get("id"), str) for p in params):
            raise ValueError("tuning.json 需要 parameters 数组，每项含 id 与 value")
        return {p["id"]: p.get("value") for p in params}

    if choice == "none":
        return None, "none"
    if choice == "tuning.json" or choice is None and not (game / "src/rules.json").exists() and (game / "tuning.json").exists():
        return tuning(), "tuning.json"
    _, config = read_rules(game)
    return config, "src/rules.json" if config is not None else "none"


def _status(checks, unmapped):
    if unmapped:
        return "unmapped"
    states = {check["status"] for check in checks if check}
    if not states:
        return "no_goal"
    if "unmodeled" in states:
        return "unmodeled"
    return "failed" if "failed" in states else "passed"


def _summary(group, unmapped):
    statuses = [_status(checks, unmapped) for checks in group]
    counts = {key: statuses.count(key) for key in ("passed", "failed", "unmodeled", "no_goal", "unmapped")}
    counts["evaluated"] = counts["passed"] + counts["failed"]
    # Don't reward a route for only being observable under favourable timing.
    rate = counts["passed"] / len(group) if counts["evaluated"] == len(group) else None
    median = {"passed": True, "failed": False}.get(statuses[0])
    failures = [next(i for i, check in enumerate(checks) if check and check["status"] == "failed")
                for checks, status in zip(group, statuses) if status == "failed"]
    return dict(sample_counts=counts, pass_rate=rate, median_passed=median), failures


async def rehearse(game: Path, args: Rehearsal) -> dict:
    started = time.monotonic()
    source, _ = read_rules(game)
    config, used_config = load_config(game, None if args.config == "auto" else args.config)
    steps = args.scenario.steps
    unmapped: set[str] = set()
    targets = [s.expect.path for s in steps if s.expect and s.expect.source == "state"]
    if any(s.expect and s.expect.win_guard is not None for s in steps):
        targets.extend(PHASE_FIELDS)
    paths = list(dict.fromkeys([*args.watch, *(args.inputs.state_paths.get(key, key) for key in targets)]))
    combos = [dict(zip((a.step for a in args.sweep), values))
              for values in itertools.product(*(a.values for a in args.sweep))] if args.sweep else []
    cases = [{}] + combos
    variants = []
    for durations in cases:
        for sample in range(args.samples):
            rng = None if sample == 0 else random.Random(f"{args.seed}:{sample}")
            variants.append(build_variant(steps, args.inputs, durations, rng, unmapped))
    result = await run_rule_worker(dict(source=source, config=config, seed=args.seed, paths=paths,
                                        variants=variants, tick_seconds=args.tick_seconds), mode="rehearse")
    dt = result["tick_seconds"]
    outcomes = []
    for offset in range(0, len(variants), args.samples):
        group = [judge(steps, args.inputs, rows) for rows in result["variants"][offset:offset + args.samples]]
        outcomes.append((group, *_summary(group, unmapped)))
    group, summary, failures = outcomes[0]
    median_rows = result["variants"][0]
    rate = summary["pass_rate"]
    report = dict(
        runtime="quickjs", tick_seconds=dt, config=used_config, seed=args.seed, samples=args.samples,
        verdict="abstain" if rate is None else "stable" if rate == 1 else "fragile" if summary["median_passed"] else "fails",
        **summary,
        steps=[_step_view(i, step, row, check, group, args.watch, dt, unmapped)
               for i, (step, row, check) in enumerate(zip(steps, median_rows, group[0], strict=True))],
    )
    if failures:
        first = min(failures)
        report["first_failure"] = dict(step=first, label=steps[first].label,
                                       samples_failing=sum(1 for i in failures if i == first))
    if unmodeled := sorted({i for checks in group for i, check in enumerate(checks)
                            if check and check["status"] == "unmodeled"}):
        report["unmodeled_checks"] = unmodeled
    if unmapped:
        report["unmapped_inputs"] = sorted(unmapped)
    if combos:
        ranked = []
        for durations, (_, combo, fails) in zip(combos, outcomes[1:], strict=True):
            if combo["pass_rate"] is None:
                continue
            ranked.append(dict(durations={str(k): v for k, v in durations.items()}, **combo,
                               **({"first_failure_step": min(fails)} if fails else {})))
        ranked.sort(key=lambda row: (-row["pass_rate"], -row["median_passed"]))
        report["sweep"] = dict(combinations=len(combos), abstained=len(combos) - len(ranked),
                               stable=sum(r["pass_rate"] == 1 for r in ranked), best=ranked[:8])
    report["elapsed_ms"] = round((time.monotonic() - started) * 1000)
    report["note"] = ("离线排练按 play_game 的计时模型在 QuickJS 中重放 src/rules.js，扰动样本模拟真实浏览器的帧时序误差。"
                      "缺少断言、输入未映射或样本无法完整评估时弃权，可在 sample_counts 查看原因。"
                      "通过率只描述本组扰动样本，实际试玩需用 play_game 留证。"
                      "只覆盖规则状态，渲染、DOM、输入绑定与 main.js 中的逻辑不在此检查。")
    return report


def _step_view(index, step, row, check, group, watch, dt, unmapped) -> dict:
    view = dict(step=index, label=step.label, action=step.action)
    if check:
        view["check"] = (dict(status="unmapped", reason="存在未映射的操作，无法核对本步断言")
                         if unmapped else check)
        stats, _ = _summary([[checks[index]] for checks in group], unmapped)
        view["check_pass_rate"] = stats["pass_rate"]
        view["check_counts"] = stats["sample_counts"]
    if row is None:
        view["state"] = "not_started"
        return view
    view["t"] = round(row["ticks"] * dt, 3)
    if values := {path: row["values"][path].get("value") for path in watch if not row["values"][path].get("missing")}:
        view["watch"] = values
    if row["events"]:
        view["events"] = row["events"]
    return view
