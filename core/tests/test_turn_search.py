"""Check independent enumeration, conservative design feedback, and browser evidence binding."""
import asyncio
import json
from collections import Counter
from dataclasses import replace
from itertools import product

import pytest

from ruojing.acceptance import contract_hash
from ruojing.runtime import paired_play, requirement_rules, turn_comparison, turn_play, turn_search
from ruojing.runtime.turn_model import Rules
from ruojing.tools.playtest import autonomous_captures
from test_paired_play import maker
from test_turn_requirements import COMBO, DEADLINE, DEVICES, GATE, MINE, ROUND_GAME, VERDICT, routes


def freeze(goal):
    state = dict(prompt=goal, acceptance=dict(scope="game", goal=goal),
                 game_production={}, remix_route=dict(kind="original"))
    requirement_rules.freeze(state)
    return json.loads(json.dumps(state))


def brute_force(model):
    # Enumerate full action strings without Rules.advance, trace or state merging.
    values = {}
    for path in product(("core", "charge" if model.cost else "skip"), repeat=model.rounds):
        power, score = model.initial, 0
        for turn, move in enumerate(path):
            if move == "core":
                if power < model.cost:
                    break
                power -= model.cost
                score += model.rewards[turn] if model.rewards else 1
            elif move == "charge":
                if power == model.capacity and not model.full_turn:
                    break
                power = min(model.capacity, power + model.refill)
        else:
            values[path] = score
    return values


@pytest.mark.parametrize("rounds", range(2, 9))
def test_search_matches_all_legal_sequences_and_retains_counts(rounds):
    models = [Rules("verdict", rounds - 1, rounds=rounds)]
    for start, cost, refill, full in product(range(4), (1, 2), (1, 2), (False, True)):
        model = Rules("verdict", 2, rounds=rounds, initial=start, capacity=3, cost=cost, refill=refill, full_turn=full)
        models.extend([model, replace(model, finish="total", rewards=(2, 5, 1, 4, 3, 4, 7, 6)[:rounds])])
    for model in models:
        values = brute_force(model)
        study = turn_search.search(model)
        scores = Counter(values.values())
        best = max(scores)
        assert study["best"] == values[tuple(study["path"])] == best
        assert study["optimal_paths"] == scores[best]
        assert study["paths"] == len(values)
        assert study["distribution"] == [[k, scores[k]] for k in sorted(scores)]
        assert study["openings"].keys() == {p[0] for p in values}
        for move, entry in study["openings"].items():
            sub = Counter(v for path, v in values.items() if path[0] == move)
            assert entry["value"] == values[tuple(entry["path"])] == max(sub)
            assert entry["path"][0] == move and entry["count"] == sub[max(sub)]
        if model.finish == "verdict":
            wins = sum(v >= model.target for v in values.values())
            assert study["winning_paths"] == wins
            assert study["margin"] == best - model.target
            assert (study["status"] == "solved") == bool(wins)
        else:
            assert "winning_paths" not in study


def test_different_first_move_improves_on_alternation():
    model = Rules("total", 0, rounds=4, initial=1, capacity=2, cost=1, refill=1,
                  rewards=(2, 5, 1, 4), full_turn=True)
    study = turn_search.analysis(model)
    send, charge = "core", "charge"
    assert study["paths"] == 10 and study["states"] == 21
    assert study["distribution"] == [[0, 1], [1, 1], [2, 1], [3, 1], [4, 1], [5, 2], [6, 2], [9, 1]]
    assert study["path"] == [charge, send, charge, send] and study["best"] == 9
    assert study["openings"][send] == dict(value=6, count=1, path=[send, charge, charge, send])
    assert study["opening_gap"] == 3 and study["optimal_paths"] == 1
    assert "repeat_best" not in study
    paths = dict(main=study["path"], alternative=[send, charge] * 2)
    assert turn_search.comparison(model, paths, study) == ("opening", (send, charge, charge, send))
    paths.update(opening=study["openings"][send]["path"])
    assert turn_search.comparison(model, paths, study) is None
    assert turn_search.comparison(model, {str(i): [] for i in range(5)}, study) is None


def test_shortest_gate_time_matches_independent_energy_accounting():
    # Spending first always leaves at least as much room for the next refill.
    # No optimal solution needs to rest after the last key.
    for capacity in range(1, 5):
        for start, cost, refill, keys in product(range(capacity + 1), range(1, capacity + 1),
                                                  range(1, capacity + 1), range(1, 7)):
            power, rests = start, 0
            for _ in range(keys):
                while power < cost:
                    power = min(capacity, power + refill)
                    rests += 1
                power -= cost
            model = Rules("gate", keys, initial=start, capacity=capacity, cost=cost, refill=refill, delay=2)
            needed = keys + rests + 2 + 1
            result = turn_search.search(model, step_limit=needed)
            assert result["status"] == "solved" and result["margin"] == 0
            assert len(result["path"]) == result["best"] == needed
            assert result["path"].count("charge") == rests and result["path"][-3:] == ["wait", "wait", "enter"]
            assert turn_search.search(model, step_limit=needed - 1)["status"] == "unreachable"


def test_single_action_versus_tie_and_forced_action():
    model = Rules("verdict", 3, rounds=4)
    result = turn_search.analysis(model)
    assert result["repeat_unique"] and result["repeat_best"] == ["core"]
    assert result["winning_paths"] == 5 and result["paths"] == 16 and result["margin"] == 1
    assert result["sensitivity"] == [
        dict(field="target", before=3, after=2, best=4, wins=11, paths=16),
        dict(field="target", before=3, after=4, best=4, wins=1, paths=16),
        dict(field="rounds", before=4, after=5, best=5, wins=16, paths=32)]
    # A zero-value move can tie even when merging the two final states.
    tied = turn_search.search(Rules("total", 0, rounds=2, rewards=(1, 0)))
    assert not tied["repeat_unique"] and tied["optimal_paths"] == 2
    forced = turn_search.search(Rules("total", 0, cost=3, capacity=3, refill=1, rounds=2, rewards=(1, 2)))
    assert forced["paths"] == 1 and "repeat_best" not in forced and "opening_gap" not in forced
    assert "repeat_best" not in turn_search.search(replace(model, target=5))


def test_sensitivity_compares_one_resource_change_at_a_time_and_preserves_user_goal():
    model = Rules("verdict", 2, rounds=4, capacity=3, initial=1, cost=2, refill=1)
    changes = turn_search.analysis(model)["sensitivity"]
    assert {"cost", "initial", "refill"} <= {row["field"] for row in changes}
    for row in changes:
        other = replace(model, **{row["field"]: row["after"]})
        values = brute_force(other)
        assert row["before"] == getattr(model, row["field"])
        assert row["best"] == max(values.values()) and row["paths"] == len(values)
        assert row["wins"] == sum(v >= other.target for v in values.values())
    run = freeze(DEADLINE)
    hint = requirement_rules.design_brief(run)
    assert "重复同一操作可独占最高分" in hint and "11 种获胜" in hint
    assert "不能代表真人胜率" in hint and "保持原要求" in hint
    assert run["acceptance"]["goal"] == DEADLINE
    assert requirement_rules.active(run)["model"]["target"] == 3


@pytest.mark.parametrize("limit,status", [(4, "unreachable"), (5, "solved"), (6, "solved")])
def test_counted_steps_include_wait_and_final_entry_without_synthesizing_a_walk(limit, status):
    goal = GATE + f"每次操作算一步，限{limit}步通关。"
    state = freeze(goal)
    assert requirement_rules.active(state) is None
    study = state["game_production"]["turn_search"]
    assert study["best"] == 5 and study["status"] == status and study["margin"] == limit - 5
    assert study["path"] == ["core", "core", "wait", "wait", "enter"]
    assert ("无法通关" in requirement_rules.design_brief(state)) == (limit < 5)
    assert state["prompt"] == goal


@pytest.mark.parametrize("goal,ceiling", [(VERDICT.replace("满三分", "满四分"), 3),
                                         (DEADLINE.replace("满三分", "满五分"), 4)])
def test_impossible_target_preserves_original_without_creating_a_false_pass(goal, ceiling):
    state = freeze(goal)
    assert not requirement_rules.active(state)
    result = state["game_production"]["turn_search"]
    assert result["status"] == "unreachable" and result["reason"] == "score_limit"
    assert result["best"] == ceiling and result["winning_paths"] == 0
    assert "勿自行降低目标" in requirement_rules.design_brief(state)
    assert state["acceptance"]["goal"] == state["prompt"] == goal


@pytest.mark.parametrize("goal", [GATE + "限4步通关。", GATE + "每次操作算一步。", GATE + "每次操作算一步，限四步通关。随机掉落。",
                                  "例如，" + DEADLINE, "只写简介“" + DEADLINE + "”", "项目说明\n项目背景：" + DEADLINE,
                                  DEADLINE.replace("否则失败", ""), MINE + "休息可能无效。"])
def test_no_diagnosis_from_ambiguous_or_incomplete_conditions(goal):
    state = freeze(goal)
    assert "turn_search" not in state["game_production"]
    assert not requirement_rules.design_brief(state)


def test_a_limited_search_never_claims_impossibility():
    model = Rules(**requirement_rules.compile_rules(COMBO)["model"])
    for limit in (dict(depth_limit=3), dict(state_limit=3)):
        result = turn_search.search(model, **limit)
        assert result["status"] == "limited" and "best" not in result
        assert "尚未确定" in turn_search.brief(result)
        assert turn_search.comparison(model, {}, result) is None
    assert turn_search.search(model)["best"] == 7
    stuck = Rules("target", 2, capacity=1, cost=1, refill=0)
    assert turn_search.search(stuck)["reason"] == "no_finish"


def test_no_losing_path_is_design_feedback_only_and_full_resource_choice_matters():
    goal = VERDICT.replace("满三分", "满二分")
    state = freeze(goal)
    study = state["game_production"]["turn_search"]
    assert study["winning_paths"] == study["paths"] == 8
    assert study["status"] == "solved" and study["excludes_full_charge"]
    brief = requirement_rules.design_brief(state)
    assert "所有路线都能获胜" in brief and "资源已满" in brief
    assert not requirement_rules.active(state)
    explicit = freeze(goal.replace("休息占用一回合", "休息即使已满也消耗这一回合"))
    study = explicit["game_production"]["turn_search"]
    assert study["winning_paths"] < study["paths"] and "excludes_full_charge" not in study
    assert "所有路线都能获胜" not in requirement_rules.design_brief(explicit)
    assert "loss" in requirement_rules.active(explicit)["paths"]


@pytest.mark.parametrize("change", ["tamper", "contract", "invalid", "partial", "remix"])
def test_search_advice_is_bound_to_original_contract(change):
    state = freeze(DEADLINE)
    assert requirement_rules.design_brief(state)
    if change == "tamper":
        state["game_production"]["turn_search"]["best"] = 42
    elif change == "invalid":
        state["game_production"]["turn_search"] = ["wrong"]
    elif change == "contract":
        state["acceptance"]["goal"] = VERDICT
    else:
        state["game_production"] = {}
        if change == "remix":
            state["remix_route"]["kind"] = "remix"
        else:
            state["prompt"] += "这段被截断了。"
        requirement_rules.freeze(state)
        assert not state["game_production"]
    assert not requirement_rules.design_brief(state)

def evidence(route, *, contract="goal"):
    scenario = autonomous_captures(route).model_dump()
    steps, checks, state = [], [], {}
    for i, action in enumerate(scenario["steps"]):
        exp = action["expect"]
        state[exp["path"]] = exp["value"]
        checks.append(dict(**exp, passed=True, step=i, actual=exp["value"]))
        steps.append(dict(index=i, action=action, observation=dict(state=state.copy())))
    mobile = route.device == "mobile"
    return dict(id=route.name, ok=True, evaluated=True, revision="v1", run_id="run", contract_hash=contract,
                scenario=scenario, device=route.device, checks=checks, steps=steps, screenshots=["frame"],
                input_actions=[s.action for s in route.steps if s.action in {"key", "touch"}],
                capture_environment=dict(width=390 if mobile else 1440, height=844 if mobile else 900,
                                         device_scale_factor=1, seed=route.seed, touch_emulation_enabled=mobile))


def measured(plans, reports):
    return turn_comparison.measure(plans, reports, revision="v1", contract="goal", run_id="run")


@pytest.mark.parametrize("change", ["missing", "version", "contract", "run", "blocked", "seed", "viewport", "mode",
                                    "input", "seed_pair", "action", "scenario", "missing_score", "shared", "check",
                                    "false", "restart", "partial", "screenshot"])
def test_compare_only_complete_equivalent_evidence(change):
    spec, main, _ = routes(DEADLINE)
    plans = {"main": main, **turn_play.probe_groups(spec, DEVICES)}
    reports = [evidence(route) for group in plans.values() for route in group]
    actual = measured(plans, reports)
    assert actual["status"] == "observed" and actual["scores"] == dict(main=3, loss=2, optimum=4)
    assert "模拟触控" in turn_comparison.message(actual)
    r = reports[0]
    env = r["capture_environment"]
    if change == "missing":
        reports.pop()
    elif change == "version":
        r["revision"] = "v2"
    elif change == "contract":
        r["contract_hash"] = "another"
    elif change == "run":
        r["run_id"] = "other"
    elif change == "blocked":
        r["blocked_inputs"] = [2]
    elif change == "seed":
        env["seed"] = 87
    elif change == "viewport":
        env["width"] = 1000
    elif change == "mode":
        env["touch_emulation_enabled"] = True
    elif change == "input":
        r["input_actions"].pop()
    elif change == "seed_pair":
        plans["main"][0] = main[0].model_copy(update=dict(seed=88))
        reports[0] = evidence(main[0])
    elif change == "action":
        r["steps"][0]["action"] = {}
    elif change == "scenario":
        r["scenario"]["steps"][2]["key"] = "KeyX"
    elif change == "missing_score":
        del r["steps"][-3]["observation"]["state"]["score"]
    elif change == "shared":
        r["id"] = reports[1]["id"]
    elif change == "check":
        r["checks"][2]["actual"] = True
    elif change == "false":
        r["ok"] = False
    elif change == "restart":
        r["steps"][-1]["observation"]["state"]["score"] = 4
    elif change == "partial":
        r["steps"].pop()
    elif change == "screenshot":
        r["screenshots"].clear()
    incomplete = measured(plans, reports)
    assert incomplete["status"] == "unverified" and "scores" not in incomplete
    assert not turn_comparison.message(incomplete)


@pytest.mark.parametrize("guard", ["one_page", "time", "sufficient", "already_played", "no_scope"])
def test_scheduling_preserves_the_main_recheck_and_reserves_both_strategy_pages(maker, monkeypatch, guard):
    state = maker.ctx.state
    state.update(prompt=DEADLINE, remix_route=dict(kind="original"), file_changes=[dict(path="src/main.js")])
    state["acceptance"].update(goal=DEADLINE, scope="game")
    requirement_rules.freeze(state)
    spec, main, probes = routes(DEADLINE)
    previous = [*main, *probes[:2]]
    if guard == "already_played":
        previous.append(probes[2])
    reports = [evidence(route, contract=contract_hash(state["acceptance"])) for route in previous]
    state["playtests"] = {r["id"]: r for r in reports}
    state["used_playtest_pages"] = 9 if guard in {"one_page", "already_played"} else 8
    if guard == "time":
        maker.max_task_seconds = 11 + paired_play._route_seconds(probes[2], 1) + 1
    if guard == "no_scope":
        maker._call_scope = lambda: {"read_file", "engine_validate", "engine_run"}
    called = []

    async def smoke(*args):
        return True

    async def dispatch(agent, revision, tool, args):
        called.append(args["device"])

    monkeypatch.setattr(paired_play, "_complete", lambda *_: True)
    monkeypatch.setattr(paired_play, "verified_attempts", lambda *args: ([], reports, []))
    monkeypatch.setattr(paired_play, "_input", lambda *_: ROUND_GAME.encode())
    monkeypatch.setattr(paired_play, "smoke", smoke)
    monkeypatch.setattr(paired_play, "_call", dispatch)
    assert not asyncio.run(paired_play.assist(maker))
    assert called == {"sufficient": ["desktop"], "already_played": ["mobile"]}.get(guard, [])
    if guard in {"one_page", "time"}:
        item, = maker.result.diagnostics["paired_play"]
        assert item["status"] == "budget" and item["reserved"] == 3 and item["page_cost"] == 1
        assert item["route"] == "搜索最高收益路线-desktop"
    assert maker.result.diagnostics.get("turn_search", {}).get("status") != "observed"
