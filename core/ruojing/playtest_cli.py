"""python -m ruojing.playtest_cli: export/replay scenarios and inspect diagnostics."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import Settings
from .engines.web import WebEngine
from .playtest_assets import compare_performance, export_scenario, read_json, replay_scenario, source_revision
from .playtest_diagnostics import profile_inventory
from .rule_batch import run_rule_batch
from .web_rules import RuleSuite, simulate_rules


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="从通过报告导出场景，拒绝覆盖已有文件")
    export.add_argument("--report", type=Path, required=True)
    export.add_argument("--output", type=Path, required=True)
    run = commands.add_parser("run", help="在当前源码版本上重放场景，输出全新报告")
    run.add_argument("--game", type=Path, required=True)
    run.add_argument("--scenario", type=Path, required=True)
    run.add_argument("--output", type=Path, required=True)
    run.add_argument("--browser", default="")
    sim = commands.add_parser("simulate", help="无浏览器重放确定性规则，输出逐路线哈希和断言")
    sim.add_argument("--game", type=Path, required=True)
    sim.add_argument("--suite", type=Path, help="默认读取工程中的 playtests/rules.json")
    batch = commands.add_parser("batch", help="批量运行无浏览器规则对局，汇总脚本策略结果")
    solve = commands.add_parser("solve", help="搜索满足通关率目标的数值配置，输出建议差异")
    for command in (batch, solve):
        command.add_argument("--game", type=Path, required=True)
        command.add_argument("--plan", type=Path, help="默认读取工程中的 playtests/balance.json")
    compare = commands.add_parser("compare", help="比较固定场景、环境和种子的性能诊断")
    compare.add_argument("before", type=Path)
    compare.add_argument("after", type=Path)
    profiles = commands.add_parser("profiles", help="只读统计匹配的临时浏览器目录，不自动删除")
    profiles.add_argument("--root", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "export":
            asset = export_scenario(args.report, args.output)
            result = dict(path=str(args.output.resolve()), scenario=asset.scenario.name)
        elif args.command == "run":
            browser = args.browser or WebEngine(Settings()).browser()
            if not browser:
                raise ValueError("未找到浏览器，请使用 --browser 指定 Edge/Chrome")
            report = asyncio.run(replay_scenario(browser, args.game, args.scenario, args.output))
            result = dict(ok=report["ok"], revision=report["revision"], errors=report["errors"],
                          report=str((args.output / "report.json").resolve()))
        elif args.command == "simulate":
            revision = source_revision(args.game)
            suite = RuleSuite.model_validate(read_json(args.suite or args.game / "playtests/rules.json", limit=256_000))
            result = asyncio.run(simulate_rules(args.game, suite))
            if source_revision(args.game) != revision:
                raise ValueError("仿真期间工程已修改，请重放当前版本")
            result["revision"] = revision
        elif args.command in {"batch", "solve"}:
            result = asyncio.run(run_rule_batch(args.game, args.plan, solve=args.command == "solve"))
        elif args.command == "compare":
            result = compare_performance(read_json(args.before), read_json(args.after))
        else:
            result = profile_inventory(args.root)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1 if result.get("ok") is False else 0
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
