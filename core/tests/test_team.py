import asyncio

import pytest

from conftest import call, reply, role_of, tool_results

from ruojing.runtime.team import Team
from ruojing.llm import LLMError

pytestmark = pytest.mark.usefixtures("scripted_playtesting")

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
    assert set(tasks) == {"design", "art", "game", "web_polish", "playtest", "test", "fix1_web_engineer", "playtest_1", "qa1"}
    assert tasks["test"]["depends_on"] == ["playtest"]
    assert tasks["playtest"]["depends_on"] == ["web_polish"]
    assert tasks["playtest_1"]["depends_on"] == ["fix1_web_engineer"]
    assert set(tasks["web_polish"]["depends_on"]) == {"game", "art"}
    assert all(t["status"] == "completed" for t in tasks.values())
    assert any(change["path"] == "GDD.md" for change in tasks["design"].get("changes", []))
    assert any(change["path"] == "src/main.js" for change in tasks["game"].get("changes", []))
    assert tasks["qa1"]["qa"]["passed"] is True
    assert "没有重开按钮" in tasks["fix1_web_engineer"]["instructions"]
    assert run["summary"].startswith("## 交付说明")
    assert "实现完成" in run["summary"] and "QA" in run["summary"]
    assert not any(not request["tools"] and "交付说明" in request["messages"][0]["content"]
                   for request in svc.model.requests)
    game = svc.storage.game_dir(project["id"])
    assert (game / "GDD.md").is_file() and (game / "index.html").is_file()
    # Upstream results are handed to dependent tasks.
    qa_brief = next(r for r in svc.model.requests if role_of(r["messages"]).startswith("QA"))["messages"][1]["content"]
    assert "实现完成" in qa_brief
    saved = svc.storage.find_run(run["id"])
    assert saved["status"] == "completed" and len(saved["tasks"]) == 9
    finding = next(item for item in saved["failure_evidence"]["issues"] if item["detail"] == "没有重开按钮")
    assert finding["id"] in tasks["fix1_web_engineer"]["failure_ids"]
    assert any(attempt["task_id"] == "fix1_web_engineer" for attempt in finding["attempts"])
    assert any("跨轮修复证据" in request["messages"][1]["content"] for request in svc.model.requests
               if len(request["messages"]) > 1 and isinstance(request["messages"][1].get("content"), str))
    assert svc.storage.get_project(project["id"])["preview_url"] == f"/play/{project['id']}/index.html"


def test_expert_mode_and_cancellation(services):
    svc = services(lambda m, t: None)
    started = asyncio.Event()
    gate = asyncio.Event()

    async def never(*args, **kwargs):
        started.set()
        await gate.wait()

    svc.model.chat = never
    project = svc.storage.create_project("x", "godot", "3d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "做一个宝箱模型", "expert", "modeler")
        await asyncio.wait_for(started.wait(), timeout=10)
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
    assert qa["depends_on"] == ["playtest"]
    assert run["tasks"][-2]["depends_on"] == ["design"]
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

    svc = services(scenario)
    svc.settings.update({"agent": {"max_replans": 0}})
    run = execute_run(svc)
    assert run["status"] == "failed"
    assert [t["status"] for t in run["tasks"]] == ["failed", "completed", "skipped", "skipped"]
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

    svc = services(scenario)
    svc.settings.update({"agent": {"max_replans": 0}})
    run = execute_run(svc)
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


def test_file_change_during_summary_invalidates_qa(services, monkeypatch):
    svc = services(minimal_script)
    summarize = Team._summarize

    async def changed_summary(team, run, project):
        result = await summarize(team, run, project)
        svc.storage.write_game_file(project["id"], "changed.js", "// external edit during finalization\n")
        return result

    monkeypatch.setattr(Team, "_summarize", changed_summary)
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


def test_failed_task_is_replanned_by_producer_and_run_recovers(services):
    def scenario(messages, tools):
        role, user = role_of(messages), messages[1]["content"]
        if role.startswith("制作人") and "请重新规划" in user:
            # The first recovery plan depends on the failed task and must be rejected.
            depends = ["art"] if tool_results(messages) else ["design"]
            return reply("", call("submit_plan", summary="拆小重做设计", tasks=[
                dict(id="design_retry", role="designer", title="重写设计", instructions="补完设计", depends_on=depends)]))
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="并行工作", tasks=[
                dict(id="design", role="designer", title="设计", instructions="设计"),
                dict(id="art", role="artist", title="美术", instructions="美术")]))
        if role.startswith("游戏策划") and "补完设计" not in user:
            raise LLMError("模型故障")
        return minimal_script(messages, tools)

    svc = services(scenario)
    run = execute_run(svc)
    assert run["status"] == "completed", run["error"]
    tasks = {t["id"]: t for t in run["tasks"]}
    assert tasks["design"]["status"] == "failed" and tasks["design"]["superseded"]
    assert tasks["final_qa"]["status"] == "skipped" and tasks["final_qa"]["superseded"]
    assert tasks["design_retry"]["status"] == "completed" and tasks["design_retry"]["depends_on"] == ["art"]
    assert run["final_qa_id"] == "final_qa_1"
    assert tasks["final_qa_1"]["depends_on"] == ["playtest_1"]
    assert tasks["playtest_1"]["depends_on"] == ["design_retry"]
    assert run["replans"] == [{"round": 1, "summary": "拆小重做设计", "replaced": ["design", "playtest", "final_qa"],
                               "tasks": ["design_retry", "playtest_1", "final_qa_1"]}]
    recovery = [r["messages"] for r in svc.model.requests
                if role_of(r["messages"]).startswith("制作人") and "请重新规划" in r["messages"][1]["content"]]
    assert "模型故障" in recovery[0][1]["content"] and "可以依赖已完成的任务：art" in recovery[0][1]["content"]
    assert "不能依赖未成功的旧任务" in tool_results(recovery[-1])[0]
    assert "已由补救任务替代" not in run["error"]


def test_replan_without_plan_retries_unfinished_tasks(services):
    failures = []

    def scenario(messages, tools):
        role = role_of(messages)
        if role.startswith("制作人") and "请重新规划" in messages[1]["content"]:
            return reply("想不出补救方案")
        if role.startswith("游戏策划") and not failures:
            failures.append(1)
            raise LLMError("偶发故障")
        return minimal_script(messages, tools)

    run = execute_run(services(scenario))
    assert run["status"] == "completed", run["error"]
    tasks = {t["id"]: t for t in run["tasks"]}
    assert "偶发故障" in tasks["r1_design"]["instructions"]
    assert tasks["r1_final_qa"]["depends_on"] == ["r1_playtest"]
    assert tasks["r1_playtest"]["depends_on"] == ["r1_design"]
    assert run["final_qa_id"] == "r1_final_qa"


def test_replan_budget_is_bounded(services):
    def scenario(messages, tools):
        if role_of(messages).startswith("游戏策划"):
            raise LLMError("持续故障")
        if role_of(messages).startswith("制作人") and "请重新规划" in messages[1]["content"]:
            return reply("无法补救")
        return minimal_script(messages, tools)

    svc = services(scenario)
    svc.settings.update({"agent": {"max_replans": 2}})
    run = execute_run(svc)
    assert run["status"] == "failed"
    assert [r["round"] for r in run["replans"]] == [1, 2]
    assert "持续故障" in run["error"]


def test_team_notes_are_shared_with_other_experts(services):
    def scenario(messages, tools):
        role, done = role_of(messages), tool_results(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="设计后美术", tasks=[
                dict(id="design", role="designer", title="设计", instructions="设计"),
                dict(id="art", role="artist", title="美术", instructions="美术", depends_on=["design"])]))
        if role.startswith("游戏策划"):
            return reply("设计完成") if done else reply("", call("post_note", kind="interface", text="主角精灵统一为 hero.png，64x64"))
        if role.startswith("2D 美术"):
            return reply("美术完成") if done else reply("", call("read_notes"))
        return minimal_script(messages, tools)

    svc = services(scenario)
    run = execute_run(svc)
    assert run["status"] == "completed", run["error"]
    assert [(n["task_id"], n["role"], n["kind"]) for n in run["notes"]] == [("design", "designer", "interface")]
    art = [r for r in svc.model.requests if role_of(r["messages"]).startswith("2D 美术")]
    assert "post_note" in art[0]["tools"] and "read_notes" in art[0]["tools"]
    assert "hero.png" in art[0]["messages"][1]["content"]
    assert "hero.png" in tool_results(art[-1]["messages"])[0]
    saved = svc.storage.find_run(run["id"])
    assert saved["notes"] == run["notes"]
    assert any(e["type"] == "team.note" for e in saved["events"])


def test_expert_mode_can_record_notes_for_project_memory(services):
    svc = services(minimal_script)
    run = execute_run(svc, mode="expert", role="designer")
    assert run["status"] == "completed", run["error"]
    assert all("post_note" in r["tools"] and "read_notes" in r["tools"] for r in svc.model.requests)
    assert run["notes"] == []


def test_producer_roster_is_generated_for_engine_and_team(services):
    svc = services(minimal_script)
    team = Team(svc)
    web = svc.storage.create_project("网页", "web", "2d")
    assert team._roster(web, None) in team._system(svc.roles["producer"], web, {"context": {}})
    roster = team._roster(web, None)
    assert "- web_engineer（" in roster and "- designer（" in roster
    assert "可用工具：" in roster and "report_qa" in roster
    assert "godot_engineer" not in roster and "engine_engineer" not in roster and "- producer（" not in roster
    custom = {"context": {"team": {"name": "精简", "description": "", "instructions": "", "skill_ids": [],
                                   "members": [{"role": r, "instructions": ""} for r in ("producer", "web_engineer", "qa")]}}}
    roster = team._roster(web, custom)
    assert "- web_engineer（" in roster and "- qa（" in roster and "designer" not in roster
    godot = svc.storage.create_project("引擎", "godot", "3d")
    assert "- godot_engineer（" in team._roster(godot, None) and "web_engineer" not in team._roster(godot, None)


def test_generation_roles_rank_as_longer_tasks(services):
    team = Team(services(minimal_script))
    rank = {role: team._expected_duration({"role": role}) for role in ("modeler", "artist", "sound_designer", "web_engineer")}
    assert rank["modeler"] > rank["artist"] > rank["sound_designer"] == rank["web_engineer"] == 0


def test_run_token_budget_pauses_before_first_request(services):
    svc = services(script)
    svc.build = passing_build
    svc.settings.update({"agent": {"max_run_tokens": 1}})
    project = svc.storage.create_project("运行预算", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "做一个躲避方块的网页小游戏")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["pause_reason"] == "run_token_budget"
    assert run["token_budget"]["used"] == 0
    assert run["status"] == "interrupted" and run["finished_at"] is None
    assert svc.model.requests == []
    assert not any(task["status"] == "skipped" for task in run["tasks"])
    assert not any(task["status"] == "completed" for task in run["tasks"])
