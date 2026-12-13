"""Frozen offline runtime crossover. Scripted choices are not evidence of live model quality."""
import argparse
import asyncio
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import benchmark_snapshot
from ruojing.benchmark import _rollup, expected_check_names, expected_seed_result, run_case, save, suite
from ruojing.benchmark_data import GRID_MEMORIES, GRID_RUNTIME_FEATURES, valid_grid_selection
from ruojing.config import Settings
from ruojing.engines.web import WebEngine
from ruojing.harness_benchmark import ARMS, EVALUATED_RUN_STATUSES, conditions, execution_order, provenance
from ruojing.harness_check import validate
from ruojing.llm import ChatResult, ToolCall
from ruojing.model_policy import estimate_text_tokens, estimate_tokens
from ruojing.runtime.harness import digest, load_harness

EXPERIMENTS = ("aa", *GRID_RUNTIME_FEATURES, "combined")


def experiment_settings(experiment):
    if experiment not in EXPERIMENTS:
        raise ValueError(f"未知实验：{experiment}")
    return {arm: {feature: arm == "candidate" and experiment in (feature, "combined") for feature in GRID_RUNTIME_FEATURES}
            for arm in ARMS}


SETTINGS = experiment_settings("combined")
EDITS = {
    "fix-restart": ("src/main.js", "x = 0; y = 0; render();", "x = 0; y = 0; moves = 0; render();"),
    "fix-mobile-layout": ("style.css", "@media(max-width:480px){main{width:440px;max-width:none}"
                          "button{min-width:28px;min-height:28px;padding:2px;font-size:12px}}",
                          "@media(max-width:480px){button{min-width:44px;min-height:44px}}"),
}
METRICS = ("attempts", "successes", "success_rate", "model_requests", "prompt_tokens", "completion_tokens",
           "total_tokens", "task_steps", "estimated_cost", "status_queries", "memory_shadow_runs", "memory_selection_changes")


class ScriptedRepair:
    def __init__(self, case_id):
        self.path, self.old, self.new = EDITS[case_id]
        self.sent = set()

    async def chat(self, messages, tools=None, **kwargs):
        exposed = {tool["function"]["name"] for tool in tools or []}
        calls = []

        def request(name, **payload):
            if name in exposed and name not in self.sent:
                self.sent.add(name)
                calls.append(ToolCall(name, name, json.dumps(payload, ensure_ascii=False)))

        if "read_file" in exposed and "read_file" not in self.sent:
            request("read_file", path=self.path)
            request("inspect_run_status")
        elif "edit_file" not in self.sent:
            if any(self.old in str(row.get("content")) for row in messages if row["role"] == "tool"):
                request("edit_file", path=self.path, edits=[dict(old=self.old, new=self.new)])
        elif "engine_validate" not in self.sent:
            request("engine_validate")
        else:
            request("engine_run")
        content = "" if calls else "受控修复流程结束，由独立断言判定结果。"
        serialized = json.dumps([vars(call) for call in calls], ensure_ascii=False) if calls else content
        return ChatResult(content=content, tool_calls=calls,
                          usage=dict(prompt_tokens=estimate_tokens(messages, tools),
                                     completion_tokens=estimate_text_tokens(serialized)))


def compare_controlled(rows, plan, cases, fingerprints, experiment="combined"):
    settings = experiment_settings(experiment)
    problems = []
    revisions = {}
    paired = {}
    if [(row["case"], row["repetition"], row["arm"]) for row in rows] != plan or not plan:
        problems.append("缺少、重复或错序的试验")
    if len(set(plan)) != len(plan) or any((case_id, number, arm) not in plan
            for case_id, number, _ in plan for arm in ARMS):
        problems.append("配对计划不完整")
    for row in rows:
        case_id, arm = row["case"], row["arm"]
        if arm not in ARMS or case_id not in cases:
            problems.append("计划外的任务或组别")
            continue
        case = cases[case_id]
        after, before = row.get("after") or {}, row.get("before") or {}
        checks = after.get("checks") or {}
        usage = row.get("usage") or {}
        matched = (row.get("mode") == "controlled" and not row.get("replayed") and not row.get("error_type")
                   and not row.get("timed_out") and not row.get("request_limit_hit")
                   and row.get("run_status") in EVALUATED_RUN_STATUSES and type(row.get("success")) is bool
                   and type((row.get("static") or {}).get("ok")) is bool and type(after.get("passed")) is bool
                   and row["success"] == (row["run_status"] == "completed" and row["static"]["ok"] and after["passed"])
                   and (not after["passed"] or all(checks.values()))
                   and row.get("agent_overrides") == settings[arm] and row.get("before_revision")
                   and row["before_revision"] == revisions.setdefault(case_id, row["before_revision"])
                   and all(row.get(key) == value for key, value in fingerprints.items())
                   and before.get("evaluated") and expected_seed_result(before, case["seed"])
                   and set(before["checks"]) == expected_check_names(["core"])
                   and after.get("evaluated") and set(checks) == expected_check_names(case["acceptance"])
                   and all(type(value) is bool for value in checks.values())
                   and row.get("usage_complete") and row.get("model_responses")
                   and all(type(usage.get(key)) is int and usage[key] >= 0 for key in ("prompt_tokens", "completion_tokens"))
                   and type(row.get("task_steps")) is int and row["task_steps"] >= 0
                   and valid_grid_selection(row)
                   and row.get("status_queries") == int(settings[arm]["inspect_run_status"])
                   and row.get("memory_shadow_runs") == int(settings[arm]["memory_shadow"]))
        if not matched:
            problems.append(f"{case_id}/{row['repetition']}/{arm}：条件、工具触发、计量或验收不完整")
        else:
            paired.setdefault((case_id, row["repetition"]), {})[arm] = row
    pairs = []
    for (case_id, number), arms in paired.items():
        if len(arms) != len(ARMS):
            continue
        baseline, candidate = (arms[arm] for arm in ARMS)
        original, applied = (row["memory_fixture_selection"] for row in (baseline, candidate))
        if not settings["candidate"]["memory_hybrid"] and original != applied:
            problems.append(f"{case_id}/{number}：未启用混合排序但实际入选记忆或顺序发生变化")
        token_delta = sum(candidate["usage"][key] - baseline["usage"][key] for key in ("prompt_tokens", "completion_tokens"))
        pairs.append(dict(case=case_id, repetition=number, token_delta=token_delta,
                          added=sorted(set(applied) - set(original)), removed=sorted(set(original) - set(applied)),
                          selection_changed=original != applied))
    summaries = {}
    for arm in ARMS:
        summary = _rollup([row for row in rows if row["arm"] == arm]) if not problems else {}
        summaries[arm] = {key: summary[key] if not problems else None for key in METRICS}
    delta = {}
    for key in METRICS:
        baseline, candidate = (summaries[arm][key] for arm in ARMS)
        delta[key] = round(candidate - baseline, 8) if None not in (baseline, candidate) else None
    return dict(complete=not problems, problems=problems, by_arm=summaries, candidate_minus_baseline=delta,
                pairs=pairs if not problems else [])


async def run(output, browser, repeat, input_price, output_price, experiment="combined"):
    settings = experiment_settings(experiment)
    spec = suite()
    cases = {case["id"]: case for case in spec["cases"] if case["id"] in EDITS}
    pairs = [(case_id, index + 1) for case_id in EDITS for index in range(repeat)]
    plan = [(case_id, number, arm) for index, (case_id, number) in enumerate(pairs) for arm in execution_order(index)]
    config = dict(model="controlled-local", temperature=0, max_tokens=4096)
    options = SimpleNamespace(max_requests=10, timeout=120, currency="CNY", input_price=input_price, output_price=output_price,
                              execution_mode="expert", production_route="engine", quality="medium", max_run_tokens=400000,
                              generation_options=dict(image=False, model3d=False), browser=browser,
                              compare_agent_settings=settings["candidate"], memory_fixture="grid-v1")
    harness = load_harness()
    validation = validate(harness, route=options.production_route)
    save(output / "harness-validation.json", validation)
    if not validation["ok"]:
        raise ValueError("Harness 校验失败，请检查 harness-validation.json")
    fixed = conditions(config, options)
    fingerprints = dict(**provenance(), harness_sha=harness.sha256, memory_fixture_sha=digest(GRID_MEMORIES),
                        suite_sha=spec["sha256"], conditions_sha=digest(fixed))
    rows = []
    report = dict(mode="controlled", complete=False, token_source="local_estimate", external_model_cost=0,
                  cost_source="simulation_per_million_CNY" if input_price is not None else "not_priced",
                  experiment=experiment, settings=settings, conditions=fixed, fingerprints=fingerprints, plan=plan,
                  browser_sha=benchmark_snapshot.file_hash(Path(browser)), **benchmark_snapshot.provenance(output))
    save(output / "report.json", report)
    for case_id, number, arm in plan:
        name = f"{case_id}-{number}-{arm}"
        folder = output / name
        folder.mkdir()
        row = await run_case(cases[case_id], spec, folder, browser, config, options, harness=harness,
                             agent_overrides=settings[arm], controlled_provider=ScriptedRepair(case_id))
        row.update(arm=arm, repetition=number, evidence=f"{name}/result.json", token_source=report["token_source"],
                   cost_source=report["cost_source"], external_model_cost=0)
        save(folder / "result.json", row)
        rows.append(row)
        print(experiment, name, row.get("run_status"), row.get("error_type"), row.get("success"), flush=True)
    report.update(compare_controlled(rows, plan, cases, fingerprints, experiment))
    report["trials"] = [{key: row.get(key) for key in ("case", "repetition", "arm", "success", "error_type", "evidence",
                                                     "usage", "task_steps", "estimated_cost", "status_queries", "memory_shadow_runs",
                                                     "memory_fixture_selection")}
                        for row in rows]
    save(output / "report.json", report)
    return report


async def run_matrix(output, browser, repeat, input_price, output_price):
    report = dict(mode="controlled", experiment="matrix", complete=False, problems=[], experiments={},
                  token_source="local_estimate", external_model_cost=0, **benchmark_snapshot.provenance(output))
    save(output / "report.json", report)
    for experiment in EXPERIMENTS:
        folder = output / experiment
        folder.mkdir()
        result = await run(folder, browser, repeat, input_price, output_price, experiment)
        report["experiments"][experiment] = dict(report=f"{experiment}/report.json", by_arm=result["by_arm"],
                                                candidate_minus_baseline=result["candidate_minus_baseline"])
        report["problems"].extend(f"{experiment}: {problem}" for problem in result["problems"])
        save(output / "report.json", report)
        if not result["complete"]:
            return report
    report["complete"] = True
    save(output / "report.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description="本地脚本 A/B；Token 为估算值，价格仅用于模拟，不请求外部模型。")
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--experiment", choices=(*EXPERIMENTS, "matrix"), default="combined",
                        help="默认三项联合；matrix 在同一冻结版本上运行 A/A、三项独立对照及联合对照")
    parser.add_argument("--browser")
    parser.add_argument("--input-price", type=float, help="模拟输入单价（元/百万 Token）")
    parser.add_argument("--output-price", type=float, help="模拟输出单价（元/百万 Token）")
    args = parser.parse_args()
    rates = (args.input_price, args.output_price)
    if args.repeat < 1 or (any(rate is not None for rate in rates)
                           and not all(rate is not None and math.isfinite(rate) and rate >= 0 for rate in rates)):
        parser.error("重复次数须为正整数，模拟单价须同时给出两个非负有限数")
    output = args.output.resolve()
    code = benchmark_snapshot.launch(__file__, output)
    if code is not None:
        return code
    browser = args.browser or WebEngine(Settings(output / "discovery/settings.json")).browser()
    if not browser or not Path(browser).is_file():
        parser.error("需要可用的 Edge/Chrome，可用 --browser 显式指定")
    if args.experiment == "matrix":
        report = asyncio.run(run_matrix(output, browser, args.repeat, *rates))
    else:
        report = asyncio.run(run(output, browser, args.repeat, *rates, args.experiment))
    print(json.dumps({key: report[key] for key in ("complete", "problems", "by_arm", "candidate_minus_baseline", "experiments") if key in report},
                     ensure_ascii=False, indent=2))
    return 0 if report["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
