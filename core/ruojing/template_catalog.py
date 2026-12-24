"""Validate the shipped catalog and replay each Web game from verified source files."""
import argparse
import asyncio
import json
import os
import re
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import Settings
from .engines.web import WebEngine
from .game_production import ASSETS, DESIGN, RUBRIC, AssetManifest, GameDesign, production_results
from .game_tuning import FILE as TUNING, parse_tuning
from .playtest_assets import read_json, replay_scenario
from .playtesting import CORE_AREAS, ReplayScenario, gameplay_checks
from .quality import HIGH_GATES
from .storage import IGNORED_DIRS, safe_join
from .template_manifest import (
    BUNDLED_EXAMPLES, BUNDLED_STARTERS,
    bundled_cover, bundled_scenarios, is_bundled_vendor, read_bundled_file, read_bundled_manifest,
    verify_template_file,
)
from .visual import RubricItem

STARTER_IDS = frozenset(f"tpl_{num:012x}" for num in range(0x1001, 0x1011))


def source_names(root):
    def on_error(error):
        raise error

    names = set()
    for folder, directories, files in os.walk(root, onerror=on_error):
        base = Path(folder)
        directories[:] = [name for name in directories if name not in IGNORED_DIRS]
        for name in (*directories, *files):
            path = base / name
            if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
                raise ValueError(f"模板工程不支持链接：{path.relative_to(root)}")
        names.update((base / name).relative_to(root).as_posix() for name in files)
    return names


def verify_bundle(directory, *, example):
    record = read_bundled_manifest(directory, example=example)
    game = safe_join(directory, "game")
    names = source_names(game)
    vendor = {name for name in record.files if is_bundled_vendor(record.id, name)}
    missing = record.files.keys() - (names | vendor)
    extra = names - record.files.keys()
    if missing or extra:
        raise ValueError(f"工程清单与实际文件不一致。缺少 {sorted(missing)}。多出 {sorted(extra)}。")

    files = {name: read_bundled_file(directory, name, entry) for name, entry in record.files.items()}
    bundled_cover(directory, record)
    scenarios = bundled_scenarios(directory, record)
    if record.id in STARTER_IDS:
        required = {ASSETS, DESIGN, TUNING, "PLAN.md", "STYLE.md", "playtests/strategies.json"}
        if missing := required - files.keys():
            raise ValueError(f"玩法骨架缺少成品契约：{sorted(missing)}")
        asset_slots = AssetManifest.model_validate_json(files[ASSETS]).slots
        design = GameDesign.model_validate_json(files[DESIGN])
        tuning = parse_tuning(files[TUNING])
        if ({slot.path for slot in asset_slots} - files.keys()
                or set(design.tuning_ids) != {parameter.id for parameter in tuning.parameters}):
            raise ValueError("玩法骨架的素材槽位或参数与成品契约不符")
        for scenario in scenarios[:2]:
            route = production_scenario(scenario, design)
            action_steps = [step for step in route.steps if step.purpose in {"core", "peak", "climax"}]
            labels = {step.label for step in action_steps}
            check_ids = {step.expect.check_id for step in action_steps if step.expect}
            if any(slot.priority == "P0" and (slot.check_id not in check_ids if slot.check_id
                                             else slot.gameplay_label not in labels) for slot in asset_slots):
                raise ValueError("玩法骨架 P0 素材未绑定实际操作步骤")
    if record.engine == "godot":
        native = verify_template_file(safe_join(directory, "playtests/native.json"), record.playtests["native"],
                                      checkout=True)
        if json.loads(native) != {"engine": "godot", "scenario": "ruojing-playtest.json"}:
            raise ValueError("Godot 基线必须引用工程中的 ruojing-playtest.json")
        steps = json.loads(files.get("ruojing-playtest.json", "{}")).get("steps")
        if not isinstance(steps, list) or not steps:
            raise ValueError("Godot 基线缺少输入步骤")
    return record, files, scenarios


def catalog(selected=()):
    selected = set(selected)
    for root, example in ((BUNDLED_EXAMPLES, True), (BUNDLED_STARTERS, False)):
        for directory in sorted(root.iterdir()):
            if (directory.name.startswith(".") or not directory.is_dir()
                    or (selected and directory.name not in selected)):
                continue
            try:
                yield verify_bundle(directory, example=example)
            except (OSError, ValueError) as error:
                raise ValueError(f"{directory.name}：{error}") from None


def write_game(game, files):
    for name, data in files.items():
        path = game / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


def production_scenario(scenario, design):
    """Extend the normal winning route to verify audio with three identical attempts."""
    steps = [step.model_dump(exclude_none=True) for step in scenario.steps]
    for step in steps:
        step["capture"] = False
    core_index = next((i for i, s in enumerate(steps) if s.get("expect", {}).get("area") == "controls"), 0)
    ending_index = next((i for i, s in enumerate(steps) if s["label"] == design.climax_label), 0)
    if not 0 < core_index < ending_index or steps[core_index]["action"] not in {"click", "touch", "key"}:
        raise ValueError("玩法骨架缺少开始、真实的核心动作或高潮步骤")
    peak = next((s for s in reversed(steps[core_index + 1:ending_index])
                 if s.get("expect", {}).get("area") == "progress"), None)
    restart = next((s for s in steps[ending_index + 1:] if s.get("expect", {}).get("area") == "restart"), None)
    if peak is None or restart is None or steps[ending_index].get("expect", {}).get("area") != "ending":
        raise ValueError("玩法骨架缺少峰值、结局或重开断言")
    core, ending = steps[core_index], steps[ending_index]
    for step, condition in zip((core, ending, restart), design.failure_conditions):
        step["expect"]["check_id"] = condition.check_id
    peak.update(purpose="peak", capture=True)
    ending.update(purpose="climax", capture=True)
    core.update(purpose="core", burst=True, capture=True, duration_ms=max(230, core["duration_ms"]))
    action = "touch" if scenario.device == "mobile" else "click"
    retry = dict(action=action, selector="#retry", label="从头来过", duration_ms=180)
    mute = dict(action=action, selector="#mute", duration_ms=280)
    muted = {**core, "label": "静音时重复核心动作", "purpose": "muted_core", "burst": False, "capture": False}
    restored = {**core, "label": "恢复声音后重复核心动作", "burst": False, "capture": False}
    prefix = [*steps[1:core_index]]
    sequence = [
        {**steps[0], "capture": True}, dict(action="wait", label="等待局内就绪", duration_ms=1250),
        *prefix, core, {**mute, "label": "静音", "purpose": "mute"}, retry, *prefix, muted,
        {**mute, "label": "恢复声音", "purpose": "unmute"}, retry, *prefix, restored, *steps[core_index + 1:],
    ]
    return ReplayScenario(name=f"{scenario.name} · 高档", device=scenario.device, seed=scenario.seed, steps=sequence)


async def run_catalog(browser, device, output, selected=()):
    output.mkdir(parents=True, exist_ok=False)
    rows = []
    for record, files, scenarios in catalog(selected):
        for strategy, scenario in zip(("skilled", "weak", "idle"), (s for s in scenarios if s.device == device)):
            with TemporaryDirectory(prefix="rj-template-") as staging:
                root = Path(staging)
                game = root / "game"
                write_game(game, files)
                asset = root / "scenario.json"
                asset.write_text(scenario.model_dump_json(), encoding="utf-8")
                destination = output / record.id
                if strategy != "skilled":
                    destination = destination / strategy
                report = await replay_scenario(browser, game, asset, destination)
            checks = {check["area"] for check in gameplay_checks(report) if check["passed"]}
            expected_input = {"click", "key"} if device == "desktop" else {"touch"}
            required = CORE_AREAS if strategy == "skilled" else {"start", "ending"}
            ok = (report["ok"] and not report["blocked_requests"]
                  and report["revision"] == record.source.revision and required <= checks
                  and bool(expected_input.intersection(report["input_actions"])))
            rows.append(dict(id=record.id, strategy=strategy, ok=ok, revision=report["revision"], areas=sorted(checks),
                             errors=report["errors"], blocked_requests=report["blocked_requests"],
                             failed_checks=[check for check in report["checks"] if not check["passed"]],
                             report=str(destination / "report.json")))
            print(f"{record.id} {device} {strategy} {'OK' if ok else 'FAILED'}", file=sys.stderr, flush=True)
    result = dict(ok=bool(rows) and all(row["ok"] for row in rows), device=device, results=rows)
    if missing := set(selected) - {row["id"] for row in rows}:
        raise ValueError(f"模板没有所选设备的 Web 试玩路线：{', '.join(sorted(missing))}")
    (output / "catalog.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def attach_visual_reference(report, record, reference):
    if not reference or reference.get("revision") != record.source.revision:
        raise ValueError(f"{record.id} 需要与当前工程版本匹配的视觉评审")
    annotated = reference.get(report["device"], {})
    if set(annotated) != set(RUBRIC):
        raise ValueError(f"{record.id} {report['device']} 视觉评审缺少量表项")
    shots = {shot["label"]: shot["file"] for shot in report["screenshots"]
             if shot["step_index"] >= 0 and not shot["blank_canvas"] and
             report["steps"][shot["step_index"]]["action"].get("purpose") in {"core", "peak", "climax"}}
    scores = {}
    for key, value in annotated.items():
        item = RubricItem.model_validate(value)
        if item.frame not in shots:
            raise ValueError(f"{record.id} {report['device']} 缺少视觉评审引用的实机帧 {item.frame}")
        scores[key] = item.model_dump()
        scores[key]["frame"] = shots[item.frame]
    report["visual_review"] = dict(production_rubric=scores,
                                   frames=[dict(file=filename) for filename in dict.fromkeys(shots.values())])


async def run_production(browser, output, selected=(), visual_references=None):
    output.mkdir(parents=True, exist_ok=False)
    gates = list(HIGH_GATES) if visual_references is not None else [gate for gate in HIGH_GATES if gate != "visual"]
    policy = dict(gates=gates, capabilities={}, silent=False, mode="agent")
    expected = set(selected or STARTER_IDS)
    results = []
    for record, files, scenarios in catalog(expected):
        design = GameDesign.model_validate_json(files[DESIGN])
        destination = output / record.id
        destination.mkdir()
        with TemporaryDirectory(prefix="rj-production-") as staging:
            root = Path(staging)
            game = root / "game"
            write_game(game, files)
            validation = await WebEngine(Settings(root / "settings.json")).validate(game)
            reports, routes = [], {}
            for base in scenarios[:2]:
                device = base.device
                asset = root / f"{device}.json"
                asset.write_text(production_scenario(base, design).model_dump_json(), encoding="utf-8")
                report = await replay_scenario(browser, game, asset, destination / device, production=True)
                report["report_url"] = f"{record.id}/{device}/report.json"
                for frame in report["screenshots"]:
                    frame["url"] = f"{record.id}/{device}/{frame['file']}"
                if report["ok"] and visual_references is not None:
                    attach_visual_reference(report, record, visual_references.get(record.id))
                if report["revision"] == record.source.revision and not report["blocked_requests"]:
                    reports.append(report)
                routes[device] = dict(passed=report["ok"], report=report["report_url"],
                                      errors=report["errors"],
                                      failed_checks=[check["label"] for check in report["checks"] if not check["passed"]])
            checks = production_results(game, policy, reports, record.source.revision)
        ok = (validation.ok and len(reports) == 2 and all(route["passed"] for route in routes.values())
              and all(check["status"] == "passed" for check in checks))
        visual = next((check["status"] for check in checks if check["id"] == "production_visual"), "unverified")
        results.append(dict(id=record.id, revision=record.source.revision, ok=ok, validated=validation.ok,
                            validation=validation.log, routes=routes, gates=checks, visual=visual))
        print(f"{record.id} high {'OK' if ok else 'FAILED'}", file=sys.stderr, flush=True)
        (output / "production.json").write_text(json.dumps(dict(ok=all(row["ok"] for row in results), results=results),
                                                           ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if missing := expected - {row["id"] for row in results}:
        raise ValueError(f"缺少待验收玩法骨架：{', '.join(sorted(missing))}")
    return dict(ok=all(row["ok"] for row in results), results=results)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser("check", help="校验模板清单、封面、文件哈希和基线定义")
    replay = subparsers.add_parser("run", help="用本机浏览器重放全部 Web 模板")
    replay.add_argument("--device", choices=["desktop", "mobile"], required=True)
    replay.add_argument("--output", type=Path, required=True)
    replay.add_argument("--browser", default="")
    replay.add_argument("--template", action="append", default=[], help="只回放指定模板，可重复指定")
    high = subparsers.add_parser("high", help="双端实机验证玩法骨架的高档机器闸门")
    high.add_argument("--output", type=Path, required=True)
    high.add_argument("--browser", default="")
    high.add_argument("--template", action="append", default=[], choices=sorted(STARTER_IDS))
    high.add_argument("--visual-references", type=Path, help="绑定工程版本与双端实机帧的视觉量表")
    args = parser.parse_args(argv)
    try:
        if args.command == "check":
            records = [dict(id=record.id, engine=record.engine, revision=record.source.revision)
                       for record, _, _ in catalog()]
            result = dict(ok=bool(records), templates=records)
        else:
            browser = args.browser or WebEngine(Settings()).browser()
            if not browser:
                raise ValueError("未找到浏览器，请使用 --browser 指定 Edge/Chrome")
            if args.command == "high":
                references = None
                if args.visual_references:
                    review = read_json(args.visual_references)
                    references = review.get("templates")
                    if (review.get("schema_version") != 1 or not isinstance(references, dict)
                            or not isinstance(review.get("reviewer"), str) or not review["reviewer"].strip()
                            or not all(re.fullmatch(r"tpl_[a-f0-9]{12}", key) and isinstance(value, dict)
                                       for key, value in references.items())):
                        raise ValueError("视觉量表引用格式无效")
                result = asyncio.run(run_production(browser, args.output.resolve(), args.template, references))
            else:
                result = asyncio.run(run_catalog(browser, args.device, args.output.resolve(), args.template))
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
