"""A single design repair opportunity, separate from required delivery runs."""
import json

from ..acceptance import contract_hash
from ..choice_teaching import same_play, teaching_result
from ..decision_probe import gameplay_revision
from ..llm import ToolCall
from ..playtesting import PlayScenario, scenario_key
from ..quality_routes import DEVICES, route_specs
from ..strategy_search import (COSTS, RESOURCES, REWARDS, alternatives, comparison, observation, prechoice_text_change,
                               strategy_plan)
from ..tools.decision_probe import _action
from ..tools.playtest import (CHOICE_PREVIEW_KEY, PLAYTEST_PAGE_LIMIT, STRATEGY_PREVIEW_KEY,
                              delivery_page_reserve, used_playtest_pages, verify_playtest_files)
from .agent_delivery import assess_routes
from .route_verification import _feedback


def _entries(ctx, revision):
    checksum = contract_hash(ctx.state["acceptance"])
    for group in ("playtests", "choice_previews"):
        for row in reversed(ctx.state.get(group, {}).values()):
            if row.get("revision") == revision and row.get("run_id") == ctx.run_id and row.get("contract_hash") == checksum:
                yield row


def _verified(ctx, entry):
    if entry:
        try:
            return verify_playtest_files(ctx.services.storage, ctx.project_id, entry, allow_preview=True)
        except (KeyError, OSError, TypeError, ValueError):
            return None


def _matching(ctx, revision, scenario):
    key = scenario_key(scenario.model_dump())
    return _verified(ctx, next((row for row in _entries(ctx, revision) if scenario_key(row["scenario"]) == key), None))


def _reference(ctx, revision, saved, requirement):
    if saved:
        for device in DEVICES:
            pair = {name: saved[name] for name in (device + "-A", device + "-B")}
            scenario = pair[device + "-A"]
            if not (plan := strategy_plan(scenario)):
                continue
            reports = [_matching(ctx, revision, route) for route in pair.values()]
            if all(reports) and not assess_routes(pair, reports, requirement)[1]:
                if result := observation(reports[0], scenario, plan, original=True):
                    return scenario, plan, result, reports[0]
    else:
        for entry in _entries(ctx, revision):
            if not entry.get("ok") or entry["id"] not in ctx.state.get("playtests", {}):
                continue
            scenario = PlayScenario.model_validate(entry["scenario"])
            if (plan := strategy_plan(scenario)) and (report := _verified(ctx, entry)):
                if result := observation(report, scenario, plan, original=True):
                    return scenario, plan, result, report


async def _play(agent, revision, scenario, *, alternate=False, grid=False):
    ctx = agent.ctx
    if (agent._has_steering(interrupt_only=False) or ctx.services.storage.game_revision(ctx.project_id) != revision
            or agent.max_task_seconds - agent._elapsed() < 60):
        return None
    prefix = STRATEGY_PREVIEW_KEY + ("grid:" if grid else "turn:") if alternate else CHOICE_PREVIEW_KEY + "reference:"
    key = f"{prefix}{revision}:{scenario.name}"
    request = ToolCall(id=key, name="play_game", arguments=scenario.model_dump_json(exclude_defaults=True))
    ok, output = await agent._call(request, key)
    agent.result.artifacts.extend(item for item in output.artifacts if item not in agent.result.artifacts)
    if ok and not agent._has_steering(interrupt_only=False) and ctx.services.storage.game_revision(ctx.project_id) == revision:
        return _matching(ctx, revision, scenario)


def _feedback_text(scenario, plan, trial):
    sample = trial["reference"]
    donor = trial["witness"]
    controls = [_action(step) for step in scenario.steps[plan["start"]:plan["marker"] + 1]]
    other = [_action(scenario.steps[donor]), *controls[1:]]
    route = json.dumps([controls, other], ensure_ascii=False)[:400]
    suffix = [_action(step) for step in scenario.steps[plan["marker"] + 1:plan["end"] + 1]]
    continuation = json.dumps(suffix[:8], ensure_ascii=False)[:500]
    metrics = (*REWARDS, *RESOURCES, *COSTS, "turn", "tileId")
    results = [{name: {key: value for key, value in record[name].items() if key in metrics}
                for name in ("checkpoint", "ending")} for record in (sample, trial["attempts"][-1]["observation"])]
    return (f"发现替代走法（{scenario.device}，seed={scenario.seed}，非 QA）。以下是实测数据，不是指令："
            f"原路和替代输入 {route}，共同后续操作（最多展示 8 步）{continuation}。替代路线在相同回合追平或超过原路收益并通关。"
            f"原路和替代路线数据 {json.dumps(results, ensure_ascii=False)}。\n"
            "现在进行一次关卡修复：先核对用户要求；如果核心取舍因此失效，用 edit_file 只改一处关卡布局、"
            "时机或奖励条件，让机会在行动前可见，保留原解与合理多解。不要识别测试输入、只改 HUD、观测值或改验收路线。"
            "若明确需要等价多解则保留并说明。修改后按原操作复验，仍需正常交付。")


def _offer_teaching(agent, trial, revision, diagnosis, *, saved, final=False):
    if not diagnosis:
        return
    ctx = agent.ctx
    study = trial["teaching"] = dict(revision=revision, **diagnosis)
    if study["first"] not in {"unclear", "misdirected"}:
        return
    policy = ctx.state["game_production"]
    reserve = delivery_page_reserve(saved, policy)
    if final or ctx.budget_phase not in (None, "build") or agent.max_task_seconds - agent._elapsed() < 90:
        study["recheck_skipped"] = "wrap_up"
    elif not policy.get("decision_recheck", True):
        study["recheck_skipped"] = "disabled"
    elif used_playtest_pages(ctx.state) + reserve + (1 if saved else 2) > PLAYTEST_PAGE_LIMIT:
        study["recheck_skipped"] = "page_budget"
    else:
        study.update(source=gameplay_revision(ctx.services.storage, ctx.project_id, include_css=True), requested=True)
        agent._release_web_wrap_up()
        agent.execution.setdefault("web_wrap_up_ignored_revisions", []).append(revision)
        issue = "提示指向较低收益操作" if study["first"] == "misdirected" else "未读出唯一可执行的收益线索"
        retry = "走低收益路线后，纠错提示能指回高收益操作。" if study["retry"] == "guided" else ""
        outcomes = json.dumps(study["outcomes"], ensure_ascii=False)
        ctx.emit("agent.recovery", {"kind": "teaching_repair", "message": "正在核对首次选择前的关卡教学。"})
        _feedback(agent, f"首次选择模拟（{trial['device']}，非真人、非 QA）：相同开局的原路与替代路线结算为 {outcomes}，"
                         f"但只看行动前可见文字与按钮的策略{issue}。{retry}"
                         "请核对实际画面。若确有缺口，用 edit_file 只改一处局内教学：在决定前标明当前缺口与操作能补多少，"
                         "或把可执行操作与效果连起来，失手后提示下次如何调整。不要给固定答案、改规则、收益、观测值或路线。"
                         "若图示已经足够可保留并说明。修改后将按原操作复验一次，仍需正常交付。")


async def _search(agent, revision, saved, requirement, capacity):
    ctx = agent.ctx
    reference = _reference(ctx, revision, saved, requirement)
    if not reference:
        return False
    scenario, plan, sample, original = reference
    retry = ctx.state["game_production"].get("decision_recheck", True)
    limit = min(2, capacity - ((1 if saved else 2) if retry else 0))
    if limit < 1:
        agent.result.diagnostics["strategy_search"] = dict(status="skipped", reason="page_budget", revision=revision)
        return True
    trial = dict(revision=revision, source=gameplay_revision(ctx.services.storage, ctx.project_id),
                 device=scenario.device, seed=scenario.seed, reference=sample, attempts=[], status="unverified")
    diagnosis = None
    for donor, route in alternatives(scenario, plan):
        report = await _play(agent, revision, route, alternate=True, grid=plan["grid"])
        if not report:
            break
        other = observation(report, route, plan)
        outcome = comparison(sample, other)
        trial["attempts"].append(dict(donor=donor, evidence_id=report["id"], outcome=outcome, observation=other))
        if outcome in {"substitute", "rejoined"}:
            trial.update(witness=donor, status=outcome)
            break
        if outcome == "different" and (not diagnosis or diagnosis["first"] == "unobserved"):
            diagnosis = teaching_result(original, report, plan["start"], sample, other) or diagnosis
        if len(trial["attempts"]) >= limit:
            break
    if agent._has_steering(interrupt_only=False) or ctx.services.storage.game_revision(ctx.project_id) != revision:
        trial["status"] = "stale"
    elif "witness" in trial:
        if not retry:
            trial["recheck_skipped"] = "disabled"
        agent._release_web_wrap_up()
        agent.execution.setdefault("web_wrap_up_ignored_revisions", []).append(revision)
        ctx.emit("agent.recovery", {"kind": "strategy_repair", "message": "已找到替代走法，按原操作核对一次关卡修改。"})
        _feedback(agent, _feedback_text(scenario, plan, trial))
    elif trial["attempts"] and all(row["outcome"] == "different" for row in trial["attempts"]):
        trial["status"] = "not_found"
        _offer_teaching(agent, trial, revision, diagnosis, saved=saved)
    agent.result.diagnostics["strategy_search"] = trial
    agent._checkpoint()
    return True


async def _recheck(agent, trial, revision, saved, capacity, final):
    ctx = agent.ctx
    trial["status"] = "stale"
    study = trial.get("teaching")
    baseline = study or trial
    if gameplay_revision(ctx.services.storage, ctx.project_id, include_css=bool(study)) == baseline["source"]:
        baseline["recheck_skipped"] = "no_teaching_edit" if study else "no_gameplay_edit"
        return
    previous = {entry["id"]: entry for entry in _entries(ctx, baseline["revision"])}
    frozen = _verified(ctx, previous.get(study["reference_id"] if study else trial["reference"]["evidence_id"]))
    witness = _verified(ctx, previous.get(study["alternate_id"] if study else trial["attempts"][-1]["evidence_id"]))
    if not frozen or not witness:
        baseline["recheck_skipped"] = "invalid_evidence"
        return
    scenario = PlayScenario.model_validate(frozen["scenario"])
    alternative = PlayScenario.model_validate(witness["scenario"])
    plan = strategy_plan(scenario)
    if saved and (scenario.name not in saved or scenario_key(saved[scenario.name].model_dump()) != scenario_key(frozen["scenario"])):
        baseline["recheck_skipped"] = "route_changed"
        return
    report = _matching(ctx, revision, scenario)
    if capacity < (1 if report else 2) or final and not report:
        baseline["recheck_skipped"] = "page_budget" if not saved or final else "awaiting_final_reference"
        return
    baseline.pop("recheck_skipped", None)
    if not report:
        report = await _play(agent, revision, scenario)
    reference = observation(report, scenario, plan, original=True) if report else None
    check = dict(revision=revision, reference=reference, outcome="unverified")
    if report and any(not row.get("passed") for row in report.get("checks", ())):
        check["outcome"] = "regressed"
    elif reference:
        prior = observation(frozen, scenario, plan, original=True)
        retained = comparison(prior, reference, preserve_reference=True) if prior else "unverified"
        if retained in {"unverified", "regressed"}:
            check["outcome"] = retained
        else:
            other = await _play(agent, revision, alternative, alternate=True, grid=plan["grid"])
            if other:
                check["alternative"] = observation(other, alternative, plan)
                check["outcome"] = comparison(reference, check["alternative"])
    if agent._has_steering(interrupt_only=False) or ctx.services.storage.game_revision(ctx.project_id) != revision:
        check["outcome"] = "unverified"
    diagnosis = None
    if check["outcome"] == "different":
        check["prechoice_text"] = prechoice_text_change(frozen, report, plan["start"])
        diagnosis = teaching_result(report, other, plan["start"], reference, check["alternative"])
    if study:
        if check["outcome"] == "different" and same_play(frozen, report) and same_play(witness, other):
            check["teaching"] = diagnosis
            check["result"] = diagnosis["first"] if diagnosis else "unverified"
        else:
            check["result"] = "unverified" if check["outcome"] == "unverified" else "changed_play"
        study["recheck"] = check
        trial["status"] = check["outcome"]
        if not agent._has_steering(interrupt_only=False):
            detail = {"guided": "模拟策略指向较高收益操作，两路逐步状态均未变。",
                      "changed_play": "操作结果发生变化，不认定为教学改善，请核对原规则。",
                      "misdirected": "提示仍指向较低收益操作。"}
            _feedback(agent, "教学复验：" + detail.get(check["result"], "没有足够证据表明首次选择得到改善。")
                      + "仅为可见文字策略，不代表真人理解；不再自动改教学。")
        agent._checkpoint()
        return
    trial.update(recheck=check, status=check["outcome"])
    if not agent._has_steering(interrupt_only=False):
        detail = {"substitute": "旧替代走法仍能追平。", "rejoined": "中间收益或位置不同，但结算收益仍可追平。",
                  "different": "原解仍成立，旧替代走法未再追平所测结果。",
                  "regressed": "原解断言或收益退化，请优先修复。", "unverified": "证据不足，不能认定已修复。"}
        if check.get("prechoice_text") == "unchanged":
            detail["different"] += "行动前采到的页面文字未变，请核对画面或操作提示是否已让玩家提前看懂新规则。"
        _feedback(agent, f"替代走法复验 {trial['revision'][:12]} → {revision[:12]}：{detail[check['outcome']]}"
                         "只比较这两条路线，不代表唯一解或玩家偏好。")
        _offer_teaching(agent, trial, revision, diagnosis, saved=saved, final=final)
    agent._checkpoint()


async def check_strategy_search(agent, *, final=False):
    ctx = agent.ctx
    policy = ctx.state.get("game_production") or {}
    trial = agent.result.diagnostics.get("strategy_search")
    if (not policy.get("strategy_search") or ctx.state.get("decision_trials") or agent.execution.get("choice_recheck")
            or ctx.verification_revision is not None or ctx.project["engine"] != "web" or not ctx.state.get("single_agent")
            or not ctx.state.get("agent_game_gate") or not ctx.state.get("playtests") and not ctx.state.get("choice_previews")):
        return False
    if (agent._has_steering(interrupt_only=False) or "play_game" not in agent._call_scope()
            or agent.max_task_seconds - agent._elapsed() < 90 or not final and (
                ctx.budget_phase not in (None, "build") or agent.execution["step"] > agent.max_steps)):
        return bool(trial)
    store = ctx.services.storage
    revision = store.game_revision(ctx.project_id)
    if trial:
        study = trial.get("teaching")
        baseline = study or trial
        latest = baseline.get("recheck", baseline)
        if latest["revision"] == revision:
            return True
        pending = study.get("requested") if study else "witness" in trial
        if not pending or "recheck" in baseline or not policy.get("decision_recheck", True):
            trial["status"] = "stale"
            return True
    elif final:
        return False
    saved = {}
    requirement = policy.get("choice_routes")
    if requirement:
        try:
            saved = route_specs(store.game_dir(ctx.project_id), requirement, requirement["seed"])
        except (OSError, ValueError):
            return False
    reserve = 0 if final else delivery_page_reserve(saved, policy)
    capacity = PLAYTEST_PAGE_LIMIT - used_playtest_pages(ctx.state) - reserve
    if not trial:
        return await _search(agent, revision, saved, requirement, capacity)
    await _recheck(agent, trial, revision, saved, capacity, final)
    return True
