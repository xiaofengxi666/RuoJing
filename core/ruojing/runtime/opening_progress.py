"""Bound research before a first entry edit, only on a verified, fresh Web starter."""
from .request_guards import PROVENANCE_KEY, PROVENANCE_RUNTIME
from .tool_receipts import TOOL_RECEIPT_KEY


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


def _recoverable_lookup(agent, calls):
    """Only tolerate invalid read arguments on an untouched, preloaded starter."""
    state = agent.execution
    if (not calls or not state.get("light_opening") or agent.ctx.state.get("file_changes")
            or any(c.name not in READS for c in calls)
            or state.get("successes", 0) + len(state["failures"]) != len(calls)):
        return False
    batch = agent._history[-len(calls):]
    if len(batch) != len(calls):
        return False
    errors = 0
    for call, msg in zip(calls, batch):
        receipt = msg.get(TOOL_RECEIPT_KEY)
        if (not isinstance(receipt, dict) or msg.get("role") != "tool"
                or msg.get("tool_call_id") != call.id or receipt.get("tool_call_id") != call.id
                or receipt.get("tool_name") != call.name):
            return False
        if receipt.get("status") == "success":
            continue
        if (receipt.get("status") != "error" or call.name != "read_file"
                or receipt.get("error_code") not in {"INVALID_ARGUMENTS", "REFERENCE_UNAVAILABLE"}):
            return False
        errors += 1
    return errors == len(state["failures"])


def observe_batch(agent, calls):
    state = agent.execution
    if not state.get("opening_watch"):
        return
    complete = state.get("successes", len(calls)) == len(calls)
    if state["failures"]:
        complete = _recoverable_lookup(agent, calls)
    if state.get("steering_seen") or not complete:
        # A conflict can require a fresh read. Do not fight the ordinary error recovery path.
        state.pop("opening_watch", None)
        return
    names = [c.name for c in calls]
    state["opening_reads"] = read_streak(state.get("opening_reads", 0), names)
    # A successful discovery promises the requested schema on the next turn.
    state["opening_discovery"] = "discover_tools" in names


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
    early = state.get("light_opening") and not changes
    if early:
        if state["step"] > 1 and ctx.services.storage.game_revision(ctx.project_id) != start:
            state.pop("opening_watch", None)
            return tools
        from .web_creation import preloaded_tools
        tools = preloaded_tools(tools, ctx, first=state["step"] == 1)
    if state["step"] <= 1:
        return tools
    reached = ctx.token_budget is not None and quarter_used(ctx.token_budget.snapshot())
    reads = state.get("opening_reads", 0)
    if not reached:
        if reads < (2 if early else 3):
            return tools
        focused_at = state.get("opening_focus_step")
        if early and (state.get("opening_discovery") or focused_at and focused_at != state["step"]):
            return tools
    allowed = FOCUS | {"ask_user"} if early and not reached else FOCUS
    selected = [s for s in tools if s["function"]["name"] in allowed]
    if (not {"write_file", "play_game"} <= {s["function"]["name"] for s in selected}
            or not early and not changes and ctx.services.storage.game_revision(ctx.project_id) != start):
        state.pop("opening_watch", None)
        return tools
    reason = "budget" if reached else "reads"
    diag = agent.result.diagnostics.setdefault("opening_progress", {})
    if reason not in diag:
        diag[reason] = dict(step=state["step"], read_turns=reads)
        why = ("已用到本轮预算的四分之一，先集中写入和试玩。" if reached
               else f"已连续 {reads} 轮只查资料，初始入口已核对。")
        text = (why + "遵守用户要求。现在用 write_file 写 src/main.js，或直接写 index.html。"
                "先让一次关键操作改变局面，能结算、重开，再用 play_game 实际操作。")
        agent._history.append({"role": "user", "content": text, PROVENANCE_KEY: PROVENANCE_RUNTIME})
        ctx.emit("agent.recovery", {"message": text})
    if early and not reached:
        state["opening_focus_step"] = state["step"]
    return selected if reached or early else tools
