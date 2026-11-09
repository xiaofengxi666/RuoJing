"""Bounded terminal caches retain durable history and live transport ordering."""
import asyncio

import pytest

from conftest import reply
from ruojing.events import EventBus
from ruojing.runtime import team as team_module
from ruojing.runtime.team import Team


def test_terminal_lru_eviction_keeps_history_readable_without_model_calls(services, monkeypatch):
    svc = services(lambda *_: reply("Synthetic completed design"))
    pid = svc.storage.create_project("Synthetic cache fixture", "web", "2d")["id"]
    monkeypatch.setattr(team_module, "TERMINAL_CACHE_LIMIT", 2)

    async def main():
        team = Team(svc)
        runs = []
        for index in range(2):
            run = team.start(pid, f"Synthetic design {index}", mode="expert", role="designer")
            await team.active[run["id"]]
            runs.append(run)
        team.get(runs[0]["id"])  # Keep the recently inspected result.
        run = team.start(pid, "Synthetic design 2", mode="expert", role="designer")
        await team.active[run["id"]]
        assert set(team.runs) == {runs[0]["id"], run["id"]}
        assert not team.active and not svc.bus.history(runs[1]["id"])
        restored = team.get(runs[1]["id"])
        assert restored["status"] == "completed" and restored["events"]
        assert len(team.runs) == 2 and not team.active
        assert not svc.storage._event_cursors
        # Re-saving after releasing the cursor must not append duplicate events.
        before = svc.storage._read_events_log(pid, restored["id"])
        svc.storage.save_run(restored)
        assert svc.storage._read_events_log(pid, restored["id"]) == before
        svc.storage.release_run_cache(restored["id"])
        assert svc.storage.runs_page(pid)["items"][0]["id"] == run["id"]
        team.forget_project(pid)
        assert not team.runs and not team._terminal_runs and not svc.bus._history
        assert pid not in team._project_locks

    asyncio.run(main())


def test_failed_final_persistence_does_not_make_a_run_evictable(services, monkeypatch):
    svc = services(lambda *_: reply("Synthetic completed design"))
    pid = svc.storage.create_project("Synthetic persistence fixture", "web", "2d")["id"]
    save = svc.storage.save_run

    def fail_final(run):
        if run["status"] in {"completed", "failed"}:
            raise OSError("Synthetic storage unavailable")
        return save(run)

    async def main():
        team = Team(svc)
        monkeypatch.setattr(svc.storage, "save_run", fail_final)
        run = team.start(pid, "Synthetic design", mode="expert", role="designer")
        with pytest.raises(OSError, match="Synthetic storage"):
            await team.active[run["id"]]
        assert run["id"] in team.runs and run["id"] not in team._terminal_runs
        assert not team.active and svc.bus.history(run["id"])

    asyncio.run(main())


def test_forgetting_history_preserves_sequence_and_other_projects():
    bus = EventBus()
    bus.publish("run.status", "one", run_id="run_one")
    event = bus.publish("run.status", "two", run_id="run_two")
    bus.forget_project("one")
    assert bus.history("run_one") == [] and bus.history("run_two") == [event]
    assert bus.publish("run.status", "two", run_id="run_two")["seq"] == event["seq"] + 1
