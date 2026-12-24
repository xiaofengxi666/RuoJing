"""Reserve browser capacity for the exact rules that will be checked at handoff."""
from dataclasses import dataclass

from ..playtest_evidence import failure_kind, verified_attempts
from ..playtesting import PlayScenario
from . import requirement_rules, rule_evidence


def enabled(ctx):
    policy = ctx.state.get("game_production") or {}
    ledger = getattr(ctx, "token_budget", None)
    return bool(policy.get("autonomous") and policy.get("play_rules")
                and not policy.get("choice_routes") and not policy.get("game_mind")
                and ctx.state.get("single_agent") and ctx.state.get("agent_game_gate")
                and ledger and ledger.data["version"] == 2 and ledger.data["limit"]
                and ledger.data.get("verification_reserve") and ctx.budget_stage_id is None
                and ctx.run_id and not ctx.subagent_id and ctx.project["engine"] == "web"
                and ctx.verification_revision is None and not ctx.check_baselines
                and not ctx.state.get("project_baselines"))


def retryable(matches):
    """A single inconclusive measurement can be retried with identical inputs."""
    return len(matches) == 1 and failure_kind(matches[0]) in {"browser", "late", "capture"}


@dataclass
class Coverage:
    routes: dict[str, PlayScenario]
    costs: dict[str, int]
    main: set[str]

    @classmethod
    def for_rule(cls, rule, devices, policy):
        from ..tools.playtest import route_page_cost

        groups = rule_evidence.required_routes(rule, devices)
        routes = {rule_evidence.route_key(r.model_dump()): r for group in groups.values() for r in group}
        costs = {key: route_page_cost(route, policy) for key, route in routes.items()}
        return cls(routes, costs, {rule_evidence.route_key(r.model_dump()) for r in groups["main"]})

    @property
    def fresh(self):
        return sum(self.costs.values())

    def missing(self, reports):
        """Consume only current originals returned by verified_attempts on _routes."""
        pending = self.costs.copy()
        for report in reports:
            key = rule_evidence.route_key(report["scenario"])
            if key in pending and rule_evidence.confirmed(self.routes[key], report):
                del pending[key]
        return pending

    def schedule(self, agent, reports, revision, checksum, tools, submission):
        from ..tools.playtest import PLAYTEST_PAGE_LIMIT, used_playtest_pages

        phase = "submission" if submission else agent.ctx.budget_phase or "build"
        pending = self.missing(reports)
        left = max(0, PLAYTEST_PAGE_LIMIT - used_playtest_pages(agent.ctx.state))
        plan = dict(revision=revision, contract=checksum, phase=phase, available=left,
                    fresh=self.fresh, needed=sum(pending.values()),
                    missing=[self.routes[key].name for key in pending],
                    tokens=None if submission else agent._maker_request_estimate(tools))
        diag = agent.result.diagnostics
        previous = diag.get("play_budget")
        if previous and any(previous[k] != plan[k] for k in ("revision", "contract", "phase")):
            diag.setdefault("play_budget_history", []).append(previous)
        diag["play_budget"] = plan
        return plan


def manual_pages(ctx, revision, scenario, remaining):
    """A manual play or strategy comparison shares the same engine lane and page counter."""
    from .free_delivery import _routes

    rule = requirement_rules.active(ctx.state)
    if not rule or not requirement_rules.ready(ctx.state, rule):
        return remaining
    devices = ctx.state["acceptance"]["web_coverage"]["devices"]
    coverage = Coverage.for_rule(rule, devices, ctx.state["game_production"])
    entries = list(_routes(ctx, revision))
    # When controls were unspecified, a maker can choose another control scheme.
    if rule["convention"] and not any(rule_evidence.route_key(r["scenario"]) in coverage.main for r in entries):
        return remaining
    requested = rule_evidence.route_key(scenario.model_dump()) if scenario else None
    building = ctx.budget_phase in (None, "build")
    if building and requested not in coverage.costs:
        return max(0, remaining - coverage.fresh)
    _, reports, invalid = verified_attempts(ctx.services.storage, ctx.project_id, entries)
    missing = coverage.missing([] if invalid else reports)
    # Never strand a requested missing check when there is only room for part of the set.
    own = missing.pop(requested, 0)
    if building and not own:
        return max(0, remaining - coverage.fresh)
    return max(0, remaining - sum(missing.values()), min(remaining, own))
