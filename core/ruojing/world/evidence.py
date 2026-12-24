"""Select bounded, revision-matched browser observations, never delivery verdicts."""
import json
import re
from hashlib import sha256

from ..acceptance import contract_hash
from ..delivery import delivery_snapshot
from ..playtest_branches import branch_receipt_path, recheck_branch_pair
from ..playtesting import PlayScenario, is_controlled_visual, scenario_key
from ..run_status import TERMINAL
from ..storage import _write_json, safe_join
from ..web_artifact import DSL_ENTRY
from .state import read_state

MAX_ROUTES = 12
MAX_DIAGNOSTICS = 4
MAX_DIAGNOSTIC_RECEIPTS = 24
INVALID_RECORD = (KeyError, TypeError, ValueError, OSError, AttributeError)


def state_fields(observation, required=()):
    return read_state(observation, required).fields


def world_input(action):
    kind = action["action"]
    held = action.get("hold", [])
    if kind == "wait" and held:
        return "hold:" + "+".join(held), "按住 " + "+".join(held)
    if kind == "key":
        code = "+".join([*held, action["key"]])
        return "key:" + code, "按键 " + code
    if kind not in {"click", "touch"}:
        return None
    target = action.get("selector") or f'({action.get("x", 0):g}, {action.get("y", 0):g})'
    if action.get("selector_index") is not None:
        target += f'[{action["selector_index"]}]'
    if action.get("end_x") is not None and action.get("end_y") is not None:
        target += f' → ({action["end_x"]:g}, {action["end_y"]:g})'
    verb = "触控" if kind == "touch" else "右键" if action.get("button") == "right" else "点击"
    title = "+".join([*held, f"{verb} {target}"])
    return kind + ":" + sha256(title.encode()).hexdigest()[:20], title


def diagnostic_prefix(report):
    """Only inspect the contiguous, actually executed part of a failed scenario."""
    initial = report.get("initial") or {}
    if (not initial or initial.get("stateError") or initial.get("nonfinite")
            or report.get("blocked_requests") or report.get("blocked_inputs") or report.get("nonfinite_state")
            or report.get("visual_setup") or report.get("standalone") or not report.get("input_actions")):
        return []
    rows = []
    plan = (report.get("scenario") or {}).get("steps", [])
    for index, (step, action) in enumerate(zip(report.get("steps", ()), plan)):
        obs = step.get("observation") or {}
        if (step.get("index", index) != index or step.get("action") != action or step.get("error")
                or step.get("reloaded") or not obs or obs.get("stateError") or obs.get("nonfinite")
                or action.get("allow_blocked")):
            break
        rows.append(step)
    return rows


def read_world_report(store, pid, revision, receipt, *, preview=False, summary=False):
    from ..tools.playtest import verified_playtest_report, verify_playtest_files

    identity = receipt["id"]
    if not re.fullmatch(r"pt_[a-f0-9]{32}", identity):
        raise ValueError("缺少有效的试玩编号")
    if summary:
        report = verify_playtest_files(store, pid, receipt)
    else:
        report = verified_playtest_report(store, pid, identity, receipt["report_sha"], allow_preview=preview)
    if (report["revision"] != revision or report["ok"] is not True or is_controlled_visual(report)
            or report.get("evidence_scope") != ("choice_preview" if preview else None)
            or report["report_url"] != f"/files/{pid}/runtime/playtests/{identity}/report.json"
            or report["scenario"].get("entry", "index.html") not in ("index.html", DSL_ENTRY)
            or report["scenario"].get("standalone") or report.get("blocked_inputs") or report.get("blocked_requests")
            or not report.get("input_actions") or not report.get("initial") or not report.get("screenshots")
            or not 0 < len(report["steps"]) == len(report["scenario"]["steps"]) <= 64
            or any(not row.get("observation") for row in report["steps"])):
        raise ValueError("需要当前工程完整、未受控的实际输入记录")
    return report


def _delivery_entries(store, pid, revision):
    if (store.run_index.latest_delivery(pid) or {}).get("status") not in TERMINAL:
        return []
    delivery, run = delivery_snapshot(store, pid, revision=revision)
    if not run or delivery["state"] == "stale" or delivery["checked_revision"] != revision:
        return []
    if run.get("tuning_review"):
        if not delivery["accepted"] or (run.get("tuning_publication") or {}).get("sync") != "completed":
            return []
        from ..runtime.tuning_integration import verified_reports
        return verified_reports(store, run, revision)[:MAX_ROUTES]
    tasks = {task["id"]: task for task in run.get("tasks", []) if not task.get("superseded")}
    experience = tasks.get(run.get("final_playtest_id"), {}).get("experience") or {}
    entries = experience.get("evidence") or tasks.get(run.get("final_qa_id"), {}).get("playtests", [])
    checksum = contract_hash(run["acceptance"]) if run.get("acceptance") else None
    return [item for item in entries if item.get("run_id") == run["id"] and item.get("revision") == revision
            and item.get("contract_hash") == checksum and item.get("ok") and not is_controlled_visual(item)][:4]


def recorded_report(store, pid, baseline):
    """Verify the original pinned recording, even when used as a historical comparator."""
    receipt = dict(id=baseline["evidence_id"], report_sha=baseline["report_sha"])
    original = read_world_report(store, pid, baseline["source_revision"], receipt)
    if scenario_key(original["scenario"]) != scenario_key(baseline["scenario"]):
        raise ValueError("录制的场景已变化")
    return original


def _diagnostic_path(store, pid):
    return safe_join(store.project_dir(pid), "runtime/world-playtests.json")


def _diagnostics(path):
    try:
        entries = json.loads(path.read_bytes())
    except FileNotFoundError:
        return []
    if not isinstance(entries, list):
        raise ValueError("普通试玩索引格式无效")
    return [row for row in entries[:MAX_DIAGNOSTIC_RECEIPTS] if isinstance(row, dict)]


def remember_playtest(store, pid, entry, *, previous_sha=None):
    """Index receipts issued by ordinary play only. Never discover reports by scanning files."""
    scenario = entry.get("scenario") or {}
    if (entry.get("ok") is not True or not entry.get("input_actions") or not entry.get("screenshots")
            or entry.get("errors") or entry.get("blocked_inputs") or entry.get("blocked_requests")
            or entry.get("nonfinite_state") or entry.get("evidence_scope") or entry.get("preview_source")
            or is_controlled_visual(entry) or scenario.get("standalone")
            or scenario.get("entry", "index.html") not in ("index.html", DSL_ENTRY)):
        return
    try:
        receipt = {key: entry[key] for key in ("id", "revision", "report_sha")}
        path = _diagnostic_path(store, pid)
        with store._lock:
            try:
                entries = _diagnostics(path)
            except ValueError:
                entries = []
            # A visual review rewrites a report. Only refresh an already registered receipt.
            if previous_sha is not None and not any(row.get("id") == entry["id"] and row.get("report_sha") == previous_sha
                                                    for row in entries):
                return
            rows = [receipt, *(row for row in entries if row.get("id") != entry["id"])]
            _write_json(path, rows[:MAX_DIAGNOSTIC_RECEIPTS])
    except INVALID_RECORD:
        # A failed optional index write must not invalidate a completed browser run.
        return


def _check_diagnostic(report):
    scenario = PlayScenario.model_validate(report["scenario"])
    if (report.get("errors") or report.get("nonfinite_state") or report.get("preview_source")
            or report.get("standalone") or report.get("visual_setup") or report.get("control_settle_timeouts")
            or report.get("entry") != scenario.entry and not (scenario.entry == DSL_ENTRY and report.get("entry") == "index.html")
            or scenario.device != report["device"] or scenario.name != report["name"]
            or any(check.get("passed") is not True for check in report["checks"])):
        raise ValueError("普通试玩结果不完整")
    actual = [row["action"] for row in report["steps"]]
    if scenario_key({"steps": actual}) != scenario_key({"steps": scenario.model_dump()["steps"]}):
        raise ValueError("普通试玩操作与计划不符")
    inputs = []
    for index, (step, row) in enumerate(zip(scenario.steps, report["steps"], strict=True)):
        if row.get("index") != index or row.get("error") or row.get("blocked_input"):
            raise ValueError("普通试玩操作与计划不符")
        if step.action in {"click", "key", "touch"}:
            inputs.append(step.action)
        elif step.hold:
            inputs.append("key")
    if inputs != report["input_actions"]:
        raise ValueError("普通试玩输入记录不一致")


def world_reports(store, pid, revision, baselines, warnings, task_entries=(), *, include_preview=True,
                  include_diagnostics=False):
    reports = {}
    if include_preview:
        _add_preview(store, pid, revision, reports, warnings)

    def add(source, entry, baseline=None):
        try:
            if entry["id"] in reports:
                return
            if len(reports) >= MAX_ROUTES:
                if "已达到路线采样上限。" not in warnings:
                    warnings.append("已达到路线采样上限。")
                return
            report = read_world_report(store, pid, revision, entry, summary=source not in {"recorded", "diagnostic"})
            if source == "diagnostic":
                _check_diagnostic(report)
            if baseline and scenario_key(report["scenario"]) != scenario_key(baseline["scenario"]):
                raise ValueError("路线已改变")
            reports[entry["id"]] = (source, report)
        except INVALID_RECORD:
            warnings.append("部分试玩原件无法核对或输入不完整，已排除。")

    for entry in list(task_entries)[-3:]:
        if entry.get("revision") == revision and entry.get("ok") and not is_controlled_visual(entry):
            add("task", entry)
    _add_saved_reports(store, pid, revision, baselines, warnings, add)
    if include_diagnostics and len(reports) < MAX_ROUTES:
        try:
            entries = _diagnostics(_diagnostic_path(store, pid))
        except INVALID_RECORD:
            warnings.append("普通试玩索引无法核对，已跳过。")
        else:
            limit = min(MAX_ROUTES, len(reports) + MAX_DIAGNOSTICS)
            for entry in entries:
                if entry.get("revision") == revision:
                    add("diagnostic", entry)
                if len(reports) >= limit:
                    break
    return list(reports.values())


def _add_preview(store, pid, revision, reports, warnings):
    try:
        pair = json.loads(branch_receipt_path(store, pid).read_bytes())
        if pair["revision"] != revision:
            warnings.append("最近的时光机预演属于旧版本，未纳入。")
        elif pair["status"] not in {"changed", "matched"}:
            warnings.append("最近的时光机预演未能可靠对照，未纳入。")
        else:
            original, alternate = pair["routes"]
            verified = [read_world_report(store, pid, revision, item, preview=True) for item in (original, alternate)]
            fork_index, first_difference = recheck_branch_pair(*verified)
            for report in verified:
                report["fork_index"] = fork_index
                report["first_difference"] = first_difference
                reports[report["id"]] = ("preview", report)
    except FileNotFoundError:
        if branch_receipt_path(store, pid).exists():
            warnings.append("时光机预演原件不完整，两条路线均未纳入。")
    except INVALID_RECORD:
        warnings.append("时光机预演原件无法核对，两条路线均未纳入。")


def _add_saved_reports(store, pid, revision, baselines, warnings, add):
    try:
        regression = json.loads(store.baselines.replay_path(pid).read_bytes())
        if regression["revision"] == revision:
            by_id = {item["id"]: item for item in baselines}
            for result in regression["results"]:
                baseline = by_id.get(result["baseline_id"])
                if baseline and result["baseline_revision"] == baseline["revision"] and result["status"] == "passed":
                    add("regression", result["evidence"], baseline)
        else:
            warnings.append("最近的回归属于旧版本，只保留当前基线要求。")
    except FileNotFoundError:
        pass
    except INVALID_RECORD:
        warnings.append("最近的回归记录无法核对。")
    try:
        for entry in _delivery_entries(store, pid, revision):
            add("delivery", entry)
    except INVALID_RECORD:
        warnings.append("最近的交付记录无法核对。")
    for baseline in baselines:
        if (baseline.get("source") == "recorded" and baseline.get("source_revision") == revision
                and baseline.get("report_sha")):
            add("recorded", dict(id=baseline["evidence_id"], report_sha=baseline["report_sha"]), baseline)
