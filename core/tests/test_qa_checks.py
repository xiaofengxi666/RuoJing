import asyncio

import pytest

from ruojing.runtime.tools import ToolContext, registry


def test_plan_rejects_file_deliverables_for_read_only_qa_and_accepts_correction(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("可执行计划", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="producer")
    plan = dict(summary="QA 验收", tasks=[dict(id="qa", role="qa", title="验收", instructions="检查并提交报告",
                                             required_artifacts=["QA_REPORT.md"])])

    async def main():
        ok, output = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert not ok and "没有写文件权限" in output.text and "report_qa" in output.text
        assert "plan" not in ctx.state
        plan["tasks"][0]["required_artifacts"] = []
        ok, _ = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert ok and ctx.state["plan"]["tasks"][0]["required_artifacts"] == []

    asyncio.run(main())


def test_plan_rejects_shared_artifacts_without_dependency_path(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("产出归属", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="producer")
    plan = dict(summary="两个任务写同一入口", tasks=[
        dict(id="core", role="web_engineer", title="核心玩法", instructions="实现玩法", required_artifacts=["src/main.js"]),
        dict(id="ui", role="web_engineer", title="界面", instructions="实现界面", required_artifacts=["src\\main.js"]),
        dict(id="art", role="artist", title="美术", instructions="制作资产")])

    async def main():
        ok, output = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert not ok and "core" in output.text and "ui" in output.text and "depends_on" in output.text
        assert "plan" not in ctx.state
        # 经由其他任务的间接依赖同样确定了先后顺序。
        plan["tasks"][2]["depends_on"] = ["core"]
        plan["tasks"][1]["depends_on"] = ["art"]
        ok, _ = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert ok and len(ctx.state["plan"]["tasks"]) == 3

    asyncio.run(main())


def test_owned_file_survives_planning_and_blocks_an_independent_batch_edit(services, monkeypatch):
    from ruojing.runtime.team import Team
    from ruojing.storage import FileConflictError

    svc = services(lambda m, t: None)
    project = svc.storage.create_project("并行代码文件归属", "web", "2d")
    pid = project["id"]
    team = Team(svc)
    ctx = ToolContext(svc, pid, role="producer")
    tasks = [dict(id="owner", role="web_engineer", title="拆分代码", instructions="移除旧文件", owned_files=["src/old.js"]),
             dict(id="peer", role="web_engineer", title="布局", instructions="改布局", required_artifacts=["src\\old.js"]),
             dict(id="join", role="web_engineer", title="接入", instructions="接入接口", depends_on=["owner", "peer"])]
    plan = dict(tasks=tasks, summary="并行改动")
    svc.storage.write_game_file(pid, "src/old.js", "old")

    async def main():
        ok, output = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert not ok and "owner" in output.text and "peer" in output.text
        tasks[1]["required_artifacts"] = ["layout.css"]
        tasks[2]["owned_files"] = ["res://src/old.js"]
        ok, output = await registry.call(ctx, "submit_plan", plan, svc.roles["producer"].tools)
        assert ok, output.text
        records = [team._planned_task(task, project) for task in ctx.state["plan"]["tasks"]]
        assert records[0]["owned_files"] == ["src/old.js"] and "owned_files" not in records[1]
        run = dict(id="run_owned", project_id=pid, tasks=records, mode="expert")
        # Exercise the same storage preflight as the built-in batch and deletion tools.
        checked = asyncio.Event()
        async def worker(run, task):
            if task["id"] == "peer":
                _, version = svc.storage.read_game_file_snapshot(pid, "src/old.js")
                with pytest.raises(FileConflictError, match="owner"):
                    svc.storage.apply_game_changes(pid, [("new.js", b"partial", None)], [("res://src/old.js", version)])
                assert not (svc.storage.game_dir(pid) / "new.js").exists()
                svc.storage.write_game_file(pid, "layout.css", "")
                checked.set()
            elif task["id"] == "owner":
                await asyncio.wait_for(checked.wait(), 3)
                _, version = svc.storage.read_game_file_snapshot(pid, "src/old.js")
                svc.storage.delete_game_file(pid, "src/old.js", expected_revision=version)
                assert not team._missing_artifacts(run, task)
            else:
                svc.storage.write_game_file(pid, "src/old.js", "handoff", expected_revision=None)
            task["status"] = "completed"

        monkeypatch.setattr(team, "_work", worker)
        monkeypatch.setattr(team, "_task_changed", lambda run, task: None)
        await team._run_tasks(run)
        assert all(task["status"] == "completed" for task in records), records
        assert svc.storage.read_game_file_snapshot(pid, "src/old.js")[0] == "handoff"
        retry = team._retry_plan(run, records[:1], 1)["tasks"][0]
        assert retry["owned_files"] == ["src/old.js"]

    asyncio.run(main())


@pytest.mark.parametrize("followup", ["fix", "steer"])
def test_file_ownership_survives_resume_and_allows_a_later_plan(services, monkeypatch, followup):
    from ruojing.runtime.team import Team

    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("归属恢复", "web", "2d")["id"]
    team = Team(svc)
    owner = team._task("owner", "web_engineer", "玩法", "维护玩法入口")
    owner.update(owned_files=["main.js"], status="completed")
    sibling = team._task("layout", "web_engineer", "布局", "恢复后继续实现布局")
    run = dict(id="run_resumed_owner", project_id=pid, tasks=[owner, sibling], mode="expert")
    svc.storage.write_game_file(pid, "main.js", "original")

    async def worker(_, task):
        svc.storage.write_game_file(pid, "main.js", task["id"])
        task["status"] = "completed"

    monkeypatch.setattr(team, "_work", worker)
    monkeypatch.setattr(team, "_task_changed", lambda run, task: None)

    async def scenario():
        await team._run_tasks(run)
        assert sibling["status"] == "failed" and "owner" in sibling["error"]
        assert svc.storage.read_game_file_snapshot(pid, "main.js")[0] == "original"

        next_task = team._task("revise", "web_engineer", "调整玩法", "修改玩法入口")
        if followup == "fix":
            next_task["recovery_round"] = "fix:1"
        else:
            run["steering"] = [dict(seq=1, status="scheduled", tasks=["revise"])]
        run["tasks"].append(next_task)
        await team._run_tasks(run)
        assert next_task["status"] == "completed"
        assert svc.storage.read_game_file_snapshot(pid, "main.js")[0] == "revise"

    asyncio.run(scenario())


def test_passing_qa_requires_current_successful_engine_evidence(services):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("QA", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "main.js", "// original")
    ctx = ToolContext(svc, pid, role="qa")
    allowed = svc.roles["qa"].tools

    async def build(pid, action, target=None):
        return dict(ok=True, action=action, log="实际检查结果", artifacts=[], url=None)

    svc.build = build

    async def main():
        report = dict(passed=True, summary="通过", issues=[])
        ok, _ = await registry.call(ctx, "report_qa", report, allowed)
        assert not ok and "qa" not in ctx.state
        await registry.call(ctx, "engine_validate", {}, allowed)
        ok, _ = await registry.call(ctx, "report_qa", report, allowed)
        assert not ok
        await registry.call(ctx, "engine_run", {}, allowed)
        ok, _ = await registry.call(ctx, "report_qa", report, allowed)
        assert ok and ctx.state["qa"]["passed"]
        svc.storage.write_game_file(pid, "main.js", "// edited after validation")
        ok, output = await registry.call(ctx, "report_qa", report, allowed)
        assert not ok and "当前工程版本" in output.text

    asyncio.run(main())


@pytest.mark.parametrize("behavior", ["failed", "changed", "exception", "validate_only"])
def test_failed_changed_or_interrupted_engine_check_cannot_pass(services, behavior):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("QA", "web", "2d")["id"]
    ctx = ToolContext(svc, pid, role="qa")
    allowed = svc.roles["qa"].tools

    async def build(pid, action, target=None):
        if behavior == "exception":
            raise RuntimeError("检查进程异常")
        if behavior == "changed":
            svc.storage.write_game_file(pid, "main.js", action)
        return dict(ok=behavior != "failed", action="validate" if behavior == "validate_only" else action,
                    log="日志", artifacts=[], url=None)

    svc.build = build

    async def main():
        # Even an old success must be removed when a new invocation fails.
        ctx.state["engine_checks"] = {"validate": {"ok": True, "revision": svc.storage.game_revision(pid)}}
        await registry.call(ctx, "engine_validate", {}, allowed)
        await registry.call(ctx, "engine_run", {}, allowed)
        ok, _ = await registry.call(ctx, "report_qa", dict(passed=True, summary="通过"), allowed)
        assert not ok and "qa" not in ctx.state

    asyncio.run(main())
