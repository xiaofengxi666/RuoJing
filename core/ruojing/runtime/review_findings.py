"""Classify version-bound browser and engine evidence independently of delivery policy."""
from ..playtest_evidence import engine_status, gameplay_key, playtest_status
from ..playtesting import DEVICE_INPUTS, is_controlled_visual
from ..project_baselines import baseline_result_status, current_result, verified_replay
from ..visual import active_visual_issues


def independent_review(report):
    """A maker-directed crop or focus must not stand in for the runtime's full review."""
    latest = report.get("visual_review") or {}
    if latest.get("review_context", {}).get("independent"):
        return latest
    return next((r for r in reversed(report.get("visual_review_history", ()))
                 if r.get("review_context", {}).get("independent")), None)


def _input_details(report, index):
    steps = (report.get("scenario") or {}).get("steps", ())
    step = steps[index] if type(index) is int and 0 <= index < len(steps) else {}
    fields = ("action", "at_ms", "duration_ms", "hold")
    if step.get("action") == "key":
        fields += ("key",)
    elif step.get("action") in {"click", "touch"}:
        fields += ("selector", "selector_index") if step.get("selector") else ("x", "y")
        fields += ("end_x", "end_y", "button")
    data = {key: step[key] for key in fields if step.get(key) is not None and step[key] != []}
    timing = next((t for t in report.get("input_timing", ()) if t.get("step") == index), {})
    data.update({key: timing[key] for key in ("actual_ms", "late_ms") if key in timing})
    return data


def _assertion_detail(report, check):
    index = check.get("step")
    data = _input_details(report, index)
    action = data.get("action", "")
    target = data.get("key") or data.get("selector")
    if "x" in data and "y" in data:
        target = f'({data["x"]}, {data["y"]})'
    dispatch = f'，实际派发 {data["actual_ms"]}ms' if "actual_ms" in data else ""
    error = f'，{str(report["errors"][0])[:240]}' if report.get("errors") else ""
    return (f'{report["device"]} 第 {index} 步 {check.get("label", "")} {action} {target or ""}{dispatch}，'
            f'{check.get("path", "")} 断言未通过，实际 {str(check.get("actual"))[:120]}，'
            f'预期 {check.get("operator")} {str(check.get("value"))[:120]}{error}')


def observed_failure(report):
    """Keep browser faults and late samples separate from reproducible game failures."""
    if (playtest_status(report) != "failed" or is_controlled_visual(report)
            or report.get("standalone") or report.get("entry") != "index.html"):
        return ""
    for check in report["checks"]:
        if not check.get("passed"):
            return _assertion_detail(report, check)
    if report.get("errors"):
        return f'{report["device"]} {str(report["errors"][0])[:360]}'
    return ""


def reviewable_failures(report):
    """Only an actual, captured input assertion can be corroborated by a reviewed frame."""
    if (report.get("errors") or not observed_failure(report) or report.get("evidence_scope")
            or report.get("blocked_requests") or report.get("nonfinite_state")):
        return {}
    actions = DEVICE_INPUTS[report["device"]].intersection(report.get("input_actions", ()))
    inputs = {step["index"] for step in report.get("steps", ())
              if step["action"]["action"] in actions and not step.get("blocked_input") and step.get("observation")}
    failed = {check["step"] for check in report["checks"] if not check.get("passed")
              and check.get("step") in inputs and check.get("source") in {"state", "text", "event"}}
    return {s["file"]: s["step_index"] for s in report["screenshots"] if s.get("step_index") in failed}


PRIORITY = {"P0": 0, "P1": 1, "unverified": 2, "P2": 3}


class Findings:
    def __init__(self):
        self.items = {}

    def add(self, area, level, detail, evidence="", *, scope=None, assertion=None):
        # A shared assertion is a checked link, never inferred from similar prose.
        key = (scope, "assertion", assertion) if assertion is not None else (scope, area, " ".join(detail.split()))
        item = self.items.setdefault(key, dict(area=area, level=level, detail=detail, evidence=[]))
        if area != item["area"]:
            areas = item.setdefault("areas", [item["area"]])
            if area not in areas:
                areas.append(area)
            if area == "visual":
                item["corroboration"] = detail
        if PRIORITY[level] < PRIORITY[item["level"]]:
            item["level"] = level
        if evidence and evidence not in item["evidence"]:
            item["evidence"].append(evidence)
        return item

    def ordered(self):
        return sorted(self.items.values(), key=lambda item: PRIORITY[item["level"]])

    def criterion(self, areas):
        defects = [item for item in self.ordered() if item["level"] != "P2"
                   and areas.intersection(item.get("areas", [item["area"]]))]
        if any(item["level"] != "unverified" for item in defects):
            return "failed", defects
        return ("unverified" if defects else "passed"), defects

    def increment_criterion(self, identity, plan):
        """Use the same grouping at checkpoint and publication."""
        areas = {identity}
        if identity == "target":
            areas.add("baseline")
            if not plan.get("require_visual"):
                areas.add("visual")
        return self.criterion(areas)


def _scope(report):
    return (report.get("run_id"), report.get("revision"), report.get("contract_hash"),
            report["device"], gameplay_key(report))


def _assertion_findings(findings, report, area, prefix=""):
    links = {}
    if playtest_status(report) != "failed":
        return links
    scope = _scope(report)
    for check in report["checks"]:
        index = check.get("step")
        if check.get("passed") or type(index) is not int:
            continue
        links[index] = (index, check.get("source"), check.get("path"), check.get("operator"),
                        repr(check.get("value")), repr(check.get("actual")))
        # An explicitly bound undo failure must not invalidate a separate clean restart.
        bound = "undo" if area == "target" and check.get("criterion_id") == "undo" else area
        item = findings.add(bound, "P0", prefix + _assertion_detail(report, check), report["id"],
                            scope=scope, assertion=links[index])
        action = _input_details(report, index)
        item.update(step=index, device=report["device"], path=check.get("path"),
                    expected=check.get("value"), actual=check.get("actual"))
        item.setdefault("input", action)
        item.setdefault("inputs", {})[report["id"]] = action
    return links


def _report_findings(findings, report, require_visual):
    scope = _scope(report)
    failures = reviewable_failures(report)
    links = {}
    if playtest_status(report) != "passed":
        links = _assertion_findings(findings, report, "target")
        if not links:
            detail = observed_failure(report) or f'{report["device"]} 试玩未通过，{report["name"]}'
            if playtest_status(report) == "unverified":
                detail = f'{report["device"]} {report["name"]} 取证未完成，' + (
                    str(report["errors"][0])[:240] if report.get("errors") else "输入派发超出时序容差，请原路线补测")
            findings.add("target", "P0" if playtest_status(report) == "failed" else "unverified",
                         detail, report["id"], scope=scope)
    review = report.get("visual_review") or {}
    independent = independent_review(report)
    for issue in active_visual_issues(review):
        frame = issue.get("frame", "")
        defect = issue.get("kind") == "defect" and frame
        level = {"blocker": "P0", "major": "P1"}.get(issue.get("severity"), "P2") if defect else "P2"
        origin = issue.get("origin") or {}
        step = issue.get("corroborates_step")
        linked = (level != "P2" and type(step) is int and failures.get(frame) == step
                  and independent is review and review.get("id") and issue.get("review_id") == review["id"]
                  and origin.get("evidence_id") == report["id"] and origin.get("step_index") == step
                  and origin.get("frame") == frame and any(s["file"] == frame and s.get("sha256", "") == origin.get("sha256")
                                                         for s in report["screenshots"])
                  and all(origin.get(k) == report.get(k) for k in ("revision", "contract_hash", "device"))
                  and gameplay_key(origin) == scope[-1])
        findings.add("visual", level, issue["detail"][:360], f'{report["id"]}/{frame}',
                     scope=scope if linked else (scope, origin.get("step_index"), frame),
                     assertion=links[step] if linked else None)
    for issue in review.get("issues", ()):
        if isinstance(issue, dict) and issue.get("kind") == "suggestion" and issue.get("status", "open") == "open":
            findings.add("visual", "P2", issue["detail"][:360], f'{report["id"]}/{issue.get("frame", "")}',
                         scope=(scope, "suggestion", issue.get("frame")))
    if require_visual and independent:
        assessment = next((a for a in independent.get("assessments", ()) if a["criterion_id"] == "visual"), {})
        if assessment.get("status") != "passed":
            findings.add("visual", "P1" if assessment.get("status") == "failed" else "unverified",
                         assessment.get("detail") or "未报告指定视觉项结论", report["id"], scope=scope)


def baseline_findings(run, revision, *, storage=None, findings=None):
    """Keep confirmed regression and missing evidence separate even in a mixed replay."""
    if findings is None:
        findings = Findings()
    for baseline in run.get("project_baselines", ()):
        result = current_result(run, baseline, revision)
        status = baseline_result_status(baseline, result)
        if status == "passed":
            continue
        route = baseline["scenario"]
        prefix = f'项目回归 {route["name"]}（{route["device"]}）：'
        if status == "failed" and storage:
            replay = verified_replay(storage, run, baseline, revision)
            if replay and _assertion_findings(findings, replay, "baseline", prefix):
                continue
        detail = prefix + (result.get("detail") or "尚无本版重放证据")
        findings.add("baseline", "P0" if status == "failed" else "unverified", detail[:480],
                     result.get("evidence_id") or baseline["id"], scope=baseline["id"])
    return findings.ordered()


def collect_findings(checks, reports, invalid, revision, *, require_visual=False, run=None, storage=None):
    """Merge corroborating evidence. Preserve blocking facts over style preferences."""
    findings = Findings()
    add = findings.add
    for action in ("validate", "run"):
        check = checks.get(action, {})
        if check.get("revision") != revision:
            add(action, "unverified", f"缺少当前版 engine_{action} 记录")
        elif not check.get("ok"):
            unknown = engine_status(action, check) == "unverified"
            message = str(check.get("log") or check.get("error_code") or "检查未通过")[:400]
            add(action, "unverified" if unknown else "P0", f"engine_{action} {message}", "engine_" + action)
    for detail in invalid:
        add("target", "unverified", detail)
    for report in reports:
        if report.get("revision") == revision:
            _report_findings(findings, report, require_visual)
    if run and "baseline_results" in run:
        baseline_findings(run, revision, storage=storage, findings=findings)
    return findings
