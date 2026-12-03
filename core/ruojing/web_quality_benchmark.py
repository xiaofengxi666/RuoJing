"""Independent, paired Web game evaluation. Both generators face the same browser and judge."""
import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path
from statistics import mean

from PIL import Image, ImageDraw, ImageOps

from . import benchmark_snapshot
from .benchmark import MeteredModel, estimate_cost, save, scenarios, seed_game
from .benchmark_data import benchmark_directory
from .config import Settings
from .engines.web import WebEngine
from .game_production import GATE_LABELS, production_results
from .harness_benchmark import execution_order
from .llm import LLMError, image_part, parse_json
from .playtest_assets import read_json, source_revision
from .playtesting import PlayScenario, gameplay_checks, run_scenario
from .quality import HIGH_GATES
from .quality_blind_review import prepare_blind, score_blind
from .runtime.agent_delivery import device_evidence, verify_agent_delivery
from .skeletons import match_template
from .storage import Storage, _atomic_write, safe_join


SUITE = benchmark_directory() / "web-quality-v1.json"
ROUTING_SUITE = SUITE.with_name("web-template-routing-v1.json")
WORKER = benchmark_snapshot.ROOT / "core/scripts/benchmark_web_quality.py"
PRODUCTION_GATES = tuple("production_" + gate for gate in HIGH_GATES if gate != "visual")
GATES = ("completed", "delivery_evidence", "validate", "desktop", "mobile", "choice", "visual", *PRODUCTION_GATES)
DEVICES = ("desktop", "mobile")


def routing_report(spec):
    labeled = read_json(ROUTING_SUITE)
    expected = labeled["web_quality_v1"]
    if set(expected) != {case["id"] for case in spec["cases"]}:
        raise ValueError("模板路由标签须覆盖全部 web-quality-v1 题目")
    cases = [{**case, "template": expected[case["id"]]} for case in spec["cases"]] + labeled["contrast_cases"]
    rows = []
    for case in cases:
        actual = match_template(case["prompt"], case["dimension"])
        rows.append(dict(case=case["id"], expected=case["template"], actual=actual, correct=actual == case["template"]))
    supported = [row for row in rows if row["expected"] is not None]
    abstained = [row for row in rows if row["expected"] is None]
    return dict(suite=labeled["id"], sha256=benchmark_snapshot.file_hash(ROUTING_SUITE), cases=rows,
                correct=sum(row["correct"] for row in rows), total=len(rows),
                matches=sum(row["correct"] for row in supported), matching_cases=len(supported),
                false_matches=sum(not row["correct"] for row in abstained), original_cases=len(abstained))


def case_prompt(case):
    outcome = "两条策略路线须在选择结果标记处分别记录各自选择造成的即时结果，不能等它们收敛到相同局面后才取值。"
    if routes := case.get("delivery_routes"):
        outcome = (f"两条路线均须实际送达后再记录选择结果。结算时 __ruojingInspect() 返回 delivered=true，"
                   f"route 在 A 为 {routes['A']}、在 B 为 {routes['B']}，{case['metric']} 是本局冻结的最终用时。")
    return (case["prompt"] + "\n交付可实际玩到里程碑或结局、能重开的完整游戏。评测将用可见游戏控件走两条路线。"
            "本次评测无人值守，授权你自行确定题目未指定的艺术风格、数值与实现细节，直接制作和试玩，无需提问。"
            f"题目约定：{case['choice']}。请在 window.__ruojingInspect() 返回实际玩法状态，包含 {case['metric']}。"
            f"{outcome}"
            "工程根目录提供 quality-routes.json，顶层仅 desktop、mobile，每端各有 A、B 两个步骤数组。"
            "每个数组均可直接用作 play_game.steps，走通 start、controls、progress、ending、restart 五类 expect，"
            "在 controls 或 progress 的真实输入步骤上断言输入引起的变化。每条路线用一个步骤标记"
            f' label="choice-result"、capture=true、expect.source="state"、expect.path="{case["metric"]}"，'
            "记录选择后实际结果。分别使用键鼠与触屏，走正常界面，不添加测试专用游戏按钮或状态设置。\n"
            "桌面移动长按用 action=key 配合 key 和 duration_ms，状态断言填在该输入步骤。"
            "手机点击或长按用 action=touch，按住同一触点的时长填 duration_ms。hold 仅用于键盘组合键。\n"
            "在 A 路线保留局内动作、峰值 HUD 和高潮的帧，步骤分别写 purpose=core/peak/climax；"
            "给核心操作加 burst=true。音乐开启后验证 mute → muted_core（相同动作）→ unmute → core。"
            "用 expect.check_id 或工程的只读自测关联设计失败条件。A 路线安排至少一秒的有效采样。")


def compare_choices(values, relation):
    if len(values) != 2 or any(type(v) not in (int, float, str) or v == "" for v in values):
        return False
    a, b = values
    if all(type(v) in (int, float) and math.isfinite(v) for v in values):
        return {"greater": a > b, "less": a < b, "different": a != b}[relation]
    return relation == "different" and type(a) is type(b) is str and a != b


def observed_choice(record, case, branch):
    checks = gameplay_checks(record)
    if not (routes := case.get("delivery_routes")):
        value = next((check["actual"] for check in checks if check["label"] == "choice-result" and check["passed"]), None)
        return value, ""
    ending = next((check for check in reversed(checks) if check["area"] == "ending" and check["passed"]), None)
    if ending is None:
        return None, "缺少通过的送达结算断言"
    state = record["steps"][ending["step"]]["observation"].get("state")
    if not isinstance(state, dict):
        return None, "结算时缺少有效的游戏状态"
    seconds = state.get(case["metric"])
    if (state.get("delivered") is not True or type(seconds) not in (int, float)
            or not math.isfinite(seconds) or seconds <= 0):
        return None, "结算时缺少送达状态或最终用时"
    if state.get("route") != routes[branch]:
        return seconds, f"实际送达路线为 {state.get('route')!r}，预期 {routes[branch]!r}"
    return seconds, ""


def route_specs(game, case, seed):
    raw = read_json(safe_join(game, "quality-routes.json"), limit=256_000)
    if not isinstance(raw, dict) or set(raw) != set(DEVICES):
        raise ValueError("quality-routes.json 需要 desktop 与 mobile")
    routes = {}
    for device in DEVICES:
        if not isinstance(raw[device], dict) or set(raw[device]) != {"A", "B"}:
            raise ValueError(f"{device} 缺少 A/B 路线")
        choices = []
        for branch in ("A", "B"):
            name = f"{device}-{branch}"
            scenario = PlayScenario(name=name, device=device, seed=seed, steps=raw[device][branch])
            markers = [s for s in scenario.steps if s.label == "choice-result"]
            if (len(markers) != 1 or not markers[0].capture or not markers[0].expect
                    or markers[0].expect.source != "state" or markers[0].expect.path != case["metric"]):
                raise ValueError(f"{name} 缺少 {case['metric']} 的 choice-result 关键帧与状态断言")
            through_choice = scenario.steps[:scenario.steps.index(markers[0]) + 1]
            choices.append([s.model_dump(exclude={"label", "expect", "capture"}) for s in through_choice if s.action != "inspect"])
            routes[name] = scenario
        if choices[0] == choices[1]:
            raise ValueError(f"{device} 两条路线在选择结果前的玩家操作完全相同")
    return routes


async def replay(game, folder, browser, case, seed):
    gates = dict.fromkeys(("desktop", "mobile", "choice"), False)
    result = dict(gates=gates, evidence={}, choices={}, errors=[])
    revision = source_revision(game)
    try:
        routes = route_specs(game, case, seed)
    except (ValueError, OSError, TypeError) as exc:
        result["errors"].append(str(exc))
        return result
    outcomes = []
    for device in DEVICES:
        values, passed = [], []
        verified_choices = True
        for branch in ("A", "B"):
            name = f"{device}-{branch}"
            scenario = routes[name]
            target = folder / name
            target.mkdir(parents=True)
            measured = branch == "A" and any(step.purpose for step in scenario.steps)
            record = await run_scenario(browser, game, target, scenario, production=measured)
            record.update(scenario=scenario.model_dump(), revision=revision)
            save(target / "report.json", record)
            result["evidence"][name] = f"{name}/report.json"
            problem = device_evidence(device, [record])
            if problem:
                result["errors"].append(f"{name} {problem}")
            passed.append(not problem)
            value, choice_problem = observed_choice(record, case, branch)
            values.append(value)
            if choice_problem:
                verified_choices = False
                result["errors"].append(f"{name} {choice_problem}")
        gates[device] = all(passed)
        result["choices"][device] = values
        outcomes.append(verified_choices and compare_choices(values, case["relation"]))
    gates["choice"] = all(outcomes) and all(gates[d] for d in DEVICES)
    if source_revision(game) != revision:
        result["errors"].append("回放期间工程变化")
        gates.update(dict.fromkeys(gates, False))
    return result


def contact_sheet(folder, evidence):
    cells = []
    for name, relative in evidence.items():
        report = read_json(folder / relative, limit=32_000_000)
        frames = report["screenshots"]
        markers = [f for f in frames if f.get("label") == "choice-result"]
        if not markers:
            continue
        i = frames.index(markers[0])
        ending = next((c["step"] for c in gameplay_checks(report) if c["area"] == "ending" and c["passed"]), None)
        after = next((f for f in frames if ending is not None and f.get("step_index") == ending), frames[-1])
        for f in (frames[0], frames[max(0, i - 1)], frames[i], after):
            label = f"{name}/{f['file']}"
            with Image.open(safe_join((folder / relative).parent, f["file"])) as frame:
                cells.append((label, ImageOps.contain(frame.convert("RGB"), (480, 300))))
    if len(cells) != 16:
        return []
    sheet = Image.new("RGB", (1920, 1296), "#232323")
    draw = ImageDraw.Draw(sheet)
    for i, (label, img) in enumerate(cells):
        x, y = i % 4 * 480, i // 4 * 324
        sheet.paste(img, (x + (480 - img.width) // 2, y))
        draw.text((x + 6, y + 302), label, fill="white")
    sheet.save(folder / "review.jpg", quality=90)
    return [label for label, _ in cells]


def verified_scores(raw, rubric, frames):
    if not isinstance(raw, dict) or set(raw) != set(rubric):
        raise ValueError("视觉量表缺项或有额外项")
    for item in raw.values():
        if (not isinstance(item, dict) or "score" not in item
                or item["score"] is not None and (type(item["score"]) is not int or item["score"] not in (0, 1, 2))
                or item.get("frame") not in frames or not isinstance(item.get("reason"), str) or not item["reason"].strip()):
            raise ValueError("视觉评分须含 0–2 整数、有效帧标签和扣分或通过理由")
    return raw


async def review(folder, case, rubric, labels, judge):
    prompt = (f"独立评审游戏实机画面。题目：{case['prompt']}。从左到右为开局、选择前、结果、结算或最后可见画面。"
              "按下列五项分别打分，0 为明确缺陷，1 为基本成立但有明显局部问题，2 为清楚且一致。"
              "刻意的极简画风、合法卡背按游戏需求评估。静态证据不足时返回该项 score=null。"
              "仅返回 JSON 对象，以量表 id 为键，每项含 score、frame（图下注明的帧名）、reason。"
              + json.dumps(rubric, ensure_ascii=False))
    response = await judge.chat([dict(role="user", content=[dict(type="text", text=prompt), image_part(folder / "review.jpg")])])
    return verified_scores(parse_json(response.content), rubric, set(labels))


def rubric_pass(scores):
    values = [item["score"] for item in scores.values()]
    if None in values:
        return None
    return min(values) > 0 and sum(values) >= 8


def source_hash(source):
    manifest = read_json(source / "manifest.json", limit=16_000_000)
    files = {p.relative_to(source).as_posix(): benchmark_snapshot.file_hash(p) for p in benchmark_snapshot.inputs(source)}
    sha = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    if files != manifest["files"] or sha != manifest["sha256"]:
        raise ValueError(f"冻结源码与清单不一致：{source}")
    return sha


def run_generator(source, folder, job):
    save(folder / "job.json", job)
    with (folder / "worker.log").open("wb") as log:
        driver = folder.parent / "source" / WORKER.relative_to(benchmark_snapshot.ROOT)
        result = subprocess.run([sys.executable, "-I", "-B", str(driver), "--generate", str(source), str(folder)],
                                stdout=log, stderr=subprocess.STDOUT, timeout=job["timeout"] + 120)
    if result.returncode:
        raise ValueError("生成进程失败，见 worker.log")
    return read_json(folder / "generation.json")


def bound_delivery(folder, generated, case):
    run = read_json(safe_join(folder, generated["run_file"]), limit=64_000_000)
    storage = Storage(folder / "home")
    from .runtime.agent_delivery import game_contract
    if storage.game_revision(run["project_id"]) != generated["final_revision"] or run["id"] != generated["run_id"]:
        return False
    contract = run.get("acceptance") or game_contract(storage.get_project(run["project_id"]), {
        "mode": "agent", "creation_stage": "deliver", "prompt": case_prompt(case)})
    tasks = [t for t in run["tasks"] if not t.get("superseded")]
    if not tasks or not contract:
        return False
    status, _ = verify_agent_delivery(storage, run, tasks, legacy_contract=contract if not run.get("acceptance") else None)
    return status == "completed"


def measure_production(game, folder, evidence, policy):
    reports, revision = [], source_revision(game)
    for name in ("desktop-A", "mobile-A"):
        if name not in evidence:
            continue
        relative = Path(evidence[name])
        report = read_json(safe_join(folder, relative.as_posix()), limit=8_000_000)
        if report["revision"] != revision:
            continue
        report["report_url"] = relative.as_posix()
        for frame in report["screenshots"]:
            frame["url"] = (relative.parent / frame["file"]).as_posix()
        reports.append(report)
    return production_results(game, {**policy, "gates": [gate for gate in HIGH_GATES if gate != "visual"]},
                              reports, revision)


async def evaluate_arm(folder, job, case, source, rubric, judge):
    gates = dict.fromkeys(GATES)
    row = dict(case=case["id"], gates=gates, scores=None, errors=[], passed=False)
    try:
        generated = run_generator(source, folder, job)
        row["generation"] = generated
        gates["completed"] = generated["status"] == "completed"
        gates["delivery_evidence"] = bound_delivery(folder, generated, case)
        game = safe_join(folder, generated["game"])
        static = await WebEngine(Settings(folder / "oracle-settings.json")).validate(game)
        gates["validate"] = static.ok
        row["validation"] = static.log
        played = await replay(game, folder, job["browser"], case, job["seed"])
        row.update(evidence=played["evidence"], choices=played["choices"])
        gates.update(played["gates"])
        row["errors"].extend(played["errors"])
        policy = dict(mode="agent", silent=False, capabilities=job.get("capabilities", {}))
        rows = measure_production(game, folder, played["evidence"], policy)
        row["production_checks"] = rows
        gates.update({item["id"]: {"passed": True, "failed": False, "unverified": None}[item["status"]]
                      for item in rows})
        labels = contact_sheet(folder, played["evidence"])
        if labels:
            row.update(review_frames=labels, review_sha256=benchmark_snapshot.file_hash(folder / "review.jpg"))
            row["scores"] = await review(folder, case, rubric, labels, judge)
            gates["visual"] = rubric_pass(row["scores"])
        else:
            row["errors"].append("缺少双端两条路线的选择结果截图，视觉量表未验证")
        row["passed"] = all(value is True for value in gates.values())
    except (OSError, ValueError, LLMError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        row["errors"].append(str(exc))
    save(folder / "result.json", row)
    return row


def write_report(folder, report):
    save(folder / "report.json", report)
    lines = ["# Web 游戏质量基准", "", f"模式 `{report['mode']}`，真实生成 {len(report['records'])} 次。", ""]
    if report.get("self_check"):
        lines.extend(f"- {name}　{value}" for name, value in report["self_check"].items())
    if report["mode"] == "live":
        columns = ["题目", "重复", "版本", "实际模板",
                   *(GATE_LABELS.get(key.removeprefix("production_"), key) for key in GATES),
                   *report["rubric"], "总分/10", "生成秒数", "估算总费用", "证据"]
        lines += ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
        for row in report["records"]:
            scores = row["scores"] or {}
            template = row.get("generation", {}).get("remix_route") or {}
            values = [row["case"], str(row["repeat"]), row["arm"],
                      template.get("id", "原创" if template.get("kind") == "original" else "未记录"),
                      *[{True: "通过", False: "失败", None: "未验证"}[row["gates"][key]] for key in GATES],
                      *[str(scores[key]["score"]) if scores.get(key, {}).get("score") is not None else "未验证"
                        for key in report["rubric"]],
                      str(row["score_total"]) if row["score_total"] is not None else "未验证",
                      str(row.get("generation", {}).get("seconds", "未知")),
                      str(row["cost"]) if row["cost"] is not None else "未知",
                      f"[记录]({row['folder']}/result.json)"]
            lines.append("| " + " | ".join(values) + " |")
        lines.extend(["", f"计划 {report['planned']} 次，已记录 {len(report['records'])} 次。",
                      "评分逐项附帧标签和理由，失败、未完成及未验证均计入计划分母。"])
        if report.get("summary"):
            for arm, stats in report["summary"].items():
                lines.append(f"- {arm}　{stats['passed']}/{stats['planned']} 通过，{stats['scored']} 款有完整量表，"
                             f"均分 {stats['mean_score'] if stats['mean_score'] is not None else '未验证'}，"
                             f"{stats.get('zero_score_runs', 0)} 款出现零分项。")
                p0 = stats["p0"]
                lines.append(f"- {arm}　已完成的交付证据 {stats['verified_deliveries']}/{stats['completed']}，"
                             f"检测到的局内 P0 槽位 {p0['visible']}/{p0['declared']}，"
                             f"全部 P0 已测的作品 {p0['complete_runs']}/{stats['planned']}。")
        if targets := report.get("release_targets"):
            lines.extend(["", "候选版发布指标"])
            lines.extend(f"- {label}　" + {True: "达到", False: "未达到", None: "未验证"}[value]
                         for label, value in targets.items())
    routing = report["routing"]
    lines.extend(["", f"模板路由 {routing['correct']}/{routing['total']}。有匹配模板的题目 "
                  f"{routing['matches']}/{routing['matching_cases']} 命中，"
                  f"{routing['original_cases']} 道原创题中误选 {routing['false_matches']} 道。"])
    _atomic_write(folder / "report.md", ("\n".join(lines) + "\n").encode())


def fixture_routes(game):
    """Two valid paths through the existing grid. The detour changes x at the choice checkpoint."""
    routes = {}
    for device in DEVICES:
        base = scenarios(device, ["core"])[0].model_dump()["steps"]
        right = next(s for s in base if s["label"] == "move-right")
        left = next(s for s in base if s["label"] == "boundary")
        marker = {**right, "label": "choice-result", "capture": True}
        back = {**left, "label": "choice-result", "capture": True,
                "expect": {**right["expect"], "value": 0}}
        # Rejoin the same winning route after the detour. The reset clears its extra moves.
        pivot = base.index(right)
        routes[device] = dict(A=[*base[:pivot], marker, *base[pivot + 1:]],
                              B=[*base[:pivot], right, back, right, *base[pivot + 1:]])
    save(game / "quality-routes.json", routes)


def calibration(path, rubric):
    samples = read_json(path)
    if not isinstance(samples, list):
        raise ValueError("校准输入须为人工标注记录数组")
    seen, counts = set(), dict(correct=0, false_pass=0, false_block=0, human_pass=0, human_block=0)
    for sample in samples:
        target = (path.parent / sample["result"]).resolve()
        row = read_json(target)
        sheet = target.parent / "review.jpg"
        identity = benchmark_snapshot.file_hash(sheet)
        if identity in seen or identity != row.get("review_sha256"):
            raise ValueError("校准样本的实机拼图重复或与评审记录不符")
        seen.add(identity)
        votes = sample["reviewers"]
        if (not isinstance(votes, dict) or len(votes) < 2 or not all(type(v) is bool for v in votes.values())
                or any(not name.strip() for name in votes)):
            raise ValueError("每个样本需要至少两位署名评审的独立布尔结论")
        human = next(iter(votes.values())) if len(set(votes.values())) == 1 else sample.get("adjudicated")
        if type(human) is not bool:
            raise ValueError("人工分歧缺少裁决")
        counts["human_pass" if human else "human_block"] += 1
        labels = row.get("review_frames", [])
        model = rubric_pass(verified_scores(row["scores"], rubric, set(labels)))
        if model is None:
            raise ValueError("样本含未验证的视觉分项，不能计算通过/阻断一致率")
        counts["correct" if model == human else "false_pass" if model else "false_block"] += 1
    n = len(samples)
    rate = counts["correct"] / n if n else None
    return dict(samples=n, **counts, agreement=rate,
                accepted=n >= 20 and rate >= .8 and min(counts["human_pass"], counts["human_block"]) > 0)


async def execute(args, spec, browser, out):
    out.mkdir(parents=True, exist_ok=False)
    sources = {}
    if args.baseline_source:
        sources["baseline"] = Path(args.baseline_source).resolve()
    sources["candidate"] = out / "source"
    sources["candidate"].mkdir()
    benchmark_snapshot.capture(benchmark_snapshot.ROOT, sources["candidate"])
    hashes = {name: source_hash(path) for name, path in sources.items()}
    report = dict(mode=args.mode, suite=spec["id"], version=spec["version"], evaluation_protocol=3,
                  suite_sha=benchmark_snapshot.file_hash(SUITE),
                  sources=hashes, rubric=spec["rubric"], records=[], browser=browser,
                  routing=routing_report(spec),
                  platform=platform.platform(),
                  service_profile="isolated-offline-assets" if args.image_provider == "none" else args.image_provider,
                  limits=dict(timeout=args.timeout, max_requests=args.max_requests, max_run_tokens=args.max_run_tokens))
    if args.mode == "self-check":
        game = out / "fixture"
        seed_game(game, "base")
        fixture_routes(game)
        controls = dict(metric="x", relation="greater")
        played = await replay(game, out / "reference", browser, controls, 123)
        frames = contact_sheet(out / "reference", played["evidence"])
        save(out / "reference/result.json", played)
        # Invert the frozen outcome rule while holding both observed routes constant.
        inverse_fails = all(not compare_choices(pair, "less") for pair in played["choices"].values())
        checks = dict(题目定义数=len(spec["cases"]), 桌面参考路线=played["gates"]["desktop"],
                      手机参考路线=played["gates"]["mobile"], 选择结果=played["gates"]["choice"],
                      反向预期被拒=bool(played["choices"]) and inverse_fails, 局内拼图=bool(frames))
        for arm, source in sources.items():
            path = out / arm
            path.mkdir()
            job = dict(case="static-control", dimension="2d", prompt="把屋顶送信的创意做成一款完整的平台跳跃游戏",
                       fixture=True, browser=browser, **report["limits"])
            produced = run_generator(source, path, job)
            checks[arm + "静态页状态"] = produced["status"]
            checks[arm + "写入静态页"] = produced["static_entry_written"]
        checks["模板路由准确率达 90%"] = report["routing"]["correct"] / report["routing"]["total"] >= .9
        report.update(self_check=checks, passed=all(v is not False for v in checks.values()) and
                      checks["candidate静态页状态"] == "incomplete")
        write_report(out, report)
        return report["passed"]
    cases = [c for c in spec["cases"] if not args.case or c["id"] in args.case]
    planned_per_arm = args.repeat * len(cases)
    report.update(planned=planned_per_arm * len(sources), completed=False,
                  prices_per_million=dict(currency=args.currency, input=args.input_price, output=args.output_price),
                  model=os.environ["RJ_TEST_MODEL"], judge=os.getenv("RJ_TEST_JUDGE_MODEL") or os.environ["RJ_TEST_MODEL"])
    write_report(out, report)
    for repetition in range(args.repeat):
        for i, case in enumerate(cases):
            for arm in execution_order(i + repetition):
                if arm not in sources:
                    continue
                folder = out / f"{case['id']}-{repetition + 1}-{arm}"
                folder.mkdir()
                job = dict(case=case["id"], dimension=case["dimension"], prompt=case_prompt(case),
                           seed=123 + repetition, browser=browser, vision_model=report["judge"],
                           image_provider=args.image_provider, capabilities=dict(image=args.image_provider != "none"),
                           **report["limits"])
                judge = MeteredModel(dict(base_url=os.environ["RJ_TEST_URL"], model=report["judge"], temperature=0,
                                          api_key=os.environ["RJ_TEST_KEY"], max_tokens=8192), 1)
                row = await evaluate_arm(folder, job, case, sources[arm], spec["rubric"], judge)
                row.update(folder=folder.name, arm=arm, repeat=repetition + 1,
                           judge_requests=judge.calls, judge_usage=judge.usage)
                gen = row.get("generation", {})
                generation_cost = estimate_cost(gen.get("usage", {}), bool(gen.get("usage_complete")),
                                                args.input_price, args.output_price)
                judge_cost = estimate_cost(judge.usage, judge.usage_complete, args.input_price, args.output_price)
                row["cost"] = (generation_cost + judge_cost if generation_cost is not None and judge_cost is not None
                               and (not judge.calls or report["model"] == report["judge"]) else None)
                row["score_total"] = (sum(v["score"] for v in row["scores"].values())
                                      if row["gates"]["visual"] is not None else None)
                save(folder / "result.json", row)
                report["records"].append(row)
                write_report(out, report)
    report["completed"] = True
    report["summary"] = {}
    for arm in sources:
        rows = [row for row in report["records"] if row["arm"] == arm]
        scores = [row["score_total"] for row in rows if row["score_total"] is not None]
        coverages = [check.get("coverage", {}) for row in rows for check in row.get("production_checks", [])
                     if check["id"] == "production_assets"]
        report["summary"][arm] = dict(
            planned=planned_per_arm, passed=sum(row["passed"] for row in rows), scored=len(scores),
            mean_score=round(mean(scores), 2) if scores else None,
            zero_score_runs=sum(any(item["score"] == 0 for item in (row.get("scores") or {}).values()) for row in rows),
            completed=sum(row["gates"]["completed"] is True for row in rows),
            verified_deliveries=sum(row["gates"]["completed"] is True and row["gates"]["delivery_evidence"] is True
                                    for row in rows),
            p0=dict(declared=sum(len(coverage) for coverage in coverages),
                    visible=sum(bool(links) for coverage in coverages for links in coverage.values()),
                    complete_runs=sum(bool(coverage) and all(coverage.values()) for coverage in coverages)),
        )
    candidate = report["summary"]["candidate"]
    production_ready = candidate["passed"] * 5 >= candidate["planned"] * 4
    rubric_ready = (candidate["mean_score"] >= 8 and candidate["zero_score_runs"] == 0
                    if candidate["mean_score"] is not None else None)
    delivery_ready = (candidate["verified_deliveries"] == candidate["completed"] if candidate["completed"] else None)
    p0 = candidate["p0"]
    assets_ready = (p0["visible"] == p0["declared"] if args.image_provider != "none" and p0["declared"] else None)
    report["release_targets"] = {
        "真生成品质量通过率至少 80%": production_ready, "量表均分至少 8 且无零分项": rubric_ready,
        "已完成作品全部具备最终版本双端证据": delivery_ready, "生图分组 P0 素材局内覆盖率 100%": assets_ready,
        "视觉裁判与人工一致率": None, "真人成对盲评胜率": None,
    }
    if "baseline" in sources:
        pairs = []
        for candidate in (r for r in report["records"] if r["arm"] == "candidate"):
            base = next(r for r in report["records"] if r["arm"] == "baseline" and
                        (r["case"], r["repeat"]) == (candidate["case"], candidate["repeat"]))
            initial = candidate.get("generation", {}).get("initial_revision")
            comparable = bool(initial and initial == base.get("generation", {}).get("initial_revision"))
            scores = [r.get("scores") for r in (base, candidate)]
            delta = None
            if comparable and all(score and rubric_pass(score) is not None for score in scores):
                delta = sum(x["score"] for x in scores[1].values()) - sum(x["score"] for x in scores[0].values())
            pairs.append(dict(case=base["case"], repeat=base["repeat"], comparable=comparable,
                              baseline=base["passed"], candidate=candidate["passed"], score_delta=delta))
        report["pairs"] = pairs
    write_report(out, report)
    return (production_ready and rubric_ready is True and delivery_ready is True
            and (args.image_provider == "none" or assets_ready is True))


def main():
    spec = read_json(SUITE)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["self-check", "live", "calibrate", "prepare-blind", "score-blind"],
                   default="self-check")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--case", action="append", choices=[c["id"] for c in spec["cases"]])
    p.add_argument("--baseline-source", type=Path, help="旧版 source 目录，须含 benchmark_snapshot 的 manifest.json")
    p.add_argument("--repeat", type=int, default=2)
    p.add_argument("--max-requests", type=int, default=90)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--max-run-tokens", type=int, default=0)
    p.add_argument("--browser", default=os.getenv("RUOJING_BROWSER", ""))
    p.add_argument("--image-provider", choices=["none", "dashscope", "openai"], default="none",
                   help="两组使用相同生图服务，以 RJ_TEST_IMAGE_KEY 配置凭据")
    p.add_argument("--input-price", type=float, help="每百万输入 token 单价")
    p.add_argument("--output-price", type=float, help="每百万输出 token 单价")
    p.add_argument("--currency", default="CNY")
    p.add_argument("--labels", type=Path, help="人工盲评校准输入 JSON")
    p.add_argument("--report", type=Path, help="产生盲评包的真实配对 report.json")
    p.add_argument("--blind-key", type=Path, help="盲评包管理员保存的 blind-key.json")
    p.add_argument("--blind-seed", type=int, help="用于重现盲评配对顺序，默认随机")
    args = p.parse_args()
    out = args.output.resolve()
    if out.exists() or any(out.is_relative_to(path) for path in benchmark_snapshot.input_roots(benchmark_snapshot.ROOT)):
        p.error("请使用生成源码范围外的全新输出目录")
    if not (1 <= args.repeat <= 20 and 1 <= args.max_requests <= 500 and 1 <= args.timeout <= 3600
            and 0 <= args.max_run_tokens <= 100_000_000):
        p.error("评测预算超出范围")
    if any(x is not None and (x < 0 or not math.isfinite(x)) for x in (args.input_price, args.output_price)):
        p.error("价格须为非负有限数")
    try:
        if args.mode == "prepare-blind":
            if not args.report:
                p.error("prepare-blind 需要 --report")
            count = prepare_blind(args.report.resolve(), out, args.blind_seed)
            print(f"{count} 对盲评样本：{out / 'review'}")
            return 0
        if args.mode == "score-blind":
            if not args.blind_key or not args.labels:
                p.error("score-blind 需要 --blind-key 和 --labels")
            result = score_blind(args.blind_key, args.labels)
            out.mkdir(parents=True)
            save(out / "blind-results.json", result)
            print(out / "blind-results.json")
            return 0 if result["accepted"] else 1
        if args.mode == "calibrate":
            if not args.labels:
                p.error("calibrate 需要 --labels")
            result = calibration(args.labels, spec["rubric"])
            out.mkdir(parents=True)
            save(out / "calibration.json", result)
            print(out / "calibration.json")
            return 0 if result["accepted"] else 1
        if args.mode == "live" and not all(os.getenv(k) for k in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY")):
            p.error("live 模式需要 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY")
        if args.image_provider != "none" and (args.mode != "live" or not os.getenv("RJ_TEST_IMAGE_KEY")):
            p.error("生图分组需要 live 模式与 RJ_TEST_IMAGE_KEY")
        if args.baseline_source:
            source_hash(args.baseline_source)
        browser = args.browser or WebEngine(Settings(out / "discovery/settings.json")).browser()
        if not browser:
            p.error("未找到 Chromium，请使用 --browser 指定")
        passed = asyncio.run(execute(args, spec, browser, out))
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))
    print(out / "report.md")
    return 0 if passed else 1
