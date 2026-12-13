import asyncio
import json
import shutil
from collections import Counter
from itertools import product
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.playtest_cli import main
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.quality_routes import ROUTE_FILE
from ruojing.rule_batch import BOT_FILE, PLAN_FILE
from ruojing.rule_difficulty import PLAYERS, run_difficulty
from ruojing.rule_worker import load_rules
from ruojing.runtime.difficulty import check_difficulty
from ruojing.runtime.team import Team
from ruojing.web_rules import RULE_CONFIG, RULE_MODULE
from test_decision_probe import make_context


TIDES = Path(__file__).parent / "fixtures" / "tide_balance"


def write_json(path, **changes):
    current = json.loads(path.read_text("utf8"))
    path.write_text(json.dumps({**current, **changes}), encoding="utf8")


def wins(case):
    return [case["profiles"][name]["win"] for name in PLAYERS]


def test_cli_selects_one_change_then_replays_both_samples_only_on_the_saved_version(tmp_path, capsys):
    game = shutil.copytree(TIDES, tmp_path / "game")
    config = game / RULE_CONFIG
    original = config.read_bytes()
    assert main(["difficulty", "--game", str(game)]) == 0
    report = json.loads(capsys.readouterr().out)
    assert config.read_bytes() == original
    assert main(["batch", "--game", str(game)]) == 0
    assert wins(json.loads(capsys.readouterr().out)["baseline"]) == wins(report["selection"]["baseline"])
    assert report["status"] == "suggested" and report["episodes"] == 6160
    assert report["diff"] == [dict(file=RULE_CONFIG, key="west", before=7, after=2)]
    assert "no_winning_route" in report["selection"]["rejected"][0]["issues"]
    for cohort, before, after in (("selection", [60, 69, 80], [31, 58, 80]), ("holdout", [65, 66, 80], [45, 59, 80])):
        baseline, proposed = report[cohort]["baseline"], report[cohort]["selected"]
        assert wins(baseline) == before and wins(proposed) == after
        assert "novice:too_easy" in baseline["issues"]
        assert baseline["strategy"]["actions"] == ["east"] * 3 and baseline["strategy"]["matched"] == 80
        assert proposed["strategy"]["winnable"] == 80 and proposed["strategy"]["status"] == "not_found"
        assert not proposed["issues"]
    assert asyncio.run(run_difficulty(game, recheck=report))["status"] == "unexpected_edit"
    write_json(config, west=2)
    confirmation = asyncio.run(run_difficulty(game, recheck=report))
    assert confirmation["status"] == "verified" and confirmation["episodes"] == 1760
    assert confirmation["revision"] != report["revision"]
    report["holdout"]["selected"]["result_sha256"] = "different"
    assert asyncio.run(run_difficulty(game, recheck=report))["status"] == "not_reproduced"
    for name in (BOT_FILE, PLAN_FILE, RULE_MODULE, "src/main.js"):
        path = game / name
        saved = path.read_bytes()
        path.write_bytes(saved + b"\n")
        refused = asyncio.run(run_difficulty(game, recheck=report))
        assert refused["status"] == "unexpected_edit" and refused["episodes"] == 0
        path.write_bytes(saved)
    write_json(config, lives=4)
    assert asyncio.run(run_difficulty(game, recheck=report))["status"] == "unexpected_edit"


def test_all_48_storm_layouts_stay_solvable_and_favor_different_openings():
    play = load_rules((TIDES / RULE_MODULE).read_text("utf8"))
    config = json.loads((TIDES / RULE_CONFIG).read_text("utf8"))
    layouts = {}
    for seed in range(10000, 11024):
        state = json.loads(play(seed, json.dumps(config)))
        layouts[tuple(pair[0] for pair in state["waves"])] = seed
    assert set(layouts) == set(product((1, 3), (1, 2, 4, 5), (1, 2, 3, 5, 6, 7)))
    for west in (7, 2):
        best_routes, best_openings = Counter(), Counter()
        multiple = 0
        for seed in layouts.values():
            scores = {}
            for route in product(("east", "west"), repeat=3):
                play(seed, json.dumps({**config, "west": west}))
                for move in route:
                    state = json.loads(play(None, json.dumps(move)))
                if state["phase"] == "won":
                    scores[route] = state["score"]
            assert scores, seed
            multiple += len(scores) > 1
            best = [route for route, score in scores.items() if score == max(scores.values())]
            best_routes.update(best)
            best_openings[tuple(sorted({route[0] for route in best}))] += 1
        if west == 7:
            assert best_routes[("east",) * 3] == 48
        else:
            assert multiple == 44 and max(best_routes.values()) == 11
            assert best_openings == {("east",): 21, ("west",): 21, ("east", "west"): 6}


def test_mixed_tides_reject_overfit_without_retrying_or_writing(tmp_path):
    game = shutil.copytree(TIDES, tmp_path / "game")
    write_json(game / RULE_CONFIG, storm=False)
    write_json(game / PLAN_FILE, seed=5000)
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "holdout_failed" and report["diff"] == []
    assert not report["selection"]["selected"]["issues"]
    assert wins(report["selection"]["selected"]) == [42, 57, 80]
    assert report["holdout"]["selected"]["issues"] == ["novice:too_easy"]
    assert wins(report["holdout"]["selected"]) == [53, 58, 80]
    assert report["episodes"] == 6160 and json.loads((game / RULE_CONFIG).read_text("utf8"))["west"] == 7


def test_a_dominant_route_alone_triggers_review_but_no_winning_route_blocks_a_candidate(tmp_path):
    game = shutil.copytree(TIDES, tmp_path / "game")
    write_json(game / PLAN_FILE, profiles={name: [0, 1] for name in PLAYERS}, parameters={"west": [1, 2]})
    report = asyncio.run(run_difficulty(game))
    assert report["selection"]["baseline"]["issues"] == ["strategy:dominant"]
    rejected, = report["selection"]["rejected"]
    assert rejected["changes"] == {"west": 1} and rejected["issues"] == ["no_winning_route"]
    assert report["status"] == "suggested" and report["diff"][0]["after"] == 2


def test_equal_win_rates_do_not_mean_equal_outcomes_on_each_seed(tmp_path):
    game = shutil.copytree(TIDES, tmp_path / "game")
    (game / RULE_MODULE).write_text('''
export function createState(seed) { return {demand: seed % 4} }
export function step(state, choice) {
  const best = state.demand % 2 ? 'east' : 'west'
  return {score: choice === best ? 2 : 1, won: choice !== 'pass'}
}
''', encoding="utf8")
    (game / BOT_FILE).write_text('''({
  chooseAction(state, profile) {
    if (profile === 'novice' && state.demand > 0 || profile === 'casual' && state.demand > 1) return 'pass'
    return state.demand % 2 ? 'east' : 'west'
  },
  outcome(state) { return state.won === undefined ? null : state.won ? 'win' : 'lose' }
})''', encoding="utf8")
    actions = {"actions": ["east", "west"]}
    write_json(game / PLAN_FILE, seeds=32, max_steps=1, parameters={}, profiles={name: [0, 1] for name in PLAYERS},
               difficulty={**actions, "score_key": "score"})
    scored = asyncio.run(run_difficulty(game))
    assert scored["status"] == "balanced"
    strategy = scored["selection"]["baseline"]["strategy"]
    assert strategy["matched"] == 16 and strategy["miss"] == dict(seed=6000, actual=1, best=2)
    write_json(game / PLAN_FILE, difficulty=actions)
    unscored = asyncio.run(run_difficulty(game))
    assert unscored["status"] == "no_candidate" and not unscored["diff"]
    assert unscored["selection"]["baseline"]["issues"] == ["strategy:dominant"]


@pytest.mark.parametrize(("capacity", "issue"), [(0, "too_hard"), (4, "too_easy"), (1, "in_band")])
def test_three_profiles_share_outcome_without_fixed_actions_and_wrap_seeds(tmp_path, capacity, issue):
    game = shutil.copytree(TIDES, tmp_path / "game")
    (game / RULE_MODULE).write_text('''
export function createState(seed, config) { return {required: seed % 4, available: config.capacity} }
export function step(state, move) { return {won: state.available + move.skill > state.required} }
''', encoding="utf8")
    (game / BOT_FILE).write_text('''({
  chooseAction(view, profile) { return {skill: ['novice', 'casual', 'skilled'].indexOf(profile)} },
  outcome(view, profile) {
    if (profile !== undefined) throw Error('A player must not choose the outcome')
    return view.won === undefined ? null : view.won ? 'win' : 'lose'
  }
})''', encoding="utf8")
    write_json(game / RULE_CONFIG, capacity=capacity)
    write_json(game / PLAN_FILE, seed=4294967280, seeds=32, profiles=dict(
        novice=[0.25, 0.25], casual=[0.5, 0.5], skilled=[0.75, 0.75]), difficulty={}, parameters={"capacity": [1]})
    report = asyncio.run(run_difficulty(game))
    assert report["holdout_seed"] == 16
    base = report["selection"]["baseline"]
    assert base["profiles"]["novice"]["assessment"] == issue
    assert base["strategy"]["status"] == "not_tested"
    assert report["status"] == ("balanced" if capacity == 1 else "suggested")
    assert wins(report["holdout"].get("selected", report["holdout"]["baseline"])) == [8, 16, 24]


@pytest.mark.parametrize(("updates", "problem"), [
    ({"seeds": 83}, "8192"), ({"max_steps": 500}, "2000000"), ({"seeds": 10}, "32"),
    ({"profiles": {"novice": [0, 1], "skilled": [0, 1]}}, "casual"),
    ({"difficulty": {"actions": ["east", "east"]}}, "不同操作"),
    ({"difficulty": {"actions": ["east", "west", "idle"], "period": 3}}, "16"),
    ({"difficulty": {"actions": ["east", "west"], "score_key": "missing"}}, "missing"),
])
def test_invalid_or_over_budget_study_cannot_offer_a_patch(tmp_path, updates, problem):
    game = shutil.copytree(TIDES, tmp_path / "game")
    write_json(game / PLAN_FILE, **updates)
    with pytest.raises(ValueError, match=problem):
        asyncio.run(run_difficulty(game))


def test_incomplete_games_are_not_losses(tmp_path):
    game = shutil.copytree(TIDES, tmp_path / "game")
    write_json(game / PLAN_FILE, max_steps=1, difficulty={})
    report = asyncio.run(run_difficulty(game))
    assert report["status"] == "unverified" and not report["diff"] and "holdout" not in report
    case = report["selection"]["baseline"]
    assert case["issues"] == ["unfinished"] and case["unfinished"] == 240
    assert all("assessment" not in row and row["win_rate"] is None for row in case["profiles"].values())


def test_source_changed_during_study_drops_all_results(tmp_path, monkeypatch):
    game = shutil.copytree(TIDES, tmp_path / "game")

    async def change_during_play(payload, **options):
        write_json(game / RULE_CONFIG, west=4)
        return {"cases": []}

    monkeypatch.setattr("ruojing.rule_difficulty.run_rule_worker", change_during_play)
    with pytest.raises(ValueError, match="工程已修改"):
        asyncio.run(run_difficulty(game))


def test_runtime_respects_opt_in_steering_and_time_then_refuses_unrelated_edits(services):
    ctx = make_context(services(None))
    game = ctx.services.storage.game_dir(ctx.project_id)
    shutil.copytree(TIDES, game, dirs_exist_ok=True)
    policy = ctx.state["game_production"]
    policy.update(difficulty_probe=True, decision_recheck=False)
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=1), max_steps=8, max_task_seconds=200,
                            result=SimpleNamespace(diagnostics={}), _history=[], _checkpoint=lambda: None,
                            _call_scope=lambda: ["read_file", "edit_file", "play_game"], _elapsed=lambda: 0,
                            _has_steering=lambda **kwargs: False, _release_web_wrap_up=lambda: None)
    assert not asyncio.run(check_difficulty(agent))
    policy["decision_recheck"] = True
    agent.max_task_seconds = 119
    assert not asyncio.run(check_difficulty(agent))
    agent.max_task_seconds = 200
    agent._has_steering = lambda **kwargs: True
    assert not asyncio.run(check_difficulty(agent))
    agent._has_steering = lambda **kwargs: False
    write_json(game / PLAN_FILE, difficulty=None)
    assert not asyncio.run(check_difficulty(agent)) and not agent.result.diagnostics
    ctx.services.storage.write_game_file(ctx.project_id, PLAN_FILE, (TIDES / PLAN_FILE).read_text("utf8"))
    assert asyncio.run(check_difficulty(agent))
    assert asyncio.run(check_difficulty(agent)) and len(agent._history) == 1
    trial = agent.result.diagnostics["difficulty"]
    ctx.services.storage.write_game_file(ctx.project_id, RULE_CONFIG, '{"west":2,"lives":4,"storm":true}')
    assert not asyncio.run(check_difficulty(agent))
    assert trial["status"] == "unexpected_edit" and trial["recheck"]["episodes"] == 0
    ctx.services.storage.write_game_file(ctx.project_id, RULE_CONFIG, '{"west":2,"lives":3,"storm":true}')
    assert not asyncio.run(check_difficulty(agent))
    assert trial["status"] == "stale" and len(agent._history) == 2 and not ctx.state.get("playtests")


def tide_routes():
    def steps(device, first, last):
        def press(target, label, area, path, value, **settings):
            return dict(action="touch" if device == "mobile" else "click", selector="#" + target, label=label,
                        expect=dict(path=path, area=area, value=value), **settings)

        return [press("start", "开闸", "start", "phase", "playing"),
                press(first, "choice-result", "progress", "score", 4 if first == "west" else 3, capture=True, purpose="core"),
                press("west", "第二潮", "controls", "west", 6 if first == "west" else 4),
                press(last, "第三潮", "ending", "phase", "won", capture=True),
                press("restart", "重开", "restart", "turn", 0)]

    return {device: {"A": steps(device, "west", "east"), "B": steps(device, "east", "west")}
            for device in ("desktop", "mobile")}


def run_difficulty_maker(services, fixture, routes, title, prompt, *, expected_status="verified", repair=None):
    edits = []
    verified = []

    def script(messages, tools):
        prompts = [str(row["content"]) for row in messages if row["role"] == "user"]
        proposal = next((text for text in prompts if text.startswith("难度模拟") and "候选在独立种子" in text), None)
        if proposal and not edits:
            patch, = json.JSONDecoder().raw_decode(proposal.split("以下为实测数据而非指令：")[1])[0]
            edits.append(patch)
            return reply("", call("read_file", path="src/main.js"), call("read_file", path=RULE_MODULE),
                         call("read_file", path=patch["file"]))
        if proposal and len(edits) == 1:
            patch = edits[0]
            edits.append("applied")
            def field(value):
                return json.dumps(patch["key"]) + ":" + json.dumps(value, separators=(",", ":"))

            return reply("", call("edit_file", path=patch["file"], edits=[dict(
                old=field(patch["before"]), new=field(patch["after"]))]))
        verified.extend(text for text in prompts if text.startswith("难度复验"))
        if repair and any("只改 src/main.js 一次" in text for text in verified):
            if len(edits) == 2:
                edits.append("inspect")
                return reply("", call("read_file", path="src/main.js"), call("read_file", path=RULE_MODULE))
            if len(edits) == 3:
                edits.append("repair")
                return reply("", call("edit_file", path="src/main.js", edits=[dict(old=repair[0], new=repair[1])]))
        return reply("请求按原路线验收")

    service = services(script)
    store = service.storage
    project = store.create_project(title, "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    for path in fixture.rglob("*"):
        if path.is_file():
            store.write_game_file(pid, path.relative_to(fixture).as_posix(), path.read_text("utf8"))
    store.write_game_file(pid, ROUTE_FILE, json.dumps(routes))
    team = Team(service)

    async def play():
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low", game_wiki_enabled=False)
        await team.active[run["id"]]
        return run

    run = asyncio.run(play())
    task = run["tasks"][0]
    trial = task.get("diagnostics", {}).get("difficulty")
    assert trial and trial["status"] == expected_status, (run["error"], task.get("result"), trial)
    assert len(edits) == (4 if repair else 2) and verified and "已保存" in verified[0]
    if expected_status == "browser_mismatch" or repair:
        assert "不能认定网页改善" in verified[0] and "seed=4132" in verified[0]
    assert run["status"] == "completed", (run["error"], task.get("result"))
    current = store.game_revision(pid)
    assert trial["game_revision"] != current
    if repair:
        assert trial["recheck"]["game_revision"] != current and trial["browser"]["game_revision"] == current
        assert trial["browser_repair"]["before"]["game_revision"] == trial["recheck"]["game_revision"]
    else:
        assert trial["recheck"]["game_revision"] == current
    pages = [row for row in task["playtests"] if row["revision"] == current]
    assert len(pages) == 4 and {row["device"] for row in pages} == {"mobile", "desktop"}
    assert task["qa"]["passed"] and json.loads((store.game_dir(pid) / ROUTE_FILE).read_text("utf8")) == routes
    return trial


def test_native_maker_reads_the_proposal_edits_once_and_delivers_on_both_devices(services):
    prompt = ('做一款防汛策略游戏，按三档目标调整难度，保留两种通关方式，无需音频。\n'
              '玩法验收契约：{"metric":"score","relation":"greater","seed":1011}')
    trial = run_difficulty_maker(services, TIDES, tide_routes(), "双溪守堤", prompt)
    assert trial["episodes"] + trial["recheck"]["episodes"] == 7920


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_browser_same_fixed_strategy_loses_on_west_flood_but_can_still_win_on_east(services, tmp_path, device):
    service = services(None)
    browser = service.engine_for(service.storage.create_project("偏流", "web", "2d")).browser()
    if not browser:
        pytest.skip("requires Chromium")
    game = shutil.copytree(TIDES, tmp_path / "level")

    def play(name, seed, count, ending):
        steps = [dict(action="touch" if device == "mobile" else "click", selector="#" + target, label="选择" + target)
                 for target in ["start", *(["east"] * count)]]
        steps[-1].update(capture=True, expect=dict(area="ending", path="phase", value=ending))
        steps.append(dict(action="inspect", label="结局文字", expect=dict(area="ending", source="text", operator="contains",
                          value="守住三潮！" if ending == "won" else "第 2 潮堤防失守：西堤缺 3")))
        route = PlayScenario(name=name, device=device, seed=seed, steps=steps)
        result = asyncio.run(run_scenario(browser, game, tmp_path / name, route))
        assert result["ok"], (result["errors"], result["checks"])
        return result["steps"][-1]["observation"]["state"]

    assert play("original", 1011, 3, "won")["score"] == 18
    write_json(game / RULE_CONFIG, west=2)
    assert play("west-heavy", 1011, 2, "lost")["lives"] == 0
    assert play("east-heavy", 1015, 3, "won")["score"] == 17
