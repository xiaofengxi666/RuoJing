"""Exercise the Web verification hints separately from the delivery verdict."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from conftest import call, reply
from ruojing.acceptance import contract_hash
from ruojing.runtime.budget import RunTokenBudget
from ruojing.runtime.tool_scope import verification_scope
from ruojing.runtime.verification_next import plan_verification


@pytest.fixture
def maker(tmp_path, monkeypatch):
    contract = dict(scope="game", web_coverage=dict(devices=["desktop", "mobile"]))
    state = dict(acceptance=contract, single_agent=True, agent_game_gate=True, game_production=dict(autonomous=True),
                 engine_checks={k: dict(revision="now", ok=True) for k in ("validate", "run")}, playtests={})
    storage = SimpleNamespace(game_revision=Mock(return_value="now"))
    ctx = SimpleNamespace(state=state, services=SimpleNamespace(storage=storage), run_id="this", project_id="web",
                          project=dict(engine="web", initial_scaffold_revision="starter"), emit=Mock(),
                          budget_phase="verify", budget_stage_id=None, subagent_id=None, verification_revision=None,
                          token_budget=RunTokenBudget(tmp_path, 10000, verification_reserve=.2, repair_reserve=.15))
    # The browser test below exercises real files. Here only replace archive I/O.
    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", lambda storage, pid, row: row)
    return SimpleNamespace(ctx=ctx, execution=dict(step=2, budget_phase="verify"), _call=AsyncMock(),
                           result=SimpleNamespace(diagnostics={}), _has_steering=Mock(return_value=False))


def record(maker, device, **values):
    action = dict(action="touch" if device == "mobile" else "click", purpose="core")
    row = dict(id="evidence_" + device, device=device, name=device, run_id="this", ok=True, revision="now",
               contract_hash=contract_hash(maker.ctx.state["acceptance"]), input_actions=[action["action"]],
               scenario=dict(device=device, entry="index.html", steps=[action]), steps=[dict(action=action)],
               screenshots=[dict(step_index=0, file="frame.png")],
               checks=[dict(area=area, passed=True, operator="equals", actual=1, previous=0, step=0)
                       for area in ("start", "controls", "progress", "ending", "restart")])
    row.update(values)
    maker.ctx.state["playtests"][row["id"]] = row
    return row


TOOLS = ("engine_validate", "engine_run", "play_game", "review_playtest")


def plan(maker, tools=TOOLS):
    hint = asyncio.run(plan_verification(maker, [dict(function=dict(name=name)) for name in tools]))
    info = maker.result.diagnostics.get("verification_next")
    assert hint == (info and info["detail"])
    return info


@pytest.mark.parametrize("override", [
    dict(revision="old"), dict(run_id="another"), dict(contract_hash="other"),
    dict(evidence_scope="preview"), dict(capture_environment=dict(visual_setup=True)),
    dict(scenario=dict(entry="preview.html")), dict(scenario=dict(entry="index.html", standalone=True)),
])
def test_play_only_the_missing_device_and_ignore_ineligible_reports(maker, override):
    record(maker, "desktop")
    record(maker, "mobile", **override)
    info = plan(maker)
    assert info["action"] == "play_game" and info["devices"] == ["mobile"]
    assert "desktop" not in info["detail"]
    assert plan(maker)["available"] == 8500 and maker.ctx.emit.call_count == 1
    record(maker, "mobile")
    assert plan(maker)["action"] == "submit"
    assert maker.ctx.emit.call_count == 2
    maker.ctx.state["retired_playtests"] = ["evidence_desktop"]
    assert plan(maker)["devices"] == ["desktop"]
    maker._call.assert_not_awaited()


def test_engine_check_revisions_failures_and_hidden_tools(maker):
    checks = maker.ctx.state["engine_checks"]
    checks["run"].update(revision="old", ok=False)
    assert plan(maker)["action"] == "engine_run"
    checks["run"].update(revision="now", error_code="BROWSER_MISSING")
    assert plan(maker, ())["action"] == "unavailable"
    checks["run"]["error_code"] = "RUNTIME_CHECK_FAILED"
    assert plan(maker)["action"] == "failed"
    checks["run"]["ok"] = True
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT
    maker.ctx.state["playtests"] = {str(i): dict(id=str(i)) for i in range(PLAYTEST_PAGE_LIMIT)}
    scope = verification_scope(maker.execution, maker.ctx.state)
    assert "play_game" not in scope.tools
    info = plan(maker, scope.tools)
    notice = scope.notice([], hint=info["detail"])
    assert info["action"] == "unavailable" and "play_game" not in notice and "试玩页数已用完" in notice


def test_incomplete_or_failed_evidence_never_suggests_submitting(maker, monkeypatch):
    record(maker, "desktop")
    mobile = record(maker, "mobile")
    mobile["checks"].pop()
    assert plan(maker)["devices"] == ["mobile"]
    mobile.update(ok=False, errors=["试玩超时"], checks=[])
    retry = plan(maker)
    assert retry["action"] == "play_game" and "原路线" in retry["detail"]
    mobile["errors"] = ["runtime error"]
    assert plan(maker)["action"] == "failed"
    mobile = record(maker, "mobile", visual_review=dict(issues=[dict(severity="major")]))
    assert plan(maker)["action"] == "failed"
    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", Mock(side_effect=OSError("missing frame")))
    assert plan(maker)["action"] == "invalid"


def test_review_suggestion_reuses_only_eligible_frames_and_does_not_call_a_model(maker):
    policy = dict(gates=["visual"])
    maker.ctx.state["game_production"] = policy
    record(maker, "desktop", visual_review=dict(issues=[]))
    mobile = record(maker, "mobile")
    info = plan(maker)
    assert info["action"] == "review_playtest" and mobile["id"] in info["detail"]
    assert plan(maker, ["play_game"]) is None
    policy["auto_visual_review"] = True
    assert plan(maker) is None
    policy["auto_visual_review"] = False
    maker.execution["delivery_visual_attempts"] = [mobile["id"]]
    assert plan(maker) is None
    maker._call.assert_not_awaited()


def test_do_not_recommend_a_check_after_revision_contract_or_instruction_changes(maker, monkeypatch):
    assert plan(maker)
    maker.ctx.services.storage.game_revision.side_effect = ["now", "edited"]
    assert plan(maker) is None
    maker.ctx.services.storage.game_revision.side_effect = None
    maker._has_steering.side_effect = [False, True]
    assert plan(maker) is None
    maker._has_steering.side_effect = None
    record(maker, "desktop")

    def change_contract(storage, pid, row):
        maker.ctx.state["acceptance"]["goal"] = "new goal"
        return row

    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", change_contract)
    assert plan(maker) is None
    maker.ctx.services.storage.game_revision.return_value = "starter"
    assert plan(maker)["action"] == "scaffold"
    maker.ctx.verification_revision = "starter"
    assert plan(maker) is None
    maker._call.assert_not_awaited()


def test_weighted_balance_reserves_both_raw_and_weighted_allowances(maker):
    budget = maker.ctx.token_budget
    budget.data.update(cost_weighted=True, entries=[
        dict(status="inflight", phase="verify", prompt_tokens=200, completion_tokens=100, charged_tokens=400),
        dict(status="completed", phase="repair", prompt_tokens=300, completion_tokens=200, charged_tokens=750),
        dict(status="completed", phase="build", prompt_tokens=2000, completion_tokens=200, charged_tokens=1000),
    ])
    info = plan(maker)
    assert info["weighted"] and info["available"] == 10000 - 400 - 1000 - 1500
    assert info["raw_available"] == 40000 - 300 - 2200 - 6000
    assert "31,500" in maker.ctx.emit.call_args.args[1]["message"]


@pytest.mark.parametrize("case", [
    "fresh", "same_step", "following_step", "handoff", "no_policy", "contract", "revision", "bad_check", "played",
    "steer", "failures", "length_retry", "candidate_recheck", "mind_drafting", "mind_draft_done", "verification_finish",
])
def test_first_play_focus_needs_a_current_plan_without_interrupted_work(maker, case):
    from ruojing.runtime.verification_next import first_play_focus

    maker.ctx.state["game_production"]["free_creation"] = case != "no_policy"
    diagnostics = maker.result.diagnostics
    diagnostics["budget_phases"] = [dict(phase="verify", step=2 if case == "handoff" else 1)]
    assert plan(maker)["action"] == "play_game"
    if case in ("same_step", "following_step"):
        diagnostics["first_play_focus"] = dict(step=2 if case == "same_step" else 1, tools=["play_game"])
    elif case == "revision":
        maker.ctx.services.storage.game_revision.return_value = "changed"
    elif case == "contract":
        maker.ctx.state["acceptance"]["goal"] = "changed"
    elif case == "played":
        record(maker, "desktop")
    elif case == "steer":
        maker._has_steering.return_value = True
    elif case == "bad_check":
        maker.ctx.state["engine_checks"]["run"].update(ok=False, error_code="BROWSER_MISSING")
    elif case not in {"fresh", "handoff", "no_policy"}:
        maker.execution[case] = True
    assert first_play_focus(maker) == ("play_game" if case in {"fresh", "same_step"} else None)
    maker._call.assert_not_awaited()


def test_read_only_verification_updates_hints_after_real_browser_input(services):
    from test_free_delivery import GAME, route, run_game

    hints = []

    def script(messages, tools):
        if not hints:
            hints.append("")
            first = reply("", call("write_file", path="src/main.js", content=GAME),
                          call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
            first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        assert "write_file" not in {t["function"]["name"] for t in tools}
        hints.append([m["content"] for m in messages if m["role"] == "user" and "本轮仅验证" in m["content"]])
        if len(hints) == 2:
            return reply("", route("desktop"))
        if len(hints) == 3:
            return reply("", route("mobile"))
        return reply("已验证双端玩法。")

    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    run = run_game(service, max_run_tokens=100000, generation_options=dict(image=False, model3d=False))
    task, = run["tasks"]
    assert len(hints) >= 3, (hints, run.get("error"), task.get("error"))
    assert len(hints[1]) == 1 and "desktop、mobile" in hints[1][0]
    assert len(hints[2]) == 1 and "补测 mobile" in hints[2][0] and "desktop" not in hints[2][0]
    assert run["status"] == "completed", (run.get("error"), hints)
    assert run["token_budget"]["phase_used"]["repair"] == 0
    assert {p["device"] for p in task["playtests"] if p["ok"]} == {"desktop", "mobile"}
    assert [c["tool"] for c in task["diagnostics"]["free_checks"]] == ["engine_validate", "engine_run"]
