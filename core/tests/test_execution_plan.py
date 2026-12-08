import asyncio
import json
import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import playtest_rework, seed_game
from ruojing.runtime.rollout import JournalError
from ruojing.runtime.team import Team


def step(identity, title, status, evidence=None):
    return dict(id=identity, title=title, status=status, **({"evidence": evidence} if evidence else {}))


def project_with_grid(svc):
    project = svc.storage.create_project("执行计划夹具", "web", "2d")
    svc.ensure_scaffold(project["id"])
    seed_game(svc.storage.game_dir(project["id"]), "base")
    return project["id"]


@pytest.mark.parametrize("enabled", [False, True])
def test_small_requests_can_finish_without_planning(services, enabled):
    svc = services(lambda _messages, _tools: reply("完成局部检查"))
    svc.settings.update({"agent": {"execution_plan": enabled}})
    pid = project_with_grid(svc)

    async def run_request():
        team = Team(svc)
        run = team.start(pid, "检查按钮文案", mode="agent")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_request())
    assert ("update_execution_plan" in svc.model.requests[0]["tools"]) is enabled
    assert run["status"] == "completed"
    assert len(run["tasks"]) == 1 and "execution_plan" not in run["tasks"][0]


def test_plan_revisions_stay_inside_one_task_and_bind_real_evidence(services):
    read = step("read", "检查竖屏布局与工程结构", "completed")
    validate = step("validate", "检查当前工程", "in_progress")
    build = step("layout", "调整布局", "pending")
    verified = step("validate", validate["title"], "completed", ["engine_validate"])
    css = ".board { min-height: 44px; }\n"
    calls = [call("read_file", path="style.css"), call("update_execution_plan", steps=[read, build, validate]),
             call("update_execution_plan", steps=[read, verified, build]), call("engine_validate"),
             call("update_execution_plan", steps=[read, verified, build], reason="先确认旧版可校验"),
             call("write_file", path="style.css", content=css),
                 call("engine_validate"),
             call("update_execution_plan", steps=[read, step("validate", validate["title"], "completed"),
                                                  step("layout", build["title"], "completed")]),
                 call("update_execution_plan")]

    def script(messages, _tools):
        outputs = tool_results(messages)
        if len(outputs) == 3:
            assert "没有本次任务已通过的 engine_validate 记录" in outputs[-1]
        if len(outputs) == len(calls):
            assert json.loads(outputs[-1]) == json.loads(outputs[-2])
        return reply("", calls[len(outputs)]) if len(outputs) < len(calls) else reply("完成布局局部修改")

    svc = services(script)
    svc.settings.update({"agent": {"execution_plan": True}})
    pid = project_with_grid(svc)
    original = svc.storage.game_revision(pid)
    team = Team(svc)

    async def run_request():
        run = team.start(pid, "调整现有游戏的布局和回归路线", mode="agent")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_request())
    assert len(run["tasks"]) == 1 and run["status"] == "completed", run.get("error")
    task = run["tasks"][0]
    events = [item for item in svc.storage.iter_run_events(pid, run["id"]) if item["type"] == "task.execution_plan"]
    assert [item["data"]["plan"]["version"] for item in events] == [1, 2, 3]
    assert all(item["task_id"] == task["id"] for item in events)
    assert [item["id"] for item in task["execution_plan"]["steps"]] == ["read", "validate", "layout"]
    assert events[1]["data"]["plan"]["reason"] == "先确认旧版可校验"
    assert task["execution_plan"]["steps"][1]["evidence"][0]["revision"] == original
    assert team.execution_plan_revision(run) == svc.storage.game_revision(pid) != original


@pytest.mark.parametrize("event_saved", [False, True])
def test_restarts_after_durable_plan_receipt(services, monkeypatch, event_saved):
    calls = [call("read_file", path="style.css"), call("write_file", path="style.css", content="body { margin: 1px; }"),
             call("update_execution_plan", steps=[step("layout", "调整布局", "completed")]), call("engine_validate")]

    def script(messages, _tools):
        position = len(tool_results(messages))
        return reply("", calls[position]) if position < len(calls) else reply("完成")

    svc = services(script)
    svc.settings.update({"agent": {"execution_plan": True}})
    pid = project_with_grid(svc)
    team = Team(svc)

    def interrupt(run, task, plan):
        if event_saved:
            team._emit(run, "task.execution_plan", {"plan": plan, "project_revision": None},
                       task_id=task["id"], agent=task["role"])
        raise JournalError("工具回执落盘后中断")

    async def restart():
        with monkeypatch.context() as patch:
            patch.setattr(team, "_publish_execution_plan", interrupt)
            run = team.start(pid, "调整布局与控件", mode="agent")
            await team.active[run["id"]]
        rid = run["id"]
        assert run["status"] == "interrupted"
        assert run["runtime_settings"]["max_session_resumes"] == 0
        assert "execution_plan" not in run["tasks"][0]
        events = svc.storage.iter_run_events(pid, rid)
        assert sum(event["type"] == "task.execution_plan" for event in events) == int(event_saved)
        journal, = team._journals(run)
        committed = [row["data"] for row in journal.events if row["type"] == "tool.completed"
                     and row["data"].get("call", {}).get("name") == "update_execution_plan"]
        assert committed[0]["state"]["execution_plan"]["version"] == 1
        assert "execution_plan" not in journal.snapshot()["state"]

        fresh = services(script)
        restored = Team(fresh)
        await restored.restore()
        await restored.active[rid]
        run = restored.get(rid)
        events = list(fresh.storage.iter_run_events(pid, rid))
        assert run["status"] == "completed", run.get("error")
        assert len(run["tasks"]) == 1 and run["tasks"][0]["execution_plan"]["version"] == 1
        assert sum(item["type"] == "task.execution_plan" for item in events) == 1
        writes = [item for item in events if item["type"] == "file.changed" and item["data"]["path"] == "style.css"]
        assert len(writes) == 1

    asyncio.run(restart())


def test_rework_counts_changed_revision_and_same_assertion_once():
    def report(revision, label, passed, device="mobile", name="touch controls"):
        return dict(revision=revision, name=name, device=device, checks=[dict(label=label, passed=passed)])

    reports = [report("first", "build", False), report("first", "build", False),
               report("second", "build", True, device="desktop"), report("second", "build", True),
               report("second", "upgrade", False), report("second", "upgrade", True)]
    assert playtest_rework([{"playtests": reports}]) == {"playtest_rework": 1, "playtest_pending_retests": 1}
