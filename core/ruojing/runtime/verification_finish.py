"""One smaller maker response after local verification admission fails.

Never create a candidate here. Only the maker's subsequent response can request
submission, and the normal snapshot, review and delivery gates still run.
"""
import asyncio
from copy import deepcopy
from dataclasses import replace

from ..acceptance import contract_hash
from .agent_delivery import verify_agent_delivery
from .candidate_review import verdict
from .draft_context import _confirmed, compact_verification


def current(agent, target):
    ctx, state = agent.ctx, agent.execution
    return (ctx.budget_phase == target.get("from_phase", "verify") and state["step"] == target["step"]
            and not state.get("steering_seen") and not agent._has_steering(interrupt_only=False)
            and target["contract"] == contract_hash(ctx.state.get("acceptance"))
            and target["revision"] == ctx.services.storage.game_revision(ctx.project_id, verify_content=True))


def _ready(storage, run, task, revision):
    if run.get("maker_plan"):
        decision, _ = verdict(storage, run, task, revision)
    else:
        decision = verify_agent_delivery(storage, run, [task])
    return decision[0] == "completed" and bool(task["experience"]["evidence_ids"])


async def verified_target(agent):
    """Check archived evidence with the real gate, without touching the live verdict."""
    ctx, state = agent.ctx, agent.execution
    policy = ctx.state.get("game_production") or {}
    contract = ctx.state.get("acceptance")
    scoped = agent._scope.scoped_maker
    free = agent.free_creation and policy.get("autonomous") and ctx.state.get("agent_game_gate")
    if (ctx.budget_phase not in {"verify", "repair"} or not (scoped or free) or not contract or not ctx.run_id
            or not ctx.token_budget or ctx.token_budget.data["version"] != 2 or ctx.budget_stage_id is not None
            or not ctx.token_budget.data.get("verification_reserve") or not ctx.token_budget.data.get("repair_reserve")
            or ctx.project["engine"] != "web" or ctx.subagent_id or ctx.verification_revision
            or not ctx.state.get("single_agent") or not ctx.state.get("file_changes") or not ctx.state.get("playtests")
            or ctx.check_baselines or ctx.state.get("project_baselines") or agent.goal_loop or agent.jobs
            or policy.get("choice_routes") or state.get("candidate_recheck") or state.get("starter_walk")
            or state.get("mind_drafting") or state.get("length_retry") or state.get("failures")
            or state.get("steering_seen") or state.get("route_delivery_requested") or state.get("candidate_revision")
            or agent._has_steering(interrupt_only=False)):
        return None
    budget = ctx.token_budget
    if any(e["status"] in {"unknown", "inflight"} for e in budget.data["entries"]):
        return None
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid, verify_content=True)
    if revision == ctx.project.get("initial_scaffold_revision"):
        return None
    target = dict(step=state["step"], revision=revision, contract=contract_hash(contract))
    repair = agent.result.diagnostics.get("play_repair")
    if ctx.budget_phase == "repair":
        from .play_repair import _originals

        if (not free or scoped or policy.get("game_mind") or not repair or repair["run_id"] != ctx.run_id
                or repair["contract"] != target["contract"] or repair["revision"] == revision
                or not any(r["revision"] == revision and r["status"] == "passed" for r in repair["replays"])
                or not await asyncio.to_thread(_originals, ctx, repair)):
            return None
        target["from_phase"] = "repair"
    run = dict(id=ctx.run_id, project_id=pid, acceptance=contract,
               retired_playtests=ctx.state.get("retired_playtests", ()))
    if scoped:
        run.update(maker_plan=ctx.state["maker_plan"], base_version_id=ctx.state.get("maker_base_version"))
    else:
        run["game_production"] = policy
    task = dict(id=ctx.task_id, engine_checks=ctx.state.get("engine_checks", {}),
                diagnostics=dict(play_repair=repair),
                playtests=list(ctx.state["playtests"].values()))
    if await asyncio.to_thread(_ready, store, deepcopy(run), deepcopy(task), revision) and current(agent, target):
        return target


async def offer_finish(agent):
    ctx, diag = agent.ctx, agent.result.diagnostics
    if diag.get("verification_finish") or not (target := await verified_target(agent)):
        return False
    diag["verification_finish"] = dict(target, **ctx.token_budget.verification_balance())
    agent.execution["verification_finish"] = target
    reason = ("修复后原路线及本版必需检查已通过，常规请求超出修复额度。" if target.get("from_phase") == "repair"
              else "常规请求超出验证额度。已有本版实测记录。")
    ctx.emit("agent.budget", dict(kind="verification_finish", phase="verify",
             message=reason + "将在原验证额度内尝试一次简短交稿，保留未用的修复预留。"))
    return True


def finish_messages(messages, tools, ctx, state):
    """Keep the user, failures, gameplay, images and recent reads. Only fold confirmed earlier reads."""
    # Compaction, hook notes and reasoning cleanup must never mutate the saved history.
    view = deepcopy(messages)
    confirmed = list(_confirmed(view))
    last = max((i for i, _, name, _, _ in confirmed if name in {"write_file", "edit_file"}), default=-1)
    for i, msg, name, raw, _ in confirmed:
        if i < last and name in {"read_project", "read_file"} and len(raw) > 120:
            view[i] = dict(msg, content="修改前的读取正文已省略。" + msg["content"][len(raw):])
    if state["verification_finish"].get("from_phase") == "repair":
        from ..verification import TOOLS
        # Only the disposable view uses verification compaction. Never reopen a phase
        # or grant the repair session additional tools, steps or editing allowance.
        ctx = replace(ctx, budget_phase="verify", tool_ceiling=TOOLS)
        tools = [tool for tool in tools if tool["function"]["name"] in TOOLS]
    return compact_verification(view, tools, ctx, state)[0]
