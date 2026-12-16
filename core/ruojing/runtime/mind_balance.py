"""Optional strategy probes, charged to normal play_game previews."""
import asyncio
import hashlib
import json

from ..acceptance import contract_hash
from ..llm import ToolCall
from ..mind_balance import (alternate_ending, ending_observation, experiment, paired_ending, paired_result,
                            proposed_change, trial_key)
from ..playtesting import PlayScenario
from ..storage import content_revision
from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages, verify_playtest_files
from .mind_delivery import (_allowed, _call, _current as mind_current, _existing, _input, _paths,
                            _verified_report, reserve_shortfall)


def _current(agent, revision):
    ctx = agent.ctx
    policy = ctx.state["game_production"]
    if not policy.get("autonomous"):
        return mind_current(agent, revision)
    return bool(policy.get("free_decision") and not policy.get("choice_routes") and ctx.run_id
                and ctx.state.get("single_agent") and ctx.state.get("agent_game_gate")
                and not ctx.subagent_id and ctx.tool_ceiling is None and ctx.verification_revision is None
                and not agent.execution.get("steering_seen") and not agent._has_steering(interrupt_only=False)
                and ctx.services.storage.game_revision(ctx.project_id) == revision)


def _entry(ctx, key, revision):
    check = contract_hash(ctx.state["acceptance"])
    return next((entry for entry in ctx.state.get("choice_previews", {}).values()
                 if entry.get("run_id") == ctx.run_id and entry.get("contract_hash") == check
                 and entry.get("revision") == revision and entry.get("preview_source") == "mind_balance"
                 and (entry.get("mind_balance") or {}).get("key") == key), None)


async def _play(agent, revision, route, change, original_sha):
    ctx = agent.ctx
    key = trial_key(revision, route, change)
    args = route.model_dump(exclude_none=True)
    if not _current(agent, revision) or not _allowed(agent, "play_game", args):
        raise ValueError("权限或工程已改变")
    entry = _entry(ctx, key, revision)
    if not entry:
        ctx.check_pause()
        identity = "rj_balance_" + hashlib.sha256(key.encode()).hexdigest()[:18]
        call = ToolCall(identity, "play_game", route.model_dump_json(exclude_none=True))
        ok, output = await agent._call(call, key)
        if not ok or output.uncertain:
            raise ValueError("预演未能完成")
        agent.result.artifacts.extend(a for a in output.artifacts if a not in agent.result.artifacts)
        entry = _entry(ctx, key, revision)
    if not entry or not _current(agent, revision):
        raise ValueError("预演版本无法核对")
    report = await asyncio.to_thread(verify_playtest_files, ctx.services.storage, ctx.project_id, entry, allow_preview=True)
    meta = report.get("mind_balance") or {}
    if (report.get("evidence_scope") != "choice_preview" or report.get("preview_source") != "mind_balance"
            or meta.get("key") != key or meta.get("change") != change
            or meta.get("tuning_sha") != (change["tuning_sha"] if change else original_sha)):
        raise ValueError("预演参数或来源无法核对")
    return report


async def check_free_balance(agent):
    """Use only a successful, version-bound pair. Don't require a playthrough file."""
    from ..playtest_evidence import verified_attempts
    from .agent_delivery import device_evidence
    from .free_delivery import _routes, feedback

    ctx, state = agent.ctx, agent.execution
    if (not ctx.state["game_production"].get("free_decision") or state.get("mind_balance_seen")
            or not state.get("free_preview_seen") or state.get("route_delivery_requested")
            or ctx.budget_phase not in (None, "build") or state["step"] >= agent.max_steps):
        return
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid)
    if not _current(agent, revision):
        return
    entries = list(_routes(ctx, revision))
    if {r["device"] for r in entries} != {"desktop", "mobile"}:
        return
    _, reports, invalid = await asyncio.to_thread(verified_attempts, store, pid, entries)
    if invalid or any(device_evidence(device, reports) for device in ("desktop", "mobile")):
        return
    desktop = next((r for r in reversed(reports) if r["device"] == "desktop" and r["scenario"].get("seed") is not None
                    and not device_evidence("desktop", [r]) and "key" in r["input_actions"]), None)
    if not desktop:
        return
    route = PlayScenario.model_validate(desktop["scenario"])
    if not any(r["device"] == "mobile" and r["scenario"].get("seed") == route.seed
               and not device_evidence("mobile", [r]) for r in reports):
        return
    study = await check_balance(agent, None, revision, route=route, reference=desktop)
    if study:
        agent.result.diagnostics["free_balance"] = study
        if note := advice(study):
            feedback(agent, note + "\n" + json.dumps(study, ensure_ascii=False, separators=(",", ":")))
        agent._checkpoint()


async def _paired_recheck(agent, plan, revision, desktop, variant, prior):
    """Use the old preview only to propose inputs. Both results need fresh, full reports."""
    ctx = agent.ctx
    key = trial_key(prior["revision"], variant, None)
    saved = _entry(ctx, key, prior["revision"])
    if not saved or saved["id"] != prior["id"]:
        return dict(status="unverified")
    preview = await asyncio.to_thread(verify_playtest_files, ctx.services.storage, ctx.project_id,
                                      saved, allow_preview=True)
    if ((preview.get("mind_balance") or {}).get("key") != key or preview.get("preview_source") != "mind_balance"
            or preview.get("evidence_scope") != "choice_preview"):
        return dict(status="unverified")
    final = preview["steps"][-1]["observation"]["state"]
    pending = []
    for device in ("desktop", "mobile"):
        main = plan.route(device)
        entry = _existing(ctx, revision, main)
        route = paired_ending(main, desktop, variant, final["phase"])
        if not route or not entry or not entry["ok"] or not _allowed(agent, "play_game", route.model_dump(exclude_none=True)):
            return dict(status="unverified")
        reference = await _verified_report(agent, main, entry)
        pending.append((route, reference, _existing(ctx, revision, route)))
    needed = [r for r, _, saved in pending if not saved]
    if (used_playtest_pages(ctx.state) + len(needed) > PLAYTEST_PAGE_LIMIT
            or agent.max_task_seconds - agent._elapsed() < 20 + sum(12 + r.step_budget_ms() / 1000 for r in needed)):
        return dict(status="budget")
    rows = []
    for route, reference, entry in pending:
        if not entry:
            # Primary reports already contain the independent audio and performance checks.
            # Leave exactly one page for each supplemental pair of endings.
            ctx.state["mind_page_hold"] = max(0, PLAYTEST_PAGE_LIMIT - used_playtest_pages(ctx.state) - 1)
            try:
                await _call(agent, revision, "play_game", route.model_dump(exclude_none=True))
            finally:
                ctx.state.pop("mind_page_hold", None)
            agent._checkpoint()
            entry = _existing(ctx, revision, route)
        if not entry or not _current(agent, revision):
            return dict(status="unverified")
        report = await _verified_report(agent, route, entry)
        rows.append(dict(device=route.device, id=entry["id"],
                         ok=paired_result(route, report, reference, final["turn"])))
    prior["rechecked"] = revision
    return dict(status="observed" if all(r["ok"] for r in rows) else "unverified", recheck=True, routes=rows)


async def check_ending(agent, plan, revision):
    """One alternate last choice, then real dual-outcome routes after a repair."""
    ctx, state = agent.ctx, agent.execution
    policy = ctx.state["game_production"]
    prior = state.get("mind_alternate")
    if (not policy.get("difficulty_probe") or not policy.get("game_mind") or policy.get("autonomous")
            or policy.get("choice_routes") or plan.idle_ms or not plan.positive or not plan.result_text
            or state.get("route_delivery_requested") or state["step"] >= agent.max_steps
            or not _current(agent, revision) or "play_game" not in agent._call_scope()):
        return
    if prior:
        if not prior.get("warning") or prior["revision"] == revision or prior.get("rechecked"):
            return
    elif (ctx.budget_phase not in (None, "build") or "edit_file" not in agent._call_scope()
          or state.get("mind_verify_only") or reserve_shortfall(agent, state["mind_reserve"])):
        return
    previews = sum(r.get("browser_runs", 1) for r in ctx.state.get("choice_previews", {}).values())
    # A resumed pair may already have both receipts, even at the page limit.
    # _paired_recheck budgets only the missing devices.
    if not prior and (previews >= PLAYTEST_PAGE_LIMIT // 2
                      or used_playtest_pages(ctx.state) + 1 + state["mind_reserve"]["pages"] > PLAYTEST_PAGE_LIMIT):
        return
    route = plan.route("desktop")
    entry = _existing(ctx, revision, route)
    if not entry or not entry.get("ok"):
        return
    try:
        reference = await asyncio.to_thread(verify_playtest_files, ctx.services.storage, ctx.project_id, entry)
        variant = alternate_ending(route, reference)
        if not variant:
            return
        signature = trial_key("", variant, None)
        if prior:
            if prior["signature"] != signature:
                return dict(status="changed_route")
            return await _paired_recheck(agent, plan, revision, route, variant, prior)
        if agent.max_task_seconds - agent._elapsed() < state["mind_reserve"]["seconds"] + (
                12 + variant.step_budget_ms() / 1000):
            return
        digest = content_revision(_input(agent, "tuning.json"))
        report = await _play(agent, revision, variant, None, digest)
        observed = ending_observation(variant, reference, report)
    except (ValueError, OSError, KeyError, TypeError, IndexError):
        return dict(status="unverified")
    if not _current(agent, revision):
        return
    warning = bool(observed and observed["result_warning"])
    state["mind_alternate"] = dict(revision=revision, signature=signature, warning=warning, id=report["id"])
    return dict(status="warning" if warning else "observed" if observed else "unverified",
                scope="choice_preview", device="desktop", id=report["id"], recheck=False,
                **{k: v for k, v in (observed or {}).items() if v is not None})


async def check_balance(agent, plan, revision, *, route=None, reference=None):
    """Do one bounded study per task. Leave enough resources for a complete new submission."""
    ctx, state = agent.ctx, agent.execution
    policy = ctx.state["game_production"]
    free = policy.get("free_decision") if policy.get("autonomous") else None
    enabled = bool(free or policy.get("game_mind") and policy.get("difficulty_probe"))
    if (not enabled or policy.get("choice_routes")
            or ctx.budget_phase not in (None, "build") or state.get("route_delivery_requested")
            or state.get("mind_balance_seen") or state.get("mind_verify_only") or state["step"] >= agent.max_steps
            or plan and (plan.idle_ms or any(s.at_ms is not None for s in plan.steps))
            or not {"play_game", "edit_file"} <= set(agent._call_scope())):
        return
    route = route or plan.route("desktop")
    reserve = (dict(pages=PLAYTEST_PAGE_LIMIT // 2, seconds=90 + 2 * route.step_budget_ms() / 1000,
                    output=2000, tokens=8000, requests=1) if free else state["mind_reserve"])

    def remaining():
        if not _current(agent, revision) or reserve_shortfall(agent, reserve):
            return 0
        pages = PLAYTEST_PAGE_LIMIT - used_playtest_pages(ctx.state) - reserve["pages"]
        previews = sum(r.get("browser_runs", 1) for r in ctx.state.get("choice_previews", {}).values())
        pages = min(pages, PLAYTEST_PAGE_LIMIT // 2 - previews)
        seconds = agent.max_task_seconds - agent._elapsed() - reserve["seconds"]
        return max(0, min(pages, int(seconds // (12 + 2 * route.step_budget_ms() / 1000))))

    if not remaining():
        return
    ctx.check_pause()
    try:
        if reference is None:
            entry = _existing(ctx, revision, route)
            if not entry or not entry.get("ok"):
                return
            reference = await asyncio.to_thread(verify_playtest_files, ctx.services.storage, ctx.project_id, entry)
        data = _input(agent, "tuning.json") if plan or "tuning.json" in _paths(ctx) else None
        original_sha = content_revision(data) if data is not None else None
        change = None
        if data and (plan or free.get("tuning")):
            try:
                change = proposed_change(data, plan.balance if plan else None)
            except ValueError:
                # Free games can use a different configuration format.
                if plan:
                    raise

        async def play(scenario, candidate):
            if not remaining():
                raise ValueError("预留正式验收预算")
            return await _play(agent, revision, scenario, candidate, original_sha)

        study = await experiment(route, reference, plan.positive if plan else None, change, play, remaining)
    except (ValueError, OSError, KeyError, TypeError, IndexError, StopIteration) as error:
        study = dict(status="unverified", reason=type(error).__name__)
    if not study or not _current(agent, revision):
        return
    state["mind_balance_seen"] = revision
    return dict(revision=revision, device=route.device, scope="choice_preview", **study)


def advice(study):
    if study.get("status") not in {"shortcut", "suggested"}:
        return ""
    detail = (" 桌面端同一种子下简化走法也通关了。只比较本次路线和声明的收益字段。核对是否符合用户意图，"
              "保留合理多解，勿识别测试序列或修改验收断言。")
    if study["status"] == "suggested":
        detail += (" 副本单步调参后简化走法失败，另一次改选或延后调整仍可通关，原解和重开通过。"
                   "若需要这个取舍，仅在 tuning.json 采纳 candidate 指定的参数值，再按原路线双端复验。")
    else:
        detail += " 本轮没有通过复验的调参方案，保留原值。"
    return " 玩法反例预演仅作设计参考，不计入验收。" + detail
