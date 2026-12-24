"""Choose a next check for the native Web maker. Only the delivery gate can pass a game."""
import asyncio

from ..acceptance import contract_hash
from ..game_production import gameplay_frames
from ..history import evidence_revision
from ..playtest_evidence import engine_status, playtest_status, verified_attempts
from ..visual import active_visual_issues
from . import play_budget, requirement_rules, rule_evidence
from .agent_delivery import device_evidence
from .free_delivery import _routes, smoke


def _unplayed_iteration(agent, revision):
    """An existing game's old playtests cannot cover a new implementation."""
    ctx = agent.ctx
    state = ctx.state
    base = state.get("maker_base_version")
    plays = state.get("playtests", {})
    if (state.get("agent_game_gate") or (state.get("maker_plan") or {}).get("scope") != "iteration"
            or not agent._scope.scoped_maker or not state.get("file_changes") or not isinstance(base, str)
            or state.get("project_baselines") or ctx.check_baselines or agent.execution.get("candidate_revision")
            or not isinstance(plays, dict) or any(
                not isinstance(p, dict) or not p.get("revision") or p["revision"] == revision for p in plays.values())):
        return False
    try:
        initial = evidence_revision(ctx.services.storage.history.get(ctx.project_id, base))
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False
    return bool(initial and initial != revision)


def first_play_focus(agent):
    """Allow one check-focused request after a verification read, never on the initial handoff."""
    state, ctx = agent.execution, agent.ctx
    diagnostics = agent.result.diagnostics
    plan = diagnostics.get("verification_next") or {}
    step = state.get("step")
    phases = diagnostics.get("budget_phases") or []
    previous = diagnostics.get("first_play_focus")
    policy = ctx.state.get("game_production") or {}
    if (ctx.budget_phase != "verify" or state.get("budget_phase") != "verify" or type(step) is not int
            or plan.get("step") != step or plan.get("action") not in {"play_game", "engine_validate", "engine_run"}
            or not phases or phases[-1].get("phase") != "verify" or phases[-1].get("step", step) >= step
            or policy.get("choice_routes")
            or state.get("mind_drafting") or state.get("mind_draft_done") or state.get("verification_finish")
            or state.get("steering_seen") or state.get("failures")
            or state.get("length_retry") or state.get("candidate_recheck") or state.get("starter_walk")
            or previous and previous.get("step") != step
            or agent._has_steering(interrupt_only=False)
            or plan.get("contract") != contract_hash(ctx.state.get("acceptance") or {})
            or plan.get("revision") != ctx.services.storage.game_revision(ctx.project_id)):
        return None
    if plan.get("iteration"):
        if not _unplayed_iteration(agent, plan["revision"]):
            return None
    elif not policy.get("free_creation") or ctx.state.get("playtests"):
        return None
    # An unverified engine result (timeout, missing browser, etc.) can still need investigation.
    if any(c.get("revision") == plan["revision"] and c.get("ok") is not True
           for c in ctx.state.get("engine_checks", {}).values()):
        return None
    return plan["action"]


def _engine_check(checks, revision, shown):
    for action in ("validate", "run"):
        row = checks.get(action, {})
        status = engine_status(action, row) if row.get("revision") == revision else "unverified"
        if status == "failed":
            return "failed", [], f"engine_{action} 实测未通过，先报告失败，保留修复额度。"
        if status != "passed":
            tool = "engine_" + action
            if tool in shown:
                return tool, [], f"先用 {tool} 补齐当前版本的工程检查。"
            return "unavailable", [], "当前缺少可用的工程检查，保留未验证状态。"


def _next(evidence, devices, shown, policy, attempted, *, rules=()):
    rows, reports, invalid = evidence
    if any(playtest_status(row) == "failed" or any(
            issue.get("severity") in {"major", "blocker"} for issue in active_visual_issues(row.get("visual_review")))
            for row in reports):
        return "failed", [], "当前版本有实测问题，保留失败证据，报告可复现的操作。"
    if invalid:
        return "invalid", [], "归档报告或截图已失效，需重新取得对应证据。"
    pending = [row for row in rules if row["status"] != "passed"]
    if pending:
        action = "play_game" if "play_game" in shown else "unavailable"
        return action, list(dict.fromkeys(row["device"] for row in pending)), "；".join(row["detail"] for row in pending)
    missing = [device for device in devices if device_evidence(device, rows)]
    if missing:
        label = "、".join(missing)
        if "play_game" not in shown:
            return "unavailable", missing, f"{label} 玩法证据不足，当前无法补测。"
        retry = any(playtest_status(row) == "unverified" and row["device"] in missing for row in reports)
        detail = ("按原路线复测采集失败的步骤。" if retry else
                  "用真实输入与断言覆盖开局、操作、进展、结局和重开。仅在缺少操作信息时定点读取。")
        return "play_game", missing, f"优先用 play_game 补测 {label}。{detail}"

    if policy.get("autonomous"):
        return "submit", [], "已有所需设备的玩法记录，请用文字交稿，由系统核对最终证据。"
    if "visual" in policy.get("gates", ()) and not policy.get("auto_visual_review") and "review_playtest" in shown:
        for device in devices:
            options = [row for row in reports if row["device"] == device and row.get("ok") and any(gameplay_frames(row))]
            if any(row.get("visual_review") for row in options):
                continue
            if eligible := next((row for row in reversed(options) if row["id"] not in attempted), None):
                return "review_playtest", [device], (
                    f"用 review_playtest 复核 {device} 已归档的局内画面，evidence_id={eligible['id']}。")
    return None


async def plan_verification(agent, tools):
    """Refresh from the current files and actual tool scope before each verification request."""
    ctx, state = agent.ctx, agent.execution
    diagnostics = agent.result.diagnostics
    previous = diagnostics.pop("verification_next", {})
    policy = ctx.state.get("game_production") or {}
    contract = ctx.state.get("acceptance") or {}
    devices = (contract.get("web_coverage") or {}).get("devices")
    if (ctx.budget_phase != "verify" or not ctx.run_id or ctx.subagent_id or ctx.verification_revision
            or not ctx.token_budget or not ctx.token_budget.data["limit"]
            or ctx.token_budget.data["version"] != 2 or ctx.budget_stage_id is not None
            or not ctx.state.get("single_agent")
            or not devices or policy.get("choice_routes") or ctx.project["engine"] != "web"
            or state.get("steering_seen") or state.get("starter_walk") or state.get("candidate_recheck")
            or state.get("mind_drafting") or agent._has_steering(interrupt_only=False)):
        return None
    shown = {tool["function"]["name"] for tool in tools or ()}
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid)
    iteration = not ctx.state.get("agent_game_gate")
    if iteration and not _unplayed_iteration(agent, revision):
        return None
    checksum = contract_hash(contract)
    scaffold = revision == ctx.project.get("initial_scaffold_revision")
    # Free creation already runs these checks on submission. In the read-only
    # phase they can run before the next inference with the same permission,
    # revision, and once-per-revision guards. Never auto-submit or buy a review.
    if (not iteration and not scaffold and policy.get("autonomous") and ctx.state.get("file_changes")
            and {"engine_validate", "engine_run"} <= shown):
        await smoke(agent, revision)
    pages = {}
    if scaffold:
        plan = "scaffold", [], "当前仍是初始工程，请说明尚未实现的内容，不能把示例交互当作交付证据。"
    else:
        plan = _engine_check(ctx.state.get("engine_checks", {}), revision, shown)
        if not plan and iteration:
            if "play_game" not in shown:
                return None
            plan = ("play_game", devices, f"优先用 play_game 实测改版后的{'、'.join(devices)}。"
                    "针对本次改动做输入和状态断言，核对原有功能。改版前的试玩无法证明新版通过。")
        elif not plan:
            candidates = list(_routes(ctx, revision))
            evidence = await asyncio.to_thread(verified_attempts, store, pid, candidates)
            rules = rule_evidence.results(dict(ctx.state, id=ctx.run_id), evidence[1], revision)
            plan = _next(evidence, devices, shown, policy, state.get("delivery_visual_attempts", ()), rules=rules)
            if rules and plan and plan[0] in {"play_game", "unavailable"} and play_budget.enabled(ctx):
                from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages
                coverage = play_budget.Coverage.for_rule(requirement_rules.active(ctx.state), devices, policy)
                missing = coverage.missing(evidence[1])
                left = max(0, PLAYTEST_PAGE_LIMIT - used_playtest_pages(ctx.state))
                if missing:
                    pages = dict(pages_left=left, pages_needed=sum(missing.values()))
                    if left < min(missing.values()):
                        names = "、".join(coverage.routes[k].name for k in missing)
                        plan = ("unavailable", plan[1], f"尚余 {left} 页，无法执行剩余必测路线。"
                                f"{names} 仍未验证，请如实报告。")
                    else:
                        plan = (*plan[:2], f"尚余 {left} 页，本版必测还需 {sum(missing.values())} 页。{plan[2]}")
    if (not plan or agent._has_steering(interrupt_only=False) or store.game_revision(pid) != revision
            or contract_hash(ctx.state.get("acceptance")) != checksum):
        return None
    action, pending, detail = plan
    info = dict(revision=revision, contract=checksum, action=action, devices=pending,
                step=state["step"], detail=detail, **pages, **ctx.token_budget.verification_balance())
    if iteration:
        info["iteration"] = True
    diagnostics["verification_next"] = info
    if any(previous.get(k) != info[k] for k in ("revision", "contract", "action", "devices", "detail")):
        unit = "加权 Token" if info["weighted"] else "Token"
        raw = f"，原始 Token 还可用 {info['raw_available']:,}" if info["weighted"] else ""
        ctx.emit("agent.budget", dict(kind="verification_next", phase="verify",
                 message=f"{detail} 常规验证可用 {info['available']:,} {unit}{raw}。"))
    return detail
