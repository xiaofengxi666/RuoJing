import asyncio
import json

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


def test_result_review_is_asked_again_when_project_changes_while_waiting(services):
    from conftest import call, tool_results
    def script(messages, tools):
        if any('上游阶段' in str(m.get('content', '')) for m in messages):
            return reply("downstream")
        return reply("角色图已提交") if tool_results(messages) else reply("", call("write_file", path="hero.md", content="暖色"))
    svc = services(script)
    pid = svc.storage.create_project("产出变化重审", "web", "2d")["id"]
    async def scenario():
        team = Team(svc)
        run = team.start(pid, "确认角色图后继续", mode="expert", role="designer")
        task = team._task("hero", "designer", "角色图", "先写 hero.md")
        task["review_after"] = True
        run.update(phase="tasks", tasks=[task, team._task("next", "designer", "制作", "上游阶段已确认", ["hero"])])
        team._save(run)
        await team.active[run["id"]]
        stale = run["pending_calls"][0]
        assert stale["tool"] == "approve_task_result" and "有变化" not in stale["message"]
        count = len(svc.model.requests)
        # 用户还没点确认，工程就被改了：确认的是旧画面，不能放行下游。
        svc.storage.write_game_file(pid, "hero.md", "冷色")
        run = team.resume(run["id"], [decision(stale, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "interrupted", run["error"]
        fresh = run["pending_calls"][0]
        assert fresh["key"] != stale["key"] and "有变化" in fresh["message"]
        assert run["tasks"][1]["status"] == "pending" and len(svc.model.requests) == count
        with pytest.raises(RecoveryRequired, match="已改变"):
            team.resume(run["id"], [decision(stale, "retry")])
        run = team.resume(run["id"], [decision(fresh, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
        assert run["tasks"][1]["status"] == "completed"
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


def test_revision_survives_restart_and_only_reopens_its_expert(services):
    from conftest import call, tool_results

    feedback = "把标题改为冷蓝色"
    executions = []

    def script(messages, tools):
        prompt = next(m["content"] for m in messages if m["role"] == "user")
        if "只在最终确认后开始" in prompt:
            executions.append("downstream")
            return reply("下游完成")
        if "已完成的依赖" in prompt.split("# 用户原始需求")[0]:
            executions.append("dependency")
            return reply("上游说明")
        version = "冷蓝色" if feedback in prompt else "暖橙色"
        results = tool_results(messages)
        if version == "冷蓝色" and not results:
            executions.append(version)
            return reply("", call("read_file", path="style.md"))
        if version == "冷蓝色" and len(results) == 1:
            return reply("", call("write_file", path="style.md", content=version))
        if results:
            return reply("标题：" + version)
        executions.append(version)
        return reply("", call("write_file", path="style.md", content=version))

    svc = services(script)
    pid = svc.storage.create_project("返工", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        run = team.start(pid, "确认风格", mode="expert", role="designer")
        task = team._task("style", "designer", "交付样式", "写 style.md", ["brief"])
        task.update(review_after=True, max_stage_tokens=100000)
        run.update(phase="tasks", tasks=[team._task("brief", "designer", "已完成的依赖", "提供说明"), task,
                    team._task("next", "designer", "制作", "只在最终确认后开始", ["style"])])
        team._save(run)
        rid = run["id"]
        await team.active[rid]
        original = run["pending_calls"][0]
        before = run["token_budget"]["stages"]["style"]["used"]
        for value in ("  ", "x" * 4001):
            with pytest.raises(RecoveryRequired, match="修改意见"):
                team.resume(rid, [{**decision(original, "revise"), "value": value}])
        # Simulate process loss after the journal committed the decision, before updating the task.
        journal = next(j for j in team._journals(run) if j.identity["session_id"] == original["session_id"])
        journal.resolve(original["key"], "revise", "  " + feedback + "  ")
        team = Team(svc)
        run = team.resume(rid)
        await team.active[rid]
        for review_round in (1, 2):
            assert run["status"] == "interrupted", run["error"]
            current = run["pending_calls"][0]
            spec = json.loads(current["arguments"])
            assert (spec["review_round"], spec["review_feedback"]) == (review_round, feedback)
            reviewed = run["tasks"][1]
            assert reviewed["review_pending"] and len(reviewed["review_history"]) == review_round
            assert reviewed["review_history"][0]["result"] == "标题：暖橙色"
            assert reviewed["review_history"][0]["changes"][0]["path"] == "style.md"
            assert reviewed["result"] == "标题：冷蓝色"
            assert run["token_budget"]["stages"]["style"]["used"] > before
            assert executions == ["dependency", "暖橙色"] + ["冷蓝色"] * review_round
            assert run["tasks"][2]["status"] == "pending"
            with pytest.raises(RecoveryRequired, match="已改变"):
                team.resume(rid, [decision(original, "retry")])
            original = current
            team = Team(svc)
            if review_round == 1:
                run = team.resume(rid, [{**decision(current, "revise"), "value": feedback}])
            else:
                run = team.resume(rid, [decision(current, "retry")])
            await team.active[rid]
        assert run["status"] == "completed", run["error"]
        assert executions == ["dependency", "暖橙色", "冷蓝色", "冷蓝色", "downstream"]
        assert (svc.storage.game_dir(pid) / "style.md").read_text("utf-8") == "冷蓝色"
        assert {"task:style", "task:style:revision:1", "task:style:revision:2"} <= run["session_usage"].keys()
    asyncio.run(scenario())


def test_revision_requires_a_current_result_and_cannot_reopen_a_preflight_gate(services):
    svc = services(lambda *_: reply("第一版交付"))
    pid = svc.storage.create_project("重新查看后返工", "web", "2d")["id"]

    async def scenario():
        team = Team(svc)
        run = start_gated(team, pid)
        run["tasks"][0]["review_after"] = True
        await team.active[run["id"]]
        before = run["pending_calls"][0]
        with pytest.raises(RecoveryRequired, match="完成后确认"):
            team.resume(run["id"], [{**decision(before, "revise"), "value": "修订"}])
        run = team.resume(run["id"], [decision(before, "retry")])
        await team.active[run["id"]]
        stale = run["pending_calls"][0]
        count = len(svc.model.requests)
        svc.storage.write_game_file(pid, "outside.md", "用户自行修改工程")
        run = team.resume(run["id"], [{**decision(stale, "revise"), "value": "只适用于旧版的意见"}])
        await team.active[run["id"]]
        fresh = run["pending_calls"][0]
        assert fresh["key"] != stale["key"] and "有变化" in fresh["message"]
        assert not run["tasks"][0].get("review_history") and len(svc.model.requests) == count
        run = team.resume(run["id"], [decision(fresh, "retry")])
        await team.active[run["id"]]
        assert run["status"] == "completed", run["error"]
    asyncio.run(scenario())
