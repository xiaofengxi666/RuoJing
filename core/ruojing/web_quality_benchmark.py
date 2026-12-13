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
from .benchmark_data import benchmark_directory, model_credentials
from .config import Settings
from .credentials import SecretFilter
from .delivery import current_delivery
from .engines.web import WebEngine
from .game_production import GATE_LABELS, production_results
from .harness_benchmark import execution_order
from .llm import LLMError, image_part, parse_json
from .playtest_assets import read_json, source_revision
from .playtesting import gameplay_checks, run_scenario
from .process_env import child_environment
from .project_baselines import baseline_result_status, current_result
from .quality import HIGH_GATES
from .quality_routes import ChoiceContract, DEVICES, compare_choices, comparison_problem, decision_keys, observed_choice, route_specs
from .slide_evidence import SLIDE_INSTRUCTIONS, slide_contract
from .quality_blind_review import prepare_blind, score_blind
from .runtime.agent_delivery import device_evidence, verify_agent_delivery
from .skeletons import match_template
from .storage import Storage, _atomic_write, safe_join


SUITE = benchmark_directory() / "web-quality-v1.json"
ROUTING_SUITE = SUITE.with_name("web-template-routing-v1.json")
WORKER = benchmark_snapshot.ROOT / "core/scripts/benchmark_web_quality.py"
PRODUCTION_GATES = tuple("production_" + gate for gate in HIGH_GATES if gate != "visual")
GATES = ("completed", "delivery_evidence", "validate", "desktop", "mobile", "choice", "visual", *PRODUCTION_GATES)
VISUAL_INPUT_VERSION = 2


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


def case_prompt(case, *, seed=123):
    fields = ("metric", "relation", "wait_turn", "delivery_routes")
    contract = ChoiceContract(seed=seed, **{key: case[key] for key in fields if key in case})
    outcome = "两条策略路线须在选择结果标记处分别记录各自选择造成的即时结果，不能等它们收敛到相同局面后才取值。"
    if slide_contract(case):
        outcome = SLIDE_INSTRUCTIONS
    elif contract.wait_turn:
        outcome = "A 在相同操作前多等一回合（wait-turn），B 立即操作；在相同输入步骤取样。"
    if routes := case.get("delivery_routes"):
        outcome = (f"两条路线均须实际送达后再记录选择结果。结算时 __ruojingInspect() 返回 delivered=true，"
                   f"route 在 A 为 {routes['A']}、在 B 为 {routes['B']}，{case['metric']} 是本局冻结的最终用时。")
    return (case["prompt"] + "\n交付可实际玩到里程碑或结局、能重开的完整游戏。评测将用可见游戏控件走两条路线。"
            "本次评测无人值守，授权你自行确定题目未指定的艺术风格、数值与实现细节，直接制作和试玩，无需提问。"
            f"题目约定：{case['choice']}。请在 window.__ruojingInspect() 返回实际玩法状态，包含 {case['metric']}。"
            f"{outcome}\n玩法验收契约：{contract.model_dump_json(exclude_unset=True)}\n"
            "工程根目录提供 quality-routes.json，顶层仅 desktop、mobile，每端有 A、B 两条路线。"
            "可填步骤数组或含 steps、audio_check 的对象。steps 可直接用作 play_game.steps，走通 start、controls、progress、ending、restart 五类 expect，"
            "在 controls 或 progress 的真实输入步骤上断言输入引起的变化。每条路线用一个步骤标记"
            f' label="choice-result"、capture=true、expect.source="state"、expect.path="{case["metric"]}"，'
            "记录选择后实际结果。分别使用键鼠与触屏，走正常界面，不添加测试专用游戏按钮或状态设置。\n"
            "桌面移动长按用 action=key 配合 key 和 duration_ms，状态断言填在该输入步骤。"
            "手机点击或长按用 action=touch，按住同一触点的时长填 duration_ms。hold 仅用于键盘组合键。\n"
            "在 A 路线保留局内动作、峰值 HUD 和高潮的帧，步骤分别写 purpose=core/peak/climax；"
            "A 路线的 climax 步骤要有通过的断言、capture=true，label 与 game-design.json 的 climax_label 完全相同。"
            "给核心操作加 burst=true。有声 A 路线自动识别 [data-rj-mute] 或 #mute；限次动作可在 audio_check.rearm_steps 指定回位输入。"
            "用 expect.check_id 或工程的只读自测关联设计失败条件。")


async def replay(game, folder, browser, case, seed):
    gates = dict.fromkeys(("desktop", "mobile", "choice"), False)
    result = dict(gates=gates, evidence={}, choices={}, errors=[])
    revision = source_revision(game)
    try:
        routes = route_specs(game, case, seed)
    except (ValueError, OSError, TypeError) as exc:
        result["errors"].append(str(exc))
        return result
    result.update(revision=revision, decision_keys=decision_keys(routes, case))
    outcomes = []
    for device in DEVICES:
        values, passed, records = [], [], []
        verified_choices = True
        for branch in ("A", "B"):
            name = f"{device}-{branch}"
            scenario = routes[name]
            target = folder / name
            target.mkdir(parents=True)
            measured = branch == "A" and any(step.purpose for step in scenario.steps)
            record = await run_scenario(browser, game, target, scenario, production=measured, require_audio=measured,
                                        slide_choice=slide_contract(case))
            records.append(record)
            record.update(scenario=scenario.model_dump(), revision=revision)
            save(target / "report.json", record)
            result["evidence"][name] = f"{name}/report.json"
            problem = device_evidence(device, [record])
            if problem:
                result["errors"].append(f"{name} {problem}")
                result["errors"].extend(f"{name} {error}" for error in record.get("errors", [])[:3])
            passed.append(not problem)
            value, choice_problem = observed_choice(record, case, branch, scenario=scenario)
            values.append(value)
            if choice_problem:
                verified_choices = False
                result["errors"].append(f"{name} {choice_problem}")
        gates[device] = all(passed)
        result["choices"][device] = values
        if verified_choices and (problem := comparison_problem(device, values, case, records=records)):
            result["errors"].append(problem)
            verified_choices = False
        outcomes.append(verified_choices)
    gates["choice"] = all(outcomes) and all(gates[d] for d in DEVICES)
    if source_revision(game) != revision:
        result["errors"].append("回放期间工程变化")
        gates.update(dict.fromkeys(gates, False))
    return result


def review_frames(report):
    frames = [frame for frame in report["screenshots"] if not frame.get("sequence")]
    marker = next((index for index, frame in enumerate(frames) if frame.get("label") == "choice-result"), None)
    if marker is None or marker == 0:
        return []
    choice = frames[marker]["step_index"]
    checks = [check for check in gameplay_checks(report) if check["step"] >= choice]
    restart = next((check["step"] for check in checks if check["area"] == "restart"), None)
    ending = next((check["step"] for check in checks if check["area"] == "ending" and check["passed"]), None)
    before_restart = [frame for frame in frames[marker:] if restart is None or frame["step_index"] < restart]
    if not before_restart:
        return []
    last = next((frame for frame in before_restart if frame["step_index"] == ending), before_restart[-1])
    return [frames[0], frames[marker - 1], frames[marker], last]


def contact_sheet(folder, evidence):
    cells = []
    for name, relative in evidence.items():
        report = read_json(folder / relative, limit=32_000_000)
        for selected in review_frames(report):
            label = f"{name}/{selected['file']}"
            with Image.open(safe_join((folder / relative).parent, selected["file"])) as frame:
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


def mobile_originals(folder, labels):
    originals = []
    for route, positions in (("mobile-A", (1, 2)), ("mobile-B", (2,))):
        frames = [label for label in labels if label.startswith(route + "/")]
        if len(frames) != 4:
            raise ValueError("手机原图须与本次拼图的路线和帧对应")
        for position in positions:
            label = frames[position]
            path = safe_join(folder, label)
            with Image.open(path) as frame:
                if frame.format != "PNG" or frame.size != (390, 844):
                    raise ValueError(f"手机原图不是 390×844 的 PNG：{label}")
                frame.verify()
            originals.append(dict(frame=label, width=390, height=844, sha256=benchmark_snapshot.file_hash(path)))
    return originals


def verified_scores(raw, rubric, frames):
    if not isinstance(raw, dict) or set(raw) != set(rubric):
        raise ValueError("视觉量表缺项或有额外项")
    for identity, item in raw.items():
        if (not isinstance(item, dict) or "score" not in item
                or item["score"] is not None and (type(item["score"]) is not int or item["score"] not in (0, 1, 2))
                or not isinstance(item.get("reason"), str) or not item["reason"].strip()):
            raise ValueError("视觉评分须含 0–2 整数、有效帧标签和扣分或通过理由")
        reference = item.get("frame")
        labels = reference if isinstance(reference, list) else [reference]
        if not labels or not all(isinstance(label, str) and label in frames for label in labels):
            raise ValueError(f"视觉评分 {identity} 必须引用本次拼图中的有效帧标签")
    return raw


async def review(folder, case, rubric, labels, judge, originals):
    prompt = (f"独立评审游戏实机画面。题目：{case['prompt']}。从左到右为开局、选择前、结果、结算或重开前最后可见画面。"
              "按下列五项分别打分，0 为明确缺陷，1 为基本成立但有明显局部问题，2 为清楚且一致。"
              "刻意的极简画风、合法卡背按游戏需求评估。静态证据不足时返回该项 score=null。"
              "首图是缩略总览。其后是同一批画面的手机原图；手机 HUD、文字大小与遮挡以原图为准，不按拼图缩小后的字形扣分。"
              "仅返回 JSON 对象，以量表 id 为键，每项含 score、frame、reason。frame 使用完整帧名字符串，"
              "比较多帧时可用非空字符串数组，每个帧名都须原样选自：" + json.dumps(labels, ensure_ascii=False) + "。量表："
              + json.dumps(rubric, ensure_ascii=False))
    content = [dict(type="text", text=prompt), image_part(folder / "review.jpg")]
    for item in originals:
        content.extend([dict(type="text", text="手机原图 390×844：" + item["frame"]), image_part(safe_join(folder, item["frame"]))])
    response = await judge.chat([dict(role="user", content=content)])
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


def run_generator(source, folder, job, model_config=None):
    overrides = {}
    if model_config:
        overrides.update(RJ_TEST_KEY=model_config["api_key"], RJ_TEST_URL=model_config["base_url"],
                         RJ_TEST_MODEL=model_config["model"], RJ_TEST_JUDGE_MODEL=job["vision_model"])
        if job["image_provider"] != "none":
            overrides["RJ_TEST_IMAGE_KEY"] = os.environ["RJ_TEST_IMAGE_KEY"]
    save(folder / "job.json", job)
    with (folder / "worker.log").open("wb") as log:
        driver = folder.parent / "source" / WORKER.relative_to(benchmark_snapshot.ROOT)
        result = subprocess.run([sys.executable, "-I", "-B", str(driver), "--generate", str(source), str(folder)],
                                stdout=log, stderr=subprocess.STDOUT, timeout=job["timeout"] + 120,
                                env=child_environment(overrides))
    if result.returncode:
        raise ValueError("生成进程失败，见 worker.log")
    return read_json(folder / "generation.json")


def delivery_observation(run, revision, verdict):
    baselines = run.get("project_baselines") or []
    statuses = [baseline_result_status(item, current_result(run, item, revision)) for item in baselines]
    repair = next((item["diagnostics"]["baseline_repair"] for item in run["tasks"] if not item.get("superseded")
                   and (item.get("diagnostics") or {}).get("baseline_repair")), {})
    accepted = (run["status"] == "completed" and all(status == "passed" for status in statuses)
                and verdict.get("accepted") is True and verdict.get("run_id") == run["id"]
                and verdict.get("checked_revision") == verdict.get("current_revision") == revision)
    changed = bool(repair.get("revision") and repair["revision"] != revision)
    return dict(accepted=accepted, baselines=len(statuses), passed=statuses.count("passed"),
                failed=statuses.count("failed"), unverified=statuses.count("unverified"),
                repair_revision=repair.get("revision"), repaired=bool(changed and statuses and set(statuses) == {"passed"}))


def inspect_delivery(folder, generated, case):
    run = read_json(safe_join(folder, generated["run_file"]), limit=64_000_000)
    storage = Storage(folder / "home")
    from .runtime.agent_delivery import game_contract
    revision = storage.game_revision(run["project_id"])
    if revision != generated["final_revision"] or run["id"] != generated["run_id"]:
        return False, None
    verdict = current_delivery(storage, run["project_id"], revision=revision)
    observation = delivery_observation(run, revision, verdict)
    contract = run.get("acceptance") or game_contract(storage.get_project(run["project_id"]), {
        "mode": "agent", "creation_stage": "deliver", "prompt": case_prompt(case)})
    tasks = [t for t in run["tasks"] if not t.get("superseded")]
    if not tasks or not contract:
        return False, observation
    status, _ = verify_agent_delivery(storage, run, tasks, legacy_contract=contract if not run.get("acceptance") else None)
    return status == "completed", observation


def measure_production(game, folder, evidence, policy):
    measured, design_reports, revision = [], [], source_revision(game)
    for name in ("desktop-A", "mobile-A", "desktop-B", "mobile-B"):
        if name not in evidence:
            continue
        relative = Path(evidence[name])
        report = read_json(safe_join(folder, relative.as_posix()), limit=8_000_000)
        if report["revision"] != revision:
            continue
        report["report_url"] = relative.as_posix()
        for frame in report["screenshots"]:
            frame["url"] = (relative.parent / frame["file"]).as_posix()
        if name in {"desktop-A", "mobile-A"}:
            measured.append(report)
        else:
            design_reports.append(report)
    # A carries production probes. Either branch may implement a design failure condition.
    return production_results(game, {**policy, "gates": [gate for gate in HIGH_GATES if gate != "visual"]},
                              measured, revision, design_reports=design_reports)


async def evaluate_arm(folder, job, case, source, rubric, judge, model_config=None):
    gates = dict.fromkeys(GATES)
    row = dict(case=case["id"], gates=gates, scores=None, errors=[], passed=False)
    try:
        generated = run_generator(source, folder, job, model_config)
        row["generation"] = generated
        if generated.get("error"):
            row["errors"].append(generated["error"])
        gates["completed"] = generated["status"] == "completed"
        gates["delivery_evidence"], row["delivery"] = inspect_delivery(folder, generated, case)
        game = safe_join(folder, generated["game"])
        static = await WebEngine(Settings(folder / "oracle-settings.json")).validate(game)
        gates["validate"] = static.ok
        row["validation"] = static.log
        played = await replay(game, folder, job["browser"], case, job["seed"])
        row.update(evidence=played["evidence"], choices=played["choices"])
        if "decision_recheck" in job:
            row.update(replay_revision=played.get("revision"), decision_keys=played.get("decision_keys", {}))
        gates.update(played["gates"])
        row["errors"].extend(played["errors"])
        policy = dict(mode="agent", silent=False, capabilities=job.get("capabilities", {}))
        rows = measure_production(game, folder, played["evidence"], policy)
        row["production_checks"] = rows
        gates.update({item["id"]: {"passed": True, "failed": False, "unverified": None}[item["status"]]
                      for item in rows})
        labels = contact_sheet(folder, played["evidence"])
        if labels:
            row.update(review_frames=labels, review_sha256=benchmark_snapshot.file_hash(folder / "review.jpg"),
                       visual_input_version=VISUAL_INPUT_VERSION, review_originals=mobile_originals(folder, labels))
            row["scores"] = await review(folder, case, rubric, labels, judge, row["review_originals"])
            gates["visual"] = rubric_pass(row["scores"])
        else:
            row["errors"].append("缺少双端两条路线的选择结果截图，视觉量表未验证")
        row["passed"] = all(value is True for value in gates.values())
    except (OSError, ValueError, LLMError, TypeError, KeyError, subprocess.TimeoutExpired) as exc:
        redact = SecretFilter([(model_config or {}).get("api_key")])
        row["errors"].append(redact(str(exc)))
    save(folder / "result.json", row)
    return row


def repair_outcome(row):
    generation = row.get("generation", {})
    trial = generation.get("decision_recheck", {})
    first = trial.get("first_failure", {})
    if first.get("relation_failed") is not True:
        return None
    keys = first["keys"]
    same = len(keys) == 2 and all(row.get("decision_keys", {}).get(name) == key for name, key in keys.items())
    current = bool(row.get("replay_revision") and row["replay_revision"] == generation.get("final_revision"))
    return dict(same_inputs=same, verified=bool(trial.get("edited") and same and current and row["gates"]["choice"] is True))


def usage_summary(rows):
    passed = sum(row["passed"] for row in rows)

    def tokens(records, prefix=""):
        total = 0
        for record in records:
            if not record.get(prefix + "usage_complete"):
                return None
            usage = record[prefix + "usage"]
            total += usage["prompt_tokens"] + usage["completion_tokens"]
        return total

    generation = tokens(row.get("generation", {}) for row in rows)
    judge = tokens(rows, "judge_")
    per_pass = (round((generation + judge) / passed, 2)
                if passed and generation is not None and judge is not None else None)
    cost = (round(sum(row["cost"] for row in rows) / passed, 8)
            if passed and all(row["cost"] is not None for row in rows) else None)
    return dict(generation_tokens=generation, judge_tokens=judge, tokens_per_pass=per_pass, cost_per_pass=cost)


def accepted_delivery(row):
    return (row["gates"]["completed"] is True and row["gates"]["delivery_evidence"] is True
            and (row.get("delivery") or {}).get("accepted") is True)


def first_delivery_summary(rows, planned):
    accepted = [row for row in rows if accepted_delivery(row)]
    repairs = [row["delivery"] for row in rows if (row.get("delivery") or {}).get("repair_revision")]
    repaired = sum(item["repaired"] for item in repairs)
    return dict(planned=planned, accepted=len(accepted), rate=len(accepted) / planned,
                offered=len(repairs), repaired=repaired, recovery_rate=repaired / len(repairs) if repairs else None,
                accepted_after_repair=sum(row["delivery"]["repaired"] for row in accepted))


def recheck_summary(rows):
    trials = [row.get("generation", {}).get("decision_recheck", {}) for row in rows]
    repairs = [row["repair"] for row in rows if row.get("repair") is not None]
    verified = sum(outcome["verified"] for outcome in repairs)
    return dict(defects=len(repairs), edited=sum(bool(trial.get("edited")) for trial in trials),
                rechecks=sum(bool(trial.get("recheck")) for trial in trials), verified_repairs=verified,
                repair_rate=verified / len(repairs) if repairs else None, **usage_summary(rows))


def stream_trial_matches(generation, enabled, seed, vision_model):
    recovery = generation.get("stream_recovery", {})
    failures = recovery.get("main_interruptions")
    resumed, continued = recovery.get("resumed"), recovery.get("continued")
    controls = [generation.get(key, {}) for key in ("playtest_polish", "decision_recheck")]
    return (recovery.get("enabled") is enabled and generation.get("vision_model") == vision_model
            and all(item.get("enabled") is True and item.get("seed") == seed for item in controls)
            and type(failures) is int and failures >= 0 and type(resumed) is bool and type(continued) is bool
            and (not failures or generation.get("usage_complete") is False)
            and (not resumed or enabled and failures > 0 and type(recovery.get("failed_request")) is int)
            and (not continued or resumed))


def write_report(folder, report):
    save(folder / "report.json", report)
    lines = ["# Web 游戏质量基准", "", f"模式 `{report['mode']}`。", ""]
    if report.get("visual_input_version") == VISUAL_INPUT_VERSION:
        lines.extend(["独立视觉输入 v2：16 帧总览和 3 张手机原图同次送审；不与仅用拼图的旧分数直接比较。", ""])
    if report.get("stream_resume_arms"):
        lines.extend(["协议 10：同一冻结源码，实机打磨和改后自动复验均开启。仅 candidate 允许主模型断流后"
                      "从原检查点续作一次，不增加请求、Token 或时间预算，裁判不续作。",
                      "自检对两组注入同一次断流，静态页均须拒绝交付。" if report["mode"] == "self-check" else
                      "正式对照不注入故障。成品达标、正式交付和收到续作响应分别统计。", ""])
    elif report.get("limits", {}).get("resume_incomplete_stream"):
        lines.extend(["协议 9：制作主模型断流后允许从同一检查点续作一次，沿用原请求、Token 和时间上限。"
                      "裁判不续作。恢复生成不代表交付通过。", ""])
    if report.get("polish_arms"):
        lines.extend(["同一冻结源码：baseline 关闭实机打磨，candidate 开启。观察次数不计入质量分。", ""])
    if report.get("recheck_arms"):
        lines.extend(["同一冻结源码：baseline 关闭改后自动复验，candidate 开启。两组保留首轮反馈和最终验收。",
                      "只统计首个失败设备上可比的选择反例；修复须改动玩法文件、保留原输入和断言，并通过独立双端选择回放。", ""])
    if report.get("self_check"):
        lines.extend(f"- {name}　{value}" for name, value in report["self_check"].items())
    if report["mode"] == "live":
        columns = ["题目", "重复", "版本", "实际模板",
                   *(GATE_LABELS.get(key.removeprefix("production_"), key) for key in GATES),
                   *report["rubric"], "总分/10", "制作请求", "裁判请求", "生成秒数", "估算总费用", "证据"]
        lines += ["| " + " | ".join(columns) + " |", "| " + " | ".join("---" for _ in columns) + " |"]
        for row in report["records"]:
            scores = row["scores"] or {}
            generation = row.get("generation") or {}
            template = generation.get("remix_route") or {}
            values = [row["case"], str(row["repeat"]), row["arm"],
                      template.get("id", "原创" if template.get("kind") == "original" else "未记录"),
                      *[{True: "通过", False: "失败", None: "未验证"}[row["gates"][key]] for key in GATES],
                      *[str(scores[key]["score"]) if scores.get(key, {}).get("score") is not None else "未验证"
                        for key in report["rubric"]],
                      str(row["score_total"]) if row["score_total"] is not None else "未验证",
                      *[str(value) if value is not None else "未知" for value in
                        (generation.get("requests"), row.get("judge_requests"), generation.get("seconds"))],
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
                if recovery := stats.get("stream_recovery"):
                    if "main_interruptions" in recovery:
                        lines.append(f"- {arm}　主模型断流 {recovery['main_interruptions']} 次（包含二次断流），"
                                     f"缺少断流计量的运行 {recovery['unverified']} 局。")
                    lines.append(f"- {arm}　因断流暂停的运行 {recovery['interrupted']} 局，启动续作 {recovery['resumed']} 次，"
                                 f"重新收到完整主模型响应 {recovery['continued']} 次，其中正式交付 {recovery['accepted']} 次。")
                p0 = stats["p0"]
                lines.append(f"- {arm}　已完成的交付证据 {stats['verified_deliveries']}/{stats['completed']}，"
                             f"检测到的局内 P0 槽位 {p0['visible']}/{p0['declared']}，"
                             f"全部 P0 已测的作品 {p0['complete_runs']}/{stats['planned']}。")
                if "polish_runs" in stats:
                    lines.append(f"- {arm}　含打磨观察 {stats['polish_runs']} 次，含跨版对照 {stats['comparison_runs']} 次。")
                    if "preview_polish_runs" in stats:
                        lines.append(f"- {arm}　另有选择预演观察的运行 {stats['preview_polish_runs']} 次，不计入交付证据。")
                if delivery := stats.get("first_delivery"):
                    recovered = (f"{delivery['repaired']}/{delivery['offered']}" if delivery["offered"] else "不适用（未触发）")
                    lines.append(f"- {arm}　单次运行正式交付 {delivery['accepted']}/{delivery['planned']}，"
                                 f"同轮改版后基线全过 {recovered}，其中正式交付 {delivery['accepted_after_repair']} 次。")
                if check := stats.get("recheck"):
                    rate = (f"{check['verified_repairs']}/{check['defects']}" if check["defects"] else "不适用（无可比反例）")
                    lines.append(f"- {arm}　首个失败后玩法文件有变 {check['edited']} 次，自动复验 {check['rechecks']} 次，"
                                 f"独立验证修复 {rate}。")
                if totals := stats.get("usage") or stats.get("recheck"):
                    usage = [str(totals[key]) if totals[key] is not None else "未知" for key in
                             ("generation_tokens", "judge_tokens", "tokens_per_pass", "cost_per_pass")]
                    lines.append(f"- {arm}　制作 / 裁判 Token：{usage[0]} / {usage[1]}，"
                                 f"每个合格成品消耗 {usage[2]} Token，估算费用 {usage[3]}。")
        if summary := report.get("polish_comparison") or report.get("recheck_comparison") or report.get("stream_resume_comparison"):
            lines.append(f"- 配对成品达标：仅开启组通过 {summary['enabled_only']}，仅关闭组通过 {summary['disabled_only']}，"
                         f"双方通过 {summary['both']}，双方未通过 {summary['neither']}，不可比 {summary['unverified']}。不代表玩家偏好。")
        if evidence := report.get("stream_resume_evidence"):
            lines.append(f"- 可比 {evidence['comparable']} 对，双方均断流 {evidence['both_interrupted']} 对；"
                         f"开启组断流 {evidence['candidate_interrupted']} 局，启动续作 {evidence['resumed']} 局，"
                         f"收到完整响应 {evidence['continued']} 局，续作后正式交付 {evidence['accepted']} 局。")
            lines.append("- 未观察到可比续作，不能据此判断恢复收益。" if not evidence["resumed"] else
                         "- 自然断流的时机和内容不受控，续作后的交付数不等于因续作而增加的交付数。")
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
    versions = set()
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
        version = row.get("visual_input_version", 1)
        versions.add(version)
        if len(versions) > 1 or version not in (1, VISUAL_INPUT_VERSION):
            raise ValueError("视觉输入版本不一致或未知，请按版本分别校准")
        if version == VISUAL_INPUT_VERSION:
            if row.get("review_originals") != mobile_originals(target.parent, labels):
                raise ValueError("校准样本的手机原图与评审记录不符")
        elif "review_originals" in row:
            raise ValueError("原图评审记录缺少对应的视觉输入版本")
        model = rubric_pass(verified_scores(row["scores"], rubric, set(labels)))
        if model is None:
            raise ValueError("样本含未验证的视觉分项，不能计算通过/阻断一致率")
        counts["correct" if model == human else "false_pass" if model else "false_block"] += 1
    n = len(samples)
    rate = counts["correct"] / n if n else None
    return dict(samples=n, **counts, agreement=rate,
                accepted=n >= 20 and rate >= .8 and min(counts["human_pass"], counts["human_block"]) > 0)


async def execute(args, spec, browser, out, model_config=None):
    out.mkdir(parents=True, exist_ok=False)
    sources = {}
    if args.baseline_source:
        sources["baseline"] = Path(args.baseline_source).resolve()
    sources["candidate"] = out / "source"
    sources["candidate"].mkdir()
    benchmark_snapshot.capture(benchmark_snapshot.ROOT, sources["candidate"])
    hashes = {name: source_hash(path) for name, path in sources.items()}
    feature = None
    if args.compare_playtest_polish:
        feature, prefix, label = "playtest_polish", "polish", "打磨"
    elif args.compare_decision_recheck:
        feature, prefix, label = "decision_recheck", "recheck", "自动复验"
    elif args.compare_stream_resume:
        feature, prefix, label = "stream_recovery", "stream_resume", "断流续作"
    if feature:
        sources["baseline"] = sources["candidate"]
        hashes["baseline"] = hashes["candidate"]
        arms = {"baseline": False, "candidate": True}
    report = dict(mode=args.mode, suite=spec["id"], version=spec["version"],
                  visual_input_version=VISUAL_INPUT_VERSION,
                  evaluation_protocol=10 if args.compare_stream_resume else 9 if args.resume_incomplete_stream else 8,
                  suite_sha=benchmark_snapshot.file_hash(SUITE),
                  sources=hashes, rubric=spec["rubric"], records=[], browser=browser,
                  routing=routing_report(spec),
                  platform=platform.platform(),
                  service_profile="isolated-offline-assets" if args.image_provider == "none" else args.image_provider,
                  limits=dict(timeout=args.timeout, max_requests=args.max_requests, max_run_tokens=args.max_run_tokens))
    if not args.compare_stream_resume:
        report["limits"]["resume_incomplete_stream"] = args.resume_incomplete_stream
    if feature:
        report[prefix + "_arms"] = arms

    def arm_options(arm):
        options = report["limits"].copy()
        if args.compare_stream_resume:
            options.update(compare_stream_resume=True, resume_incomplete_stream=arms[arm],
                           playtest_polish=True, decision_recheck=True)
        elif feature:
            options[feature] = arms[arm]
        return options

    if args.mode == "self-check":
        game = out / "fixture"
        seed_game(game, "base")
        fixture_routes(game)
        controls = dict(metric="x", relation="greater")
        played = await replay(game, out / "reference", browser, controls, 123)
        frames = contact_sheet(out / "reference", played["evidence"])
        if frames:
            played.update(visual_input_version=VISUAL_INPUT_VERSION, review_frames=frames,
                          review_sha256=benchmark_snapshot.file_hash(out / "reference/review.jpg"),
                          review_originals=mobile_originals(out / "reference", frames))
        save(out / "reference/result.json", played)
        # Invert the frozen outcome rule while holding both observed routes constant.
        inverse_fails = all(not compare_choices(pair, "less") for pair in played["choices"].values())
        checks = dict(题目定义数=len(spec["cases"]), 桌面参考路线=played["gates"]["desktop"],
                      手机参考路线=played["gates"]["mobile"], 选择结果=played["gates"]["choice"],
                      反向预期被拒=bool(played["choices"]) and inverse_fails, 局内拼图=bool(frames),
                      手机原图=len(played.get("review_originals", ())) == 3)
        fixtures = {}
        for arm, source in sources.items():
            path = out / arm
            path.mkdir()
            job = dict(case="static-control", dimension="2d", prompt="把屋顶送信的创意做成一款完整的平台跳跃游戏",
                       fixture=True, browser=browser, **arm_options(arm))
            if args.compare_stream_resume:
                job["seed"] = 123
                job["prompt"] += '\n玩法验收契约：{"metric":"x","relation":"greater","seed":123}'
            produced = run_generator(source, path, job)
            if args.compare_stream_resume:
                fixtures[arm] = produced
                recovery = produced["stream_recovery"]
                checks[arm + "断流对照配置"] = stream_trial_matches(produced, arms[arm], job["seed"], "controlled-static-page")
                checks[arm + "写入后同一步断流"] = (recovery.get("failed_request") == 3 and recovery["main_interruptions"] == 1
                    and produced["token_budget"]["unknown_requests"] == 1 and not produced["usage_complete"])
                checks[arm + "续作行为符合开关"] = (recovery["resumed"] is arms[arm] and recovery["continued"] is arms[arm]
                    and produced["status"] == ("incomplete" if arms[arm] else "interrupted"))
            elif feature:
                checks[arm + label + "开关生效"] = produced.get(feature, {}).get("enabled") is arms[arm]
            if args.resume_incomplete_stream:
                recovery = produced["stream_recovery"]
                checks[arm + "写入后断流续作"] = (recovery["resumed"] and recovery["continued"]
                    and produced["token_budget"]["unknown_requests"] == 1 and not produced["usage_complete"]
                    and produced["status"] == "incomplete")
            checks[arm + "静态页状态"] = produced["status"]
            checks[arm + "写入静态页"] = produced["static_entry_written"]
        if args.compare_stream_resume:
            checks["断流对照工程与预算一致"] = all(fixtures["baseline"][key] == fixtures["candidate"][key]
                for key in ("initial_revision", "final_revision", "model", "task_limits", "max_requests"))
        checks["模板路由准确率达 90%"] = report["routing"]["correct"] / report["routing"]["total"] >= .9
        report.update(self_check=checks, passed=all(v is not False for v in checks.values()) and
                      checks["candidate静态页状态"] == "incomplete")
        write_report(out, report)
        return report["passed"]
    cases = [c for c in spec["cases"] if not args.case or c["id"] in args.case]
    planned_per_arm = args.repeat * len(cases)
    judge_model = model_config["model"] if args.env_file else os.getenv("RJ_TEST_JUDGE_MODEL") or model_config["model"]
    report.update(planned=planned_per_arm * len(sources), completed=False, direct=args.direct,
                  prices_per_million=dict(currency=args.currency, input=args.input_price, output=args.output_price),
                  model=model_config["model"], judge=judge_model)
    write_report(out, report)
    for repetition in range(args.repeat):
        for i, case in enumerate(cases):
            for arm in execution_order(i + repetition):
                if arm not in sources:
                    continue
                folder = out / f"{case['id']}-{repetition + 1}-{arm}"
                folder.mkdir()
                job = dict(case=case["id"], dimension=case["dimension"], prompt=case_prompt(case, seed=123 + repetition),
                           seed=123 + repetition, browser=browser, vision_model=report["judge"], direct=args.direct,
                           image_provider=args.image_provider, capabilities=dict(image=args.image_provider != "none"),
                           **arm_options(arm))
                judge = MeteredModel(dict(model_config, model=judge_model, temperature=0, max_tokens=8192,
                                          use_environment_proxy=not args.direct), 1)
                row = await evaluate_arm(folder, job, case, sources[arm], spec["rubric"], judge, model_config)
                row.update(folder=folder.name, arm=arm, repeat=repetition + 1, seed=job["seed"],
                           judge_requests=judge.calls, judge_usage=judge.usage, judge_usage_complete=judge.usage_complete)
                if args.compare_decision_recheck:
                    row["repair"] = repair_outcome(row)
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
            first_delivery=first_delivery_summary(rows, planned_per_arm), usage=usage_summary(rows),
            p0=dict(declared=sum(len(coverage) for coverage in coverages),
                    visible=sum(bool(links) for coverage in coverages for links in coverage.values()),
                    complete_runs=sum(bool(coverage) and all(coverage.values()) for coverage in coverages)),
        )
        if args.resume_incomplete_stream or args.compare_stream_resume:
            recoveries = [row.get("generation", {}).get("stream_recovery", {}) for row in rows]
            continued = [row for row, recovery in zip(rows, recoveries) if recovery.get("continued")]
            report["summary"][arm]["stream_recovery"] = dict(
                interrupted=sum("failed_request" in item for item in recoveries),
                resumed=sum(bool(item.get("resumed")) for item in recoveries), continued=len(continued),
                accepted=sum(accepted_delivery(row) for row in continued))
            if args.compare_stream_resume:
                counts = [item.get("main_interruptions") for item in recoveries]
                report["summary"][arm]["stream_recovery"].update(
                    main_interruptions=sum(value for value in counts if type(value) is int),
                    unverified=sum(type(value) is not int for value in counts))
        if args.compare_playtest_polish:
            observed = [row.get("generation", {}).get("playtest_polish", {}) for row in rows]
            report["summary"][arm].update(polish_runs=sum(bool(item.get("cards")) for item in observed),
                                          preview_polish_runs=sum(bool(item.get("preview_cards")) for item in observed),
                                          comparison_runs=sum(bool(item.get("comparisons")) for item in observed))
        elif args.compare_decision_recheck:
            report["summary"][arm]["recheck"] = recheck_summary(rows)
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
    comparable_arms = True
    if "baseline" in sources:
        pairs = []
        stream_pairs = []
        for candidate in (r for r in report["records"] if r["arm"] == "candidate"):
            base = next(r for r in report["records"] if r["arm"] == "baseline" and
                        (r["case"], r["repeat"]) == (candidate["case"], candidate["repeat"]))
            initial = candidate.get("generation", {}).get("initial_revision")
            comparable = bool(initial and initial == base.get("generation", {}).get("initial_revision"))
            if feature:
                expected_limits = dict(max_run_tokens=args.max_run_tokens, max_task_seconds=max(60, args.timeout),
                                       budget_cost_weighted=False)
                for row in (base, candidate):
                    generation = row.get("generation", {})
                    trial = generation.get(feature, {})
                    comparable = (comparable and generation.get("model") == report["model"]
                                  and row["seed"] == base["seed"]
                                  and generation.get("max_requests") == args.max_requests
                                  and generation.get("task_limits") == expected_limits)
                    if args.compare_stream_resume:
                        comparable = comparable and stream_trial_matches(generation, arms[row["arm"]], row["seed"], judge_model)
                    else:
                        comparable = (comparable and trial.get("enabled") is arms[row["arm"]] and trial.get("seed") == row["seed"]
                                      and generation.get("stream_recovery", {}).get("enabled", False) is args.resume_incomplete_stream)
                    if args.compare_decision_recheck:
                        comparable = comparable and (arms[row["arm"]] or not trial.get("recheck"))
            scores = [r.get("scores") for r in (base, candidate)]
            delta = None
            if comparable and all(score and rubric_pass(score) is not None for score in scores):
                delta = sum(x["score"] for x in scores[1].values()) - sum(x["score"] for x in scores[0].values())
            pairs.append(dict(case=base["case"], repeat=base["repeat"], comparable=comparable,
                              baseline=base["passed"], candidate=candidate["passed"], score_delta=delta))
            if args.compare_stream_resume and comparable:
                baseline_stream = base["generation"]["stream_recovery"]
                trial_stream = candidate["generation"]["stream_recovery"]
                stream_pairs.append(dict(both_interrupted=baseline_stream["main_interruptions"] > 0 and trial_stream["main_interruptions"] > 0,
                                         candidate_interrupted=trial_stream["main_interruptions"] > 0,
                                         resumed=trial_stream["resumed"], continued=trial_stream["continued"],
                                         accepted=trial_stream["continued"] and accepted_delivery(candidate)))
        report["pairs"] = pairs
        if args.compare_stream_resume:
            report["stream_resume_evidence"] = dict(comparable=len(stream_pairs), **{
                key: sum(pair[key] for pair in stream_pairs)
                for key in ("both_interrupted", "candidate_interrupted", "resumed", "continued", "accepted")})
        if feature:
            counts = dict(enabled_only=0, disabled_only=0, both=0, neither=0, unverified=0)
            outcomes = {(True, True): "both", (False, False): "neither", (True, False): "disabled_only", (False, True): "enabled_only"}
            for pair in pairs:
                outcome = outcomes[pair["baseline"], pair["candidate"]] if pair["comparable"] else "unverified"
                counts[outcome] += 1
            report[prefix + "_comparison"] = counts
            comparable_arms = counts["unverified"] == 0
            report["release_targets"][label + "对照两组配置及初始版本可比"] = comparable_arms
    write_report(out, report)
    return (production_ready and rubric_ready is True and delivery_ready is True
            and comparable_arms
            and (args.image_provider == "none" or assets_ready is True))


def main():
    spec = read_json(SUITE)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--mode", choices=["self-check", "live", "calibrate", "prepare-blind", "score-blind"],
                   default="self-check")
    p.add_argument("--output", required=True, type=Path)
    p.add_argument("--case", action="append", choices=[c["id"] for c in spec["cases"]])
    comparison = p.add_mutually_exclusive_group()
    comparison.add_argument("--baseline-source", type=Path, help="旧版 source 目录，须含 benchmark_snapshot 的 manifest.json")
    comparison.add_argument("--compare-playtest-polish", action="store_true",
                            help="同一源码对照实机打磨：baseline 关闭，candidate 开启；live 须给定 --max-run-tokens")
    comparison.add_argument("--compare-decision-recheck", action="store_true",
                            help="同一源码对照玩法改后自动复验：baseline 关闭，candidate 开启；live 须给定 --max-run-tokens")
    comparison.add_argument("--compare-stream-resume", action="store_true",
                            help="同一源码仅 candidate 在主模型断流后续作一次；须给定正数 --max-run-tokens")
    p.add_argument("--repeat", type=int, default=2)
    p.add_argument("--max-requests", type=int, default=90)
    p.add_argument("--timeout", type=int, default=900)
    p.add_argument("--max-run-tokens", type=int, default=0)
    p.add_argument("--resume-incomplete-stream", action="store_true",
                   help="制作主模型断流后从原检查点续作一次，不增加预算；须指定正数 --max-run-tokens")
    p.add_argument("--browser", default=os.getenv("RUOJING_BROWSER", ""))
    p.add_argument("--env-file", type=Path, help="live：从指定文件读取 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY，制作与评审同模型")
    p.add_argument("--direct", action="store_true", help="live：制作和评审模型请求不使用环境代理")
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
    if args.mode != "live" and (args.env_file or args.direct):
        p.error("--env-file 和 --direct 仅用于 live 模式")
    if args.compare_stream_resume and args.resume_incomplete_stream:
        p.error("--compare-stream-resume 不可与全组续作 --resume-incomplete-stream 同时使用")
    if (args.resume_incomplete_stream or args.compare_stream_resume) and (
            args.mode not in ("self-check", "live") or args.baseline_source or args.max_run_tokens <= 0):
        p.error("断流续作仅支持同一源码的 self-check 或 live，须指定正数 --max-run-tokens")
    if (args.compare_playtest_polish or args.compare_decision_recheck) and (
            args.mode not in ("self-check", "live") or args.mode == "live" and args.max_run_tokens <= 0):
        p.error("运行开关对照仅支持 self-check 或指定正数 --max-run-tokens 的 live 模式")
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
        model_config = None
        if args.env_file:
            if any(args.env_file.resolve().is_relative_to(path) for path in benchmark_snapshot.input_roots(benchmark_snapshot.ROOT)):
                p.error("配置文件须放在冻结源码范围之外")
            model_config = model_credentials(args.env_file)
        elif args.mode == "live":
            if not all(os.getenv(key) for key in ("RJ_TEST_URL", "RJ_TEST_MODEL", "RJ_TEST_KEY")):
                p.error("live 模式需要 RJ_TEST_URL、RJ_TEST_MODEL、RJ_TEST_KEY 或 --env-file")
            model_config = dict(base_url=os.environ["RJ_TEST_URL"], api_key=os.environ["RJ_TEST_KEY"],
                                model=os.environ["RJ_TEST_MODEL"])
        if args.image_provider != "none" and (args.mode != "live" or not os.getenv("RJ_TEST_IMAGE_KEY")):
            p.error("生图分组需要 live 模式与 RJ_TEST_IMAGE_KEY")
        if args.baseline_source:
            source_hash(args.baseline_source)
        browser = args.browser or WebEngine(Settings(out / "discovery/settings.json")).browser()
        if not browser:
            p.error("未找到 Chromium，请使用 --browser 指定")
        passed = asyncio.run(execute(args, spec, browser, out, model_config))
    except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
        p.error(str(exc))
    print(out / "report.md")
    return 0 if passed else 1
