"""Isolated synthetic histories; no provider calls or real user records."""
import asyncio
import json
from pathlib import Path
import sqlite3

import pytest

from conftest import creator_client, reply
from ruojing.events import EventBus
from ruojing.run_index import decode_cursor, log_high_water
from ruojing.runtime.team import Team
from ruojing.storage import Storage, _write_json


def record(pid, rid="run_fixture", **changes):
    return dict(id=rid, project_id=pid, prompt="合成历史记录", status="completed", mode="expert", role="designer",
                tasks=[], created_at="2026-01-01T00:00:00Z", finished_at=None, **changes)


def event(seq, pid, rid):
    return dict(seq=seq, project_id=pid, run_id=rid, type="log", ts="2026-01-01T00:00:00Z",
                data={"message": "合成事件"})


@pytest.fixture
def history(tmp_path):
    store = Storage(tmp_path)
    pid = store.create_project("合成索引夹具", "web", "2d")["id"]
    return store, pid


def test_migration_rebuild_preserves_ids_content_and_max_sequence(history):
    store, pid = history
    legacy = record(pid, events=[event(900, pid, "run_fixture"), event(2, pid, "run_fixture")])
    path = store.project_dir(pid) / "runs/run_fixture.json"
    _write_json(path, legacy)
    before = path.read_bytes()
    assert store.run_index.high_water() == 900
    assert store.runs_page(pid)["items"][0]["id"] == legacy["id"]
    assert store.find_run(legacy["id"])["events"] == legacy["events"]
    assert store.rebuild_run_index() == 1
    assert path.read_bytes() == before
    assert store.run_index.high_water() == 900


def test_keyset_equal_timestamps_and_new_inserts(history):
    store, pid = history
    for i in range(8):
        store.save_run(record(pid, f"run_{i}"))
    page = store.runs_page(pid, limit=3)
    assert [r["id"] for r in page["items"]] == ["run_7", "run_6", "run_5"]
    store.save_run(record(pid, "run_new"))
    ids = [r["id"] for r in page["items"]]
    while page["next_cursor"]:
        page = store.runs_page(pid, limit=3, cursor=page["next_cursor"])
        ids += [r["id"] for r in page["items"]]
    assert ids == [f"run_{i}" for i in reversed(range(8))]
    assert store.runs_page(pid, limit=1)["items"][0]["id"] == "run_new"


@pytest.mark.parametrize("cursor", ["not-a-cursor", "W10", "e30", "x" * 2049])
def test_invalid_cursor_is_reported(history, cursor):
    with pytest.raises(ValueError, match="游标"):
        decode_cursor(history[1], cursor)


def test_cache_update_failure_commits_run_and_repairs_before_query(history, monkeypatch):
    store, pid = history
    run = record(pid, events=[event(10, pid, "run_fixture")])
    store.save_run(run)
    def unavailable(*_):
        raise sqlite3.OperationalError("synthetic disk failure")
    monkeypatch.setattr(store.run_index, "saved", unavailable)
    run.update(status="interrupted", events=[event(19, pid, run["id"])])
    store.save_run(run)
    assert not store.run_index.ready
    assert store.active_runs(pid)[0]["status"] == "interrupted"
    assert store.run_index.high_water() == 19
    assert [e["seq"] for e in store.find_run(run["id"])["events"]] == [10, 19]


def test_restart_repairs_append_before_metadata_commit(history):
    store, pid = history
    store.save_run(record(pid, events=[event(10, pid, "run_fixture")]))
    log = store._events_log_path(pid, "run_fixture")
    with log.open("ab") as stream:
        stream.write(json.dumps(event(50, pid, "run_fixture")).encode() + b"\n" + b'{"seq":')
    restarted = Storage(store.root.parent)
    assert restarted.run_index.high_water() == 50
    restarted.save_run(record(pid, events=[event(10, pid, "run_fixture"), event(50, pid, "run_fixture"), event(51, pid, "run_fixture")]))
    assert [e["seq"] for e in restarted.find_run("run_fixture")["events"]] == [10, 50, 51]


def test_corrupt_cache_and_deleted_source_are_rebuilt(history):
    store, pid = history
    store.save_run(record(pid))
    store.run_index.path.write_bytes(b"synthetic damaged cache")
    assert store.runs_page(pid)["items"][0]["id"] == "run_fixture"
    (store.project_dir(pid) / "runs/run_fixture.json").unlink()
    restarted = Storage(store.root.parent)
    assert restarted.runs_page(pid)["items"] == []


def test_tail_reader_handles_chunk_boundaries_unicode_and_partial_lines(history):
    store, pid = history
    path = store._events_log_path(pid, "run_tail")
    path.parent.mkdir(exist_ok=True)
    events = [event(i, pid, "run_tail") for i in range(620)]
    events[-12]["data"]["message"] = "长行中文🌲" * 20000
    events[0]["seq"] = 10000  # Highest sequence is outside the detail window.
    path.write_bytes(b"\n".join(json.dumps(e, ensure_ascii=False).encode() for e in events)
                     + b'\ninvalid\n{"seq":')
    assert store._read_events_log(pid, "run_tail", limit=500) == events[-500:]
    assert store._read_events_log(pid, "run_tail") == events
    assert log_high_water(path) == 10000


def test_warm_queries_and_restart_do_not_read_finished_metadata_or_logs(history, monkeypatch):
    store, pid = history
    for i in range(35):
        store.save_run(record(pid, f"run_{i}", events=[event(i + 1, pid, f"run_{i}")]))
    original = Path.open
    reads = []
    def observed(path, mode="r", *args, **kwargs):
        if "runs" in path.parts and "r" in mode:
            reads.append(path.name)
        return original(path, mode, *args, **kwargs)
    monkeypatch.setattr(Path, "open", observed)
    warm = Storage(store.root.parent)
    assert len(warm.runs_page(pid, limit=10)["items"]) == 10
    assert not warm.has_active_runs(pid)
    warm.recover_interrupted_runs()
    assert warm.run_index.high_water() == 35
    assert reads == []


def test_event_pages_merge_live_tail_and_read_unordered_legacy_logs(history):
    store, pid = history
    rid = "run_event_pages"
    def events(seqs):
        return [event(seq, pid, rid) for seq in seqs]
    run = record(pid, rid, events=events([9, 1, 5, 7, 2, 5, 3]))
    store.save_run(run)
    metadata = store.find_run(rid, include_events=False)
    for storage in [store, Storage(store.root.parent)]:
        first = storage.run_event_page(metadata, events([7, 10]), limit=3)
        assert [e["seq"] for e in first["items"]] == [7, 9, 10]
        older = storage.run_event_page(metadata, events([10, 11]), before_seq=first["next_before_seq"], limit=3)
        assert [e["seq"] for e in older["items"]] == [2, 3, 5]
        assert storage.run_event_page(metadata, [], before_seq=older["next_before_seq"], limit=3) == dict(items=events([1]), next_before_seq=None)
    store._events_log_path(pid, rid).unlink()
    _write_json(store.project_dir(pid) / "runs" / (rid + ".json"), run)
    old = Storage(store.root.parent)
    page = old.run_event_page(old.find_run(rid, include_events=False), [], limit=2)
    assert page == dict(items=events([7, 9]), next_before_seq=7)


def test_restore_advances_sequence_before_resuming_only_active_runs(services, monkeypatch):
    svc = services(lambda *_: reply("unused"))
    pid = svc.storage.create_project("合成恢复夹具", "web", "2d")["id"]
    for rid, status, seq in [("run_old", "completed", 900), ("run_waiting", "interrupted", 20)]:
        run = record(pid, rid, runtime_version=1, events=[event(seq, pid, rid)])
        run["status"] = status
        svc.storage.save_run(run)
    svc.bus = EventBus()
    team = Team(svc)
    restored = []
    def resume(rid):
        restored.append(rid)
        assert svc.bus.publish("synthetic", pid)["seq"] == 901
    monkeypatch.setattr(team, "resume", resume)
    monkeypatch.setattr(svc.storage, "list_runs", lambda *_a, **_k: pytest.fail("full history scan"))
    asyncio.run(team.restore())
    assert restored == ["run_waiting"]
    assert svc.bus.history("run_old") == []


def test_page_active_detail_and_rebuild_api(services, monkeypatch):
    from ruojing.services import Services
    svc = services(lambda *_: reply("unused"))
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: svc))
    with creator_client(monkeypatch) as client:
        pid = svc.storage.create_project("合成分页 API 夹具", "web", "2d")["id"]
        for i in range(35):
            run = record(pid, f"run_{i:03}", context={"fixture": "large context"}, canvas_plan={"fixture": True})
            if i == 0:
                run.update(status="interrupted", runtime_version=1)
            svc.storage.save_run(run)
        page = client.get(f"/api/projects/{pid}/runs/page?limit=30").json()
        assert len(page["items"]) == 30 and page["next_cursor"]
        assert "context" not in page["items"][0] and "canvas_plan" not in page["items"][0]
        assert client.get(f"/api/projects/{pid}/runs/active").json()[0]["id"] == "run_000"
        assert client.get("/api/runs/run_000").json()["context"] == {"fixture": "large context"}
        rid = "run_long"
        svc.storage.save_run(record(pid, rid, events=[event(i, pid, rid) for i in range(650)]))
        detail = client.get(f"/api/runs/{rid}").json()
        assert len(detail["events"]) == 500 and detail["next_before_seq"] == 150
        tail = client.get(f"/api/runs/{rid}/events", params={"before_seq": 150, "limit": 150}).json()
        assert [e["seq"] for e in tail["items"]] == list(range(150)) and tail["next_before_seq"] is None
        assert client.get("/api/runs/run_missing/events").status_code == 404
        assert client.get(f"/api/runs/{rid}/events?limit=501").status_code == 422
        assert len(client.get(f"/api/projects/{pid}/runs").json()) == 36
        assert client.get(f"/api/projects/{pid}/runs/page?cursor=bad").status_code == 400
        assert client.get(f"/api/projects/{pid}/runs/page?limit=101").status_code == 422
        assert client.post("/api/runtime/run-index/rebuild").json() == {"indexed_runs": 36}
