import asyncio

import pytest
from pydantic import ValidationError

from conftest import call, reply, tool_results
from ruojing.cli import execute, parser
from ruojing.runtime.agent import Agent
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.harness import HarnessSnapshot, load_harness
from ruojing.runtime.peer_review import schedule_reviews
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, registry
from ruojing.submissions import RunInput


async def hold(_run):
    await asyncio.Event().wait()


def test_single_agent_makes_artifact_in_one_session_without_expert_personas(services):
    def script(messages, _tools):
        if not tool_results(messages):
            return reply("", call("write_file", path="creation.txt", content="独立制作的成果"))
        return reply("已完成独立制作；尚未运行引擎。")

    svc = services(script)
    svc.settings.update({"agent": {"max_subagents": 2}})
    project = svc.storage.create_project("单智能体", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "制作一个独立成果", mode="agent", review_plan=True,
                         generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["mode"] == "agent" and run["production_route"] == "engine"
    assert [task["role"] for task in run["tasks"]] == ["agent"]
    assert set(run["session_model_calls"]) == {"task:task"}
    assert not run.get("review_plan") and not run.get("subagents")
    assert svc.storage.read_game_file(project["id"], "creation.txt") == "独立制作的成果"
    for request in svc.model.requests:
        text = "\n".join(message["content"] for message in request["messages"] if message["role"] == "system")
        assert "你是若境的创作智能体" in text
        assert "你是「若境」游戏开发专家团的一员" not in text
        assert "# 可用专家" not in text and "# 你的角色" not in text
        assert not {"delegate_task", "submit_plan", "report_qa", "report_experience", "generate_image", "generate_3d_model"} & set(request["tools"])


@pytest.mark.parametrize("engine", ["web", "godot", "unreal"])
def test_native_engine_tools_and_generation_choices_are_independent(services, engine):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    project = svc.storage.create_project("单引擎", engine, "3d")
    role = creator_role(svc.roles, engine)
    ctx = ToolContext(svc, project["id"], role="agent", state={"production_route": "engine",
                      "single_agent": True, "generation_options": {"image": True, "model3d": True}})
    agent = Agent(role, svc.model, registry, ctx, system="测试")
    assert {"write_file", "generate_image", "prepare_sprite", "generate_3d_model", "engine_validate", "engine_run"} <= set(agent.allowed_tools)
    assert not {"build_parametric_model", "render_sprites", "blender_rt_do", "review_model", "delegate_task"} & set(agent.allowed_tools)


@pytest.mark.parametrize("options,tool", [
    ({"image": False, "model3d": True}, "generate_image"),
    ({"image": True, "model3d": False}, "generate_3d_model"),
    ({"image": True, "model3d": False}, "rig_and_animate"),
])
def test_disabled_generation_is_hidden_and_denied_at_executor(services, options, tool):
    svc = services(lambda *_: pytest.fail("不能调用模型"))
    project = svc.storage.create_project("关闭生成", "web", "3d")
    ctx = ToolContext(svc, project["id"], state={"generation_options": options})
    agent = Agent(creator_role(svc.roles, "web"), svc.model, registry, ctx, system="测试")
    assert tool not in agent.allowed_tools
    assert registry.specs([tool], ctx=ctx) == []
    ok, output = asyncio.run(registry.call(ctx, tool, {}, [tool]))
    assert not ok and output.error_code == "PERMISSION_DENIED" and "用户已关闭" in output.text


def test_team_uses_only_selected_experts_and_saves_choices(services):
    svc = services(lambda *_: reply("已完成所选范围。"))
    project = svc.storage.create_project("自选成员", "web", "2d")

    async def main():
        team = Team(svc)
        run = team.start(project["id"], "修改标题颜色", mode="team", production_route="engine",
                         workflow="direct",
                         expert_roles=["web_engineer"], generation_options={"image": False, "model3d": True})
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert {task["role"] for task in run["tasks"]} == {"web_engineer"}
    assert not run.get("playtest_version") and not run.get("final_qa_id")
    saved = svc.storage.get_project(project["id"])
    assert saved["creation_mode"] == "team" and saved["expert_roles"] == ["web_engineer"]
    assert saved["generation_options"] == {"image": False, "model3d": True}


def test_selected_reviewers_are_respected_in_initial_plan_and_repairs(services):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    project = svc.storage.create_project("可选验收", "web", "2d")

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "制作一个游戏", expert_roles=["web_engineer", "playtester"],
                         production_route="engine", workflow="direct")
        try:
            team._adopt_plan(run, project, await team._plan(run, project))
            assert {task["role"] for task in run["tasks"]} == {"web_engineer", "playtester"}
            assert not run.get("final_qa_id")
            final = next(task for task in run["tasks"] if task["id"] == run["final_playtest_id"])
            final["experience"] = dict(passed=False, issues=[dict(owner="artist", severity="major", detail="修复主角配色")])
            previous_count = len(run["tasks"])
            assert team._fix_round(run, project, 1)
            assert {task["role"] for task in run["tasks"]} == {"web_engineer", "playtester"}
            assert [task["role"] for task in run["tasks"][previous_count:]] == ["web_engineer", "playtester"]
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_resume_context_keeps_frozen_choices_after_project_change(services):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    project = svc.storage.create_project("冻结配置", "unreal", "3d")

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "制作场景", mode="agent", generation_options={"image": False, "model3d": True})
        try:
            svc.storage.update_project(project["id"], generation_options={"image": True, "model3d": False})
            ctx = team._ctx(run, "task", "agent")
            assert ctx.state["generation_options"] == {"image": False, "model3d": True}
            assert ctx.delegate_task is None
            system = team._system(team._roles(run)["agent"], project, run)
            assert "Unreal" in system and "不使用 Blender" in system
            assert svc.storage.find_run(run["id"])["generation_options"] == run["generation_options"]
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_peer_repairs_only_use_selected_makers_and_reviewers(services):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    content = load_harness().content
    content["peer_review"] = dict(enabled=True, policies=[dict(
        id="selected-review", author_roles=["web_engineer"], reviewer_role="architect",
        focus="检查当前实现的接口和交互是否符合要求", paths=["src/*.js"])])
    svc.harness_snapshot = HarnessSnapshot.create("selected-review", content)
    project = svc.storage.create_project("仅选制作与互评", "web", "2d")

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "调整玩家交互", mode="team", production_route="engine",
                         workflow="direct", expert_roles=["web_engineer", "architect"],
                         harness_id=svc.harness_snapshot.id)
        try:
            team._adopt_plan(run, project, await team._plan(run, project))
            assert schedule_reviews(team, run)
            review = next(task for task in run["tasks"] if task.get("peer_review"))
            svc.storage.write_game_file(project["id"], "src/input.js", "export const ready = false;")
            revision = svc.storage.read_game_bytes_snapshot(project["id"], "src/input.js")[1]
            review.update(status="completed", peer_review_report=dict(passed=False,
                files={"src/input.js": revision}, issues=[dict(severity="major", owner="web_engineer",
                    path="src/input.js", detail="交互没有就绪，请修复初始化")]))
            assert team._fix_round(run, project, 1)
            assert schedule_reviews(team, run)
            assert {task["role"] for task in run["tasks"]} == {"web_engineer", "architect"}
            assert not run.get("final_qa_id") and not run.get("final_playtest_id")
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_selected_qa_uses_own_current_playtests_without_playtester(services):
    from test_acceptance import context, contract
    from ruojing.tools.builtin import QAArgs, report_qa
    from ruojing.runtime.tools import ToolFailure

    ctx = context(services, contract("playtest"))
    ctx.state["qa_self_playtest"] = True
    revision = ctx.services.storage.game_revision(ctx.project_id)
    entries = [dict(id=device, ok=True, device=device, revision=revision,
                    report_url="/fixture/" + device, checks=[dict(criterion_id="behavior", passed=True)])
               for device in ("desktop", "mobile")]
    ctx.state["playtests"] = {entry["id"]: entry for entry in entries}
    asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="本次 QA 自行采集的交互证据")))
    assert ctx.state["qa"]["acceptance_results"][0]["status"] == "passed"
    entries[1]["revision"] = "stale"
    with pytest.raises(ToolFailure, match="未通过"):
        asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="不能使用过期试玩")))


def test_native_custom_team_does_not_require_blender_modeler(services):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    project = svc.storage.create_project("UE 原生团队", "unreal", "3d")
    profile = dict(id="native-team", version=1, updated_at="2026-11-14T00:00:00Z",
                   name="UE 制作与检查", description="使用引擎原生能力", engine="unreal",
                   members=[dict(role=role) for role in ("producer", "engine_engineer", "qa")])

    async def main():
        team = Team(svc)
        team._execute = hold
        run = team.start(project["id"], "制作并检查 UE 场景", mode="team", workflow="default",
                         production_route="engine", development_team=profile)
        try:
            team._adopt_plan(run, project, await team._plan(run, project))
            assert {task["role"] for task in run["tasks"]} == {"engine_engineer", "qa"}
        finally:
            await team.cancel(run["id"])

    asyncio.run(main())


def test_unselected_roles_and_disabled_capabilities_cannot_enter_plan(services):
    svc = services(lambda *_: pytest.fail("不应调用模型"))
    project = svc.storage.create_project("计划约束", "web", "2d")
    ctx = ToolContext(svc, project["id"], state={"allowed_roles": ["web_engineer"],
                      "generation_options": {"image": False, "model3d": False}})
    for role, required in [("artist", []), ("web_engineer", ["image"])]:
        ok, output = asyncio.run(registry.call(ctx, "submit_plan", dict(summary="计划", tasks=[dict(
            id="make", role=role, title="制作", instructions="制作资产", requires_capabilities=required)]), ["submit_plan"]))
        assert not ok, output.text
        assert "plan" not in ctx.state


def test_plan_binds_skills_to_the_engineer_who_will_receive_the_task(services):
    svc = services(lambda *_: pytest.fail("提交计划不应调用模型"))
    project = svc.storage.create_project("跨引擎分派", "dsl", "2d")
    ctx = ToolContext(svc, project["id"], state={"allowed_roles": ["dsl_engineer"],
                      "skill_catalog": [{"id": "dsl-method", "roles": ["dsl_engineer"]}]})
    task = dict(id="build", role="godot_engineer", title="实现玩法", instructions="交付可试玩项目", skill_ids=["dsl-method"])
    ok, output = asyncio.run(registry.call(ctx, "submit_plan", dict(summary="DSL 实现", tasks=[task]), ["submit_plan"]))
    assert ok, output.text
    planned = ctx.state["plan"]["tasks"][0]
    assert planned["role"] == "godot_engineer"
    assigned = Team(svc)._planned_task(planned, project)
    assert assigned["role"] == "dsl_engineer" and assigned["skill_ids"] == ["dsl-method"]


@pytest.mark.parametrize("fields", [
    {"mode": "agent", "role": "artist"}, {"mode": "agent", "expert_roles": ["artist"]},
    {"mode": "team", "expert_roles": ["artist", "artist"]}, {"generation_options": {"image": "false"}},
])
def test_submission_rejects_conflicting_or_invalid_choices(fields):
    with pytest.raises(ValidationError):
        RunInput(prompt="制作一个游戏", **fields)


def test_all_assignable_experts_can_be_previewed_and_submitted(tmp_path, monkeypatch):
    from ruojing.runtime.creation_policy import assignable_experts
    from test_api import client

    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        http.app.state.team._execute = hold
        project = svc.storage.create_project("完整阵容", "web", "2d")
        crew = [role.id for role in assignable_experts(svc.roles, "web", "engine")]
        assert len(crew) > 12
        selection = dict(expert_roles=crew, production_route="engine", mode="team")
        preview = http.post("/api/capabilities/creation", json=dict(engine="web", **selection))
        assert preview.status_code == 200, preview.text
        run = http.post(f"/api/projects/{project['id']}/runs", json=dict(prompt="全员制作网页游戏", **selection))
        assert run.status_code == 200, run.text
        assert run.json()["expert_roles"] == crew


def test_cli_preserves_mode_engine_experts_and_generation_choices():
    class Capture:
        def submit(self, _pid, task, **_metadata):
            self.sent = task
            return {}

    core = Capture()
    execute(parser().parse_args(["submit", "project", "制作 UE 场景", "--mode", "agent",
                                "--production-route", "engine", "--no-ai-image", "--ai-3d"]), core)
    assert core.sent["mode"] == "agent" and core.sent["production_route"] == "engine"
    assert core.sent["generation_options"] == {"image": False, "model3d": True}
    execute(parser().parse_args(["submit", "project", "制作场景", "--mode", "team", "--expert", "engine_engineer",
                                "--expert", "artist"]), core)
    assert core.sent["expert_roles"] == ["engine_engineer", "artist"]


def test_api_persists_and_inherits_choices_without_changing_active_run(tmp_path, monkeypatch):
    from test_api import client

    with client(tmp_path, monkeypatch) as http:
        http.app.state.team._execute = hold
        project = http.post("/api/projects", json=dict(name="引擎与能力", engine="unreal", dimension="3d")).json()
        path = f"/api/projects/{project['id']}/runs"
        body = dict(prompt="制作一个 UE 场景", mode="agent", production_route="engine",
                    generation_options=dict(image=True, model3d=False), request_id="creation-api-run")
        first = http.post(path, json=body)
        assert first.status_code == 200, first.text
        assert http.post(path, json=body).json()["id"] == first.json()["id"]
        second = http.post(path, json=dict(prompt="调整灯光", mode="agent"))
        assert second.status_code == 200, second.text
        assert second.json()["production_route"] == "engine"
        assert second.json()["generation_options"] == dict(image=True, model3d=False)
        third = http.post(path, json=dict(prompt="安排工程师制作", mode="team", expert_roles=["engine_engineer"],
                                         generation_options=dict(image=False, model3d=True)))
        assert third.status_code == 200, third.text
        stored = http.get(f"/api/projects/{project['id']}").json()
        assert stored["expert_roles"] == ["engine_engineer"]
        assert stored["generation_options"] == dict(image=False, model3d=True)
        frozen = http.get(f"/api/runs/{first.json()['id']}").json()
        assert frozen["generation_options"] == dict(image=True, model3d=False)
        history = http.get(path).json()
        assert any(row["mode"] == "agent" and row["generation_options"] == dict(image=True, model3d=False) for row in history)
        for response in (first, second, third):
            http.post(f"/api/runs/{response.json()['id']}/cancel")
