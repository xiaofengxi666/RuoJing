"""Anonymous telemetry through hosted player and creator routes."""
import shutil
import sqlite3
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from contextlib import closing
from pathlib import Path
from threading import Event

import pytest
from fastapi.testclient import TestClient

from test_api import client
from test_player_services import published


@pytest.fixture
def game(tmp_path, monkeypatch):
    monkeypatch.delenv("RUOJING_TELEMETRY_RETENTION_DAYS", raising=False)
    with client(tmp_path, monkeypatch) as creator:
        post_id, _, _ = published(creator, "匿名统计测试")
        public = TestClient(creator.app)
        yield creator, public, post_id, tmp_path / "community_releases" / post_id / "players.sqlite3"
        public.close()


def endpoint(post_id):
    return f"/community/play/{post_id}/player/telemetry"


def record(http, path, event_type, **fields):
    response = http.post(path, json={"consent": True, "event_type": event_type, **fields})
    assert response.status_code == 202, response.text
    assert response.json() == {"accepted": True}


def test_requires_literal_consent_and_stores_only_anonymous_fields(game):
    _, public, post_id, db_path = game
    url = endpoint(post_id)
    event = {"event_type": "death", "stage": "关卡_2", "x": 93.75, "y": -2.5}
    for body in [event, *[{**event, "consent": value} for value in (False, 1, "true", None)]]:
        assert public.post(url, json=body).status_code in (403, 422)
    assert not db_path.exists()

    response = public.post(url, json={**event, "consent": True}, headers={
        "User-Agent": "fixture-browser-telemetry", "X-Forwarded-For": "192.0.2.1",
        "Authorization": "Bearer fixture-account-token",
    })
    assert response.status_code == 202, response.text
    assert response.json() == {"accepted": True}
    with closing(sqlite3.connect(db_path)) as db:
        assert [column[1] for column in db.execute("PRAGMA table_info(telemetry_events)")] == [
            "id", "event_type", "stage", "grid_x", "grid_y", "duration_seconds", "outcome", "created_at",
        ]
        row = db.execute("SELECT * FROM telemetry_events").fetchone()
    assert row[1:-1] == ("death", "关卡_2", 1, -1, None, None)
    assert isinstance(row[0], int) and isinstance(row[-1], int)


def test_rejects_uncontrolled_payloads_before_opening_database(game):
    _, public, post_id, db_path = game
    url = endpoint(post_id)
    for changes in [
        {field: "fixture-identifier"}
        for field in ("player_id", "session_id", "name", "ip", "user_agent", "comment")
    ] + [
        {"event_type": "chat"}, {"stage": "fixture@example.test"}, {"stage": "boss\n"}, {"stage": "a" * 49},
        {"x": 10, "y": 20}, {"event_type": "death", "x": 5}, {"event_type": "death", "x": True, "y": 5},
        {"duration_seconds": 10}, {"event_type": "session_end", "duration_seconds": 7201},
        {"event_type": "session_end", "duration_seconds": -1},
        {"event_type": "stage_exit", "duration_seconds": "30"}, {"outcome": "draw"},
    ]:
        body = {"consent": True, "event_type": "stage_reach", "stage": "boss", **changes}
        response = public.post(url, json=body)
        assert response.status_code == 422, (body, response.text)
        detail = response.json()["detail"]
        assert isinstance(detail, list) and detail[0]["loc"] == ["body"]
        assert "fixture-identifier" not in response.text
    assert public.post(url, headers={"Content-Type": "application/json"},
                       content='{"consent":true,"event_type":"death","x":1e999,"y":0}').status_code == 422
    assert not db_path.exists()


def test_retention_prunes_on_reads_and_writes_and_limits_public_query(game, monkeypatch):
    _, public, post_id, db_path = game
    monkeypatch.setenv("RUOJING_TELEMETRY_RETENTION_DAYS", "7")
    url = endpoint(post_id)
    now = int(time.time())

    def days_ago(days):
        return now - days * 86400

    insert = "INSERT INTO telemetry_events(event_type, stage, created_at) VALUES ('stage_reach', ?, ?)"
    record(public, url, "stage_reach", stage="current")
    with closing(sqlite3.connect(db_path)) as db, db:
        db.executemany(insert, [("expired", days_ago(8)), ("retained", days_ago(5))])

    short = public.get(url + "/summary", params={"retention_days": 3}).json()
    assert (short["retention_days"], short["total_events"]) == (3, 1)
    with closing(sqlite3.connect(db_path)) as db, db:
        assert db.execute("SELECT stage FROM telemetry_events ORDER BY stage").fetchall() == [("current",), ("retained",)]
        db.execute(insert, ("expired_again", days_ago(8)))

    record(public, url, "death", stage="current")
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT count(*) FROM telemetry_events WHERE stage LIKE 'expired%'").fetchone()[0] == 0
    report = public.get(url + "/summary", params={"retention_days": 90}).json()
    assert (report["retention_days"], report["total_events"]) == (7, 3)
    for value in (0, 91):
        assert public.get(url + "/summary", params={"retention_days": value}).status_code == 422
    monkeypatch.setenv("RUOJING_TELEMETRY_RETENTION_DAYS", "91")
    assert public.post(url, json={"consent": True, "event_type": "stage_reach"}).status_code == 500
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT count(*) FROM telemetry_events").fetchone()[0] == 3


def test_report_aggregates_events_and_suggests_regressions_at_the_sample_threshold(game):
    _, public, post_id, _ = game
    url = endpoint(post_id)
    for _ in range(10):
        record(public, url, "stage_reach", stage="level2_boss")
    for _ in range(7):
        record(public, url, "stage_exit", stage="level2_boss", duration_seconds=72, outcome="quit")
    for i in range(6):
        record(public, url, "death", stage="level2_boss", x=100 + i, y=135)
    for _ in range(4):
        record(public, url, "stage_reach", stage="tutorial")
        record(public, url, "stage_exit", stage="tutorial")
        record(public, url, "death", stage="tutorial", x=10, y=10)
    for duration in (12, 24, 36, 48):
        record(public, url, "session_end", duration_seconds=duration, outcome="lose")
    record(public, url, "session_end", outcome="win")

    response = public.get(url + "/summary")
    assert response.status_code == 200
    report = response.json()
    assert set(report) == {"post_id", "retention_days", "total_events", "funnel", "death_heatmap",
                           "session_duration", "contract_suggestions"}
    assert (report["post_id"], report["retention_days"], report["total_events"]) == (post_id, 30, 40)
    assert report["funnel"] == [
        {"stage": "level2_boss", "reached": 10, "exited": 7, "deaths": 6, "exit_rate": 0.7},
        {"stage": "tutorial", "reached": 4, "exited": 4, "deaths": 4, "exit_rate": 1.0},
    ]
    assert report["death_heatmap"] == [{"grid_x": 1, "grid_y": 2, "count": 6}, {"grid_x": 0, "grid_y": 0, "count": 4}]
    assert report["session_duration"] == pytest.approx({"count": 4, "avg_seconds": 30, "p50_seconds": 30, "p90_seconds": 44.4})
    suggestions = {item["category"]: item for item in report["contract_suggestions"]}
    assert len(report["contract_suggestions"]) == 2 and set(suggestions) == {"experience", "tuning"}
    assert all("level2_boss" in item["title"] and item["suggested_criterion_description"] for item in suggestions.values())
    assert "70%" in suggestions["experience"]["summary"]
    assert "(1, 2)" in suggestions["tuning"]["summary"]


def test_canvas_summary_requires_its_own_project_and_a_live_release(game):
    creator, public, post_id, db_path = game
    metadata_path = f"/api/community/posts/{post_id}"
    pid = creator.get(metadata_path).json()["project_id"]
    other_post, _, _ = published(creator, "另一项目")
    other_pid = creator.get(f"/api/community/posts/{other_post}").json()["project_id"]
    url = endpoint(post_id)
    canvas_url = f"/api/projects/{pid}/canvas/telemetry/{post_id}"
    assert public.get(canvas_url).status_code == 401
    assert creator.get(f"/api/projects/{other_pid}/canvas/telemetry/{post_id}").status_code == 404
    assert not db_path.exists()

    record(public, url, "stage_reach", stage="intro")
    report = creator.get(canvas_url)
    assert report.status_code == 200, report.text
    assert report.json() == public.get(url + "/summary").json()
    assert report.json()["total_events"] == 1
    assert public.get(endpoint(other_post) + "/summary").json()["total_events"] == 0
    creator.delete(metadata_path).raise_for_status()
    assert creator.get(canvas_url).status_code == 404
    assert public.get(url + "/summary").status_code == 404
    assert not db_path.exists()


def test_withdrawal_waits_for_in_flight_telemetry_and_removes_database(game, monkeypatch):
    from ruojing import player_telemetry

    creator, public, post_id, db_path = game
    url = endpoint(post_id)
    record(public, url, "stage_reach", stage="intro")
    reading, resume = Event(), Event()
    summarize = player_telemetry.summarize

    def held_summary(*args):
        reading.set()
        assert resume.wait(5)
        return summarize(*args)

    monkeypatch.setattr(player_telemetry, "summarize", held_summary)
    with ThreadPoolExecutor(max_workers=2) as pool:
        report = pool.submit(public.get, url + "/summary")
        try:
            assert reading.wait(5)
            withdrawal = pool.submit(creator.delete, f"/api/community/posts/{post_id}")
            with pytest.raises(FutureTimeout):
                withdrawal.result(timeout=0.5)
        finally:
            resume.set()
        assert report.result(timeout=5).status_code == 200
        assert withdrawal.result(timeout=5).status_code == 204
    assert not db_path.exists()
    assert public.get(url + "/summary").status_code == 404


def test_player_sqlite_v1_migrates_without_changing_preexisting_saves(game):
    _, public, post_id, db_path = game
    base = endpoint(post_id).removesuffix("/telemetry")
    register = public.post(base + "/register", json={"name": "测试玩家", "password": "fixture-secret-value"})
    assert register.status_code == 201, register.text
    headers = {"Authorization": "Bearer " + register.json()["token"]}
    public.put(base + "/saves/main", headers=headers, json={"expected_revision": 0, "data": {"level": 2}}).raise_for_status()
    # Exercise telemetry against a v1 file with existing player data.
    with closing(sqlite3.connect(db_path)) as db:
        db.executescript("DROP TABLE telemetry_events; PRAGMA user_version=1;")
    record(public, endpoint(post_id), "session_end", duration_seconds=63)
    assert public.get(base + "/saves/main", headers=headers).json() == {"revision": 1, "data": {"level": 2}}
    report = public.get(endpoint(post_id) + "/summary").json()
    assert report["session_duration"] == {"count": 1, "avg_seconds": None, "p50_seconds": None, "p90_seconds": None}


@pytest.mark.skipif(not shutil.which("node"), reason="node not installed")
def test_sdk_and_trusted_host_enforce_local_consent_and_omit_credentials():
    fixture = Path(__file__).with_name("fixtures") / "player_telemetry.mjs"
    result = subprocess.run([shutil.which("node"), str(fixture)], capture_output=True, text=True, encoding="utf-8", timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
