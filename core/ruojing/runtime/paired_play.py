"""Web walkthroughs from the user goal or maker. Never learn expectations from sampled state."""
import asyncio
import hashlib
import re

from pydantic import BaseModel, ConfigDict, Field, StrictInt, ValidationError

from ..acceptance import contract_hash
from ..game_production import captured_input
from ..mind_playthrough import FILE, Milestone
from ..playtest_evidence import playtest_status, timing_confirmed as _on_time, verified_attempts
from ..playtesting import Expectation, PlayScenario, scenario_key
from . import play_budget, requirement_rules, rule_evidence, turn_comparison
from .agent_delivery import device_evidence
from .free_delivery import _call, _routes, feedback, smoke
from .mind_delivery import _input
from .permissions import evaluate
from .review_findings import observed_failure
from .tool_scope import has_free_walk


class Walk(BaseModel):
    """Lightweight subset of the GameMind walkthrough for autonomous Web games."""
    model_config = ConfigDict(extra="forbid")
    steps: list[Milestone] = Field(min_length=5, max_length=40)
    seed: int = Field(123, ge=0, le=4294967295, strict=True)
    hit_window_ms: tuple[StrictInt, StrictInt] | None = None

    def routes(self, devices):
        marks = [s.mark for s in self.steps if s.mark]
        if marks not in (["start", "core", "peak", "ending", "restart"],
                         ["start", "core", "peak", "climax", "ending", "restart"]):
            raise ValueError("按顺序标记 start、core、peak、可选 climax、ending、restart")
        result = []
        for device in devices:
            steps = []
            for i, item in enumerate(self.steps):
                step = item.step(device, i, bool(item.mark or item.capture))
                # Free creation needs a still of an actual action, not an audio or stress trial.
                steps.append(step.model_copy(update=dict(burst=False, purpose=None)))
            result.append(PlayScenario(name="一局与重开-" + device, device=device, seed=self.seed, steps=steps))
        probes = [_counterexample(route, self.hit_window_ms) for route in result] if self.hit_window_ms else []
        return result, probes


def _counterexample(route, window):
    """Only for a declared first window, zero initial hits, one point at most."""
    start, hit = route.steps[:2]
    left, right = window
    if (not start.expect or not hit.expect or start.expect.area != "start" or hit.expect.area != "controls"
            or start.expect.source != "state" or hit.expect.source != "state"
            or start.at_ms != 0 or start.duration_ms > 100 or hit.duration_ms > 80
            or hit.at_ms is None or (hit.expect.path == start.expect.path and start.expect.value != 0)
            or hit.expect.operator != "equals" or type(hit.expect.value) not in (float, int)
            or hit.expect.value != 1 or not 600 <= left < right <= 10000
            or not left + 150 <= hit.at_ms <= right - 150
            or right - left < 600):
        raise ValueError("首窗需要从 0 ms 开局，core 在窗口内命中，计数从 0 变 1，窗口须留出连按时间")
    # A touch can start the clock on release, yet score on pointerdown. Leave
    # at least 240 ms after the left edge, 210 ms between taps and 150 ms at the end.
    width = right - left
    times = (3 * left // 5, left + 2 * width // 5, right - width // 4)
    initial = start.expect.model_copy(update=dict(area="feedback", criterion_id=None, check_id=None))
    steps = [start.model_copy(update=dict(capture=False, expect=initial))]
    for when, value, label in zip(times, (0, 1, 1), ("提前操作", "窗口内命中", "同窗再次操作")):
        expect = Expectation(area="feedback", path=hit.expect.path, value=value)
        steps.append(hit.model_copy(update=dict(at_ms=when, label=label, capture=False, expect=expect)))
    return PlayScenario(name="首窗提前与重复输入-" + route.device, seed=route.seed,
                        device=route.device, steps=steps)


def _inferred_probes(rule, routes):
    """Borrow the controls of an ordinary walk only when its assertions match the user's rule."""
    if not rule or not rule.get("hit_window_ms") or not rule["counter"] or "zero" in rule["missing"]:
        return []
    probes = []
    for route in routes:
        if len(route.steps) < 2:
            return []
        start, hit = route.steps[:2]
        action = "key" if route.device == "desktop" else "touch"
        if not hit.expect or hit.expect.path != rule["counter"] or start.action != action or hit.action != action:
            return []
        for mark, step in (("start", start), ("core", hit)):
            if binding := rule["bindings"].get(mark):
                key, button = binding
                if (action == "key" and step.key != key) or (action == "touch" and step.selector != button):
                    return []
        try:
            probes.append(_counterexample(route, rule["hit_window_ms"]))
        except ValueError:
            return []
    return probes


def _source_ready(agent, rule):
    paths = {c["path"] for c in agent.ctx.state.get("file_changes", ()) if not c.get("deleted")}
    try:
        files = {p: _input(agent, p).decode("utf-8") for p in ("index.html", "src/main.js") if p in paths}
    except (OSError, ValueError):
        return False
    return requirement_rules.source_matches(rule, files)


def touch_route(report):
    """Use only explicit per-key target IDs on a complete, verified desktop walk."""
    if (report["device"] != "desktop" or not report.get("ok") or "key" not in report.get("input_actions", ())
            or not captured_input(report)
            or device_evidence("desktop", [report])):
        return None
    source = PlayScenario.model_validate(report["scenario"])
    if source.audio_check or source.record or source.width or source.height:
        return None
    steps = []
    for step in source.steps:
        if (step.hold or step.framing or step.burst or step.purpose or step.x or step.y
                or step.end_x is not None or step.end_y is not None):
            return None
        if step.action in {"inspect", "wait"}:
            steps.append(step)
        elif step.action == "key" and re.fullmatch(r"#[a-zA-Z_][a-zA-Z0-9_-]{0,63}", step.selector):
            steps.append(step.model_copy(update=dict(action="touch", key="Enter")))
        else:
            return None
    return PlayScenario(name="按键对应的触控路线", device="mobile", seed=source.seed, steps=steps)


def _eligible(agent, *, submission=False):
    ctx, state = agent.ctx, agent.execution
    policy = ctx.state.get("game_production") or {}
    return (agent.free_creation and policy.get("autonomous") and ctx.run_id and not ctx.subagent_id
            and ctx.state.get("agent_game_gate") and ctx.state.get("single_agent")
            and ctx.project["engine"] == "web" and ctx.verification_revision is None
            and not policy.get("game_mind") and not policy.get("choice_routes")
            and not ctx.state.get("project_baselines") and not ctx.check_baselines
            and not agent.goal_loop and not agent.jobs and ctx.budget_stage_id is None
            and ctx.budget_phase in (None, "build", "verify", "repair") and state["step"] <= agent.max_steps
            and (ctx.tool_ceiling is None or ctx.budget_phase == "verify")
            and (submission or not state.get("candidate_revision"))
            and not any(state.get(k) for k in ("steering_seen", "verification_finish", "starter_walk",
                          "candidate_recheck", "length_retry", "failures", "mind_drafting"))
            and not agent._has_steering(interrupt_only=False))


def _status(agent, revision, checksum, kind, message, *, images=(), **detail):
    item = dict(revision=revision, contract=checksum, status=kind, **detail)
    log = agent.result.diagnostics.setdefault("paired_play", [])
    if log and log[-1] == item:
        return
    log.append(item)
    agent.ctx.emit("agent.recovery", dict(kind="paired_play", message=agent.ctx.services.redact(message)))
    feedback(agent, message, images)


def _complete(device, reports):
    return not device_evidence(device, reports) and any(
        captured_input(r) for r in reports if r["device"] == device)


def _route_seconds(route, cost):
    return cost * (5 + route.step_budget_ms() / 1000)


def _affordable(agent, route, revision, checksum, cost, reserve, extra_seconds=0):
    from ..tools.playtest import available_playtest_pages

    remaining = available_playtest_pages(agent.ctx, {}, revision, scenario=route)
    # Budget per browser page, including the separate capture run for timed inputs.
    seconds = 10 + _route_seconds(route, cost) + extra_seconds
    if remaining >= cost + reserve and agent.max_task_seconds - agent._elapsed() >= seconds:
        return True
    _status(agent, revision, checksum, "budget", f"{route.name} 未实测，剩余页数或时间不足。",
            device=route.device, route=route.name, pages=0, page_cost=cost, available=remaining, reserved=reserve)
    return False


async def assist(agent, *, tools=None, submission=False):
    """Run declared actions before the next model turn. Never submit or buy a review."""
    from ..tools.playtest import route_page_cost

    ctx, state = agent.ctx, agent.execution
    contract = ctx.state.get("acceptance") or {}
    devices = (contract.get("web_coverage") or {}).get("devices")
    if not devices or not _eligible(agent, submission=submission):
        return False
    scheduled = play_budget.enabled(ctx)
    if submission and not (scheduled and state.get("route_delivery_requested") and state.get("candidate_revision")):
        return False
    declared = has_free_walk(ctx)
    rule = requirement_rules.active(ctx.state)
    automatic = not declared and rule and requirement_rules.ready(ctx.state, rule)
    if not declared and not automatic and not any(p.get("device") == "desktop" and any(
            s.get("action") == "key" and s.get("selector") for s in (p.get("scenario") or {}).get("steps", ()))
            for p in ctx.state.get("playtests", {}).values()):
        return False
    scope = set(agent._call_scope())
    if not {"engine_validate", "engine_run", "play_game"} <= scope or declared and "read_file" not in scope:
        return False
    store, pid = ctx.services.storage, ctx.project_id
    revision = store.game_revision(pid, verify_content=True)
    checksum = contract_hash(contract)
    if revision == ctx.project.get("initial_scaffold_revision"):
        return False
    if submission:
        candidates = agent.result.diagnostics.get("candidates")
        if (state["candidate_revision"] != revision or not candidates or candidates[-1]["revision"] != revision
                or candidates[-1]["contract_hash"] != checksum or candidates[-1]["status"] != "checking"):
            return False
    if ctx.budget_phase == "repair":
        # The failed route always goes first, unchanged, through play_repair.
        repair = agent.result.diagnostics.get("play_repair") or {}
        if (repair.get("run_id") != ctx.run_id or repair.get("contract") != checksum
                or not any(p["revision"] == revision and p["status"] == "passed"
                           for p in repair.get("replays", ()))):
            return False

    def current():
        return (not agent._has_steering(interrupt_only=False)
                and contract_hash(ctx.state.get("acceptance") or {}) == checksum
                and store.game_revision(pid, verify_content=True) == revision)

    async def evidence():
        entries = list(_routes(ctx, revision))
        return await asyncio.to_thread(verified_attempts, store, pid, entries)

    _, reports, invalid = await evidence()
    if invalid or any(playtest_status(r) == "failed" for r in reports) or not current():
        return False
    plan_key = None
    origin = "plan"
    plans, comparison = {}, []
    try:
        if declared or (automatic and "read_file" in scope and _source_ready(agent, rule)):
            if declared:
                data = _input(agent, FILE)
                walk = Walk.model_validate_json(data)
                identity = hashlib.sha256(data).hexdigest()
            else:
                walk = Walk.model_validate(requirement_rules.walk_data(rule))
                identity = "goal:" + checksum
                origin = "requirement"
                agent.result.diagnostics.pop("rule_readiness", None)
            if not submission and ctx.budget_phase in (None, "build"):
                # A stylesheet edit must not buy another set of walkthroughs.
                plan_key = identity
            main, probes = walk.routes(devices)
            if origin == "requirement" and rule["kind"] == "turns":
                from .turn_play import probe_groups
                groups = probe_groups(rule, devices)
                # Run the optional comparison last. Boundary tests never count as strategies.
                comparison = groups.pop("optimum", None) or groups.pop("opening", [])
                probes = [r for group in groups.values() for r in group]
                if comparison and set(devices) == {"desktop", "mobile"}:
                    plans = {"main": main, **{k: v for k, v in groups.items() if k in {"alternative", "loss"}}}
                    plans["optimum" if "optimum" in rule["paths"] else "opening"] = comparison
                    probes.extend(comparison)
        elif "mobile" in devices and not _complete("mobile", reports):
            latest = next((r for r in reversed(reports) if r["device"] == "desktop"), None)
            if not latest or not (route := touch_route(latest)):
                if automatic and not latest and not reports:
                    agent.result.diagnostics["rule_readiness"] = dict(
                        revision=revision, contract=checksum, status="unverified", reason="source_or_permissions")
                return False
            main, probes = [PlayScenario.model_validate(latest["scenario"]), route], []
            origin = "keyboard"
        else:
            return False
        inferred = not probes
        if inferred:
            probes = _inferred_probes(rule, main)
        # A declared plan owns its inputs, but cannot replace independent user checks.
        # Only supplement fully specified controls already confirmed in the maker's files.
        supplement = []
        if (declared and rule and not rule["convention"] and requirement_rules.ready(ctx.state, rule)
                and _source_ready(agent, rule)):
            existing = {rule_evidence.route_key(r.model_dump()) for r in main + probes}
            supplement = [r for group in rule_evidence.required_routes(rule, devices).values()
                          for r in group if rule_evidence.route_key(r.model_dump()) not in existing]
    except (ValueError, OSError) as exc:
        reason = exc.errors(include_input=False, include_url=False)[0]["msg"] if isinstance(exc, ValidationError) else str(exc)
        _status(agent, revision, checksum, "invalid", f"双端试玩计划无法使用。{reason[:180]}。可直接用 play_game 实测。")
        return False

    policy = ctx.state["game_production"]
    coverage = None
    if (scheduled and rule and not rule["missing"]
            and (origin == "requirement" or declared and not rule["convention"])):
        coverage = play_budget.Coverage.for_rule(rule, devices, policy)
    if not coverage and (submission or any(not r["ok"] or not _on_time(r) for r in reports)):
        return False
    building = not submission and ctx.budget_phase in (None, "build")
    if coverage:
        plan = coverage.schedule(agent, reports, revision, checksum, tools, submission)
        if building and not plan["tokens"]["fits"] and current() and agent._advance_budget_phase():
            # Re-enter with the read-only verification scope and fresh tool permissions.
            agent._checkpoint()
            return True
    if plan_key and state.get("paired_builds", {}).get(plan_key, revision) != revision:
        return False
    reserve = sum(route_page_cost(r, policy) for r in main)
    before = len(state.get("free_attempts", ()))
    for route in main + supplement + probes:
        extra = route in probes or route in supplement
        key = rule_evidence.route_key(route.model_dump())
        matches = [r for r in reports if rule_evidence.route_key(r["scenario"]) == key]
        required = coverage and key in coverage.costs
        retry = None
        if required:
            if any(rule_evidence.confirmed(route, r) for r in matches):
                continue
            if matches:
                # Only an identical measurement retry can retire a late or incomplete capture.
                if not play_budget.retryable(matches):
                    continue
                retry = matches[0]["scenario"]
        elif submission:
            continue
        if extra:
            clean = [r for r in reports if playtest_status(r) == "passed" and _on_time(r)]
            if not (required and key in coverage.main) and not all(_complete(d, clean) for d in devices):
                break
            if matches and not required:
                continue
        elif not required and _complete(route.device, reports) and (origin != "requirement" or matches):
            continue
        args = retry or route.model_dump(exclude_none=True)
        if not current() or evaluate(ctx, "play_game", args).action != "allow":
            break
        cost = route_page_cost(route, policy)
        held, seconds = reserve if extra and not required else 0, 0
        if coverage:
            if building:
                held = max(held, coverage.fresh)
            elif not required:
                held = max(held, plan["needed"])
            if not required and (not plan["tokens"]["fits"] or plan["available"] < held + cost
                                 or extra and plan["needed"]):
                continue
            if building and plan["available"] < held + cost:
                if current() and state.get("play_reserve_notice") != [revision, checksum]:
                    state["play_reserve_notice"] = [revision, checksum]
                    note = (f"尚余 {plan['available']} 页，换版后双端必测共需 {coverage.fresh} 页。"
                            f"本版还缺 {plan['needed']} 页，验证或文字交稿时将按当前版本补测。")
                    ctx.emit("agent.budget", dict(kind="play_budget", phase="build", message=note))
                    feedback(agent, note)
                break
        if route in comparison:
            # Do not spend the last available page on just half of a comparison.
            played = {scenario_key(r["scenario"]) for r in reports}
            for other in comparison:
                if other != route and scenario_key(other.model_dump()) not in played:
                    pages = route_page_cost(other, policy)
                    held += pages
                    seconds += _route_seconds(other, pages)
        limits = (agent, route, revision, checksum, cost, held, seconds)
        if not _affordable(*limits):
            break
        if not await smoke(agent, revision):
            if current():
                _status(agent, revision, checksum, "engine", "工程检查未通过或未取得结果，暂停双端试玩。")
            break
        if not current() or not _affordable(*limits):
            break
        previous = set(ctx.state.get("playtests", {}))
        result = (await _call(agent, revision, "play_game", args, retry=True) if retry else
                  await _call(agent, revision, "play_game", args))
        if not current():
            break
        if not result:
            if len(state.get("free_attempts", ())) > before:
                _status(agent, revision, checksum, "unverified", f"{route.name} 未取得工具回执，请核对后补测。")
            break
        if plan_key:
            state.setdefault("paired_builds", {})[plan_key] = revision
        _, reports, invalid = await evidence()
        if not current():
            break
        observed = [r for r in reports if r["id"] not in previous and r["device"] == route.device]
        if invalid or len(observed) != 1:
            _status(agent, revision, checksum, "unverified", f"{route.name} 未取得可复核的报告，请补测。")
            break
        record = observed[0]
        status = playtest_status(record)
        if status == "passed" and not _on_time(record):
            status = "unverified"
        elif status == "passed" and required and not rule_evidence.confirmed(route, record):
            status = "unverified"
        elif status == "passed" and not extra and not _complete(route.device, reports):
            status = "incomplete"
        message = observed_failure(record) or dict(
            passed="路线断言通过", incomplete="缺少输入引起的玩法变化或对应实拍",
            failed="实测失败，请检查原报告", unverified="采集未验证，请按原路线补测")[status]
        source = origin + "+requirement" if route in supplement or extra and inferred else origin
        if status == "passed" and record.get("blocked_inputs"):
            message += "。受阻的入口仅确认不可操作，未派发这些触控"
        if plans:
            study = turn_comparison.measure(plans, reports, revision=revision, contract=checksum, run_id=ctx.run_id)
            agent.result.diagnostics["turn_search"] = study
            if status == "passed" and route in comparison:
                message += turn_comparison.message(study)
        _status(agent, revision, checksum, status, f"{route.name} {message}。报告 {record['id']}，仍需核对完整验收清单。",
                device=route.device, route=route.name, pages=record.get("browser_runs", 1), page_cost=cost,
                evidence_id=record["id"], source=source, retry=bool(retry),
                blocked_inputs=len(record.get("blocked_inputs") or ()),
                images=result.images if not extra or status == "failed" else ())
        if coverage:
            plan = coverage.schedule(agent, reports, revision, checksum, tools, submission)
        agent._checkpoint()
        if status != "passed":
            break
    if len(state.get("free_attempts", ())) == before:
        return False
    if current():
        agent._verification_checkpoint("paired_play")
    agent._checkpoint()
    return True
