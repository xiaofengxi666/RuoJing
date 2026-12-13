import asyncio
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.playtest_assets import read_json
from ruojing.quality_routes import ROUTE_FILE
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.route_verification import check_decision_probe
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolFailure
from ruojing.tools import decision_probe, playtest
from ruojing.tools.decision_probe import DecisionArgs, probe_game_decision
from ruojing.web_quality_benchmark import repair_outcome, replay
from scripts.benchmark_web_quality import decision_recheck_record
from test_decision_probe import PROMPT, lake, make_context
from test_slide_evidence import CASE, GAME, ice_routes


@pytest.fixture
def equal_choice(services, scripted_playtesting, monkeypatch):
    service = services(lambda *_: pytest.fail("不调用模型"))
    ctx = make_context(service)
    experiment = SimpleNamespace(ctx=ctx, calls=[], mode="same")

    async def browser(executable, game, folder, scenario, **options):
        options.pop("stop_at_ending", None)
        report = await scripted_playtesting(executable, game, folder, scenario, **options)
        experiment.calls.append((scenario.name, scenario.seed, [step.key for step in scenario.steps]))
        result = "won"
        if experiment.mode == "regressed" and scenario.name == "decision-original":
            result = "lost"
        if experiment.mode == "different" and scenario.name == "decision-omit":
            result = "lost"
        if experiment.mode == "type" and scenario.name == "decision-omit":
            result = 1
        phase = "menu" if experiment.mode == "setup" else "playing"
        report["steps"] = [dict(observation=dict(state={"phase": result if index >= 2 else phase}))
                           for index in range(len(scenario.steps))]
        report["capture_environment"] = dict(seed=90 if experiment.mode == "seed" else scenario.seed)
        if experiment.mode == "device":
            report["device"] = "mobile"
        if experiment.mode != "missing":
            report["screenshots"][0].update(step_index=next(index for index, step in enumerate(scenario.steps)
                                                            if step.label == "choice-result"))
        return report

    monkeypatch.setattr(playtest, "run_scenario", browser)
    monkeypatch.setattr(decision_probe, "run_scenario", browser)

    async def first_play():
        entry, _ = await playtest.record_playtest(ctx, lake())
        output = await probe_game_decision(ctx, DecisionArgs(evidence_id=entry["id"]))
        assert "同值反例" in output.text
        return DecisionArgs(evidence_id=entry["id"], recheck=True)

    experiment.args = asyncio.run(first_play())
    return experiment


@pytest.mark.parametrize(("mode", "outcome"), [
    ("same", "still_equal"), ("different", "diverged"), ("regressed", "regressed"),
    ("setup", "unverified"), ("missing", "unverified"), ("type", "unverified"),
    ("device", "unverified"), ("seed", "unverified"),
])
def test_recheck_uses_frozen_inputs_and_preserves_the_original_expectation(equal_choice, mode, outcome):
    ctx, args = equal_choice.ctx, equal_choice.args
    store = ctx.services.storage
    snapshot = saved_state(ctx)
    ctx.state.pop("decision_trials")
    restore_state(ctx, snapshot)
    store.write_game_file(ctx.project_id, ROUTE_FILE, "{}")
    with pytest.raises(ToolFailure, match="未改变"):
        asyncio.run(probe_game_decision(ctx, args))
    store.write_game_file(ctx.project_id, "rules.js", "const tide = 2;")
    equal_choice.mode = mode
    output = asyncio.run(probe_game_decision(ctx, args))
    trial = output.receipt["decision_probe"]
    assert trial["outcome"] == outcome and trial["recheck_of"] == ctx.state["decision_trials"]["baseline"]["id"]
    assert (trial["status"] == "unverified") == (outcome == "unverified")
    assert "原路复验" in output.text and "changed_by_tuning" not in trial["routes"]["original"]
    assert equal_choice.calls[3:] == [("decision-original", 17, ["Enter", "ArrowDown", "Space", "ArrowRight"]),
                                     ("decision-omit", 17, ["Enter", "ArrowDown", "ArrowRight"])]
    assert len(ctx.state["playtests"]) == 1 and playtest.used_playtest_pages(ctx.state) == 5
    store.write_game_file(ctx.project_id, "rules.js", "const tide = 3;")
    with pytest.raises(ToolFailure, match="已使用"):
        asyncio.run(probe_game_decision(ctx, args))
    assert len(equal_choice.calls) == 5


def test_disabled_recheck_keeps_initial_probe_and_blocks_manual_retry(equal_choice):
    ctx = equal_choice.ctx
    ctx.state["game_production"]["decision_recheck"] = False
    ctx.services.storage.write_game_file(ctx.project_id, "rules.js", "const tide = 2;")
    agent = SimpleNamespace(ctx=ctx, result=SimpleNamespace(diagnostics={}))
    asyncio.run(check_decision_probe(agent))
    log = agent.result.diagnostics["decision_probe"]
    assert log["recheck_skipped"] == "disabled" and log["trials"]["baseline"]["counterexample"]
    with pytest.raises(ToolFailure, match="关闭"):
        asyncio.run(probe_game_decision(ctx, equal_choice.args))
    assert len(equal_choice.calls) == 3 and "recheck" not in ctx.state["decision_trials"]


def test_recheck_reserves_delivery_and_revalidates_original_evidence(equal_choice):
    ctx, args = equal_choice.ctx, equal_choice.args
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=2), result=SimpleNamespace(diagnostics={}),
                            max_task_seconds=100, max_steps=4, _elapsed=lambda: 0,
                            _call_scope=lambda: ["probe_game_decision"], _has_steering=lambda **kwargs: False)
    store = ctx.services.storage
    store.write_game_file(ctx.project_id, "PLAN.md", "只改文档")
    asyncio.run(check_decision_probe(agent))
    store.write_game_file(ctx.project_id, "rules.js", "const tide = 2;")
    ctx.state["used_playtest_pages"] = 5
    asyncio.run(check_decision_probe(agent))
    log = agent.result.diagnostics["decision_probe"]
    assert log["status"] == "stale" and log["recheck_skipped"] == "page_budget"
    with pytest.raises(ToolFailure, match="保留"):
        asyncio.run(probe_game_decision(ctx, args))
    ctx.state["used_playtest_pages"] = 3
    agent._elapsed = lambda: 11
    asyncio.run(check_decision_probe(agent))
    ctx.state["playtests"][args.evidence_id]["report_sha"] = "invalid"
    with pytest.raises(ValueError, match="试玩报告"):
        asyncio.run(probe_game_decision(ctx, args))
    assert len(equal_choice.calls) == 3 and "recheck" not in ctx.state["decision_trials"]


@pytest.mark.parametrize(("device", "change", "outcome"), [
    ("desktop", "rules", "diverged"), ("mobile", "spoof", "unverified"),
])
def test_agent_repairs_and_replays_ice_in_real_browser(services, device, change, outcome):
    def script(messages, tools):
        count = len(tool_results(messages))
        if not count:
            return reply("", call("read_file", path="index.html"))
        if count == 1:
            return reply("", call("play_game", name="冰湖首滑", device=device, seed=537,
                                  steps=ice_routes("hud")[device]["A"][:3]))
        if count == 2:
            assert any("同值反例" in str(message["content"]) and "省略决定" in str(message["content"])
                       for message in messages if message["role"] == "user")
            edit = (dict(old="state.frozen = variant === 'changing';", new="state.frozen = true;") if change == "rules"
                    else dict(old="variant === 'spoof' && state.waited", new="state.waited"))
            return reply("", call("edit_file", path="index.html", edits=[edit]))
        assert any("原路复验" in str(message["content"]) for message in messages if message["role"] == "user")
        return reply("完成对照")

    service = services(script)
    project = service.storage.create_project("改后复验", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.ensure_scaffold(pid)
    service.storage.write_game_file(pid, "index.html", GAME.read_text("utf-8").replace("VARIANT", "hud"))
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert "diagnostics" in task, (run["error"], task.get("result"))
    trials = task["diagnostics"]["decision_probe"]["trials"]
    assert "recheck" in trials, (run["error"], task.get("result"))
    before, after = trials["baseline"], trials["recheck"]
    assert [before["routes"][name]["value"] for name in ("original", "omit")] == [4, 4]
    assert after["revision"] != before["revision"] and after["outcome"] == outcome, after
    assert after["seed"] == 537 and after["device"] == device
    assert len(task["playtests"]) == 1 and run["status"] != "completed"
    boards = []
    for row in after["routes"].values():
        path = service.storage.project_dir(pid) / row["report_url"].split(f"/files/{pid}/")[1]
        report = read_json(path)
        assert report["source_revision"] == after["revision"] and report["capture_environment"]["seed"] == 537
        boards.append(report["screenshots"][-1]["slide_board"]["tile"])
    assert boards == (["2", "4"] if change == "rules" else ["4", "4"])
    if change == "spoof":
        assert "data-rj-player" in after["routes"]["original"]["issue"]


@pytest.mark.parametrize("enabled", [False, True])
def test_contract_repairs_frozen_lake_before_final_delivery_in_real_browser(services, tmp_path, enabled):
    def script(messages, tools):
        count = len(tool_results(messages))
        if not count:
            assert any("A=4，B=4" in str(message["content"]) for message in messages)
            return reply("", call("read_file", path="src/main.js"))
        if count == 1:
            return reply("", call("edit_file", path="src/main.js", edits=[
                dict(old="state.frozen = variant === 'changing';", new="state.frozen = true;")]))
        assert any("desktop 原路复验" in str(message["content"]) for message in messages if message["role"] == "user") is enabled
        return reply("请求双端验收")

    service = services(script)
    service.settings.update({"agent": {"web_decision_recheck": enabled}})
    store = service.storage
    project = store.create_project("冰湖双端制作", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.ensure_scaffold(pid)
    page, source = GAME.read_text("utf-8").replace("VARIANT", "hud").split("<script>")
    store.write_game_file(pid, "index.html", page + '<script src="src/main.js"></script></html>')
    store.write_game_file(pid, "src/main.js", source.split("</script>")[0])
    routes = ice_routes("changing")
    for pair in routes.values():
        for steps in pair.values():
            next(step for step in steps if step["label"] == "choice-result")["purpose"] = "core"
    store.write_game_file(pid, ROUTE_FILE, json.dumps(routes))
    tuning = dict(version=1, parameters=[dict(id=f"cost_{index}", name="消耗", value=2, min=1, max=5, step=1)
                                         for index in range(4)])
    store.write_game_file(pid, "tuning.json", json.dumps(tuning))
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT + '无需音频。\n玩法验收契约：{"metric":"tileId","wait_turn":true,"seed":537}',
                         mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert run["status"] == "completed", (run["error"], task.get("result"), task.get("summary"))
    first, *previews, final = task["diagnostics"]["route_evidence"]
    assert not first["final"] and final["final"] and first["revision"] != final["revision"]
    assert first["first_failure"]["relation_failed"] and first["first_failure"]["values"] == {"desktop-A": 4, "desktop-B": 4}
    if enabled:
        repair, = previews
        assert not repair["final"] and repair["revision"] == final["revision"]
        assert repair["recheck"]["before"] == first["first_failure"]["values"]
        assert repair["recheck"]["after"] == {"desktop-A": 2, "desktop-B": 4}
        assert final["reused"] == ["desktop-A", "desktop-B"] and final["replayed"] == ["mobile-A", "mobile-B"]
    else:
        assert not previews and not final["reused"]
        assert final["replayed"] == ["desktop-A", "desktop-B", "mobile-A", "mobile-B"]
    assert len(task["playtests"]) == 8 and task["qa"]["passed"]
    current = {row["id"] for row in task["playtests"] if row["revision"] == final["revision"]}
    assert len(current) == 4 and set(task["experience"]["evidence_ids"]) == current
    trial = decision_recheck_record(run, store)
    assert trial["enabled"] is enabled and trial["seed"] == 537 and trial["edited"]
    assert bool(trial["recheck"]) is enabled
    played = asyncio.run(replay(store.game_dir(pid), tmp_path / "independent", service.engine_for(project).browser(), CASE, 537))
    assert played["choices"] == dict(desktop=[2, 4], mobile=[2, 4])
    row = dict(generation=dict(decision_recheck=trial, final_revision=final["revision"]), gates=played["gates"],
               replay_revision=played["revision"], decision_keys=played["decision_keys"])
    assert repair_outcome(row) == dict(same_inputs=True, verified=True), played["errors"]
