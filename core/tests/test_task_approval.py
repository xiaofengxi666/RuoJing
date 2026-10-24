import asyncio

import pytest

from conftest import reply
from ruojing.runtime.permissions import read_audit
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.task_approval import require_task_approval
from ruojing.runtime.team import Team


def start_gated(team, pid):
    # Start normally, then declare a reviewed canvas task before the scheduled
    # coroutine begins. The real scheduler, recovery and gate all remain active.
    run = team.start(pid, "确认风格后制作", mode="expert", role="designer")
    task = team._task("style", "designer", "风格确认", "采用暖色风格")
    task.update(approval=True, canvas_node_ids=["style-node"])
    run.update(phase="tasks", tasks=[task])
    team._save(run)
    return run


def decision(pending, value):
    return dict(session_id=pending["session_id"], key=pending["key"], decision=value)


def test_gate_pauses_before_any_model_call_and_survives_restart(services):
    svc = services(lambda *_: reply("已完成风格说明"))
    pid = svc.storage.create_project("阶段审批", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = start_gated(team, pid)
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        assert not svc.model.requests
        assert run["pending_calls"][0]["tool"] == "approve_task"
        restored = Team(svc)
        await restored.restore()
        assert not restored.active and not svc.model.requests
        resumed = restored.resume(run["id"], [decision(run["pending_calls"][0], "retry")])
        await restored.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["tasks"][0]["status"] == "completed"
        # Rechecking a completed gate after a restart must not ask again.
        require_task_approval(svc.storage, resumed, resumed["tasks"][0])
        records = read_audit(svc.storage, resumed)["records"]
        assert any(item["actor"] == "user" and item["decision"] == "allow" for item in records)
    asyncio.run(scenario())


def test_rejected_gate_ends_run_without_replanning_or_downstream_work(services):
    svc = services(lambda *_: pytest.fail("拒绝阶段后不能调用模型"))
    pid = svc.storage.create_project("拒绝阶段", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = start_gated(team, pid)
        run["mode"] = "team"
        run["tasks"].append(team._task("build", "web_engineer", "实现", "实现", ["style"]))
        await team.active[run["id"]]
        assert run["status"] == "interrupted"
        run = team.resume(run["id"], [decision(run["pending_calls"][0], "skip")])
        await team.active[run["id"]]
        assert run["status"] == "incomplete" and "拒绝" in run["error"]
        assert all(task["status"] == "cancelled" for task in run["tasks"])
        assert run["recovery"] == {"replans": 0, "fixes": 0}
        assert not svc.model.requests
    asyncio.run(scenario())


def test_changed_task_requires_fresh_approval(services):
    svc = services(lambda *_: reply("done"))
    pid = svc.storage.create_project("审批范围", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = start_gated(team, pid)
        await team.active[run["id"]]
        pending = run["pending_calls"][0]
        run["tasks"][0]["instructions"] = "改为冷色风格"
        run["tasks"][0]["role"] = "architect"
        team._save(run)
        run = team.resume(run["id"], [decision(pending, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "interrupted" and not svc.model.requests
        assert "冷色" in run["pending_calls"][0]["arguments"]
        with pytest.raises(RecoveryRequired, match="已改变"):
            team.resume(run["id"], [decision(pending, "retry")])
        run = team.resume(run["id"], [decision(run["pending_calls"][0], "retry")])
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
    asyncio.run(scenario())


@pytest.mark.parametrize("approve", [True, False])
def test_result_gate_persists_artifacts_and_blocks_downstream_without_rerunning(services, approve):
    from conftest import call, tool_results
    def script(messages, tools):
        if any('上游阶段' in str(m.get('content', '')) for m in messages):
            return reply("downstream")
        return reply("风格已就绪") if tool_results(messages) else reply("", call("write_file", path="style.md", content="暖色"))
    svc = services(script)
    pid = svc.storage.create_project("阶段产出确认", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = team.start(pid, "确认产出后继续", mode="expert", role="designer")
        task = team._task("style", "designer", "风格定稿", "先写 style.md")
        task["review_after"] = True
        run.update(phase="tasks", tasks=[task, team._task("next", "designer", "下一阶段", "上游阶段已确认", ["style"])])
        team._save(run)
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        assert run["tasks"][1]["status"] == "pending"
        assert (svc.storage.game_dir(pid) / "style.md").read_text("utf-8") == "暖色"
        count = len(svc.model.requests)
        pending = run["pending_calls"][0]
        assert pending["tool"] == "approve_task_result"
        restarted = Team(svc)
        await restarted.restore()
        resumed = restarted.resume(run["id"], [decision(pending, "retry" if approve else "skip")])
        await restarted.active[run["id"]]
        assert resumed["status"] == ("completed" if approve else "incomplete"), resumed["error"]
        # The completed upstream Agent must not run again; no second style write.
        if not approve:
            assert len(svc.model.requests) == count
        else:
            assert not resumed["tasks"][0]["review_pending"]
            assert resumed["tasks"][1]["status"] == "completed"
    asyncio.run(scenario())
