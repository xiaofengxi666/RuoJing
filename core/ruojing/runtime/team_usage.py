"""Account for model calls and restore the token budget from durable run records."""
from typing import TYPE_CHECKING

from ..pricing import price_snapshot, summarize_calls
from .budget import RunTokenBudget
from .rollout import JournalError, rollout_dir

if TYPE_CHECKING:
    from .team import Team


def add_usage(team: "Team", run, usage, session_id, model_calls=()):
    run.setdefault("session_model_calls", {})[session_id] = list(model_calls)
    ledger = run.setdefault("session_usage", {})
    # 请求结束时即发布账本；调用方可能尚未把本次响应或工具用量合入 result.usage。
    ledger[session_id] = {key: max(int(usage.get(key, 0) or 0),
        sum(int(call.get(key, 0) or 0) for call in model_calls))
        for key in ("prompt_tokens", "completion_tokens")}
    calls = [call for records in run["session_model_calls"].values() for call in records]
    cost_summary = summarize_calls(calls)
    if cost_summary != run.get("cost_summary"):
        run["cost_summary"] = cost_summary
        team._emit(run, "run.cost", {"cost_summary": cost_summary})
    if run["id"] in team._budgets:
        # The request ledger already includes tool-side vision and uncertain
        # requests. Session totals are diagnostics, never a second charge.
        run["usage"] = team._budgets[run["id"]].usage()
    else:
        for key in ("prompt_tokens", "completion_tokens"):
            run["usage"][key] = sum(int(value.get(key, 0) or 0) for value in ledger.values())
    team._save(run)


def budget(team: "Team", run):
    if run["id"] in team._budgets:
        return team._budgets[run["id"]]
    root = rollout_dir(team.services.storage, run["project_id"], run["id"])
    settings = run.get("runtime_settings") or team.services.settings.section("agent")
    limit = int(settings.get("max_run_tokens", 0) or 0)
    if "reserved" in run.get("token_budget", {}) and not (root / "budget.json").exists():
        raise JournalError("运行预算记录缺失，已停止恢复以避免重置已用额度。")
    stage_limited = any(t.get("max_stage_tokens") for t in run["tasks"])
    if limit <= 0 and not stage_limited and not (root / "budget.json").exists():
        return None

    def changed(snapshot, usage):
        run["token_budget"], run["usage"] = snapshot, usage
        run.setdefault("runtime_settings", dict(settings))["max_run_tokens"] = snapshot["limit"]
        team._emit(run, "run.budget", {**snapshot, "usage": usage, "action": "usage"})
        team._save(run)

    # Upgrade older finite-budget runs using their latest durable session totals.
    baseline = dict(run.get("usage", {}))
    if not (root / "budget.json").exists():
        sessions = dict(run.get("session_usage", {}))
        for journal in team._journals(run):
            if journal.identity["role"] == "human":
                continue  # Approval checkpoints have no Agent conversation or model usage.
            latest = journal.finished() or journal.snapshot()
            if latest and latest.get("result", {}).get("usage") is not None:
                sessions[journal.identity["session_id"]] = latest["result"]["usage"]
        if sessions:
            baseline = {key: sum(int(item.get(key, 0) or 0) for item in sessions.values())
                        for key in ("prompt_tokens", "completion_tokens")}
    # Independent expert tasks retain their single task allowance and can pause for an increase.
    staged = limit and run.get("mode") in {"agent", "team"} and run.get("purpose") != "verification"
    policy = (run.get("harness", {}).get("content") or {}).get("stage_budget", settings)
    reserves = {key: float(policy.get(key, 0) or 0) if staged else 0.0
                for key in ("verification_reserve", "repair_reserve")}
    llm = team.services.settings.section("llm")
    price = price_snapshot(llm, llm["model"])
    reference = {key: price[key] for key in ("input", "currency")} if price and price["input"] > 0 else None
    budget = RunTokenBudget(root, limit, baseline=baseline, changed=changed,
                            cost_weighted=bool(settings.get("budget_cost_weighted", True)),
                            reference_price=reference, **reserves)
    team._budgets[run["id"]] = budget
    return budget
