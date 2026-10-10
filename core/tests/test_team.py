import asyncio

import pytest

from conftest import call, reply, role_of, tool_results

from ruojing.runtime.team import Team
from ruojing.llm import LLMError

PLAN = dict(summary="躲避小游戏", tasks=[
    dict(id="design", role="designer", title="GDD", instructions="写 GDD"),
    dict(id="art", role="artist", title="美术", instructions="画图", depends_on=["design"]),
    dict(id="game", role="godot_engineer", title="实现", instructions="写代码", depends_on=["design"]),
    dict(id="test", role="qa", title="测试", instructions="测", depends_on=["game", "art"]),
])


def script(messages, tools):
    role = role_of(messages)
    done = tool_results(messages)
    user = messages[1]["content"] if len(messages) > 1 else ""
    if not tools and "交付说明" in messages[0]["content"]:
        return reply("## 交付说明\n完成")
    if role.startswith("制作人"):
        return reply("提交计划", call("submit_plan", **PLAN)) if not done else reply("ok")
    if role.startswith("游戏策划"):
        return reply("", call("write_file", path="GDD.md", content="# GDD\n躲避方块")) if not done else reply("GDD 完成")
    if role.startswith("2D 美术"):
        return reply("不需要额外美术，使用代码绘制")
    if role.startswith("HTML5"):
        if not done:
            return reply("", call("read_file", path="src/main.js"))
        if len(done) == 1:
            return reply("", call("write_file", path="src/main.js", content="console.log(1);\n"),
                         call("engine_validate"))
        return reply("实现完成")
    if role.startswith("QA"):
        regression = "回归测试" in user
        if regression and not done:
            return reply("", call("engine_validate"), call("engine_run"))
        if not done or regression:
            issues = [] if regression else [dict(severity="major", detail="没有重开按钮", owner="web_engineer")]
            return reply("", call("report_qa", passed=regression, summary="结论", issues=issues))
        return reply("测试结束")
    raise AssertionError(f"unexpected role {role!r}")


def test_team_plans_runs_concurrently_and_fixes_qa_findings(services):
    svc = services(script)
    svc.build = passing_build
    project = svc.storage.create_project("躲避", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "做一个躲避方块的网页小游戏")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    tasks = {t["id"]: t for t in run["tasks"]}
    # The plan asked for a Godot engineer on a web project: the team swaps in the matching engineer.
    assert tasks["game"]["role"] == "web_engineer"
    assert set(tasks) == {"design", "art", "game", "test", "fix1_web_engineer", "qa1"}
    assert all(t["status"] == "completed" for t in tasks.values())
    assert tasks["qa1"]["qa"]["passed"] is True
    assert "没有重开按钮" in tasks["fix1_web_engineer"]["instructions"]
    assert run["summary"].startswith("## 交付说明")
    game = svc.storage.game_dir(project["id"])
    assert (game / "GDD.md").is_file() and (game / "index.html").is_file()
    # Upstream results are handed to dependent tasks.
    qa_brief = next(r for r in svc.model.requests if role_of(r["messages"]).startswith("QA"))["messages"][1]["content"]
    assert "实现完成" in qa_brief
    saved = svc.storage.find_run(run["id"])
    assert saved["status"] == "completed" and len(saved["tasks"]) == 6
    assert svc.storage.get_project(project["id"])["preview_url"] == f"/play/{project['id']}/index.html"


def test_expert_mode_and_cancellation(services):
    svc = services(lambda m, t: None)
    gate = asyncio.Event()

    async def never(*args, **kwargs):
        await gate.wait()

    svc.model.chat = never
    project = svc.storage.create_project("x", "godot", "3d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "做一个宝箱模型", "expert", "modeler")
        await asyncio.sleep(0.05)
        assert run["tasks"][0]["role"] == "modeler"
        assert await team.cancel(run["id"])
        return run

    run = asyncio.run(main())
    assert run["status"] == "cancelled"
    assert run["tasks"][0]["status"] == "cancelled"
    assert (svc.storage.game_dir(project["id"]) / "project.godot").is_file()


async def passing_build(pid, action, target=None):
    return dict(ok=True, action=action, log="测试适配器通过", artifacts=[], url=None)


def execute_run(svc, *, mode="team", role=None):
    project = svc.storage.create_project("可靠性回归", "web", "2d")
    svc.build = passing_build

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作小游戏", mode, role)
        await team.active[run["id"]]
        return run

    return asyncio.run(main())


def minimal_script(messages, tools):
    role = role_of(messages)
    if not tools:
        return reply("交付说明")
    if role.startswith("制作人"):
        return reply("", call("submit_plan", summary="最小计划", tasks=[
            dict(id="design", role="designer", title="设计", instructions="完成设计")]))
    if role.startswith("QA"):
        return reply("", call("engine_validate"), call("engine_run"),
                     call("report_qa", passed=True, summary="检查通过", issues=[]))
    return reply("任务完成")


def test_missing_qa_is_injected_and_requires_actual_checks(services):
    svc = services(minimal_script)
    run = execute_run(svc)
    assert run["status"] == "completed", run["error"]
    qa = run["tasks"][-1]
    assert qa["id"] == run["final_qa_id"]
    assert qa["depends_on"] == ["design"]
    assert set(qa["qa"]["checks"]) == {"validate", "run"}


def test_qa_that_does_not_follow_every_task_is_not_final(services):
    team = Team(services(minimal_script))
    tasks = [team._task("build", "web_engineer", "构建", ""),
             team._task("qa", "qa", "提前测试", "", ["build"]),
             team._task("final_qa", "artist", "晚到美术", "", ["qa"])]
    final_id = team._ensure_final_qa(tasks)
    assert final_id == "final_qa_1"
    assert set(tasks[-1]["depends_on"]) == {"build", "qa", "final_qa"}


def test_partial_task_failure_never_marks_run_completed(services):
    def scenario(messages, tools):
        if role_of(messages).startswith("制作人"):
            return reply("", call("submit_plan", summary="并行工作", tasks=[
                dict(id="design", role="designer", title="设计", instructions="失败"),
                dict(id="art", role="artist", title="美术", instructions="成功")]))
        if role_of(messages).startswith("游戏策划"):
            raise LLMError("模型故障")
        return minimal_script(messages, tools)

    run = execute_run(services(scenario))
    assert run["status"] == "failed"
    assert [t["status"] for t in run["tasks"]] == ["failed", "completed", "skipped"]
    assert "模型故障" in run["error"]


def test_step_limit_keeps_partial_artifacts_but_is_incomplete(services):
    def scenario(messages, tools):
        return reply("已经完成") if not tools else reply("", call("write_file", path="partial.md", content="未完"))

    svc = services(scenario)
    svc.settings.update({"agent": {"max_steps": 1}})
    run = execute_run(svc, mode="expert", role="designer")
    assert run["status"] == "incomplete"
    assert run["tasks"][0]["termination_reason"] == "max_steps"
    assert (svc.storage.game_dir(run["project_id"]) / "partial.md").is_file()


def test_required_artifact_missing_blocks_dependents_and_delivery(services):
    def scenario(messages, tools):
        if role_of(messages).startswith("制作人"):
            return reply("", call("submit_plan", summary="文件验收", tasks=[
                dict(id="design", role="designer", title="设计", instructions="写设计",
                     required_artifacts=["GDD.md"])]))
        return minimal_script(messages, tools)

    run = execute_run(services(scenario))
    assert run["status"] == "incomplete"
    assert run["tasks"][0]["termination_reason"] == "missing_artifacts"
    assert run["tasks"][-1]["status"] == "skipped"


@pytest.mark.parametrize("behavior", ["missing_report", "unverified_pass", "failed_verdict"])
def test_unaccepted_qa_never_completes_run(services, behavior):
    def scenario(messages, tools):
        if role_of(messages).startswith("QA"):
            if behavior == "missing_report" or tool_results(messages):
                return reply("测试完成")
            return reply("", call("report_qa", passed=behavior == "unverified_pass", summary="未验收",
                                 issues=[] if behavior == "unverified_pass" else [
                                     dict(severity="major", owner="web_engineer", detail="游戏不能重新开始")]))
        return minimal_script(messages, tools)

    svc = services(scenario)
    svc.settings.update({"agent": {"max_fix_rounds": 0}})
    run = execute_run(svc)
    assert run["status"] == "incomplete"
    if behavior == "failed_verdict":
        assert "QA 验收未通过" in run["error"]
    else:
        assert run["tasks"][-1]["status"] == "incomplete"


def test_failed_fix_cannot_be_hidden_by_previous_qa_report(services):
    def scenario(messages, tools):
        if role_of(messages).startswith("HTML5"):
            raise LLMError("修复失败")
        if role_of(messages).startswith("QA"):
            return reply("", call("report_qa", passed=False, summary="没有重开",
                                 issues=[dict(severity="major", owner="web_engineer", detail="缺少重开按钮")]))
        return minimal_script(messages, tools)

    run = execute_run(services(scenario))
    assert run["status"] == "failed"
    assert run["final_qa_id"] == "qa1"
    assert run["tasks"][-1]["status"] == "skipped"
    assert "修复失败" in run["error"]


def test_repair_round_limit_preserves_failed_final_verdict(services):
    def scenario(messages, tools):
        if role_of(messages).startswith("QA"):
            return reply("", call("report_qa", passed=False, summary="碰撞仍然失效",
                                 issues=[dict(severity="major", owner="web_engineer", detail="碰撞仍然失效")]))
        return minimal_script(messages, tools)

    svc = services(scenario)
    svc.settings.update({"agent": {"max_fix_rounds": 2}})
    run = execute_run(svc)
    assert run["status"] == "incomplete"
    assert run["final_qa_id"] == "qa2"
    assert len([t for t in run["tasks"] if t["role"] == "qa"]) == 3
    assert "碰撞仍然失效" in run["error"]
    assert run["summary"].startswith("本次运行未完成")


def test_file_change_during_summary_invalidates_qa(services):
    svc = None

    def scenario(messages, tools):
        if not tools:
            project = svc.storage.list_projects()[0]
            svc.storage.write_game_file(project["id"], "changed.js", "throw Error('new change')")
        return minimal_script(messages, tools)

    svc = services(scenario)
    run = execute_run(svc)
    assert run["status"] == "incomplete"
    assert "当前工程版本" in run["error"]


def test_runs_in_same_project_wait_for_previous_run(services):
    svc = services(minimal_script)
    project = svc.storage.create_project("队列", "web", "2d")

    async def main():
        team = Team(svc)
        entered = asyncio.Event()
        release = asyncio.Event()
        visited = []

        async def work(run):
            visited.append(run["id"])
            entered.set()
            await release.wait()
            team._set_status(run, "completed")

        team._execute_project = work
        first = team.start(project["id"], "first")
        await entered.wait()
        second = team.start(project["id"], "second")
        await asyncio.sleep(0)
        assert visited == [first["id"]]
        assert second["status"] == "queued"
        release.set()
        await asyncio.gather(*list(team.active.values()))
        assert visited == [first["id"], second["id"]]

    asyncio.run(main())


def test_cancel_before_execution_starts_persists_terminal_status(services):
    svc = services(minimal_script)
    project = svc.storage.create_project("立即取消", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "无需开始")
        assert await team.cancel(run["id"])
        assert run["status"] == "cancelled"
        assert run["finished_at"] is not None
        assert run["id"] not in team.active
        saved = svc.storage.find_run(run["id"])
        assert saved["status"] == "cancelled"
        assert saved["finished_at"] == run["finished_at"]
        assert not svc.model.requests
        assert not await team.cancel(run["id"])

    asyncio.run(main())
