import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from conftest import reply
from ruojing.always_on import AlwaysOn, ScheduleInput
from ruojing.runtime.team import Team
from ruojing.runtime_status import attention, overview
from ruojing.submissions import RunInput


def test_overview_uses_live_state_and_only_surfaces_the_latest_failed_result(services):
    svc = services(lambda *_: reply("done"))
    a = svc.storage.create_project("First", "web", "2d")["id"]
    b = svc.storage.create_project("Second", "web", "2d")["id"]
    def run(pid, rid, status, minute):
        return dict(id=rid, project_id=pid, status=status, prompt="An ordinary game task", tasks=[],
                    created_at=f"2026-11-01T01:{minute:02}:00+00:00")
    records = [run(a, "run_old", "failed", 1), run(a, "run_review", "awaiting_approval", 2),
               run(b, "run_queue", "queued", 3), run(a, "run_finished", "completed", 4)]
    for item in records:
        svc.storage.save_run(item)
    live = {"run_queue": {**records[2], "status": "running"}}
    team = SimpleNamespace(runs=live)
    scheduler = AlwaysOn(svc, SimpleNamespace(team=team))
    scheduler.worker = SimpleNamespace(done=lambda: False)
    scheduler.last_tick_at = "2026-11-01T01:05:00+00:00"
    result = overview(svc, team, scheduler)
    assert [item["run_id"] for item in result["items"]] == ["run_review"]
    assert result["counts"] == dict(running=1, queued=0, awaiting_action=1, pending_reports=0)
    assert result["problems"] == []
    assert result["scheduler"]["last_tick_at"] == scheduler.last_tick_at
    assert [item["run_id"] for item in result["completed"]] == ["run_finished"]
    other_finish = run(b, "run_slow", "completed", 0)
    other_finish["finished_at"] = "2026-11-01T02:00:00+00:00"
    svc.storage.save_run(other_finish)
    assert [item["run_id"] for item in overview(svc, team, scheduler)["completed"]] == ["run_slow", "run_finished"]
    # A newer failed result requires action; a previous completed run cannot hide it.
    latest = run(b, "run_failure", "incomplete", 6)
    svc.storage.save_run(latest)
    assert {item["run_id"] for item in overview(svc, team, scheduler)["items"]} == {"run_review", "run_failure"}


def test_attention_distinguishes_question_budget_approval_and_recovery():
    assert attention(dict(status="queued")) is None
    assert attention(dict(status="interrupted", pending_calls=[dict(reason="question")]))[0] == "answer"
    assert attention(dict(status="interrupted", pending_calls=[dict(reason="approval")]))[0] == "approval"
    assert attention(dict(status="interrupted", token_budget=dict(blocked=True)))[0] == "budget"
    assert attention(dict(status="interrupted", recovery_error="checkpoint unavailable"))[2] == "checkpoint unavailable"


def completed_schedule(svc):
    pid = svc.storage.create_project("Report retry fixture", "web", "2d")["id"]
    stamp = datetime.now(timezone.utc)
    async def scenario():
        team = Team(svc)
        scheduler = AlwaysOn(svc, team.gateway)
        scheduler.create(pid, ScheduleInput(name="Test report", start_at=stamp,
                         task=RunInput(prompt="记录配色建议", mode="expert", role="designer")))
        scheduler.tick(stamp)
        await asyncio.gather(*list(team.active.values()))
        return scheduler
    return pid, stamp, asyncio.run(scenario())


def test_report_failure_survives_restart_and_retries_without_rerunning_work(services, monkeypatch):
    svc = services(lambda *_: reply("Original result"))
    pid, stamp, scheduler = completed_schedule(svc)
    def unavailable(*args, **kwargs):
        raise OSError("Report destination temporarily unavailable")
    monkeypatch.setattr(scheduler.reports, "write", unavailable)
    scheduler.tick(stamp + timedelta(seconds=5))
    job = scheduler.list(pid)[0]
    assert job["active_run_id"] is None and job["run_count"] == 1 and not job["enabled"]
    [pending] = scheduler.report_outbox.summary(pid)
    assert pending["attempts"] == 1
    assert job["history"][0]["report"] is None
    original_requests = len(svc.model.requests)
    scheduler.gateway.team.get(job["last_run_id"])["summary"] = "Later unrelated edit"
    restarted = AlwaysOn(svc, scheduler.gateway)
    restarted.tick(stamp + timedelta(seconds=9))
    assert restarted.reports.list(pid) == []
    restarted.tick(stamp + timedelta(seconds=10))
    [entry] = restarted.reports.list(pid)
    assert restarted.report_outbox.summary(pid) == []
    assert restarted.list(pid)[0]["history"][0]["report"] == entry["name"]
    assert restarted.list(pid)[0]["last_report"] == entry["name"]
    assert "Later unrelated edit" not in restarted.reports.read(pid, entry["name"])["content"]
    assert len(svc.model.requests) == original_requests


def test_report_written_before_acknowledgement_failure_is_not_duplicated(services, monkeypatch):
    svc = services(lambda *_: reply("done"))
    pid, stamp, scheduler = completed_schedule(svc)
    persist = scheduler.persist
    def fail_ack(project_id, jobs):
        if jobs[0].get("last_report"):
            raise OSError("Schedule acknowledgement unavailable")
        return persist(project_id, jobs)
    monkeypatch.setattr(scheduler, "persist", fail_ack)
    scheduler.tick(stamp + timedelta(seconds=5))
    [first] = scheduler.reports.list(pid)
    assert scheduler.report_outbox.summary(pid)[0]["attempts"] == 1
    restarted = AlwaysOn(svc, scheduler.gateway)
    restarted.tick(stamp + timedelta(seconds=10))
    assert restarted.reports.list(pid) == [first]
    assert len(list(restarted.reports.root(pid).glob("*.md"))) == 1
    assert restarted.report_outbox.summary(pid) == []
    assert restarted.list(pid)[0]["last_report"] == first["name"]


def test_overview_api_returns_actionable_records(services, monkeypatch):
    from conftest import creator_client
    from ruojing.services import Services
    svc = services(lambda *_: reply("done"))
    pid = svc.storage.create_project("Overview", "web", "2d")["id"]
    monkeypatch.setattr(Services, "create", lambda: svc)
    with creator_client(monkeypatch) as client:
        svc.storage.save_run(dict(id="run_review", project_id=pid, status="awaiting_approval", prompt="确认玩法",
                                  tasks=[], created_at="2026-11-01T01:00:00+00:00"))
        response = client.get("/api/runtime/overview")
        assert response.status_code == 200
        assert response.json()["items"][0]["run_id"] == "run_review"
