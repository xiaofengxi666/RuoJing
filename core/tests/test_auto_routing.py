import asyncio
import copy

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.config import Settings
from ruojing.llm import LLMError
from ruojing.runtime.routing import needs_escalation, plan_route
from ruojing.runtime.team import Team
from test_plan_review import until
from test_team import passing_build


def focused_plan():
    return dict(summary="只调整速度，保留重开", tasks=[dict(id="change", role="web_engineer",
        title="调整移动速度", instructions="读取 settings.json，将 speed 改为 5，保留 restart。",
        required_artifacts=["settings.json"])], acceptance=dict(goal="调整速度并保留重开", scope="increment", criteria=[
        dict(id="speed", description="速度改为 5", method="source_review", procedure="读取 settings.json，speed 为 5"),
        dict(id="restart", description="保留重开配置", method="source_review", procedure="读取 settings.json，restart 仍为 true",
             regression=True)]))


def script(*, fail_once=False, fake_qa=False, severity="major"):
    failures = 0

    def respond(messages, tools):
        nonlocal failures
        role, done = role_of(messages), tool_results(messages)
        if not tools:
            return reply("交付说明")
        if role.startswith("制作人"):
            return reply("", call("submit_plan", **focused_plan()))
        if role.startswith("HTML5"):
            if not done:
                return reply("", call("read_file", path="settings.json"))
            if len(done) == 1:
                return reply("", call("write_file", path="settings.json", content='{"speed":5,"restart":true}'),
                             call("engine_validate"))
            return reply("速度已调整，重开配置已保留")
        if role.startswith("QA"):
            if fake_qa:
                return reply("我认为已经通过")
            if not done:
                return reply("", call("read_file", path="settings.json"), call("engine_validate"), call("engine_run"))
            reviews = [dict(criterion_id=key, status="passed", detail="已读取当前配置并核对", files=["settings.json"])
                       for key in ("speed", "restart")]
            if fail_once and failures == 0:
                failures += 1
                # 轻微问题场景：验收项均已核对，仅额外指出一处瑕疵；未逐项核对时程序会自动补记 major 问题。
                return reply("", call("report_qa", passed=False, summary="需要修复", issues=[dict(
                    severity=severity, owner="web_engineer", detail="需要复核速度设置")],
                    criterion_reviews=reviews if severity == "minor" else []))
            return reply("", call("report_qa", passed=True, summary="速度和回归配置已核对", criterion_reviews=reviews))
        raise AssertionError(role)
    return respond


def prepare(services, **options):
    svc = services(script(**options))
    svc.build = passing_build
    svc.settings.update({"llm": {"model": "default", "role_models": {"qa": "verify", "summary": "summary"},
        "task_models": {"routing": "route", "focused": "small-code", "complex": "strong-code"}}})
    pid = svc.storage.create_project("局部修改", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    svc.storage.write_game_file(pid, "settings.json", '{"speed":3,"restart":true}')
    return svc, pid


@pytest.mark.usefixtures("scripted_playtesting")
def test_auto_focused_preserves_real_gates_and_records_model_usage(services):
    svc, pid = prepare(services)

    async def main():
        team = Team(svc)
        run = team.start(pid, "将速度调成 5，保留重开", mode="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["mode"] == "team" and run["requested_mode"] == "auto"
    assert run["routing"]["strategy"] == "focused"
    assert [task["role"] for task in run["tasks"]] == ["web_engineer", "playtester", "qa"]
    assert "web_polish" not in {task["id"] for task in run["tasks"]}
    assert run["tasks"][-1]["qa"]["passed"] and run["tasks"][1]["experience"]["passed"]
    assert all(row["status"] == "passed" for row in run["tasks"][-1]["qa"]["acceptance_results"])
    ledger = run["session_model_calls"]
    assert ledger["plan"][0]["model"] == "route"
    assert {row["model"] for row in ledger["task:change"]} == {"small-code"}
    assert {row["model"] for row in ledger["task:final_qa"]} == {"verify"}
    assert "summary" not in ledger
    assert all(row["elapsed_ms"] >= 0 for rows in ledger.values() for row in rows)
    saved = svc.storage.find_run(run["id"])
    assert saved["routing"] == run["routing"] and saved["session_model_calls"] == ledger


@pytest.mark.usefixtures("scripted_playtesting")
def test_failed_verification_upgrades_once_without_resetting_fix_budget(services):
    svc, pid = prepare(services, fail_once=True)
    svc.settings.update({"agent": {"max_fix_rounds": 1}})

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["routing"]["escalated"] and run["routing"]["strategy"] == "team"
    assert len(run["routing"]["history"]) == 2 and run["recovery"]["fixes"] == 1
    assert run["runtime_settings"]["max_fix_rounds"] == 1
    assert {r["model"] for r in run["session_model_calls"]["task:fix1_web_engineer"]} == {"strong-code"}
    assert len([t for t in run["tasks"] if t["role"] == "playtester"]) == 2
    assert "summary" not in run["session_model_calls"]
    assert "QA" in run["summary"]


@pytest.mark.usefixtures("scripted_playtesting")
def test_minor_verification_issue_is_fixed_on_focused_path(services):
    svc, pid = prepare(services, fail_once=True, severity="minor")

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "completed", run["error"]
    assert run["routing"]["strategy"] == "focused" and not run["routing"].get("escalated")
    assert run["recovery"]["fixes"] == 1
    assert {r["model"] for r in run["session_model_calls"]["task:fix1_web_engineer"]} == {"small-code"}
    assert "summary" not in run["session_model_calls"]


@pytest.mark.usefixtures("scripted_playtesting")
def test_focused_cannot_claim_completion_without_qa_evidence(services):
    svc, pid = prepare(services, fake_qa=True)
    svc.settings.update({"agent": {"max_replans": 0, "max_fix_rounds": 0}})

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode="auto")
        await team.active[run["id"]]
        return run

    run = asyncio.run(main())
    assert run["status"] == "incomplete"
    assert run["tasks"][-1]["termination_reason"] == "missing_stop_tool"
    assert run["summary"].startswith("本次运行未完成")


@pytest.mark.usefixtures("scripted_playtesting")
def test_auto_plan_approval_and_restart_keep_decision_and_do_not_repeat_planning(services):
    svc, pid = prepare(services)

    async def main():
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode="auto", review_plan=True)
        await until(lambda: run["status"] == "awaiting_approval")
        assert run["routing"]["strategy"] == "focused" and not run["tasks"]
        assert '"speed":3' in svc.storage.read_game_file(pid, "settings.json")
        before = len(svc.model.requests)
        await team.shutdown()
        restored = Team(svc)
        await restored.restore()
        resumed = restored.runs[run["id"]]
        await until(lambda: resumed["status"] == "awaiting_approval")
        assert len(svc.model.requests) == before
        restored.decide_plan(run["id"], "approve")
        await restored.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert len(resumed["routing"]["history"]) == 1
    asyncio.run(main())


def test_route_policy_is_conservative_and_service_failures_do_not_upgrade():
    base = focused_plan()
    assert plan_route(base)[0] == "focused"
    for change in ("game", "no_regression", "multi"):
        plan = copy.deepcopy(base)
        if change == "game":
            plan["acceptance"]["scope"] = "game"
        elif change == "no_regression":
            plan["acceptance"]["criteria"][-1]["required"] = False
        else:
            plan["tasks"].append(dict(id="design", role="designer"))
        assert plan_route(plan)[0] == "team"
    for code in ("quota_exceeded", "model_error", "model_content_filter", "incomplete_stream"):
        assert not needs_escalation([dict(status="failed", termination_reason=code)])
    assert needs_escalation([dict(status="incomplete", termination_reason="max_steps")])


def test_task_model_configuration_migrates_and_validates(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text('{"creation":{"mode":"team"}}', encoding="utf-8")
    settings = Settings(path)
    assert settings.get("creation.mode") == "team"
    assert settings.get("llm.task_models") == dict(routing="", focused="", complex="")
    settings.update({"llm": {"task_models": {"focused": " small "}}, "creation": {"mode": "auto"}})
    assert Settings(path).get("llm.task_models.focused") == "small"
    for bad in ({"unknown": "x"}, {"focused": None}, {"complex": "x\nbad"}):
        before = path.read_bytes()
        with pytest.raises(ValueError):
            settings.update({"llm": {"task_models": bad}})
        assert path.read_bytes() == before


@pytest.mark.usefixtures("scripted_playtesting")
def test_initial_planning_can_upgrade_once_but_quota_errors_start_no_tasks(services):
    async def exercise(quota):
        svc, pid = prepare(services)
        original = svc.model.chat

        async def chat(messages, tools=None, **kwargs):
            if kwargs.get("model") == "route":
                if quota:
                    raise LLMError("test quota", code="quota_exceeded")
                return reply("尚未提交结构化计划")
            return await original(messages, tools, **kwargs)

        svc.model.chat = chat
        team = Team(svc)
        run = team.start(pid, "调整速度并保留重开", mode="auto")
        await team.active[run["id"]]
        if quota:
            assert run["status"] == "interrupted" and run["pause_reason"] == "quota_exceeded"
            assert run["phase"] == "plan" and not run["tasks"] and run["recovery"]["replans"] == 0
            assert not any(call["model"] == "strong-code" for calls in run["session_model_calls"].values() for call in calls)
            assert '"speed":3' in svc.storage.read_game_file(pid, "settings.json")
        else:
            assert run["status"] == "completed", run["error"]
            assert run["routing"]["escalated"]
            assert len(run["routing"]["history"]) == 1
            assert run["session_model_calls"]["plan:complex"][0]["model"] == "strong-code"
    asyncio.run(exercise(False))
    asyncio.run(exercise(True))
