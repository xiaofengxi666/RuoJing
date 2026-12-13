import asyncio
import copy
import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.playtesting import PlayScenario
from ruojing.quality_routes import ROUTE_FILE
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.strategy_search import check_strategy_search
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolOutput
from ruojing.strategy_search import alternatives, comparison, observation, prechoice_text_change, strategy_plan
from ruojing.tools import playtest
from test_decision_probe import PROMPT, make_context
from test_slide_evidence import GAME, ice_routes


def harvest():
    return PlayScenario(name="收获", seed=17, steps=[
        dict(action="click", selector="#start", label="出发"),
        dict(action="key", key="KeyW", label="choice"),
        dict(action="key", key="ArrowDown", duration_ms=300, label="choice-result", capture=True,
             expect=dict(area="controls", path="score", value=10)),
        dict(action="key", key="ArrowDown", duration_ms=120, label="继续"),
        dict(action="key", key="KeyA", label="收获", capture=True, expect=dict(area="ending", path="phase", value="won")),
        dict(action="click", selector="#restart", label="重开", expect=dict(area="restart", path="turn", value=0)),
    ])


def harvest_report():
    states = [dict(turn=turn, phase="won" if turn == 4 else "playing", score=5 * turn, lives=2) for turn in range(5)]
    return dict(id="pt_demo", ok=True, device="desktop", capture_environment=dict(seed=17, width=1440, height=900, device_scale_factor=1),
                steps=[dict(observation=dict(state=state)) for state in states],
                checks=[dict(area="ending", step=4, passed=True)],
                screenshots=[dict(step_index=index, state=states[index].copy()) for index in (2, 4)])


def test_search_uses_distinct_observed_inputs_and_keeps_the_suffix():
    scenario = harvest()
    before = scenario.model_dump()
    routes = dict(alternatives(scenario, strategy_plan(scenario)))
    assert list(routes) == [2, 4]
    assert routes[2].steps[1].duration_ms == 300 and routes[4].steps[1].key == "KeyA"
    for route in routes.values():
        assert route.seed == 17 and len(route.steps) == 5 and route.steps[0].selector == "#start"
        assert [step.key for step in route.steps[2:]] == ["ArrowDown", "ArrowDown", "KeyA"]
        assert all(not step.expect and not step.purpose and not step.burst for step in route.steps)
    assert scenario.model_dump() == before
    assert not strategy_plan(scenario.model_copy(update={"seed": None}))
    assert not strategy_plan(scenario.model_copy(update={"steps": scenario.steps[:4]}))


@pytest.mark.parametrize("problem", ["phase", "unfinished", "missing", "hud", "boolean", "cost", "device", "seed",
                                     "turn", "error", "early", "unsettled"])
def test_unreliable_or_costly_shortcuts_are_not_substitutes(problem):
    scenario = harvest()
    plan = strategy_plan(scenario)
    report = harvest_report()
    reference = observation(report, scenario, plan, original=True)
    assert reference and comparison(reference, reference) == "substitute"
    if problem == "phase":
        report["steps"][4]["observation"]["state"]["phase"] = report["screenshots"][1]["state"]["phase"] = "lost"
    elif problem == "unfinished":
        report["steps"][4]["observation"]["state"]["phase"] = report["screenshots"][1]["state"]["phase"] = "playing"
    elif problem == "unsettled":
        report["control_settle_timeouts"] = 1
    elif problem == "missing":
        report["screenshots"].pop()
    elif problem == "hud":
        report["screenshots"][0]["state"]["score"] = 11
    elif problem == "boolean":
        report["steps"][2]["observation"]["state"]["score"] = True
    elif problem == "cost":
        report["steps"][4]["observation"]["state"]["lives"] = report["screenshots"][1]["state"]["lives"] = 1
    elif problem == "device":
        report["device"] = "mobile"
    elif problem == "seed":
        report["capture_environment"]["seed"] = 18
    elif problem == "turn":
        report["steps"][1]["observation"]["state"]["turn"] = 0
    elif problem == "error":
        report["blocked_inputs"] = [1]
    else:
        report["early_ending"] = dict(index=2)
    other = observation(report, scenario, plan)
    assert comparison(reference, other) == ("different" if problem in {"phase", "cost"} else "unverified")


def test_moving_the_intermediate_reward_does_not_fix_a_later_tie():
    scenario = harvest()
    plan = strategy_plan(scenario)
    reference = observation(harvest_report(), scenario, plan, original=True)
    other = copy.deepcopy(reference)
    other["checkpoint"].update(tileId=34, score=0)
    assert comparison(reference, other) == "rejoined"
    assert comparison(reference, other, preserve_reference=True) == "regressed"
    other["ending"]["turn"] += 1
    assert comparison(reference, other, preserve_reference=True) == "unverified"
    other["before"]["turn"] += 1
    assert comparison(reference, other) == "unverified"


def test_prechoice_text_excludes_post_action_explanations_and_unreadable_samples():
    initial = dict(initial=dict(text="开始"), steps=[dict(observation=dict(text="等待 1 回合")),
                                                dict(observation=dict(text="落地"))])
    revised = copy.deepcopy(initial)
    revised["steps"][0]["observation"]["text"] = "等待\n1 回合"
    revised["steps"][1]["observation"]["text"] = "没等就捉不到金鱼"
    assert prechoice_text_change(initial, revised, 1) == "unchanged"
    revised["steps"][0]["observation"]["text"] = "等 1 回合，下一滑可捉金鱼"
    assert prechoice_text_change(initial, revised, 1) == "changed"
    for text in (None, "潮" * 4000):
        revised["initial"]["text"] = text
        assert prechoice_text_change(initial, revised, 1) == "unverified"
    empty = dict(initial=dict(text=""), steps=[])
    assert prechoice_text_change(empty, empty, 0) == "unverified"


def test_cost_only_decisions_compare_final_losses_without_inventing_rewards():
    scenario = harvest()
    scenario.steps[2].expect.path = "breaches"
    scenario.steps[2].expect.value = 0
    plan = strategy_plan(scenario)
    report = harvest_report()
    for index, step in enumerate(report["steps"]):
        state = step["observation"]["state"]
        state.pop("score")
        state["breaches"] = int(index == 4)
    for frame in report["screenshots"]:
        frame["state"] = report["steps"][frame["step_index"]]["observation"]["state"]
    reference = observation(report, scenario, plan, original=True)
    report["screenshots"][0]["state"]["breaches"] = 1
    assert comparison(reference, observation(report, scenario, plan)) == "rejoined"
    report["screenshots"][1]["state"]["breaches"] = 2
    assert comparison(reference, observation(report, scenario, plan)) == "different"
    report["screenshots"][1]["state"].pop("breaches")
    assert comparison(reference, observation(report, scenario, plan)) == "unverified"


@pytest.fixture
def search_agent(services, scripted_playtesting, monkeypatch):
    ctx = make_context(services(lambda *_: pytest.fail("不需要模型")))
    ctx.state["game_production"].update(strategy_search=True)
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=1), max_steps=8, max_task_seconds=300,
                            result=SimpleNamespace(diagnostics={}, artifacts=[]), calls=[], mode="original",
                            _history=[], _call_scope=lambda: ["play_game"], _has_steering=lambda **kwargs: False,
                            _elapsed=lambda: 0, _checkpoint=lambda: None, _release_web_wrap_up=lambda: None)

    async def browser(executable, game, output, scenario, **options):
        options.pop("stop_at_ending", None)
        report = await scripted_playtesting(executable, game, output, scenario, **options)
        raw = harvest_report()
        if scenario.name == "strategy-2" or agent.mode == "regression" and scenario.name == "收获":
            raw["steps"][4]["observation"]["state"]["score"] = raw["screenshots"][1]["state"]["score"] = 15
        if agent.mode == "delayed" and scenario.name == "收获":
            raw["steps"][2]["observation"]["state"]["score"] = raw["screenshots"][0]["state"]["score"] = 0
        if agent.mode == "drift" and scenario.name == "strategy-4":
            raw["capture_environment"]["seed"] = 56
        for frame in raw["screenshots"]:
            frame.update(file="frame.png", label="结果")
        report.update(raw)
        return report

    async def execute(request, key):
        scenario = PlayScenario.model_validate_json(request.arguments)
        agent.calls.append(scenario.name)
        await playtest.record_playtest(replace(ctx, active_call_key=key), scenario)
        return True, ToolOutput("已尝试")

    monkeypatch.setattr(playtest, "run_scenario", browser)
    agent._call = execute
    asyncio.run(playtest.record_playtest(ctx, harvest()))
    return agent


@pytest.mark.parametrize(("mode", "expected"), [("original", "substitute"), ("regression", "regressed"),
                                                ("delayed", "regressed"), ("drift", "unverified")])
def test_search_tries_second_move_and_replays_the_frozen_witness_only_once(search_agent, mode, expected):
    agent = search_agent
    ctx = agent.ctx
    assert asyncio.run(check_strategy_search(agent))
    log = agent.result.diagnostics["strategy_search"]
    assert log["witness"] == 4 and [row["outcome"] for row in log["attempts"]] == ["different", "substitute"]
    assert agent.calls == ["strategy-2", "strategy-4"] and "KeyA" in agent._history[-1]["content"]
    checkpoint = saved_state(ctx)
    ctx.state.pop("choice_previews")
    restore_state(ctx, checkpoint)
    store = ctx.services.storage
    store.write_game_file(ctx.project_id, ROUTE_FILE, "{}")
    asyncio.run(check_strategy_search(agent))
    assert len(agent.calls) == 2 and log["recheck_skipped"] == "no_gameplay_edit"
    agent.mode = mode
    store.write_game_file(ctx.project_id, "level.json", '{"distance": 3}')
    asyncio.run(check_strategy_search(agent))
    assert log["recheck"]["outcome"] == expected
    assert agent.calls[2:] == (["收获"] if expected == "regressed" else ["收获", "strategy-4"])
    pages = playtest.used_playtest_pages(ctx.state)
    store.write_game_file(ctx.project_id, "level.json", '{"distance": 4}')
    asyncio.run(check_strategy_search(agent))
    assert log["status"] == "stale" and playtest.used_playtest_pages(ctx.state) == pages <= 5
    assert len(ctx.state["playtests"]) == 1


def test_search_preserves_delivery_quota_and_revalidates_evidence(search_agent):
    agent = search_agent
    ctx = agent.ctx
    ctx.state["used_playtest_pages"] = 5
    asyncio.run(check_strategy_search(agent))
    assert agent.result.diagnostics.pop("strategy_search")["reason"] == "page_budget" and not agent.calls
    ctx.state["used_playtest_pages"] = 1
    asyncio.run(check_strategy_search(agent))
    log = agent.result.diagnostics["strategy_search"]
    ctx.state["choice_previews"][log["attempts"][-1]["evidence_id"]]["report_sha"] = "damaged"
    ctx.services.storage.write_game_file(ctx.project_id, "level.json", "{}")
    asyncio.run(check_strategy_search(agent))
    assert log["recheck_skipped"] == "invalid_evidence" and len(agent.calls) == 2


def test_disabled_search_and_recheck_do_not_spend_extra_pages(search_agent):
    agent = search_agent
    ctx = agent.ctx
    ctx.state["game_production"]["strategy_search"] = False
    assert not asyncio.run(check_strategy_search(agent)) and not agent.calls
    ctx.state["game_production"].update(strategy_search=True, decision_recheck=False)
    asyncio.run(check_strategy_search(agent))
    ctx.services.storage.write_game_file(ctx.project_id, "level.json", "{}")
    asyncio.run(check_strategy_search(agent))
    assert agent.result.diagnostics["strategy_search"]["recheck_skipped"] == "disabled" and len(agent.calls) == 2


def momentum_routes():
    routes = ice_routes("hud")
    for pair in routes.values():
        pair["B"] = copy.deepcopy(pair["B"])
        for steps in pair.values():
            next(step for step in steps if step["label"] == "choice-result")["purpose"] = "core"
            steps[-2]["capture"] = True
        down = pair["B"][-2]
        finish = dict(pair["B"][1], label="归岸", expect=down.pop("expect"), purpose=None)
        pair["B"].insert(-1, finish)
    return routes


@pytest.mark.parametrize("contract", [False, True])
def test_real_browser_search_edits_level_and_rechecks_both_routes(services, contract):
    routes = momentum_routes()
    calls = []

    def script(messages, tools):
        count = len(tool_results(messages))
        if not contract and not count:
            return reply("", call("play_game", name="冰湖取物", device="mobile", seed=537, steps=routes["mobile"]["A"]))
        prompts = [str(message["content"]) for message in messages if message["role"] == "user"]
        if any("发现替代走法" in prompt for prompt in prompts) and len(calls) < 2:
            calls.append("read" if not calls else "edit")
            if len(calls) == 1:
                return reply("", call("read_file", path="src/main.js"))
            return reply("", call("edit_file", path="src/main.js", edits=[dict(old="const bonusRun = 1;", new="const bonusRun = 3;")]))
        return reply("结束制作")

    service = services(script)
    store = service.storage
    project = store.create_project("等回合搜寻", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.ensure_scaffold(pid)
    page, source = GAME.read_text("utf-8").replace("VARIANT", "momentum").split("<script>")
    store.write_game_file(pid, "index.html", page + '<script src="src/main.js"></script></html>')
    store.write_game_file(pid, "src/main.js", source.split("</script>")[0])
    tuning = dict(version=1, parameters=[dict(id=f"cost_{index}", name="消耗", value=2, min=1, max=5, step=1)
                                         for index in range(4)])
    store.write_game_file(pid, "tuning.json", json.dumps(tuning))
    prompt = PROMPT + "无需音频。"
    if contract:
        store.write_game_file(pid, ROUTE_FILE, json.dumps(routes))
        prompt += '\n玩法验收契约：{"metric":"tileId","wait_turn":true,"seed":537}'
    team = Team(service)

    async def run_agent():
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_agent())
    task = run["tasks"][0]
    result = task.get("diagnostics", {}).get("strategy_search")
    assert result and calls == ["read", "edit"], (run["error"], result, task.get("result"))
    assert result["device"] == ("desktop" if contract else "mobile") and result["seed"] == 537
    assert result["reference"]["tiles"] == ["0", "0", "4"]
    attempt, = result["attempts"]
    assert attempt["outcome"] == "substitute" and attempt["observation"]["tiles"] == ["0", "2", "4"]
    assert attempt["observation"]["ending"]["score"] == 300
    check = result["recheck"]
    assert check["revision"] != result["revision"] and check["outcome"] == "different", result
    assert check["prechoice_text"] == "unchanged"
    assert check["reference"]["ending"]["score"] == 300 and check["alternative"]["ending"]["score"] == 0
    assert check["alternative"]["ending"]["turn"] == check["reference"]["ending"]["turn"] == 3
    assert attempt["evidence_id"] not in {entry["id"] for entry in task["playtests"]}
    assert check["alternative"]["evidence_id"] not in {entry["id"] for entry in task["playtests"]}
    if contract:
        assert run["status"] == "completed" and len(task["playtests"]) == 8, run["error"]
        assert json.loads((store.game_dir(pid) / ROUTE_FILE).read_text("utf8")) == routes
    else:
        assert run["status"] != "completed" and len(task["playtests"]) == 1


BRIDGE = Path(__file__).parent / "fixtures" / "bridge_strategy"
BRIDGE_PROMPT = ("做一款守桥塔防游戏，玩家可以建支塔或升级主塔。双河来潮时先建支塔应比一直升主塔更值得，"
                 "主河独涨时升级仍应有优势。保留现有两种开局和三潮玩法，无需音频。\n"
                 '玩法验收契约：{"metric":"score","relation":"greater","seed":817}')


def bridge_routes():
    def steps(device, first, second):
        def press(selector, label, area, path, value, **settings):
            return dict(action="touch" if device == "mobile" else "click", selector="#" + selector, label=label,
                        expect=dict(path=path, area=area, value=value), **settings)

        return [press("start", "开闸", "start", "phase", "playing"),
                press(first, "choice-result", "progress", "score", 3 if first == "build" else 2, purpose="core", capture=True),
                press(second, "第二潮", "controls", "energy", 1),
                press("upgrade", "第三潮", "ending", "phase", "won", capture=True),
                press("restart", "重开", "restart", "turn", 0)]

    return {device: {"A": steps(device, "build", "upgrade"), "B": steps(device, "upgrade", "build")}
            for device in ("desktop", "mobile")}


@pytest.mark.parametrize("metric", ["score", "breaches"])
def test_real_browser_search_detects_a_bridge_tie_after_a_weaker_first_wave(services, metric):
    feedback = []

    def script(messages, tools):
        feedback.extend(message["content"] for message in messages if message["role"] == "user"
                        and str(message["content"]).startswith("发现替代走法"))
        return reply("验收当前版本")

    service = services(script)
    store = service.storage
    project = store.create_project("潮灯渡", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    for path in ("index.html", "src/main.js", "tuning.json"):
        store.write_game_file(pid, path, (BRIDGE / path).read_text("utf8"))
    routes = bridge_routes()
    prompt = BRIDGE_PROMPT
    if metric == "breaches":
        prompt = prompt.replace('"score","relation":"greater"', '"breaches","relation":"different"')
        for pair in routes.values():
            for branch, steps in pair.items():
                steps[1]["expect"].update(path=metric, value=int(branch == "B"))
    store.write_game_file(pid, ROUTE_FILE, json.dumps(routes))
    team = Team(service)

    async def play():
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low", game_wiki_enabled=False)
        await team.active[run["id"]]
        return run

    run = asyncio.run(play())
    task = run["tasks"][0]
    trial = task.get("diagnostics", {}).get("strategy_search")
    assert trial and trial["status"] == "rejoined", (run["error"], trial)
    assert run["status"] == "completed", run["error"]
    attempt, = trial["attempts"]
    original, alternate = trial["reference"], attempt["observation"]
    assert original["checkpoint"]["score"] == 3 and alternate["checkpoint"]["score"] == 2
    assert original["ending"] == alternate["ending"] and original["ending"]["score"] == 13
    if metric == "breaches":
        assert original["checkpoint"][metric] == 0 and alternate["checkpoint"][metric] == 1
        assert original["ending"][metric] == 1 and metric in feedback[0]
    assert feedback and "#build" in feedback[0] and feedback[0].count("#upgrade") == 3
    assert "recheck" not in trial and attempt["evidence_id"] not in {row["id"] for row in task["playtests"]}
