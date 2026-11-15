"""Independent verification policy review with real gates and controlled adapters.

No external model or browser is used here. These cases target recovery, ordering,
and authorization boundaries that ordinary happy-path verification misses.
"""
import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.acceptance import normalize_contract
from ruojing.delivery import current_delivery
from ruojing.runtime.agent import Agent
from ruojing.runtime.rollout import RecoveryRequired, RunLease, restore_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.verification import TOOLS
from test_api import client
from test_verification import contract, project, qa_model, start


def test_startup_survives_changed_interrupted_verification(services, monkeypatch):
    svc = services(qa_model)
    pid = project(svc)

    async def run():
        original = Team(svc)

        async def hold(_):
            await asyncio.Event().wait()

        monkeypatch.setattr(original, "_execute", hold)
        value = start(original, pid)
        await original.shutdown()
        assert svc.storage.find_run(value["id"])["status"] == "interrupted"
        svc.storage.write_game_file(pid, "external.txt", "Edited while the core was stopped")
        recovered = Team(svc)
        await recovered.restore()
        saved = svc.storage.find_run(value["id"])
        assert saved["status"] == "incomplete" and saved["verification"]["stale"]
        assert not recovered.active and not svc.model.requests
        assert current_delivery(svc.storage, pid)["state"] == "stale"
        await recovered.shutdown()

    asyncio.run(run())


def test_admission_order_crosses_chats_and_clock_rollback(services, monkeypatch):
    import ruojing.runtime.team as team_module

    svc = services(qa_model)
    pid = project(svc)
    first_chat = svc.storage.conversations.active_id(pid)
    second_chat = svc.storage.conversations.create(pid)["active_id"]
    timestamps = iter(["2026-11-15T10:00:00.000+00:00", "2026-11-15T09:00:00.000+00:00"])
    monkeypatch.setattr(team_module, "now", lambda: next(timestamps, "2026-11-15T08:00:00.000+00:00"))

    async def run():
        team = Team(svc)

        async def hold(_):
            await asyncio.Event().wait()

        monkeypatch.setattr(team, "_execute", hold)
        first = start(team, pid, conversation_id=first_chat)
        second = start(team, pid, conversation_id=second_chat)
        assert first["conversation_sequence"] == second["conversation_sequence"] == 1
        assert first["created_at"] > second["created_at"]
        assert first["admission_sequence"] < second["admission_sequence"]
        assert current_delivery(svc.storage, pid)["run_id"] == second["id"]
        # A later finish/write of the earlier admission must not change which
        # attempt owns the current verdict.
        first["finished_at"] = "2026-11-15T11:00:00.000+00:00"
        svc.storage.save_run(first)
        assert current_delivery(svc.storage, pid)["run_id"] == second["id"]
        await team.shutdown()

    asyncio.run(run())


def test_admission_counter_recovers_missing_or_older_counter_without_migrating_legacy(services):
    from ruojing.admissions import reserve_sequence
    from ruojing.storage import Storage

    svc = services(qa_model)
    store = svc.storage
    pid = project(svc)
    legacy = dict(id="run_ffffffffffff", project_id=pid, prompt="旧记录", mode="agent", tasks=[],
        status="completed", created_at="2099-01-01T00:00:00.000+00:00", finished_at=None)
    store.save_run(legacy)
    original_path = store.project_dir(pid) / "runs" / (legacy["id"] + ".json")
    original = original_path.read_bytes()
    assert reserve_sequence(store, pid) == 1
    newer = {**legacy, "id": "run_000000000001", "admission_sequence": 5,
             "created_at": "2026-01-01T00:00:00.000+00:00"}
    store.save_run(newer)
    counter = store.project_dir(pid) / "runtime/admission/sequence.json"
    counter.unlink()
    assert reserve_sequence(store, pid) == 6
    newer["admission_sequence"] = 6
    store.save_run(newer)
    counter.write_text(json.dumps(dict(version=1, last=2)), "utf-8")
    restarted = Storage(store.root.parent)
    assert reserve_sequence(restarted, pid) == 7
    assert current_delivery(restarted, pid)["run_id"] == newer["id"]
    assert original_path.read_bytes() == original


@pytest.mark.parametrize("damaged", [b"{broken", b"null", b"[]", b'{"version":1,"last":true}',
    b'{"version":1,"last":-1}', b'{"version":2,"last":5}', b'{"version":1,"last":1.5}'])
def test_admission_counter_corruption_fails_closed(services, damaged):
    from ruojing.admissions import reserve_sequence

    svc = services(qa_model)
    pid = project(svc)
    assert reserve_sequence(svc.storage, pid) == 1
    counter = svc.storage.project_dir(pid) / "runtime/admission/sequence.json"
    counter.write_bytes(damaged)
    with pytest.raises(RecoveryRequired, match="顺序记录损坏"):
        reserve_sequence(svc.storage, pid)
    assert counter.read_bytes() == damaged
    assert svc.storage.runs_page(pid)["items"] == []


def test_admission_lease_contention_is_retryable_without_consuming_sequence(services):
    from ruojing.admissions import reserve_sequence

    svc = services(qa_model)
    pid = project(svc)
    root = svc.storage.project_dir(pid) / "runtime/admission"
    lease = RunLease(root)
    try:
        with pytest.raises(RecoveryRequired):
            reserve_sequence(svc.storage, pid)
    finally:
        lease.close()
    assert reserve_sequence(svc.storage, pid) == 1


def test_damaged_admission_returns_actionable_conflict_without_starting_run(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        store = http.app.state.services.storage
        pid = store.create_project("坏计数测试", "web", "2d")["id"]
        directory = store.project_dir(pid) / "runtime/admission"
        directory.mkdir(parents=True)
        counter = directory / "sequence.json"
        counter.write_bytes(b"{damaged")
        body = dict(request_id="counter-conflict", expected_revision=store.game_revision(pid), acceptance=contract())
        result = http.post(f"/api/projects/{pid}/verifications", json=body)
        assert result.status_code == 409, result.text
        assert "顺序记录损坏" in result.json()["detail"]
        assert not http.app.state.team.active and store.runs_page(pid)["items"] == []
        assert counter.read_bytes() == b"{damaged"


def test_required_human_review_remains_incomplete(services, scripted_playtesting):
    def human_qa(messages, _tools):
        done = tool_results(messages)
        return (reply("", call("engine_validate"), call("engine_run")) if not done else
                reply("", call("report_qa", passed=False, summary="自动检查已完成，人工项尚未确认")))

    svc = services(human_qa)
    pid = project(svc)
    acceptance = contract()
    acceptance["criteria"].append(dict(id="human_fun", description="目标玩家确认操作易理解",
        method="human_review", procedure="请目标玩家实际体验后确认理解结果。", required=True, regression=False))
    acceptance = normalize_contract(acceptance, "web")

    async def run():
        team = Team(svc)
        value = team.start(pid, "包含人工项的验证", mode="team", expert_roles=["playtester", "qa"],
            production_route="engine", persist_project_settings=False, knowledge_enabled=False,
            verification=dict(expected_revision=svc.storage.game_revision(pid), acceptance=acceptance))
        await team.active[value["id"]]
        verdict = current_delivery(svc.storage, pid)
        assert value["status"] == "incomplete"
        assert verdict["state"] == "incomplete" and not verdict["accepted"]
        human = next(row for row in verdict["results"] if row["id"] == "human_fun")
        assert human["status"] == "unverified"
        assert any(issue.get("owner") == "human" for issue in verdict["issues"])
        assert not svc.storage.history.get(pid, value["version_id"])["accepted"]

    asyncio.run(run())


def test_restored_scratch_state_cannot_widen_verification_permissions(services, monkeypatch):
    svc = services(qa_model)
    pid = project(svc)

    async def run():
        team = Team(svc)

        async def hold(_):
            await asyncio.Event().wait()

        monkeypatch.setattr(team, "_execute", hold)
        value = start(team, pid)
        value["tasks"] = [team._task("review_boundary", "qa", "只读复核", "只读复核")]
        ctx = team._ctx(value, "review_boundary", "qa")
        expected = ctx.verification_revision
        restore_state(ctx, dict(tool_ceiling=None, verification_revision=None, permission_mode="full",
            single_agent=False, production_route="auto", generation_options=None,
            allowed_tools=["write_file", "delegate_task", "host_write_file"]))
        # Even full host permission and injected scratch fields cannot override the
        # run-owned policy; a restored checkpoint is a subset of today's grants.
        ctx.permission_mode = "full"
        ctx.state.update(permission_mode="full", tool_ceiling=None, verification_revision=None)
        agent = Agent(svc.roles["qa"], svc.model, registry, ctx, system="独立只读复核")
        assert ctx.tool_ceiling == TOOLS and ctx.verification_revision == expected
        assert ctx.delegate_task is None and set(agent.allowed_tools) <= TOOLS
        for tool in ("write_file", "delegate_task", "host_write_file", "mcp_call_tool", "submit_plan"):
            ok, result = await registry.call(ctx, tool, {}, [tool])
            assert not ok and result.error_code == "PERMISSION_DENIED"
        svc.storage.write_game_file(pid, "changed.txt", "Changed after constructing the context")
        ok, result = await registry.call(ctx, "read_file", {"path": "index.html"}, ["read_file"])
        assert not ok and result.error_code == "FILE_CONFLICT"
        await team.shutdown()

    asyncio.run(run())


def test_new_failure_beats_old_pass_with_same_millisecond_timestamp(services, scripted_playtesting, monkeypatch):
    import ruojing.runtime.team as team_module
    from ruojing.tools import playtest

    svc = services(qa_model)
    pid = project(svc)
    identities = iter(["run_ffffffffffff", "run_000000000001"])
    original_id = team_module.new_id
    monkeypatch.setattr(team_module, "new_id", lambda prefix: next(identities) if prefix == "run" else original_id(prefix))
    monkeypatch.setattr(team_module, "now", lambda: "2026-11-15T08:00:00.000+00:00")

    async def run():
        team = Team(svc)
        passed = start(team, pid)
        await team.active[passed["id"]]
        assert current_delivery(svc.storage, pid)["accepted"]

        async def broken(*args):
            result = await scripted_playtesting(*args)
            result.update(ok=False, errors=["Controlled restart failure"])
            result["checks"][-1]["passed"] = False
            return result

        monkeypatch.setattr(playtest, "run_scenario", broken)
        failed = start(team, pid)
        await team.active[failed["id"]]
        assert failed["status"] == "incomplete"
        verdict = current_delivery(svc.storage, pid)
        assert verdict["run_id"] == failed["id"]
        assert verdict["state"] == "failed" and not verdict["accepted"]

    asyncio.run(run())


def test_new_verification_after_same_millisecond_restore_can_pass(services, scripted_playtesting, monkeypatch):
    import ruojing.history as history_module
    import ruojing.runtime.team as team_module

    svc = services(qa_model)
    pid = project(svc)
    timestamp = "2026-11-15T08:00:00.000+00:00"
    monkeypatch.setattr(history_module, "now", lambda: timestamp)
    monkeypatch.setattr(team_module, "now", lambda: timestamp)
    target = svc.storage.history.capture(pid, kind="manual", label="恢复目标", identity="ver_000000000001")
    # The restore's random identity is below its backup identity; timestamp sorting
    # must not make a later run inherit the backup instead of the actual restore.
    identities = iter(["ver_ffffffffffff", "ver_000000000002", "ver_000000000003"])
    original_id = history_module.new_id
    monkeypatch.setattr(history_module, "new_id", lambda prefix: next(identities) if prefix == "ver" else original_id(prefix))
    restored = svc.storage.history.restore(pid, target["id"], svc.storage.game_revision(pid))
    assert current_delivery(svc.storage, pid)["state"] == "stale"

    async def run():
        team = Team(svc)
        value = start(team, pid)
        await team.active[value["id"]]
        assert value["status"] == "completed", value["error"]
        verdict = current_delivery(svc.storage, pid)
        assert verdict["run_id"] == value["id"]
        assert verdict["state"] == "passed" and verdict["accepted"], (restored, verdict)

    asyncio.run(run())


def test_second_same_millisecond_restore_invalidates_pass_after_first_restore(services, scripted_playtesting, monkeypatch):
    import ruojing.history as history_module
    import ruojing.runtime.team as team_module

    svc = services(qa_model)
    pid = project(svc)
    timestamp = "2026-11-15T08:00:00.000+00:00"
    monkeypatch.setattr(history_module, "now", lambda: timestamp)
    monkeypatch.setattr(team_module, "now", lambda: timestamp)
    target = svc.storage.history.capture(pid, kind="manual", label="同字节目标", identity="ver_000000000001")
    identities = iter(["ver_eeeeeeeeeeee", "ver_ffffffffffff", "ver_111111111111",
                       "ver_dddddddddddd", "ver_000000000002"])
    original_id = history_module.new_id
    monkeypatch.setattr(history_module, "new_id", lambda prefix: next(identities) if prefix == "ver" else original_id(prefix))
    svc.storage.history.restore(pid, target["id"], svc.storage.game_revision(pid))

    async def run():
        team = Team(svc)
        value = start(team, pid)
        await team.active[value["id"]]
        assert current_delivery(svc.storage, pid)["accepted"]
        svc.storage.history.restore(pid, target["id"], svc.storage.game_revision(pid))
        verdict = current_delivery(svc.storage, pid)
        assert verdict["state"] == "stale" and not verdict["accepted"]

    asyncio.run(run())


def test_restore_after_clock_rollback_invalidates_old_pass(services, scripted_playtesting, monkeypatch):
    import ruojing.history as history_module
    import ruojing.runtime.team as team_module

    svc = services(qa_model)
    pid = project(svc)
    now = ["2026-11-15T10:00:00.000+00:00"]
    monkeypatch.setattr(history_module, "now", lambda: now[0])
    monkeypatch.setattr(team_module, "now", lambda: now[0])

    async def run():
        team = Team(svc)
        value = start(team, pid)
        await team.active[value["id"]]
        assert current_delivery(svc.storage, pid)["accepted"]
        now[0] = "2026-11-15T09:00:00.000+00:00"
        restored = svc.storage.history.restore(pid, value["version_id"], svc.storage.game_revision(pid))
        verdict = current_delivery(svc.storage, pid)
        assert verdict["state"] == "stale" and not verdict["accepted"], restored

    asyncio.run(run())
