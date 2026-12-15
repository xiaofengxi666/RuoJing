"""Bound research before a first entry edit, only on a verified, fresh Web starter."""
from .request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME


READS = frozenset({"read_file", "read_project", "list_files", "search_files", "lookup_api",
                   "read_tool_output", "discover_tools", "goto_definition", "goto_references"})
FOCUS = frozenset({"write_file", "edit_file", "play_game"})
ENTRY = frozenset({"index.html", "src/main.js"})


def quarter_used(snapshot):
    # Never mix raw and weighted units. A stage reserve is not a second user budget.
    return any(snapshot.get(limit) and 4 * snapshot.get(used, 0) >= snapshot[limit]
               for used, limit in (("used", "limit"), ("raw_used", "raw_limit")))


def read_streak(previous, names):
    return previous + 1 if names and all(name in READS for name in names) else 0


def observe_batch(agent, calls):
    state = agent.execution
    if not state.get("opening_watch"):
        return
    if state["failures"] or state.get("steering_seen"):
        # A conflict can require a fresh read. Do not fight the ordinary error recovery path.
        state.pop("opening_watch", None)
        return
    state["opening_reads"] = read_streak(state.get("opening_reads", 0), [c.name for c in calls])


def focus_entry(agent, tools):
    state, ctx = agent.execution, agent.ctx
    start = state.get("opening_watch")
    if not start:
        return tools
    changes = ctx.state.get("file_changes", ())
    if (state.get("steering_seen") or state.get("mind_draft_done") or state.get("free_preview_seen")
            or ctx.budget_phase not in (None, "build") or ctx.verification_revision is not None
            or any(c["path"] in ENTRY and not c.get("deleted") for c in changes)
            or agent._has_steering(interrupt_only=False)):
        state.pop("opening_watch", None)
        return tools
    if state["step"] <= 1:
        return tools
    reached = ctx.token_budget is not None and quarter_used(ctx.token_budget.snapshot())
    if not reached and state.get("opening_reads", 0) < 3:
        return tools
    selected = [s for s in tools if s["function"]["name"] in FOCUS]
    if (not {"write_file", "play_game"} <= {s["function"]["name"] for s in selected}
            or not changes and ctx.services.storage.game_revision(ctx.project_id) != start):
        state.pop("opening_watch", None)
        return tools
    reason = "budget" if reached else "reads"
    diag = agent.result.diagnostics.setdefault("opening_progress", {})
    if reason not in diag:
        diag[reason] = dict(step=state["step"], read_turns=state.get("opening_reads", 0))
        why = ("已用到本轮预算的四分之一，先集中写入和试玩。" if reached
               else "已连续三轮只查资料，初始入口已核对。")
        text = (why + "遵守用户要求。现在用 write_file 写 src/main.js，或直接写 index.html。"
                "先让一次关键操作改变局面，能结算、重开，再用 play_game 实际操作。")
        agent._history.append({"role": "user", "content": text, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        ctx.emit("agent.recovery", {"message": text})
    return selected if reached else tools
