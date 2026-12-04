import json
import shutil

from ruojing.playtest_audit import audit_reruns
from ruojing.storage import Storage
from ruojing.task_changes import log_path, make_change


def test_rerun_audit_joins_legacy_receipts_and_requires_matching_snapshots(tmp_path):
    home = tmp_path / "profile"
    store = Storage(home)
    pid = store.create_project("audit", "web", "2d")["id"]
    root = store.project_dir(pid)
    rid = "run_audit"
    store.write_game_file(pid, "index.html", "first")
    base = store.history.capture(pid, kind="run_start", label="first")
    first = base["revision"]
    store.write_game_file(pid, "index.html", "second")
    second = store.game_revision(pid)
    change = {**make_change("index.html", b"first", b"second"), "kind": "change",
              "task_id": "work", "at": "2026-12-01", "index": 1}
    journal = log_path(store, pid, rid, "work")
    journal.parent.mkdir(parents=True)
    journal.write_text(json.dumps(change) + "\n")
    events = []

    def event(kind, **data):
        events.append(dict(seq=len(events) + 1, type=kind, data=data))

    def play(n, rev, passed=True, device="desktop", contract="c", legacy=False, name="round"):
        eid = f"pt_{n:032x}"
        output = root / "runtime/playtests" / eid
        output.mkdir(parents=True)
        report = dict(id=eid, scenario=dict(name=name, device=device, steps=[dict(action="inspect", label="ready")]),
                      device=device, ok=passed, revision=rev, contract_hash=contract)
        if not legacy:
            report["run_id"] = rid
            event("playtest.executed", evidence_id=eid)
        (output / "report.json").write_text(json.dumps(report))
        event("tool.completed", tool="play_game", artifacts=[f"/files/{pid}/runtime/playtests/{eid}/report.json"])
        return eid

    play(1, first, legacy=True)
    event("file.changed", path="index.html")
    play(2, second, passed=False)
    event("file.changed", path="src/a.js")
    play(3, "a" * 64)
    eid = play(4, "a" * 64)
    event("playtest.regression", source="previous_task", evidence_id=eid)
    play(5, first, contract="new-contract")
    play(6, first, device="mobile")
    play(7, second, device="mobile", name="renamed")
    event("playtest.executed", evidence_id="pt_" + "f" * 32)  # missing archive
    # Old embedded events may also be present in JSONL. The index in the profile may be obsolete.
    meta = dict(id=rid, project_id=pid, base_version_id=base["id"], status="completed",
                tasks=[{"id": "work"}], events=events[:3])
    (root / f"runs/{rid}.json").write_text(json.dumps(meta))
    (root / f"runs/{rid}.events.jsonl").write_text("\n".join(json.dumps(e) for e in reversed(events)))
    cache = home / "run-index.sqlite3"
    cache.write_bytes(b"old index")
    other = tmp_path / "copy"
    shutil.copytree(home, other)
    report = audit_reruns([home, other], details=True)
    assert cache.read_bytes() == b"old index"
    assert report["indexed_runs"] == report["duplicate_runs"] == 1
    assert report["reports"] == 7 and report["executions"] == 8 and report["missing_or_invalid_reports"] == 1
    assert report["same_revision_repeats"] == 1
    strict = report["same_scenario"]
    assert strict["cross_revision"] == 2 and strict["after_failure"] == strict["after_pass"] == 1
    assert strict["single_file"] == strict["single_file_after_pass"] == 1
    assert strict["unknown_change"] == 1 and strict["both_passed"] == 0
    assert report["same_actions"]["cross_revision"] == 3
    pairs = [p for p in report["pairs"] if p["group"] == "same_scenario"]
    assert pairs[0]["changed_files"] == ["index.html"]
    assert pairs[1]["changed_files"] is None and pairs[1]["logged_paths"] == ["src/a.js"]
