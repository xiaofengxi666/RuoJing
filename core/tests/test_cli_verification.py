"""Protocol fixtures finish without playing. Only RuoJing can supply the missing evidence."""
import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from ruojing.delivery import current_delivery
from ruojing.runtime.cli_tools import CliToolCalls
from ruojing.runtime.rollout import SessionJournal, rollout_dir
from ruojing.runtime.team import Team
from test_claude_code_runtime import fake_claude
from test_codex_runtime import fake_codex_server
from test_paired_play import KEYED
from test_requirement_rules import BASE, ORDINARY, PRESS


@pytest.mark.parametrize("runtime,fault", [
    ("codex", None), ("claude_code", None), ("codex", "reset"), ("claude_code", "tuning"),
])
def test_cli_completion_gets_real_web_checks(services, monkeypatch, fake_codex_server, fake_claude, runtime, fault):
    monkeypatch.setenv("PYTHONUTF8", "1")
    monkeypatch.setattr("ruojing.runtime.codex_agent.codex_app_server_command", lambda: fake_codex_server)
    monkeypatch.setattr("ruojing.runtime.claude_code.claude_code_command", lambda *_: fake_claude)
    service = services(lambda *_: pytest.fail("unexpected model request"))
    service.settings.update(dict(agent=dict(max_run_tokens=0)))
    project = service.storage.create_project("规则验收", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]

    before_finish = CliToolCalls._before_finish

    async def finish_with_candidate(agent):
        # Stand in for the CLI's file edits after the original scaffold is installed.
        game = service.storage.game_dir(pid)
        source = KEYED if fault != "reset" else KEYED.replace("lights=0; phase='playing';", "phase='playing';")
        (game / "src/main.js").write_text(source, encoding="utf8")
        (game / "style.css").write_text("button{padding:24px;margin:25px}", encoding="utf8")
        if fault != "tuning":
            parameters = [dict(id=k, name=k, min=1, max=8, value=2, step=1) for k in ("goal", "size", "gap", "glow")]
            (game / "tuning.json").write_text(json.dumps(dict(version=1, parameters=parameters)), encoding="utf8")
        await before_finish(agent)

    monkeypatch.setattr(CliToolCalls, "_before_finish", finish_with_candidate)

    async def run_task():
        team = Team(service)
        run = team.start(pid, BASE + PRESS, mode="agent", creation_stage="deliver", quality="low",
                         runtime=runtime, knowledge_enabled=False, game_wiki_enabled=False,
                         generation_options=dict(image=False, model3d=False))
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_task())
    task, = run["tasks"]
    assert run["game_production"].get("play_rules"), run.get("error")
    assert not run["game_production"].get("autonomous")
    assert task["status"] == "completed", run.get("error")
    assert all(task["engine_checks"][k]["ok"] for k in ("validate", "run"))
    rows = {r["id"]: r["status"] for r in task["qa"]["acceptance_results"]}
    journal = SessionJournal.existing(next(rollout_dir(service.storage, pid, run["id"]).glob("*.jsonl")))
    checks = [event["data"]["call"]["name"] for event in journal.events if event["type"] == "tool.completed"
              and event["data"]["key"].startswith("rule_check:")]
    assert checks == ["engine_validate", "engine_run"] + ["play_game"] * (1 if fault == "reset" else 2)
    assert task["steps"] == 1 + len(checks)
    if fault == "reset":
        assert rows["rule_main_desktop"] == "failed" and rows["rule_main_mobile"] == "unverified"
        assert task["playtests"][0]["checks"][-1]["actual"] == 2
        assert "实际 2" in task["qa"]["summary"] and "预期 equals 0" in task["qa"]["summary"]
    else:
        assert rows["rule_main_desktop"] == rows["rule_main_mobile"] == "passed"
        assert all(r["screenshots"] and r["report_sha"] for r in task["playtests"])
    if fault == "tuning":
        assert rows["production_tuning"] == "failed"
    assert run["status"] == ("incomplete" if fault else "completed"), run.get("error")
    assert current_delivery(service.storage, pid)["accepted"] is (fault is None)
    if not fault:
        saved = service.storage.find_run(run["id"], include_events=False)
        altered = deepcopy(saved)
        if runtime == "codex":
            altered["tasks"][0]["experience"]["evidence"].pop()
        else:
            altered["retired_playtests"] = [task["playtests"][-1]["id"]]
        monkeypatch.setattr(service.storage, "find_run", lambda *a, **kw: altered)
        assert not current_delivery(service.storage, pid)["accepted"]


@pytest.mark.parametrize("goal", [ORDINARY, BASE, BASE + PRESS + "不要自动试玩。"])
def test_external_session_never_assumes_a_control_convention_or_partial_rule(goal):
    from ruojing.runtime import agent_delivery, requirement_rules

    run = dict(mode="agent", prompt=goal, creation_stage="deliver", remix_route=dict(kind="original"),
               game_production=dict(gates=[]))
    run["acceptance"] = agent_delivery.game_contract(dict(engine="web", source="created"), run)
    requirement_rules.freeze(run, explicit_only=True)
    assert "play_rules" not in run["game_production"]


@pytest.mark.parametrize("reason", ["steps", "pages", "scope", "ask", "steering", "superseded", "scaffold",
                                    "changed", "failed", "missing", "reused"])
def test_cli_verification_stops_without_spending_past_permissions_or_using_stale_proof(monkeypatch, reason):
    from ruojing.runtime import agent_delivery, cli_verification, requirement_rules, rule_evidence
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT
    from test_rule_evidence import report

    project = dict(engine="web", source="created", initial_scaffold_revision="initial")
    state = dict(mode="agent", id="run", prompt=BASE + PRESS, creation_stage="deliver",
                 agent_game_gate=True, single_agent=True, remix_route=dict(kind="original"),
                 game_production=dict(gates=[]), playtests={}, engine_checks={})
    state["acceptance"] = agent_delivery.game_contract(project, state)
    requirement_rules.freeze(state, explicit_only=True)
    rule = requirement_rules.active(state)
    routes = rule_evidence.required_routes(rule, ["desktop", "mobile"])["main"]
    revision = "initial" if reason == "scaffold" else "current"
    storage = SimpleNamespace(game_revision=lambda *a, **kw: revision)
    ctx = SimpleNamespace(state=state, project=project, role="agent", subagent_id=None, check_baselines=None,
                          run_id="run", project_id="p", session_id="session", services=SimpleNamespace(storage=storage),
                          tool_ceiling=None, verification_revision=None, steering=None, check_pause=lambda: None)
    calls = []

    async def invoke(key, session, cid, name, args):
        nonlocal revision
        calls.append(name)
        if name.startswith("engine_"):
            state["engine_checks"][name[7:]] = dict(ok=reason != "failed", revision=revision)
        if reason == "changed":
            revision = "new"
        return True, SimpleNamespace(uncertain=False)

    allowed = {"engine_validate", "engine_run", "play_game"}
    agent = SimpleNamespace(ctx=ctx, allowed_tools=allowed, _tool_calls=0, _tool_limit=10,
                            _run_cli_tool=invoke, _stop_tool_called=False, _recovery_error=None)
    monkeypatch.setattr(cli_verification, "evaluate", lambda *a: SimpleNamespace(
        action="ask" if reason == "ask" else "allow"))
    monkeypatch.setattr("ruojing.tools.playtest.verify_playtest_files", lambda store, pid, row: row)
    if reason == "steps":
        agent._tool_limit = 0
    elif reason == "scope":
        allowed.remove("play_game")
    elif reason == "steering":
        ctx.steering = lambda: [dict(status="queued")]
    elif reason == "superseded":
        state["acceptance"]["goal"] += "更改规则"
    elif reason in {"pages", "reused"}:
        state["engine_checks"] = {k: dict(ok=True, revision="current") for k in ("validate", "run")}
        if reason == "pages":
            state["used_playtest_pages"] = PLAYTEST_PAGE_LIMIT
        else:
            state["playtests"] = {r.name: report(r, state) for r in routes}
    asyncio.run(cli_verification.verify_web_rules(agent))
    expected = {"changed": ["engine_validate"], "failed": ["engine_validate"],
                "missing": ["engine_validate", "engine_run", "play_game"]}
    assert calls == expected.get(reason, [])
