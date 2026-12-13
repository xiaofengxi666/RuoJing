import asyncio
import copy
import json

import pytest

from conftest import FakeModel, call, reply, role_of
from ruojing.acceptance import evaluate_criteria, normalize_contract
from ruojing.operations import OperationError
from ruojing.playtest_regression import BRIEF_CHARS, regression_prompt
from ruojing.playtesting import PlayScenario
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.playtest import (ExperienceArgs, VisualReviewArgs, record_playtest, regression_brief,
                                     report_experience, review_playtest, used_playtest_pages, verification_brief)


def _context(services, *, devices=("desktop",), criteria=None):
    service = services(lambda *_: reply(""))
    project = service.storage.create_project("验收复用", "web", "2d")
    contract = normalize_contract(dict(goal="复验原有交互", web_coverage=dict(devices=list(devices)),
        criteria=criteria or [dict(id="build", method="engine_validate", description="工程校验", procedure="执行校验")]), "web")
    return ToolContext(service, project["id"], run_id="run_reuse", role="playtester", state={"acceptance": contract})


def _next(ctx, entries):
    return ToolContext(ctx.services, ctx.project_id, run_id=ctx.run_id, role="playtester", state={
        "acceptance": copy.deepcopy(ctx.state["acceptance"]), "visual_baselines": entries,
        "regression_scenarios": [entry["scenario"] for entry in entries]})


async def _review(ctx, identity):
    await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus="检查分数和重开按钮"))
    assert ctx.state["playtests"][identity].get("visual_review")


def test_real_browser_same_version_reuses_both_devices_and_visual_assessments(services, monkeypatch):
    from test_playtesting import GAME, scenario

    ctx = _context(services, devices=("desktop", "mobile"), criteria=[
        dict(id="score", method="playtest", description="得分变化", procedure="移动一步后分数为一",
             expect=dict(area="progress", path="score", value=1)),
        dict(id="hud", method="visual_review", description="分数清晰", procedure="核对分数文字")])
    if not ctx.services.engine_for(ctx.project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    ctx.services.storage.write_game_file(ctx.project_id, "index.html", GAME.replace("RESTART", "start"))
    reviews = []

    async def vision(*args, **kwargs):
        reviews.append(1)
        return reply(json.dumps(dict(observations="分数清晰", limitations="受控视觉响应",
            assessments=[dict(criterion_id="hud", status="passed", detail="分数清晰")])))

    monkeypatch.setattr(ToolContext, "chat", vision)

    async def run():
        entries = []
        for device in ("desktop", "mobile"):
            route = scenario(device)
            route.steps[2].expect.criterion_id = "score"
            entry, _ = await record_playtest(ctx, route)
            assert entry["ok"], entry
            await _review(ctx, entry["id"])
            entries.append(entry)
        await report_experience(ctx, ExperienceArgs(passed=True, summary="初验完成"))
        assert ctx.state["experience"]["passed"] and len(reviews) == used_playtest_pages(ctx.state) == 2
        second = _next(ctx, entries)
        second.state["canvas_catalog"] = ("目录", {"impact": {"checks": [{"criterion_id": "score"}]}})
        before = copy.deepcopy(second.state)
        brief = regression_brief(second)
        assert brief.count("待补 无") == 2 and brief.count("可复用先前任务的试玩和截图评审") == 2
        assert brief.count("画布关联断言:score") == brief.count("视觉:hud") == 2
        assert second.state == before and all(entry["id"] not in brief for entry in entries)
        with pytest.raises(ToolFailure, match="不属于当前任务"):
            await report_experience(second, ExperienceArgs(passed=True, summary="不能手填旧记录", evidence_ids=[entries[0]["id"]]))
        await report_experience(second, ExperienceArgs(passed=True, summary="沿用核验后的双端记录"))
        result = second.state["experience"]
        assert result["passed"] and result["evidence"] == before["visual_baselines"]
        assert not second.state.get("playtests") and used_playtest_pages(second.state) == 0 and len(reviews) == 2
        assert result["regression_receipts"] == {entry["id"]: dict(source="previous_task", reason="") for entry in entries}
        second.state["acceptance_playtests"] = result["evidence"]
        assert [row["status"] for row in evaluate_criteria(second, [])] == ["passed", "passed"]
        second.role = "qa"
        actual = await verification_brief(second)
        assert "score：已覆盖清单要求的设备" in actual and "hud" not in actual
        second.state["acceptance_playtests"] = entries[:1]
        assert "score：待核实 mobile" in await verification_brief(second)
        ctx.services.storage.write_game_file(ctx.project_id, "changed.txt", "changed")
        assert "不可沿用" in await verification_brief(second)
        second.state.pop("canvas_catalog")
        assert not await verification_brief(second)

    asyncio.run(run())


@pytest.mark.parametrize(("change", "reason"), [("frame", "报告或图像校验失败"), ("revision", "工程版本已变"),
                                                ("disabled", "跨任务复用已关闭")])
def test_submission_rechecks_preflight_and_exposes_replayed_frames(services, scripted_playtesting, change, reason):
    ctx = _context(services)

    async def run():
        entry, _ = await record_playtest(ctx, PlayScenario(name="玩法回归", steps=[dict(action="inspect", label="观察")]))
        await _review(ctx, entry["id"])
        second = _next(ctx, [entry])
        assert "可复用先前任务" in regression_brief(second)
        storage = ctx.services.storage
        if change == "frame":
            (storage.project_dir(ctx.project_id) / entry["directory"] / "frame.png").write_bytes(b"changed")
        elif change == "revision":
            storage.write_game_file(ctx.project_id, "changed.txt", "changed")
        else:
            second.state["runtime_settings"] = {"reuse_regression_playtests": False}
        assert f"需重跑（{reason}）" in regression_brief(second)
        assert not second.state.get("regression_receipts") and not second.state.get("playtests")
        submission = ExperienceArgs(passed=True, summary="提交回归结果")
        with pytest.raises(ToolFailure, match="缺少实际截图的视觉评审") as failure:
            await report_experience(second, submission)
        fresh, = second.state["playtests"]
        assert fresh in str(failure.value) and entry["id"] not in str(failure.value)
        assert "可复用本任务的试玩（未评图）" in regression_brief(second)
        await _review(second, fresh)
        await report_experience(second, submission)
        assert second.state["experience"]["passed"] and used_playtest_pages(second.state) == 1
        assert second.state["experience"]["regression_receipts"] == {fresh: dict(source="fresh", reason=reason)}

    asyncio.run(run())


def test_unavailable_imports_do_not_authorize_reuse_or_prevent_failure_handoff(services, monkeypatch):
    ctx = _context(services)
    ctx.state["regression_scenarios"] = [PlayScenario(name="回归检查", steps=[dict(action="inspect", label="观察")]).model_dump()]

    async def unavailable(project_id):
        raise OperationError("场景版本未知", error_code="SCENE_STATE_UNKNOWN")

    monkeypatch.setattr(ctx.services.scene_observer, "refresh_imports", unavailable)
    assert "不可沿用" in asyncio.run(verification_brief(ctx))
    with pytest.raises(OperationError):
        asyncio.run(report_experience(ctx, ExperienceArgs(passed=True, summary="不能绕过场景验证")))
    assert not ctx.state.get("experience") and not ctx.state.get("regression_receipts")
    asyncio.run(report_experience(ctx, ExperienceArgs(passed=False, summary="无法验证",
        issues=[dict(severity="major", owner="web_engineer", detail="当前工程的导入场景不可用")])))
    assert not ctx.state["experience"]["passed"]


def test_brief_separates_missing_inputs_predicates_and_visual_obligations():
    desktop = dict(device="desktop", name="桌面回归", steps=[dict(action="inspect")])
    mobile = dict(device="mobile", name="手机截图", visual_setup={"scene": "start"})
    contract = dict(web_coverage=dict(devices=["desktop", "mobile"], areas=["start", "controls", "restart"]),
        criteria=[dict(id="run", required=True, method="playtest", expect={"area": "start", "operator": "equals", "value": 1}),
                  dict(id="hud", required=True, method="visual_review")])
    state = dict(acceptance=contract, regression_scenarios=[desktop, mobile],
                 visual_obligations=[dict(id="issue", severity="major", origin=dict(scenario=mobile))])
    first = dict(device="desktop", scenario=desktop, ok=True, input_actions=["key"], checks=[
        dict(area="start", criterion_id="run", operator="equals", value=1, passed=True, actual=1, step=0),
        dict(area="controls", operator="unchanged", passed=True), dict(area="restart", source="self_test", passed=True)],
        visual_review=dict(assessments=[dict(criterion_id="hud", status="unverified")]))
    second = dict(device="mobile", scenario=mobile, ok=True, input_actions=["touch"], checks=first["checks"])
    brief = regression_prompt(state, [(desktop, first, "previous_task", ""), (mobile, second, "previous_task", "")])
    assert "desktop：待补 原场景视觉复验、controls、restart、截图评审、断言:run、视觉:hud" in brief
    assert "mobile：待补 原场景视觉复验、start、controls、restart、触屏、截图评审、断言:run、视觉:hud" in brief
    assert brief.count("须按原场景复验视觉问题") == 2 and "可复用先前任务" not in brief
    state["regression_scenarios"] *= 40
    contract["criteria"] = [dict(id="long" + str(index) + "x" * 32, method="playtest", required=True) for index in range(24)]
    long_brief = regression_prompt(state, [(desktop, None, "fresh", "工程版本已变")] * 12)
    assert len(long_brief) <= BRIEF_CHARS and "未展开" in long_brief and "见清单" in long_brief


def test_team_delivers_preflight_only_to_the_followup_playtester(services, scripted_playtesting, monkeypatch):
    from test_team import passing_build

    reviewed = []
    handoffs = []
    original = FakeModel.chat

    async def chat(self, messages, tools=None, **kwargs):
        if isinstance(messages[0]["content"], list):
            reviewed.append(1)
        elif any("# 自动回归预检" in str(message["content"]) for message in messages if message["role"] == "user"):
            handoffs.append((role_of(messages), messages[1]["content"]))
            return reply("", call("report_experience", passed=True, summary="原场景已核验"))
        return await original(self, messages, tools, **kwargs)

    monkeypatch.setattr(FakeModel, "chat", chat)
    qa_calls = []

    def model(messages, tools):
        if not tools:
            return reply("交付记录")
        role = role_of(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="制作", tasks=[dict(id="build", role="web_engineer", title="制作", instructions="制作")]))
        if role.startswith("QA"):
            qa_calls.append(1)
            if len(qa_calls) == 1:
                return reply("", call("report_qa", passed=False, summary="核对重开说明",
                    issues=[dict(severity="major", owner="web_engineer", detail="需核对重开操作说明")]))
            return reply("", call("engine_validate"), call("engine_run"), call("report_qa", passed=True, summary="通过"))
        return reply("复核完毕，工程无需修改")

    async def run():
        service = services(model)
        service.build = passing_build
        project = service.storage.create_project("复用验收", "web", "2d", quality="low")
        team = Team(service)
        result = team.start(project["id"], "完整制作小游戏")
        await team.active[result["id"]]
        assert result["status"] == "completed", result["error"]
        first, second = [task for task in result["tasks"] if task["role"] == "playtester"]
        assert len(handoffs) == 1 and handoffs[0][0].startswith("游戏体验")
        assert handoffs[0][1].count("可复用先前任务的试玩和截图评审") == 2
        assert len(reviewed) == len(first["playtests"]) == 2 and not second.get("playtests")
        assert first["experience"]["evidence"] == second["experience"]["evidence"]
        assert len(second["experience"]["regression_receipts"]) == 2

    asyncio.run(run())
