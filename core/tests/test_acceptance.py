import asyncio
import copy
import json

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.acceptance import AcceptanceContract, CriterionReview, acceptance_error, normalize_contract
from ruojing.playtesting import PlayScenario, scenario_key
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools.builtin import PlanArgs, QAArgs, ReadFileArgs, read_file, report_qa, submit_plan
from ruojing.tools.playtest import ExperienceArgs, VisualReviewArgs, play_game, report_experience, review_playtest


def contract(method="source_review", *, scope="increment", required=True):
    criteria = [dict(id="behavior", description="修改后保留玩家移动", method=method,
                     procedure="按方向键移动；修改攻击不应影响移动", required=required, regression=True)]
    if not required:
        criteria.append(dict(id="build", description="校验成功", method="engine_validate", procedure="执行校验", required=True))
    return normalize_contract(dict(goal="在已有游戏中改进攻击并保留移动", scope=scope, criteria=criteria), "web")


def context(services, value=None, engine="web"):
    svc = services(lambda *_: reply(""))
    pid = svc.storage.create_project("验收夹具", engine, "2d")["id"]
    ctx = ToolContext(svc, pid, role="qa")
    if value:
        ctx.state["acceptance"] = value
    revision = svc.storage.game_revision(pid)
    ctx.state["engine_checks"] = {a: dict(ok=True, revision=revision, log="实际记录夹具") for a in ("validate", "run")}
    return ctx


def test_contract_requires_unique_ids_required_items_and_supported_methods():
    assert scenario_key({"value": True}) != scenario_key({"value": 1.0})
    assert scenario_key({"x": 0, "value": 1}) == scenario_key({"x": 0.0, "value": 1.0})
    value = contract()
    value["criteria"].append(value["criteria"][0])
    with pytest.raises(ValueError, match="重复"):
        AcceptanceContract.model_validate(value)
    value = contract()
    value["criteria"][0]["required"] = False
    with pytest.raises(ValueError, match="必需"):
        AcceptanceContract.model_validate(value)
    with pytest.raises(ValueError, match="仅支持 Web"):
        normalize_contract(contract("playtest"), "unreal")


@pytest.mark.parametrize("change", ["none", "run", "contract", "revision", "scenario", "frame", "report", "disabled", "legacy"])
def test_automatic_regression_only_reuses_verified_evidence(services, scripted_playtesting, change):
    from ruojing.tools.playtest import regression_evidence, record_playtest
    ctx = context(services, contract("playtest"))
    ctx.role, ctx.run_id = "playtester", "run_origin"
    definition = PlayScenario(name="重开验收", steps=[dict(action="inspect", label="检查计步器")])

    async def exercise():
        first, _ = await record_playtest(ctx, definition)
        second = ToolContext(ctx.services, ctx.project_id, run_id=ctx.run_id, role=ctx.role, state={
            "visual_baselines": [first], "acceptance": copy.deepcopy(ctx.state["acceptance"])})
        scenario = definition.model_dump()
        folder = ctx.services.storage.project_dir(ctx.project_id) / first["directory"]
        if change == "run":
            second.run_id = "run_other"
        elif change == "contract":
            second.state["acceptance"]["goal"] += "改变目标"
        elif change == "revision":
            ctx.services.storage.write_game_file(ctx.project_id, "new.txt", "changed")
        elif change == "scenario":
            scenario["device"] = "mobile"
        elif change == "frame":
            (folder / first["screenshots"][0]["file"]).write_bytes(b"changed")
        elif change == "report":
            path = folder / "report.json"
            path.write_bytes(path.read_bytes() + b" ")
        elif change == "disabled":
            second.state["runtime_settings"] = {"reuse_regression_playtests": False}
        elif change == "legacy":
            first.pop("report_sha")
        entry = await regression_evidence(second, scenario)
        assert (entry["id"] == first["id"]) == (change == "none")
        explicit, _ = await record_playtest(second, PlayScenario.model_validate(scenario))
        assert explicit["id"] not in {entry["id"], first["id"]}
    asyncio.run(exercise())


def test_missing_initial_contract_and_weakened_recovery_plan_are_rejected(services):
    ctx = context(services)
    ctx.role = "producer"
    ctx.state["acceptance_required"] = True
    plan = dict(summary="局部修改", tasks=[dict(id="build", role="web_engineer", title="修改攻击", instructions="复用现有实现")])
    with pytest.raises(ToolFailure, match="必须提供"):
        asyncio.run(submit_plan(ctx, PlanArgs(**plan)))
    assert "plan" not in ctx.state
    ctx.state["acceptance_required"] = False
    ctx.state["acceptance"] = contract()
    changed = copy.deepcopy(ctx.state["acceptance"])
    changed["criteria"][0]["method"] = "engine_validate"
    with pytest.raises(ToolFailure, match="不能修改"):
        asyncio.run(submit_plan(ctx, PlanArgs(**plan, acceptance=changed)))
    asyncio.run(submit_plan(ctx, PlanArgs(**plan)))
    assert ctx.state["acceptance"] == contract()
    ctx.state["can_revise_acceptance"] = True
    asyncio.run(submit_plan(ctx, PlanArgs(**plan, acceptance=changed)))
    assert ctx.state["plan"]["acceptance"] == changed


def test_source_review_requires_current_read_files_and_complete_coverage(services):
    ctx = context(services, contract(scope="asset"))
    ctx.services.storage.write_game_file(ctx.project_id, "asset.json", '{"style":"ink"}')
    review = CriterionReview(criterion_id="behavior", status="passed", detail="读取资产配置，确认风格设置保留", files=["asset.json"])
    args = QAArgs(passed=True, summary="符合范围", criterion_reviews=[review])
    with pytest.raises(ToolFailure, match="未通过"):
        asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="口头通过")))
    with pytest.raises(ToolFailure, match="尚未读取"):
        asyncio.run(report_qa(ctx, args))
    asyncio.run(read_file(ctx, ReadFileArgs(path="asset.json")))
    asyncio.run(report_qa(ctx, args))
    verdict = ctx.state["qa"]
    assert verdict["acceptance_results"][0]["status"] == "passed"
    assert not acceptance_error(ctx.state["acceptance"], verdict, ctx.services.storage.game_revision(ctx.project_id))
    ctx.services.storage.write_game_file(ctx.project_id, "asset.json", '{"style":"other"}')
    with pytest.raises(ToolFailure, match="已改变"):
        asyncio.run(report_qa(ctx, args))
    assert acceptance_error(ctx.state["acceptance"], verdict, ctx.services.storage.game_revision(ctx.project_id))


def test_human_review_cannot_be_faked_and_optional_limitations_are_preserved(services):
    ctx = context(services, contract("human_review"))
    with pytest.raises(ToolFailure, match="不能代替人工"):
        asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="好玩", criterion_reviews=[dict(
            criterion_id="behavior", status="passed", detail="自动声称人工通过")])))
    asyncio.run(report_qa(ctx, QAArgs(passed=False, summary="需要设计师试玩")))
    assert ctx.state["qa"]["issues"][0]["owner"] == "human"
    ctx.state["acceptance"] = contract("human_review", required=False)
    asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="自动检查通过，主观品质未验证")))
    assert ctx.state["qa"]["acceptance_results"][0]["status"] == "unverified"


def test_playtest_criterion_needs_tagged_current_evidence_on_required_devices(services):
    ctx = context(services, contract("playtest"))
    revision = ctx.services.storage.game_revision(ctx.project_id)
    entries = [dict(id=device, ok=True, device=device, revision=revision, report_url="/fixture/" + device,
                    checks=[dict(criterion_id="behavior", passed=True)]) for device in ("desktop", "mobile")]
    args = QAArgs(passed=True, summary="真实操作通过")
    ctx.state["acceptance_playtests"] = entries[:1]
    with pytest.raises(ToolFailure, match="未通过"):
        asyncio.run(report_qa(ctx, args))
    ctx.state["acceptance_playtests"] = entries
    asyncio.run(report_qa(ctx, args))
    assert ctx.state["qa"]["acceptance_results"][0]["status"] == "passed"
    for change in (lambda: entries[1].update(revision="old"),
                   lambda: entries[1]["checks"][0].update(criterion_id="unrelated"),
                   lambda: entries[1]["checks"][0].update(passed=False)):
        entries[1].update(revision=revision, checks=[dict(criterion_id="behavior", passed=True)])
        change()
        with pytest.raises(ToolFailure, match="未通过"):
            asyncio.run(report_qa(ctx, args))


def test_sandbox_coverage_does_not_require_ending_or_mobile(services):
    ctx = context(services, contract("playtest"))
    ctx.state["acceptance"]["web_coverage"] = dict(devices=["desktop"], areas=["controls", "progress"])
    identity = "pt_" + "a" * 32
    ctx.state["playtests"] = {identity: dict(id=identity, ok=True, device="desktop", revision=ctx.services.storage.game_revision(ctx.project_id),
        checks=[dict(area=a, passed=True) for a in ("controls", "progress")], input_actions=["key"], visual_review={"observations": "可见反馈"})}
    asyncio.run(report_experience(ctx, ExperienceArgs(passed=True, summary="沙盒移动和目标进展正常", evidence_ids=[identity])))
    assert ctx.state["experience"]["passed"]


def test_auto_regression_cannot_be_skipped_by_submitting_only_new_successes(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    ctx = context(services, contract("playtest"))
    ctx.role = "playtester"
    baseline = PlayScenario(name="保留重开功能", steps=[dict(action="inspect", label="检查重开")]).model_dump()
    ctx.state["regression_scenarios"] = [baseline]
    calls = []

    async def browser(executable, root, output, scenario):
        calls.append(scenario.name)
        result = await scripted_playtesting(executable, root, output, scenario)
        if scenario.name == baseline["name"]:
            result["ok"] = False
            result["checks"][-1]["passed"] = False
            result["console_logs"] = [dict(level="warning", text="restart handler returned early", elapsed_ms=120)]
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    async def run():
        ids = []
        for device in ("desktop", "mobile"):
            result = await play_game(ctx, PlayScenario(name="只检查新攻击", device=device, steps=[dict(action="inspect", label="检查新功能")]))
            identity = json.loads(result.text)["id"]
            ids.append(identity)
            await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus="检查布局"))
        with pytest.raises(ToolFailure, match="保留重开功能") as failure:
            await report_experience(ctx, ExperienceArgs(passed=True, summary="试图遗漏旧行为", evidence_ids=ids))
        failed = json.loads(str(failure.value).split("回归失败记录：", 1)[1])
        assert failed[0]["console_logs"] == [dict(level="warning", text="restart handler returned early", elapsed_ms=120)]
        assert failed[0]["report_url"].endswith("/report.json")
        with pytest.raises(ToolFailure):
            await report_experience(ctx, ExperienceArgs(passed=True, summary="重复提交", evidence_ids=ids))
        assert calls.count("保留重开功能") == 1  # Current results are reused, not repeated without bound.
        await report_experience(ctx, ExperienceArgs(passed=False, summary="旧功能退化", evidence_ids=ids,
            issues=[dict(severity="major", owner="web_engineer", detail="重开后状态没有重置")]))
        assert any(not entry["ok"] for entry in ctx.state["experience"]["evidence"])
        assert next(entry for entry in ctx.state["experience"]["evidence"] if not entry["ok"])["console_logs"] == failed[0]["console_logs"]

    asyncio.run(run())


def test_asset_team_does_not_force_full_game_and_history_keeps_acceptance(services):
    value = contract(scope="asset")

    def model(messages, tools):
        if not tools:
            return reply("资产配置已更新；检查仅覆盖源码配置")
        role, done = role_of(messages), tool_results(messages)
        if role.startswith("制作人"):
            return reply("", call("submit_plan", summary="只修改资产配置", acceptance=value,
                tasks=[dict(id="asset", role="web_engineer", title="调整资产", instructions="更新配置")]))
        if role.startswith("HTML5"):
            return reply("", call("write_file", path="asset.json", content='{"style":"ink"}')) if not done else reply("修改完成")
        if role.startswith("QA"):
            return reply("", call("read_file", path="asset.json")) if not done else reply("", call("report_qa", passed=True,
                summary="配置审查通过", criterion_reviews=[dict(criterion_id="behavior", status="passed", detail="保留项目约定配置", files=["asset.json"])]))
        raise AssertionError(role)

    svc = services(model)
    pid = svc.storage.create_project("已有工程资产", "web", "2d")["id"]

    async def run():
        team = Team(svc)
        result = team.start(pid, "只修改资产配置")
        await team.active[result["id"]]
        assert result["status"] == "completed", result["error"]
        assert not any(t["role"] == "playtester" or t["id"] == "web_polish" for t in result["tasks"])
        assert result["acceptance"] == value
        version = svc.storage.history.get(pid, result["version_id"])
        assert version["accepted"] and version["evidence"]["acceptance"] == value
        verdict = result["tasks"][-1]["qa"]
        verdict["contract_hash"] = "tampered"
        assert team._delivery_state(result)[0] == "incomplete"
        assert not svc.storage.history._evidence(result, svc.storage.game_revision(pid))["accepted"]

    asyncio.run(run())


def test_edit_during_automatic_replay_invalidates_earlier_evidence(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest

    ctx = context(services, contract("playtest"))
    ctx.role = "playtester"
    baseline = PlayScenario(name="旧行为回归", steps=[dict(action="inspect", label="验证")]).model_dump()
    ctx.state["regression_scenarios"] = [baseline]
    original = playtest.record_playtest

    async def edit_before_replay(context, scenario):
        context.services.storage.write_game_file(context.project_id, "external-edit.txt", "external change")
        return await original(context, scenario)

    async def run():
        identities = []
        for device in ("desktop", "mobile"):
            output = await play_game(ctx, PlayScenario(name="新功能检查", device=device, steps=[dict(action="inspect", label="验证")]))
            identity = json.loads(output.text)["id"]
            identities.append(identity)
            await review_playtest(ctx, VisualReviewArgs(evidence_id=identity, focus="检查布局"))
        monkeypatch.setattr(playtest, "record_playtest", edit_before_replay)
        with pytest.raises(ToolFailure, match="旧工程版本"):
            await report_experience(ctx, ExperienceArgs(passed=True, summary="不应复用修改前记录", evidence_ids=identities))
        assert "experience" not in ctx.state
        await report_experience(ctx, ExperienceArgs(passed=False, summary="工程变化导致证据失效",
            issues=[dict(severity="major", owner="web_engineer", detail="需对当前工程重新验收")]))
        assert not ctx.state["experience"]["passed"]
        assert all(e["revision"] == ctx.services.storage.game_revision(ctx.project_id) for e in ctx.state["experience"]["evidence"])

    asyncio.run(run())


def test_required_human_review_stops_without_wasting_fix_budget(services):
    ctx = context(services, contract("human_review", scope="presentation"))
    asyncio.run(report_qa(ctx, QAArgs(passed=False, summary="演出节奏需导演评审")))
    team = Team(ctx.services)
    task = team._task("qa", "qa", "演出验收", "")
    task.update(status="completed", qa=ctx.state["qa"])
    run = dict(project_id=ctx.project_id, mode="team", tasks=[task], acceptance=ctx.state["acceptance"], final_qa_id="qa")
    assert not team._fix_round(run, ctx.project, 1)
    assert team._delivery_state(run)[0] == "incomplete"


def test_user_amendment_records_previous_contract_and_preserves_fixed_copy(services):
    ctx = context(services)
    team = Team(ctx.services)
    run = dict(id="run_acceptance", project_id=ctx.project_id, tasks=[])
    original = contract()
    team._set_acceptance(run, original)
    child = team._ctx(run, "build", "web_engineer")
    child.state["acceptance"]["criteria"][0]["description"] = "试图改变其他专家的标准"
    assert run["acceptance"] == original
    revised = contract()
    revised["goal"] = "用户补充：移动支持手柄"
    team._set_acceptance(run, revised, steering_revision=2)
    team._set_acceptance(run, revised, steering_revision=2)  # Replay is idempotent.
    assert run["acceptance_history"] == [dict(contract=original, steering_revision=2)]
    saved = ctx.services.storage.find_run(run["id"])
    assert saved["acceptance"] == revised and saved["acceptance_history"][0]["contract"] == original


def test_real_browser_replays_original_steps_detects_regression_and_passes_repair(services, monkeypatch):
    from test_playtesting import GAME, scenario

    ctx = context(services, contract("playtest"))
    ctx.role = "playtester"
    if not ctx.services.engine_for(ctx.project).browser():
        pytest.skip("需要已安装的 Chromium/Edge/Chrome")
    ctx.state["acceptance"]["web_coverage"] = dict(devices=["desktop"], areas=["start", "controls", "progress", "ending", "restart"])
    storage, pid = ctx.services.storage, ctx.project_id
    storage.write_game_file(pid, "index.html", GAME.replace("RESTART", "start"))
    baseline = scenario("desktop").model_dump()
    for step in baseline["steps"]:
        if step["expect"]:
            step["expect"]["criterion_id"] = "behavior"

    async def run():
        result = json.loads((await play_game(ctx, PlayScenario.model_validate(baseline))).text)
        assert result["ok"], result
        assert "scenario" not in result and result["screenshots"] and result["last_observation"]["controls"]
        assert all(set(check) <= {"step", "label", "criterion_id", "actual", "passed"} for check in result["checks"])
        assert ctx.state["playtests"][result["id"]]["scenario"] == baseline
        # Static code is still valid and the new-feature smoke test will pass,
        # but the old restart behavior is now broken.
        storage.write_game_file(pid, "index.html", GAME.replace("RESTART", "()=>{}"))
        repair_ctx = ToolContext(ctx.services, pid, role="playtester", state={
            "acceptance": ctx.state["acceptance"], "regression_scenarios": [baseline]})
        smoke = PlayScenario(name="新功能仍可开始", steps=[dict(action="click", selector="#start", label="开始成功",
            expect=dict(area="start", path="phase", value="playing"))])
        fresh = json.loads((await play_game(repair_ctx, smoke)).text)
        assert fresh["ok"], fresh
        with pytest.raises(ToolFailure, match="回归失败记录"):
            await report_experience(repair_ctx, ExperienceArgs(passed=True, summary="新功能正常", evidence_ids=[fresh["id"]]))
        failed = next(e for e in repair_ctx.state["playtests"].values() if e["scenario"] == baseline)
        assert not failed["ok"] and not failed["errors"]
        assert any(c["area"] == "restart" and not c["passed"] for c in failed["checks"])
        storage.write_game_file(pid, "index.html", GAME.replace("RESTART", "start"))
        final_ctx = ToolContext(ctx.services, pid, role="playtester", state={
            "acceptance": ctx.state["acceptance"], "regression_scenarios": [baseline]})
        fixed = json.loads((await play_game(final_ctx, PlayScenario.model_validate(baseline))).text)
        assert fixed["ok"], fixed
        # This test verifies input/state regression, not model vision quality.
        async def vision(*args, **kwargs):
            return reply(json.dumps(dict(observations="已收到截图", limitations="受控视觉响应")))
        monkeypatch.setattr(final_ctx, "chat", vision)
        await review_playtest(final_ctx, VisualReviewArgs(evidence_id=fixed["id"], focus="检查布局"))
        await report_experience(final_ctx, ExperienceArgs(passed=True, summary="原步骤回归通过", evidence_ids=[fixed["id"]]))
        assert final_ctx.state["experience"]["passed"]
        assert len(final_ctx.state["playtests"]) == 1

    asyncio.run(run())
