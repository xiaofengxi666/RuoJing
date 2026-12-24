import asyncio
import json
import subprocess
import sys

import pytest

pytestmark = pytest.mark.usefixtures("scripted_playtesting")
from pydantic import BaseModel

from conftest import call, reply, tool_results
from ruojing.events import EventBus
from ruojing.runtime.agent import Agent
from ruojing.runtime.roles import Role
from ruojing.runtime.rollout import JournalError, RecoveryRequired, RunLease, SessionJournal, rollout_dir
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolRegistry


IDENTITY = dict(project_id="prj_test", run_id="run_test", session_id="task:one", role="test")


class NoArgs(BaseModel):
    pass


def test_torn_tail_is_preserved_and_only_last_unterminated_record_is_removed(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "完整记录"})
    valid = journal.path.read_bytes()
    with journal.path.open("ab") as stream:
        stream.write(b'{"seq":3,"unfinished":')
    restored = SessionJournal.existing(journal.path)
    assert restored.latest("checkpoint") == {"value": "完整记录"}
    restored.append("checkpoint", {"value": "继续"})
    assert restored.path.read_bytes().startswith(valid)
    assert list(tmp_path.glob("*.bin"))[0].read_bytes() == b'{"seq":3,"unfinished":'
    assert SessionJournal.existing(journal.path).latest("checkpoint")["value"] == "继续"


def test_corrupt_record_cannot_be_silently_skipped(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"value": "original"})
    journal.path.write_bytes(journal.path.read_bytes().replace(b"original", b"modified"))
    with pytest.raises(JournalError, match="损坏"):
        SessionJournal.existing(journal.path)


def test_lease_is_exclusive_across_processes_and_released(tmp_path):
    script = "from pathlib import Path; from ruojing.runtime.rollout import RunLease; RunLease(Path(__import__('sys').argv[1])).close()"
    lease = RunLease(tmp_path)
    locked = subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path)], capture_output=True)
    assert locked.returncode != 0 and b"RecoveryRequired" in locked.stderr
    lease.close()
    assert subprocess.run([sys.executable, "-B", "-c", script, str(tmp_path)], capture_output=True).returncode == 0


def make_agent(svc, pid, reg, *, max_steps=4):
    role = Role("test", "test", "test", "", reg.names())
    ctx = ToolContext(svc, pid, run_id="run_resume", task_id="one", role=role.id, session_id="task:one")
    return Agent(role, svc.model, reg, ctx, system="original system", max_steps=max_steps)


@pytest.mark.parametrize("durable,decision,expected_writes", [(True, None, 1), (False, "skip", 1), (False, "retry", 2)])
def test_mutation_completion_and_uncertainty_boundaries(services, monkeypatch, durable, decision, expected_writes):
    svc = services(lambda m, t: reply("done") if tool_results(m) else reply("", call("mutate")))
    project = svc.storage.create_project("恢复", "web", "2d")
    reg = ToolRegistry()
    writes = []

    @reg.register("mutate", "write", NoArgs)
    async def mutate(ctx, args):
        writes.append(1)
        ctx.state["file_revisions"] = {"x": "revision"}
        return "written"

    append = SessionJournal.append

    def crash(self, kind, data):
        if kind == "tool.completed":
            if durable:
                append(self, kind, data)
            raise asyncio.CancelledError
        append(self, kind, data)

    monkeypatch.setattr(SessionJournal, "append", crash)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make_agent(svc, project["id"], reg).run("original task"))
    monkeypatch.setattr(SessionJournal, "append", append)
    restored = make_agent(svc, project["id"], reg, max_steps=100)
    if not durable:
        with pytest.raises(RecoveryRequired) as error:
            asyncio.run(restored.run("new task must not replace original"))
        assert writes == [1]
        assert error.value.pending[0]["tool"] == "mutate"
        restored.journal.resolve("1:0", decision)
    result = asyncio.run(restored.run("new task must not replace original"))
    assert result.status == "completed" and len(writes) == expected_writes
    assert restored.max_steps == 4
    assert svc.model.requests[-1]["messages"][1]["content"] == "original task"
    assert result.usage == {"prompt_tokens": 20, "completion_tokens": 10}
    if decision == "skip":
        assert result.tool_errors and "未确认" in result.tool_errors[0]["error"]
    else:
        assert restored.ctx.state["file_revisions"] == {"x": "revision"}
    # A finished session also restores state/result without charging or executing twice.
    count = len(svc.model.requests)
    cached = asyncio.run(make_agent(svc, project["id"], reg).run("ignored"))
    assert cached.usage == result.usage and len(svc.model.requests) == count


@pytest.mark.parametrize("legacy_spans", [False, True])
def test_parallel_completed_outputs_keep_model_order_and_latest_runtime_state(services, monkeypatch, legacy_spans):
    svc = services(lambda m, t: reply("done") if tool_results(m) else reply("", call("read", n=1), call("read", n=2)))
    pid = svc.storage.create_project("并行恢复", "web", "2d")["id"]
    reg = ToolRegistry()
    completed = []

    class Args(BaseModel):
        n: int

    @reg.register("read", "read", Args, parallel_safe=True)
    async def read(ctx, args):
        await asyncio.sleep(.02 if args.n == 1 else 0)
        completed.append(args.n)
        ctx.state["file_revisions"] = {"last": str(args.n)}
        return str(args.n)

    append = SessionJournal.append

    def crash(self, kind, data):
        if kind == "checkpoint" and data["execution"]["next_call"] == 2:
            raise asyncio.CancelledError
        if kind == "tool.completed":
            assert "source_spans" not in data
            if legacy_spans:
                # Older journals stored optional DSL source offsets next to the original tool text.
                data = {**data, "source_spans": [{"path": "main.rj", "revision": "old", "start": 0, "end": 1}]}
        append(self, kind, data)

    monkeypatch.setattr(SessionJournal, "append", crash)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make_agent(svc, pid, reg).run("read"))
    monkeypatch.setattr(SessionJournal, "append", append)
    restored = make_agent(svc, pid, reg)
    result = asyncio.run(restored.run("read"))
    assert result.status == "completed"
    assert completed == [2, 1]
    assert tool_results(svc.model.requests[-1]["messages"]) == ["1", "2"]
    assert restored.ctx.state["file_revisions"] == {"last": "1"}


def test_journal_failure_prevents_tool_execution(services, monkeypatch):
    svc = services(lambda m, t: reply("", call("mutate")))
    pid = svc.storage.create_project("存储错误", "web", "2d")["id"]
    reg = ToolRegistry()
    writes = []

    @reg.register("mutate", "write", NoArgs)
    async def mutate(ctx, args):
        writes.append(1)
        return "written"

    def fail(_):
        raise OSError("disk full")

    monkeypatch.setattr("ruojing.runtime.rollout.os.fsync", fail)
    with pytest.raises(JournalError):
        asyncio.run(make_agent(svc, pid, reg).run("test"))
    assert not writes


def test_restart_continues_without_repeating_write_or_resetting_usage(services):
    def script(messages, tools):
        return reply("finished") if tool_results(messages) else reply("", call("write_file", path="resume.txt", content="one"))

    svc = services(script)
    pid = svc.storage.create_project("重启恢复", "web", "2d")["id"]

    async def scenario():
        ready = asyncio.Event()
        original = svc.model.chat

        async def wait_after_write(messages, *args, **kwargs):
            if tool_results(messages):
                ready.set()
                await asyncio.Event().wait()
            return await original(messages, *args, **kwargs)

        svc.model.chat = wait_after_write
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await asyncio.wait_for(ready.wait(), 2)
        path = svc.storage.game_dir(pid) / "resume.txt"
        stamp = path.stat().st_mtime_ns
        await team.shutdown()
        assert run["status"] == "interrupted" and run["tasks"][0]["status"] == "pending"
        high_seq = max(e["seq"] for e in svc.bus.history(run["id"]))
        new_svc = services(script)
        restarted = Team(new_svc)
        await restarted.restore()
        await asyncio.gather(*list(restarted.active.values()))
        result = restarted.get(run["id"])
        assert result["status"] == "completed", result["error"]
        assert path.stat().st_mtime_ns == stamp
        assert len(new_svc.model.requests) == 1
        assert result["usage"] == {"prompt_tokens": 20, "completion_tokens": 10}
        assert result["resume_count"] == 1 and result["finished_at"]
        assert any(e["seq"] > high_seq and e["type"] == "agent.resumed" for e in new_svc.bus.history(run["id"]))

    asyncio.run(scenario())


def test_cancel_is_terminal_and_immediate_shutdown_releases_lease(services):
    svc = services(lambda m, t: reply("finished"))
    pid = svc.storage.create_project("生命周期", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        cancelled = team.start(pid, "cancel", "expert", "designer")
        assert await team.cancel(cancelled["id"])
        interrupted = team.start(pid, "resume", "expert", "designer")
        await team.shutdown()
        assert interrupted["status"] == "interrupted"
        new = Team(svc)
        await new.restore()
        await asyncio.gather(*list(new.active.values()))
        assert new.get(interrupted["id"])["status"] == "completed"
        assert new.get(cancelled["id"])["status"] == "cancelled"
        with pytest.raises(RecoveryRequired):
            new.resume(cancelled["id"])

    asyncio.run(scenario())


def test_second_core_cannot_resume_or_rewrite_live_run(services):
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("互斥", "web", "2d")["id"]

    async def scenario():
        owner = Team(svc)
        run = owner.start(pid, "still active", "expert", "designer")
        second = Team(services(lambda m, t: reply("unexpected")))
        await second.restore()
        assert not second.active
        assert svc.storage.find_run(run["id"])["status"] == "queued"
        await owner.cancel(run["id"])

    asyncio.run(scenario())


def test_team_fix_round_keeps_plan_completed_tasks_and_round_budget(services):
    from test_team import script, passing_build

    svc = services(script)
    svc.build = passing_build
    pid = svc.storage.create_project("团队恢复", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        work = team._work
        ready = asyncio.Event()

        async def pause(run, task):
            if task["id"].startswith("fix1_"):
                ready.set()
                await asyncio.Event().wait()
            await work(run, task)

        team._work = pause
        run = team.start(pid, "做小游戏")
        # Reaching the first fix requires six completed tasks and their journal writes.
        try:
            await asyncio.wait_for(ready.wait(), 20)
        finally:
            await team.shutdown()
        before = {t["id"]: t["finished_at"] for t in run["tasks"] if t["status"] == "completed"}
        restored_svc = services(script)
        restored_svc.build = passing_build
        restored = Team(restored_svc)
        await restored.restore()
        await asyncio.gather(*list(restored.active.values()))
        result = restored.get(run["id"])
        assert result["status"] == "completed", result["error"]
        assert result["recovery"] == {"fixes": 1, "replans": 0}
        assert len(result["tasks"]) == len(run["tasks"]) == 9
        assert all(t["finished_at"] == before[t["id"]] for t in result["tasks"] if t["id"] in before)
        assert not any("submit_plan" in req["tools"] for req in restored_svc.model.requests)

    asyncio.run(scenario())


def test_event_restore_deduplicates_and_advances_global_sequence():
    bus = EventBus()
    for rid, seq in [("run_a", 300), ("run_b", 900)]:
        events = [dict(seq=seq, run_id=rid, type="run.status", data={})]
        bus.restore(rid, events)
        bus.restore(rid, events)
        assert len(bus.history(rid)) == 1
    assert bus.publish("run.status", "prj_test", {}, run_id="run_a")["seq"] == 901


@pytest.mark.parametrize("boundary,decision", [("tool.started", "retry"), ("tool.completed", "skip")])
def test_uncertain_mutation_requires_explicit_api_resolution(services, monkeypatch, boundary, decision):
    from conftest import creator_client
    from ruojing.services import Services

    svc = services(lambda m, t: reply("finished") if tool_results(m) else reply("", call("write_file", path="once.txt", content="once")))
    pid = svc.storage.create_project("核对调用", "web", "2d")["id"]
    append = SessionJournal.append

    def fail(self, kind, data):
        if kind == boundary:
            if boundary == "tool.started":
                append(self, kind, data)
            raise JournalError("injected interrupted storage")
        append(self, kind, data)

    monkeypatch.setattr(SessionJournal, "append", fail)

    async def start():
        team = Team(svc)
        run = team.start(pid, "write once", "expert", "web_engineer")
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and len(run["pending_calls"]) == 1
        assert not run.get("recovery_error")  # Valid logs can be checked without restarting the server.
        return run

    run = asyncio.run(start())
    monkeypatch.setattr(SessionJournal, "append", append)
    monkeypatch.setattr(Services, "create", classmethod(lambda cls: svc))
    marker = svc.storage.game_dir(pid) / "once.txt"
    stamp = marker.stat().st_mtime_ns if marker.exists() else None
    with creator_client(monkeypatch) as http:
        async def wait_for_execution():
            active = http.app.state.team.active.get(run["id"])
            if active is not None:
                await asyncio.wait_for(asyncio.shield(active), timeout=10)

        detail = http.get(f"/api/runs/{run['id']}").json()
        assert detail["status"] == "interrupted"
        assert len(svc.model.requests) == 1  # Automatic startup did not repeat anything.
        assert detail["pending_calls"], detail.get("recovery_error") or detail.get("error")
        pending = detail["pending_calls"][0]
        assert http.post(f"/api/runs/{run['id']}/resume", json={"resolutions": [
            dict(session_id="wrong", key=pending["key"], decision=decision)]}).status_code == 409
        assert http.post(f"/api/runs/{run['id']}/resume", json={"resolutions": [
            dict(session_id=pending["session_id"], key=pending["key"], decision="guess")]}).status_code == 422
        response = http.post(f"/api/runs/{run['id']}/resume", json={"resolutions": [
            dict(session_id=pending["session_id"], key=pending["key"], decision=decision)]})
        assert response.status_code == 200
        # Resume schedules execution. Wait for the checkpoint and final status to be committed.
        http.portal.call(wait_for_execution)
        result = http.get(f"/api/runs/{run['id']}").json()
        assert result["status"] == "completed", result
        assert marker.read_text("utf-8") == "once"
        if stamp is not None:
            assert marker.stat().st_mtime_ns == stamp
        assert http.post(f"/api/runs/{run['id']}/resume", json={}).status_code == 409
        assert http.post("/api/runs/run_unknown/resume", json={}).status_code == 404


def test_corrupt_journal_suspends_the_run_without_starting_a_new_session(services):
    svc = services(lambda m, t: reply("done"))
    pid = svc.storage.create_project("损坏日志", "web", "2d")["id"]

    async def scenario():
        ready = asyncio.Event()

        async def pause(*args, **kwargs):
            ready.set()
            await asyncio.Event().wait()

        svc.model.chat = pause
        team = Team(svc)
        run = team.start(pid, "keep checkpoint", "expert", "designer")
        await asyncio.wait_for(ready.wait(), 2)
        await team.shutdown()
        path = next(rollout_dir(svc.storage, pid, run["id"]).glob("*.jsonl"))
        path.write_bytes(path.read_bytes().replace(b"keep checkpoint", b"changed history"))
        restored = Team(services(lambda m, t: pytest.fail("corrupt history must not execute")))
        await restored.restore()
        assert not restored.active
        assert restored.get(run["id"])["status"] == "interrupted"
        assert restored.get(run["id"])["recovery_error"]
        assert await restored.cancel(run["id"])

    asyncio.run(scenario())


def test_summary_resume_does_not_reexecute_finished_team_tasks(services):
    from test_team import minimal_script, passing_build

    svc = services(minimal_script)
    svc.build = passing_build
    pid = svc.storage.create_project("交付恢复", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        ready = asyncio.Event()

        async def pause(*args):
            ready.set()
            await asyncio.Event().wait()

        team._summarize = pause
        run = team.start(pid, "finish then summarize")
        await asyncio.wait_for(ready.wait(), 5)
        await team.shutdown()
        assert run["phase"] == "summary"
        restored_svc = services(minimal_script)
        restored_svc.build = passing_build
        restored = Team(restored_svc)
        await restored.restore()
        await asyncio.gather(*list(restored.active.values()))
        assert restored.get(run["id"])["status"] == "completed"
        # Delivery summaries use persisted facts; recovery needs no new model call.
        assert not restored_svc.model.requests

    asyncio.run(scenario())


def test_abrupt_process_exit_after_durable_result_resumes_without_rewriting(services):
    svc = services(lambda m, t: reply("finished") if tool_results(m) else pytest.fail("must resume saved tool output"))
    pid = svc.storage.create_project("强制退出", "web", "2d")["id"]
    script = r'''
import asyncio, json, os, sys
from pathlib import Path
from ruojing import tools
from ruojing.llm import ChatResult, ToolCall
from ruojing.services import Services
from ruojing.runtime.team import Team
from ruojing.runtime.rollout import SessionJournal
class Model:
    async def chat(self, *args, **kwargs):
        return ChatResult(tool_calls=[ToolCall("write", "write_file", json.dumps(dict(path="durable.txt", content="one")))],
                          usage=dict(prompt_tokens=10, completion_tokens=5))
append = SessionJournal.append
def crash(self, kind, data):
    append(self, kind, data)
    if kind == "tool.completed":
        os._exit(23)
SessionJournal.append = crash
async def main():
    svc = Services.create(Path(sys.argv[1]), model=Model())
    team = Team(svc)
    run = team.start(sys.argv[2], "write once", "expert", "web_engineer")
    await team.active[run["id"]]
asyncio.run(main())
'''
    crashed = subprocess.run([sys.executable, "-B", "-c", script, str(svc.settings.path.parent), pid], capture_output=True)
    assert crashed.returncode == 23, crashed.stderr
    run = svc.storage.list_runs(pid)[0]
    assert run["status"] == "running"
    marker = svc.storage.game_dir(pid) / "durable.txt"
    stamp = marker.stat().st_mtime_ns

    async def restore():
        team = Team(svc)
        await team.restore()
        await asyncio.gather(*list(team.active.values()))
        assert team.get(run["id"])["status"] == "completed"
        assert team.get(run["id"])["usage"] == {"prompt_tokens": 20, "completion_tokens": 10}

    asyncio.run(restore())
    assert marker.stat().st_mtime_ns == stamp
    assert len(svc.model.requests) == 1


def test_resume_does_not_reset_context_overflow_retry_budget(services):
    from ruojing.llm import LLMError
    from ruojing.runtime.context import SUMMARY_FIELDS, SUMMARY_INSTRUCTION, PREFIX_SUMMARY_INSTRUCTION

    reg = ToolRegistry()
    writes, requests, summaries = [], [], []

    class Args(BaseModel):
        index: int
        content: str

    @reg.register("write", "mutation", Args)
    async def write(ctx, args):
        writes.append(args.index)
        return "written"

    def script(messages, tools):
        if messages[-1].get("content") in {SUMMARY_INSTRUCTION, PREFIX_SUMMARY_INSTRUCTION}:
            assert tools == (reg.specs(["write"]) if messages[-1]["content"] == PREFIX_SUMMARY_INSTRUCTION else [])
            summaries.append(1)
            return reply(json.dumps({key: "saved state" for key in SUMMARY_FIELDS}))
        requests.append(1)
        if len(requests) <= 6:
            return reply("", call("write", index=len(requests), content="x" * 6000))
        if len(requests) == 8:
            raise asyncio.CancelledError
        raise LLMError("overflow", code="context_limit")

    svc = services(script)
    svc.settings.update({"agent": {"max_context_retries": 1}})
    pid = svc.storage.create_project("恢复预算", "web", "2d")["id"]
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make_agent(svc, pid, reg, max_steps=10).run("continue"))
    result = asyncio.run(make_agent(svc, pid, reg, max_steps=10).run("continue"))
    assert result.status == "incomplete" and result.termination_reason == "context_limit"
    assert result.diagnostics["context_overflow_retries"] == len(summaries) == 1
    assert writes == list(range(1, 7)) and len(requests) == 9


def test_snapshot_folds_legacy_and_incremental_checkpoints_and_rejects_gaps(tmp_path):
    journal = SessionJournal(tmp_path, IDENTITY)
    journal.append("checkpoint", {"messages": [{"n": 0}, {"n": 1}], "execution": {"step": 1}})  # 旧格式整段保存
    journal.append("checkpoint", {"base": 2, "tail": [{"n": 2}], "execution": {"step": 2}})
    journal.append("checkpoint", {"base": 1, "tail": [{"n": "压缩后"}], "execution": {"step": 3}})
    snapshot = SessionJournal.existing(journal.path).snapshot()
    assert snapshot == {"messages": [{"n": 0}, {"n": "压缩后"}], "execution": {"step": 3}}
    snapshot["messages"][0]["n"] = "已修改"  # 恢复后的原地修改不能改动日志事件
    assert journal.snapshot()["messages"][0] == {"n": 0}
    journal.append("checkpoint", {"base": 5, "tail": [], "execution": {"step": 4}})
    with pytest.raises(JournalError, match="不连续"):
        SessionJournal.existing(journal.path).snapshot()


def test_checkpoints_append_only_changed_messages_and_resume_from_folded_history(services, monkeypatch):
    reg = ToolRegistry()

    class Args(BaseModel):
        index: int
        content: str

    writes = []

    @reg.register("write", "mutation", Args)
    async def write(ctx, args):
        writes.append(args.index)
        return f"written {args.index}"

    def script(messages, tools):
        done = len(tool_results(messages))
        return reply("done") if done == 5 else reply(f"step {done}", call("write", index=done, content="x" * 3000))

    svc = services(script)
    pid = svc.storage.create_project("增量检查点", "web", "2d")["id"]
    append = SessionJournal.append

    def crash(self, kind, data):
        append(self, kind, data)
        if kind == "tool.completed" and data["key"] == "4:0":
            raise asyncio.CancelledError

    monkeypatch.setattr(SessionJournal, "append", crash)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(make_agent(svc, pid, reg, max_steps=10).run("task"))
    monkeypatch.setattr(SessionJournal, "append", append)
    seen = svc.model.requests[-1]["messages"]
    journal = SessionJournal(rollout_dir(svc.storage, pid, "run_resume"),
                             {**IDENTITY, "project_id": pid, "run_id": "run_resume"})
    checkpoints = [e["data"] for e in journal.events if e["type"] == "checkpoint"]
    assert checkpoints[0]["base"] == 0 and len(checkpoints[0]["tail"]) == 2
    # 之后的检查点只追加新消息，不再重复整段历史（每步约 3000 字符的参数只写入一次）。
    assert all(c["base"] >= 2 for c in checkpoints[1:])
    assert sum(len(json.dumps(c["tail"])) for c in checkpoints) < 2 * len(json.dumps(seen))
    assert journal.snapshot()["messages"][:len(seen)] == seen
    result = asyncio.run(make_agent(svc, pid, reg, max_steps=10).run("task"))
    assert result.status == "completed" and result.text == "done"
    # 恢复后的请求与中断前的历史逐字一致，已持久的第 5 次调用按记录回放而不重新执行。
    resumed = svc.model.requests[-1]["messages"]
    assert resumed[:len(seen)] == seen and resumed[-1]["content"] == "written 4"
    assert resumed[-1]["tool_call_id"] == resumed[-2]["tool_calls"][0]["id"] and writes == [0, 1, 2, 3, 4]
