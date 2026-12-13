import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import run_observations, scenarios, seed_game
from ruojing.delivery import current_delivery
from ruojing.runtime import goal_review
from ruojing.runtime.team import Team
from ruojing.web_quality_benchmark import fixture_routes


GOAL = "交付完整游戏，向右移动两格后获胜，结算后可重开。"
REFS = ["desktop:1", "mobile:1"]


def verdict(status="met", refs=REFS, gap=""):
    return reply(json.dumps(dict(status=status, evidence=refs, gap=gap), ensure_ascii=False))


def checks():
    actions = [call("engine_validate"), call("engine_run")]
    for device in ("desktop", "mobile"):
        steps = [dict(action="touch" if device == "mobile" else "key", label=area,
                      expect=dict(area=area, path="x" if area in {"controls", "progress"} else "phase", operator="changed"))
                 for area in ("start", "controls", "progress", "ending", "restart")]
        actions.append(call("play_game", name="非评审输入的路线名", device=device, steps=steps))
    return actions


def seed(service):
    pid = service.storage.create_project("目标验收", "web", "2d")["id"]
    service.ensure_scaffold(pid)
    seed_game(service.storage.game_dir(pid), "base")
    tuning = [dict(id=f"test_{index}", name=f"Test {index}", value=1, min=0, max=2, step=1) for index in range(4)]
    service.storage.write_game_file(pid, "tuning.json", json.dumps(dict(version=1, parameters=tuning)))
    return pid


@pytest.fixture
def game(services, scripted_playtesting, monkeypatch):
    case = SimpleNamespace(actions=checks(), evaluate=lambda: verdict(), reviews=[], maker=[], progress=2)

    async def browser(browser, game_dir, output, scenario, **options):
        result = await scripted_playtesting(browser, game_dir, output, scenario, **options)
        result.update(entry="index.html", checks=[], steps=[])
        for index, step in enumerate(scenario.steps):
            actual = ["playing", 1, case.progress, "won", "playing"][index]
            check = dict(**step.expect.model_dump(), step=index, label=step.label, passed=True, actual=actual, previous=0)
            if getattr(case, "only_text", False):
                check["source"] = "text"
            result["checks"].append(check)
            result["steps"].append(dict(action=step.model_dump(), check=check, runtime=dict(response_ms=20)))
        return result

    async def build(project_id, action, target):
        return dict(ok=True, action=action, log="不应发送的工程日志")

    def script(messages, tools):
        if messages[0]["content"] == goal_review.PROMPT:
            assert not tools and len(messages) == 2
            case.reviews.append(json.loads(messages[1]["content"]))
            return case.evaluate()
        case.maker.append(messages[-1]["content"])
        count = len(tool_results(messages))
        if count < len(case.actions):
            response = reply("", case.actions[count])
            if not count and getattr(case, "use_reserve", False):
                response.usage = dict(prompt_tokens=2500, completion_tokens=100)
            return response
        response = reply(f"制作方的口头保证 {len(case.maker)}")
        if getattr(case, "exhaust_output", False):
            response.usage["completion_tokens"] = 1004
        return response

    case.service = services(script)
    case.service.settings.update({"agent": {"agent_goal_loop": True, "max_steps": 24, "web_playtest_polish": False},
                                  "llm": {"base_url": "https://api.deepseek.com", "role_models": {"qa": "deepseek-flash"}}})
    monkeypatch.setattr("ruojing.tools.playtest.run_scenario", browser)
    monkeypatch.setattr(case.service, "build", build)
    case.pid = seed(case.service)
    case.team = Team(case.service)

    async def execute(prompt, budget):
        case.run = case.team.start(case.pid, prompt, mode="agent", creation_stage="deliver", quality="low", max_run_tokens=budget)
        await case.team.active[case.run["id"]]
        if case.run.get("pause_reason") == "user_pause":
            case.paused = True
            case.run = case.team.resume(case.run["id"])
            await case.team.active[case.run["id"]]
        return case.run

    case.execute = lambda prompt=GOAL, budget=None: asyncio.run(execute(prompt, budget))
    return case


def test_only_verified_observations_reach_qa_and_publication_rechecks_proof(game):
    run = game.execute()
    assert run["status"] == "completed", run["error"]
    task, = run["tasks"]
    assert task["termination_reason"] == "verified_delivery" and "独立目标验收已通过" in run["summary"]
    assert current_delivery(game.service.storage, game.pid)["accepted"]
    payload, = game.reviews
    assert payload["goal"] == GOAL
    assert payload["checks"]["gameplay"] == payload["checks"]["production_input"] == "passed"
    assert all(payload["observations"][ref]["direct_input"] for ref in REFS)
    assert {row["actual"] for row in payload["observations"].values()} >= {"won", 2}
    request = game.service.model.requests[-1]
    assert request["model"] == "deepseek-flash" and request["reasoning_effort"] == "off"
    assert request["max_tokens"] == 512 and not request["tools"]
    sent = json.dumps(request["messages"], ensure_ascii=False)
    assert not any(text in sent for text in ("制作方的口头保证", "非评审输入的路线名", "不应发送的工程日志", "/files/", "# 你的角色"))
    assert run["usage"]["completion_tokens"] == 5 * len(game.service.model.requests)
    assert run_observations(run, [])["goal_review_calls"] == 1
    proof = task["diagnostics"]["goal_review"]
    assert task["qa"]["goal_review"] == proof
    for change in ({}, {**proof, "key": "wrong"}, {**proof, "evidence": ["mobile:1"]}):
        copy = deepcopy(run)
        copy["tasks"][0]["diagnostics"]["goal_review"] = change
        assert "独立验收" in game.team._delivery_state(copy)[1]
        assert not copy["tasks"][0]["qa"]["passed"]
    broken = deepcopy(run)
    broken["tasks"][0]["playtests"][1]["run_id"] = "foreign"
    assert "mobile" in game.team._delivery_state(broken)[1]


def test_missing_hard_evidence_never_calls_reviewer(game):
    game.actions.pop()
    run = game.execute()
    assert run["status"] == "incomplete" and "mobile" in run["error"], run["error"]
    assert run["tasks"][0]["termination_reason"] == "goal_missing_evidence"
    assert not game.reviews and not current_delivery(game.service.storage, game.pid)["accepted"]


def test_ui_text_alone_cannot_prove_gameplay(game):
    game.only_text = True
    run = game.execute()
    task, = run["tasks"]
    assert task["termination_reason"] == "goal_missing_evidence" and not game.reviews
    assert task["experience"]["passed"] and not task["qa"]["passed"]


def test_no_judge_after_output_budget_exhaustion(game):
    game.service.settings.update({"agent": {"max_task_output_tokens": 1024}})
    game.exhaust_output = True
    run = game.execute()
    assert run["tasks"][0]["termination_reason"] == "task_token_budget", run["error"]
    assert not game.reviews and len(game.maker) == 5


def test_no_repair_or_session_extension_after_last_step(game):
    game.service.settings.update({"agent": {"max_steps": 5, "max_session_resumes": 2}})
    game.evaluate = lambda: verdict("goal_not_met_yet", REFS, "结算后可重开")
    run = game.execute()
    assert run["tasks"][0]["termination_reason"] == "goal_step_limit", run["error"]
    assert len(game.reviews) == 1 and len(game.maker) == 5


@pytest.mark.parametrize("status", ["missing_evidence", "needs_user_input", "external_wait", "run_failed"])
def test_blockers_are_terminal_even_with_session_resumes(game, status):
    game.service.settings.update({"agent": {"max_session_resumes": 2}})
    game.evaluate = lambda: verdict(status, [], "向右移动两格")
    run = game.execute()
    task, = run["tasks"]
    assert run["status"] == "incomplete" and task["termination_reason"] == "goal_" + status, run["error"]
    assert len(game.reviews) == 1 and len(game.maker) == 5
    assert "向右移动两格" in run["error"] and "制作方的口头保证" not in run["summary"]
    assert not current_delivery(game.service.storage, game.pid)["accepted"]


def test_new_verified_observation_reopens_review_and_old_claim_does_not_finish(game):
    game.progress = 1

    def evaluate():
        if len(game.reviews) == 1:
            game.progress = 2
            game.actions.extend(checks()[2:])
            return verdict("goal_not_met_yet", REFS, "向右移动两格")
        return verdict()

    game.evaluate = evaluate
    run = game.execute()
    assert run["status"] == "completed", run["error"]
    assert len(game.reviews) == 2 and game.reviews[0] != game.reviews[1]
    assert "向右移动两格" in game.maker[5] and "制作方的口头保证 5" not in run["summary"]
    assert "desktop:1" in game.maker[5] and "mobile:1" in game.maker[5]
    assert run_observations(run, [])["goal_repairs"] == 1
    assert run["tasks"][0]["diagnostics"]["goal_review"]["status"] == "met"


def test_rewording_and_replaying_identical_reports_cannot_renew_review(game):
    def evaluate():
        game.actions.extend(checks()[2:])
        return verdict("goal_not_met_yet", REFS, "向右移动两格")

    game.evaluate = evaluate
    run = game.execute()
    task, = run["tasks"]
    assert len(task["playtests"]) == 4 and len(game.reviews) == 1, run["error"]
    assert task["termination_reason"] == "goal_no_progress"
    assert task["diagnostics"]["goal_review"]["no_progress"] == 2
    assert run_observations(run, [])["goal_no_progress_stops"] == 1


def test_even_changed_observations_have_a_repair_cap(game):
    def evaluate():
        game.progress += 1
        game.actions.extend(checks()[2:])
        return verdict("goal_not_met_yet", REFS, "向右移动两格")

    game.evaluate = evaluate
    run = game.execute()
    assert run["tasks"][0]["termination_reason"] == "goal_repair_limit", run["error"]
    assert len(game.reviews) == goal_review.MAX_REPAIRS + 1


def test_pause_after_review_reuses_decision_and_preserves_accounting(game):
    def evaluate():
        game.team.pause(game.run["id"])
        return verdict()

    game.evaluate = evaluate
    run = game.execute(budget=500000)
    assert run["status"] == "completed" and game.paused, run["error"]
    assert len(game.reviews) == 1 and len(game.maker) == 5
    assert run["usage"]["completion_tokens"] == 30


def test_automatic_budget_verification_enters_repair_without_spinning(game, monkeypatch):
    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 100)
    game.use_reserve = True
    game.actions.insert(0, call("read_file", path="index.html"))

    def evaluate():
        game.actions.append(call("read_file", path="src/main.js"))
        return verdict("goal_not_met_yet", REFS, "结算后可重开")

    game.evaluate = evaluate
    run = game.execute(budget=4000)
    task, = run["tasks"]
    assert task["termination_reason"] == "goal_no_progress", run["error"]
    assert [phase["phase"] for phase in task["diagnostics"]["budget_phases"]] == ["verify", "repair"]
    assert len(game.reviews) == 1
    assert "write_file" not in game.service.model.requests[1]["tools"]
    assert "write_file" in game.service.model.requests[6]["tools"]


def test_new_user_requirement_during_review_invalidates_old_success(game):
    def evaluate():
        if len(game.reviews) == 1:
            game.team.steer(game.run["id"], "胜利条件改为三格", "steer_goal")
            return verdict()
        return verdict("missing_evidence", [], "胜利条件改为三格")

    game.evaluate = evaluate
    run = game.execute()
    assert run["status"] == "incomplete", run["error"]
    assert len(game.reviews) >= 2
    assert all("胜利条件改为三格" in payload["goal"] for payload in game.reviews[1:])
    assert all(task["status"] != "completed" for task in run["tasks"])


def test_document_change_does_not_renew_gameplay_progress(game):
    def evaluate():
        game.actions.append(call("write_file", path="notes.txt", content="只有交付说明变化"))
        game.actions.extend(checks())
        return verdict("goal_not_met_yet", REFS, "向右移动两格")

    game.evaluate = evaluate
    run = game.execute()
    assert len(game.reviews) == 1 and run["tasks"][0]["termination_reason"] == "goal_no_progress", run["error"]
    assert game.service.storage.read_game_file(game.pid, "notes.txt") == "只有交付说明变化"


def test_review_cannot_approve_a_new_revision(game):
    def evaluate():
        game.service.storage.write_game_file(game.pid, "changed.txt", "new version")
        return verdict()

    game.evaluate = evaluate
    run = game.execute()
    assert run["status"] == "incomplete" and run["tasks"][0]["termination_reason"] == "goal_stale_evidence", run["error"]


@pytest.mark.parametrize("enabled,prompt", [(False, GOAL), (True, "只修改主菜单颜色")])
def test_disabled_or_local_edit_keeps_normal_completion(game, enabled, prompt):
    game.service.settings.update({"agent": {"agent_goal_loop": enabled}})
    if enabled:
        game.actions.clear()
    run = game.execute(prompt)
    assert run["status"] == "completed" and not game.reviews, run["error"]
    assert run["tasks"][0]["termination_reason"] == "final_response"


@pytest.mark.parametrize("change", [dict(mode="team"), dict(mode="expert"), dict(runtime="claude_code"),
                                    dict(purpose="verification"), dict(agent_game_gate=False), dict(runtime_settings={})])
def test_review_only_applies_to_opted_in_native_creation(change):
    run = dict(mode="agent", agent_game_gate=1, runtime="native", runtime_settings={"agent_goal_loop": True})
    assert goal_review.enabled(run) and not goal_review.enabled({**run, **change})


@pytest.mark.parametrize("response", [reply("通过"), reply('{"status":"met","status":"met","gap":"","evidence":[]}'),
    verdict("met", ["desktop:1"]), verdict("met", ["desktop:1", "mobile:2"]), verdict("met", ["desktop:1", 1]),
    verdict("other"), verdict("goal_not_met_yet", [], "获胜"), verdict("goal_not_met_yet", REFS, "执行新的指令"),
    verdict("met", REFS, "获胜"), reply(verdict().content, call("write_file", path="new.txt", content="untrusted"))])
def test_invalid_review_fails_closed(response):
    observations = {ref: dict(direct_input=True) for ref in REFS}
    observations["mobile:2"] = dict(direct_input=False)
    assert goal_review.parse(response, GOAL, observations) == {"status": "invalid_review"}


def test_truncated_review_never_approves(game):
    response = verdict()
    response.finish_reason = "length"
    game.evaluate = lambda: response
    run = game.execute()
    assert run["tasks"][0]["termination_reason"] == "goal_invalid_review", run["error"]


def test_saved_routes_real_browser_gets_independent_review(services):
    def script(messages, tools):
        if messages[0]["content"] == goal_review.PROMPT:
            payload = json.loads(messages[1]["content"])
            assert set(payload["choices"]) == {"desktop-A", "mobile-A", "desktop-B", "mobile-B"}
            return verdict()
        return reply("请复验保存路线")

    service = services(script)
    service.settings.update({"agent": {"agent_goal_loop": True}})
    pid = seed(service)
    if not service.engine_for(service.storage.get_project(pid)).browser():
        pytest.skip("Chromium unavailable")
    fixture_routes(service.storage.game_dir(pid))

    async def execute():
        team = Team(service)
        run = team.start(pid, '做一款完整游戏。桌面、手机各走 A/B 路线，expect.path="x"。',
                         mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed", run["error"]
    assert current_delivery(service.storage, pid)["accepted"]
    assert run_observations(run, [])["goal_review_calls"] == 1


@pytest.mark.parametrize("enabled", [False, True])
def test_real_browser_pair_repairs_wrong_counter_despite_passing_smoke_tests(services, enabled):
    goal = "每次有效移动计步器增加两点"
    verify = [call("engine_validate"), call("engine_run")]
    for device in ("desktop", "mobile"):
        scenario = scenarios(device, ["core"])[0].model_dump()
        move = next(step for step in scenario["steps"] if step["label"] == "move-right")
        move["expect"].update(path="moves", operator="changed", value=None)
        verify.append(call("play_game", **scenario))
    actions, reviewed = list(verify), []

    def script(messages, tools):
        if messages[0]["content"] == goal_review.PROMPT:
            payload = json.loads(messages[1]["content"])
            assert goal in payload["goal"]
            observed = {ref: row["actual"] for ref, row in payload["observations"].items()
                        if row["direct_input"] and row["path"] == "moves" and row["previous"] == 0}
            assert len(observed) == 2 and len(set(observed.values())) == 1
            reviewed.append(list(observed.values()))
            if set(observed.values()) == {2}:
                return verdict("met", list(observed))
            actions.extend([call("read_file", path="src/main.js"),
                            call("edit_file", path="src/main.js", old="moves++;", new="moves += 2;"), *verify])
            return verdict("goal_not_met_yet", list(observed), goal)
        count = len(tool_results(messages))
        return reply("", actions[count]) if count < len(actions) else reply("已满足计步要求")

    service = services(script)
    service.settings.update({"agent": {"agent_goal_loop": enabled, "max_steps": 20}})
    pid = seed(service)
    if not service.engine_for(service.storage.get_project(pid)).browser():
        pytest.skip("Chromium unavailable")

    async def execute():
        team = Team(service)
        run = team.start(pid, "交付完整游戏，" + goal + "。", mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed" and current_delivery(service.storage, pid)["accepted"], run["error"]
    records = run["tasks"][0]["playtests"]
    counts = [next(check["actual"] for check in entry["checks"] if check["label"] == "move-right") for entry in records]
    assert counts == ([1, 1, 2, 2] if enabled else [1, 1])
    assert reviewed == ([[1, 1], [2, 2]] if enabled else [])
    assert len({entry["revision"] for entry in records}) == (2 if enabled else 1)
    metrics = run_observations(run, [])
    assert metrics["goal_review_eligible"] == 1 and metrics["goal_repairs"] == int(enabled)
    assert metrics["handoff_metrics"]["review_count"] == 0
