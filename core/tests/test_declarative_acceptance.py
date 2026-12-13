import asyncio
import copy
import json

import pytest

from ruojing.acceptance import acceptance_error, contract_hash, evaluate_criteria, normalize_contract
from ruojing.acceptance_checks import MAX_ASSET_REFS, MAX_JSON_BYTES, check_playtest
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario, check_expectation
from ruojing.runtime.agent_delivery import verify_agent_delivery
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolFailure
from ruojing.tools import playtest
from ruojing.tools.builtin import PlanArgs, QAArgs, report_qa, submit_plan
from test_acceptance import context
from test_playtesting import GAME, scenario


def item(method, **options):
    return dict(id=method, method=method, description="检查关卡配置", procedure="按约定验证目标", **options)


def contract(*criteria):
    return normalize_contract(dict(goal="关卡可交付", scope="asset", criteria=list(criteria)), "web")


def score(value=1):
    return item("playtest", expect=dict(area="progress", path="score", value=value))


def test_old_contract_keeps_wire_shape_and_hash():
    old = dict(goal="关卡可交付", scope="asset", web_coverage=None,
               criteria=[item("source_review", required=True, regression=False)])
    assert contract_hash(normalize_contract(old, "web")) == contract_hash(old)
    assert contract_hash(contract(score(True))) != contract_hash(contract(score(1)))
    assert normalize_contract(contract(score()), "web") == contract(score())


@pytest.mark.parametrize("criterion", [
    item("json_valid"), item("json_valid", path="/data.json"), item("json_valid", path="../data.json"),
    item("json_valid", path="C:/data.json"), item("json_valid", path="a\\data.json"),
    item("json_valid", path=".env"), item("json_valid", path="secrets.json"),
    item("json_valid", path="data.json", keys=["score"]), item("source_review", path="data.json"),
    item("json_keys", path="data.json"), item("json_keys", path="data.json", keys=[]),
    item("json_keys", path="data.json", keys=["score", "score"]), item("json_keys", path="data.json", keys=[" "]),
    item("asset_refs_valid", path="data.json"), item("asset_refs_valid", path="data.json", field="slots..file"),
    item("asset_refs_valid", path="data.json", field="slots.**"), item("human_review", expect=score()["expect"]),
    item("playtest", expect=dict(area="progress")), item("playtest", expect=dict(area="progress", operator="changed", value=1)),
    item("playtest", expect=dict(area="progress", operator="greater_than", value=True)),
    item("playtest", expect=dict(area="progress", source="text", operator="contains", value="")),
    item("playtest", expect=dict(area="progress", source="event", path="hit", value=1.5)),
    score(float("inf")), score("x" * 241),
])
def test_rejects_invalid_declarations(criterion):
    with pytest.raises(ValueError):
        contract(criterion)


def test_plan_cannot_weaken_typed_predicate(services):
    ctx = context(services, contract(score(True)))
    ctx.role = "producer"
    plan = PlanArgs(summary="接入计分", tasks=[dict(id="build", role="web_engineer", title="接入计分", instructions="实现计分")],
                    acceptance=contract(score(1)))
    with pytest.raises(ToolFailure, match="固定"):
        asyncio.run(submit_plan(ctx, plan))
    ctx.state["can_revise_acceptance"] = True
    asyncio.run(submit_plan(ctx, plan))
    assert type(ctx.state["plan"]["acceptance"]["criteria"][0]["expect"]["value"]) is float


def test_file_checks_bind_real_version_reject_self_report_and_surface_repairs(services):
    value = contract(item("json_valid", path="levels.json"), item("json_keys", path="levels.json", keys=["slots", "version"]),
                     item("asset_refs_valid", path="levels.json", field="slots.*.path"))
    ctx = context(services, value)
    storage, pid = ctx.services.storage, ctx.project_id
    assert all(row["status"] == "failed" for row in evaluate_criteria(ctx, []))
    storage.write_game_file(pid, "levels.json", '{"slots":[{"path":"assets/hero.png"}]}')
    report = QAArgs(passed=True, summary="自称通过", criterion_reviews=[
        dict(criterion_id=criterion["id"], status="passed", detail="已经通过") for criterion in value["criteria"]])
    with pytest.raises(ToolFailure, match="version.*hero.png"):
        asyncio.run(report_qa(ctx, report))
    assert "qa" not in ctx.state
    asyncio.run(report_qa(ctx, QAArgs(passed=False, summary="缺键和资源")))
    assert [row["status"] for row in ctx.state["qa"]["acceptance_results"]] == ["passed", "failed", "failed"]
    assert len(ctx.state["qa"]["issues"]) == 2
    assert all(issue["owner"] == "web_engineer" for issue in ctx.state["qa"]["issues"])
    storage.write_game_file(pid, "levels.json", '\ufeff{"version":1,"slots":[{"path":"assets/hero.png"}]}')
    storage.write_game_bytes(pid, "assets/hero.png", b"fixture")
    asyncio.run(report_qa(ctx, report))
    verdict = ctx.state["qa"]
    assert verdict["acceptance_results"][2]["evidence"] == ["levels.json", "assets/hero.png"]
    assert not acceptance_error(value, verdict, storage.game_revision(pid))
    storage.write_game_file(pid, "levels.json", "{}")
    assert acceptance_error(value, verdict, storage.game_revision(pid))


@pytest.mark.parametrize("data,message", [
    (b'{"slots": [],}', "语法"), (b'{} {}', "语法"), (b'\xff', "UTF-8"), (b'{"key":1,"key":2}', "重复"),
    (b'[NaN]', "非有限"), (b'[Infinity]', "非有限"), (b'[1e999]', "非有限"),
    pytest.param(b' ' * MAX_JSON_BYTES + b'0', "上限", id="oversized"),
    pytest.param(b'[' * 2000 + b']' * 2000, "嵌套", id="nested"),
])
def test_strict_json_never_passes_partial_or_invalid_data(services, data, message):
    ctx = context(services, contract(item("json_valid", path="config.json")))
    ctx.services.storage.write_game_bytes(ctx.project_id, "config.json", data)
    row, = evaluate_criteria(ctx, [])
    assert row["status"] != "passed" and message in row["detail"]


def test_depth_limit_counts_only_containers_and_revision_change_is_rejected(services, monkeypatch):
    ctx = context(services, contract(item("json_valid", path="config.json")))
    storage = ctx.services.storage
    storage.write_game_file(ctx.project_id, "config.json", json.dumps({"text": '\"[[[{' * 100}))
    assert evaluate_criteria(ctx, [])[0]["status"] == "passed"
    revisions = iter(["before", "after"])
    monkeypatch.setattr(storage, "game_revision", lambda pid: next(revisions))
    with pytest.raises(ToolFailure, match="版本发生变化"):
        asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="检查完成")))


@pytest.mark.parametrize("slots", [[], {}, None, [dict(path="hero.png"), {}], [dict(path="../hero.png")],
    [dict(path="https://example.invalid/hero.png")], [dict(path=None)], [dict(path="assets")], [dict(path="\ud800")],
    [dict(path="hero.png")] * (MAX_ASSET_REFS + 1)])
def test_reference_checks_require_every_branch_and_do_not_block_when_optional(services, slots):
    ctx = context(services, contract(item("json_valid", path="assets.json"),
        item("asset_refs_valid", path="assets.json", field="slots.*.path", required=False)))
    storage, pid = ctx.services.storage, ctx.project_id
    storage.write_game_file(pid, "assets.json", json.dumps(dict(slots=slots)))
    storage.write_game_bytes(pid, "hero.png", b"image")
    storage.write_game_bytes(pid, "assets/item.png", b"image")
    asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="参考项保留")))
    assert ctx.state["qa"]["acceptance_results"][1]["status"] != "passed"
    assert not ctx.state["qa"]["issues"]


def test_team_without_qa_and_agent_do_not_skip_rules(services):
    ctx = context(services, contract(item("asset_refs_valid", path="manifest.json", field="icons.*")))
    storage, pid = ctx.services.storage, ctx.project_id
    team = Team(ctx.services)
    task = dict(id="build", role="web_engineer", status="completed")
    run = dict(id="run_demo", project_id=pid, mode="team", tasks=[task], expert_roles=["web_engineer"],
               acceptance=ctx.state["acceptance"])
    assert team._delivery_state(run)[0] == "incomplete"
    storage.write_game_file(pid, "manifest.json", '{"icons":{"home":"res://assets/home.png"}}')
    storage.write_game_bytes(pid, "assets/home.png", b"image")
    assert team._delivery_state(run)[0] == "completed"
    run["acceptance"] = normalize_contract(dict(goal="检查配置", scope="game", criteria=[
        item("playtest"), item("json_keys", path="manifest.json", keys=["icons"])]), "web")
    assert verify_agent_delivery(storage, run, [task])[0] == "incomplete"
    assert [row["status"] for row in task["qa"]["acceptance_results"]] == ["unverified", "passed"]
    assert "desktop" in task["experience"]["summary"]


def test_fixed_predicate_requires_bound_browser_steps_and_both_devices(services, scripted_playtesting, monkeypatch):
    ctx = context(services, contract(score()))
    ctx.role, ctx.run_id = "playtester", "run_frozen"

    async def browser(executable, root, output, route, **kwargs):
        result = await scripted_playtesting(executable, root, output, route, **kwargs)
        expect = route.steps[0].expect
        if expect:
            observed = check_expectation(expect, {"state": {"score": 0}}, {"state": {"score": 1}})
            result["checks"] = [dict(step=0, label="获得分数", **observed)]
        return result

    monkeypatch.setattr(playtest, "run_scenario", browser)

    def record(device, expect):
        route = PlayScenario(name="获得分数", device=device, steps=[dict(action="inspect", label="核对分数", expect=expect)])
        return asyncio.run(playtest.record_playtest(ctx, route))[0]

    def status(*entries):
        ctx.state["acceptance_playtests"] = list(entries)
        return evaluate_criteria(ctx, [])[0]["status"]

    expected = dict(criterion_id="playtest", **score()["expect"])
    for change in (dict(path="lives"), dict(operator="not_equals"), dict(area="start"), dict(value=True), dict(source="text")):
        with pytest.raises(ToolFailure, match="固定试玩断言"):
            record("desktop", {**expected, **change})
    assert not ctx.state.get("playtests")
    desktop = record("desktop", expected)
    untagged = record("mobile", None)
    with pytest.raises(ToolFailure, match="固定断言.*mobile"):
        asyncio.run(playtest.report_experience(ctx, playtest.ExperienceArgs(passed=True, summary="申请通过",
            evidence_ids=[desktop["id"], untagged["id"]])))
    mobile = record("mobile", expected)
    assert status(desktop, mobile) == "passed"
    assert status(desktop, untagged) == "unverified"
    for change in (dict(report_sha=None), dict(run_id="other"), dict(contract_hash="changed"), dict(revision="stale")):
        assert status(desktop, {**mobile, **change}) == "unverified"
    criterion = ctx.state["acceptance"]["criteria"][0]
    for change in (dict(value=True), dict(path="phase"), dict(step=99), dict(source="self_test")):
        bad = {**mobile, "checks": [{**mobile["checks"][0], **change}]}
        assert check_playtest(criterion, ["mobile"], [bad])[0] == "unverified"
    controlled = copy.deepcopy(mobile)
    controlled["scenario"]["visual_setup"] = {"scene": "ending"}
    assert check_playtest(criterion, ["mobile"], [controlled])[0] == "unverified"
    failed = {**mobile, "checks": [{**mobile["checks"][0], "actual": 0}]}
    assert check_playtest(criterion, ["mobile"], [mobile, failed])[0] == "failed"
    folder = ctx.services.storage.project_dir(ctx.project_id) / mobile["directory"]
    (folder / "report.json").write_bytes(b"{}")
    assert status(desktop, mobile) == "unverified"


def test_real_browser_records_exact_predicate_for_qa(services):
    ctx = context(services, contract(score()))
    if not ctx.services.engine_for(ctx.project).browser():
        pytest.skip("需要 Chromium")
    ctx.role, ctx.run_id = "playtester", "run_real"
    ctx.services.storage.write_game_file(ctx.project_id, "index.html", GAME.replace("RESTART", "start"))
    entries = []
    for device in ("desktop", "mobile"):
        route = scenario(device)
        route.steps[2].expect.criterion_id = "playtest"
        entry, _ = asyncio.run(playtest.record_playtest(ctx, route))
        assert entry["ok"], entry["errors"]
        entries.append(entry)
    ctx.role = "qa"
    ctx.state["acceptance_playtests"] = entries
    asyncio.run(report_qa(ctx, QAArgs(passed=True, summary="实测分数")))
    row, = ctx.state["qa"]["acceptance_results"]
    assert row["status"] == "passed" and row["evidence"] == [entry["report_url"] for entry in entries]
    storage, pid = ctx.services.storage, ctx.project_id
    run = dict(id=ctx.run_id, project_id=pid, acceptance=ctx.state["acceptance"])
    task = dict(id="make", playtests=entries)
    assert verify_agent_delivery(storage, run, [task])[0] == "completed"
    ctx.role = "playtester"
    untagged, _ = asyncio.run(playtest.record_playtest(ctx, scenario("mobile")))
    task["playtests"] = [entries[0], untagged]
    assert verify_agent_delivery(storage, run, [task])[0] == "incomplete"
    assert not task["experience"]["passed"] and "mobile" in task["experience"]["summary"]
    storage.save_run(dict(id=ctx.run_id, project_id=pid, mode="team", status="completed", final_qa_id="qa",
        acceptance_version=1, acceptance=ctx.state["acceptance"], delivery_revision=storage.game_revision(pid),
        tasks=[dict(id="qa", role="qa", qa=ctx.state["qa"], playtests=entries)]))
    assert current_delivery(storage, pid)["accepted"]
    folder = storage.project_dir(pid) / entries[0]["directory"]
    (folder / entries[0]["screenshots"][0]["file"]).write_bytes(b"changed")
    assert current_delivery(storage, pid)["state"] == "incomplete"
