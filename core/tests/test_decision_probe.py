import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.decision_probe import (decision_routes, decision_window, infer_decision, measured_outcome,
                                    strategy_observation, strategy_window)
from ruojing.game_production import production_prompt
from ruojing.playtest_assets import read_json
from ruojing.playtesting import PlayScenario
from ruojing.quality_routes import ROUTE_FILE, requested_routes
from ruojing.runtime.agent_delivery import game_contract, verify_agent_delivery
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.tools import decision_probe, playtest
from ruojing.tools.decision_probe import DecisionArgs, probe_game_decision
from ruojing.web_quality_benchmark import SUITE


PROMPT = "做一款回合解谜游戏，玩家可以观察潮汐后等待或立即出发。"


def test_plain_prompts_get_a_hypothesis_not_a_delivery_requirement():
    cases = read_json(SUITE)["cases"]
    for case in cases:
        prompt = case["prompt"]
        assert requested_routes(prompt) is None
        probe = infer_decision(prompt)
        assert probe and probe["source"] in prompt and probe["focus"]
    assert infer_decision("Make a game where players can save energy or open a gate.")
    assert infer_decision("做个资源游戏，粮食该在当下和冬天之间如何取舍？")


@pytest.mark.parametrize("prompt", [
    "完整游戏，桌面和手机均能玩", "做一款游戏，玩家可以用键盘或触屏操作。", "做一款没有分支的游戏，玩家可以左跑或右跑。",
    "做一款游戏，玩家可以选择中文或者英文语言。", "做游戏原型，玩家可建塔或升级。", "只做游戏海报，选择暖色或冷色。",
    "做一款游戏，不要玩家在逃跑或躲藏之间选择。", "Make a game where players can use mouse or touch.",
    "做一款游戏，玩家可以在电脑或手机上玩。", "做一款游戏，玩家可以选择中文或英文。",
])
def test_non_decisions_are_not_probed(prompt):
    assert infer_decision(prompt) is None


def lake(device="desktop"):
    def target(key):
        if device == "desktop":
            return dict(action="key", key=key)
        return dict(action="touch", selector="#" + key)

    return PlayScenario(name="等待后出发", device=device, seed=17, steps=[
        dict(**target("Enter"), label="start"), dict(**target("ArrowDown"), label="下到岔口"),
        dict(**target("Space"), label="wait-turn", purpose="core", expect=dict(area="controls", path="turn", value=2)),
        dict(**target("ArrowRight"), label="choice-result", capture=True, expect=dict(area="ending", path="phase", value="won")),
        dict(**target("Enter"), label="restart", expect=dict(area="restart", path="phase", value="ready")),
    ])


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_mutations_keep_setup_and_drop_assertions_and_restart(tmp_path, device):
    scenario = lake(device)
    window = decision_window(scenario)
    assert window == (2, 3, "phase")
    variants = decision_routes(tmp_path, scenario, window)
    assert list(variants) == ["original", "omit", "repeat"]
    assert all(route.device == device and route.seed == 17 for route in variants.values())
    names = {name: [step.label for step in route.steps] for name, route in variants.items()}
    assert names["omit"] == ["start", "下到岔口", "choice-result"]
    assert names["repeat"] == ["start", "下到岔口", "choice-result", "choice-result"]
    assert all(step.expect is None and step.purpose is None for route in variants.values() for step in route.steps)
    assert scenario.steps[2].expect and scenario.steps[3].expect and len(scenario.steps) == 5
    for change in (dict(seed=None), dict(standalone=True), dict(entry="demo.html"), dict(visual_setup={"scene": "test"})):
        assert not decision_window(scenario.model_copy(update=change))


def test_later_core_input_can_be_its_own_result_without_repeating_after_a_win(tmp_path):
    scenario = lake()
    scenario.steps[1].purpose = "core"
    scenario.steps[2].label = "prepare"
    scenario.steps[3].purpose = "core"
    window = decision_window(scenario)
    assert window == (3, 3, "phase")
    routes = decision_routes(tmp_path, scenario, window)
    assert list(routes) == ["original", "delay"]
    assert routes["delay"].steps[3].action == "wait" and routes["delay"].steps[4].key == "ArrowRight"


def test_optional_pair_matches_real_actions_and_still_gets_a_new_counterexample(tmp_path):
    scenario = lake()
    original = scenario.model_dump()["steps"][:4]
    other = original[:2] + original[3:]
    manifest = tmp_path / ROUTE_FILE
    manifest.write_text(json.dumps({"desktop": {"A": original, "B": other}}), encoding="utf-8")
    assert list(decision_routes(tmp_path, scenario, decision_window(scenario))) == ["original", "alternate", "repeat"]
    other[0] = {**other[0], "key": "Space"}
    manifest.write_text(json.dumps({"desktop": {"A": original, "B": other}}), encoding="utf-8")
    assert "alternate" not in decision_routes(tmp_path, scenario, decision_window(scenario))


def test_observation_requires_real_scalar_and_clean_page():
    record = dict(ok=True, steps=[dict(observation=dict(state={"outcome": {"total": 0}}))])
    assert measured_outcome(record, 0, "outcome.total") == 0
    assert measured_outcome(record, 0, "outcome") is None
    assert measured_outcome(record, 1, "outcome.total") is None
    assert measured_outcome(dict(record, blocked_requests=["blocked"]), 0, "outcome.total") is None


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_strategy_routes_keep_start_and_timing_but_never_assert_the_win(tmp_path, device):
    scenario = scenarios(device, ["core"])[0].model_copy(update={"seed": 73})
    scenario.steps[1].duration_ms = 240
    window = decision_window(scenario)
    assert window == (1, 5, "phase")
    routes = decision_routes(tmp_path, scenario, window)
    assert list(routes) == ["original", "random", "idle"]
    assert routes == decision_routes(tmp_path, scenario, window)
    for route in routes.values():
        assert route.steps[0].selector == scenario.steps[0].selector
        assert route.device == device and route.seed == 73
        assert [step.duration_ms for step in route.steps] == [step.duration_ms for step in scenario.steps[:6]]
        assert all(step.expect is None and not step.burst for step in route.steps)
    assert all(step.action == "wait" and not step.hold for step in routes["idle"].steps[1:])
    targets = {name: [step.selector or step.key for step in route.steps] for name, route in routes.items()}
    assert targets["random"] != targets["original"] and sorted(targets["random"]) == sorted(targets["original"])
    assert scenario.steps[5].expect.value == "won" and len(scenario.steps) > 6
    scenario.steps[2].label = "choice"
    assert strategy_window(scenario) is None
    scenario.steps[2].label = "走一步"
    scenario.steps[2].hold = ["Space"]
    assert strategy_window(scenario) is None


def test_same_win_can_hide_a_different_progress_trace():
    def route(values):
        return dict(ok=True, steps=[dict(observation=dict(state=dict(wet=value))) for value in values])

    trial = dict(progress_metric="wet", decision_step=1, routes={
        "original": dict(value="won"), "random": dict(value="won"), "idle": dict(value="playing")})
    reports = dict(original=route([1, 2, 4, 5]), random=route([1, 1, 1, 5]))
    assert strategy_observation(trial, reports) == dict(strategy_signal="random_won",
                                                       progress_difference=dict(step=1, original=2, random=1))
    reports["random"] = route([1, 2, 4, 5])
    assert strategy_observation(trial, reports) == dict(strategy_signal="random_won")


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_ice_strategy_and_burst_feedback_in_real_browser(services, device):
    from ruojing.template_catalog import catalog, write_game

    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)
    ctx.state["game_production"]["playtest_polish"] = True
    if not service.engine_for(ctx.project).browser():
        pytest.skip("requires Chromium")
    store, pid = service.storage, ctx.project_id
    _, files, routes = next(catalog(["tpl_00000000100e"]))
    write_game(store.game_dir(pid), files)
    data = next(route for route in routes if route.device == device).model_dump()
    data["seed"] = 123
    data["steps"][1].update(purpose="core", burst=True)

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, PlayScenario.model_validate(data))
        assert entry["ok"]
        burst = playtest.verify_playtest_files(store, pid, entry)["burst"]
        assert playtest.model_view(entry)["polish"]["burst"]["changed_pixel_fractions"] == burst["changed_pixel_fractions"]
        assert len(burst["changed_pixel_fractions"]) == 4
        assert max(burst["changed_pixel_fractions"]) == burst["changed_pixel_fraction"]
        output = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        trial = output.receipt["decision_probe"]
        assert trial["status"] == "observed" and trial["strategy_signal"] == "reference_only"
        assert trial["progress_metric"] == "slides"
        assert trial["routes"]["original"]["value"] == "won"
        assert trial["routes"]["idle"]["value"] == "playing" and trial["routes"]["idle"]["progress"] == 0
        assert "随机乱序" in output.text and "不是胜率" in output.text
        assert playtest.used_playtest_pages(ctx.state) == 3 and len(ctx.state["playtests"]) == 1

    asyncio.run(experiment())


@pytest.fixture
def simulated(scripted_playtesting, monkeypatch):
    calls = []

    async def browser(browser, game, folder, scenario, **options):
        calls.append(scenario.name)
        if scenario.name.startswith("decision-"):
            assert options.pop("stop_at_ending") is True
        report = await scripted_playtesting(browser, game, folder, scenario, **options)
        report["capture_environment"] = dict(seed=scenario.seed)
        keys = [step.key for step in scenario.steps]
        last = "lost" if keys == ["Enter", "ArrowDown", "ArrowRight"] else "won"
        report["steps"] = [dict(observation=dict(state={"phase": last if index >= 2 else "playing"}))
                           for index, step in enumerate(scenario.steps)]
        return report

    monkeypatch.setattr(playtest, "run_scenario", browser)
    monkeypatch.setattr(decision_probe, "run_scenario", browser)
    return calls


def make_context(service):
    project = service.storage.create_project("玩法观察", "web", "2d")
    pid = project["id"]
    service.ensure_scaffold(pid)
    return ToolContext(service, pid, run_id="run_probe", task_id="task_probe", state=dict(
        acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)), agent_game_gate=True, single_agent=True,
        game_production=dict(decision_probe=infer_decision(PROMPT), mode="agent", silent=True, gates=[])))


def test_agent_automatically_finds_shortcut_without_signing_qa(services, simulated):
    def script(messages, tools):
        if not tool_results(messages):
            return reply("", call("play_game", **lake().model_dump()))
        return reply("完成观察")

    service = services(script)
    pid = service.storage.create_project("单局对照", "web", "2d")["id"]
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert "choice_routes" not in run["game_production"]
    assert "玩法研究建议" in production_prompt(run["game_production"])
    assert len(task["playtests"]) == 1 and run["status"] != "completed"
    assert simulated == ["等待后出发", "decision-omit", "decision-repeat"]
    trial = task["diagnostics"]["decision_probe"]["trials"]["baseline"]
    assert trial["status"] == "observed" and trial["evidence_scope"] == "decision_observation"
    assert [row["value"] for row in trial["routes"].values()] == ["won", "lost", "won"]
    assert trial["routes"]["repeat"]["matches_original"] and not trial["routes"]["omit"]["matches_original"]
    assert any("ArrowRight → ArrowRight" in str(message["content"]) for message in service.model.requests[1]["messages"])
    assert verify_agent_delivery(service.storage, run, [task])[0] == "incomplete"


def test_agent_warns_of_idle_win_without_replacing_delivery_evidence(services, simulated):
    scenario = scenarios("desktop", ["core"])[0].model_dump()
    scenario["seed"] = 0

    def script(messages, tools):
        return reply("完成") if tool_results(messages) else reply("", call("play_game", **scenario))

    service = services(script)
    pid = service.storage.create_project("自动获胜", "web", "2d")["id"]
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    trial = task["diagnostics"]["decision_probe"]["trials"]["baseline"]
    assert simulated == ["core", "decision-random", "decision-idle"]
    assert trial["strategy_signal"] == "idle_won"
    assert "挂机也获胜" in str(service.model.requests[1]["messages"])
    assert len(task["playtests"]) == 1 and run["status"] != "completed"


def test_unmatched_strategy_seed_is_not_a_player_loss(services, simulated, monkeypatch):
    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)
    browser = decision_probe.run_scenario

    async def changed_seed(*args, **options):
        report = await browser(*args, **options)
        if report["name"] == "decision-random":
            report["capture_environment"]["seed"] = 42
        return report

    async def experiment():
        scenario = scenarios("desktop", ["core"])[0].model_copy(update={"seed": 123})
        entry, _ = await playtest.record_playtest(ctx, scenario)
        monkeypatch.setattr(decision_probe, "run_scenario", changed_seed)
        output = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        trial = output.receipt["decision_probe"]
        assert trial["status"] == trial["strategy_signal"] == "unverified"
        assert trial["routes"]["random"]["value"] is None and "同种子" in output.text

    asyncio.run(experiment())


def test_explicit_contract_wins_even_for_a_tradeoff(services, monkeypatch):
    async def no_routes(agent, requirement, *, final):
        return ("incomplete", "缺少显式路线") if final else None

    monkeypatch.setattr("ruojing.runtime.route_verification.check_saved_routes", no_routes)
    service = services(lambda *_: reply("完成"))
    pid = service.storage.create_project("强制选择", "web", "2d")["id"]
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT + '\n玩法验收契约：{"metric":"score"}', mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    policy = asyncio.run(execute())["game_production"]
    assert policy["choice_routes"]["metric"] == "score" and "decision_probe" not in policy
    assert "probe_game_decision" not in service.model.requests[0]["tools"]


def test_ablation_keeps_the_game_gate_without_research_or_extra_calls(services, simulated):
    from scripts.benchmark_web import agent_overrides

    def script(messages, tools):
        return reply("完成") if tool_results(messages) else reply("", call("play_game", **lake().model_dump()))

    service = services(script)
    service.settings.update({"agent": agent_overrides(["web_decision_probe=false"])})
    pid = service.storage.create_project("原始基线", "web", "2d")["id"]
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["agent_game_gate"] and "decision_probe" not in run["game_production"]
    assert "probe_game_decision" not in service.model.requests[0]["tools"] and simulated == ["等待后出发"]


def test_probe_budget_provenance_and_recovery(services, simulated):
    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, lake())
        args = DecisionArgs(evidence_id=entry["id"])
        ctx.state["used_playtest_pages"] = 5
        with pytest.raises(ToolFailure, match="保留"):
            await probe_game_decision(ctx, args)
        ctx.state["used_playtest_pages"] = 4
        for field in ("revision", "run_id", "contract_hash"):
            previous = entry[field]
            entry[field] = "old"
            with pytest.raises(ToolFailure, match="当前版本"):
                await probe_game_decision(ctx, args)
            entry[field] = previous
        assert len(simulated) == 1
        await probe_game_decision(ctx, args)
        assert playtest.used_playtest_pages(ctx.state) == 6
        snapshot = saved_state(ctx)
        ctx.state.pop("decision_trials")
        restore_state(ctx, snapshot)
        with pytest.raises(ToolFailure, match="已使用"):
            await probe_game_decision(ctx, args)
        assert len(ctx.state["playtests"]) == 1 and len(simulated) == 3

    asyncio.run(experiment())


def test_tuning_is_one_legal_change_in_a_disposable_copy(services, simulated, monkeypatch):
    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)
    store, pid = service.storage, ctx.project_id
    tuning = dict(version=1, parameters=[dict(id=f"gain_{index}", name="收益", value=2, min=1, max=5, step=1)
                                         for index in range(4)])
    store.write_game_file(pid, "tuning.json", json.dumps(tuning))
    revision = store.game_revision(pid)
    browser = decision_probe.run_scenario
    snapshots = []

    async def inspect_copy(executable, game, folder, route, **options):
        snapshots.append(game)
        assert game != store.game_dir(pid) and store.game_revision(pid) == revision
        assert [item["value"] for item in read_json(game / "tuning.json")["parameters"]] == [2, 2, 1, 2]
        assert options["extra_pages"] == 0 and all(step.expect is None for step in route.steps)
        return await browser(executable, game, folder, route, **options)

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, lake())
        base = DecisionArgs(evidence_id=entry["id"])
        await probe_game_decision(ctx, base)
        for parameter, value in (("unknown", 2), ("gain_2", 2), ("gain_2", 2.5), ("gain_2", 0)):
            with pytest.raises((ValueError, ToolFailure)):
                await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"], tuning=dict(id=parameter, value=value)))
        assert playtest.used_playtest_pages(ctx.state) == 3
        monkeypatch.setattr(decision_probe, "run_scenario", inspect_copy)
        args = DecisionArgs(evidence_id=entry["id"], tuning=dict(id="gain_2", value=1))
        output = await probe_game_decision(ctx, args)
        assert output.receipt["decision_probe"]["tuning"] == dict(id="gain_2", previous=2, value=1)
        assert "仅副本" in output.text and len(snapshots) == 3 and not any(path.exists() for path in snapshots)
        assert store.game_revision(pid) == revision and playtest.used_playtest_pages(ctx.state) == 6
        assert len(ctx.state["playtests"]) == 1
        with pytest.raises(ToolFailure, match="已使用"):
            await probe_game_decision(ctx, args)

    asyncio.run(experiment())


def test_revision_change_mid_trial_never_publishes_a_comparison(services, simulated, monkeypatch):
    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)
    browser = decision_probe.run_scenario

    async def changed(*args, **options):
        report = await browser(*args, **options)
        service.storage.write_game_file(ctx.project_id, "edit.txt", "changed")
        return report

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, lake())
        monkeypatch.setattr(decision_probe, "run_scenario", changed)
        with pytest.raises(ToolFailure, match="工程已改变"):
            await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        assert ctx.state["decision_trials"]["baseline"]["status"] == "unverified"
        assert len(simulated) == 2 and playtest.used_playtest_pages(ctx.state) == 2

    asyncio.run(experiment())


def test_changed_setup_is_not_evidence_of_a_different_decision(services, simulated, monkeypatch):
    service = services(lambda *_: pytest.fail("无需模型"))
    ctx = make_context(service)
    browser = decision_probe.run_scenario

    async def different_start(*args, **options):
        report = await browser(*args, **options)
        report["steps"][1]["observation"]["state"]["phase"] = "menu"
        return report

    async def experiment():
        entry, _ = await playtest.record_playtest(ctx, lake())
        monkeypatch.setattr(decision_probe, "run_scenario", different_start)
        output = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        trial = output.receipt["decision_probe"]
        assert trial["status"] == "unverified" and trial["routes"]["omit"]["value"] is None
        assert "不能归因" in output.text

    asyncio.run(experiment())


def test_mobile_probe_and_normal_delivery_can_coexist_in_real_browser(services):
    mobile = scenarios("mobile", ["core"])[0].model_dump()
    mobile["seed"] = 83
    mobile["steps"][2]["label"] = "choice"
    mobile["steps"][5].update(label="choice-result", capture=True)
    calls = [call("engine_validate"), call("engine_run"), call("play_game", **mobile),
             call("play_game", **scenarios("desktop", ["core"])[0].model_dump())]

    def script(messages, tools):
        count = len(tool_results(messages))
        return reply("", calls[count]) if count < len(calls) else reply("已双端试玩")

    service = services(script)
    project = service.storage.create_project("触控选择", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.ensure_scaffold(pid)
    seed_game(service.storage.game_dir(pid), "base")
    tuning = dict(version=1, parameters=[dict(id=f"cost_{index}", name="代价", value=2, min=1, max=5, step=1)
                                         for index in range(4)])
    service.storage.write_game_file(pid, "tuning.json", json.dumps(tuning))
    team = Team(service)

    async def execute():
        run = team.start(pid, "制作一款完整游戏，玩家可以安全绕路或尝试捷径。", mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed", run["error"]
    task = run["tasks"][0]
    trial = task["diagnostics"]["decision_probe"]["trials"]["baseline"]
    assert trial["device"] == "mobile" and trial["seed"] == 83 and trial["status"] == "observed"
    assert {name: row["value"] for name, row in trial["routes"].items()} == {"original": "won", "omit": "lost", "delay": "won"}
    assert len(task["playtests"]) == 2 and task["qa"]["passed"]
    assert {entry["id"] for entry in task["playtests"]} == set(task["experience"]["evidence_ids"])
    for row in trial["routes"].values():
        path = service.storage.project_dir(pid) / row["report_url"].split(f"/files/{pid}/")[1]
        raw = read_json(path)
        assert raw["capture_environment"]["touch_emulation_enabled"] and set(raw["input_actions"]) == {"touch"}
        assert (service.storage.project_dir(pid) / row["frame"]).read_bytes().startswith(b"\x89PNG")


def test_real_browser_replays_one_parameter_without_editing_wind_game(services):
    service = services(lambda *_: pytest.fail("本地浏览器试验不调用模型"))
    ctx = make_context(service)
    if not service.engine_for(ctx.project).browser():
        pytest.skip("requires Chromium")
    store, pid = service.storage, ctx.project_id
    template = service.templates.get("tpl_00000000100d")
    for name, data in service.templates.files(template).items():
        store.write_game_bytes(pid, name, data)

    def route(actions):
        steps = [dict(action="click", selector="#start", label="start")]
        for index, action in enumerate(actions):
            key = "Space" if action == "O" else "Digit" + action
            steps.append(dict(action="key", key=key, label="choice" if index == 1 else key, duration_ms=75))
        steps[-1].update(label="choice-result", capture=True, expect=dict(area="ending", path="phase", value="won"))
        return steps

    pair = dict(A=route("12O23O12O"), B=route("13OOO"))
    store.write_game_file(pid, ROUTE_FILE, json.dumps(dict(desktop=pair)))
    before = store.game_revision(pid)

    async def experiment():
        scenario = PlayScenario(name="风渠换位", seed=123, steps=pair["A"])
        entry, _ = await playtest.record_playtest(ctx, scenario)
        assert entry["ok"], entry["errors"]
        original = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        candidate = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"], tuning=dict(id="shield_limit", value=2)))
        for output, fixed in ((original, "won"), (candidate, "lost")):
            trial = output.receipt["decision_probe"]
            assert trial["status"] == "observed", output.text
            assert trial["routes"]["original"]["value"] == "won" and trial["routes"]["alternate"]["value"] == fixed
            assert trial["routes"]["omit"]["value"] == "lost"
            if fixed == "lost":
                assert trial["routes"]["omit"]["early_ending"] == dict(index=5, phase="lost", planned_steps=9)
                assert trial["routes"]["omit"]["inputs"].endswith("Digit3/75ms → Space/75ms")
                assert trial["routes"]["alternate"]["changed_by_tuning"] and not trial["routes"]["original"]["changed_by_tuning"]
            for row in trial["routes"].values():
                path = store.project_dir(pid) / row["report_url"].split(f"/files/{pid}/")[1]
                report = read_json(path)
                assert report["capture_environment"]["seed"] == 123 and report["screenshots"]
                assert len(report["steps"]) == len(report["scenario"]["steps"])
                assert report["screenshots"][-1]["step_index"] == len(report["steps"]) - 1
        assert before == store.game_revision(pid) and len(ctx.state["playtests"]) == 1
        assert playtest.used_playtest_pages(ctx.state) == 6

    asyncio.run(experiment())
