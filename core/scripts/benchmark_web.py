"""Run reproducible Web tasks; self-check never calls a model."""
import argparse
import asyncio
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.benchmark import execute, suite
from ruojing.config import Settings
from ruojing.engines.web import WebEngine


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=["self-check", "live"], default="self-check")
    parser.add_argument("--knowledge", choices=["off", "on", "compare"], default="off",
                        help="知识库模式：off 不注入知识；on 注入知识库；compare 对每题分别运行 off 与 on 对照")
    parser.add_argument("--output", required=True, help="全新输出目录，不覆盖已有数据")
    parser.add_argument("--browser", default=os.environ.get("RUOJING_BROWSER", ""))
    parser.add_argument("--case", action="append", choices=[case["id"] for case in suite()["cases"]])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-requests", type=int, default=90)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--input-price", type=float, help="每百万输入 token 单价")
    parser.add_argument("--output-price", type=float, help="每百万输出 token 单价")
    parser.add_argument("--currency", default="CNY")
    args = parser.parse_args()
    if not 1 <= args.repeat <= 20 or not 1 <= args.max_requests <= 500 or not 1 <= args.timeout <= 3600:
        parser.error("repeat: 1–20；max-requests: 1–500；timeout: 1–3600")
    if any(price is not None and (not math.isfinite(price) or price < 0) for price in [args.input_price, args.output_price]):
        parser.error("价格须为非负有限数")
    if Path(args.output).exists():
        parser.error("输出目录必须不存在")
    # Discover installed browser without reading or modifying the user's settings.
    if not args.browser:
        args.browser = WebEngine(Settings(Path(args.output) / "discovery/settings.json")).browser()
    if not args.browser:
        parser.error("未找到 Chromium，请通过 --browser 指定")
    config = None
    if args.mode == "live":
        if not all(os.environ.get(key) for key in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY")):
            parser.error("live 模式需要 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY；不会读取用户已保存的密钥")
        config = {"base_url": os.environ["RJ_TEST_URL"], "model": os.environ["RJ_TEST_MODEL"],
                  "api_key": os.environ["RJ_TEST_KEY"], "max_tokens": 10000, "temperature": .2}
    try:
        report = asyncio.run(execute(args, config))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(str(Path(args.output).resolve() / "report.md"))
    passed = all(record.get("success") if args.mode == "live" else record["expected_result_verified"] for record in report["records"])
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
