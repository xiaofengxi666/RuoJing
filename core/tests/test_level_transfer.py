import asyncio
import copy
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.game_production import production_prompt
from ruojing.level_transfer import (campaign_observation, campaign_route, comparable_campaign, level_gates, production_probe,
                                   transfer_changes, transfer_plan, transfer_routes, transfer_signal)
from ruojing.playtesting import PlayScenario
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.playtest_images import transfer_image
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.storage import safe_join
from ruojing.template_catalog import catalog, write_game
from ruojing.tools import decision_probe, playtest
from ruojing.tools.decision_probe import DecisionArgs, probe_game_decision
from ruojing.visual import read_image


PROMPT = "做一个有两关的灯阵解谜游戏，第一关安全教学，第二关换布局。"


def lamps(device="desktop"):
    _, files, scenarios = next(catalog(["tpl_000000001007"]))
    route = next(item for item in scenarios if item.device == device)
    return files, PlayScenario.model_validate(dict(route.model_dump(), seed=123))


def trace():
    rows = [dict(observation=dict(state=dict(panel=int(index >= 4), lit=lit, phase="won" if index == 8 else "playing")))
            for index, lit in enumerate([5, 4, 3, 0, 7, 6, 5, 3, 0])]
    return dict(ok=True, steps=rows, device="desktop", capture_environment=dict(seed=123, width=1440, height=900))


def test_transfer_is_advisory_and_can_be_disabled_independently():
    probe = production_probe(PROMPT, None, True)
    assert probe["level_transfer"] and probe["transfer_only"]
    assert production_probe("继续改进", probe, True) == probe
    assert production_probe("继续改进", probe, False) is None
    assert production_probe(PROMPT, None, False) is None
    assert production_probe("Build a three-level puzzle.", None, True)["level_transfer"]
    assert production_probe("做三波逐渐变化的潮汐游戏。", None, True)["level_transfer"]
    plain = "玩家可以等待或直接滑行。"
    combined = production_probe(PROMPT + plain, None, True)
    assert combined["level_transfer"] and not combined.get("transfer_only")
    assert production_probe("继续改进", combined, False) == production_probe(plain, None, True)
    instructions = production_prompt(dict(decision_probe=probe, gates=[], silent=True))
    assert "不计验收" in instructions and "保留换关前缀" in instructions and "随机乱序" not in instructions


@pytest.mark.parametrize("prompt", ["做一关解谜。", "不要多关，只需一关。", "只做两关的原型。", "做一款双人游戏。",
                                    "做个带三种难度的游戏。", "Make a single-level puzzle."])
def test_no_inferred_extra_levels(prompt):
    assert production_probe(prompt, None, True) is None


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_carry_keeps_the_real_transition_not_the_restart_or_win_assertion(device):
    _, route = lamps(device)
    before = route.model_dump()
    plan = transfer_plan(route, trace())
    assert plan["first_gate"] == plan["entry_step"] == 4 and plan["goal"] == "lit"
    variants = transfer_routes(route, plan)
    assert list(variants) == ["original", "carry", "idle"]
    assert [step.selector for step in variants["carry"].steps] == [
        "#start", "#lamp-0", "#lamp-5", "#lamp-6", "#next-panel", "#lamp-0", "#lamp-5", "#lamp-6"]
    assert all(step.action == "wait" and step.duration_ms == 75 for step in variants["idle"].steps[5:])
    for variant in variants.values():
        assert variant.device == device and variant.seed == 123
        assert all(not step.expect and not step.burst and not step.purpose for step in variant.steps)
    assert route.model_dump() == before
    route.steps[1].label = "choice"
    assert not level_gates(route)


def three_levels():
    _, route = lamps()
    report = trace()
    route.steps[5:5] = copy.deepcopy(route.steps[1:5])
    route.steps[8].expect.value = 2.0
    report["steps"][5:5] = copy.deepcopy(report["steps"][1:5])
    for index, step in enumerate(report["steps"]):
        step["observation"]["state"]["panel"] = min(index // 4, 2)
    return route, report


@pytest.mark.parametrize("initial", [0, 1, 2, 9])
def test_campaign_requires_a_zero_or_one_based_first_level(initial):
    route, report = three_levels()
    for index in (4, 8):
        route.steps[index].expect.value += initial
    for row in report["steps"]:
        row["observation"]["state"]["panel"] += initial
    plan = transfer_plan(route, report)
    if initial in (0, 1):
        assert (plan["source"], plan["target"]) == (initial, initial + 2)
    else:
        assert plan is None


def test_three_levels_keep_practice_and_copy_only_the_first_solution():
    route, report = three_levels()
    plan = transfer_plan(route, report)
    assert plan["target"] == 2 and plan["entry_step"] == 8
    carry = transfer_routes(route, plan)["carry"]
    assert len(carry.steps) == 12 and carry.steps[8].selector == "#next-panel"
    assert campaign_route(route, plan) == ("carry", None, {})


@pytest.mark.parametrize("change", ["later", "seed", "device", "viewport", "teaching", "timing", "gate", "state", "goal"])
def test_campaign_retry_preserves_the_teaching_and_real_gates_but_not_the_later_solutions(change):
    route, previous = three_levels()
    previous["scenario"] = route.model_dump()
    baseline = dict(transfer=transfer_plan(route, previous), device="desktop", seed=123)
    current = copy.deepcopy(previous)
    route.steps[6].selector = "#lamp-8"
    current["steps"][4]["observation"]["state"]["lit"] += 2
    if change == "seed":
        route.seed += 1
    elif change == "device":
        route.device = "mobile"
    elif change == "viewport":
        current["capture_environment"]["height"] += 1
    elif change == "teaching":
        route.steps[2].selector = "#lamp-7"
    elif change == "timing":
        route.steps[2].duration_ms += 1
    elif change == "gate":
        route.steps[8].duration_ms += 1
    elif change == "state":
        current["steps"][2]["observation"]["state"]["lit"] += 1
    elif change == "goal":
        for index in (3, 7):
            route.steps[index].expect.path = "remaining"
        for row in current["steps"]:
            state = row["observation"]["state"]
            state["remaining"] = state["lit"]
    plan = transfer_plan(route, current)
    assert bool(comparable_campaign(baseline, previous, current, route, plan)) == (change == "later")


def test_one_button_strategy_is_still_tested_when_the_gate_uses_the_same_button():
    route, report = three_levels()
    for step in route.steps:
        step.selector = "#advance"
    route.steps[11].expect = route.steps[12].expect
    del route.steps[12]
    del report["steps"][11]
    plan = transfer_plan(route, report)
    assert plan["patterns"] == ["identical", "identical"]
    assert campaign_route(route, plan) == ("original", None, {})


def campaign():
    scenario, report = three_levels()
    scenario.steps[5].selector = "#lamp-9"
    plan = transfer_plan(scenario, report)
    name, variant, goals = campaign_route(scenario, plan)
    assert name == "campaign" and set(goals) == {3, 7}
    assert all(step.expect is None for step in variant.steps)
    assert [step.selector for step in variant.steps[1:]] == ["#lamp-0", "#lamp-5", "#lamp-6", "#next-panel"] * 2 + [
        "#lamp-0", "#lamp-5", "#lamp-6"]
    replay = copy.deepcopy(report)
    del replay["steps"][11]
    replay["screenshots"] = [dict(step_index=index, file=f"{index}.png", state=replay["steps"][index]["observation"]["state"])
                             for index in (6, 7, 11)]
    return dict(transfer=plan, device="desktop", seed=123), report, replay


@pytest.mark.parametrize("outcome", ["won", "lost", "unfinished"])
def test_continuous_replay_reports_first_break_without_merging_winning_endpoints(outcome):
    trial, report, replay = campaign()
    if outcome != "won":
        del replay["steps"][7 if outcome == "lost" else 8:]
        replay["steps"][-1]["observation"]["state"].update(lit=3, phase="lost" if outcome == "lost" else "playing")
    result = campaign_observation(trial, report, replay, "campaign", "run/report.json")
    assert result["status"] == outcome
    assert [row["cleared"] for row in result["levels"]] == ([True] * 3 if outcome == "won" else [True, False])
    assert result.get("stopped_at") == (None if outcome == "won" else 1)


@pytest.mark.parametrize("fault", ["drift", "blocked", "reset", "skip", "false_end", "frame", "stale", "seed", "missing_goal"])
def test_continuous_replay_rejects_uncomparable_evidence(fault):
    trial, report, replay = campaign()
    if fault == "blocked":
        replay["blocked_inputs"] = [6]
    elif fault == "frame":
        replay["screenshots"].pop()
    elif fault == "stale":
        replay["screenshots"][-1]["state"] = dict(phase="playing")
    elif fault == "seed":
        replay["capture_environment"]["seed"] += 1
    else:
        index, field, value = {"drift": (4, "lit", 4), "reset": (8, "lit", 0), "skip": (6, "panel", 2),
                               "false_end": (7, "phase", "won"), "missing_goal": (7, "lit", None)}[fault]
        replay["steps"][index]["observation"]["state"][field] = value
    assert campaign_observation(trial, report, replay, "campaign", "report.json")["status"] == "unverified"


def test_identical_controls_with_changed_timing_still_need_a_real_replay():
    _, route = lamps()
    report = trace()
    for index, step in enumerate(route.steps[1:4]):
        route.steps[5 + index].selector = step.selector
    route.steps[7].expect = route.steps[8].expect
    del route.steps[8]
    del report["steps"][7]
    assert transfer_plan(route, report)["pattern"] == "identical"
    route.steps[5].duration_ms += 1
    plan = transfer_plan(route, report)
    assert plan["pattern"] == "timing"
    assert "carry" in transfer_routes(route, plan)


@pytest.mark.parametrize("index,field,value", [(0, "lit", 0), (1, "phase", "lost"), (2, "panel", 1), (3, "lit", 2),
                                              (4, "panel", True), (4, "lit", 0), (8, "lit", None), (8, "phase", "lost")])
def test_no_inference_without_shared_solved_and_reset_objective(index, field, value):
    _, scenario = lamps()
    report = trace()
    report["steps"][index]["observation"]["state"][field] = value
    assert transfer_plan(scenario, report) is None


def comparison():
    _, scenario = lamps()
    reports = {name: trace() for name in ("original", "carry", "idle")}
    plan = transfer_plan(scenario, reports["original"])
    rows = {name: dict(value="won", progress=0, frame="end.png") for name in reports}
    rows["idle"].update(value="playing", progress=7)
    trial = dict(transfer=plan, routes=rows, device="desktop", seed=123)
    return trial, reports


def test_changes_show_only_bounded_numeric_data_not_instructions_or_hidden_answers():
    trial, reports = comparison()
    reports["original"]["steps"][0]["observation"]["state"].update(goalX=3, hint="secret", elapsed=1.27)
    reports["original"]["steps"][4]["observation"]["state"].update(goalX=2, hint="另一句", elapsed=4.2)
    reports["carry"]["steps"][-1]["observation"]["state"]["lit"] = 10
    changes = transfer_changes(trial["transfer"], reports)
    assert changes == {"entries": {"goalX": [3, 2], "lit": [5, 7]}, "results": {"lit": [0, 10]}}


def test_outcomes_never_turn_an_unfinished_or_unplayable_route_into_a_loss():
    trial, reports = comparison()
    assert transfer_signal(trial, reports) == "alternative_won"
    trial["routes"]["idle"]["value"] = "won"
    trial["routes"]["idle"]["progress"] = 0
    assert transfer_signal(trial, reports) == "idle_won"
    trial["routes"]["idle"].update(value="playing", progress=7)
    trial["routes"]["carry"].update(value="lost", progress=3)
    assert transfer_signal(trial, reports) == "lost"
    trial["routes"]["carry"]["value"] = "playing"
    assert transfer_signal(trial, reports) == "unfinished"
    trial["routes"]["carry"]["issue"] = "目标无法操作"
    assert transfer_signal(trial, reports) == "unverified"


@pytest.mark.parametrize("change", ["seed", "device", "viewport", "entry", "prefix", "target", "missing_frame", "goal"])
def test_drift_invalidates_comparison(change):
    trial, reports = comparison()
    carry = reports["carry"]
    if change == "seed":
        carry["capture_environment"]["seed"] = 456
    elif change == "device":
        carry["device"] = "mobile"
    elif change == "viewport":
        carry["capture_environment"]["width"] = 1024
    elif change == "entry":
        carry["steps"][4]["observation"]["state"]["mapId"] = "other"
    elif change == "prefix":
        carry["steps"][3]["observation"]["state"]["lit"] = 1
    elif change == "target":
        carry["steps"][-1]["observation"]["state"]["panel"] = 2
    elif change == "missing_frame":
        trial["routes"]["carry"].pop("frame")
    else:
        trial["routes"]["carry"]["progress"] = False
    assert transfer_signal(trial, reports) == "unverified"
    assert trial["routes"]["carry"]["issue"]


def setup_lamps(service, device):
    project = service.storage.create_project("关卡迁移", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    service.ensure_scaffold(project["id"])
    files, scenario = lamps(device)
    write_game(service.storage.game_dir(project["id"]), files)
    return project, scenario


def test_agent_prefers_level_transfer_to_shuffling_the_gate_in_real_browser(services):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("play_game", **scenario.model_dump()))
        return reply("完成观察")

    service = services(script)
    project, scenario = setup_lamps(service, "desktop")
    team = Team(service)

    async def experiment():
        run = team.start(project["id"], PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(experiment())
    task = run["tasks"][0]
    assert len(task["playtests"]) == 1 and run["status"] != "completed"
    trial = task["diagnostics"]["decision_probe"]["trials"]["baseline"]
    assert trial["status"] == "observed" and trial["transfer_signal"] == "unfinished"
    assert trial["campaign"]["status"] == "unfinished" and trial["campaign"]["route"] == "carry"
    assert trial["routes"]["carry"]["progress"] > 0 and "strategy_signal" not in trial
    assert "照搬一次后仍在局中" in str(service.model.requests[1]["messages"])
    assert trial["contact_sheet"]["width"] <= 1568


def repeated_panel(service, device):
    project, scenario = setup_lamps(service, device)
    path = service.storage.game_dir(project["id"]) / "src/main.js"
    path.write_text(path.read_text("utf-8").replace("[1, 6, 8, 14]", "[0, 5, 6]"), "utf-8")
    ending = scenario.steps[8].expect
    scenario.steps[5:9] = copy.deepcopy(scenario.steps[1:4])
    scenario.steps[5].expect = None
    scenario.steps[7].expect = ending
    return project, scenario


def test_mobile_reused_solution_spends_only_one_extra_page_and_hashes_the_sheet(services, monkeypatch):
    service = services(lambda *_: pytest.fail("无需模型"))
    project, scenario = repeated_panel(service, "mobile")
    store, pid = service.storage, project["id"]
    ctx = ToolContext(service, pid, run_id="run_levels", task_id="task_levels", state=dict(
        acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)), agent_game_gate=True, single_agent=True,
        game_production=dict(decision_probe=production_probe(PROMPT, None, True), mode="agent", silent=True, gates=[])))
    monkeypatch.setattr(decision_probe, "native_main_vision", lambda ctx: True)

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, scenario)
        assert entry["ok"]
        args = DecisionArgs(evidence_id=entry["id"])
        ctx.state["used_playtest_pages"] = 6
        with pytest.raises(ToolFailure, match="保留"):
            await probe_game_decision(ctx, args)
        ctx.state["used_playtest_pages"] = 5
        result = await probe_game_decision(ctx, args)
        trial = result.receipt["decision_probe"]
        assert playtest.used_playtest_pages(ctx.state) == 6 and len(ctx.state["playtests"]) == 1
        assert trial["transfer_signal"] == "same_inputs_won" and set(trial["routes"]) == {"original", "idle"}
        assert trial["campaign"]["status"] == "won" and "连续通过全部 2 关" in result.text
        assert result.images == [trial["contact_sheet"]]
        root = store.project_dir(pid)
        assert read_image(safe_join(root, result.images[0]["path"]))[1]["sha256"] == result.images[0]["sha256"]
        folder = root / "runtime/playtests" / trial["id"] / "idle"
        idle = json.loads((folder / "report.json").read_text("utf-8"))
        (folder / idle["screenshots"][-1]["file"]).write_bytes((folder / idle["screenshots"][0]["file"]).read_bytes())
        with pytest.raises(ValueError, match="截图已改变"):
            transfer_image(store, pid, trial, {"original": playtest.verify_playtest_files(store, pid, entry), "idle": idle})

    asyncio.run(experiment())


@pytest.mark.parametrize("enabled", [False, True])
def test_scripted_maker_only_changes_the_second_layout_after_observation(services, enabled):
    def script(messages, tools):
        done = len(tool_results(messages))
        if done == 1 and not any("末关作者解和首关输入相同" in str(item["content"]) for item in messages):
            return reply("没有可比线索")
        return reply("对照完成") if done >= len(calls) else reply("", calls[done])

    service = services(script)
    service.settings.update({"agent": {"web_level_transfer": enabled}})
    project, repeated = repeated_panel(service, "desktop")
    pid = project["id"]
    original = service.storage.game_revision(pid)
    _, changed = lamps()
    retry = repeated.model_copy(deep=True)
    retry.steps = retry.steps[:8]
    retry.steps[-1].expect = retry.steps[3].expect.model_copy(update=dict(value=10.0))
    calls = [call("play_game", **repeated.model_dump()), call("read_file", path="src/main.js"),
             call("edit_file", path="src/main.js", edits=[dict(old="[[0, 5, 6], [0, 5, 6]]", new="[[0, 5, 6], [1, 6, 8, 14]]")]),
             call("play_game", **retry.model_dump()), call("play_game", **changed.model_dump())]
    team = Team(service)

    async def experiment():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(experiment())
    task = run["tasks"][0]
    reports = task["playtests"]
    assert all(entry["ok"] for entry in reports)
    if not enabled:
        assert "decision_probe" not in run["game_production"] and len(reports) == 1
        assert service.storage.game_revision(pid) == original
        return
    diagnostic = task["diagnostics"]["decision_probe"]
    assert diagnostic["status"] == "observed" and "recheck_skipped" not in diagnostic
    trials = diagnostic["trials"]
    assert trials["baseline"]["campaign"]["status"] == "won"
    retry = trials["recheck"]
    assert retry["recheck_of"] == trials["baseline"]["id"] and retry["evidence_id"] == reports[2]["id"]
    assert retry["outcome"] == "unfinished" and retry["campaign"]["levels"][-1]["progress"] == 10
    assert retry["campaign"]["route"] == "carry" and "transfer_signal" not in retry
    assert "新版作者路线已通关" in str(service.model.requests[-1]["messages"])
    assert len(reports) == 3 and original != reports[1]["revision"] == reports[2]["revision"]
    assert reports[1]["checks"][-1]["actual"] == 10
    assert any(check["actual"] == "won" for check in reports[2]["checks"])
