"""python -m ruojing.playtest_cli: export/replay scenarios and inspect diagnostics."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

from .config import Settings
from .engines.web import WebEngine
from .playtest_assets import compare_performance, export_scenario, read_json, replay_scenario
from .playtest_diagnostics import profile_inventory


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
