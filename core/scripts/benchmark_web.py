"""Run reproducible Web tasks; self-check never calls a model."""
import argparse
import asyncio
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ruojing.agent_features import AGENT_FEATURES, parse_agent_overrides
from ruojing.benchmark import execute, save, suite, validate_task_inputs
from ruojing.benchmark_data import GRID_MEMORY_CASES, GRID_RUNTIME_FEATURES, model_credentials
from ruojing import benchmark_snapshot
from ruojing.cassette import CassetteError, cassette_path, read_cassette_model
from ruojing.config import DEFAULTS, Settings
from ruojing.engines.web import WebEngine
from ruojing.harness_benchmark import aa_reference, check_options
from ruojing.quality import PROFILES


# 可在对照中切换的运行开关；其余设置在两组之间保持一致。
SETTING_KEYS = tuple(key for key, feature in AGENT_FEATURES.items() if feature.web_comparison and key in DEFAULTS["agent"])


def agent_overrides(items):
    return parse_agent_overrides(items, SETTING_KEYS)


async def run_runtime_matrix(args, config):
    output = Path(args.output).resolve()
    benchmark_snapshot.prepare_output(output)
    experiments = ("aa", *GRID_RUNTIME_FEATURES)
    planned = len(set(args.case)) * args.repeat * 2 * len(experiments)
    report = dict(mode="live", experiment="matrix", status="running", complete=False, planned_trials=planned,
                  experiments={}, **benchmark_snapshot.provenance(output))
    save(output / "report.json", report)
    reference = None
    try:
        for name in experiments:
            stage = argparse.Namespace(**vars(args))
            stage.output = output / name
            stage.aa = name == "aa"
            stage.aa_reference = reference
            stage.aa_report = None if stage.aa else output / "aa/report.json"
            stage.compare_agent_settings = {} if stage.aa else {name: True}
            print(f"{name}：{stage.output}", flush=True)
            result = await execute(stage, config)
            comparison = result["harness_comparison" if stage.aa else "settings_comparison"]
            summary = {key: comparison[key] for key in ("complete", "usage_complete", "by_arm", "candidate_minus_baseline",
                                                       "assertion_effect", "delivery_effect")}
            summary.update(report=f"{name}/report.json", all_delivered=all(row["success"] for row in result["records"]))
            report["experiments"][name] = summary
            if not (comparison["complete"] and comparison["usage_complete"] and comparison["assertion_effect"]["complete"]):
                report.update(status="incomplete", stopped_after=name)
                return report
            if stage.aa:
                reference = aa_reference(stage.output / "report.json")
            save(output / "report.json", report)
        report.update(status="completed", complete=True)
        return report
    except BaseException as error:
        report.update(status="interrupted", error_type=type(error).__name__)
        raise
    finally:
        save(output / "report.json", report)


def main(argv=None):
    catalog = []
    for key, feature in AGENT_FEATURES.items():
        label = feature.stage
        if key in DEFAULTS["agent"]:
            label += f", 默认 {str(feature.default).lower()}"
        catalog.append(f"  {key} ({label})  {feature.evidence}")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter,
                                     epilog="Agent 策略登记表\n" + "\n".join(catalog))
    parser.add_argument("--mode", choices=["self-check", "live"], default="self-check")
    parser.add_argument("--env-file", type=Path, help="仅 live：从独立文件读取 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY；裸域名补 /v1")
    parser.add_argument("--direct", action="store_true", help="仅 live：模型请求不使用环境代理")
    parser.add_argument("--memory-fixture", choices=["grid-v1"],
                        help="给两组写入相同的 10 条项目记忆；仅用于两道网格修复题的运行开关对照和 AA 校准")
    parser.add_argument("--knowledge", choices=["off", "on", "compare"], default="off",
                        help="知识库模式：off 不注入知识；on 注入知识库；compare 对每题分别运行 off 与 on 对照")
    parser.add_argument("--output", required=True, help="全新输出目录，不覆盖已有数据")
    parser.add_argument("--cloud-wiki", choices=["off", "on", "compare"], default="off",
                        help="单独控制云端 Wiki。compare 固定本地知识，基线关闭云端，候选使用冻结索引")
    parser.add_argument("--cloud-wiki-revision", dest="game_wiki_revision",
                        help="复用指定 Wiki 提交 SHA。启用云端时省略将解析一次主干")
    parser.add_argument("--browser", default=os.environ.get("RUOJING_BROWSER", ""))
    parser.add_argument("--case", action="append", choices=[case["id"] for case in suite()["cases"]])
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--max-requests", type=int, default=90)
    parser.add_argument("--timeout", type=int, default=900)
    parser.add_argument("--max-run-tokens", type=int, default=0, help="每次运行的计价准入上限；0 不另设上限")
    parser.add_argument("--quality", choices=tuple(PROFILES), default="high", help="默认与首页一致为 high")
    parser.add_argument("--max-output-tokens", type=int, default=10000, help="每次模型响应的输出上限，计入推理 Token")
    parser.add_argument("--ai-image", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--ai-3d", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--harness", type=Path, metavar="DIRECTORY", help="使用指定 Harness 配置目录；省略时使用内置默认配置")
    parser.add_argument("--compare-harness", type=Path, metavar="DIRECTORY",
                        help="将指定候选与 --harness（默认内置配置）做隔离的真实模型 A/B 对照")
    parser.add_argument("--compare-web-skill", type=Path, metavar="BASELINE.md",
                        help="以指定的网页小游戏正文为基线，使用同一 Harness 对比当前内置方法，两组均隔离运行")
    parser.add_argument("--baseline-skill-version", type=int, metavar="N",
                        help="--compare-web-skill 基线正文的版本号；旧命令省略时仍记为 v1")
    parser.add_argument("--candidate-web-skill", type=Path, metavar="CANDIDATE.md",
                        help="配合 --compare-web-skill 评测未发布的候选正文，版本记为当前内置版本加一")
    parser.add_argument("--aa", action="store_true",
                        help="两组使用同一份配置，测量重复执行的断言通过率波动（AA 测试）")
    parser.add_argument("--runtime-matrix", action="store_true",
                        help="live：冻结一次，先 AA 再分别对照自省、混合排序、影子评测。每题每轮 8 次运行，须指定 --max-run-tokens")
    parser.add_argument("--aa-report", type=Path, metavar="REPORT.json",
                        help="已完成 AA 运行的 report.json，提供 Harness 或运行开关 A/B 的判定阈值。基线条件须一致")
    parser.add_argument("--input-price", type=float, help="每百万输入 token 单价")
    parser.add_argument("--output-price", type=float, help="每百万输出 token 单价")
    parser.add_argument("--cached-input-price", type=float, help="每百万缓存命中输入 Token 单价；使用时必须有服务商缓存用量，缺失费用保持未知")
    parser.add_argument("--currency", default="CNY")
    parser.add_argument("--execution-mode", choices=["agent", "team", "auto", "expert"], default="agent",
                        help="agent 为单智能体，team 为专家团，auto 为自动安排，expert 直接交给网页小游戏工程师")
    parser.add_argument("--creation-stage", choices=["prototype", "refine", "deliver"], default="deliver",
                        help="默认与首页新建 Web 游戏一致为 deliver（准备交付）")
    parser.add_argument("--production-route", choices=["auto", "engine", "html", "blender"],
                        help="制作方式，省略时为 auto（自动选择技术）；自动安排下 HTML 程序化原本就跳过制作人规划")
    parser.add_argument("--compare-agent-setting", action="append", default=[], metavar="KEY=VALUE",
                        help="候选组覆盖的运行开关，可重复；可选 " + "、".join(SETTING_KEYS)
                             + "。基线保持默认值，需同时设置 --max-run-tokens")
    for tier in ("routing", "focused", "complex"):
        parser.add_argument("--" + tier + "-model", default="", help="自动模式的模型名称，留空沿用主模型")
    parser.add_argument("--model-price", nargs=3, action="append", metavar=("MODEL", "INPUT", "OUTPUT"),
                        help="指定模型每百万输入/输出 token 单价，可重复；未指定的其他模型费用保持未知")
    cassette = parser.add_mutually_exclusive_group()
    cassette.add_argument("--record-cassette", metavar="PATH", help="把模型响应录制到 JSONL cassette；不能覆盖已有文件")
    cassette.add_argument("--replay-cassette", metavar="PATH", help="从 JSONL cassette 回放，不调用真实模型")
    args = parser.parse_args(argv)
    if (args.env_file is not None or args.direct) and (args.mode != "live" or args.replay_cassette):
        parser.error("--env-file 和 --direct 仅可用于真实模型运行，不能用于自检或回放")
    if args.env_file is not None:
        args.env_file = args.env_file.resolve()
        if any(args.env_file.is_relative_to(root) for root in benchmark_snapshot.input_roots(benchmark_snapshot.ROOT)):
            parser.error("配置文件须放在冻结源码范围之外")
    args.generation_options = ({"image": args.ai_image is not False, "model3d": args.ai_3d is not False}
                              if args.ai_image is not None or args.ai_3d is not None else None)
    try:
        args.compare_agent_settings = agent_overrides(args.compare_agent_setting)
        if args.runtime_matrix:
            if args.mode != "live" or args.aa or args.aa_report or args.max_run_tokens <= 0:
                raise ValueError("--runtime-matrix 需要 --mode live 和正数 --max-run-tokens，自动管理 --aa 和 --aa-report")
            if any(name not in SETTING_KEYS or DEFAULTS["agent"][name] is not False for name in GRID_RUNTIME_FEATURES):
                raise ValueError("运行矩阵要求自省、混合记忆和影子评测均可对照且默认关闭")
            args.aa = True
            args.case = args.case or sorted(GRID_MEMORY_CASES)
            args.memory_fixture = "grid-v1"
        check_options(args)
        validate_task_inputs(suite(), args)
        args.aa_reference = aa_reference(args.aa_report) if args.aa_report else None
    except ValueError as error:
        parser.error(str(error))
    if (args.record_cassette or args.replay_cassette) and args.mode != "live":
        parser.error("cassette 只能用于 live 模式")
    args.cassette_path = args.record_cassette or args.replay_cassette
    args.cassette_mode = "record" if args.record_cassette else "replay" if args.replay_cassette else ""
    if args.cassette_path:
        if args.repeat != 1:
            parser.error("cassette 仅支持 --repeat 1")
        if args.knowledge == "compare":
            parser.error("cassette 仅支持 --knowledge off 或 on")
        if len(set(args.case or [])) != 1:
            parser.error("cassette 需要且只能指定一个 --case")
    if args.record_cassette and cassette_path(args.record_cassette).exists():
        parser.error("录制 cassette 已存在，不能覆盖")
    recorded_model = ""
    if args.replay_cassette:
        try:
            recorded_model = read_cassette_model(args.replay_cassette)
        except CassetteError as error:
            parser.error(str(error))
    if not 1 <= args.repeat <= 20 or not 1 <= args.max_requests <= 500 or not 1 <= args.timeout <= 3600:
        parser.error("repeat: 1–20；max-requests: 1–500；timeout: 1–3600")
    if not 0 <= args.max_run_tokens <= 100000000:
        parser.error("max-run-tokens: 0–100000000，0 表示不另设上限")
    if not 256 <= args.max_output_tokens <= 131072:
        parser.error("max-output-tokens: 256–131072，与模型请求设置范围一致")
    if any(price is not None and (not math.isfinite(price) or price < 0) for price in [args.input_price, args.output_price, args.cached_input_price]):
        parser.error("价格须为非负有限数")
    args.model_prices = {}
    for name, raw_input, raw_output in args.model_price or []:
        try:
            incoming, outgoing = float(raw_input), float(raw_output)
        except ValueError:
            parser.error("模型单价须为非负有限数")
        if not name.strip() or any(not math.isfinite(p) or p < 0 for p in (incoming, outgoing)):
            parser.error("模型名称不能为空，单价须为非负有限数")
        args.model_prices[name.strip()] = {"input": incoming, "output": outgoing}
    if Path(args.output).exists() and not benchmark_snapshot.frozen(args.output):
        parser.error("输出目录必须不存在")
    # Discover installed browser without reading or modifying the user's settings.
    if not args.browser:
        args.browser = WebEngine(Settings(Path(args.output) / "discovery/settings.json")).browser()
    if not args.browser:
        parser.error("未找到 Chromium，请通过 --browser 指定")
    config = None
    if args.mode == "live":
        if args.replay_cassette:
            # Replay never opens a provider connection; the recorded model name keeps
            # request hashes consistent with the recording run.
            config = {"base_url": "", "model": recorded_model or "cassette", "api_key": "",
                      "max_tokens": args.max_output_tokens, "temperature": .2}
        elif args.env_file is not None:
            try:
                config = dict(model_credentials(args.env_file, default_v1=True), max_tokens=args.max_output_tokens, temperature=.2)
            except (OSError, UnicodeError):
                parser.error("无法读取 UTF-8 模型配置文件")
            except ValueError:
                parser.error("请检查配置文件中的 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY，地址须有效，字段不得为空或重复")
        else:
            if not all(os.environ.get(key) for key in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY")):
                parser.error("live 模式需要 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY 或显式指定 --env-file")
            config = {"base_url": os.environ["RJ_TEST_URL"], "model": os.environ["RJ_TEST_MODEL"],
                      "api_key": os.environ["RJ_TEST_KEY"], "max_tokens": args.max_output_tokens, "temperature": .2}
        if args.direct:
            config["use_environment_proxy"] = False
    try:
        if (args.mode == "live" and not args.cassette_path and
                (args.knowledge == "compare" or args.cloud_wiki == "compare" or args.compare_harness or args.compare_web_skill
                 or args.compare_agent_settings or args.aa)):
            child = benchmark_snapshot.launch(__file__, args.output, argv)  # --aa runs paired arms like a comparison
            if child is not None:
                return child
        if args.runtime_matrix:
            matrix = asyncio.run(run_runtime_matrix(args, config))
            print(str(Path(args.output).resolve() / "report.json"))
            return 0 if matrix["complete"] and all(row["all_delivered"] for row in matrix["experiments"].values()) else 1
        report = asyncio.run(execute(args, config))
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(str(Path(args.output).resolve() / "report.md"))
    passed = all(record.get("success") if args.mode == "live" else record["expected_result_verified"] for record in report["records"])
    if args.compare_harness or args.aa:
        passed = passed and report["harness_comparison"]["complete"]
    if args.cloud_wiki == "compare":
        passed = passed and report["wiki_comparison"]["complete"]
    if args.compare_web_skill:
        passed = passed and report["skill_comparison"]["complete"]
    if args.compare_agent_settings:
        passed = passed and report["settings_comparison"]["complete"]
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
