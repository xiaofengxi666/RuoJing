"""Design-time difficulty checks on paired game seeds, never live player adjustments."""
import hashlib
import json
import re
from itertools import product
from pathlib import Path

from .history import manifest_revision
from .playtest_assets import source_manifest, source_revision
from .rule_batch import BOT_FILE, PLAN_FILE, RuleBatchPlan, _candidates, check_batch_budget
from .rule_evolution import assess_improvement, contrast_routes, evolve, opening_stats, read_level
from .web_rules import RULE_CONFIG, read_rule_file, read_rules, run_rule_worker

PLAYERS = ("novice", "casual", "skilled")


def _patterns(plan):
    if plan.difficulty is None:
        raise ValueError(f"请先在 {PLAN_FILE} 中配置 difficulty")
    if set(plan.profiles) != set(PLAYERS) or plan.seeds < 32:
        raise ValueError("难度对照需要 novice、casual、skilled 三档和每档至少 32 个种子")
    if any(not re.fullmatch(r"[\w-]+", name) for name in plan.parameters):
        raise ValueError("难度调参字段名只能含字母、数字、下划线与连字符")
    bands = [plan.profiles[name] for name in PLAYERS]
    if any(lower > upper for left, right in zip(bands, bands[1:]) for lower, upper in zip(left, right)):
        raise ValueError("三档通关率目标的上下限应按熟练程度递增或持平")
    actions, period = plan.difficulty.actions, plan.difficulty.period
    if not actions and (plan.difficulty.score_key or period != 1):
        raise ValueError("指定 score_key 或 period 时需要提供 actions")
    if actions and (len(set(actions)) != len(actions) or len(actions) < 2 or period > plan.max_steps
                    or len(actions) ** period > 16):
        raise ValueError("需至少两种不同操作，周期不能超过步数，最多枚举 16 条固定走法")
    return [list(route) for route in product(actions, repeat=period)]


def _strategy(scores, patterns, seed):
    if not patterns:
        return dict(status="not_tested")
    best = [max((value for value in results if value is not None), default=None)
            for results in zip(*scores.values(), strict=True)]
    winnable = [index for index, value in enumerate(best) if value is not None]
    result = dict(tested=len(patterns), winnable=len(winnable))
    if len(winnable) < 2:
        return dict(result, status="insufficient")
    closest = None
    for number, actions in enumerate(patterns):
        values = scores[f"fixed:{number}"]
        misses = [index for index in winnable if values[index] != best[index]]
        matched = len(winnable) - len(misses)
        if not misses:
            return dict(result, status="dominant", actions=actions, matched=matched)
        if closest is None or matched > closest["matched"]:
            index = misses[0]
            closest = dict(actions=actions, matched=matched, miss=dict(
                seed=(seed + index) & 0xffffffff, actual=values[index], best=best[index]))
    return dict(result, status="not_found", **closest)


def _diagnose(case, plan, patterns, seed):
    if "error" in case:
        return dict(case, issues=["invalid_variant"])
    rows = case["profiles"]
    unfinished = sum(row["unfinished"] for row in rows.values())
    scores = {name: row.pop("scores") for name, row in rows.items()}
    case["profiles"] = {name: rows[name] for name in PLAYERS}
    if unfinished:
        for row in case["profiles"].values():
            if row["unfinished"]:
                row["win_rate"] = None
        case.update(issues=["unfinished"], unfinished=unfinished, strategy=dict(status="unverified"))
        return case
    issues = []
    for name in PLAYERS:
        low, high = plan.profiles[name]
        rate = rows[name]["win_rate"]
        verdict = "too_hard" if rate < low else "too_easy" if rate > high else "in_band"
        rows[name]["assessment"] = verdict
        if verdict != "in_band":
            issues.append(f"{name}:{verdict}")
    if not rows["novice"]["win"] < rows["casual"]["win"] < rows["skilled"]["win"]:
        issues.append("skill_order")
    strategy = _strategy(scores, patterns, seed)
    if strategy["status"] in {"dominant", "insufficient"}:
        issues.append("strategy:" + strategy["status"])
    if patterns and plan.difficulty.period == plan.max_steps and strategy["winnable"] < plan.seeds:
        issues.append("no_winning_route")
    if plan.difficulty.evolution:
        case["openings"] = opening_stats(scores, patterns, seed)
    case.update(issues=issues, strategy=strategy)
    return case


def _normalized_revision(files, config):
    canonical = json.dumps(config, sort_keys=True, allow_nan=False).encode()
    return manifest_revision({**files, RULE_CONFIG: {"hash": hashlib.sha256(canonical).hexdigest()}})


async def run_difficulty(game: Path, *, recheck: dict | None = None) -> dict:
    files = source_manifest(game)
    revision = manifest_revision(files)
    plan = RuleBatchPlan.model_validate_json(read_rule_file(game, PLAN_FILE, 65536))
    patterns = _patterns(plan)
    source, config = read_rules(game)
    bots = read_rule_file(game, BOT_FILE, 65536)
    search = plan.difficulty.evolution
    candidates = _candidates(plan, config, single_change=True) if plan.parameters else [{}]
    planned = 1 + search.width * search.generations if search else len(candidates)
    per_case = (len(PLAYERS) + len(patterns)) * plan.seeds
    check_batch_budget(per_case * (planned + (4 if planned > 1 else 1)), plan.max_steps)
    holdout = (plan.seed + plan.seeds) & 0xffffffff
    report = dict(runtime="quickjs", revision=revision, seed=plan.seed, holdout_seed=holdout, seeds=plan.seeds,
                  targets=plan.profiles, score_key=plan.difficulty.score_key, episodes=0)
    if search:
        report["evolution"] = search.model_dump(exclude_none=True)

    async def play(seed, changes, *, trace_routes=()):
        result = await run_rule_worker(dict(source=source, config=config, bots=bots, profiles=PLAYERS,
                                            patterns=patterns, score_key=plan.difficulty.score_key,
                                            trace_routes=trace_routes,
                                            allowed_actions=plan.difficulty.actions if search else None,
                                            candidates=changes, seed=seed, seeds=plan.seeds,
                                            max_steps=plan.max_steps), batch=True)
        if source_revision(game) != revision:
            raise ValueError("难度对照期间工程已修改，结果已失效")
        report["episodes"] += sum(case.get("attempted", per_case) for case in result["cases"])
        return [_diagnose(case, plan, patterns, seed) for case in result["cases"]]

    if recheck is not None:
        if recheck.get("status") != "suggested" or _normalized_revision(files, config) != recheck["expected_source"]:
            return dict(report, status="unexpected_edit")
        for name, seed in (("selection", plan.seed), ("holdout", holdout)):
            expected = recheck[name]["selected"]
            trace = name == "holdout" and search and search.browser
            routes = contrast_routes(expected["openings"]) if trace else []
            actual, = await play(seed, [{}], trace_routes=routes)
            report[name] = actual
            if actual["issues"] or actual["result_sha256"] != expected["result_sha256"]:
                return dict(report, status="not_reproduced")
            if trace and (routes != contrast_routes(actual["openings"]) or len(actual.get("traces", [])) != 4):
                return dict(report, status="not_reproduced")
        return dict(report, status="verified")

    if search:
        original = read_level(config, search)
    baseline, *trials = await play(plan.seed, candidates)
    rejected = [dict(changes=case["changes"], issues=case["issues"],
                     wins={name: row["win"] for name, row in case["profiles"].items()})
                for case in trials if case["issues"]]
    report.update(selection=dict(baseline=baseline, candidates=len(trials), rejected=rejected), diff=[])
    if baseline.get("unfinished"):
        return dict(report, status="unverified")
    if not search and not baseline["issues"]:
        control, = await play(holdout, [{}])
        report["holdout"] = dict(baseline=control)
        return dict(report, status="holdout_failed" if control["issues"] else "balanced")

    def margin(case):
        return min(min(row["win_rate"] - plan.profiles[name][0], plan.profiles[name][1] - row["win_rate"])
                   for name, row in case["profiles"].items())

    if search:
        selected = await evolve(plan, original, report["selection"], play)
    else:
        selected = max((case for case in trials if not case["issues"]), key=margin, default=None)
    if not selected:
        return dict(report, status="no_candidate")
    report["selection"]["selected"] = selected
    changes = selected["changes"]
    control, validation = await play(holdout, [{}, changes])
    if search:
        assess_improvement(control, validation, plan.seeds)
    report["holdout"] = dict(baseline=control, selected=validation)
    if control.get("unfinished") or validation["issues"]:
        return dict(report, status="holdout_failed")
    key, value = next(iter(changes.items()))
    report["diff"] = [dict(file=RULE_CONFIG, key=key, before=config[key], after=value)]
    return dict(report, status="suggested", expected_source=_normalized_revision(files, {**config, **changes}))
