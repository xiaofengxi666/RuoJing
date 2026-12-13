"""Generate, test, blind and learn from a pair of original puzzle designs."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing import benchmark_snapshot, config
from ruojing.design_lab import GENERATION_AXES, generate
from ruojing.design_trial import prepare


def main():
    parser = argparse.ArgumentParser(description="若境 · 游戏设计实验室")
    commands = parser.add_subparsers(dest="command", required=True)
    live = commands.add_parser("generate", help="付费：一次真实模型请求，生成两个原创设计")
    live.add_argument("--live", action="store_true", required=True)
    live.add_argument("--direct", action="store_true", help="仅此请求不使用环境代理")
    live.add_argument("--env-file", type=Path, required=True)
    live.add_argument("--axis", choices=GENERATION_AXES, default="links")
    live.add_argument("--output", type=Path, required=True)
    trial = commands.add_parser("prepare", help="冻结源码，实机验证，制作离线邀请")
    trial.add_argument("--generation", type=Path, required=True)
    trial.add_argument("--output", type=Path, required=True)
    trial.add_argument("--browser", type=Path, required=True)
    trial.add_argument("--players", type=int, default=12, help="每款邀请份数（偶数，6–100）")
    trial.add_argument("--evolve", action="store_true", help="固定首关，模拟筛选第二、三关布局后再做双端实测")
    trial.add_argument("--feedback", action="store_true", help="复用原始设计，单独盲测翻转描边，不再请求模型")
    trial.add_argument("--compare-levels", action="store_true", help="共用筛选后的前两关，只盲测原末关与优选末关；不可与其他实验合用")
    collect = commands.add_parser("collect", help="校验匿名答卷并更新设计记忆")
    collect.add_argument("--trial", type=Path, required=True)
    collect.add_argument("--home", type=Path, help="若境数据目录，默认使用 RUOJING_HOME")
    args = parser.parse_args()
    try:
        if args.command == "generate":
            result = asyncio.run(generate(args.env_file, args.output, args.axis, direct=args.direct))
            print("完成", result["requests"], "次请求，Token：", result["tokens"])
        elif args.command == "prepare":
            if args.compare_levels and (args.feedback or args.evolve):
                parser.error("--compare-levels 已包含筛关，不能叠加 --evolve 或 --feedback")
            if not args.browser.is_file() or not args.generation.is_file():
                parser.error("缺少浏览器或生成记录")
            exit_code = benchmark_snapshot.launch(__file__, args.output)
            if exit_code is not None:
                return exit_code
            asyncio.run(prepare(args.generation, args.output.resolve(), args.browser, args.players,
                                evolve=args.evolve, feedback=args.feedback, compare_levels=args.compare_levels))
            print("实机验证通过。请从 invitations 各发一份，收到的答卷放入 inbox。")
        else:
            from ruojing.design_memory import collect_ballots
            print(json.dumps(collect_ballots(args.trial, args.home or config.home()), ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as error:
        message = str(error) if type(error) is ValueError else type(error).__name__
        parser.error(message)


if __name__ == "__main__":
    sys.exit(main())
