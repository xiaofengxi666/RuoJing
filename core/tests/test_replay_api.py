import json

import pytest

from conftest import creator_client
from ruojing.services import Services


@pytest.fixture
def replay_client(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("Read-only replay must not call a model"))
    monkeypatch.setenv("RUOJING_HOME", str(svc.settings.path.parent))
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: svc))
    with creator_client(monkeypatch) as client:
        project = svc.storage.create_project("replay", "web", "2d")
        yield client, svc.storage, project["id"]


def saved_run(storage, pid, count=650):
    events = [dict(seq=i + 1, ts="2026-10-23T00:00:00Z", project_id=pid, run_id="run_replay",
                   task_id=None, agent=None, type="log", data={"message": f"event {i}"}) for i in range(count)]
    run = dict(id="run_replay", project_id=pid, prompt="original task", status="completed", created_at="2026-10-23T00:00:00Z",
               tasks=[{"result": "must not seed historical frames"}], summary="future result", events=events)
    storage.save_run(run)
    return run, storage.project_dir(pid) / "runs" / "run_replay.events.jsonl"


def test_replay_reads_full_jsonl_not_recent_history_and_never_writes(replay_client, monkeypatch):
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid)
    assert len(storage.find_run(run["id"])["events"]) == 500
    original = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in (path, path.with_name("run_replay.json"))}
    monkeypatch.setattr(storage, "save_run", lambda *_: pytest.fail("replay cannot save a run"))
    monkeypatch.setattr(storage, "_read_events_log", lambda *_: pytest.fail("replay must not load the bounded history first"))
    for _ in range(2):
        response = client.get("/api/runs/run_replay/replay")
        assert response.status_code == 200
        data = response.json()
        assert data["source"] == "events.jsonl" and data["version"] == 1
        assert len(data["jsonl"].splitlines()) == 650
        assert set(data["run"]) == {"id", "project_id", "prompt", "created_at"}
        assert "must not seed" not in json.dumps(data) and "future result" not in json.dumps(data)
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in original} == original
    assert client.app.state.team.active == {}


def test_replay_preserves_torn_bytes_for_visible_frontend_diagnostics(replay_client):
    client, storage, pid = replay_client
    _, path = saved_run(storage, pid, 2)
    with path.open("ab") as stream:
        stream.write(b'{"seq":3,"type":"unfinished')
    response = client.get("/api/runs/run_replay/replay")
    assert response.status_code == 200
    assert response.json()["jsonl"].endswith('"unfinished')
    assert path.read_bytes().endswith(b'"unfinished'), "reading did not repair/mutate the source"


def test_replay_legacy_and_missing_logs_are_explicit(replay_client):
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid, 2)
    path.unlink()
    run_path = path.with_name("run_replay.json")
    run_path.write_text(json.dumps(run), "utf-8")
    response = client.get("/api/runs/run_replay/replay").json()
    assert response["source"] == "legacy" and len(response["jsonl"].splitlines()) == 2
    run.pop("events")
    run_path.write_text(json.dumps(run), "utf-8")
    response = client.get("/api/runs/run_replay/replay").json()
    assert response["source"] == "missing" and response["jsonl"] == ""


def test_replay_requires_creator_auth_valid_identity_and_bounded_utf8(replay_client, monkeypatch):
    client, storage, pid = replay_client
    _, path = saved_run(storage, pid, 2)
    assert client.get("/api/runs/run_replay/replay", headers={"Authorization": ""}).status_code == 401
    assert client.get("/api/runs/run_missing/replay").status_code == 404
    assert client.get("/api/runs/not-a-run/replay").status_code == 404
    monkeypatch.setattr("ruojing.replay_api.MAX_REPLAY_BYTES", 10)
    data = client.get("/api/runs/run_replay/replay").json()
    assert data["version"] == 2 and data["total"] == 2 and "jsonl" not in data
    path.write_bytes(b"\xff\xfe")
    assert client.get("/api/runs/run_replay/replay").status_code == 422


def test_reading_active_run_is_a_fixed_snapshot_without_resuming(replay_client):
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid, 2)
    run["status"] = "running"
    storage.save_run(run)
    first = client.get("/api/runs/run_replay/replay").json()
    with path.open("ab") as stream:
        stream.write((json.dumps({**run["events"][-1], "seq": 3}) + "\n").encode())
    assert len(first["jsonl"].splitlines()) == 2
    assert len(client.get("/api/runs/run_replay/replay").json()["jsonl"].splitlines()) == 3
    assert storage.find_run(run["id"])["status"] == "running"
    assert not client.app.state.team.active


def test_paged_replay_keeps_a_fixed_boundary_and_reports_physical_line_and_seq_conflicts(replay_client):
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid, 2)
    with path.open("ab") as stream:
        stream.write(b"{broken\n")
        stream.write((json.dumps({**run["events"][0], "seq": 1, "data": {"message": "different"}},
                                 ensure_ascii=False) + "\n").encode())
    manifest = client.get(f"/api/runs/{run['id']}/replay?paged=true")
    assert manifest.status_code == 422
    assert "序号 1" in manifest.json()["detail"] and "第 1、4 行" in manifest.json()["detail"]


def test_paged_replay_warns_about_bad_physical_lines_and_validates_frozen_ranges(replay_client):
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid, 3)
    first, *rest = path.read_bytes().splitlines(keepends=True)
    path.write_bytes(first + b"\xff\n" + b"".join(rest))
    manifest = client.get(f"/api/runs/{run['id']}/replay?paged=true").json()
    assert manifest["total"] == 3
    assert any("第 2 行" in warning for warning in manifest["warnings"])
    boundary = manifest["boundary"]
    offset, length, digest = manifest["pages"][0]["ranges"][0]
    params = dict(boundary=boundary, offset=offset, length=length, digest=digest)
    page = client.get(f"/api/runs/{run['id']}/replay/page", params=params)
    assert page.status_code == 200 and len(page.content) == length
    with path.open("ab") as stream:
        stream.write(b"{")
    assert client.get(f"/api/runs/{run['id']}/replay/page", params=params).status_code == 200
    changed = bytearray(path.read_bytes())
    changed[offset] ^= 1
    path.write_bytes(changed)
    assert client.get(f"/api/runs/{run['id']}/replay/page", params=params).status_code == 409


def test_large_replay_pages_beyond_both_old_limits(replay_client):
    from ruojing.replay_api import MAX_REPLAY_BYTES, PAGE_BYTES
    client, storage, pid = replay_client
    run, path = saved_run(storage, pid, 1)
    template = run["events"][0]
    with path.open("wb") as stream:
        for seq in range(1, 50_002):
            stream.write((json.dumps({**template, "seq": seq, "data": {"message": "x" * 650}}) + "\n").encode())
        stream.write(b'{"seq":')
    assert path.stat().st_size > MAX_REPLAY_BYTES
    url = "/api/runs/run_replay/replay"
    manifest = client.get(url).json()
    assert manifest["version"] == 2 and manifest["total"] == 50_001
    assert "50" in manifest["warnings"][0] and "50002" in manifest["warnings"][0]
    assert sum(page["count"] for page in manifest["pages"]) == manifest["total"]
    for page, expected in [(manifest["pages"][-1], 50_001), (manifest["pages"][0], 512)]:
        offset, length, digest = page["ranges"][0]
        params = dict(offset=offset, length=length, boundary=manifest["boundary"], digest=digest)
        response = client.get(url + "/page", params=params)
        assert response.status_code == 200 and len(response.content) == length <= PAGE_BYTES
        assert json.loads(response.content.splitlines()[-1])["seq"] == expected
    with path.open("ab") as stream:
        stream.write(b"\n" + json.dumps({**template, "seq": 512, "data": {}}).encode())
    conflict = client.get(url)
    assert conflict.status_code == 422 and "第 512、50003 行" in conflict.json()["detail"]
