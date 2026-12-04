"""原会话续跑与自动直出开关：默认关闭；开启后不能绕过试玩/QA，也不能重复追加步数。"""
import asyncio
import json

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.runtime.agent import STEP_LIMIT_PROMPT, Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from test_team import passing_build

RESUMED = "原会话续跑"


def resumed(messages):
    return any(RESUMED in (message.get("content") or "") for message in messages if message.get("role") == "user")


def summarizing(messages):
    return messages[-1].get("content") == STEP_LIMIT_PROMPT


def writer(finish_after=1, *, validate_after_resume=False):
    """首段写到步数用完。续跑后写 finish_after 个文件，按需校验后结束。"""
    def script(messages, tools):
        done = len(tool_results(messages))
        if not tools or summarizing(messages):
            return reply("已写入部分模块")
        if resumed(messages):
            first = next(i for i, m in enumerate(messages) if RESUMED in (m.get("content") or ""))
            later = len([m for m in messages[first:] if m["role"] == "tool"])
            if validate_after_resume and later == finish_after:
                return reply("", call("engine_validate"))
            if later >= finish_after:
                return reply("模块已完成")
        return reply("", call("write_file", path=f"part{done}.js", content=f"export const n = {done};"))
    return script


def agent_for(svc, ctx, reopen=None):
    return Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="sys", max_steps=8, reopen=reopen)


def test_agent_reopens_its_own_session_once_per_round(services):
    svc = services(writer())
    svc.settings.update({"agent": {"max_continuations": 0}})
    project = svc.storage.create_project("原会话续跑", "web", "2d")
    ctx = ToolContext(svc, project["id"], role="web_engineer", run_id="run_resume", task_id="build")
    first = asyncio.run(agent_for(svc, ctx).run("写模块"))
    assert first.status == "incomplete" and first.termination_reason == "max_steps" and first.steps == 8
    assert first.diagnostics["progress_calls"] == 8
    before = len(svc.model.requests)
    last_step = svc.model.requests[before - 2]["messages"]  # 步数上限总结之前的最后一步

    # 未要求续跑时，已结束的会话照旧直接返回结束记录。
    assert asyncio.run(agent_for(svc, ctx).run("写模块")).termination_reason == "max_steps"
    assert len(svc.model.requests) == before

    result = asyncio.run(agent_for(svc, ctx, {"round": 1, "limit": 1}).run("写模块"))
    assert result.status == "completed" and result.diagnostics["session_resumes"] == 1
    reopened = svc.model.requests[before]["messages"]
    # 原历史原样保留在请求开头（只去掉步数上限总结的要求），不重新读取工程。
    assert reopened[:len(last_step)] == last_step
    assert all(m.get("content") != STEP_LIMIT_PROMPT for m in reopened)
    assert result.usage["prompt_tokens"] > first.usage["prompt_tokens"]
    assert result.diagnostics["progress_calls"] == 9
    assert len(list(svc.storage.game_dir(project["id"]).glob("part*.js"))) == 9

    # 重启后再次执行同一轮不会再追加步数或调用模型。
    total = len(svc.model.requests)
    again = asyncio.run(agent_for(svc, ctx, {"round": 1, "limit": 1}).run("写模块"))
    assert again.status == "completed" and len(svc.model.requests) == total


def direct_web(services, engineer, **agent):
    def script(messages, tools):
        role = role_of(messages)
        assert not role.startswith("制作人"), "直出路径不需要制作人规划"
        if role.startswith("HTML5"):
            return engineer(messages, tools)
        assert role.startswith("QA"), role
        if not tool_results(messages):
            return reply("", call("read_file", path="index.html"), call("engine_validate"), call("engine_run"))
        return reply("", call("report_qa", passed=True, summary="受控验收通过", criterion_reviews=[
            dict(criterion_id="requirements", status="passed", detail="读取当前入口的受控源码证据", files=["index.html"])]))

    svc = services(script)
    svc.build = passing_build
    svc.settings.update({"agent": {"max_steps": 8, "max_continuations": 0, "auto_direct_web": True, **agent}})
    pid = svc.storage.create_project("自动直出", "web", "2d")["id"]
    # 「自动选择技术」时才会进入制作人规划；HTML 程序化路线原本就直接制作。
    svc.storage.update_project(pid, production_route="auto")
    return svc, pid


@pytest.fixture
def interaction_checks(scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    async def browser(executable, root, output, scenario):
        result = await scripted_playtesting(executable, root, output, scenario)
        result["checks"] = [dict(area=area, label=area, passed=True, actual="fixture", criterion_id="interaction")
                            for area in ("start", "controls", "progress", "ending", "restart")]
        return result
    monkeypatch.setattr(playtest, "run_scenario", browser)


def finish(svc, pid, prompt="做一个躲避方块的网页小游戏"):
    async def main():
        team = Team(svc)
        run = team.start(pid, prompt, mode="auto")
        await team.active[run["id"]]
        return run
    return asyncio.run(main())


@pytest.mark.usefixtures("interaction_checks")
def test_step_limit_resumes_in_the_same_session_without_replanning(services):
    svc, pid = direct_web(services, writer(validate_after_resume=True), max_session_resumes=1)
    run = finish(svc, pid)
    assert run["status"] == "completed", run["error"]
    assert run["routing"]["strategy"] == "focused"
    assert [task["role"] for task in run["tasks"]] == ["web_engineer", "playtester", "qa"]
    build = run["tasks"][0]
    assert build["session_resumes"] == 1 and build["diagnostics"]["session_resumes"] == 1
    assert not any(task.get("superseded") for task in run["tasks"])
    assert run["recovery"] == {"replans": 0, "fixes": 0, "session_resumes": 1}
    sessions = set(run["session_model_calls"])
    assert "plan" not in sessions and not any(key.startswith("replan:") for key in sessions)
    # 同一会话的调用记录包含首段与续跑两段，用量没有被重置。
    assert len(run["session_model_calls"]["task:build"]) > 9
    saved = svc.storage.find_run(run["id"])
    assert saved["tasks"][0]["session_resumes"] == 1


def reader(messages, tools):
    if not tools or summarizing(messages):
        return reply("只读取了工程")
    return reply("", call("read_file", path="index.html", offset=len(tool_results(messages)) + 1))


@pytest.mark.usefixtures("interaction_checks")
@pytest.mark.parametrize("engineer,settings", [
    (writer(), {"max_session_resumes": 0}),   # 开关关闭：保持原有的重新规划路径
    (reader, {"max_session_resumes": 1}),      # 只有读取、没有新进展：不在原会话续跑
])
def test_no_session_resume_when_disabled_or_without_progress(services, engineer, settings):
    svc, pid = direct_web(services, engineer, max_replans=0, **settings)
    run = finish(svc, pid)
    assert run["status"] == "incomplete"
    build = run["tasks"][0]
    assert build["termination_reason"] == "max_steps" and "session_resumes" not in build
    assert "session_resumes" not in run["recovery"]


@pytest.mark.parametrize("enabled,prompt,planned", [
    (False, "做一个躲避方块的网页小游戏", True),
    (True, "做一个躲避方块的网页小游戏", False),
    (True, "做一个高保真角色的网页小游戏", True),  # 要求真实模型时仍由制作人安排建模
])
def test_auto_direct_web_switch_only_skips_planning_when_enabled(services, enabled, prompt, planned):
    producers = []

    def script(messages, tools):
        if role_of(messages).startswith("制作人"):
            producers.append(True)
            return reply("", call("submit_plan", summary="受控计划", tasks=[
                dict(id="web", role="web_engineer", title="实现", instructions="实现玩法")]))
        return reply("受控交付")

    svc = services(script)
    svc.settings.update({"agent": {"auto_direct_web": enabled}})
    pid = svc.storage.create_project("开关", "web", "2d")["id"]
    svc.storage.update_project(pid, production_route="auto")

    async def main():
        team = Team(svc)

        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(pid, prompt, mode="auto")
        try:
            project = svc.storage.get_project(pid)
            return run, await team._plan(run, project)
        finally:
            await team.cancel(run["id"])
    run, plan = asyncio.run(main())
    assert bool(producers) is planned
    if not planned:
        assert [task["role"] for task in plan["tasks"]] == ["web_engineer"]
        assert {c["method"] for c in plan["acceptance"]["criteria"]} >= {"engine_validate", "engine_run", "playtest"}
        assert run["routing"]["strategy"] == "focused"


@pytest.mark.parametrize("existing", [False, True])
def test_auto_direct_web_keeps_changes_to_existing_files_local(services, existing):
    """直出修改已有成果时要求局部修改：实测 fix-restart 被整站重写并加了音效。新建工程仍按完整游戏制作。"""
    svc = services(lambda messages, tools: reply("受控交付"))
    svc.settings.update({"agent": {"auto_direct_web": True}})
    pid = svc.storage.create_project("局部", "web", "2d")["id"]
    svc.storage.update_project(pid, production_route="auto")
    if existing:
        svc.storage.write_game_file(pid, "index.html", "<!doctype html>")

    async def main():
        team = Team(svc)

        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(pid, "修复重开后步数不清零", mode="auto")
        try:
            return await team._plan(run, svc.storage.get_project(pid))
        finally:
            await team.cancel(run["id"])
    instructions = asyncio.run(main())["tasks"][0]["instructions"]
    assert ("只修改需求涉及的代码" in instructions) is existing
    assert ("核心循环" in instructions) is not existing
    if not existing:
        for stage in ("开始", "结算", "重开"):
            assert stage in instructions


def test_new_switches_default_off_and_validate(tmp_path):
    from ruojing.config import Settings
    settings = Settings(tmp_path / "settings.json")
    assert settings.get("agent.max_session_resumes") == 0 and settings.get("agent.auto_direct_web") is False
    for bad in ({"max_session_resumes": 4}, {"max_session_resumes": -1}, {"auto_direct_web": 1}):
        with pytest.raises(ValueError):
            settings.update({"agent": bad})
    settings.update({"agent": {"max_session_resumes": 2, "auto_direct_web": True}})
    assert json.loads((tmp_path / "settings.json").read_text("utf-8"))["agent"]["max_session_resumes"] == 2
