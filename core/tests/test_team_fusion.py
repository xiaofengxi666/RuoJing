import asyncio
import copy
import json
from dataclasses import replace

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.config import Settings
from ruojing.llm import ChatResult, LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolRegistry
from ruojing.workspaces import WorkspaceUpdate
from test_auto_routing import focused_plan, prepare, script
from test_plan_review import until
from test_team import passing_build


FUSION = dict(enabled=True, lead_model="leader", executor_model="economy")


def enable(svc):
    svc.settings.update({"llm": {"team_fusion": FUSION}})


def test_settings_migrate_and_validate_fusion_atomically(tmp_path):
    settings = Settings(tmp_path / "settings.json")
    assert settings.get("llm.team_fusion") == dict(enabled=False, lead_model="", executor_model="")
    settings.update({"llm": {"team_fusion": {"lead_model": " leader ", "executor_model": " economy "}}})
    settings.update({"llm": {"team_fusion": {"enabled": True}}})
    assert Settings(settings.path).get("llm.team_fusion") == FUSION
    before = settings.path.read_bytes()
    for invalid in ({"lead_model": ""}, {"executor_model": "bad\nname"}, {"enabled": "yes"},
                    {"unknown": True}, {"lead_model": "x" * 201}):
        with pytest.raises(ValueError):
            settings.update({"llm": {"team_fusion": invalid}})
        assert settings.path.read_bytes() == before


@pytest.mark.usefixtures("scripted_playtesting")
@pytest.mark.parametrize("mode", ["team", "auto"])
def test_fusion_routes_planning_execution_and_qa_and_freezes_choices(services, mode):
    svc, pid = prepare(services)
    enable(svc)

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode=mode, quality="low")
        svc.settings.update({"llm": {"team_fusion": dict(enabled=False, lead_model="new", executor_model="other")}})
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["team_fusion"] == FUSION
    calls = run["session_model_calls"]
    assert {row["model"] for row in calls["plan"]} == {"leader"}
    assert {row["model"] for row in calls["task:change"]} == {"economy"}
    assert {row["model"] for row in calls["task:final_qa"]} == {"leader"}
    assert all(row["model"] == "economy" for session, rows in calls.items()
               if "playtest" in session for row in rows if row.get("source") != "tool")
    assert svc.storage.find_run(run["id"])["team_fusion"] == FUSION


@pytest.mark.usefixtures("scripted_playtesting")
def test_failed_qa_escalates_one_repair_without_resetting_budgets(services):
    svc, pid = prepare(services, fail_once=True)
    enable(svc)
    svc.settings.update({"agent": {"max_fix_rounds": 1}})

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert len(run["fusion_escalations"]) == 1
    repair = run["fusion_escalations"][0]["task_id"]
    assert {row["model"] for row in run["session_model_calls"][f"task:{repair}"]} == {"leader"}
    assert run["recovery"]["fixes"] == run["runtime_settings"]["max_fix_rounds"] == 1
    team = Team(svc)
    another = dict(id="extra", role="web_engineer", title="extra")
    team._fusion_escalate(run, [another], [dict(role="web_engineer")], "再次修复")
    assert not another.get("fusion_escalated")


@pytest.mark.usefixtures("scripted_playtesting")
def test_minor_issue_stays_with_economy_model(services):
    svc, pid = prepare(services, fail_once=True, severity="minor")
    enable(svc)

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert not run["fusion_escalations"]
    assert {row["model"] for row in run["session_model_calls"]["task:fix1_web_engineer"]} == {"economy"}


@pytest.mark.parametrize("options", [
    dict(workflow="default", production_route="engine"),
    dict(workflow="direct", production_route="html"),
    dict(workflow="custom", workflow_steps=["viewer"], production_route="html"),
    dict(workflow="default", production_route="auto", expert_roles=["web_engineer", "qa"]),
    dict(canvas_plan=focused_plan()),
])
def test_fixed_and_canvas_plans_are_reviewed_before_work(services, options):
    seen = []

    def respond(messages, tools):
        assert role_of(messages).startswith("制作人")
        if not tool_results(messages):
            return reply("", call("read_project"))
        template = json.loads(messages[1]["content"].split("固定流程：", 1)[1])
        seen.append(copy.deepcopy(template))
        template["tasks"][0]["decision_ids"] = [recalled]
        return reply("", call("submit_plan", **template))

    svc = services(respond)
    enable(svc)
    pid = svc.storage.create_project("固定流程", "web", "2d")["id"]
    recalled = svc.storage.memory.add(pid, "核对第一关的跳跃距离")["id"]
    options = copy.deepcopy(options)
    if "canvas_plan" in options:
        original = svc.storage.memory.add(pid, "保留重开操作")["id"]
        workspace = svc.workspaces.get(pid)
        svc.workspaces.update(pid, WorkspaceUpdate(**workspace["policy"], expected_version=workspace["version"],
                                                   skill_presets=["tower-defense"]))
        options["canvas_plan"]["tasks"][0].update(model="explicit-code", skill_ids=["craft-tower-defense-waves"],
                                                  tools=[], decision_ids=[original])

    async def main():
        team = Team(svc)
        run = team.start(pid, "按指定步骤制作", review_plan=True, quality="low", **options)
        await until(lambda: run["status"] == "awaiting_approval" or run["status"] in {"failed", "incomplete"})
        assert run["status"] == "awaiting_approval", run["error"]
        assert not run["tasks"]
        assert seen
        proposal = run["proposal"]["plan"]
        assert proposal["acceptance"] == seen[0].get("acceptance", proposal["acceptance"])
        task = proposal["tasks"][0]
        assert recalled in task["decision_ids"]
        if "canvas_plan" in options:
            assert task["model"] == "explicit-code" and task["skill_ids"] == ["craft-tower-defense-waves"] and task["tools"] == []
            assert task["decision_ids"] == [original, recalled]
        assert all(row["model"] == "leader" for row in run["session_model_calls"]["plan:lead"])
        await team.shutdown()

    asyncio.run(main())


@pytest.mark.parametrize("fixed", [False, True])
def test_leader_failure_cannot_fall_back_to_unreviewed_work(services, fixed):
    svc = services(lambda *_: reply("尚未提交计划"))
    enable(svc)
    svc.settings.update({"agent": {"max_replans": 0}})
    pid = svc.storage.create_project("规划失败", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "先规划再制作", workflow="default" if fixed else "auto", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] in {"failed", "incomplete"}
    assert not run["tasks"]
    assert all(request["model"] == "leader" for request in svc.model.requests)


@pytest.mark.usefixtures("scripted_playtesting")
@pytest.mark.parametrize("fixed", [False, True])
def test_restart_preserves_fusion_and_does_not_repeat_planning(services, fixed):
    svc, pid = prepare(services)
    enable(svc)

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", review_plan=True, quality="low",
                         canvas_plan=focused_plan() if fixed else None)
        await until(lambda: run["status"] == "awaiting_approval")
        before = len(svc.model.requests)
        await team.shutdown()
        svc.settings.update({"llm": {"team_fusion": {"enabled": False}}})
        restored = Team(svc)
        await restored.restore()
        resumed = restored.runs[run["id"]]
        await until(lambda: resumed["status"] == "awaiting_approval")
        assert len(svc.model.requests) == before
        restored.decide_plan(run["id"], "approve")
        await restored.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["team_fusion"] == FUSION
        assert {row["model"] for row in resumed["session_model_calls"]["task:change"]} == {"economy"}

    asyncio.run(main())


def test_fusion_requires_explicit_qa_and_excludes_single_expert(services):
    svc = services(lambda *_: reply("单专家完成"))
    enable(svc)
    pid = svc.storage.create_project("选择专家", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        with pytest.raises(ValueError, match="勾选 QA"):
            team.start(pid, "只选工程师", expert_roles=["web_engineer"])
        run = team.start(pid, "只做设计说明", mode="expert", role="designer", quality="low")
        await team.active[run["id"]]
        assert "team_fusion" not in run
        assert all(request["model"] != "leader" for request in svc.model.requests)

    asyncio.run(main())


def test_auth_failure_does_not_escalate_makers(services):
    def respond(messages, tools):
        if role_of(messages).startswith("制作人"):
            plan = focused_plan()
            if "recovery" in messages[0]["content"] or "补救" in messages[1]["content"]:
                plan["tasks"][0]["id"] = "retry"
            return reply("", call("submit_plan", **plan))
        raise LLMError("认证失败", code="authentication", status=401)

    svc = services(respond)
    enable(svc)
    pid = svc.storage.create_project("认证失败", "web", "2d")["id"]

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] != "completed"
    assert not run["fusion_escalations"]


@pytest.mark.usefixtures("scripted_playtesting")
def test_capacity_failure_escalates_only_the_replacement_task(services):
    normal = script()

    def respond(messages, tools):
        if role_of(messages).startswith("制作人") and "补救" in messages[1]["content"]:
            plan = focused_plan()
            plan["tasks"][0].update(id="repair", title="接管速度修复")
            return reply("", call("submit_plan", **plan))
        if role_of(messages).startswith("HTML5") and "接管速度修复" not in messages[1]["content"] and tools:
            return ChatResult(content="", usage=dict(prompt_tokens=10, completion_tokens=0))
        return normal(messages, tools)

    svc = services(respond)
    svc.build = passing_build
    enable(svc)
    pid = svc.storage.create_project("能力升级", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "settings.json", '{"speed":3,"restart":true}')

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["recovery"]["replans"] == 1
    assert run["fusion_escalations"][0]["task_id"] == "repair"
    assert {row["model"] for row in run["session_model_calls"]["task:repair"]} == {"leader"}
    assert {row["model"] for row in run["session_model_calls"]["task:change"]} == {"economy"}


def test_lead_summary_uses_economy_without_claiming_completion(services):
    svc = services(lambda messages, tools: reply("", call("read_project")) if tools else reply("工作尚未完成"))
    pid = svc.storage.create_project("摘要路由", "web", "2d")["id"]
    from ruojing.runtime.tools import registry
    ctx = ToolContext(svc, pid, state={"team_fusion": FUSION})
    result = asyncio.run(Agent(svc.roles["qa"], svc.model, registry, ctx, system="s", max_steps=1).run("核对项目"))
    assert result.status == "incomplete"
    assert [request["model"] for request in svc.model.requests] == ["leader", "economy"]


def test_parallel_review_and_explicit_maker_models_do_not_leak(services):
    svc = services(lambda *_: reply("done"))
    pid = svc.storage.create_project("并发路由", "web", "2d")["id"]

    async def run(review):
        ctx = ToolContext(svc, pid, state={"team_fusion": FUSION, "fusion_supervision": review,
                                         "model_override": "explicit-code"})
        return await Agent(replace(svc.roles["web_engineer"], tools=[]), svc.model, ToolRegistry(), ctx, system="s").run("检查")

    async def main():
        results = await asyncio.gather(run(False), run(True))
        assert [result.model_calls[0]["model"] for result in results] == ["explicit-code", "leader"]

    asyncio.run(main())
