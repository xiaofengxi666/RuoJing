"""Optional input suggestions. A hint can only supply actions for a fresh browser preview."""
import json
import re
from hashlib import sha256
from typing import Literal

from pydantic import BaseModel

from .history import manifest_revision
from .play_lab_search import MAX_ROUTE_MS, seed_route
from .playtest_dependencies import DependencyTrace, can_retry_inputs
from .playtest_evidence import failure_kind
from .playtesting import PlayScenario, check_expectation, is_controlled_visual, scenario_key
from .storage import FileConflictError, _write_json, safe_join
from .web_artifact import DSL_ENTRY, web_build_files
from .world_evidence import INVALID_RECORD, diagnostic_prefix
from .world_state import state_signature

MAX_RECEIPTS = 24
MAX_HINTS = 6
MAX_FILES = 1024


class LabHint(BaseModel):
    id: str
    source: Literal["ordinary", "regression"]
    kind: Literal["failed_check", "previous_inputs"]
    source_revision: str
    device: str
    seed: int
    steps: int
    check_path: str | None = None
    reason: str


class LabHints(BaseModel):
    revision: str
    items: list[LabHint]
    can_trace: bool


def _digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def _manifest(store, pid, revision):
    if store.get_project(pid)["engine"] != "web":
        return None
    names = store.revision_files(pid, authoring_only=False)
    if len(names) > MAX_FILES or any(name.endswith(".rj-generated.json") for name in names):
        return None
    files = {name: {"hash": store.game_file_digest(pid, name, verify_content=True)[0]} for name in names}
    # A game with active model-import provenance cannot be identified by this file list alone.
    return files if manifest_revision(files) == revision else None


def _eligible(scenario):
    return (scenario.entry in {"index.html", DSL_ENTRY} and scenario.seed is not None
            and not (scenario.standalone or scenario.visual_setup or scenario.record or scenario.audio_check)
            and scenario.step_budget_ms() <= MAX_ROUTE_MS
            and not any(s.at_ms is not None or s.allow_blocked or s.burst for s in scenario.steps))


def dependency_probe(store, pid, scenario, revision):
    try:
        if scenario.entry == "index.html" and _eligible(scenario) and (files := _manifest(store, pid, revision)):
            return DependencyTrace(files)
    except INVALID_RECORD:
        pass
    return None


def _location(store, pid):
    workspace = _digest(str(store.game_dir(pid).resolve()))
    return safe_join(store.project_dir(pid), "runtime/world-hints.json"), workspace


def _rows(path, pid, workspace):
    try:
        if path.stat().st_size > 64 * 1024:
            return []
        rows = json.loads(path.read_bytes())
    except (FileNotFoundError, ValueError, RecursionError):
        return []
    if not isinstance(rows, list):
        return []
    return [r for r in rows[:MAX_RECEIPTS] if isinstance(r, dict) and r.get("project") == pid
            and r.get("workspace") == workspace and isinstance(r.get("id"), str)
            and re.fullmatch(r"pt_[a-f0-9]{32}", r["id"])]


def remember_hint(store, pid, entry, *, baseline=None, previous_sha=None):
    """Only called at ordinary play and committed project regression write sites."""
    try:
        if (entry.get("evidence_scope") or entry.get("preview_source") or entry.get("errors")
                or entry.get("blocked_inputs") or entry.get("blocked_requests") or not entry.get("input_actions")
                or not entry.get("screenshots") or not _eligible(PlayScenario.model_validate(entry["scenario"]))):
            return
        if entry["ok"] and not entry.get("dependencies_complete"):
            return
        path, workspace = _location(store, pid)
        receipt = dict(project=pid, workspace=workspace, id=entry["id"], revision=entry["revision"],
                       report_sha=entry["report_sha"], scenario_sha=_digest(scenario_key(entry["scenario"])),
                       source="regression" if baseline else "ordinary", failed=not entry["ok"])
        if baseline:
            receipt["baseline"] = [baseline["baseline_id"], baseline["baseline_revision"]]
        with store._lock:
            rows = _rows(path, pid, workspace)
            if previous_sha is not None:
                # Do not promote a review into a new registration or reorder revision history.
                for row in rows:
                    if row == dict(receipt, report_sha=previous_sha):
                        row["report_sha"] = entry["report_sha"]
                        _write_json(path, rows)
                        return
                return
            rows = [receipt, *(row for row in rows if row["id"] != receipt["id"])]
            _write_json(path, rows[:MAX_RECEIPTS])
    except (*INVALID_RECORD, RecursionError):
        return


def _read_route(store, pid, receipt, report, historical, files):
    scenario = PlayScenario.model_validate(report["scenario"])
    engine = store.get_project(pid)["engine"]
    if engine == "dsl":
        web_build_files(store, pid, receipt["revision"])
        if scenario.entry != DSL_ENTRY:
            return
    elif engine != "web" or scenario.entry != "index.html":
        return
    env = report["capture_environment"]
    mobile = scenario.device == "mobile"
    if (not _eligible(scenario) or report["revision"] != receipt["revision"]
            or report.get("hint_source") != receipt["source"] or report.get("ok") is not historical
            or report["report_url"] != f'/files/{pid}/runtime/playtests/{receipt["id"]}/report.json'
            or _digest(scenario_key(report["scenario"])) != receipt["scenario_sha"]
            or (report["entry"] != scenario.entry and not (scenario.entry == DSL_ENTRY and report["entry"] == "index.html"))
            or report["device"] != scenario.device or scenario.name != report["name"]
            or env["seed"] != scenario.seed or env["width"] != (scenario.width or (390 if mobile else 1440))
            or env["height"] != (scenario.height or (844 if mobile else 900))
            or env["touch_emulation_enabled"] is not mobile or env["device_scale_factor"] != 1
            or is_controlled_visual(report) or report.get("evidence_scope") or report.get("preview_source")
            or report.get("control_settle_timeouts") or report.get("errors") or not report["screenshots"]):
        return
    if receipt["source"] == "regression":
        def baseline_key(b):
            original = b["scenario"]
            if engine == "dsl" and original.get("entry", "index.html") == "index.html":
                original = dict(original, entry=DSL_ENTRY)
            return scenario_key(original)

        if historical or report["hint_baseline"] != receipt["baseline"] or not any(
                [b["id"], b["revision"]] == receipt["baseline"]
                and baseline_key(b) == scenario_key(report["scenario"])
                for b in store.baselines.regression_items(pid)):
            return
    elif receipt["source"] != "ordinary":
        return
    rows = diagnostic_prefix(report)
    if (len(rows) != len(scenario.steps) or len(rows) != len(report["steps"])
            or any(row.get("index") != i or row.get("blocked_input") for i, row in enumerate(rows))
            or not all(state_signature(obs) for obs in [report["initial"], *(r["observation"] for r in rows)])):
        return
    inputs = [s.action if s.action != "wait" else "key" for s in scenario.steps
              if s.action in {"key", "click", "touch"} or s.hold]
    if not inputs or report["input_actions"] != inputs:
        return
    path = None
    if historical:
        if (not files or not can_retry_inputs(report, files)
                or not all(check.get("passed") is True for check in report["checks"])):
            return
        length = len(rows)
        reason = "仅上版未请求的局部文件变化。请在本版复测输入。"
    else:
        if failure_kind(report) != "gameplay":
            return
        failed = next((c for c in report["checks"] if c.get("passed") is False), None)
        if not failed or failed.get("source") != "state":
            return
        i = failed["step"]
        if type(i) is not int or not 0 <= i < len(rows):
            return
        expect = scenario.steps[i].expect
        if not expect or expect.source != "state" or not re.fullmatch(r"[A-Za-z_][\w.]{0,79}", expect.path):
            return
        before = rows[i - 1]["observation"] if i else report["initial"]
        check = check_expectation(expect, before, rows[i]["observation"])
        if (check["passed"] or check["actual"] is None
                or any(failed.get(k) != v or rows[i]["check"].get(k) != v for k, v in check.items())):
            return
        length, path = i + 1, expect.path
        reason = f"第 {length} 步的 {path} 与断言不符。请核对设计目标并复测。"
    if not any(shot.get("step_index") == length - 1 and not shot.get("sequence") and not shot.get("state_error")
               and shot.get("state") == rows[length - 1]["observation"]["state"] for shot in report["screenshots"]):
        return
    scenario.steps = scenario.steps[:length]
    if not any(s.action in {"key", "touch", "click"} or s.hold for s in scenario.steps):
        return
    scenario.name = "旧版输入复测" if historical else f"断言复测 · 第 {length} 步"
    route = seed_route(dict(scenario=scenario.model_dump(), steps=rows[:length]))
    hint = LabHint(id=receipt["id"], source=receipt["source"], source_revision=receipt["revision"],
                   kind="previous_inputs" if historical else "failed_check", device=scenario.device,
                   seed=scenario.seed, steps=length, check_path=path, reason=reason)
    return hint, route


def _verified(store, pid, revision, identity=None):
    from .tools.playtest import verified_playtest_report

    try:
        path, workspace = _location(store, pid)
        rows = _rows(path, pid, workspace)
    except INVALID_RECORD:
        return
    previous = next((r.get("revision") for r in rows if r.get("revision") != revision), None)
    files = None
    checked = False
    count = 0
    for receipt in rows:
        if identity and receipt["id"] != identity:
            continue
        try:
            historical = receipt["revision"] != revision
            if historical:
                if receipt["failed"] is not False or receipt["revision"] != previous:
                    continue
                if not checked:
                    checked = True
                    files = _manifest(store, pid, revision)
                if not files:
                    continue
            elif receipt["failed"] is not True:
                continue
            report = verified_playtest_report(store, pid, receipt["id"], receipt["report_sha"])
            if pair := _read_route(store, pid, receipt, report, historical, files):
                yield pair
                count += 1
                if count >= MAX_HINTS:
                    return
        except (*INVALID_RECORD, RecursionError, IndexError):
            continue


def lab_hints(store, pid):
    revision = store.game_revision(pid, verify_content=True)
    items = [hint for hint, _ in _verified(store, pid, revision)]
    if revision != store.game_revision(pid, verify_content=True):
        raise FileConflictError("读取线索时工程发生变化，请刷新。")
    return LabHints(revision=revision, items=items, can_trace=store.get_project(pid)["engine"] == "web")


def resolve_hint(store, pid, revision, identity):
    for hint, route in _verified(store, pid, revision, identity):
        return hint, route
    raise FileConflictError("该线索已失效或原始报告无法核对，请刷新后重新选择。")


def previous_routes(store, pid, revision):
    return [route for hint, route in _verified(store, pid, revision) if hint.kind == "previous_inputs"]
