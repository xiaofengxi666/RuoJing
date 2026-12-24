"""Exercise the repair handoff and exact browser replay with a scripted Web maker."""
import json
from copy import deepcopy

import pytest

from conftest import call, reply
from ruojing.playtesting import scenario_key
from ruojing.runtime.agent_delivery import verify_agent_delivery
from ruojing.runtime.play_repair import _diagnosis, _fault, _key, replay_problem
from test_free_delivery import GAME, route, run_game


def test_first_failed_action_uses_zero_based_steps_and_observed_state():
    check = dict(step=1, passed=False, source="state", path="power", previous=0, actual=0,
                 operator="equals", value=1, input_bindings=[dict(registration=dict(path="src/main.js", line=278))])
    row = dict(id="ev", device="desktop", entry="index.html", ok=False, input_actions=["key"], checks=[check],
               scenario=dict(steps=[dict(action="key", key="KeyF"), dict(action="key", key="KeyC",
                             expect=dict(path="power", value=1))]))
    data = _diagnosis(row)
    assert data["step"] == 1 and data["action"]["key"] == "KeyC" and data["previous_action"]["key"] == "KeyF"
    assert data["previous"] == data["actual"] == 0 and data["value"] == 1 and data["registration"]["line"] == 278
    for override in (dict(ok=True), dict(input_actions=[]), dict(standalone=True), dict(evidence_scope="preview"),
                     dict(entry="demo.html"), dict(errors=["试玩超时"], checks=[]), dict(blocked_inputs=[1]),
                     dict(input_timing=[dict(step=1, late_ms=151)]), dict(device="mobile"),
                     dict(checks=[dict(check, source="self_test")]), dict(checks=[dict(check, step=-1)])):
        assert not _fault(dict(row, **override))


@pytest.mark.parametrize("change", ["delay", "wait", "expect", "seed", "device", "input", "missing", "original"])
def test_repair_condition_accepts_only_the_original_scenario(change):
    row = dict(device="desktop", ok=True, screenshots=[{}], checks=[dict(passed=True)], input_actions=["click"],
               scenario=dict(device="desktop", seed=7, steps=[dict(action="click", selector="#go", duration_ms=150,
                             expect=dict(value=1))]))
    repair = dict(run_id="r", contract="c", routes=[dict(device="desktop", id="origin", scenario=_key(row))])
    step = row["scenario"]["steps"][0]
    if change == "delay":
        step["duration_ms"] += 500
    elif change == "wait":
        row["scenario"]["steps"].insert(0, dict(action="wait", duration_ms=900))
    elif change == "expect":
        step["expect"]["value"] = True
    elif change == "seed":
        row["scenario"]["seed"] = 9
    elif change == "device":
        row["device"] = "mobile"
    elif change == "input":
        step["selector"] = "#other"
    elif change == "missing":
        row["screenshots"] = []
    assert bool(replay_problem(repair, "r", "c", [row])) == (change != "original")
    assert not replay_problem(repair, "new", "c", [])
    assert not replay_problem(repair, "r", "new", [])


@pytest.mark.parametrize("fix", ["logic", "style"])
def test_automatic_replay_after_a_real_browser_failure(services, fix):
    turns = []
    css = "button{margin:30px;padding:25px}" + "/* large style */" * 100
    broken = GAME.replace("++lights===2", "(lights+=2)===2")

    def script(messages, tools):
        names = {s["function"]["name"] for s in tools or ()}
        turns.append(names)
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=broken),
                          call("write_file", path="style.css", content=css))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        if len(turns) == 2:
            assert "edit_file" not in names and "play_game" in names
            return reply("", route("desktop"))
        if len(turns) == 3:
            assert "edit_file" in names and "play_game" in names
            assert "原路线出现状态偏差" in messages[-1]["content"]
            data = json.loads(messages[-1]["content"].splitlines()[-1])
            fault, = data["routes"]
            assert fault["value"] == 1 and fault["actual"] == 2 and fault["action"]["selector"] == "#go"
            assert "(lights+=2)===2" in str(messages) and "large style" not in str(messages)
            if fix == "style":
                return reply("", call("edit_file", path="style.css", edits=[dict(old="25px", new="26px")]))
            return reply("", call("edit_file", path="src/main.js", edits=[dict(old="(lights+=2)===2", new="++lights===2")]))
        if len(turns) == 4:
            if fix == "logic":
                assert "当前版原失败路线已通过" in messages[-1]["content"]
                return reply("", route("mobile"))
            assert "原路线出现状态偏差" in messages[-1]["content"]
        return reply("已完成检查。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    run = run_game(service, max_run_tokens=100000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    diag = task["diagnostics"]
    assert "play_repair" in diag, (turns, task.get("error"), run.get("error"), diag.get("budget_phases"))
    repair = diag["play_repair"]
    assert [x["phase"] for x in diag["budget_phases"]] == ["verify", "repair"]
    assert run["token_budget"]["phase_used"]["repair"] > 0
    replay, = repair["replays"]
    initial, second = [p for p in task["playtests"] if p["device"] == "desktop"]
    assert not initial["ok"] and initial["revision"] != second["revision"]
    assert scenario_key(initial["scenario"]) == scenario_key(second["scenario"])
    assert repair["routes"][0]["id"] == initial["id"] and replay["evidence"] == [second["id"]]
    assert replay["revision"] == second["revision"]
    if fix == "style":
        assert replay["status"] == "failed" and not second["ok"]
        assert run["status"] == "incomplete"
        return
    assert second["ok"] and replay["status"] == "passed"
    assert run["status"] == "completed", (turns, task.get("error"), run.get("error"))
    assert task["termination_reason"] == "verified_delivery"
    assert set(task["experience"]["evidence_ids"]) == {p["id"] for p in task["playtests"] if p["ok"]}
    tasks = deepcopy(run["tasks"])
    tasks[0]["playtests"].remove(second)
    status, detail = verify_agent_delivery(service.storage, deepcopy(run), tasks)
    assert status == "incomplete" and "原失败路线" in detail


def test_pause_after_the_fix_keeps_the_handoff_and_replays_once(services, monkeypatch):
    """A restart between the fix and its replay must neither lose the bound route nor play it twice."""
    import asyncio
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.team import Team

    broken = GAME.replace("++lights===2", "(lights+=2)===2")
    turns, executed = [], []

    def script(messages, tools):
        turns.append(1)
        if len(turns) == 1:
            first = reply("", call("write_file", path="src/main.js", content=broken))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        if len(turns) == 2:
            return reply("", route("desktop"))
        last = messages[-1]["content"]
        if "原路线出现状态偏差" in last and not any(n == "edit_file" for n, _ in executed):
            return reply("", call("edit_file", path="src/main.js", edits=[dict(old="(lights+=2)===2", new="++lights===2")]))
        if "当前版原失败路线已通过" in last and "mobile" not in turns:
            turns.append("mobile")
            return reply("", route("mobile"))
        return reply("已完成检查。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    project = service.storage.create_project("灯塔", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    team = Team(service)
    original = Agent._call

    async def pause_after_fix(agent, request, key):
        receipt = await original(agent, request, key)
        executed.append((request.name, key))
        if request.name == "edit_file":
            team.pause(agent.ctx.run_id)
        return receipt

    monkeypatch.setattr(Agent, "_call", pause_after_fix)

    async def execute():
        run = team.start(project["id"], "从零做一款点灯游戏。", mode="agent", creation_stage="deliver",
                         quality="high", game_wiki_enabled=False, knowledge_enabled=False,
                         max_run_tokens=100000, generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        assert run.get("pause_reason") == "user_pause", (run.get("error"), turns)
        paused = deepcopy(run["tasks"][0]["diagnostics"].get("play_repair"))
        run = team.resume(run["id"])
        await team.active[run["id"]]
        return paused, run

    paused, run = asyncio.run(execute())
    assert paused and not paused["replays"]
    task, = run["tasks"]
    repair = task["diagnostics"]["play_repair"]
    assert repair["routes"] == paused["routes"] and repair["revision"] == paused["revision"]
    replay, = repair["replays"]
    desktop = [p for p in task["playtests"] if p["device"] == "desktop"]
    assert len(desktop) == 2 and replay["status"] == "passed" and replay["evidence"] == [desktop[1]["id"]]
    assert scenario_key(desktop[0]["scenario"]) == scenario_key(desktop[1]["scenario"])
    assert run["status"] == "completed", (task.get("error"), run.get("error"))
