"""Measure recorded browser reruns without changing a profile or inferring a cache hit."""
import json
from pathlib import Path
import re

from .history import evidence_revision, manifest_revision
from .paths import filesystem_path
from .playtesting import scenario_key
from .storage import Storage
from .task_changes import read_changes


def _timeline(storage, pid, rid, run):
    """Join modern start markers and legacy tool receipts, ordered by event sequence."""
    events = {}
    for source in (storage.iter_run_events(pid, rid), run.get("events", [])):
        for event in source:
            if (not isinstance(event, dict) or type(event.get("seq")) is not int
                    or event.get("project_id", pid) != pid or event.get("run_id", rid) != rid):
                continue
            data = event.get("data") or {}
            if not isinstance(data, dict):
                continue
            if event.get("type") == "file.changed" and isinstance(data.get("path"), str):
                events[event["seq"]] = ("write", data["path"])
            elif event.get("type") == "playtest.executed":
                identity = data.get("evidence_id") or ""
                if isinstance(identity, str) and re.fullmatch(r"pt_[0-9a-f]{32}", identity):
                    events[event["seq"]] = ("play", identity)
            elif event.get("type") == "tool.completed" and data.get("tool") == "play_game":
                for url in data.get("artifacts", []):
                    match = isinstance(url, str) and re.fullmatch(
                        rf"/files/{re.escape(pid)}/runtime/playtests/(pt_[0-9a-f]{{32}})/report\.json", url)
                    if match:
                        events[event["seq"]] = ("play", match[1])
                        break
    return [events[seq] for seq in sorted(events)]


def _manifests(storage, pid):
    """Only a snapshot that hashes to the whole QA revision proves a file-level diff."""
    manifests = {}
    for path in storage.history.root(pid).glob("versions/ver_*.json"):
        try:
            version = storage.history.get(pid, path.stem)
            if version["revision"] == evidence_revision(version):
                manifests[version["revision"]] = version["files"]
        except (KeyError, OSError, TypeError, ValueError):
            continue
    return manifests


def _recover_manifests(storage, pid, rid, run, manifests, wanted):
    """Rebuild intermediate file lists from task journals. Only exact QA digests count."""
    changes = [change for task in run.get("tasks", [])
               for change in read_changes(storage, pid, rid, task["id"])["changes"]]
    changes.sort(key=lambda row: (row["at"], row["task_id"], row["index"]))
    for key, reverse in (("base_version_id", False), ("version_id", True)):
        if not changes or not run.get(key) or wanted <= manifests.keys():
            continue
        try:
            anchor = storage.history.get(pid, run[key])
        except (KeyError, OSError, TypeError, ValueError):
            continue
        files = anchor["files"].copy()
        for row in reversed(changes) if reverse else changes:
            path = row["path"]
            old, new = row["before_revision"], row["after_revision"]
            if reverse:
                old, new = new, old
            if files.get(path, {}).get("hash") != old or (new is not None and not re.fullmatch("[0-9a-f]{64}", new)):
                break
            if new is None:
                files.pop(path, None)
            else:
                files[path] = {"hash": new}
            revision = manifest_revision(files)
            if revision in wanted:
                manifests[revision] = files.copy()


def _pairs():
    return dict(cross_revision=0, after_pass=0, after_failure=0, both_passed=0,
                single_file=0, single_file_after_pass=0, multiple_files=0, unknown_change=0,
                single_logged_path=0)


def _run_pairs(storage, pid, rid, directory, run, totals):
    seen, writes, previous, pairs = set(), [], {}, []
    has_report = False
    for kind, value in _timeline(storage, pid, rid, run):
        if kind == "write":
            writes.append(value)
            continue
        if value in seen:
            continue
        seen.add(value)
        totals["executions"] += 1
        try:
            report = json.loads((directory / "runtime/playtests" / value / "report.json").read_bytes())
            scenario = report["scenario"]
            if (report["id"] != value or report.get("run_id") not in (None, rid)
                    or type(report["ok"]) is not bool or not isinstance(report["revision"], str) or not report["revision"]
                    or report["device"] not in {"desktop", "mobile"} or not isinstance(scenario, dict)
                    or scenario.get("device", "desktop") != report["device"] or not scenario.get("steps")):
                raise ValueError("试玩报告身份或场景不完整")
            route = scenario_key(scenario)
            actions = {key: item for key, item in scenario.items() if key != "name"}
            actions["steps"] = [{key: item for key, item in step.items() if key != "label"} for step in scenario["steps"]]
            action_route = scenario_key(actions)
        except (AttributeError, KeyError, OSError, TypeError, ValueError):
            totals["missing_or_invalid_reports"] += 1
            previous.clear()
            continue
        has_report = True
        totals["reports"] += 1
        totals["passed" if report["ok"] else "failed"] += 1
        scope = report["device"], report.get("contract_hash")
        for group, definition in (("same_device", report["device"]), ("same_scenario", (*scope, route)),
                                  ("same_actions", (*scope, action_route))):
            key = group, definition
            old = previous.get(key)
            previous[key] = (value, report["revision"], report["ok"], len(writes))
            if old is None:
                continue
            old_id, old_revision, old_ok, write_start = old
            if old_revision == report["revision"]:
                totals["same_revision_repeats"] += group == "same_scenario"
                continue
            pairs.append(dict(group=group, project_id=pid, run_id=rid, device=report["device"],
                              before=old_id, after=value, before_ok=old_ok, after_ok=report["ok"],
                              before_revision=old_revision, after_revision=report["revision"],
                              logged_paths=sorted(set(writes[write_start:]))))
    referenced = {item["id"] for task in run.get("tasks", []) for item in task.get("playtests", [])
                  if isinstance(item, dict) and item.get("id")}
    totals["reports_without_event"] += len(referenced - seen)
    totals["runs_with_reports"] += has_report
    return pairs


def _count_pair(pair, counts, manifests):
    a, b = (manifests.get(pair[key]) for key in ("before_revision", "after_revision"))
    changed = None
    if a is not None and b is not None:
        changed = sorted(k for k in a.keys() | b.keys() if a.get(k, {}).get("hash") != b.get(k, {}).get("hash"))
    pair["changed_files"] = changed
    counts["cross_revision"] += 1
    counts["after_pass" if pair["before_ok"] else "after_failure"] += 1
    counts["both_passed"] += pair["before_ok"] and pair["after_ok"]
    counts["single_logged_path"] += len(pair["logged_paths"]) == 1
    if changed is None:
        counts["unknown_change"] += 1
    elif len(changed) == 1:
        counts["single_file"] += 1
        counts["single_file_after_pass"] += pair["before_ok"]
    else:
        counts["multiple_files"] += 1


def audit_reruns(homes: list[Path], *, details=False):
    totals = dict(indexed_runs=0, duplicate_runs=0, runs_with_reports=0, executions=0,
                  reports=0, passed=0, failed=0, missing_or_invalid_reports=0,
                  reports_without_event=0, same_revision_repeats=0)
    groups = {key: _pairs() for key in ("same_scenario", "same_actions", "same_device")}
    pairs = []
    seen_runs = set()
    for home in dict.fromkeys(p.resolve() for p in homes):
        if not (home / "projects").is_dir():
            raise ValueError(f"数据目录缺少 projects：{home}")
        storage = Storage(home)
        index = storage.run_index
        with index.connect(":memory:") as db:
            index.schema(db)
            index.reconcile(db)
            rows = db.execute("SELECT pid, rid FROM runs ORDER BY pid, created, rid").fetchall()
        manifests = {}
        for pid, rid in rows:
            if (pid, rid) in seen_runs:
                totals["duplicate_runs"] += 1
                continue
            seen_runs.add((pid, rid))
            totals["indexed_runs"] += 1
            directory = filesystem_path(storage.project_dir(pid))
            run = json.loads((directory / "runs" / (rid + ".json")).read_bytes())
            run_pairs = _run_pairs(storage, pid, rid, directory, run, totals)
            if not run_pairs:
                continue
            if pid not in manifests:
                manifests[pid] = _manifests(storage, pid)
            wanted = {row[key] for row in run_pairs for key in ("before_revision", "after_revision")}
            if wanted - manifests[pid].keys():
                _recover_manifests(storage, pid, rid, run, manifests[pid], wanted)
            for pair in run_pairs:
                _count_pair(pair, groups[pair["group"]], manifests[pid])
            if details:
                pairs.extend(run_pairs)
    return {**totals, **groups, **({"pairs": pairs} if details else {})}
