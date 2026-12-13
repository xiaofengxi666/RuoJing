import asyncio
import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from conftest import call, reply
from ruojing.runtime import starter_regression
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.team import Team
from ruojing.starter_push import _puzzle, probe_pushes, push_fork, push_identity
from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT
from scripts.benchmark_yard_oracle import HOLDOUT, Yard
from scripts.benchmark_yard_repair import CONTROLLER, PROMPT, collect, prepare, repair_inputs, scenario
from test_starter_context import maker


EVIDENCE = Path(__file__).parent / "fixtures/yard-repair-development-20261212"


def controllers():
    with zipfile.ZipFile(EVIDENCE.with_suffix(".zip")) as archive:
        return [archive.read(name + "-main.js").decode() for name in ("yard-dev01", "yard-dev02", "shipped")]


@pytest.mark.parametrize("mirror", [False, True])
def test_generated_fork_has_independently_proven_outcomes(tmp_path, mirror):
    prepare(tmp_path)
    _, _, board, tuning = _puzzle(tmp_path)
    if mirror:
        board = [row[::-1] for row in board]
    variant, change, routes = push_fork(board, tuning)
    assert variant != HOLDOUT and variant != board
    assert sorted(change) == [index for index, pair in enumerate(zip("".join(board), "".join(variant), strict=True))
                              if pair[0] != pair[1]]
    yard = Yard(variant)
    for route in routes:
        moves = "".join(action[0].upper() for action in route["actions"])
        trace = list(yard.trace(moves, strict=route["name"] != "disabled"))
        assert len(trace) == len(moves)
        state = trace[-1]
        state["crates.0"], state["crates.1"] = state.pop("crates")
        assert route["expect"] == state
    approach, joint, recover, disabled = routes
    assert joint["actions"][:-1] == recover["actions"][:len(approach["actions"])] == approach["actions"]
    assert [item["expect"]["phase"] for item in routes] == ["playing", "lost", "won", "playing"]
    assert disabled["actions"] == joint["actions"]


def test_counterfactual_never_writes_game_and_rejects_a_changed_map(tmp_path):
    prepare(tmp_path)
    puzzle = push_identity(tmp_path)
    controller = tmp_path / CONTROLLER
    source = controller.read_bytes()
    report = asyncio.run(probe_pushes(tmp_path, puzzle))
    assert report["status"] == "failed" and controller.read_bytes() == source
    controller.write_bytes(source.replace(b"#@    #", b"# @   #"))
    with pytest.raises(ValueError, match="changed"):
        asyncio.run(probe_pushes(tmp_path, puzzle))
    controller.write_bytes(source.replace(b"#@    #", b"#@   ##"))
    assert push_identity(tmp_path) is None


@pytest.mark.parametrize("limit", ["pages", "time", "permission"])
def test_unverified_edit_cannot_inherit_a_pass_or_spend_reserved_pages(services, monkeypatch, limit):
    agent = maker(services)
    trial = dict(original="original", checked="passed", route=scenario("desktop", "RL", reset=False).model_dump())
    agent.execution = dict(starter_walk=trial)
    agent.ctx.state.update(playtests={"explore": {}}, used_playtest_pages=PLAYTEST_PAGE_LIMIT - 4 if limit == "pages" else 1)
    if limit == "permission":
        agent.allowed_tools.remove("play_game")
    monkeypatch.setattr(agent, "_elapsed", lambda: agent.max_task_seconds - (59 if limit == "time" else 180))
    monkeypatch.setattr(agent, "_call", lambda *_: pytest.fail("unexpected tool call"))
    asyncio.run(starter_regression.check_walk(agent))
    assert trial["blocked"] and trial["checked"] == "passed"
    assert "不能交付" in agent._starter_failure()


def test_reserved_verification_returns_to_repair_before_any_delivery(services, tmp_path, monkeypatch):
    agent = maker(services)
    agent.ctx.token_budget = RunTokenBudget(tmp_path, 150000, verification_reserve=0.2, repair_reserve=0.15)
    agent.model.script = lambda *_: (reply("", call("read_project")) if len(agent.model.requests) == 1 else reply("交付"))

    async def fail_check(current):
        trial = current.execution["starter_walk"]
        if not trial.get("failure"):
            assert current._advance_budget_phase()
            assert current.ctx.budget_phase == "verify" and "edit_file" not in current._call_scope()
            trial.update(failure="确认提前判负", repair=True)

    monkeypatch.setattr(starter_regression, "check_walk", fail_check)
    monkeypatch.setattr(agent, "_budget_delivery", lambda **_: ("completed", ""))
    original = agent._budget_delivery
    monkeypatch.setattr(agent, "_budget_delivery", lambda **args: original(**args) if agent.execution["step"] > 1 else None)
    result = asyncio.run(agent.run(PROMPT))
    assert result.status == "incomplete" and result.termination_reason == "starter_regression"
    assert [row["phase"] for row in result.diagnostics["budget_phases"]] == ["verify", "repair"]
    assert len(agent.model.requests) == 2 and "edit_file" in agent.model.requests[-1]["tools"]
    assert "确认提前判负" in agent.model.requests[-1]["messages"][-1]["content"]


def test_rule_replay_never_runs_outside_the_authorized_tool_set(services, monkeypatch):
    agent = maker(services)
    monkeypatch.setattr(agent, "_call", lambda *_: pytest.fail("unexpected rule check"))
    result = asyncio.run(starter_regression._push_report(agent, "a" * 64, "b" * 64))
    assert result["status"] == "unverified"


def test_lost_rule_support_is_not_a_passing_check():
    assert not starter_regression._push_issue(dict(status="passed"))
    for status in ("unsupported", "unverified"):
        assert "未能复验" in starter_regression._push_issue(dict(status=status))


def test_walk_and_replay_ignore_observations_but_require_a_real_start():
    def step(action, position, steps, pushes):
        state = dict(phase="playing", position=position, steps=steps, pushes=pushes, energy=30 - steps, parked=0)
        return dict(action=action, observation=dict(state=state))

    start = step(dict(action="click", selector="#start"), 29, 0, 0)
    steps = [dict(action=dict(action="inspect")), start, dict(action=dict(action="wait")),
             step(dict(action="key", key="ArrowUp"), 22, 1, 0),
             step(dict(action="key", key="ArrowRight"), 23, 2, 1),
             step(dict(action="key", key="ArrowUp"), 16, 3, 2)]
    page = dict(device="desktop", scenario=dict(seed=37), steps=steps)
    assert starter_regression.walk_route(page).seed == 37
    witness = starter_regression._witness(page, {9})
    assert witness["seed"] == 37 and witness["inputs"][-1]["state"]["phase"] == "lost"
    assert steps[-1]["observation"]["state"]["phase"] == "playing"
    for invalid in (dict(steps=steps[2:]), dict(device="mobile"), dict(evidence_scope="choice_preview"),
                    dict(scenario=dict(standalone=True)), dict(blocked_inputs=[1])):
        assert starter_regression.walk_route(page | invalid) is None
        assert starter_regression._witness(page | invalid, {9}) is None


def _win(device):
    spec = scenario(device, "URRLLURR", reset=True).model_dump(exclude_defaults=True)
    for index, area, field, value in [(0, "start", "phase", "playing"), (1, "controls", "steps", 1),
                                      (2, "progress", "pushes", 1), (-2, "ending", "phase", "won"),
                                      (-1, "restart", "steps", 0)]:
        spec["steps"][index]["expect"] = dict(area=area, path=field, value=value)
    return call("play_game", **spec)


def test_later_exploration_records_deadlock_without_repeating_baseline(services):
    agent = maker(services)
    if not agent.ctx.services.engine_for(agent.ctx.project).browser():
        pytest.skip("Chromium unavailable")
    agent.ctx.run_id = "run_later_deadlock"
    agent.allowed_tools.append("check_game_rules")
    exploration = scenario("desktop", "RRUL", reset=False).model_dump(exclude_defaults=True)
    exploration["steps"][-1]["expect"] = dict(area="ending", path="phase", value="lost")
    actions = [_win("desktop"), call("play_game", **exploration)]

    def script(messages, tools):
        return reply("", actions.pop(0)) if actions else reply("结束")

    agent.model.script = script
    result = asyncio.run(agent.run(PROMPT))
    trial = agent.execution["starter_walk"]
    assert [row["status"] for row in result.diagnostics["starter_walk"]] == ["baseline"]
    assert len(agent.ctx.state["choice_previews"]) == 1 and len(agent.ctx.state["playtests"]) == 2
    assert [item["key"] for item in trial["replay"]["inputs"]] == [
        "#start", "ArrowRight", "ArrowRight", "ArrowUp", "ArrowLeft"]
    assert starter_regression.replay_issue(agent.ctx, trial["original"], trial["replay"])
    assert result.status != "completed"


def test_consecutive_real_patches_recheck_both_guards_then_require_current_qa(services, tmp_path):
    initial = tmp_path / "original"
    prepare(initial)
    trials = json.loads(EVIDENCE.with_suffix(".json").read_text("utf8"))["trials"]
    versions = [(initial / CONTROLLER).read_text("utf8"), *controllers()]
    for version, trial in zip(versions[1:3], trials, strict=True):
        assert hashlib.sha256(version.encode()).hexdigest() == trial["controller_sha256"]
    exploration = scenario("desktop", "RRUL", reset=False).model_dump(exclude_defaults=True)
    exploration["steps"][-1]["expect"] = dict(area="ending", path="phase", value="lost")
    responses = [reply("", call("play_game", **exploration))]
    for before, after in zip(versions, versions[1:]):
        responses.append(reply("", call("edit_file", path=CONTROLLER, edits=[dict(old=before, new=after)])))
    responses.extend([reply("", call("engine_validate"), call("engine_run"), _win("desktop"), _win("mobile")),
                      reply("现在交付"), reply("", call("play_game", **exploration)), reply("本版已复走。")])

    def script(messages, tools):
        index = len(service.model.requests) - 1
        if index in (1, 2, 3):
            assert repair_inputs(messages, tools) == dict(rounds=list(range(1, index)), can_edit=True)
        if index in (2, 3, 4, 6):
            text = messages[-1]["content"]
            assert {2: "双箱回归", 3: "第 23 步还有 7 点", 4: "解谜回归已通过",
                    6: "缺少当前版本原死局的桌面复走"}[index] in text
            assert "edit_file" in {tool["function"]["name"] for tool in tools}
        return responses[index]

    service = services(script)
    project = service.storage.create_project("连续纠错", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    prepare(service.storage.game_dir(pid))

    async def execute():
        team = Team(service)
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low", knowledge_enabled=False,
                         game_wiki_enabled=False, generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task, = run["tasks"]
    assert run["status"] == task["status"] == "completed", run["error"]
    assert task["termination_reason"] == "verified_delivery"
    assert len(service.model.requests) == len(responses)
    walk = task["diagnostics"]["starter_walk"]
    pushes = task["diagnostics"]["starter_push"]
    assert [row["status"] for row in walk] == ["baseline", "preserved", "early_loss", "preserved"]
    assert [row["status"] for row in pushes] == ["failed", "passed", "passed"]
    assert pushes[0]["failures"] == [dict(case="joint", field="phase", expected="lost", actual="playing")]
    assert [row["revision"] for row in pushes] == [row["revision"] for row in walk[1:]]
    assert [row["revision"] for row in pushes[:2]] == [trial["final_revision"] for trial in trials]
    assert {row["id"] for row in walk}.isdisjoint(row["id"] for row in task["playtests"])
    assert len(task["playtests"]) == 4
    proof = collect(run, service.storage, pid, initial)
    assert proof["qa"] and proof["discovered"] == proof["replayed"] == ["RRUL"]
    assert proof["final_revision"] == pushes[-1]["revision"]
    trace = proof["repair_trace"]
    assert trace["termination"] == "verified_delivery" and trace["edit_steps"] == [2, 3, 4]
    assert trace["walk"] == walk and trace["push"] == pushes
    assert [row["after_step"] for row in trace["walk"]] == [1, 2, 3, 4]
