import asyncio
from dataclasses import replace

import pytest

from conftest import reply
from ruojing.runtime.agent import Agent
from ruojing.runtime.production_routes import blender_model_task
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team, _workflow_plan
from ruojing.runtime.tools import ToolContext, registry
from ruojing.submissions import RunInput


async def hold(_):
    await asyncio.Event().wait()


@pytest.mark.parametrize("route", ["html", "blender"])
@pytest.mark.parametrize("workflow", ["auto", "direct", "default", "custom"])
def test_selected_method_controls_high_fidelity_plan(services, route, workflow):
    svc = services(lambda *_: pytest.fail("明确选择技术的初始展示计划不应调用制作人"))
    project = svc.storage.create_project("参考图展示", "web", "3d")

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "高精度二次元角色 3D 模型网页展示，无玩法无音效", "auto",
                         workflow=workflow, workflow_steps=["model", "viewer"], production_route=route)
        try:
            plan = await team._plan(run, project)
            team._adopt_plan(run, project, plan)
            tasks = run["tasks"]
            if route == "html":
                assert not any(t["role"] == "modeler" or t.get("requires_capabilities") for t in tasks)
                assert "程序化" in team._system(svc.roles["web_engineer"], project, run)
                assert "modeler（" not in team._roster(project, run)
            else:
                model = next(t for t in tasks if t["role"] == "modeler")
                assert model["requires_capabilities"] == ["blender"]
                assert not model["optional"]
                build = next(t for t in tasks if t["role"] == "web_engineer")
                assert model["id"] in build["depends_on"]
                assert any(c["id"] == "blender_source" for c in run["acceptance"]["criteria"])
            assert tasks[-1]["role"] == "qa"
            assert any(t["role"] == "playtester" for t in tasks)
            assert svc.storage.find_run(run["id"])["production_route"] == route
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_custom_viewer_adds_blender_but_html_builds_its_model():
    project = dict(engine="web", dimension="3d")
    blender = _workflow_plan(project, "展示角色", ["viewer"], "blender")
    assert [t["role"] for t in blender["tasks"]] == ["modeler", "web_engineer"]
    assert blender["tasks"][1]["depends_on"] == ["model"]
    html = _workflow_plan(project, "展示角色", ["viewer"], "html")
    assert len(html["tasks"]) == 1
    assert "自行编写程序化模型" in html["tasks"][0]["instructions"]
    assert not html["tasks"][0]["depends_on"]


def test_default_html_game_keeps_game_scope_and_avoids_forced_3d(services):
    svc = services(lambda *_: pytest.fail("标准流程无需模型规划"))
    project = svc.storage.create_project("跳跃", "web", "2d")

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "制作平台跳跃游戏", workflow="default", production_route="html")
        try:
            plan = await team._plan(run, project)
            assert plan["acceptance"]["scope"] == "game"
            assert all(t["role"] != "modeler" for t in plan["tasks"])
            assert not any(t["id"] == "model" for t in plan["tasks"])
        finally:
            await team.cancel(run["id"])
    asyncio.run(main())


def test_route_is_inherited_but_active_run_remains_frozen(services):
    svc = services(lambda *_: reply("完成"))
    project = svc.storage.create_project("继承", "web", "3d")

    async def main():
        team = Team(svc)
        team._execute = hold
        runs = []
        try:
            runs.append(team.start(project["id"], "制作网页", production_route="html"))
            runs.append(team.start(project["id"], "修改灯光"))
            runs.append(team.start(project["id"], "改用 Blender", production_route="blender"))
            assert [r["production_route"] for r in runs] == ["html", "html", "blender"]
            assert svc.storage.get_project(project["id"])["production_route"] == "blender"
            assert team._ctx(runs[0], "repair", "web_engineer").state["production_route"] == "html"
        finally:
            for run in runs:
                await team.cancel(run["id"])
    asyncio.run(main())


@pytest.mark.parametrize("route,tool", [("html", "build_parametric_model"), ("html", "blender_rt_export"),
    ("html", "generate_3d_model"), ("html", "generate_image"), ("html", "mcp_call_tool"),
    ("blender", "generate_3d_model"), ("blender", "rig_and_animate"), ("blender", "mcp_call_tool")])
def test_forbidden_tools_are_hidden_and_rejected_even_with_allowlist(services, route, tool):
    svc = services(lambda *_: pytest.fail("不能调用模型"))
    project = svc.storage.create_project("禁止换路线", "web", "3d")
    svc.library.toggle_blender_rt(True, 1)
    ctx = ToolContext(svc, project["id"], state={"production_route": route})
    role = replace(svc.roles["modeler"], tools=["read_project", tool])
    agent = Agent(role, svc.model, registry, ctx, system="测试")
    assert tool not in agent.allowed_tools
    assert "read_project" in agent.allowed_tools
    ok, result = asyncio.run(registry.call(ctx, tool, {}, [tool]))
    assert not ok and "制作方式禁止调用" in result.text


@pytest.mark.parametrize("route,task", [
    ("html", dict(role="modeler")),
    ("html", dict(role="web_engineer", requires_capabilities=["model3d"])),
    ("blender", dict(role="modeler", requires_capabilities=["model3d"])),
    ("blender", dict(role="modeler")),
    ("blender", dict(role="web_engineer")),
    ("blender", dict(role="dsl_engineer")),
])
def test_plan_revisions_cannot_change_selected_method(services, route, task):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("重规划约束", "web", "3d")
    ctx = ToolContext(svc, project["id"], state={"production_route": route})
    args = dict(summary="重试", tasks=[dict(id="repair", title="修复", instructions="完成交付", **task)])
    ok, result = asyncio.run(registry.call(ctx, "submit_plan", args, ["submit_plan"]))
    assert not ok, result.text
    assert "plan" not in ctx.state


def test_missing_blender_is_required_and_does_not_call_generation(services, monkeypatch):
    svc = services(lambda *_: pytest.fail("Blender 未配置时不应调用模型或生成服务"))
    project = svc.storage.create_project("未配置", "web", "3d")

    async def main():
        team = Team(svc)
        team._execute = hold
        monkeypatch.setattr(team, "_capability_available", lambda _: False)
        run = team.start(project["id"], "创建展示", production_route="blender")
        try:
            task = team._planned_task(blender_model_task(), project)
            run["tasks"] = [task]
            await team._work(run, task)
            assert task["status"] == "incomplete"
            assert task["termination_reason"] == "capability_unavailable"
            assert "Blender" in task["error"]
        finally:
            await team.cancel(run["id"])
    asyncio.run(main())


def test_blender_single_expert_cannot_claim_success_without_using_blender(services, monkeypatch):
    svc = services(lambda *_: reply("模型已完成"))
    project = svc.storage.create_project("真实执行", "web", "3d")

    async def main():
        team = Team(svc)
        monkeypatch.setattr(team, "_capability_available", lambda _: True)
        run = team.start(project["id"], "Blender 制作箱子", "expert", "modeler", production_route="blender")
        await team.active[run["id"]]
        assert run["tasks"][0]["requires_capabilities"] == ["blender"]
        assert run["tasks"][0]["termination_reason"] == "missing_blender_evidence"
        assert run["status"] == "incomplete"
    asyncio.run(main())


def test_blender_export_evidence_survives_recovery(services, monkeypatch):
    from test_creation_sources import SyntheticBlender
    from ruojing.tools import builtin

    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("导出", "web", "3d")
    svc.library.toggle_blender_rt(True, 1)

    # The controlled adapter supplies both the scene revision and a valid GLB.
    rt = SyntheticBlender()
    svc.scene_observer.client_factory = lambda: rt
    monkeypatch.setattr(builtin, "_rt_client", lambda _: rt)
    ctx = ToolContext(svc, project["id"], state={"production_route": "blender"})
    ok, result = asyncio.run(registry.call(ctx, "blender_rt_export", {"name": "scene"}, ["blender_rt_export"]))
    assert ok, result.text
    assert ctx.state["blender_artifacts"] == result.artifacts
    restored = ToolContext(svc, project["id"], state={"production_route": "blender"})
    restore_state(restored, saved_state(ctx))
    assert restored.state["blender_artifacts"] == result.artifacts
    assert restored.state["production_route"] == "blender"


def test_html_model_repairs_stay_with_web_engineer(services):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("修复", "web", "3d")
    run = dict(id="run_route", project_id=project["id"], production_route="html", plan_summary="修复",
               tasks=[dict(id="qa", role="qa", qa=dict(passed=False, issues=[
                   dict(owner="modeler", severity="minor", detail="调整角色手臂曲面")]))], final_qa_id="qa")
    assert Team(svc)._fix_round(run, project, 1)
    assert any(t["role"] == "web_engineer" for t in run["tasks"])
    assert not any(t["role"] == "modeler" for t in run["tasks"])


def test_route_input_and_api_persistence(tmp_path, monkeypatch):
    from test_api import client

    assert RunInput(prompt="制作网页").production_route is None
    with pytest.raises(ValueError):
        RunInput(prompt="制作网页", production_route="unknown")
    with client(tmp_path, monkeypatch) as http:
        http.app.state.team._execute = hold
        project = http.post("/api/projects", json=dict(name="路线", engine="web", dimension="3d")).json()
        path = f"/api/projects/{project['id']}/runs"
        first = http.post(path, json=dict(prompt="制作网页", production_route="html"))
        assert first.status_code == 200, first.text
        assert first.json()["production_route"] == "html"
        second = http.post(path, json=dict(prompt="修复灯光"))
        assert second.status_code == 200, second.text
        assert second.json()["production_route"] == "html"
        assert http.get(f"/api/projects/{project['id']}").json()["production_route"] == "html"
        for run in (first.json(), second.json()):
            http.post(f"/api/runs/{run['id']}/cancel")


def test_html_route_rejects_non_web_projects(services):
    svc = services(lambda *_: reply(""))
    project = svc.storage.create_project("其他引擎", "godot", "3d")
    with pytest.raises(ValueError, match="仅支持 Web"):
        Team(svc).start(project["id"], "制作角色", production_route="html")
