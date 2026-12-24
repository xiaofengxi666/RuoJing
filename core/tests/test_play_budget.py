"""Final-version scheduling under the existing 12-page limit and phased ledger."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.delivery import current_delivery
from ruojing.playtesting import PlayScenario
from ruojing.runtime import paired_play, play_repair, requirement_rules, verification_finish
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.team import Team
from ruojing.runtime.verification_next import plan_verification
from ruojing.tools.playtest import available_playtest_pages, used_playtest_pages
from test_paired_play import KEYED, make_service, maker, timed_game, write_game
from test_requirement_rules import BASE, PRESS, RHYTHM
from test_rule_evidence import report, trial


def with_input_checks(row):
    for check in row["checks"]:
        row["steps"][check["step"]]["check"] = check
        if check["area"] == "controls":
            row["screenshots"][0]["step_index"] = check["step"]
    return row


@pytest.fixture
def budgeted(maker, trial, tmp_path, monkeypatch):
    _, run, task = trial
    ctx = maker.ctx
    ctx.run_id = run["id"]
    ctx.state.update(acceptance=run["acceptance"], game_production=run["game_production"],
                     file_changes=[dict(path="src/main.js")], playtests={}, engine_checks=task["engine_checks"])
    ctx.services.storage.revision = "current"
    ctx.services.storage.game_revision = lambda *a, **kw: ctx.services.storage.revision
    ctx.token_budget = RunTokenBudget(tmp_path, 200000, verification_reserve=.2, repair_reserve=.15)
    ctx.active_call_key = None
    maker._maker_request_estimate = lambda tools: ctx.token_budget.request_estimate(ctx.budget_phase, 18000, None)
    maker._verification_checkpoint = lambda trigger: False
    maker.dispatches = []
    maker.records = [with_input_checks(r) for r in task["playtests"]]
    maker.late = False

    async def smoke(*args):
        return True

    async def dispatch(agent, revision, name, args, *, retry=False):
        route = PlayScenario.model_validate(args)
        row = with_input_checks(report(route, dict(ctx.state, id=ctx.run_id)))
        row["browser_runs"] = 1 + int(route.timed_capture())
        identity = "fresh_" + str(len(maker.dispatches))
        row.update(id=identity, revision=revision)
        if agent.late:
            row["capture_trial"]["input_timing"][-1]["late_ms"] = 151
        maker.dispatches.append((route, retry))
        agent.execution.setdefault("free_attempts", []).append(identity)
        ctx.state["used_playtest_pages"] = used_playtest_pages(ctx.state) + row["browser_runs"]
        ctx.state["playtests"][identity] = row
        return SimpleNamespace(images=[])

    monkeypatch.setattr(paired_play, "_input", lambda *_: timed_game(None).encode())
    monkeypatch.setattr(paired_play, "smoke", smoke)
    monkeypatch.setattr(paired_play, "_call", dispatch)
    return maker


def keep(agent, *indices):
    for index in indices:
        row = agent.records[index]
        agent.ctx.state["playtests"][row["id"]] = row


def assist(agent, phase, **opts):
    agent.ctx.budget_phase = phase
    return asyncio.run(paired_play.assist(agent, **opts))


@pytest.mark.parametrize("edit", [True, False])
def test_build_keeps_one_fresh_pair_with_both_window_checks(budgeted, edit):
    a = budgeted
    assert assist(a, "build")
    assert [route.name for route, _ in a.dispatches] == [p["name"] for p in a.records[:2]]
    plan = a.result.diagnostics["play_budget"]
    assert (plan["available"], plan["fresh"], plan["needed"]) == (8, 8, 4)
    assert plan["tokens"]["available"] == 130000
    if edit:
        a.ctx.services.storage.revision = "edited"
    assert not assist(a, "build")
    assert assist(a, "verify")
    assert not assist(a, "verify")
    assert len(a.dispatches) == (6 if edit else 4)
    assert used_playtest_pages(a.ctx.state) == (12 if edit else 8)
    assert a.result.diagnostics["play_budget"]["needed"] == 0
    assert a.result.diagnostics["play_budget"]["tokens"]["available"] == 170000
    earlier = a.result.diagnostics["play_budget_history"]
    assert earlier[0] == plan
    if edit:
        assert earlier[-1]["needed"] == 8 and earlier[-1]["revision"] == "edited"


@pytest.mark.parametrize("left", [1, 2, 3, 4])
def test_verification_uses_last_pages_for_missing_windows_only(budgeted, left):
    a = budgeted
    keep(a, 0, 1)
    a.ctx.state["used_playtest_pages"] = 12 - left
    assert assist(a, "verify") == (left >= 2)
    assert [r.name for r, _ in a.dispatches] == [r["name"] for r in a.records[2:2 + left // 2]]
    assert not assist(a, "verify")
    assert used_playtest_pages(a.ctx.state) == 12 - left % 2
    tools = [dict(function=dict(name=n)) for n in a._call_scope()]
    hint = asyncio.run(plan_verification(a, tools))
    info = a.result.diagnostics["verification_next"]
    if left < 4:
        assert info["action"] == "unavailable" and "无法执行" in hint and "mobile" in hint
        assert info["pages_needed"] == 4 - left // 2 * 2
    else:
        assert info["action"] == "submit"


@pytest.mark.parametrize("fault", ["late", "late_again", "failed", "retired", "forged"])
def test_retry_only_instrumentation_once_and_keep_the_play_contract(budgeted, fault, monkeypatch):
    a = budgeted
    keep(a, 0, 1, 2, 3)
    row = a.records[-1]
    if fault.startswith("late"):
        row["capture_trial"]["input_timing"][-1]["late_ms"] = 150
        a.late = fault == "late_again"
    elif fault == "failed":
        row["ok"] = False
        row["checks"][-1].update(passed=False, actual=2)
    elif fault == "retired":
        a.ctx.state["retired_playtests"] = [row["id"]]
    else:
        def invalid(*args):
            raise ValueError("lost screenshot")
        monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", invalid)
    assert assist(a, "verify") == (fault not in {"failed", "forged"})
    assert not assist(a, "verify")
    if fault in {"failed", "forged"}:
        assert not a.dispatches
    else:
        (played, retry), = a.dispatches
        assert played.model_dump() == row["scenario"] and retry == fault.startswith("late")
        assert a.result.diagnostics["play_budget"]["needed"] == (2 if a.late else 0)


def test_manual_exploration_cannot_displace_final_rules_but_matching_evidence_counts(budgeted):
    a, ctx = budgeted, budgeted.ctx
    ctx.active_call_key = "4:0"
    route = PlayScenario.model_validate(a.records[2]["scenario"])
    extra = route.model_copy(update=dict(seed=99))
    assert available_playtest_pages(ctx, {}, "current", scenario=extra) == 4
    ctx.state["used_playtest_pages"] = 4
    assert available_playtest_pages(ctx, {}, "current", scenario=extra) == 0
    assert available_playtest_pages(ctx, {}, "current") == 0
    ctx.budget_phase = "verify"
    keep(a, 0, 1)
    assert available_playtest_pages(ctx, {}, "current", scenario=extra) == 4
    assert available_playtest_pages(ctx, {}, "changed", scenario=extra) == 0
    ctx.state["used_playtest_pages"] = 10
    assert available_playtest_pages(ctx, {}, "current", scenario=route) == 2
    assert available_playtest_pages(ctx, {}, "current", scenario=extra) == 0
    ctx.active_call_key = "choice-preview:mind-balance:trial"
    assert available_playtest_pages(ctx, {}, "current", scenario=route) == 0
    ctx.active_call_key = "free:original-failure"
    assert available_playtest_pages(ctx, {}, "current", scenario=extra) == 2


@pytest.mark.parametrize("reason", ["tokens", "raw", "price"])
def test_tight_build_enters_read_only_verification_before_optional_work(budgeted, reason):
    a = budgeted
    budget = a.ctx.token_budget
    raw, charge = (502000, 10) if reason == "raw" else (115000, 115000) if reason == "tokens" else (0, 0)
    budget.data.update(cost_weighted=reason != "tokens", reference_price=dict(input=1, currency="CNY"),
                       entries=[dict(phase="build", status="completed", prompt_tokens=raw,
                                     completion_tokens=0, charged_tokens=charge)])
    price = dict(input=8, output=10, currency="CNY") if reason == "price" else None
    a._maker_request_estimate = lambda tools: budget.request_estimate("build", 18000, price)
    transitions = []
    a._advance_budget_phase = lambda: transitions.append("verify") or True
    before = deepcopy(budget.data)
    assert assist(a, "build")
    assert transitions == ["verify"] and not a.dispatches and before == budget.data
    estimate = a.result.diagnostics["play_budget"]["tokens"]
    assert not estimate["fits"]
    if reason == "raw":
        assert estimate["raw_available"] == 18000 and estimate["available"] > 18000
    if reason == "price":
        assert estimate["estimated"] == 18000 * 8 + 256 * 10


def test_small_output_cap_and_unsettled_work_share_the_phase_balance(budgeted):
    budget = budgeted.ctx.token_budget
    budget.data["entries"] = [dict(status="inflight", phase="build", prompt_tokens=9000, completion_tokens=1000)]
    assert budget.phase_balance("build")["available"] == 120000
    assert not budget.request_estimate("build", 119920, None)["fits"]
    assert budget.request_estimate("build", 119920, None, max_tokens=80)["fits"]
    assert not budget.request_estimate("build", 1, None, max_tokens=0)["fits"]


def test_frozen_candidate_supplements_required_routes_only(budgeted):
    a = budgeted
    keep(a, 0, 1)
    a.execution.update(candidate_revision="current", route_delivery_requested=True)
    candidate = dict(revision="current", contract_hash="changed", status="checking")
    a.result.diagnostics.update(candidates=[candidate])
    assert not assist(a, "build", submission=True)
    candidate["contract_hash"] = contract_hash(a.ctx.state["acceptance"])
    assert not assist(a, "build")
    assert assist(a, "build", submission=True)
    assert [r.name for r, _ in a.dispatches] == [p["name"] for p in a.records[2:]]
    assert not assist(a, "build", submission=True)


@pytest.mark.parametrize("constrained", [False, True])
def test_skip_discretionary_strategy_when_the_maker_request_wont_fit(budgeted, monkeypatch, constrained):
    from test_turn_requirements import DEADLINE, ROUND_GAME

    a = budgeted
    state = a.ctx.state
    state.update(prompt=DEADLINE, remix_route=dict(kind="original"))
    state["acceptance"].update(goal=DEADLINE, scope="game")
    requirement_rules.freeze(state)
    monkeypatch.setattr(paired_play, "_input", lambda *_: ROUND_GAME.encode())
    if constrained:
        a.ctx.token_budget.data["baseline"] = dict(prompt_tokens=155000)
    assert assist(a, "verify")
    assert len(a.dispatches) == (4 if constrained else 6)
    assert [r.name.split("-")[0] for r, _ in a.dispatches[:4]] == ["一局与重开"] * 2 + ["未达胜利分数"] * 2
    assert a.result.diagnostics["play_budget"]["needed"] == 0
    assert a.result.diagnostics["play_budget"]["tokens"]["fits"] != constrained


@pytest.mark.parametrize("case", ["late", "late_again", "failed", "one_page", "time", "manual"])
def test_repaired_route_retries_only_a_measurement_with_room_for_both_pages(budgeted, monkeypatch, case):
    from ruojing.runtime import free_delivery

    a, ctx = budgeted, budgeted.ctx
    ctx.budget_phase = "repair"
    a._tool_specs = lambda: []
    a._present_tools = lambda tools: None
    keep(a, 0, 1)
    if case != "manual":
        keep(a, 2)
    failed = dict(deepcopy(a.records[-1]), id="origin", revision="old", ok=False)
    failed["checks"][-1].update(passed=False, actual=2)
    ctx.state["playtests"]["origin"] = failed
    route = dict(id="origin", scenario=play_repair._key(failed), device=failed["device"])
    repair = dict(routes=[route], revision="old", run_id=ctx.run_id, contract=failed["contract_hash"], replays=[])
    a.result.diagnostics["play_repair"] = repair
    if case == "one_page":
        ctx.state["used_playtest_pages"] = 9

    async def dispatch(agent, revision, name, args, *, retry=False):
        assert args == failed["scenario"]
        agent.late = case != "failed" and (not retry or case in {"late_again", "manual"})
        result = await paired_play._call(agent, revision, name, args, retry=retry)
        if case == "failed":
            record = ctx.state["playtests"]["fresh_0"]
            record["ok"] = False
            record["checks"][-1].update(passed=False, actual=2)
        if case == "time":
            agent._elapsed = lambda: agent.max_task_seconds - 1
        return result

    monkeypatch.setattr(free_delivery, "smoke", paired_play.smoke)
    monkeypatch.setattr(free_delivery, "_call", dispatch)
    asyncio.run(play_repair.assist_repair(a))
    asyncio.run(play_repair.assist_repair(a))
    expected = [False, True] if case in {"late", "late_again", "manual"} else [False]
    assert [retry for _, retry in a.dispatches] == expected
    replay, = repair["replays"]
    assert replay["status"] == {"late": "passed", "failed": "failed"}.get(case, "unverified")
    if case == "late":
        assert replay["evidence"] == ["fresh_1"]
    if case == "manual":
        # A later manual receipt on the identical route may use the last two pages.
        assert used_playtest_pages(ctx.state) == 10
        keep(a, 3)
        asyncio.run(play_repair.assist_repair(a))
        assert replay["status"] == "passed" and replay["evidence"] == [a.records[3]["id"]]
        assert len(a.dispatches) == 2
    assert used_playtest_pages(ctx.state) <= 12


@pytest.mark.parametrize("fault", ["none", "old_replay", "lost_original", "lost_current", "other_seed",
                                   "wrong_contract", "unknown", "inflight", "steering"])
def test_repair_offer_revalidates_original_and_current_reports(budgeted, tmp_path, fault):
    a, ctx = budgeted, budgeted.ctx
    ctx.budget_phase = "repair"
    ctx.task_id = "maker"
    ctx.services.storage.game_dir = lambda pid: tmp_path
    a._scope = SimpleNamespace(scoped_maker=False)
    keep(a, 0, 1, 2, 3)
    failed = dict(deepcopy(a.records[-1]), id="origin", revision="old", ok=False)
    failed["checks"][-1].update(passed=False, actual=2)
    ctx.state["playtests"]["origin"] = failed
    route = dict(id="origin", scenario=play_repair._key(failed), device=failed["device"])
    repair = dict(routes=[route], revision="old", run_id=ctx.run_id, contract=failed["contract_hash"],
                  replays=[dict(revision="current", status="passed")])
    a.result.diagnostics["play_repair"] = repair
    if fault == "old_replay":
        repair["replays"][0]["revision"] = "old"
    if fault == "lost_original":
        del ctx.state["playtests"]["origin"]
    if fault == "lost_current":
        del ctx.state["playtests"][a.records[0]["id"]]
    if fault == "other_seed":
        failed["scenario"]["seed"] += 1
        route["scenario"] = play_repair._key(failed)
    if fault == "wrong_contract":
        repair["contract"] = "wrong"
    if fault in {"unknown", "inflight"}:
        ctx.token_budget.data["entries"].append(dict(status=fault, prompt_tokens=100, completion_tokens=50))
    if fault == "steering":
        a.steering = True
    assert asyncio.run(verification_finish.offer_finish(a)) == (fault == "none")
    assert not asyncio.run(verification_finish.offer_finish(a))
    assert "candidates" not in a.result.diagnostics


def run_game(service, goal, limit):
    project = service.storage.create_project("最终版预算", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")

    async def play():
        team = Team(service)
        run = team.start(project["id"], goal, mode="agent", quality="high", creation_stage="deliver",
                         max_run_tokens=limit, game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        return run

    return asyncio.run(play())


def test_browser_submitted_after_edit_gets_fresh_mandatory_checks(services):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            source = timed_game(None).replace("phase='playing';",
                "phase='playing'; setTimeout(() => { phase='done'; lamp.textContent='再来'; },4000);")
            return reply("", *write_game(source))
        if len(turns) == 2:
            assert "换版后双端必测共需 8 页" in str(messages)
            return reply("", call("edit_file", path="style.css", edits=[dict(old="24px", new="25px")]),
                         call("play_game", name="额外查看", device="desktop",
                              steps=[dict(action="inspect", label="查看", capture=True)]))
        assert "本次未试玩" in str(messages)
        return reply("请核对最终版本。")

    service = make_service(services, script)
    run = run_game(service, BASE + RHYTHM, 200000)
    task, = run["tasks"]
    diag = task["diagnostics"]
    assert run["status"] == "completed", (run.get("error"), task.get("error"), diag.get("paired_play"))
    assert len(turns) == 3 and current_delivery(service.storage, run["project_id"])["accepted"]
    assert sum(r["browser_runs"] for r in task["playtests"]) == 12
    candidate, = diag["candidates"]
    assert diag["play_budget"]["phase"] == "submission"
    assert [r["revision"] == candidate["revision"] for r in task["playtests"]] == [False] * 2 + [True] * 4
    assert len(candidate["evidence"]) == 4 and candidate["delivery_eligible"]


@pytest.mark.parametrize("mode", ["ok", "still_broken", "tool_call"])
def test_browser_repair_handoff_charged_to_verification_after_exact_replay(services, monkeypatch, mode):
    turns = []

    def cost(messages, tools, **kw):
        if not tools:
            return 19000
        edited = any(c["function"]["name"] == "edit_file" for m in messages for c in m.get("tool_calls") or ())
        return 21000 if edited else 1000

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", cost)

    def script(messages, tools):
        turns.append(tools)
        if len(turns) == 1:
            first = reply("", *write_game(KEYED.replace("++lights===2", "(lights+=2)===2")))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        if len(turns) == 2:
            assert "原路线出现状态偏差" in str(messages)
            new = "(lights+=3)===2" if mode == "still_broken" else "++lights===2"
            return reply("", call("edit_file", path="src/main.js", edits=[dict(old="(lights+=2)===2", new=new)]))
        assert not tools and "简短交稿" in messages[-1]["content"] and "原失败路线" in messages[-1]["content"]
        if mode == "tool_call":
            return reply("已完成", call("write_file", path="src/main.js", content="wrong"))
        return reply("已修复计分并复验。")

    service = make_service(services, script)
    run = run_game(service, BASE + PRESS, 100000)
    task, = run["tasks"]
    diag = task["diagnostics"]
    assert run["status"] == ("completed" if mode == "ok" else "incomplete"), task.get("error")
    replay, = diag["play_repair"]["replays"]
    assert run["token_budget"]["phase_used"]["repair"] == 15
    if mode == "still_broken":
        assert replay["status"] == "failed" and len(turns) == 2
        assert "verification_finish" not in diag and run["status"] == "incomplete"
        return
    assert replay["status"] == "passed" and len(turns) == 3, (task.get("error"), diag)
    assert diag["verification_finish"]["from_phase"] == "repair"
    assert run["token_budget"]["phase_used"]["verify"] == 15
    assert service.storage.read_game_file(run["project_id"], "src/main.js") == KEYED
    if mode == "ok":
        assert run["status"] == "completed" and current_delivery(service.storage, run["project_id"])["accepted"]
        assert diag["candidates"][-1]["revision"] == replay["revision"]
    else:
        assert task["termination_reason"] == "verification_finish" and not diag.get("candidates")
