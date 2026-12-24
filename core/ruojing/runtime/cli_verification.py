"""Use the CLI session's own tool limits and journal for the final Web checks."""
import asyncio

from ..acceptance import contract_hash
from ..playtest_evidence import playtest_status, verified_attempts
from ..providers.task_receipts import fingerprint
from ..tools.playtest import available_playtest_pages, route_page_cost
from . import requirement_rules, rule_evidence
from .free_delivery import _routes
from .permissions import evaluate


async def verify_web_rules(agent):
    """Only execute explicit user controls. The ordinary delivery gate reads the saved evidence."""
    ctx = agent.ctx
    state = ctx.state
    policy = state["game_production"]
    rule = requirement_rules.active(state)
    if (not rule or rule["missing"] or rule["convention"] or not state.get("agent_game_gate")
            or not state.get("single_agent") or not ctx.run_id or ctx.role != "agent" or ctx.subagent_id
            or ctx.project["engine"] != "web" or ctx.verification_revision or policy.get("choice_routes")
            or ctx.tool_ceiling is not None or ctx.check_baselines or state.get("project_baselines")
            or "play_game" not in agent.allowed_tools or agent._stop_tool_called):
        return
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid, verify_content=True)
    if revision == ctx.project.get("initial_scaffold_revision"):
        return
    devices = state["acceptance"]["web_coverage"]["devices"]
    groups = rule_evidence.required_routes(rule, devices)

    def current():
        ctx.check_pause()
        return (not (ctx.steering and any(item.get("status", "queued") == "queued" for item in ctx.steering()))
                and contract_hash(state["acceptance"]) == rule["contract"]
                and store.game_revision(pid, verify_content=True) == revision)

    async def execute(name, args):
        if (not current() or name not in agent.allowed_tools or agent._tool_calls >= agent._tool_limit
                or evaluate(ctx, name, args).action != "allow"):
            return False
        identity = fingerprint([revision, rule["contract"], name, args])
        key = "rule_check:" + identity
        ok, output = await agent._run_cli_tool(key, ctx.session_id, "rj_rule_" + identity[:18], name, args)
        if agent._recovery_error:
            raise agent._recovery_error
        return ok and not output.uncertain and current()

    if not current():
        return
    _, reports, invalid = await asyncio.to_thread(verified_attempts, store, pid, list(_routes(ctx, revision)))
    if invalid or any(playtest_status(r) == "failed" for r in reports):
        return
    for action in ("validate", "run"):
        check = state.get("engine_checks", {}).get(action, {})
        if check.get("revision") != revision:
            if not await execute("engine_" + action, {}):
                return
            check = state.get("engine_checks", {}).get(action, {})
        if check.get("revision") != revision or not check.get("ok"):
            return

    for group in groups.values():
        for route in group:
            if any(rule_evidence.confirmed(route, report) for report in reports):
                continue
            if available_playtest_pages(ctx, {}, revision, scenario=route) < route_page_cost(route, policy):
                return
            before = set(state.get("playtests", ()))
            if not await execute("play_game", route.model_dump(exclude_none=True)):
                return
            fresh = [r for r in _routes(ctx, revision) if r["id"] not in before]
            _, observed, invalid = await asyncio.to_thread(verified_attempts, store, pid, fresh)
            if invalid or len(observed) != 1 or not rule_evidence.confirmed(route, observed[0]):
                return
