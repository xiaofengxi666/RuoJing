"""Stage-zero DSL experiment. References never enter the model's project."""
import asyncio
import hashlib
import json
import re
import shutil
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import benchmark_snapshot
from .benchmark import MeteredModel, save
from .engines.dsl import DslEngine
from .engines.web import WebEngine
from .playtesting import PlayScenario, run_scenario
from .runtime.team import Team
from .runtime.harness import HarnessSnapshot
from .services import Services
from . import usage as usage_ledger


# --compare-agent-setting 的候选组：写法同基线组（如 dsl → dsl-candidate），只改运行开关。
CANDIDATE_SUFFIX = "-candidate"

CASES = [
    dict(id="collect-three", positions=[2, 4, 6], values=[1, 1, 1], goal=3, result="win"),
    dict(id="weighted-coins", positions=[2, 4, 6], values=[1, 5, 1], goal=7, result="win"),
    dict(id="hazard", positions=[2, 4, 8], values=[1, 1, 1], goal=3, hazard=6, result="lose"),
    dict(id="countdown", positions=[2, 4, 6], values=[1, 1, 1], goal=3, deadline=5, result="win"),
    dict(id="reverse-course", positions=[-2, -4, -6], values=[1, 1, 1], goal=3, result="win"),
]
HOLDOUT_CASES = [
    dict(id="bronze-bonus", positions=[2, 5, 8], values=[2, 1, 4], goal=7, result="win"),
    dict(id="west-express", positions=[-2, -5, -8], values=[3, 2, 1], goal=6, result="win"),
    dict(id="bank-early", positions=[2, 5, 8], values=[2, 3, 7], goal=5, result="win"),
    dict(id="toll-crossing", positions=[-2, -5, -9], values=[2, 4, 8], goal=14, hazard=-7, result="lose"),
    dict(id="sunset-run", positions=[2, 5, 8], values=[2, 3, 4], goal=9, deadline=5, result="win"),
]

# Each mutation applies once to a playable reference. Only the broken main.rj goes into the live project.
REPAIR_FAULTS = {
    "bronze-bonus": ("spawn Coin1 at", "spawn Cion1 at", "RJD2003"),
    "west-express": ('move(input.axis2("move") * 4)', 'move(input.axis2("move") * 4, 1)', "RJD2105"),
    "bank-early": ("state score: int = 0", 'state score: int = "0"', "RJD2100"),
    "toll-crossing": ("entity Hazard { mesh box", "entity Hazard { mesh crate", "RJD3007"),
    "sunset-run": ("state score: int = 0", "state score: int = 0\nstate score: int = 0", "RJD2002"),
}
REPAIR_CASES = [dict(case, id=f"repair-{case['id']}", repair=REPAIR_FAULTS[case["id"]])
                for case in HOLDOUT_CASES if case["id"] in REPAIR_FAULTS]
SUITES = {"pilot": CASES, "holdout": HOLDOUT_CASES, "repair": REPAIR_CASES}


def prompt(case):
    pickups = ", ".join(f"({x},0) 得 {value} 分" for x, value in zip(case["positions"], case["values"]))
    extra = (f"危险物在 ({case['hazard']},0)，碰到立即失败。" if case.get("hazard") else "")
    extra += (f"开局 {case['deadline']} 秒内收齐获胜，否则失败。" if case.get("deadline") else "")
    task = (f"修复现有的 2D 收集游戏 {case['id']}。先用 dsl_check 复现编译错误，再修复源码并验证原有玩法。"
            if "repair" in case else f"制作完整可玩的 2D 收集游戏 {case['id']}。")
    return (task + "玩家从 (0,0) 出发，以 4 米/秒用方向键或 WASD 移动。"
            f"玩家为宽高 0.9 的方块；金币半径 0.35，碰到消失，每个只能计一次分。金币位置与分值：{pickups}。"
            f"总分达到 {case['goal']} 胜利。{extra}显示得分、操作说明、结算和重开。结束后停止游戏逻辑，重开还原金币、分数、时间。"
            "手机使用左下角圆形摇杆 #rjjoy（宽高120px、left:24px、bottom:24px），按住圆心右侧36px向右，左侧36px向左；"
            "键盘和触屏均要能收集和重开。结算重开按钮固定 id=rjovb。"
            "window.__ruojingInspect 必须返回真实游戏状态 {phase:'playing'|'over',result:''|'win'|'lose',states:{score},time}，"
            "不可伪造测试状态。页面就绪后立即开局并进入真实 playing 状态，操作说明直接显示在 HUD，不添加拦截输入的开始菜单；"
            "window.__ruojingReady 在可操作时设 true。phase 不得把菜单或暂停伪装为 playing。保持两个入口相同的真实玩法。"
            "使用本项目引擎原生工作流完成、运行和自测。本次仅评估上述功能，不进行截图评审或视觉打磨；"
            "不调用图像/3D/音频生成或视觉模型，不导出压缩包。")


def reference_dsl(case):
    lines = [f"game {case['id'].replace('-', '_')} 2d", "state score: int = 0",
             "material Hero { color #4f8cff }", "material Gold { color #f5c542 }",
             "entity Player { mesh box { width 0.9 height 0.9 material Hero }",
             "collider box { width 0.9 height 0.9 }",
             'on update { move(input.axis2("move") * 4) }']
    for i, value in enumerate(case["values"]):
        lines.append(f"on collide(pickup: Coin{i}) {{ score += {value}; destroy(pickup) }}")
    if case.get("hazard"):
        lines.append('on collide(obstacle: Hazard) { end(lose, "碰到危险物") }')
    lines += ["}", "spawn Player at (0,0)"]
    for i, x in enumerate(case["positions"]):
        lines += [f"entity Coin{i} {{ mesh sphere {{ radius 0.35 material Gold }} collider sphere {{ radius 0.35 trigger }} }}",
                  f"spawn Coin{i} at ({x},0)"]
    if case.get("hazard"):
        lines += ["entity Hazard { mesh box { width 0.9 height 0.9 } collider box { width 0.9 height 0.9 trigger } }",
                  f"spawn Hazard at ({case['hazard']},0)"]
    lines += ['ui { text "得分: {score} / 方向键或左下摇杆移动" at topLeft size 18 color #fff }',
              f'when score >= {case["goal"]} {{ end(win, "收集完成") }}']
    if case.get("deadline"):
        lines.append(f'when time >= {case["deadline"]} {{ end(lose, "时间到") }}')
    return "\n".join(lines) + "\n"


def repair_source(case):
    source = reference_dsl(case)
    original, broken, _ = case["repair"]
    if source.count(original) != 1:
        raise ValueError(f"{case['id']}: expected exactly one mutation site")
    return source.replace(original, broken, 1)


async def verify_repair_seed(case, engine, root):
    """Check the actual starter with the frozen compiler before exposing it to an agent."""
    source = (root / "main.rj").read_bytes()
    lines = source.decode("utf-8").splitlines()
    result = await engine.check(root)
    errors = [{"file": d.get("file"), "line": d.get("line"), "code": d.get("code")}
              for d in result.diagnostics if d.get("severity") == "error"]
    expected_code = case["repair"][2]
    if (result.ok or not errors or any(e["file"] != "main.rj" or e["code"] != expected_code
                                       or type(e["line"]) is not int or not 1 <= e["line"] <= len(lines)
                                       for e in errors)):
        raise ValueError(f"{case['id']}: expected located {expected_code}, got {errors} ({result.error_code})")
    return dict(sha256=hashlib.sha256(source).hexdigest(), errors=errors)


async def prepare_web_scaffold(output, compiler):
    # Compile an empty program once. The Web arm gets the very same input library,
    # DOM and CSS as both compiled arms, without any case-specific game logic.
    seed = output / "runtime-seed"
    seed.mkdir()
    (seed / "main.rj").write_text("game Benchmark 2d\nstate score: int = 0\n", encoding="utf-8")
    engine = DslEngine({})
    engine.compiler_cmd = lambda: compiler
    checked = await engine.validate(seed)
    if not checked.ok:
        raise ValueError(f"Cannot prepare the shared input runtime: {checked.log}")
    scaffold = output / "web-scaffold"
    fixture = Path(__file__).parents[1] / "benchmarks" / "fixtures" / "dsl-web"
    shutil.copytree(fixture, scaffold)
    for name in ("index.html", "style.css", "src/rj.js"):
        shutil.copyfile(seed / "export/web" / name, scaffold / name)
    return scaffold


def reference_web(case, speed=4):
    # Only the rules and drawing are a reference solution. Controls, inspection
    # and restart come from the same scaffold installed before the live Web task.
    return """import { startGame } from './game-runtime.js';
const cfg = CONFIG;
const canvas = document.getElementById('game'), ctx = canvas.getContext('2d');
startGame({
  initialState() {
    return { x: 0, y: 0, score: 0, coins: cfg.positions.map((x, i) => ({ x, value: cfg.values[i], alive: true })) };
  },
  update(s, { dt, time, move, end }) {
    s.x += SPEED * dt * move.x;
    s.y += SPEED * dt * move.y;
    for (const coin of s.coins) {
      if (coin.alive && Math.abs(s.x - coin.x) < .8 && Math.abs(s.y) < .8) {
        s.score += coin.value;
        coin.alive = false;
      }
    }
    if (cfg.hazard && Math.abs(s.x - cfg.hazard) < .9 && Math.abs(s.y) < .9) end('lose');
    else if (s.score >= cfg.goal) end('win');
    else if (cfg.deadline && time >= cfg.deadline) end('lose');
  },
  draw(s) {
    canvas.width = innerWidth;
    canvas.height = innerHeight;
    ctx.fillStyle = '#101827';
    ctx.fillRect(0, 0, innerWidth, innerHeight);
    const scale = Math.min(innerWidth / 40, innerHeight / 30);
    ctx.fillStyle = '#f5c542';
    for (const coin of s.coins) {
      if (coin.alive) {
        ctx.beginPath();
        ctx.arc(innerWidth / 2 + coin.x * scale, innerHeight / 2, .35 * scale, 0, 7);
        ctx.fill();
      }
    }
    ctx.fillStyle = '#4f8cff';
    ctx.fillRect(innerWidth / 2 + (s.x - .45) * scale, innerHeight / 2 - (s.y + .45) * scale, .9 * scale, .9 * scale);
    document.getElementById('rjui').textContent = '得分 ' + s.score + ' / 方向键或摇杆移动';
  },
});
""".replace("CONFIG", json.dumps(case)).replace("SPEED", str(speed))


def reference_ts(case):
    lines = [f'game("{case["id"]}", "2d");', 'material("Hero", {color:"#4f8cff"});',
             'material("Gold", {color:"#f5c542"});', 'let score = 0;',
             'class Player { mesh = box({width:0.9,height:0.9,material:"Hero"});',
             'collider = box({width:0.9,height:0.9});', 'update() { move(mul(input.axis2("move"), 4)); }']
    for i, value in enumerate(case["values"]):
        lines.append(f'collide_coin{i}(pickup: Coin{i}) {{ score += {value}; destroy(pickup); }}')
    if case.get("hazard"):
        lines.append('collide_hazard(obstacle: Hazard) { end(lose, "碰到危险物"); }')
    lines += ['}', 'spawn(Player, vec2(0,0));']
    for i, x in enumerate(case["positions"]):
        lines += [f'class Coin{i} {{ mesh = sphere({{radius:0.35,material:"Gold"}}); collider = trigger(sphere({{radius:0.35}})); }}',
                  f'spawn(Coin{i}, vec2({x},0));']
    if case.get("hazard"):
        lines += ['class Hazard { mesh = box({width:0.9,height:0.9}); collider = trigger(box({width:0.9,height:0.9})); }',
                  f'spawn(Hazard, vec2({case["hazard"]},0));']
    lines += ['text("得分: {score} / 方向键或左下摇杆移动", {at:"topLeft",size:18,color:"#fff"});',
              f'when(score >= {case["goal"]}, () => {{ end(win, "收集完成"); }});']
    if case.get("deadline"):
        lines.append(f'when(time >= {case["deadline"]}, () => {{ end(lose, "时间到"); }});')
    return "\n".join(lines) + "\n"


def scenarios(case, device, entry="index.html"):
    left = case["positions"][0] < 0
    movement = (dict(action="key", key="ArrowLeft" if left else "ArrowRight") if device == "desktop"
                else dict(action="touch", x=48 if left else 120, y=760))
    finish_distance = abs(case.get("hazard", case["positions"][-1]))
    route_ms = 2200 + max(0, finish_distance - 6) * 500
    score = (sum(value for position, value in zip(case["positions"], case["values"]) if abs(position) < finish_distance)
             if case.get("hazard") else case["goal"])
    def expect(area, path, value=None, operator="equals"):
        return dict(area=area, path=path, operator=operator, value=value)
    steps = [dict(action="inspect", label="真实初始状态", expect=expect("start", "states.score", 0)),
             dict(action="inspect", label="页面就绪即开局", expect=expect("start", "phase", "playing")),
             dict(**movement, duration_ms=650, label="操作并拾取首枚金币", expect=expect("progress", "states.score", case["values"][0])),
             dict(**movement, duration_ms=route_ms, label="走完路线自然结算", capture=True, expect=expect("ending", "result", case["result"])),
             dict(action="inspect", label="核对一次性计分", expect=expect("progress", "states.score", score)),
             dict(**movement, duration_ms=400, label="结算后输入不计分", expect=expect("controls", "states.score", operator="unchanged")),
             dict(action="click" if device == "desktop" else "touch", selector="#rjovb", label="真实重开", capture=True, expect=expect("restart", "states.score", 0)),
             dict(action="inspect", label="重新进入游戏", expect=expect("restart", "phase", "playing")),
             dict(**movement, duration_ms=650, label="重开后金币恢复", expect=expect("restart", "states.score", case["values"][0]))]
    result = [PlayScenario(name=f"{case['id']}-{device}", entry=entry, device=device, seed=125, steps=steps)]
    if case.get("deadline"):
        result.append(PlayScenario(name=f"{case['id']}-timeout-{device}", entry=entry, device=device,
                                  steps=[dict(action="wait", duration_ms=5000, label="等待倒计时"),
                                         dict(action="wait", duration_ms=500, label="无操作超时", expect=expect("ending", "result", "lose"))]))
    return result


async def evaluate(browser, root, output, case, entry="index.html"):
    rows = []
    for device in ("desktop", "mobile"):
        for scenario in scenarios(case, device, entry):
            result = await run_scenario(browser, root, output / scenario.name, scenario)
            save(output / scenario.name / "report.json", result)
            rows.append(dict(name=scenario.name, ok=result["ok"], checks=result["checks"], errors=result["errors"],
                             evaluated=result.get("evaluated", bool(result.get("initial") or result["checks"]))))
    return dict(passed=bool(rows) and all(row["ok"] for row in rows),
                evaluated=bool(rows) and all(row["evaluated"] for row in rows), scenarios=rows)


def check_metrics(events):
    metrics = dict(first_check_passed=None, first_check_tool=None, first_check_outcome=None,
                   first_check_error_codes=None, repair_rounds=None, reached_passing_check=None, reads_before_repair=None)
    seen = set()
    edited = False
    for event in events:
        data = event.get("data", {})
        if event.get("type") == "file.changed" and data.get("path"):
            edited = True
        # 检查失败之后、下一次改动之前的 read_file：衡量修诊断前为看清出错行多花的读取。
        if (event.get("type") == "tool.completed" and data.get("tool") == "read_file" and not data.get("replayed")
                and metrics["first_check_passed"] is False and not edited):
            metrics["reads_before_repair"] += 1
        if (event.get("type") != "tool.completed" or data.get("tool") not in {"dsl_check", "engine_validate", "engine_run"}
                or not isinstance(data.get("ok"), bool)):
            continue
        key = (event.get("task_id"), data.get("subagent_id"), data.get("tool"), data.get("call_id"))
        if data.get("replayed") and key in seen:
            continue
        seen.add(key)
        if metrics["first_check_passed"] is None:
            receipt = data.get("receipt") or {}
            outcome = receipt.get("outcome") or ("ok" if data["ok"] else "unclassified")
            if outcome == "unclassified" and data.get("error_code") in {"NOT_CONFIGURED", "DSL_COMPILER_MISSING", "BROWSER_MISSING"}:
                outcome = "environment-error"
            metrics.update(first_check_passed=data["ok"], first_check_tool=data["tool"], first_check_outcome=outcome,
                           first_check_error_codes=receipt.get("error_codes"), repair_rounds=0, reached_passing_check=False,
                           reads_before_repair=0)
        elif edited:
            metrics["repair_rounds"] += 1
        if data["ok"]:
            metrics["reached_passing_check"] = True
            break
        edited = False
    return metrics


def comparison(records, expected, arms=("web", "dsl")):
    """Incomplete pairs, missing usage/prices, and a small pilot cannot approve rollout.

    Without a Web arm this is a switch comparison (`--compare-agent-setting`): the
    first arm is the baseline and the DSL-vs-Web adoption gate does not apply."""
    groups = {}
    for arm in arms:
        rows = [row for row in records if row["arm"] == arm]
        usage_known = bool(rows) and all(row.get("usage_complete") for row in rows)
        groups[arm] = dict(tasks=len(rows), successes=sum(bool(row.get("success")) for row in rows),
                           completed_runs=sum(row.get("run_status") == "completed" for row in rows),
                           requests=sum(row.get("model_requests", 0) for row in rows),
                           steps=sum(row.get("steps", 0) for row in rows),
                           first_checks=sum(row.get("first_check_passed") is not None for row in rows),
                           first_checks_passed=sum(row.get("first_check_passed") is True for row in rows),
                           reads_before_repair=sum(row.get("reads_before_repair") or 0 for row in rows),
                           prompt_tokens=sum(row.get("usage", {}).get("prompt_tokens", 0) for row in rows) if usage_known else None,
                           output_tokens=sum(row.get("usage", {}).get("completion_tokens", 0) for row in rows) if usage_known else None,
                           cached_tokens=sum(row["cached_prompt_tokens"] for row in rows) if rows and all(row.get("cached_prompt_tokens") is not None for row in rows) else None,
                           cost=sum(row["estimated_cost"] for row in rows) if rows and all(row.get("estimated_cost") is not None for row in rows) else None)
        group = groups[arm]
        failed = [row for row in rows if row.get("first_check_passed") is False]
        group["first_failure_outcomes"] = dict(sorted(Counter(row.get("first_check_outcome") or "unclassified" for row in failed).items()))
        group["first_failure_rjd"] = dict(sorted(Counter(code for row in failed for code in set(row.get("first_check_error_codes") or [])).items()))
        group["first_failures_without_receipt"] = sum(row.get("first_check_error_codes") is None for row in failed)
        group["uncached_tokens"] = (group["prompt_tokens"] - group["cached_tokens"] if group["prompt_tokens"] is not None and group["cached_tokens"] is not None else None)
        group["total_tokens"] = group["prompt_tokens"] + group["output_tokens"] if usage_known else None
    pairs = [{(row.get("repeat", 0), row["case"]) for row in records if row["arm"] == arm} for arm in arms]
    # A task exhausting its fixed budget is a measured failure, not missing data.
    # Paused runs, transport failures, and duplicate/unpaired tasks cannot approve rollout.
    complete = (bool(pairs) and all(len(pair) == expected and pair == pairs[0] for pair in pairs)
                and all(group["tasks"] == expected for group in groups.values())
                and all(row.get("run_status") in {"completed", "incomplete", "failed"} and not row.get("timed_out")
                        and ((row.get("after") or {}).get("evaluated") is True
                             or (row.get("after") is None and (row.get("static") or {}).get("ok") is False))
                        and row.get("usage_complete") and not row.get("error_type") for row in records))
    for group in groups.values():
        group["success_rate"] = group["successes"] / expected if complete and expected else None
    adoption = "web" in arms
    base_arm = "web" if adoption else arms[0]
    baseline = groups.get(base_arm, {})
    candidates = {}
    for arm in arms:
        if arm == base_arm:
            continue
        group = groups[arm]
        token_saving = 1 - group["total_tokens"] / baseline["total_tokens"] if complete and baseline.get("total_tokens") else None
        cost_saving = 1 - group["cost"] / baseline["cost"] if complete and baseline.get("cost") else None
        eligible = complete and expected >= 5 and cost_saving is not None
        gate = ("pass" if cost_saving >= .30 and group["successes"] >= baseline["successes"] and group["successes"] > 0 else "fail") if eligible else "pending"
        candidates[arm] = dict(token_saving=token_saving, cost_saving=cost_saving, gate=gate if adoption else "not-applicable")
    passed = [arm for arm, value in candidates.items() if value["gate"] == "pass"]
    gate = ("not-applicable" if not adoption else "pass" if passed
            else "pending" if not candidates or any(value["gate"] == "pending" for value in candidates.values()) else "fail")
    return dict(groups=groups, paired_complete=complete, candidates=candidates, gate=gate,
                token_saving=candidates.get("dsl", {}).get("token_saving"), cost_saving=candidates.get("dsl", {}).get("cost_saving"),
                selected_syntax=min(passed, key=lambda arm: groups[arm]["cost"]) if passed else None,
                limitation="Small pilot of collection games; fun, complex projects, and engines other than Web are not validated.")


def markdown(report):
    title = {"holdout": "DSL 留出题对照", "repair": "DSL 编译错误修复题对照"}.get(report.get("suite"), "DSL 第 0 阶段试点")
    lines = [f"# {title}", "", f"模式：{report['mode']}；模型：{report.get('model') or '无模型'}", "",
             "| 题目 | 写法 | 运行状态 | 浏览器通过 | 步数 | 模型调用 | 网络尝试 | 完整用量回执 | 已报告输入 | 缓存命中 / 有明细的输入 | 已报告输出 | 首检结论 | 已复检的修复轮数 | 曾通过检查 |", "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|"]
    for row in report["records"]:
        first = row.get("first_check_outcome") or {True: "ok", False: "unclassified"}.get(row.get("first_check_passed"), "—")
        rounds = row.get("repair_rounds")
        passed = {True: "是", False: "否"}.get(row.get("reached_passing_check"), "—")
        reported = row.get("usage", {})
        attempts = coverage = cache_cell = "—"
        if "model_calls" in row:
            calls = row["model_calls"]
            usage = usage_ledger.bucket()
            for call in calls:
                usage_ledger.add(usage, call)
            attempts = usage_ledger.network_attempts_text(usage)
            coverage = usage["calls"] - usage["unknown_calls"]
            if usage["cache_reported_calls"]:
                cache_cell = f"{usage['cached_tokens']} / {usage['cache_covered_prompt_tokens']}"
            reported = {key: value for key, value in reported.items() if any(call.get(key) is not None for call in calls)}
        elif row.get("cached_prompt_tokens") is not None:
            cache_cell = str(row["cached_prompt_tokens"])
        browser_result = row.get("after", {}).get("passed", "—")
        if row.get("after", {}).get("evaluated") is False:
            browser_result = "未测得"
        lines.append(f"| {row['case']} | {row['arm']} | {row.get('run_status', 'self-check')} | "
                     f"{browser_result} | {row.get('steps', '—')} | "
                     f"{row.get('logical_model_calls', '—')} | {attempts} | {coverage} | {reported.get('prompt_tokens', '—')} | "
                     f"{cache_cell} | {reported.get('completion_tokens', '—')} | "
                     f"{first} | {rounds if rounds is not None else '—'} | {passed} |")
    if report.get("comparison"):
        value = report["comparison"]
        if value["paired_complete"]:
            rates = [f"{arm} {group['successes']}/{group['tasks']}" for arm, group in value["groups"].items()]
            lines += ["", "完整配对的功能成功率为 " + "、".join(rates) + "。"]
        lines += ["", "首检失败分布（同一次首检的同一错误码只计一次，不计警告）：", "",
                  "| 写法 | 首检通过/已检查 | 失败分类 | RJD 错误码 | 无结构化回执的失败数 | 检查失败后、改动前的 read_file |",
                  "|---|---:|---|---|---:|---:|"]
        for arm, group in value["groups"].items():
            outcomes = ", ".join(f"{key}: {count}" for key, count in group.get("first_failure_outcomes", {}).items())
            codes = ", ".join(f"{key}: {count}" for key, count in group.get("first_failure_rjd", {}).items())
            lines.append(f"| {arm} | {group['first_checks_passed']}/{group['first_checks']} | {outcomes or '—'} | {codes or '—'} | {group.get('first_failures_without_receipt', '—')} | {group.get('reads_before_repair', '—')} |")
        conditions = report.get("conditions", {})
        settings = conditions.get("agent_settings_comparison")
        if settings:
            lines += ["", f"开关对照：候选组 `{conditions['arms'][-1]}` 在基线设置上覆盖 `{json.dumps(settings, ensure_ascii=False)}`。"]
        if conditions.get("compare_repair_tools"):
            lines += ["", "工具集对照中，基线使用常规 DSL 工具，候选组使用 dsl_repair。"]
        if baseline := conditions.get("baseline_agent_settings"):
            lines.append(f"基线设置为 `{json.dumps(baseline, ensure_ascii=False)}`。")
        if conditions.get("retry_transient"):
            lines += ["", "两组遇到响应输出前的临时故障最多重试一次，每次尝试占一个请求名额。",
                      "下表按实际请求编号记录故障与重试。缺失的用量保留为未知。", "",
                      "| 题目 | 写法 | 请求编号 | 重试自 | 结果 | HTTP 状态 | 传输错误 |",
                      "|---|---|---:|---:|---|---:|---|"]
            for row in report["records"]:
                for call in row.get("model_calls", []):
                    if call.get("error_type") or call.get("retry_of"):
                        outcome = call.get("error_code") or call.get("error_type") or call["status"]
                        lines.append(f"| {row['case']} | {row['arm']} | {call['request_number']} | {call.get('retry_of', '—')} | {outcome} | {call.get('http_status', '—')} | {call.get('transport_error', '—')} |")
        lines += ["", f"阶段门槛：{value['gate']}；候选结果：{json.dumps(value['candidates'], ensure_ascii=False)}。"]
        if value["gate"] != "not-applicable":
            lines.append("费用门槛需要明确单价和完整配对。")
        lines += ["", value["limitation"]]
    return "\n".join(lines) + "\n"


async def run_case(case, arm, folder, browser, config, args):
    # 开关对照的候选组与基线组用同一种写法，只多出 --compare-agent-setting 指定的运行开关。
    syntax = arm.removesuffix(CANDIDATE_SUFFIX)
    overrides = dict(getattr(args, "baseline_agent_settings", None) or {})
    if syntax != arm:
        overrides.update(args.compare_agent_settings)
    meter = MeteredModel(config, args.max_requests, retry_transient=getattr(args, "retry_transient", False))
    # The requested public endpoint is contacted directly; unrelated desktop proxy
    # environment variables must not redirect an isolated experiment.
    http = httpx.AsyncClient(timeout=httpx.Timeout(180, connect=30), trust_env=False)
    meter.client._client = lambda: http
    snapshot = args._harness_ts if syntax == "ts" else args._harness
    svc = Services.create(folder / "home", model=meter, harness_snapshot=snapshot)
    svc.settings.update({"llm": {"base_url": config["base_url"], "model": config["model"], "max_tokens": config["max_tokens"],
                                  "protocol": config.get("protocol", "openai"), "reasoning_effort": config.get("reasoning_effort", "off")},
                         "engines": {"browser_path": browser}, "concurrency": {"tasks": 1, "llm": 1},
                         "agent": {"max_steps": args.max_steps, "max_run_tokens": args.max_run_tokens,
                                   "max_replans": 0, "max_continuations": 0, "max_session_resumes": 0, **overrides}})
    svc.reload()
    svc.engines["dsl"].compiler_cmd = lambda: args._compiler
    team = Team(svc)
    row = dict(case=case["id"], arm=arm, success=False, agent_overrides=overrides,
               started_at=datetime.now(timezone.utc).isoformat())
    profile = "dsl_repair" if syntax != arm and getattr(args, "compare_repair_tools", False) else None
    row["tool_profile"] = profile
    started = time.monotonic()
    try:
        project = svc.storage.create_project(case["id"], "dsl" if syntax == "ts" else syntax, "2d")
        pid = project["id"]
        if syntax in {"dsl", "ts"}:
            source = 'game("Pilot", "2d");\nlet score = 0;\n' if syntax == "ts" else 'game Pilot 2d\nstate score: int = 0\n'
            if "repair" in case:
                source = repair_source(case)
            svc.storage.write_game_file(pid, "main.rj.ts" if syntax == "ts" else "main.rj", source)
        svc.ensure_scaffold(pid)
        root = svc.storage.game_dir(pid)
        if syntax == "web":
            shutil.copytree(args._web_scaffold, root, dirs_exist_ok=True)
        engine = svc.engine_for(project)
        if "repair" in case:
            row["seed_check"] = await verify_repair_seed(case, engine, root)
        source_prompt = "\n使用 .rj.ts TypeScript 子集源码。" if syntax == "ts" else "\n使用 .rj 源码。" if syntax == "dsl" else "\n使用原生 Web JavaScript 源码。"
        if syntax == "web":
            source_prompt += (" 从已接好运行库的 src/main.js 实现 initialState、update、draw。"
                              "move 提供方向键和摇杆输入，end 显示结算。重开和状态检查已连接到游戏状态。")
        row["task_sha"] = hashlib.sha256(prompt(case).encode()).hexdigest()
        save(folder / "input.json", dict(prompt=prompt(case) + source_prompt, files=svc.storage.list_game_files(pid)))
        run = team.start(pid, prompt(case) + source_prompt, mode="expert", role="dsl_engineer" if syntax in {"dsl", "ts"} else "web_engineer",
                         production_route="engine", quality=args.quality, creation_stage="prototype",
                         knowledge_enabled=False, game_wiki_enabled=False,
                         generation_options={"image": False, "model3d": False}, tool_profile=profile)
        row.update(project_id=pid, run_id=run["id"], harness_sha=run.get("harness_sha"), runtime_sha=run.get("runtime_sha"),
                   production=run.get("production"))
        try:
            await asyncio.wait_for(asyncio.shield(team.active[run["id"]]), args.timeout)
        except TimeoutError:
            await team.cancel(run["id"])
            row["timed_out"] = True
        row.update(run_status=run["status"], pause_reason=run.get("pause_reason"),
                   steps=sum(task.get("steps", 0) for task in run.get("tasks", [])),
                   sessions=len(run.get("session_model_calls", {})),
                   logical_model_calls=sum(map(len, run.get("session_model_calls", {}).values())))
        row.update(check_metrics(svc.storage.iter_run_events(pid, run["id"])))
        row["prompt_budgets"] = [task["diagnostics"]["prompt_budget"] for task in run.get("tasks", [])
                                 if task.get("diagnostics", {}).get("prompt_budget")]
        static = await engine.validate(root)
        if syntax in {"dsl", "ts"}:
            built = await engine.run(root)
            entry = "export/web/index.html"
        else:
            built, entry = static, "index.html"
        row["static"] = dict(ok=static.ok, error_code=static.error_code)
        if built.ok:
            row["after"] = await evaluate(browser, root, folder / "oracle", case, entry)
            if row["after"].get("evaluated") is False:
                row["error_type"] = "OracleUnavailable"
        row["success"] = None if row.get("error_type") == "OracleUnavailable" else static.ok and row.get("after", {}).get("passed", False)
        row["delivery_success"] = run["status"] == "completed" and row["success"]
        save(folder / "run.json", run)
    except Exception as error:
        row["error_type"] = type(error).__name__
    finally:
        await team.shutdown()
        await http.aclose()
        await asyncio.to_thread(svc.preview.close)
        completed = [call for call in meter.call_records if call["status"] == "completed"]
        cached = sum(call["cached_tokens"] for call in completed) if meter.usage_complete and completed and all("cached_tokens" in call for call in completed) else None
        _, cost = meter.costs(args.input_price, args.output_price, cached_input_price=args.cached_input_price)
        row.update(model_requests=meter.calls, usage=meter.usage, usage_complete=meter.usage_complete,
                   cached_prompt_tokens=cached, estimated_cost=cost, model_calls=meter.call_records,
                   finished_at=datetime.now(timezone.utc).isoformat(),
                   elapsed_seconds=round(time.monotonic() - started, 3))
        save(folder / "result.json", row)
    return row


async def execute(args, config=None):
    args.output = args.output.resolve()
    suite = SUITES[args.suite]
    selected = [case for case in suite if not args.cases or case["id"] in args.cases]
    if not selected or set(args.cases or ()) - {case["id"] for case in suite}:
        raise ValueError("Unknown case in this suite; available: " + ", ".join(case["id"] for case in suite))
    for case in selected:
        for device in ("desktop", "mobile"):
            scenarios(case, device)
    browser = args.browser or WebEngine({}).browser()
    if not browser:
        raise ValueError("Edge/Chrome is required for the independent oracle")
    benchmark_snapshot.prepare_output(args.output)
    compiler = DslEngine({}).compiler_cmd()
    if not compiler or Path(compiler[-1]).suffix != ".mjs":
        raise ValueError("Build the DSL compiler first: node dsl/scripts/build.mjs")
    frozen_compiler = args.output / "compiler" / "rjc.mjs"
    frozen_compiler.parent.mkdir()
    shutil.copyfile(compiler[-1], frozen_compiler)
    args._compiler = [compiler[0], str(frozen_compiler)]
    web_runtime = None
    if "web" in args.arms or args.mode == "self-check":
        args._web_scaffold = await prepare_web_scaffold(args.output, args._compiler)
        web_runtime = {p.relative_to(args._web_scaffold).as_posix(): benchmark_snapshot.file_hash(p)
                       for p in sorted(args._web_scaffold.rglob("*")) if p.is_file()}
    harness_service = Services.create(args.output / "harness-home")
    try:
        content = harness_service.load_harness().content
        disabled_tools = {"view_image", "review_playtest"}
        for role in content["roles"].values():
            role["tools"] = [tool for tool in role["tools"] if tool not in disabled_tools]
        args._harness = HarnessSnapshot.create("default", content)
        save(args.output / "harness.json", args._harness.to_dict())
        content = args._harness.content
        guide = (Path(__file__).parent / "engines" / "guides" / "dsl-ts.md").read_text(encoding="utf-8")
        content["guides"]["dsl/2d"] = content["guides"]["dsl/3d"] = guide
        role = content["roles"]["dsl_engineer"]
        role["prompt"] = re.sub(r"\.rj(?![a-zA-Z0-9_]|\.[a-zA-Z0-9_])", ".rj.ts", role["prompt"])
        args._harness_ts = HarnessSnapshot.create("default", content)
        save(args.output / "harness-ts.json", args._harness_ts.to_dict())
    finally:
        await asyncio.to_thread(harness_service.preview.close)
    runner = args.output / "runner"
    runner.mkdir()
    shutil.copyfile(__file__, runner / "dsl_benchmark.py")
    shutil.copyfile(Path(__file__).parents[1] / "scripts" / "benchmark_dsl.py", runner / "benchmark_dsl.py")
    report = dict(schema_version=3, suite=args.suite, mode=args.mode, model=(config or {}).get("model"),
                  **benchmark_snapshot.provenance(args.output),
                  started_at=datetime.now(timezone.utc).isoformat(),
                  runner_sha=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  cases=selected, suite_sha=hashlib.sha256(json.dumps(selected, sort_keys=True).encode()).hexdigest(),
                  conditions=dict(repeat=args.repeat, max_steps=args.max_steps, quality=args.quality, creation_stage="prototype",
                                  knowledge_enabled=False, game_wiki_enabled=False, game_wiki_revision=None,
                                  max_requests=args.max_requests, max_run_tokens=args.max_run_tokens,
                                  max_output_tokens=args.max_output_tokens, timeout=args.timeout, execution_mode="expert",
                                  web_scaffold_sha256=web_runtime, arms=args.arms, reasoning_effort=args.reasoning_effort, proxy_environment=False,
                                  retry_transient=getattr(args, "retry_transient", False),
                                  compare_repair_tools=getattr(args, "compare_repair_tools", False),
                                  baseline_agent_settings=dict(getattr(args, "baseline_agent_settings", None) or {}),
                                  agent_settings_comparison=dict(getattr(args, "compare_agent_settings", None) or {}),
                                  disabled_tools=sorted(disabled_tools), success_metric="independent browser pass after static check",
                                  currency=args.currency, price_source=args.price_source,
                                  prices=dict(input=args.input_price, cached_input=args.cached_input_price, output=args.output_price)),
                  compiler_sha=hashlib.sha256(frozen_compiler.read_bytes()).hexdigest(), harness_sha=args._harness.sha256,
                  records=[])
    if args.mode == "self-check":
        root = args.output / "control" / "game"
        shutil.copytree(args._web_scaffold, root)
        (root / "src/main.js").write_text(reference_web(selected[0], speed=0), encoding="utf-8")
        control = await evaluate(browser, root, args.output / "control" / "oracle", selected[0])
        report["negative_control"] = control
        active = [row for row in control["scenarios"] if "-timeout-" not in row["name"]]
        inconclusive = [row for row in active if not any(not check["passed"] for check in row["checks"])]
        if not control["evaluated"] or not active or inconclusive:
            detail = "; ".join(f"{row['name']}: {row['errors'] or 'no failing assertion'}" for row in inconclusive)
            raise ValueError(f"Independent oracle failed its negative control: {detail or 'no active scenario'}")
    for repeat in range(args.repeat):
        for index, case in enumerate(selected):
            order = (repeat + index) % len(args.arms)
            arms = args.arms[order:] + args.arms[:order]
            for arm in arms:
                folder = args.output / f"{repeat}-{case['id']}-{arm}"
                folder.mkdir()
                print(f"Starting {repeat + 1}/{args.repeat} {case['id']} {arm}", flush=True)
                if args.mode == "live":
                    row = await run_case(case, arm, folder, browser, config, args)
                else:
                    root = folder / "game"
                    root.mkdir()
                    syntax = arm.removesuffix(CANDIDATE_SUFFIX)
                    row = dict(case=case["id"], arm=arm)
                    if syntax in {"dsl", "ts"}:
                        engine = DslEngine({})
                        engine.compiler_cmd = lambda: args._compiler
                        source_file = root / ("main.rj.ts" if syntax == "ts" else "main.rj")
                        if "repair" in case:
                            source_file.write_bytes(repair_source(case).encode("utf-8"))
                            row["seed_check"] = await verify_repair_seed(case, engine, root)
                        source_file.write_bytes((reference_ts(case) if syntax == "ts" else reference_dsl(case)).encode("utf-8"))
                        result = await engine.run(root)
                        if not result.ok:
                            raise RuntimeError(result.log)
                        entry = "export/web/index.html"
                    else:
                        shutil.copytree(args._web_scaffold, root, dirs_exist_ok=True)
                        (root / "src/main.js").write_text(reference_web(case), encoding="utf-8")
                        entry = "index.html"
                    after = await evaluate(browser, root, folder / "oracle", case, entry)
                    row.update(after=after, success=after["passed"])
                report["records"].append(dict(row, repeat=repeat))
                report["comparison"] = comparison(report["records"], len(selected) * args.repeat, args.arms) if args.mode == "live" else None
                save(args.output / "report.json", report)
                (args.output / "report.md").write_text(markdown(report), encoding="utf-8")
                print(f"Finished {case['id']} {arm}: success={row['success']}", flush=True)
                if args.mode == "self-check" and not row["success"]:
                    return 1
    if args.mode == "live" and not report["comparison"]["paired_complete"]:
        return 1
    return 0
