"""Cross-check two contrasting holdout openings against saved Web game inputs."""
import hashlib
import json

from ..playtesting import PlayScenario, scenario_key
from ..tools.playtest import PLAYTEST_PAGE_LIMIT, delivery_page_reserve, saved_choices_for_playtest, used_playtest_pages
from .strategy_search import _play


def _scenario(browser, trace, index):
    action = "touch" if browser["device"] == "mobile" else "click"
    buttons = [browser["start"], *(browser["controls"][move] for move in trace["route"])]
    steps = [dict(action=action, selector=button, label=f"level-step-{number}", capture=True)
             for number, button in enumerate(buttons)]
    return PlayScenario(name=f"level-{trace['seed']}-{index}", seed=trace["seed"], device=browser["device"], steps=steps)


def _compare(page, scenario, trace, browser):
    if not page or not page.get("id") or page.get("evidence_scope") != "choice_preview":
        return dict(status="unverified", reason="missing_preview")
    steps = page.get("steps", [])
    count = len(trace["states"])
    if (not page.get("ok") or page.get("errors") or page.get("blocked_inputs") or page.get("blocked_requests")
            or page.get("nonfinite_state") or len(steps) != count or len(scenario.steps) != count
            or scenario_key(page.get("scenario")) != scenario_key(scenario.model_dump())
            or page.get("input_actions") != [step.action for step in scenario.steps]
            or not set(range(count)) <= {shot.get("step_index") for shot in page.get("screenshots", [])}):
        return dict(status="unverified", reason="incomplete_preview")
    for number, (step, expected) in enumerate(zip(steps, trace["states"], strict=True)):
        observed = (step.get("observation") or {}).get("state")
        if not isinstance(observed, dict):
            return dict(status="unverified", reason="missing_state", step=number)
        try:
            digest = hashlib.sha256(json.dumps(observed, sort_keys=True, allow_nan=False).encode()).hexdigest()
        except (ValueError, RecursionError):
            return dict(status="unverified", reason="invalid_state", step=number)
        if digest != expected:
            return dict(status="mismatch", reason="state", step=number)
    if trace["outcome"] == "win" and browser.get("win_text"):
        receipt = browser["win_text"].replace("{score}", str(trace["score"]))
        texts = [step["observation"].get("text") or "" for step in steps]
        if receipt not in texts[-1] or any(receipt in text for text in texts[:-1]):
            return dict(status="mismatch", reason="win_text", step=count - 1)
    return dict(status="verified")


def _reserved_pages(ctx):
    policy = ctx.state["game_production"]
    saved = saved_choices_for_playtest(ctx, ctx.services.storage.game_dir(ctx.project_id))
    return delivery_page_reserve(saved, policy)


def preview_budget(agent, remaining, *, reserve=None):
    ctx = agent.ctx
    if reserve is None:
        reserve = _reserved_pages(ctx)
    if used_playtest_pages(ctx.state) + remaining + reserve > PLAYTEST_PAGE_LIMIT:
        return "page_budget"
    if (ctx.budget_phase not in (None, "build") or agent.execution.get("route_delivery_requested")
            or agent.max_task_seconds - agent._elapsed() < 60 + 15 * remaining):
        return "time_budget"


async def preview_evolution(agent, report, *, first=0):
    ctx = agent.ctx
    store = ctx.services.storage
    revision = report["game_revision"]
    browser = report["evolution"]["browser"]
    traces = report["holdout"]["traces"]
    pages = []
    result = dict(device=browser["device"], game_revision=revision, pages=pages)
    if len(traces) != 4:
        return dict(result, status="unverified", reason="missing_contrast")
    reserve = _reserved_pages(ctx)
    order = [first, *(index for index in range(len(traces)) if index != first)]
    for index in order:
        trace = traces[index]
        if agent._has_steering(interrupt_only=False) or store.game_revision(ctx.project_id) != revision:
            return dict(result, status="stale")
        if reason := preview_budget(agent, len(traces) - len(pages), reserve=reserve):
            return dict(result, status="unverified", reason=reason)
        scenario = _scenario(browser, trace, index)
        try:
            page = await _play(agent, revision, scenario)
        except TimeoutError:
            return dict(result, status="unverified", reason="timeout")
        if agent._has_steering(interrupt_only=False) or store.game_revision(ctx.project_id) != revision:
            return dict(result, status="stale")
        if page and page.get("revision") != revision:
            return dict(result, status="unverified", reason="wrong_revision")
        check = _compare(page, scenario, trace, browser)
        pages.append(dict(seed=trace["seed"], route=trace["route"], outcome=trace["outcome"], score=trace["score"],
                          evidence_id=page.get("id") if page else None, **check))
        if check["status"] != "verified":
            return dict(result, **check)
    return dict(result, status="verified")
