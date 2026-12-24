"""Rebuild mandatory checks from the frozen goal and match verified browser evidence."""
from ..playtest_evidence import playtest_status, timing_confirmed
from ..playtesting import expectation_holds, scenario_key
from . import requirement_rules
from .review_findings import observed_failure


def route_key(scenario):
    """Labels and automatic frame selection may differ. Keep the inputs, seed and assertions."""
    steps = []
    for source in scenario["steps"]:
        step = {k: v for k, v in source.items() if k not in {"label", "capture", "burst"}}
        if expect := step.get("expect"):
            step["expect"] = {k: v for k, v in expect.items() if k not in {"area", "criterion_id", "check_id"}}
        steps.append(step)
    return scenario_key({**scenario, "name": "", "steps": steps})


def required_routes(rule, devices):
    from .paired_play import Walk
    from .turn_play import probe_groups

    main, window = Walk.model_validate(requirement_rules.walk_data(rule)).routes(devices)
    groups = {"main": main}
    if window:
        groups["window"] = window
    if rule["kind"] == "turns":
        # Strategy comparisons are exploratory. Resource bounds, undo, locks and losing are testable rules.
        groups.update((name, routes) for name, routes in probe_groups(rule, devices).items()
                      if name not in {"optimum", "opening", "alternative"})
    return groups


def confirmed(route, report):
    env = report.get("capture_environment") or {}
    steps = report.get("steps") or ()
    if (report.get("device") != route.device or route_key(report["scenario"]) != route_key(route.model_dump())
            or playtest_status(report) != "passed"
            or not timing_confirmed(report) or not report.get("evaluated")
            or not report.get("screenshots") or not report.get("report_url") or len(steps) != len(route.steps)
            or env.get("seed") != route.seed or env.get("touch_emulation_enabled") is not (route.device == "mobile")
            or any(report.get(k) for k in ("evidence_scope", "errors", "blocked_requests", "nonfinite_state"))):
        return False
    checks = {c.get("step"): c for c in report.get("checks", ()) if c.get("source") == "state"}
    inputs = []
    for i, (planned, step) in enumerate(zip(route.steps, steps)):
        if step.get("index") != i or step.get("action") != report["scenario"]["steps"][i]:
            return False
        if step.get("blocked_input"):
            if not planned.allow_blocked:
                return False
        elif planned.action in {"key", "touch"}:
            inputs.append(planned.action)
        if expect := planned.expect:
            check = checks.get(i, {})
            observation = step.get("observation") or {}
            state = observation.get("state")
            if (not check.get("passed") or check.get("path") != expect.path or check.get("operator") != expect.operator
                    or not isinstance(state, dict) or observation.get("stateError") or observation.get("nonfinite")
                    or not expectation_holds("equals", state.get(expect.path), check.get("actual"), None)
                    or not expectation_holds(expect.operator, expect.value, check["actual"], check.get("previous"),
                                              tolerance=expect.tolerance)):
                return False
    return inputs == report.get("input_actions")


def results(state, reports, revision):
    """Only consume originals from verified_attempts, never a maker's claims or the scheduling log."""
    rule = requirement_rules.active(state)
    if not rule or rule["missing"]:
        return []
    devices = state["acceptance"]["web_coverage"]["devices"]
    groups = required_routes(rule, devices)
    indexed = {}
    retired = set(state.get("retired_playtests", ()))
    for report in reports:
        if (report.get("revision") == revision and report.get("contract_hash") == rule["contract"]
                and report.get("id") not in retired and report.get("device") == report["scenario"].get("device")
                and report.get("run_id") == state["id"] and not report.get("evidence_scope")):
            indexed.setdefault(route_key(report["scenario"]), []).append(report)
    # The standard buttons are optional when the user did not specify controls.
    if rule["convention"] and not any(route_key(r.model_dump()) in indexed for r in groups["main"]):
        return []

    rows = []
    for name, routes in groups.items():
        for route in routes:
            matches = indexed.get(route_key(route.model_dump()), ())
            failed = next((r for r in matches if playtest_status(r) == "failed"), None)
            passed = next((r for r in matches if confirmed(route, r)), None)
            evidence = failed or passed
            status = "failed" if failed else "passed" if passed else "unverified"
            detail = route.name
            if failed:
                detail += " " + (observed_failure(failed) or "实测不符合需求")
            elif not passed:
                reason = "时序未确认" if any(not timing_confirmed(r) for r in matches) else "缺少有效证据"
                detail += f" {reason}，请按原操作与断言补测"
            rows.append(dict(id=f"rule_{name}_{route.device}", method="playtest", required=True,
                             device=route.device, description=route.name, revision=revision, status=status,
                             detail=detail, evidence=[evidence["report_url"]] if evidence else []))
    return rows


def verify_saved(run, reports, revision, saved):
    """Recheck the route-to-report links stored with a delivery, including optional control adoption."""
    rows = results(run, reports, revision)
    expected = {row["id"]: row["evidence"] for row in rows if row["status"] == "passed"}
    recorded = {row["id"]: row.get("evidence") for row in saved
                if row.get("revision") == revision and row.get("status") == "passed"}
    if not recorded or len(recorded) != len(saved) or len(expected) != len(rows) or recorded != expected:
        raise ValueError("玩法规则与原始报告不一致")
