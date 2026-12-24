"""Resolve gameplay attempts without changing the identity of archived captures."""
import re

from .playtesting import scenario_key

LATE_MS = 150
_BROWSER_FAULT = re.compile(
    r"(?:[A-Za-z]+\.[A-Za-z]+：)?(?:试玩浏览器连接中断(?:（.*）)?|浏览器操作超时)"
    r"|试玩超时|试玩浏览器启动失败（(?:退出码 -?\d+|等待调试端口超时)）；浏览器：.*", re.S)


def engine_status(action, check):
    """A browser/tool failure supplies no verdict on the page under test."""
    if check.get("ok") is True:
        return "passed"
    if check.get("ok") is not False or check.get("error_code") in {
        "BROWSER_MISSING", "NOT_CONFIGURED", "TIMEOUT", "PERMISSION_DENIED",
    }:
        return "unverified"
    if action == "run" and check.get("error_code") not in {"RUNTIME_CHECK_FAILED", "EXECUTION_FAILED"} and not str(
            check.get("log") or "").strip().casefold().startswith(
            ("页面运行检查失败", "runtime crash", "runtime error")):
        return "unverified"
    return "failed"


def gameplay_key(row):
    scenario = dict(row.get("scenario") or {})
    if not scenario:
        scenario["legacy_name"] = row.get("name")
    scenario.pop("name", None)
    scenario["device"] = row.get("device") or scenario.get("device")
    if "steps" in scenario:
        scenario["steps"] = [{k: v for k, v in s.items() if k not in {"capture", "burst"}}
                             for s in scenario["steps"]]
    return scenario_key(scenario)


def _late_at(row, step):
    return type(step) is int and any(t.get("step") == step and type(t.get("late_ms")) in (int, float)
                                      and t["late_ms"] >= LATE_MS for t in row.get("input_timing", ()))


def timing_confirmed(report):
    """A timed play and its capture must both have dispatched the requested inputs on time."""
    scenario = report.get("scenario") or {}
    expected = {i: s["at_ms"] for i, s in enumerate(scenario.get("steps", ())) if s.get("at_ms") is not None}
    if not any(expected.values()):
        return True
    capture = report.get("capture_trial") or {}
    if capture.get("aligned") is not True or capture.get("blocked") or capture.get("errors"):
        return False
    for trial in (report, capture):
        times = trial.get("input_timing") or ()
        if len(times) != len(expected):
            return False
        for (step, target), sample in zip(expected.items(), times):
            actual, late = sample.get("actual_ms"), sample.get("late_ms")
            if (type(sample.get("step")) is not int or sample["step"] != step
                    or type(sample.get("target_ms")) is not int or sample["target_ms"] != target
                    or type(actual) not in (int, float) or type(late) not in (int, float)
                    or actual - target != late or not 0 <= late < LATE_MS):
                return False
    return True


def failure_kind(row):
    if row.get("ok"):
        # A matching score on two pages does not mean the inputs hit the intended window.
        # A missing capture on a paired run must remain eligible for an exact retry.
        paired = "capture_trial" in row or (row.get("browser_runs", 1) > 1 and not row.get("evidence_scope"))
        return "late" if paired and not timing_confirmed(row) else None
    if any(row.get(key) for key in ("blocked_inputs", "blocked_requests", "nonfinite_state")):
        return "gameplay"
    failures = [c for c in row.get("checks", ()) if not c.get("passed")]
    errors = row.get("errors") or []
    if errors:
        if not failures and all(_BROWSER_FAULT.fullmatch(e) for e in errors):
            return "browser"
        capture = row.get("capture_trial") or {}
        if (not failures and len(errors) == 1 and errors[0].startswith("定时玩法与截图复测结果不一致")
                and not capture.get("blocked")):
            if (capture.get("matching_prefix") and capture.get("errors")
                    and all(_BROWSER_FAULT.fullmatch(e) for e in capture["errors"])):
                return "browser"
            if not capture.get("errors") and (capture.get("contact_mismatch") or _late_at(capture, capture.get("first_difference"))):
                return "capture"
        return "gameplay"
    if failures and not any(c.get("source") == "self_test" for c in failures):
        first = failures[0].get("step")
        if _late_at(row, first):
            return "late"
    return "gameplay"


def playtest_status(row):
    if row.get("ok") is True and not failure_kind(row):
        return "passed"
    return "failed" if row.get("ok") is False and failure_kind(row) == "gameplay" else "unverified"


def _replaces(previous, current):
    cause = failure_kind(previous)
    if cause not in {"late", "browser", "capture"} or not current.get("ok") or not current.get("screenshots"):
        return False
    if any(current.get(k) for k in ("errors", "blocked_inputs", "blocked_requests", "nonfinite_state")):
        return False
    if any(not check.get("passed") for check in current.get("checks", ())):
        return False
    expected = {i: step["at_ms"] for i, step in enumerate((current.get("scenario") or {}).get("steps", ()))
                if step.get("at_ms") is not None}
    if cause in {"late", "capture"} and not expected:
        return False
    if previous.get("capture_trial") and not (current.get("capture_trial") or {}).get("aligned"):
        return False
    if any(expected.values()):
        return timing_confirmed(current)
    for trial in (current, current.get("capture_trial")):
        if trial is None:
            continue
        times = trial.get("input_timing", ())
        if (not trial.get("aligned", True) or len(times) != len(expected)
                or any(type(t.get("late_ms")) not in (int, float) or not 0 <= t["late_ms"] < LATE_MS for t in times)
                or {t.get("step"): t.get("target_ms") for t in times} != expected):
            return False
    return True


def effective_attempts(rows):
    """Only a later, clean replay can retire an instrumentation failure.

    Never drop ordinary failures, original evidence on disk, or distinct sets
    of frames from successful routes. Newest first is only for finding retries.
    """
    passed = {}
    kept = []
    for row in reversed(list(rows)):
        key = (row.get("run_id"), row.get("revision"), row.get("contract_hash"), gameplay_key(row))
        if playtest_status(row) == "passed":
            passed.setdefault(key, row)
        elif key in passed and _replaces(row, passed[key]):
            continue
        kept.append(row)
    return kept[::-1]


def verified_attempts(storage, pid, entries):
    """Return the matching summaries and originals after checking the archived bytes.

    A lost frame on a successful route can be replaced by an exact new recording.
    Failed checks and visual findings cannot be erased by losing their files.
    """
    from .tools.playtest import verify_playtest_files

    reports, problems, replacements = [], [], set()
    for entry in reversed(list(entries)):
        key = None
        try:
            key = (entry.get("run_id"), entry.get("revision"), entry.get("contract_hash"),
                   entry.get("device"), scenario_key(entry["scenario"]))
            report = verify_playtest_files(storage, pid, entry)
        except (KeyError, OSError, TypeError, ValueError) as error:
            if (key in replacements and entry.get("ok") is True and not entry.get("visual_review")
                    and not entry.get("errors") and all(c.get("passed") for c in entry.get("checks", ()))):
                continue
            problems.append(f"{entry.get('device', '')} 试玩证据失效：{error}")
            continue
        if playtest_status(report) == "passed" and report.get("screenshots"):
            replacements.add(key)
        reports.append((entry, report))
    originals = effective_attempts(report for _, report in reversed(reports))
    remaining = {id(row) for row in originals}
    return [row for row, report in reversed(reports) if id(report) in remaining], originals, problems[::-1]
