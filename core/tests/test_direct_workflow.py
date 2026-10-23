import asyncio

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.acceptance import normalize_contract
from ruojing.runtime.scheduler import execute
from ruojing.runtime.team import Team, _is_presentation_request
from ruojing.runtime.workflows import direct_plan
from ruojing.submissions import RunInput
from ruojing.tools.builtin import PlannedTask


@pytest.mark.parametrize("prompt,presentation", [
    ("根据参考图制作洛茜 3D 模型网页展示，无玩法、无音效", True),
    ("制作一个公司官网", True),
    ("制作游戏角色 3D 展示页，不需要玩法", True),
    ("网页小游戏，展示得分并支持重开", False),
    ("HTML 3D 战斗游戏，展示人物模型", False),
])
def test_direct_scope_matches_request(prompt, presentation):
    assert _is_presentation_request(prompt) is presentation
    plan = direct_plan({"engine": "web"}, prompt, presentation=presentation)
    assert [t["role"] for t in plan["tasks"]] == ["web_engineer"]
    assert plan["acceptance"] == normalize_contract(plan["acceptance"], "web")
    assert plan["acceptance"]["scope"] == ("presentation" if presentation else "game")
    assert {c["method"] for c in plan["acceptance"]["criteria"]} >= {"source_review", "playtest", "engine_validate", "engine_run"}
    assert plan["acceptance"]["web_coverage"]["devices"] == ["desktop", "mobile"]
    if presentation:
        assert plan["acceptance"]["web_coverage"]["areas"] == ["controls", "layout"]


def test_direct_existing_game_retains_regression():
    plan = direct_plan({"engine": "web", "source": "existing"}, "修改游戏跳跃手感", presentation=False)
    assert plan["acceptance"]["scope"] == "increment"
    assert any(c["regression"] and c["required"] for c in plan["acceptance"]["criteria"])


@pytest.mark.parametrize("workflow,mode", [("direct", "team"), ("auto", "auto"), ("auto", "team")])
def test_viewer_skips_producer_but_keeps_actual_verification(services, workflow, mode):
    svc = services(lambda *_: pytest.fail("纯展示初始计划不应请求模型"))
    project = svc.storage.create_project("展示", "web", "3d")

    async def main():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(project["id"], "使用参考图制作洛茜 3D 网页展示，无游戏玩法", mode, workflow=workflow)
        try:
            plan = await team._plan(run, project)
            team._adopt_plan(run, project, plan)
            assert [t["role"] for t in run["tasks"]] == ["web_engineer", "playtester", "qa"]
            assert run["routing"]["strategy"] == "focused"
            assert run["tasks"][-1]["depends_on"] == [run["final_playtest_id"]]
            assert run["acceptance"]["scope"] == "presentation"
            assert "程序化建模" in run["tasks"][0]["instructions"]
            assert svc.storage.find_run(run["id"])["workflow"] == workflow
        finally:
            await team.cancel(run["id"])
    asyncio.run(main())


def test_high_fidelity_asset_is_not_silently_downgraded(services):
    svc = services(lambda *_: pytest.fail("明确资产请求应使用资产计划"))
    project = svc.storage.create_project("高保真", "web", "3d")

    async def main():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(project["id"], "网页展示参考图高保真角色 3D 模型", "auto")
        try:
            plan = await team._plan(run, project)
            model = plan["tasks"][0]
            assert model["role"] == "modeler"
            assert model["requires_capabilities"] == ["model3d"]
            assert not model.get("optional")
            assert all(c.get("required", True) for c in plan["acceptance"]["criteria"])
        finally:
            await team.cancel(run["id"])
    asyncio.run(main())


@pytest.mark.parametrize("role", ["qa", "playtester", "web_engineer", "designer"])
def test_implementation_and_verification_cannot_be_optional(role):
    with pytest.raises(ValueError, match="实现与验收不能跳过"):
        PlannedTask(id="task", role=role, title="不可跳过", instructions="完成必需任务", optional=True,
                    requires_capabilities=["image"], fallback="略过")


def test_optional_assets_require_a_capability_and_a_fallback():
    task = dict(id="art", role="artist", title="可选美术", instructions="绘制背景", optional=True)
    for extra in ({}, {"requires_capabilities": ["image"]}, {"fallback": "代码绘制"},
                  {"requires_capabilities": ["image"], "fallback": "  "}):
        with pytest.raises(ValueError):
            PlannedTask(**task, **extra)


@pytest.mark.parametrize("optional", [True, False])
def test_missing_capability_only_skips_explicit_optional_task(services, optional):
    def script(messages, tools):
        if not tools:
            return reply("交付摘要")
        if role_of(messages).startswith("制作人"):
            return reply("", call("submit_plan", summary="可选背景与网页", tasks=[
                dict(id="art", role="artist", title="外部背景", instructions="生成背景图", optional=optional,
                     requires_capabilities=["image"], fallback="工程师用 Canvas 绘制背景",
                     required_artifacts=["assets/background.png"]),
                dict(id="build", role="web_engineer", title="网页", instructions="实现页面", depends_on=["art"],
                     required_artifacts=["index.html"]),
            ], acceptance=dict(goal="交付含背景的网页", scope="presentation", criteria=[
                dict(id="validate", description="工程可校验", method="engine_validate", procedure="运行校验"),
                dict(id="run", description="页面可运行", method="engine_run", procedure="运行网页"),
            ])))
        if role_of(messages).startswith("QA"):
            return reply("", call("engine_validate"), call("engine_run"), call("report_qa", passed=True, summary="检查通过"))
        assert role_of(messages).startswith("HTML5")
        assert "工程师用 Canvas 绘制背景" in messages[1]["content"]
        return reply("受控工程师完成替代背景")

    svc = services(script)
    svc.settings.update({"agent": {"max_replans": 0, "max_fix_rounds": 0}})
    project = svc.storage.create_project("跳过能力", "web", "2d")
    async def build(pid, action, target=None):
        return dict(ok=True, action=action, log="受控引擎", artifacts=[])
    svc.build = build

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作交互作品")
        await team.active[run["id"]]
        return team, run
    team, run = asyncio.run(main())
    tasks = {t["id"]: t for t in run["tasks"]}
    assert tasks["art"]["termination_reason"] == "capability_unavailable"
    assert tasks["art"]["status"] == ("skipped" if optional else "incomplete")
    assert tasks["build"]["status"] == ("completed" if optional else "skipped")
    assert run["status"] == ("completed" if optional else "incomplete"), run["error"]
    assert run["recovery"]["replans"] == 0
    assert svc.storage.find_run(run["id"])["tasks"][0]["requires_capabilities"] == ["image"]
    if optional:
        assert "已跳过" in run["summary"]
        assert team._delivery_state(run) == ("completed", "")


@pytest.mark.parametrize("status,reason", [("failed", "model_error"), ("skipped", "upstream_failed"), ("incomplete", "max_steps")])
def test_optional_execution_failures_still_block_downstream(status, reason):
    tasks = [dict(id="asset", depends_on=[], status=status, termination_reason=reason, optional=True,
                  requires_capabilities=["image"], fallback="代码绘制"),
             dict(id="build", depends_on=["asset"], status="pending")]
    async def worker(_):
        pytest.fail("执行失败不能被当作未配置能力而放行")
    asyncio.run(execute(tasks, worker, limit=1))
    assert tasks[1]["status"] == "skipped"


def test_direct_input_and_engine_constraints(services):
    assert RunInput(prompt="制作网页", workflow="direct").workflow == "direct"
    for extra in ({"mode": "expert", "role": "artist"}, {"team_id": "custom"}):
        with pytest.raises(ValueError, match="快速直出"):
            RunInput(prompt="制作网页", workflow="direct", **extra)
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("其他引擎", "godot", "3d")
    with pytest.raises(ValueError, match="仅支持 Web"):
        Team(svc).start(project["id"], "制作展示", workflow="direct")


def test_direct_run_finishes_with_qa_and_both_device_evidence(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    async def browser(executable, root, output, scenario):
        result = await scripted_playtesting(executable, root, output, scenario)
        result["checks"] = [dict(area=area, label=area, passed=True, actual="fixture", criterion_id="interaction")
                            for area in ("controls", "layout")]
        return result
    monkeypatch.setattr(playtest, "run_scenario", browser)

    def script(messages, tools):
        role = role_of(messages)
        assert not role.startswith("制作人"), "快速直出不需要规划或总结模型调用"
        if role.startswith("HTML5"):
            assert "review_playtest" in {t["function"]["name"] for t in tools}
            return reply("受控工程师交付")
        assert role.startswith("QA")
        if not tool_results(messages):
            return reply("", call("read_file", path="index.html"), call("engine_validate"), call("engine_run"))
        return reply("", call("report_qa", passed=True, summary="受控验收通过", criterion_reviews=[
            dict(criterion_id="requirements", status="passed", detail="读取当前入口的受控源码证据", files=["index.html"])]))

    svc = services(script)
    async def build(pid, action, target=None):
        return dict(ok=True, action=action, log="受控引擎", artifacts=[])
    svc.build = build
    project = svc.storage.create_project("直出验收", "web", "3d")
    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作一个 3D 网页展示", workflow="direct")
        await team.active[run["id"]]
        return run
    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert [task["role"] for task in run["tasks"]] == ["web_engineer", "playtester", "qa"]
    experience = run["tasks"][1]["experience"]
    assert {entry["device"] for entry in experience["evidence"]} == {"desktop", "mobile"}
    assert all(row["status"] == "passed" for row in run["tasks"][2]["qa"]["acceptance_results"])
    assert run["recovery"] == {"replans": 0, "fixes": 0}


def test_configured_optional_capability_runs_normally(services, monkeypatch):
    svc = services(lambda *_: reply("资产任务已执行"))
    project = svc.storage.create_project("可用能力", "web", "2d")
    async def main():
        team = Team(svc)
        monkeypatch.setattr(team, "_capability_available", lambda _: True)
        async def hold(_):
            await asyncio.Event().wait()
        team._execute = hold
        run = team.start(project["id"], "制作背景")
        task = team._planned_task(dict(id="art", role="artist", title="可选背景", instructions="制作背景",
            optional=True, requires_capabilities=["image"], fallback="程序绘图"), project)
        run["tasks"] = [task]
        try:
            await team._work(run, task)
            assert task["status"] == "completed"
            assert task["result"] == "资产任务已执行"
        finally:
            await team.cancel(run["id"])
    asyncio.run(main())


def test_direct_workflow_reaches_run_api(tmp_path, monkeypatch):
    from test_api import client
    with client(tmp_path, monkeypatch) as http:
        async def hold(_):
            await asyncio.Event().wait()
        http.app.state.team._execute = hold
        project = http.post("/api/projects", json={"name": "直出 API", "engine": "web", "dimension": "3d"}).json()
        response = http.post(f"/api/projects/{project['id']}/runs", json={"prompt": "制作展示网页", "workflow": "direct"})
        assert response.status_code == 200, response.text
        run = response.json()
        assert run["workflow"] == "direct"
        assert http.post(f"/api/runs/{run['id']}/cancel").status_code == 200
        invalid = http.post(f"/api/projects/{project['id']}/runs", json={"prompt": "制作展示网页", "workflow": "direct", "mode": "expert", "role": "artist"})
        assert invalid.status_code == 422
