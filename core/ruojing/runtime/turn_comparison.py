"""Match strategic comparisons only to verified, identical Web scenarios on the current revision."""
from ..playtesting import expectation_holds, scenario_key


def _outcome(route, report):
    """Read the settlement before restart, from the actual browser observation."""
    environment = report.get("capture_environment") or {}
    steps, checks = report.get("steps") or (), report.get("checks") or ()
    inputs = [s.action for s in route.steps if s.action in {"touch", "key"}]
    scenario = report.get("scenario") or {}
    if (not report.get("ok") or not report.get("evaluated") or not report.get("id") or not report.get("screenshots")
            or report.get("input_actions") != inputs or environment.get("seed") != route.seed
            or environment.get("touch_emulation_enabled") is not (route.device == "mobile")
            or not all(environment.get(k) for k in ("width", "height", "device_scale_factor"))
            or any(report.get(k) for k in ("errors", "blocked_inputs", "blocked_requests", "nonfinite_state",
                                          "evidence_scope", "early_ending", "control_settle_timeouts"))
            or len(steps) != len(route.steps) or len(checks) != len(steps)
            or len(scenario.get("steps") or ()) != len(steps)):
        return None
    score = settled = None
    for i, (planned, check, step) in enumerate(zip(route.steps, checks, steps, strict=True)):
        expect = planned.expect
        if (not isinstance(check, dict) or not isinstance(step, dict) or step.get("index") != i
                or step.get("action") != scenario["steps"][i]):
            return None
        observation = step.get("observation") or {}
        state = observation.get("state")
        if (not expect or expect.operator != "equals" or not check.get("passed")
                or check.get("step") != i or check.get("path") != expect.path
                or observation.get("stateError") or observation.get("nonfinite") or not isinstance(state, dict)
                or not expectation_holds("equals", expect.value, check.get("actual"), None)
                or not expectation_holds("equals", expect.value, state.get(expect.path), None)):
            return None
        if expect.path == "score":
            score = check["actual"]
        if expect.path == "phase" and expect.value == "done":
            if type(score) not in (int, float) or not expectation_holds("equals", score, state.get("score"), None):
                return None
            settled = score
    if settled is not None:
        return dict(evidence_id=report["id"], score=settled, seed=route.seed,
                    viewport=[environment[k] for k in ("width", "height", "device_scale_factor")])


def measure(plans, reports, *, revision, contract, run_id):
    """Each observation is per device. A single passing route cannot establish a comparison."""
    from ..tools.playtest import autonomous_captures

    result = dict(revision=revision, contract=contract, run_id=run_id, status="unverified", observations={})
    saved = {(r["device"], scenario_key(r["scenario"])): r for r in reports
             if r.get("revision") == revision and r.get("run_id") == run_id and r.get("contract_hash") == contract
             and r.get("device") and isinstance(r.get("scenario"), dict)}
    complete = {}
    for name, routes in plans.items():
        pair = result["observations"][name] = {}
        for route in routes:
            report = saved.get((route.device, scenario_key(autonomous_captures(route).model_dump())))
            if report and (outcome := _outcome(route, report)):
                pair[route.device] = outcome
        if set(pair) == {"desktop", "mobile"} and pair["desktop"]["score"] == pair["mobile"]["score"]:
            complete[name] = pair["desktop"]["score"]
    if complete.keys() == plans.keys() and len(complete) >= 2:
        all_rows = [row for pair in result["observations"].values() for row in pair.values()]
        if (len({row["evidence_id"] for row in all_rows}) != len(all_rows)
                or len({row["seed"] for row in all_rows}) != 1):
            return result
        for device in ("desktop", "mobile"):
            rows = [pair[device] for pair in result["observations"].values()]
            if len({tuple(row["viewport"]) for row in rows}) != 1:
                return result
        result.update(status="observed", scores=complete)
    return result


def message(result):
    if result["status"] != "observed":
        return ""
    names = {"main": "主路线", "opening": "另一首步的优选路线", "alternative": "交替路线",
             "optimum": "搜索到的最高分路线", "loss": "未达标路线"}
    detail = "，".join(f"{names[k]} {v:g}" for k, v in result["scores"].items())
    return f"。同版键盘与模拟触控结算一致，{detail}。仅这些路线已实测，玩法取舍由主创判断"
