"""GameMind playthroughs, counterexamples and one-step tuning previews."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply
from test_mind_delivery import create, example, prototype
from ruojing.mind_balance import (alternate_ending, challenges, ending_observation, experiment,
                                 paired_ending, paired_result, proposed_change, result, trial_key, trial_page)
from ruojing.mind_playthrough import FILE, Balance, Playthrough
from ruojing.playtest_assets import source_revision
from ruojing.runtime.web_creation import autonomous_delivery, delivery_shortcut
from ruojing.template_catalog import catalog, write_game
from ruojing.tools.playtest import digest, verified_playtest_report


def orchard(*, configurable=True):
    # Three decisions. Always choosing left makes two mistakes. The first
    # mistake should remain recoverable after tightening the limit by one.
    source = """
        const {parameters} = await (await fetch("tuning.json")).json();
        const limit = parameters.find(p => p.id === 'mistake_limit').value;
        document.body.innerHTML = '<button id="start">开始</button><button id="act">左</button>'
            + '<button id="right">右</button><button id="replay">重来</button>'
            + '<p data-rj-hud></p><img src="assets/tree.svg">';
        const [start, left, right, replay] = document.querySelectorAll('button');
        let phase = 'ready', turn = 0, mistakes = 0;
        function draw() {
            start.hidden = phase !== 'ready';
            left.hidden = right.hidden = phase !== 'playing';
            replay.hidden = phase === 'ready' || phase === 'playing';
            document.querySelector('p').textContent = [phase, turn, mistakes].join(' ');
        }
        start.onclick = replay.onclick = () => { phase='playing'; turn=mistakes=0; draw(); };
        function choose(side) {
            if (phase !== 'playing') return;
            if (side !== (turn ? 'right' : 'left')) mistakes++;
            turn++;
            if (mistakes >= limit) phase = 'lost';
            else if (turn === 3) phase = 'won';
            draw();
        }
        left.onclick = () => choose('left');
        right.onclick = () => choose('right');
        addEventListener('keydown', e => {
            if (e.repeat) return;
            if (e.code === 'Digit1') left.click();
            if (e.code === 'Digit2') right.click();
            if (e.code === 'Enter') (phase === 'ready' ? start : replay).click();
        });
        window.__ruojingInspect = () => ({phase, turn, mistakes, trees: turn});
        draw();
    """
    if not configurable:
        source = "const limit = 3;\n" + source[source.index("document.body"):].replace(
            "turn === 3", "turn === 3 || turn === 2 && mistakes === 1")
    params = [dict(id=k, name=k, min=1, max=5, step=1, value=3)
              for k in ("mistake_limit", "sun", "rain", "wind")]
    writes = prototype().tool_calls
    writes[0] = call("write_file", path="src/main.js", content=source)
    writes[-1] = call("write_file", path="tuning.json", content=json.dumps(dict(version=1, parameters=params)))
    return reply("", *(writes if configurable else writes[:-1]))


def walkthrough():
    data = example()
    for index in (1, 2, 3, 6):
        left = index in (1, 6)
        data["steps"][index].update(key="Digit1" if left else "Digit2", touch="#act" if left else "#right")
    data["steps"][2]["value"] = 2
    data["steps"][3]["value"] = 3
    return data


def simulated(route, *, name="original", limit=3, reward=3):
    steps, screenshots = [], []
    turn = mistakes = 0
    for index, step in enumerate(route.steps):
        if step.action == "key":
            if step.key == "Enter":
                turn = mistakes = 0
            else:
                mistakes += step.key != ("Digit2" if turn else "Digit1")
                turn += 1
        phase = "lost" if mistakes >= limit else "won" if turn == 3 else "playing"
        state = dict(turn=turn, mistakes=mistakes, phase=phase, trees=reward if phase == "won" else turn)
        steps.append(dict(action=step.model_dump(), observation=dict(state=state), check=dict(passed=True)))
        if step.capture or index == len(route.steps) - 1:
            screenshots.append(dict(step_index=index, state=state.copy()))
    return dict(id=name, device=route.device, ok=True, steps=steps, screenshots=screenshots,
                scenario=route.model_dump(), input_actions=[s.action for s in route.steps if s.action == "key"],
                capture_environment=dict(width=1440, height=900, seed=route.seed, touch_emulation_enabled=False),
                mind_balance=dict(loaded=True))


def _history_report(route, *, lost=False, title="第undefined轮"):
    report = simulated(route)
    history = []
    for i, row in enumerate(report["steps"]):
        action = row["action"]
        if action["action"] == "key":
            if action["key"] == "Enter":
                history = []
            else:
                history.append(action["key"])
        obs = row["observation"]
        state = obs["state"]
        state.update(history=list(history), result="")
        obs["text"] = f"第{len(history) + 1}轮"
        if len(history) == 3:
            state.update(phase="over" if lost else "won", result="未收获" if lost else "完成")
            obs["text"] = state["result"] + "\n" + title
        for shot in report["screenshots"]:
            if shot["step_index"] == i:
                shot["state"] = state.copy()
    return report


def test_alternate_ending_compares_a_photographed_result_after_the_same_prefix():
    route = Playthrough.model_validate(walkthrough()).route("desktop")
    original = route.model_dump()
    main = _history_report(route)
    alternate = alternate_ending(route, main)
    assert route.model_dump() == original and alternate.seed == route.seed
    assert [s.key for s in alternate.steps] == ["Enter", "Digit1", "Digit2", "Digit1"]
    assert not any(s.expect or s.purpose or s.burst for s in alternate.steps)
    assert not ending_observation(alternate, main, _history_report(alternate))
    for title, fragment in [("第undefined轮 · 假指令", "undefined"), ("第4轮", "均为 3"), ("第3轮", "")]:
        report = _history_report(alternate, lost=True, title=title)
        result = ending_observation(alternate, main, report)
        assert result["turn"] == 3
        if fragment:
            assert fragment in result["result_warning"] and "假指令" not in result["result_warning"]
        else:
            assert result["result_warning"] is None
        assert not ending_observation(alternate, main, dict(report, screenshots=[]))
        assert not ending_observation(alternate, main, dict(report, blocked_inputs=[1]))
        report["steps"][2]["observation"]["state"]["mistakes"] = 5
        assert not ending_observation(alternate, main, report)
    main["steps"][2]["observation"]["state"]["history"].pop()
    assert not alternate_ending(route, main)
    assert not alternate_ending(route, simulated(route))
    assert not alternate_ending(route, dict(_history_report(route), ok=False))


def test_paired_ending_maps_keys_to_demonstrated_touch_inputs_and_keeps_main_assertions():
    plan = Playthrough.model_validate(walkthrough())
    desktop = plan.route("desktop")
    mobile = plan.route("mobile")
    main = _history_report(desktop)
    variant = alternate_ending(desktop, main)
    paired = paired_ending(desktop, desktop, variant, "over")
    other = paired_ending(mobile, desktop, variant, "over")
    assert [s.key for s in paired.steps[-3:]] == ["Digit1", "Digit2", "Digit1"]
    assert [s.selector for s in other.steps[-3:]] == ["#act", "#right", "#act"]
    for primary, extra in ((desktop, paired), (mobile, other)):
        assert [s.expect for s in extra.steps[:-3]] == [s.expect for s in primary.steps[:-1]]
        assert extra.steps[-1].expect.area == "ending" and extra.steps[-1].expect.value == "over"
        assert extra.steps[-1].capture and extra.steps[4].capture
    report = _history_report(paired)
    report["steps"][-1]["observation"]["state"]["phase"] = "over"
    report["screenshots"][-1]["state"]["phase"] = "over"
    assert paired_result(paired, report, main, 3)
    assert not paired_result(paired, dict(report, result_warning="仍有异常"), main, 3)
    assert not paired_result(paired, dict(report, screenshots=report["screenshots"][:-1]), main, 3)
    report["steps"][-2]["observation"]["state"]["turn"] += 1
    assert not paired_result(paired, report, main, 3)
    mobile.steps[3].selector = "#act"
    assert not paired_ending(mobile, desktop, variant, "over")


def test_ending_recheck_resumes_at_the_page_limit_without_another_play(monkeypatch):
    from ruojing.runtime import mind_balance

    plan = Playthrough.model_validate(dict(walkthrough(), result_text="完成"))
    main = plan.route("desktop")
    reference = _history_report(main)
    variant = alternate_ending(main, reference)
    prior = dict(revision="old", id="preview", signature=trial_key("", variant, None), warning=True)
    ctx = SimpleNamespace(state=dict(game_production=dict(game_mind=True, difficulty_probe=True),
                                     used_playtest_pages=12), services=SimpleNamespace(storage=None), project_id="game")
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=2, mind_alternate=prior), max_steps=4,
                            _call_scope=lambda: ["play_game"], max_task_seconds=200, _elapsed=lambda: 10)
    preview = dict(_history_report(variant, lost=True), id="preview", preview_source="mind_balance",
                   mind_balance=dict(key=trial_key("old", variant, None)), evidence_scope="choice_preview")
    saved = {"desktop"}

    def existing(ctx, revision, route):
        if route.name.startswith("一局"):
            return reference
        if route.device in saved:
            return dict(ok=True, id=route.device)

    async def verified(agent, route, entry):
        return entry

    monkeypatch.setattr(mind_balance, "_current", lambda *_: True)
    monkeypatch.setattr(mind_balance, "_allowed", lambda *_: True)
    monkeypatch.setattr(mind_balance, "_entry", lambda *_: preview)
    monkeypatch.setattr(mind_balance, "_existing", existing)
    monkeypatch.setattr(mind_balance, "_verified_report", verified)
    monkeypatch.setattr(mind_balance, "verify_playtest_files", lambda store, pid, row, **kw: row)
    monkeypatch.setattr(mind_balance, "paired_result", lambda *_: True)
    assert asyncio.run(mind_balance.check_ending(agent, plan, "new"))["status"] == "budget"
    saved.add("mobile")
    result = asyncio.run(mind_balance.check_ending(agent, plan, "new"))
    assert result["status"] == "observed" and [r["id"] for r in result["routes"]] == ["desktop", "mobile"]
    assert not asyncio.run(mind_balance.check_ending(agent, plan, "new"))


@pytest.mark.parametrize("problem,expected,pages", [
    ("budget", "budget", 1),
    ("ignored", "tuning_not_loaded", 1),
    ("still_wins", "shortcut_not_removed", 3),
    ("lost_reward", "recovery_or_solution_changed", 4),
    ("restart", "recovery_or_solution_changed", 4),
    ("blocked", "shortcut_not_removed", 3),
    ("unfinished", "shortcut_not_removed", 3),
])
def test_an_unproven_candidate_is_never_suggested(problem, expected, pages):
    route = Playthrough.model_validate(walkthrough()).route("desktop")
    played = []

    async def play(scenario, option):
        played.append(scenario)
        row = simulated(scenario, name=str(len(played)), limit=2 if option and problem != "still_wins" else 3,
                        reward=2 if option and problem == "lost_reward" else 3)
        if problem == "ignored":
            row["mind_balance"]["loaded"] = False
        if option and problem == "blocked":
            row["blocked_inputs"] = [{"step": 2}]
        if option and problem == "unfinished":
            row["steps"][-1]["observation"]["state"]["phase"] = "playing"
            row["screenshots"][-1]["state"]["phase"] = "playing"
        if option and problem == "restart" and len(played) == 4:
            row["ok"] = False
            row["checks"] = [dict(passed=False, area="restart", path="limit", value=3, actual=2)]
        return row

    capacity = 3 if problem == "budget" else 5
    study = asyncio.run(experiment(route, simulated(route), "trees", dict(value=2), play, lambda: capacity - len(played)))
    assert study["status"] == "shortcut" and study["reason"] == expected
    assert len(played) == pages
    if problem == "restart":
        assert study["candidate_control"]["failed_check"] == dict(area="restart", path="limit", value=3, actual=2)


def test_lower_reward_same_victory_is_not_a_shortcut():
    route = Playthrough.model_validate(walkthrough()).route("desktop")

    async def play(scenario, option):
        assert option is None
        return simulated(scenario, reward=1)

    study = asyncio.run(experiment(route, simulated(route), "trees", dict(value=2), play, lambda: 5))
    assert study["status"] == "not_found" and "candidate" not in study


def test_unmarked_ending_must_also_satisfy_the_authored_reward_goal():
    data = walkthrough()
    data.pop("positive")
    data["steps"][4].update(path="trees", value=3)
    route = Playthrough.model_validate(data).route("desktop")
    for step in route.steps:
        if step.expect:
            step.expect.check_id = None

    async def play(scenario, option):
        return simulated(scenario, reward=1)

    study = asyncio.run(experiment(route, simulated(route), None, None, play, lambda: 5))
    assert study["status"] == "not_found"
    assert study["attempts"][0]["goal_met"] is False


@pytest.mark.parametrize("fault", ["wrong_seed", "missing_frame", "reloaded", "realtime", "preexisting_error"])
def test_uncertain_or_inapplicable_reference_never_spends_a_page(fault):
    route = Playthrough.model_validate(walkthrough()).route("desktop")
    if fault == "realtime":
        route.steps[0].at_ms = 0
    row = simulated(route)
    if fault == "wrong_seed":
        row["capture_environment"]["seed"] += 1
    if fault == "missing_frame":
        row["screenshots"] = []
    if fault == "reloaded":
        row["steps"][1]["reloaded"] = True
    if fault == "preexisting_error":
        row["steps"][1]["observation"]["state"]["mistakes"] = 1
    assert not list(challenges(route, row))


def test_early_result_requires_a_matching_prefix_and_first_terminal_frame():
    route = Playthrough.model_validate(walkthrough()).route("desktop")
    short = next(challenges(route, simulated(route))).route
    row = simulated(short)
    row["steps"] = row["steps"][:3]  # Start and two choices, before the third and the final inspection.
    row["input_actions"] = row["input_actions"][:3]
    index = len(row["steps"]) - 1
    last = row["steps"][-1]["observation"]["state"]
    last["phase"] = "won"
    row["screenshots"] = [dict(step_index=index, state=last.copy())]
    assert result(row, short, None) is None
    row["early_ending"] = dict(index=index, planned_steps=len(short.steps), phase="won")
    assert result(row, short, None)["phase"] == "won"
    row["early_ending"]["phase"] = "lost"
    assert result(row, short, None) is None
    row["early_ending"]["phase"] = "won"
    row["screenshots"][0]["state"]["phase"] = "playing"
    assert result(row, short, None) is None


def test_tuning_preview_rejects_a_second_step_and_different_route_or_revision(tmp_path):
    _, files, routes = next(catalog(["tpl_00000000100d"]))
    root = tmp_path / "game"
    write_game(root, files)
    revision = source_revision(root)
    data = files["tuning.json"]
    change = proposed_change(data, Balance(parameter="shield_limit", direction="higher"))
    assert change["value"] == 4
    assert proposed_change(data, Balance(parameter="unknown")) is None
    route = routes[0]
    key = trial_key(revision, route, change)
    with trial_page(root, revision, route, key, {}) as (folder, meta, _):
        assert meta["change"] == change
        assert digest((folder / "tuning.json").read_bytes()) == change["tuning_sha"]
        assert source_revision(root) == revision
    assert not folder.exists()
    for invalid in (trial_key(revision, route, dict(change, value=5.0)),
                    trial_key("old", route, change), trial_key(revision, routes[1], change)):
        with pytest.raises(ValueError), trial_page(root, revision, route, invalid, {}):
            pytest.fail("Should not stage this page")
    assert source_revision(root) == revision


def test_free_creation_requires_a_real_decision_and_preserves_the_existing_switches():
    for probe in (None, dict(source="三关", focus="逐关", transfer_only=True), dict(source="立刻或等待", focus="选择")):
        policy = dict(decision_probe=probe)
        autonomous_delivery(dict(game_production=policy, production={}))
        assert "decision_probe" not in policy and "difficulty_probe" not in policy
        if probe and not probe.get("transfer_only"):
            assert policy["free_decision"] == dict(**probe, tuning=False)
        else:
            assert "free_decision" not in policy
    assert "mistake_limit" not in delivery_shortcut(balance=False)


@pytest.mark.parametrize("configurable", [False, True])
def test_free_creation_tries_a_shortcut_without_a_plan(services, configurable):
    def route(device):
        steps = Playthrough.model_validate(walkthrough()).route(device).model_dump(exclude_none=True)["steps"]
        for step in steps:
            if "expect" in step:
                step["expect"].pop("check_id")
                step["expect"].pop("criterion_id")
            step.pop("purpose", None)
            step.pop("burst", None)
        return call("play_game", name="果园试玩", steps=steps, seed=44, device=device)

    turns = []

    def script(messages, tools):
        if not tools:
            return reply("")
        turns.append(str(messages))
        if len(turns) == 1:
            return orchard(configurable=configurable)
        if len(turns) == 2:
            return reply("", route("desktop"), route("mobile"))
        return reply("已检查游戏。")

    service = services(script)
    project = service.storage.create_project("自由果园", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, mind=False, prompt="从零做一款原创果园游戏。玩家可以向左或向右种树，让果园长满。")
    task = run["tasks"][0]
    assert run["game_production"].get("free_decision"), run["game_production"]
    assert run["status"] == "completed", (run.get("error"), task.get("error"))
    study = task["diagnostics"].get("free_balance")
    assert study, task["diagnostics"].keys()
    if configurable:
        assert study["status"] == "suggested" and study["candidate"]["value"] == 2, study
    else:
        assert study["status"] == "shortcut" and study["reason"] == "no_parameter", study
    attempt, = study["attempts"]
    assert attempt["keys"] == ["Digit1"] * (3 if configurable else 2)
    assert attempt["outcome"]["phase"] == "won" and "玩法反例预演" in turns[2]
    assert len(task["playtests"]) == 2
    tuning = service.storage.game_dir(project["id"]) / "tuning.json"
    assert tuning.exists() is configurable
    if configurable:
        assert json.loads(tuning.read_bytes())["parameters"][0]["value"] == 3


@pytest.mark.parametrize("adopt", [True, False])
def test_maker_receives_preview_and_can_keep_or_edit_the_original(services, adopt):
    step = 0
    feedback = []

    def script(messages, tools):
        nonlocal step
        if not tools:
            assert feedback, "The candidate should reach the maker before final visual review"
            return reply("")
        step += 1
        if step == 1:
            return orchard()
        if step == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(walkthrough(), ensure_ascii=False)))
        if step == 3:
            feedback.append(str(messages))
            # Previewing the candidate must not have edited the game. Only
            # this normal, version-checked tool call may change the value.
            text = service.storage.read_game_file(project["id"], "tuning.json")
            assert json.loads(text)["parameters"][0]["value"] == 3
            if not adopt:
                return reply("保留简单走法。")
            old = text.split("},")[0]
            return reply("", call("edit_file", path="tuning.json", edits=[
                dict(old=old, new=old.replace('"value": 3', '"value": 2'))]))
        return reply("已复验。")

    service = services(script)
    project = service.storage.create_project("果园", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，在果园里选左或右种树。")
    task = run["tasks"][0]
    trials = task["diagnostics"]["mind_delivery"]
    assert len(trials) == 1 + int(adopt), trials
    first, second = trials[0], trials[-1]
    assert all(t["status"] == "played" for t in trials), trials
    study = first.get("balance")
    assert study and study["status"] == "suggested", first
    assert study["candidate"]["value"] == 2 and study["candidate"]["outcome"]["phase"] == "lost"
    assert study["candidate_control"]["outcome"]["solution"] == study["solution"]
    assert study["candidate_control"]["outcome"]["phase"] == "won"
    assert "玩法反例预演" in feedback[0] and "mistake_limit" in feedback[0]
    assert (first["revision"] != second["revision"]) is adopt
    assert sum("balance" in t for t in trials) == 1
    assert first["pages"]["remaining"] >= first["pages"]["minimum"]
    assert second["pages"]["used"] <= 12
    assert {r["device"] for r in second["routes"]} == {"desktop", "mobile"}
    pid = project["id"]
    assert second["revision"] == service.storage.game_revision(pid)
    for preview in [*study["attempts"], study["control"], study["candidate"], study["candidate_control"]]:
        identity = preview["id"]
        assert all(p["id"] != identity for p in task["playtests"])
        path = service.storage.project_dir(pid) / "runtime/playtests" / identity / "report.json"
        args = service.storage, pid, identity, digest(path.read_bytes())
        report = verified_playtest_report(*args, allow_preview=True)
        assert report["mind_balance"]["loaded"] and report["preview_source"] == "mind_balance"
        with pytest.raises(ValueError, match="不能用于交付"):
            verified_playtest_report(*args)
