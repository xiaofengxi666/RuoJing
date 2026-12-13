"""Apply one uniform tariff to recorded live Web matrix usage, without making model requests."""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.benchmark import estimate_cost
from ruojing.benchmark_data import GRID_RUNTIME_FEATURES
from ruojing.harness_benchmark import ARMS


def price_matrix(report, *, input_price=None, output_price=None, cached_input_price=None, currency="CNY"):
    rates = dict(input=input_price, output=output_price, cached_input=cached_input_price)
    if any(rate is not None and (not math.isfinite(rate) or rate < 0) for rate in rates.values()):
        raise ValueError("单价须为非负有限数")
    if (input_price is None) != (output_price is None) or (cached_input_price is not None and input_price is None):
        raise ValueError("计价须同时提供输入和输出单价")
    if not isinstance(report, dict) or report.get("mode") != "live" or report.get("experiment") != "matrix":
        raise ValueError("只接受真实运行矩阵根目录的 report.json")
    stages = ("aa", *GRID_RUNTIME_FEATURES)
    planned = report["planned_trials"]
    if type(planned) is not int or planned < 1 or planned % (len(stages) * len(ARMS)):
        raise ValueError("计划运行数无效")
    per_arm = planned // (len(stages) * len(ARMS))
    complete = report.get("status") == "completed"
    if not complete:
        if report.get("status") != "incomplete" or report.get("stopped_after") not in stages:
            raise ValueError("运行中或意外中断的矩阵可能缺少已计费用量，不能汇总")
        stages = stages[:stages.index(report["stopped_after"]) + 1]
    experiments = report["experiments"]
    if report.get("complete") is not complete or set(experiments) != set(stages):
        raise ValueError("矩阵状态与阶段记录不一致")

    def cost(usage):
        return estimate_cost(usage, usage["prompt_tokens"] is not None and usage["completion_tokens"] is not None,
                             input_price, output_price, cached_tokens=usage["cached_prompt_tokens"],
                             cached_input_price=cached_input_price)

    rows, costs = [], {}
    for name in stages:
        stage = experiments[name]
        by_arm = stage["by_arm"]
        for arm in ARMS:
            row = by_arm[arm]
            if row["recorded_attempts"] != per_arm or row["expected_attempts"] != per_arm:
                raise ValueError("分组记录不完整，不能汇总")
            for field in ("model_requests", "prompt_tokens", "completion_tokens", "cached_prompt_tokens"):
                value = row[field]
                if value is not None and (type(value) is not int or value < 0):
                    raise ValueError("请求或 Token 计数无效")
            cached = row["cached_prompt_tokens"]
            if cached is not None and (row["prompt_tokens"] is None or cached > row["prompt_tokens"]):
                raise ValueError("缓存用量与输入 Token 不匹配")
            rows.append(row)
        baseline, candidate = (cost(by_arm[arm]) for arm in ARMS)
        comparable = (stage["complete"] and stage["usage_complete"] and stage["assertion_effect"]["complete"]
                      and None not in (baseline, candidate))
        costs[name] = dict(baseline=baseline, candidate=candidate,
                           candidate_minus_baseline=round(candidate - baseline, 8) if comparable else None)

    totals = {key: sum(row[key] for row in rows) if all(row[key] is not None for row in rows) else None
              for key in ("recorded_attempts", "model_requests", "prompt_tokens", "completion_tokens", "cached_prompt_tokens")}
    return dict(matrix_complete=complete, planned_trials=planned, recorded=totals, currency=currency,
                uniform_prices_per_million=rates, recorded_estimated_cost=cost(totals), estimated_cost_by_stage=costs)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="--runtime-matrix 输出的根报告 report.json")
    parser.add_argument("--input-price", type=float, help="每百万输入 Token 单价")
    parser.add_argument("--output-price", type=float, help="每百万输出 Token 单价")
    parser.add_argument("--cached-input-price", type=float, help="每百万命中缓存的输入 Token 单价")
    parser.add_argument("--currency", default="CNY")
    args = parser.parse_args(argv)
    try:
        report = json.loads(args.report.read_text("utf-8"))
        result = price_matrix(report, input_price=args.input_price, output_price=args.output_price,
                              cached_input_price=args.cached_input_price, currency=args.currency)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error) if type(error) is ValueError else "无法读取运行矩阵或报告结构不完整")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
