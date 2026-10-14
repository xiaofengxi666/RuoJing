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
