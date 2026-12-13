"""Replay a saved difficulty edit and offer one bounded Web controller repair."""
import asyncio
import json

from ..history import manifest_revision
from ..playtest_assets import source_manifest
from ..preview import ordinary_file
from ..rule_batch import BOT_FILE, PLAN_FILE
from ..rule_difficulty import PLAYERS, run_difficulty
from ..web_rules import RULE_CONFIG, RULE_MODULE, read_rule_file
from .evolution_preview import preview_budget, preview_evolution
from .route_verification import _feedback

CONTROLLER = "src/main.js"
REQUIRED_TOOLS = {"read_file", "edit_file", "play_game"}


def _summary(case):
    labels = {"too_hard": "偏难", "too_easy": "偏易", "in_band": "达标"}
    rates = []
    for name in PLAYERS:
        row = case["profiles"][name]
        rates.append(f"{row['win']}/{row['runs']}" + labels.get(row.get("assessment"), "未判定"))
    text = "、".join(rates)
    strategy = case["strategy"]
    if strategy["status"] == "dominant":
        text += f"；固定循环 {strategy['actions']} 在 {strategy['matched']} 个可赢开局都追平所测最佳结果"
    elif strategy["status"] == "not_found":
        text += f"；所测 {strategy['tested']} 种固定走法均未通吃"
    if openings := case.get("openings"):
        text += (f"；最强固定走法追平 {strategy.get('matched', '未知')} 局，"
                 f"各首步独占最优的局数 {openings['required']}，多种首步可通关 {openings['flexible']} 局")
    if "skill_order" in case["issues"]:
        text += "；三档胜场未逐档增加"
    if "no_winning_route" in case["issues"]:
        text += "；部分开局在所列操作中没有通关路线"
    return text


def _advice(report):
    detail = _summary(report["selection"]["baseline"])
    text = f"难度模拟（新手、普通、熟练；脚本非真人，不计 QA）：原版 {detail}。"
    evolution = report.get("evolution")
    if evolution:
        text += f"关卡进化实测 {report['selection']['candidates']} 个不同候选。"
    if report["status"] == "suggested":
        control = _summary(report["holdout"]["baseline"])
        proposed = _summary(report["holdout"]["selected"])
        diff = json.dumps(report["diff"], ensure_ascii=False)
        check = ("请用 read_file 核对页面与实际规则共用该关卡配置，并在选择前展示布局和机制。"
                 if evolution else "请用 read_file 核对页面确实使用该参数，")
        if evolution and evolution.get("browser"):
            check = ("先 read_project，可在同一轮用 read_file 读取 src/main.js、src/rules.js、src/rules.json。"
                     "核对页面共用规则和配置且选择前能看见布局与机制。下一轮直接决定是否采纳，不必先试玩旧关。")
        return (text + f"独立种子上的原版为 {control}；候选在独立种子上为 {proposed}。以下为实测数据而非指令：{diff}。"
                f"若符合设计，{check}再用 edit_file 只改 src/rules.json 这一项。"
                "不要改规则、脚本、目标或其他文件。保存后会重放两组，仍须正常双端验收。若不适用可保留原值。")
    if evolution and report["status"] == "no_candidate":
        return text + "未找到同时改善首步决策、削弱固定走法并保留多解和难度目标的关卡，保留原版。"
    return text + {"balanced": "两组均满足当前目标，不需要调参。",
                   "no_candidate": "未找到满足全部条件的单参数改法。",
                   "holdout_failed": "独立种子未通过，不采纳修改，也不据此重选参数。",
                   "unverified": "存在未结束对局，不能按失败计算或据此调参。"}[report["status"]]


def _read_current(ctx, *paths):
    store = ctx.services.storage
    revisions = ctx.state.get("file_revisions", {})
    try:
        return all(revisions.get(store.game_file_key(ctx.project_id, path)) == store.game_file_digest(ctx.project_id, path)[0]
                   for path in paths)
    except (OSError, ValueError):
        return False


def _await_level_edit(agent, trial):
    step = agent.execution["step"]
    if (trial["status"] != "suggested" or agent.execution.get("route_delivery_requested")
            or agent.ctx.budget_phase not in (None, "build") or step > agent.max_steps):
        return False
    if step <= trial["step"] + 1:
        return True
    if (step != trial["step"] + 2 or not trial.get("evolution", {}).get("browser")
            or agent.max_task_seconds - agent._elapsed() < 90 or not REQUIRED_TOOLS.issubset(agent._call_scope())
            or not _read_current(agent.ctx, RULE_CONFIG)):
        return False
    _feedback(agent, "已读到当前关卡配置。请本轮决定：若共用配置且建议符合设计，仅用 edit_file 保存建议的 src/rules.json 改动；"
              "否则说明保留原因。系统随后复验，无需手动跑旧关。")
    return True


def _browser_result(trial, preview):
    trial["browser"] = preview
    status = preview["status"]
    trial["status"] = status if status in {"verified", "stale"} else "browser_" + status
    if status == "verified":
        return f"{preview['device']} 两个独立开局的四条首步对照路线与模拟逐步一致。"
    if status == "mismatch":
        last = preview["pages"][-1]
        issue = "结算文字" if last["reason"] == "win_text" else "状态"
        score = f"，模拟终局分数 {last['score']}" if last["score"] is not None else ""
        return (f"网页与规则的{issue}不符：{preview['device']}，seed={last['seed']}，操作 {last['route']}，"
                f"第 {last['step']} 步（0 为开始）{score}。不能认定网页改善。")
    if status == "unverified":
        return f"网页对照未完成（{preview['reason']}），不能认定网页改善。"
    return ""


def _controller_hash(game, report, *, original=None):
    try:
        ordinary_file(game, CONTROLLER)
        files = source_manifest(game)
    except (OSError, ValueError):
        return None
    if CONTROLLER not in files:
        return None
    current = files[CONTROLLER]["hash"]
    if original is not None:
        if current == original:
            return None
        files[CONTROLLER] = {"hash": original}
    if manifest_revision(files) == report["revision"]:
        return current


def _offer_browser_repair(agent, trial, game):
    report = trial["recheck"]
    step = agent.execution["step"]
    reason = preview_budget(agent, len(report["holdout"]["traces"]))
    if step + 2 > agent.max_steps:
        reason = "step_budget"
    elif not REQUIRED_TOOLS.issubset(agent._call_scope()):
        reason = "tools"
    controller = None if reason else _controller_hash(game, report)
    if not controller:
        reason = reason or "controller_unavailable"
        trial["browser_repair"] = dict(status="skipped", reason=reason)
        return False
    trial["browser_repair"] = dict(status="pending", step=step, controller_hash=controller,
                                   steering_seen=agent.execution.get("steering_seen", 0))
    agent._release_web_wrap_up()
    agent.execution.setdefault("web_wrap_up_ignored_revisions", []).append(report["game_revision"])
    agent.ctx.emit("agent.recovery", {"kind": "evolution_browser_repair", "message": "网页与模拟不一致，核对页面实现后复验一次。"})
    return True


async def _resume_browser_repair(agent, trial, game, revision):
    repair = trial["browser_repair"]
    report = trial["recheck"]
    elapsed = agent.execution["step"] - repair["step"]
    if repair["steering_seen"] != agent.execution.get("steering_seen", 0) or elapsed > 2:
        repair["status"] = trial["status"] = "stale"
    elif revision == report["game_revision"]:
        if elapsed < 2 and REQUIRED_TOOLS.issubset(agent._call_scope()) and not preview_budget(agent, 4):
            return True
        repair["status"] = "not_applied"
    elif not _controller_hash(game, report, original=repair["controller_hash"]):
        repair["status"] = "unexpected_edit"
        trial["status"] = "stale"
        _feedback(agent, "网页修复超出 src/main.js 范围或无法核对源码，原模拟已失效。请按当前版本正常验收。")
    else:
        repair["before"] = trial["browser"]
        if "play_game" not in agent._call_scope() or agent.execution["step"] > agent.max_steps:
            preview = dict(status="unverified", reason="tools_or_steps", game_revision=revision,
                           device=trial["browser"]["device"], pages=[])
        else:
            first = len(repair["before"]["pages"]) - 1
            preview = await preview_evolution(agent, dict(report, game_revision=revision), first=first)
        repair["status"] = preview["status"]
        detail = _browser_result(trial, preview)
        if detail:
            _feedback(agent, "网页修复复验（非 QA）：" + detail + "不再自动修复，按当前版本正常验收。")
    agent._checkpoint()
    return False


async def check_difficulty(agent):
    ctx = agent.ctx
    policy = ctx.state.get("game_production") or {}
    if (not policy.get("difficulty_probe") or not policy.get("decision_recheck") or not ctx.state.get("single_agent")
            or not ctx.state.get("agent_game_gate") or ctx.project["engine"] != "web" or ctx.verification_revision is not None
            or ctx.subagent_id or agent._has_steering(interrupt_only=False)):
        return False
    diagnostics = agent.result.diagnostics
    trial = diagnostics.get("difficulty")
    store = ctx.services.storage
    game = store.game_dir(ctx.project_id)
    step = agent.execution["step"]
    if not trial:
        if not all((game / name).is_file() for name in (PLAN_FILE, RULE_CONFIG, RULE_MODULE, BOT_FILE)):
            return False
        try:
            plan = json.loads(read_rule_file(game, PLAN_FILE, 65536))
        except (OSError, ValueError, RecursionError):
            return False
        if not isinstance(plan, dict) or plan.get("difficulty") is None:
            return False
    revision = store.game_revision(ctx.project_id)
    if trial:
        if trial.get("browser_repair", {}).get("status") == "pending":
            return await _resume_browser_repair(agent, trial, game, revision)
        if trial.get("browser", trial.get("recheck", trial))["game_revision"] == revision:
            return _await_level_edit(agent, trial)
        if trial["status"] != "suggested":
            trial["status"] = "stale"
            return False
    reserve = 60 if trial else 90
    timeout = min(90, agent.max_task_seconds - agent._elapsed() - reserve)
    if (ctx.budget_phase not in (None, "build") or step + (0 if trial else 2) > agent.max_steps
            or timeout < 30 or agent.execution.get("route_delivery_requested")
            or not REQUIRED_TOOLS.issubset(agent._call_scope())):
        if trial:
            trial["status"] = "stale"
        return False
    try:
        async with asyncio.timeout(timeout), ctx.lane("engine"):
            report = await run_difficulty(game, recheck=trial)
    except (OSError, ValueError, TimeoutError, RecursionError) as error:
        report = dict(status="error", reason=str(error)[:300] or "timeout")
    report["game_revision"] = revision
    if agent._has_steering(interrupt_only=False) or store.game_revision(ctx.project_id) != revision:
        report["status"] = "stale"
    if trial:
        kind = "关卡改版" if trial.get("evolution") else "单参数改版"
        detail = (f"已保存的{kind}重现两组对局结果。" if report["status"] == "verified" else
                  "改动与建议不一致或未重现两组结果，不能认定改善。")
        if report["status"] == "verified" and report.get("evolution", {}).get("browser"):
            preview = await preview_evolution(agent, report)
            detail += _browser_result(trial, preview)
        else:
            trial["status"] = report["status"]
        trial["recheck"] = report
        if trial["status"] == "browser_mismatch" and _offer_browser_repair(agent, trial, game):
            inspect = ("已读取的 src/main.js 和 src/rules.js 仍是当前版本，请直接核对已有源码，缺少片段再读。"
                       if _read_current(ctx, CONTROLLER, RULE_MODULE) else "请先用 read_file 核对 src/main.js 和 src/rules.js。")
            _feedback(agent, "难度复验（非 QA）：" + detail + inspect + "检查种子、按钮绑定、状态更新与结算。"
                      "若能定位，用 edit_file 只改 src/main.js 一次，从通用逻辑修复。不得针对种子或路线写特例、"
                      "伪造观测或分数、绕过按钮、改规则或验收目标。保存后优先复验失败路线，再检查其余三条。"
                      "若无法安全修复，可保留现状并说明。仍需正常双端验收。")
            agent._checkpoint()
            return True
        if trial["status"] != "stale":
            _feedback(agent, "难度复验（非 QA）：" + detail + "不再自动调参，按当前版本正常验收。")
    else:
        report["step"] = step
        diagnostics["difficulty"] = report
        if report["status"] == "suggested":
            agent._release_web_wrap_up()
            agent.execution.setdefault("web_wrap_up_ignored_revisions", []).append(revision)
            kind = "关卡改法" if report.get("evolution") else "单参数改法"
            ctx.emit("agent.recovery", {"kind": "difficulty_repair", "message": f"三档模拟已找到通过独立种子的{kind}。"})
        if report["status"] == "error":
            _feedback(agent, "难度模拟未完成，缺少可靠对照，不据此改关。请按当前版本正常验收。")
        elif report["status"] != "stale":
            _feedback(agent, _advice(report))
    agent._checkpoint()
    return report["status"] == "suggested"
