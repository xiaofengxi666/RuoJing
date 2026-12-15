"""Run the DSL pilot with an independent browser oracle and real model metering."""
import argparse
import asyncio
import getpass
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.agent_features import AGENT_FEATURES, parse_agent_overrides  # noqa: E402
from ruojing.config import DEFAULTS  # noqa: E402
from ruojing import benchmark_snapshot
from ruojing.dsl_benchmark import CANDIDATE_SUFFIX, SUITES  # noqa: E402
from ruojing.model_policy import REASONING_EFFORTS, RESPONSES_MODES  # noqa: E402

# 可在 DSL 开关对照中切换的运行开关；其余设置在两组之间保持一致。
SETTING_KEYS = tuple(key for key, feature in AGENT_FEATURES.items() if feature.dsl_comparison and key in DEFAULTS["agent"])


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("self-check", "live"), default="self-check")
    parser.add_argument("--suite", choices=tuple(SUITES), default="pilot")
    parser.add_argument("--check-model", action="store_true", help="Only check whether the requested model is listed")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--case", action="append", dest="cases")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-steps", type=int, default=32)
    parser.add_argument("--max-requests", type=int, default=48)
    parser.add_argument("--retry-transient", action="store_true",
                        help="遇到临时 HTTP 或响应输出前的连接故障最多重试一次，每次尝试计入 --max-requests")
    parser.add_argument("--compare-repair-tools", action="store_true", help="在修复题上单独对照常规与精简工具集")
    parser.add_argument("--max-run-tokens", type=int, default=1200000)
    parser.add_argument("--quality", choices=("low", "medium", "high"), default="high",
                        help="Production profile; prototype scope is fixed for every arm")
    parser.add_argument("--max-output-tokens", type=int, default=8000)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--browser", default=os.environ.get("RUOJING_BROWSER", ""))
    parser.add_argument("--url", default=os.environ.get("RJ_TEST_URL", ""))
    parser.add_argument("--model", default=os.environ.get("RJ_TEST_MODEL", ""))
    parser.add_argument("--reasoning-effort", choices=REASONING_EFFORTS, default="off",
                        help="Ultra 和持续推理使用 OpenAI Responses 协议")
    parser.add_argument("--arms", nargs="+", choices=("web", "dsl", "ts"))
    parser.add_argument("--currency", default="USD")
    parser.add_argument("--price-source", default="")
    parser.add_argument("--input-price", type=float)
    parser.add_argument("--cached-input-price", type=float)
    parser.add_argument("--output-price", type=float)
    parser.add_argument("--baseline-agent-setting", action="append", default=[], metavar="KEY=VALUE",
                        help="设置基线，候选组继承基线后再应用 --compare-agent-setting，也可用于 --compare-repair-tools")
    parser.add_argument("--compare-agent-setting", action="append", default=[], metavar="KEY=VALUE",
                        help="开关对照：--arms 只写一种 DSL 写法，候选组 <写法>-candidate 只改这些运行开关；可选 "
                             + "、".join(SETTING_KEYS))
    args = parser.parse_args(argv)
    if args.arms is None:
        args.arms = ["dsl"] if args.suite == "repair" else ["web", "dsl", "ts"]
    if args.suite == "repair" and args.arms != ["dsl"]:
        parser.error("--suite repair 提供 .rj 修复题，使用 --arms dsl")
    if len(set(args.arms)) != len(args.arms):
        parser.error("--arms must contain unique arms")
    try:
        args.baseline_agent_settings = parse_agent_overrides(args.baseline_agent_setting, SETTING_KEYS, require_change=False)
        args.compare_agent_settings = parse_agent_overrides(args.compare_agent_setting, SETTING_KEYS,
                                                           baseline=args.baseline_agent_settings)
    except ValueError as error:
        parser.error(str(error))
    if args.compare_repair_tools and (args.suite != "repair" or args.compare_agent_settings):
        parser.error("--compare-repair-tools 用于 --suite repair，单独比较工具集")
    if args.baseline_agent_settings and not (args.compare_agent_settings or args.compare_repair_tools):
        parser.error("--baseline-agent-setting 需要配合 --compare-agent-setting 或 --compare-repair-tools")
    if args.compare_agent_settings or args.compare_repair_tools:
        if len(args.arms) != 1 or args.arms[0] not in {"dsl", "ts"}:
            parser.error("--compare-agent-setting 需要 --arms 只写 dsl 或 ts 一种写法")
        args.arms = [args.arms[0], args.arms[0] + CANDIDATE_SUFFIX]
    elif args.mode == "live" and ("web" not in args.arms or len(args.arms) < 2):
        parser.error("Live comparison needs --compare-agent-setting or the web baseline and at least one candidate")
    if min(args.repeat, args.max_steps, args.max_requests, args.max_run_tokens, args.max_output_tokens, args.timeout) < 1:
        parser.error("Budgets and repeat must be positive")
    if args.mode == "live" and not args.check_model and args.output:
        if not args.url or not args.model:
            parser.error("Live mode needs --url / --model (or RJ_TEST_URL / RJ_TEST_MODEL)")
        child = benchmark_snapshot.launch(__file__, args.output, argv)
        if child is not None:
            return child
    if args.check_model or args.mode == "live":
        if not args.url or not args.model:
            parser.error("Live mode needs --url / --model (or RJ_TEST_URL / RJ_TEST_MODEL)")
        key = os.environ.get("RJ_TEST_KEY") or getpass.getpass("Model API key (kept in memory): ")
        config = dict(base_url=args.url, model=args.model, api_key=key, temperature=0,
                      max_tokens=args.max_output_tokens, reasoning_effort=args.reasoning_effort)
        if args.reasoning_effort in RESPONSES_MODES:
            config["protocol"] = "openai_responses"
    else:
        config = None
    if args.check_model:
        import httpx
        try:
            response = httpx.get(args.url.rstrip("/") + "/models", headers={"Authorization": "Bearer " + key},
                                 timeout=30, trust_env=False)
            response.raise_for_status()
            listed = [item.get("id") for item in response.json().get("data", [])]
            print(f"Requested model: {args.model}; listed: {args.model in listed}")
            print("Available model IDs: " + ", ".join(str(item) for item in listed))
            return 0 if args.model in listed else 1
        except httpx.HTTPError as error:
            print(f"Model check failed: {type(error).__name__}; status={getattr(getattr(error, 'response', None), 'status_code', None)}")
            return 1
    if args.output is None:
        parser.error("--output is required")
    for price in (args.input_price, args.cached_input_price, args.output_price):
        if price is not None and (price < 0 or not __import__("math").isfinite(price)):
            parser.error("Prices must be finite and nonnegative")
    from ruojing.dsl_benchmark import execute
    return asyncio.run(execute(args, config))


if __name__ == "__main__":
    raise SystemExit(main())
