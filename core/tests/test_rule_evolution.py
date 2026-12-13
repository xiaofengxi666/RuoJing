import asyncio
import json
import shutil
from collections import Counter
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest

from ruojing.playtest_cli import main
from ruojing.playtest_assets import source_revision
from ruojing.quality_routes import ROUTE_FILE
from ruojing.rule_batch import BOT_FILE, PLAN_FILE
from ruojing.rule_difficulty import run_difficulty
from ruojing.rule_evolution import assess_improvement, opening_stats
from ruojing.rule_worker import load_rules
from ruojing.runtime.difficulty import check_difficulty
from ruojing.runtime.evolution_preview import _compare, _scenario, preview_evolution
from ruojing.web_rules import RULE_CONFIG, RULE_MODULE
from scripts.benchmark_rail_repair import FAULTS, rail_routes
from test_decision_probe import make_context
from test_rule_difficulty import run_difficulty_maker, wins, write_json


RAIL = Path(__file__).parent / "fixtures" / "mail_rail"
FINAL = dict(layout=["bay", "depot", "grove"], mechanic="relay")
RAIL_PROMPT = ('做一款三站收邮件的策略游戏，进化关卡，让首站选择随局势改变，保留多解，无需音频。\n'
               '玩法验收契约：{"metric":"score","relation":"greater","seed":1012}')


def configure(game, *, search=None, probe=None, **updates):
    path = game / PLAN_FILE
    plan = json.loads(path.read_text("utf8"))
    plan["difficulty"]["evolution"].update(search or {})
    plan["difficulty"].update(probe or {})
    write_json(path, difficulty=plan["difficulty"], **updates)


def test_cli_evolves_a_balanced_level_in_three_generations_then_checks_only_the_saved_winner(tmp_path, capsys):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    config = game / RULE_CONFIG
    original = config.read_bytes()
    assert main(["difficulty", "--game", str(game)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["status"] == "suggested" and report["episodes"] == 4928
    assert report == asyncio.run(run_difficulty(game))
    assert config.read_bytes() == original
    assert report["diff"] == [dict(file=RULE_CONFIG, key="level", before=json.loads(original)["level"], after=FINAL)]
    selection = report["selection"]
    assert selection["candidates"] == 11 and len(selection["eligible"]) == 2
    levels = {0: json.loads(original)["level"]}
    trials = sorted(selection["rejected"] + selection["eligible"], key=lambda row: row["id"])
    for row in trials:
        level = row["changes"]["level"]
        assert level not in levels.values() and sorted(level["layout"]) == sorted(FINAL["layout"])
        parent = levels[row["parent"]]
        moved = sum(left != right for left, right in zip(level["layout"], parent["layout"], strict=True))
        assert (moved, level["mechanic"] != parent["mechanic"]) in {(2, False), (0, True)}
        levels[row["id"]] = level
    assert Counter(row["generation"] for row in trials) == {1: 4, 2: 5, 3: 2}
    assert selection["selected"]["generation"] == 3
    for name, original_wins, new_wins, fixed, varied, flexible in (
        ("selection", [4, 17, 32], [11, 22, 32], (20, 12), 10, (11, 26)),
        ("holdout", [7, 18, 32], [14, 27, 32], (23, 14), 5, (12, 22)),
    ):
        before, after = report[name]["baseline"], report[name]["selected"]
        assert not before["issues"] and not after["issues"]
        assert wins(before) == original_wins and wins(after) == new_wins
        assert (before["strategy"]["matched"], after["strategy"]["matched"]) == fixed
        assert before["openings"]["required"] == {"north": 32, "south": 0}
        assert after["openings"]["varied"] == varied
        assert (before["openings"]["flexible"], after["openings"]["flexible"]) == flexible
    write_json(config, level=FINAL, goal=11)
    assert asyncio.run(run_difficulty(game, recheck=report))["status"] == "unexpected_edit"
    write_json(config, goal=12)
    replay = asyncio.run(run_difficulty(game, recheck=report))
    assert replay["status"] == "verified" and replay["episodes"] == 704
    traces = replay["holdout"]["traces"]
    assert "traces" not in replay["selection"] and len(traces) == 4
    assert [row["seed"] for row in traces] == [4132, 4132, 4135, 4135]
    assert [row["route"][0] for row in traces] == ["north", "south", "south", "north"]
    for best, other in (traces[:2], traces[2:]):
        assert best["route"][1:] == other["route"][1:]
        assert best["states"][0] == other["states"][0] and best["states"][1] != other["states"][1]
        assert best["outcome"] == "win" and (other["outcome"] == "lose" or best["score"] > other["score"])
    for name in ("selection", "holdout"):
        assert replay[name]["openings"] == report[name]["selected"]["openings"]


def test_every_mail_distribution_and_route_in_production_rules():
    play = load_rules((RAIL / RULE_MODULE).read_text("utf8"))
    config = json.loads((RAIL / RULE_CONFIG).read_text("utf8"))
    forecasts = {}
    for seed in range(1000, 1100):
        state = json.loads(play(seed, json.dumps(config)))
        forecasts[tuple((row["north"], row["south"]) for row in state["stops"][1:])] = seed
    assert set(forecasts) == set(product(((5, 2), (5, 4), (4, 5), (2, 5)), repeat=2))
    for level in (config["level"], FINAL):
        fixed, openings = Counter(), Counter()
        flexible = deliberate = 0
        for seed in forecasts.values():
            scores = {}
            for route in product(("north", "south"), repeat=3):
                play(seed, json.dumps({**config, "level": level}))
                for track in route:
                    state = json.loads(play(None, json.dumps(track)))
                if state["phase"] == "won":
                    scores[route] = state["score"]
            assert scores, seed
            flexible += len({route[0] for route in scores}) > 1
            best = [route for route in scores if scores[route] == max(scores.values())]
            fixed.update(best)
            openings[tuple(sorted({route[0] for route in best}))] += 1
            deliberate += all(state["stops"][0][route[0]] < 5 for route in best)
        if level == FINAL:
            assert openings == {("north",): 12, ("south",): 4}
            assert (max(fixed.values()), flexible, deliberate) == (6, 12, 4)
        else:
            assert openings == {("north",): 16}
            assert (max(fixed.values()), flexible, deliberate) == (11, 4, 0)


def test_no_reselection_when_winner_overfits_and_other_options_exist(tmp_path):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    targets = json.loads((game / PLAN_FILE).read_text("utf8"))["profiles"]
    targets["casual"][1] = 0.75
    configure(game, profiles=targets)
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "holdout_failed" and not report["diff"]
    assert len(report["selection"]["eligible"]) == 2 and report["episodes"] == 4928
    assert report["holdout"]["selected"]["issues"] == ["casual:too_easy"]
    assert (game / RULE_CONFIG).read_bytes() == (RAIL / RULE_CONFIG).read_bytes()


def test_locked_positions_are_never_moved_and_unchanged_opening_is_not_enough(tmp_path):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    configure(game, search=dict(locked=[0]))
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "no_candidate" and not report["diff"] and "holdout" not in report
    rejected = report["selection"]["rejected"]
    assert len(rejected) == 3 and all(row["changes"]["level"]["layout"][0] == "depot" for row in rejected)
    assert "opening_not_improved" in rejected[0]["issues"]
    configure(game, search=dict(locked=[0, 1, 2], mechanics=["manual"]))
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "no_candidate" and report["episodes"] == 352


def test_invalid_mechanic_is_isolated_and_a_cosmetic_switch_cannot_pass(tmp_path):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    configure(game, search=dict(locked=[0, 1, 2], mechanics=["manual", "missing", "relay"]))
    module = game / RULE_MODULE
    module.write_text(module.read_text("utf8").replace("mechanic === 'relay'", "false"), encoding="utf8")
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "no_candidate" and report["episodes"] == 705
    rejected = {row["changes"]["level"]["mechanic"]: row for row in report["selection"]["rejected"]}
    assert rejected["missing"]["issues"] == ["invalid_variant"] and "Unknown switch" in rejected["missing"]["error"]
    assert rejected["relay"]["issues"] == ["opening_not_improved", "fixed_not_reduced"]


def test_bots_cannot_use_an_unlisted_action_when_claiming_full_enumeration(tmp_path):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    bots = game / BOT_FILE
    bots.write_text(bots.read_text("utf8").replace("return random() < 0.5", "return 'skip'; return random() < 0.5"),
                    encoding="utf8")
    with pytest.raises(ValueError, match="difficulty.actions"):
        asyncio.run(run_difficulty(game))


def test_ties_and_two_optimal_paths_with_the_same_first_move_do_not_fake_different_openings():
    patterns = list(product(["left", "right"], repeat=2))
    scores = {"fixed:0": [3, 9, 1, None], "fixed:1": [3, 9, 0, None],
              "fixed:2": [3, 7, 2, None], "fixed:3": [3, None, None, None]}
    stats = opening_stats(scores, patterns, 4294967295)
    assert stats["required"] == {"left": 1, "right": 1} and stats["varied"] == 1
    assert stats["tied"] == 1 and stats["flexible"] == 3
    assert stats["examples"]["right"] == dict(seed=1, route=("right", "left"), score=2)


def test_more_variety_cannot_be_bought_by_removing_solutions_or_reducing_skilled_wins():
    before = dict(openings=dict(varied=0, flexible=11), strategy=dict(matched=20), profiles={"skilled": {"win": 32}})
    after = dict(openings=dict(varied=3, flexible=10), strategy=dict(matched=12), profiles={"skilled": {"win": 31}}, issues=[])
    assess_improvement(before, after, 32)
    assert after["issues"] == ["opening_not_improved", "fewer_winning_openings", "skilled_regression"]


@pytest.mark.parametrize(("updates", "problem"), [
    (dict(parameters=dict(goal=[11])), "parameters"), (dict(probe=dict(period=2)), "max_steps"),
    (dict(probe=dict(actions=[])), "actions"), (dict(seeds=38), "8192"),
    (dict(search=dict(width=11)), "32"), (dict(search=dict(locked=[3])), "locked"),
    (dict(search=dict(locked=[1, 1])), "重复"), (dict(search=dict(mechanics=["relay"])), "原版机制"),
    (dict(search=dict(key="missing")), "缺少关卡"), (dict(search=dict(key="goal")), "Level"),
    (dict(search=dict(browser=dict(start="#start", controls={"north": "#north", "east": "#east"}))), "controls"),
    (dict(search=dict(browser=dict(start="#go", controls={"north": "#go", "south": "#south"}))), "不能重复"),
    (dict(search=dict(browser=dict(start="button", controls={"north": "#north", "south": "#south"}))), "start"),
    (dict(probe=dict(score_key=None)), "win_text"),
])
def test_invalid_or_oversized_generation_is_rejected_before_simulation(tmp_path, monkeypatch, updates, problem):
    game = shutil.copytree(RAIL, tmp_path / "rail")
    configure(game, **updates)
    monkeypatch.setattr("ruojing.rule_difficulty.run_rule_worker", lambda *args, **kwargs: pytest.fail("unexpected worker"))
    with pytest.raises(ValueError, match=problem):
        asyncio.run(run_difficulty(game))


def preview_case():
    browser = dict(start="#start", device="desktop", controls={"north": "#north", "south": "#south"},
                   win_text="送达 {score} 袋")
    trace = dict(seed=123, route=["north"], states=["initial", "ending"], outcome="win", score=13)
    return browser, trace


@pytest.mark.parametrize(("reason", "used", "seconds"), [
    ("page_budget", 3, 300), ("time_budget", 0, 119), ("missing_contrast", 0, 300),
    ("stale", 2, 120), ("timeout", 0, 300), ("wrong_revision", 0, 300), ("missing_preview", 0, 300),
])
def test_browser_contrasts_stop_without_claiming_success(services, monkeypatch, reason, used, seconds):
    ctx = make_context(services(None))
    ctx.state["used_playtest_pages"] = used
    store = ctx.services.storage
    browser, trace = preview_case()
    report = dict(game_revision=store.game_revision(ctx.project_id), evolution=dict(browser=browser),
                  holdout=dict(traces=[trace] * (3 if reason == "missing_contrast" else 4)))
    agent = SimpleNamespace(ctx=ctx, execution={}, max_task_seconds=seconds, _elapsed=lambda: 0,
                            _has_steering=lambda **kwargs: False)
    calls = []

    async def interrupt(maker, revision, scenario):
        calls.append(scenario.seed)
        if reason == "stale":
            store.write_game_file(ctx.project_id, RULE_CONFIG, '{"changed":true}')
        if reason == "timeout":
            raise TimeoutError
        if reason == "wrong_revision":
            return dict(revision="old")

    monkeypatch.setattr("ruojing.runtime.evolution_preview._play", interrupt)
    result = asyncio.run(preview_evolution(agent, report))
    if reason == "stale":
        assert result["status"] == "stale" and not result["pages"]
    else:
        assert result["status"] == "unverified" and result["reason"] == reason
    assert calls == ([] if reason in {"page_budget", "time_budget", "missing_contrast"} else [123])


def test_contrast_checks_every_input_and_frame_and_rejects_a_preprinted_score():
    import hashlib

    browser, trace = preview_case()
    scenario = _scenario(browser, trace, 0)
    assert [step.action for step in scenario.steps] == ["click", "click"]
    states = [{"turn": 0}, {"turn": 1, "score": 13}]
    trace["states"] = [hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest() for state in states]
    page = dict(id="preview", ok=True, evidence_scope="choice_preview", scenario=scenario.model_dump(),
                input_actions=["click", "click"], screenshots=[dict(step_index=index) for index in range(2)],
                steps=[dict(observation=dict(state=state, text="送达 13 袋" if index else "出发"))
                       for index, state in enumerate(states)])
    assert _compare(page, scenario, trace, browser)["status"] == "verified"
    for fault in (dict(input_actions=["click"]), dict(blocked_inputs=[1]), dict(screenshots=[dict(step_index=1)]),
                  dict(blocked_requests=["blocked"]), dict(evidence_scope=None), dict(ok=False)):
        assert _compare({**page, **fault}, scenario, trace, browser)["status"] == "unverified"
    page["steps"][0]["observation"]["text"] = "送达 13 袋"
    assert _compare(page, scenario, trace, browser)["reason"] == "win_text"
    page["steps"][0]["observation"]["state"] = {"turn": False}
    assert _compare(page, scenario, trace, browser) == dict(status="mismatch", reason="state", step=0)


def browser_repair_case(services, monkeypatch):
    ctx = make_context(services(None))
    ctx.state["game_production"].update(difficulty_probe=True, decision_recheck=True)
    store = ctx.services.storage
    game = store.game_dir(ctx.project_id)
    shutil.copytree(RAIL, game, dirs_exist_ok=True)
    browser, trace = preview_case()
    traces = [dict(trace, seed=123 + index // 2, route=[move])
              for index, move in enumerate(("north", "south", "south", "north"))]
    trial = dict(status="suggested", game_revision="original", step=1, evolution=dict(browser=browser))
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=3), max_steps=5, max_task_seconds=300,
                            result=SimpleNamespace(diagnostics=dict(difficulty=trial)), _history=[], _checkpoint=lambda: None,
                            _call_scope=lambda: ["read_file", "edit_file", "play_game"], _elapsed=lambda: 0,
                            _has_steering=lambda **kwargs: False, _release_web_wrap_up=lambda: None)
    calls = []

    async def simulate(path, *, recheck):
        assert recheck is trial and not calls
        return dict(status="verified", revision=source_revision(path), evolution=dict(browser=browser),
                    holdout=dict(traces=traces))

    async def play(maker, revision, scenario):
        calls.append((revision, scenario.name))
        ctx.state["used_playtest_pages"] = len(calls)
        return dict(id=str(len(calls)), revision=revision)

    def compare(page, scenario, expected, controls):
        assert scenario == _scenario(browser, expected, traces.index(expected))
        if len(calls) == 2:
            return dict(status="mismatch", reason="state", step=1)
        return dict(status="verified")

    monkeypatch.setattr("ruojing.runtime.difficulty.run_difficulty", simulate)
    monkeypatch.setattr("ruojing.runtime.evolution_preview._play", play)
    monkeypatch.setattr("ruojing.runtime.evolution_preview._compare", compare)
    return agent, game, trial, calls


@pytest.mark.parametrize("condition", ["read", "missing", "old", "delivery", "verify", "budget", "disabled"])
def test_project_inventory_then_config_read_gets_only_one_extra_decision(services, monkeypatch, condition):
    agent, game, trial, calls = browser_repair_case(services, monkeypatch)
    ctx = agent.ctx
    store = ctx.services.storage
    trial["game_revision"] = store.game_revision(ctx.project_id)
    agent.execution["step"] = 2
    assert asyncio.run(check_difficulty(agent))
    agent.execution["step"] = 3
    if condition != "missing":
        key = store.game_file_key(ctx.project_id, RULE_CONFIG)
        digest = store.game_file_digest(ctx.project_id, RULE_CONFIG)[0]
        ctx.state["file_revisions"] = {key: "other" if condition == "old" else digest}
    if condition == "delivery":
        agent.execution["route_delivery_requested"] = True
    elif condition == "verify":
        ctx.budget_phase = "verify"
    elif condition == "budget":
        agent.max_task_seconds = 89
    elif condition == "disabled":
        trial["evolution"].pop("browser")
    assert asyncio.run(check_difficulty(agent)) is (condition == "read")
    assert len(agent._history) == int(condition == "read")
    agent.execution["step"] = 4
    assert not asyncio.run(check_difficulty(agent)) and not calls


@pytest.mark.parametrize("reason", ["page_budget", "time_budget", "step_budget", "controller_unavailable"])
def test_repair_requires_room_for_all_routes_and_a_controller(services, monkeypatch, reason):
    agent, game, trial, calls = browser_repair_case(services, monkeypatch)
    if reason == "page_budget":
        monkeypatch.setattr("ruojing.runtime.evolution_preview.used_playtest_pages", lambda state: 1 + len(calls))
    elif reason == "time_budget":
        agent._elapsed = lambda: 181 if len(calls) >= 2 else 0
    elif reason == "step_budget":
        agent.max_steps = 4
    else:
        (game / "src/main.js").unlink()
    assert not asyncio.run(check_difficulty(agent))
    assert trial["status"] == "browser_mismatch" and len(calls) == 2
    assert trial["browser_repair"] == dict(status="skipped", reason=reason)
    assert "只改 src/main.js" not in agent._history[-1]["content"]


@pytest.mark.parametrize("changed", [RULE_CONFIG, RULE_MODULE, BOT_FILE, PLAN_FILE, ROUTE_FILE, "index.html"])
def test_browser_repair_rejects_changes_outside_the_controller(services, monkeypatch, changed):
    agent, game, trial, calls = browser_repair_case(services, monkeypatch)
    assert asyncio.run(check_difficulty(agent))
    agent.execution["step"] += 1
    (game / "src/main.js").write_text("render()", encoding="utf8")
    (game / changed).write_text("{}", encoding="utf8")
    assert not asyncio.run(check_difficulty(agent))
    assert trial["status"] == "stale" and trial["browser_repair"]["status"] == "unexpected_edit"
    assert not asyncio.run(check_difficulty(agent)) and len(calls) == 2


@pytest.mark.parametrize("outcome", ["verified", "mismatch", "regression", "stale", "time_budget", "expired"])
def test_browser_repair_retries_failed_route_first_and_never_reopens(services, monkeypatch, outcome):
    agent, game, trial, calls = browser_repair_case(services, monkeypatch)
    assert asyncio.run(check_difficulty(agent))
    before = trial["browser"]
    assert before["status"] == "mismatch" and len(calls) == 2
    agent.execution["step"] += 1
    assert asyncio.run(check_difficulty(agent))
    agent.execution["step"] += 1
    if outcome == "expired":
        assert not asyncio.run(check_difficulty(agent))
        assert trial["browser_repair"]["status"] == "not_applied"
    if outcome == "stale":
        agent.execution["steering_seen"] = 1
    if outcome == "time_budget":
        agent.max_task_seconds = 119
    if outcome in {"mismatch", "regression"}:
        def mismatch(page, scenario, trace, browser):
            if outcome == "regression" and len(calls) == 3:
                return dict(status="verified")
            return dict(status="mismatch", reason="win_text", step=1)

        monkeypatch.setattr("ruojing.runtime.evolution_preview._compare", mismatch)
    (game / "src/main.js").write_text("render()", encoding="utf8")
    assert not asyncio.run(check_difficulty(agent))
    if outcome in {"stale", "expired"}:
        assert trial["status"] == "stale" and len(calls) == 2
    elif outcome == "time_budget":
        assert trial["status"] == "browser_unverified" and trial["browser"]["reason"] == outcome and len(calls) == 2
    else:
        assert trial["browser_repair"]["before"] == before
        assert calls[2][1] == calls[1][1] and calls[2][0] != calls[1][0]
        if outcome == "verified":
            assert trial["status"] == "verified" and len(calls) == 6
            assert {name for revision, name in calls[2:]} == {"level-123-0", "level-123-1", "level-124-2", "level-124-3"}
        else:
            assert trial["status"] == "browser_mismatch" and len(calls) == (4 if outcome == "regression" else 3)
    status, count = trial["status"], len(calls)
    assert not asyncio.run(check_difficulty(agent)) and trial["status"] == status and len(calls) == count
    (game / "src/main.js").write_text("render(1)", encoding="utf8")
    assert not asyncio.run(check_difficulty(agent)) and trial["status"] == "stale" and len(calls) == count


def test_native_maker_saves_one_level_and_replays_both_devices(services):
    trial = run_difficulty_maker(services, RAIL, rail_routes(), "晚霞邮车", RAIL_PROMPT)
    assert trial["diff"][0]["after"] == FINAL
    assert trial["episodes"] + trial["recheck"]["episodes"] == 5632
    preview = trial["browser"]
    assert preview["status"] == "verified" and preview["device"] == "mobile"
    assert [row["seed"] for row in preview["pages"]] == [4132, 4132, 4135, 4135]
    assert len({row["evidence_id"] for row in preview["pages"]}) == 4
    assert [row["score"] for row in preview["pages"]] == [14, 13, 13, 12]


@pytest.mark.parametrize("apply_repair", [False, True], ids=["decline", "repair"])
@pytest.mark.parametrize(("original", "broken", "reason", "step"), FAULTS)
def test_runtime_detects_a_browser_only_fault_even_when_all_author_routes_pass(
        services, tmp_path, original, broken, reason, step, apply_repair):
    game = shutil.copytree(RAIL, tmp_path / "faulty")
    main_js = game / "src/main.js"
    source = main_js.read_text("utf8")
    assert source.count(original) == 1
    main_js.write_text(source.replace(original, broken), encoding="utf8")
    trial = run_difficulty_maker(services, game, rail_routes(), "复验对照", RAIL_PROMPT,
                                 expected_status="verified" if apply_repair else "browser_mismatch",
                                 repair=(broken, original) if apply_repair else None)
    assert trial["recheck"]["status"] == "verified"
    assert trial["episodes"] + trial["recheck"]["episodes"] == 5632
    repair = trial["browser_repair"]
    assert repair["status"] == ("verified" if apply_repair else "not_applied")
    preview = repair["before"] if apply_repair else trial["browser"]
    assert (preview["status"], preview["reason"], preview["step"]) == ("mismatch", reason, step)
    page, = preview["pages"]
    assert page["evidence_id"] and page["seed"] == 4132 and page["route"] == ["north", "north", "south"]
    if apply_repair:
        fresh = trial["browser"]["pages"]
        assert len(fresh) == 4 and all(row["status"] == "verified" for row in fresh)
        assert len({row["evidence_id"] for row in [page, *fresh]}) == 5
        assert [(row["seed"], row["route"], row["score"]) for row in fresh] == [
            (trace["seed"], trace["route"], trace["score"]) for trace in trial["recheck"]["holdout"]["traces"]]
