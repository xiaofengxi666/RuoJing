"""Declared walkthroughs run through real play_game tools and the ordinary delivery gate."""
import asyncio
import hashlib
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply
from ruojing.delivery import current_delivery
from ruojing.playtesting import planned_captures
from ruojing.runtime import paired_play
from ruojing.runtime.paired_play import Walk
from test_free_delivery import GAME, run_game


def plan():
    return dict(steps=[
        dict(mark="start", label="开始", key="Enter", touch="#go", value="playing"),
        dict(mark="core", label="点灯", key="Space", touch="#go", path="lights", value=1),
        dict(mark="peak", label="再点", key="Space", touch="#go", path="lights", value=2),
        dict(mark="ending", label="结算", value="done"),
        dict(mark="restart", label="重开", key="KeyR", touch="#go", value="playing"),
    ])


KEYED = GAME + """
window.addEventListener("keydown", e => {
  if (["Enter", "Space", "KeyR"].includes(e.code)) { e.preventDefault(); lamp.click(); }
});
"""


def make_service(services, script):
    service = services(script)
    service.settings.update(dict(llm=dict(model="deepseek-flash", vision_model="", max_tokens=65536),
                                 agent=dict(budget_cost_weighted=False)))
    return service


def write_game(src=KEYED):
    return [call("write_file", path="src/main.js", content=src),
            call("write_file", path="style.css", content="button{margin:25px;padding:24px}")]


def write_plan(data):
    return call("write_file", path="playthrough.json", content=json.dumps(data, ensure_ascii=False))


def desktop(**overrides):
    route = Walk.model_validate(plan()).routes(["desktop"])[0][0]
    steps = [s.model_dump(exclude_none=True) for s in route.steps]
    for step in steps:
        if step["action"] == "key":
            step["selector"] = "#go"
    steps[1].update(overrides)
    return call("play_game", name="实际点灯", device="desktop", seed=73, steps=steps)


@pytest.mark.parametrize("mode", ["plan", "key", "verify"])
def test_one_walk_plays_both_devices_before_the_next_request(services, mode):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            first = reply("", *write_game(), *([write_plan(plan())] if mode != "key" else []))
            if mode == "verify":
                first.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return first
        if mode == "key" and len(turns) == 2:
            return reply("", desktop())
        return reply("已核对两端。")

    service = make_service(services, script)
    if mode == "plan":
        service.settings.update(dict(llm=dict(model="gpt-4o-mini")))
    run = run_game(service, max_run_tokens=100000) if mode == "verify" else run_game(service)
    task, = run["tasks"]
    log = task["diagnostics"].get("paired_play")
    assert run["status"] == "completed", (run.get("error"), task.get("error"), log, task["diagnostics"])
    assert current_delivery(service.storage, run["project_id"])["accepted"]
    assert len(turns) == (3 if mode == "key" else 2)
    assert "路线断言通过" in str(turns[-1])
    if mode == "plan":
        assert "data:image/" in str(turns[-1])
    assert [r["device"] for r in log] == (["mobile"] if mode == "key" else ["desktop", "mobile"])
    assert all(r["status"] == "passed" for r in log)
    assert len(task["playtests"]) == 2
    first, second = task["playtests"]
    assert first["revision"] == second["revision"] == log[0]["revision"]
    assert first["contract_hash"] == second["contract_hash"] == log[0]["contract"]
    assert first["scenario"]["seed"] == second["scenario"]["seed"] == (73 if mode == "key" else 123)
    assert set(first["input_actions"]) == {"key"} and set(second["input_actions"]) == {"touch"}
    assert len(first["checks"]) == len(second["checks"]) == 5
    if mode == "verify":
        assert task["diagnostics"]["budget_phases"][0]["phase"] == "verify"


def timed_plan():
    data = plan()
    data["hit_window_ms"] = [700, 1300]
    for i, t in enumerate([0, 1000, 3000]):
        data["steps"][i]["at_ms"] = t
    return data


def test_declared_hit_limit_generates_negative_steps_without_changing_the_route():
    plan = Walk.model_validate(timed_plan())
    (keyboard, phone), (early, touch) = plan.routes(["desktop", "mobile"])
    assert [s.at_ms for s in keyboard.steps] == [0, 1000, 3000, None, None]
    assert [s.key for s in early.steps] == ["Enter", "Space", "Space", "Space"]
    assert [s.selector for s in touch.steps] == ["#go"] * 4
    assert keyboard.seed == phone.seed == early.seed == touch.seed
    for route in (early, touch):
        assert [s.at_ms for s in route.steps] == [0, 420, 940, 1150]
        assert [s.expect.value for s in route.steps[1:]] == [0, 1, 1]
        assert not any(s.burst or s.capture for s in route.steps)
        assert planned_captures(route.steps) == {3}
        assert {s.expect.area for s in route.steps} == {"feedback"}


@pytest.mark.parametrize("bad", ["missing", "order", "window", "points", "early", "hold", "string", "unknown"])
def test_ambiguous_plan_does_not_dispatch(bad):
    data = timed_plan()
    if bad == "missing":
        del data["steps"][2]["touch"]
    elif bad == "order":
        data["steps"].reverse()
    elif bad == "window":
        data["hit_window_ms"] = [1000, 1100]
    elif bad == "points":
        data["steps"][1]["value"] = 5
    elif bad == "early":
        data["steps"][1]["at_ms"] = 150
    elif bad == "hold":
        data["steps"][1]["duration_ms"] = 500
    elif bad == "string":
        data["hit_window_ms"][0] = "700"
    else:
        data["eval"] = "no"
    with pytest.raises(ValueError):
        Walk.model_validate(data).routes(["desktop", "mobile"])


def timed_game(fault):
    logic = """
  else {
    const elapsed = performance.now() - started;
    const beat = Math.floor(elapsed / 2000), offset = elapsed % 2000;
    if (offset >= 700 && offset <= 1300 && beat !== last) {
      last = beat;
      if (++lights===2) phase='done';
    }
  }
"""
    if fault == "early":
        logic = logic.replace("offset >= 700 && ", "")
    if fault in {"repeat", "repair"}:
        logic = logic.replace(" && beat !== last", "")
    return ("let started, last;\n" + KEYED.replace("lights=0; phase=", "started=performance.now(); last=-1; lights=0; phase=")
            .replace("else if (++lights===2) phase='done';", logic))


@pytest.mark.parametrize("fault", [None, "early", "repeat", "repair"])
def test_real_timed_controls_and_fault_handoff(services, fault):
    turns = []

    def script(messages, tools):
        turns.append(messages)
        if len(turns) == 1:
            result = reply("", *write_game(timed_game(fault)), write_plan(timed_plan()))
            result.usage = dict(prompt_tokens=4800, completion_tokens=60100)
            return result
        if fault == "repair" and len(turns) == 2:
            return reply("", call("edit_file", path="src/main.js",
                                  edits=[dict(old="offset <= 1300)", new="offset <= 1300 && beat !== last)")]))
        return reply("已核对试玩记录。")

    service = make_service(services, script)
    run = run_game(service, max_run_tokens=100000)
    task, = run["tasks"]
    log = task["diagnostics"].get("paired_play", [])
    assert [p["status"] for p in log[:2]] == ["passed", "passed"], (log, task.get("error"))
    assert all(p["page_cost"] == 2 for p in log if p.get("evidence_id"))
    if not fault:
        assert [p["device"] for p in log] == ["desktop", "mobile"] * 2
        assert all(p["status"] == "passed" for p in log), log
        assert all(p["capture_trial"]["aligned"] for p in task["playtests"])
        assert run["status"] == "completed" and current_delivery(service.storage, run["project_id"])["accepted"]
        return
    assert log[2]["status"] == "failed", log
    failed = next(p for p in task["playtests"] if p["id"] == log[2]["evidence_id"])
    assert log[2]["pages"] == failed.get("browser_runs", 1)
    missed = next(c for c in failed["checks"] if not c["passed"])
    assert (missed["step"], missed["actual"], missed["value"]) == ((1, 1, 0) if fault == "early" else (3, 2, 1))
    repair = task["diagnostics"]["play_repair"]
    assert [r["id"] for r in repair["routes"]] == [failed["id"]]
    assert "原路线出现状态偏差" in str(turns[1])
    if fault != "repair":
        assert len(log) == 3 and run["status"] == "incomplete"
        return
    replay, = repair["replays"]
    assert replay["status"] == "passed"
    fixed = [p for p in task["playtests"] if p["revision"] == replay["revision"]]
    assert fixed[0]["scenario"] == failed["scenario"] and fixed[0]["ok"]
    assert [p["device"] for p in fixed[1:]] == ["desktop", "mobile"]
    assert sum(p.get("browser_runs", 1) for p in task["playtests"]) <= 12
    assert run["status"] == "completed", (log, run.get("error"), task.get("error"))
    assert current_delivery(service.storage, run["project_id"])["accepted"]


def keyboard_report(**changes):
    scenario = json.loads(desktop(**changes).arguments)
    checks = [dict(s["expect"], passed=True, step=i, previous=0, actual=s["expect"]["value"])
              for i, s in enumerate(scenario["steps"])]
    return dict(device="desktop", ok=True, input_actions=["key"], scenario=scenario,
                steps=[dict(index=1, action=scenario["steps"][1], check=checks[1])],
                checks=checks, screenshots=[dict(step_index=1)])


@pytest.mark.parametrize("overrides", [
    dict(selector=""), dict(selector=".go"), dict(selector="#go,#next"), dict(hold=["KeyA"]),
    dict(action="click"), dict(end_x=83, end_y=40), dict(burst=True), dict(x=111),
])
def test_touch_route_requires_explicit_unambiguous_button_controls(overrides):
    assert paired_play.touch_route(keyboard_report()).steps[1].action == "touch"
    assert paired_play.touch_route(keyboard_report(**overrides)) is None


def test_touch_route_requires_actual_keyboard_input_and_full_evidence():
    valid = keyboard_report()
    for change in (dict(input_actions=[]), dict(checks=valid["checks"][:-1]),
                   dict(screenshots=[]), dict(ok=False), dict(steps=[])):
        assert not paired_play.touch_route(dict(valid, **change))


@pytest.fixture
def maker(monkeypatch):
    storage = SimpleNamespace(revision="v1")
    storage.game_revision = lambda pid, verify_content: storage.revision
    state = dict(single_agent=True, agent_game_gate=True, game_production=dict(autonomous=True),
                 acceptance=dict(web_coverage=dict(devices=["desktop", "mobile"])),
                 file_changes=[dict(path="playthrough.json"), dict(path="index.html")])
    ctx = SimpleNamespace(state=state, run_id="run", subagent_id=None, verification_revision=None,
                          project_id="pid", project=dict(engine="web"), check_baselines=None, budget_phase="build",
                          services=SimpleNamespace(storage=storage, redact=str), budget_stage_id=None,
                          tool_ceiling=None, emit=lambda *args: None)
    agent = SimpleNamespace(ctx=ctx, execution=dict(step=2), result=SimpleNamespace(diagnostics={}),
                            free_creation=True, goal_loop=False, jobs=None, max_task_seconds=120, max_steps=8,
                            _history=[], _elapsed=lambda: 1, _checkpoint=lambda: None, steering=False,
                            _call_scope=lambda: {"read_file", "engine_validate", "engine_run", "play_game"})
    agent._has_steering = lambda interrupt_only: agent.steering
    monkeypatch.setattr(paired_play, "_input", lambda *_: json.dumps(timed_plan()).encode())
    monkeypatch.setattr(paired_play, "evaluate", lambda *_: SimpleNamespace(action="allow"))
    return agent


@pytest.mark.parametrize("guard", [
    "permission", "scope", "steering", "baseline", "subagent", "custom", "candidate",
    "time", "pages", "starter", "missing_report", "script_changed", "invalid_plan",
])
def test_stops_before_engine_or_browser_when_not_authorized_or_not_ready(guard, maker, monkeypatch):
    ctx = maker.ctx
    if guard == "permission":
        monkeypatch.setattr(paired_play, "evaluate", lambda *_: SimpleNamespace(action="ask"))
    elif guard == "scope":
        maker._call_scope = lambda: {"engine_validate", "engine_run", "play_game"}
    elif guard == "steering":
        maker.steering = True
    elif guard == "baseline":
        ctx.check_baselines = True
    elif guard == "subagent":
        ctx.subagent_id = "other"
    elif guard == "custom":
        ctx.budget_stage_id = "stage"
    elif guard == "candidate":
        maker.execution["candidate_revision"] = "v1"
    elif guard == "time":
        maker.max_task_seconds = 1
    elif guard == "pages":
        ctx.state["used_playtest_pages"] = 11
    elif guard == "starter":
        ctx.state["file_changes"][1]["path"] = "style.css"
    elif guard == "missing_report":
        monkeypatch.setattr(paired_play, "verified_attempts", lambda *_: ([], [], ["missing screenshot"]))
    elif guard == "script_changed":
        maker.execution["paired_builds"] = {hashlib.sha256(json.dumps(timed_plan()).encode()).hexdigest(): "v0"}
    else:
        monkeypatch.setattr(paired_play, "_input", lambda *_: b'{"steps":[]}')
    assert not asyncio.run(paired_play.assist(maker))
    if guard in {"time", "pages", "invalid_plan"}:
        item, = maker.result.diagnostics["paired_play"]
        assert item["status"] == ("invalid" if guard == "invalid_plan" else "budget")
    else:
        assert not maker.result.diagnostics


@pytest.mark.parametrize("change", ["steering", "version", "contract", "time", "engine"])
def test_rechecks_after_smoke_before_play(maker, monkeypatch, change):
    async def smoke(agent, revision):
        if change == "steering":
            maker.steering = True
        if change == "version":
            maker.ctx.services.storage.revision = "v2"
        if change == "contract":
            maker.ctx.state["acceptance"]["scope"] = "changed"
        if change == "time":
            maker.max_task_seconds = 1
        return change != "engine"

    monkeypatch.setattr(paired_play, "smoke", smoke)
    assert not asyncio.run(paired_play.assist(maker))
    assert not maker.execution.get("free_attempts")


@pytest.mark.parametrize("change", ["steering", "version", "contract"])
def test_stops_between_devices_when_inputs_change(maker, monkeypatch, change):
    async def smoke(*args):
        return True

    async def dispatch(agent, revision, tool, args):
        agent.execution.setdefault("free_attempts", []).append(args["device"])
        if change == "version":
            agent.ctx.services.storage.revision = "v2"
        elif change == "contract":
            agent.ctx.state["acceptance"]["scope"] = "changed"
        else:
            agent.steering = True
        return SimpleNamespace(images=[])

    monkeypatch.setattr(paired_play, "smoke", smoke)
    monkeypatch.setattr(paired_play, "_call", dispatch)
    assert asyncio.run(paired_play.assist(maker))
    assert maker.execution["free_attempts"] == ["desktop"]
    assert not maker.result.diagnostics


def test_optional_tests_leave_pages_for_a_new_pair(maker):
    maker.ctx.state["used_playtest_pages"] = 7
    main, probes = Walk.model_validate(timed_plan()).routes(["desktop", "mobile"])
    assert paired_play._affordable(maker, main[0], "v1", "c", 2, 0)
    assert not paired_play._affordable(maker, probes[0], "v1", "c", 2, 4)
    item, = maker.result.diagnostics["paired_play"]
    assert item["reserved"] == 4 and item["available"] == 5
    assert item["pages"] == 0 and item["page_cost"] == 2


@pytest.mark.parametrize("phase", ["input", "capture", "unaligned", "missing"])
def test_late_or_unmatched_timing_cannot_confirm_a_counterexample(phase):
    _, (probe,) = Walk.model_validate(timed_plan()).routes(["desktop"])
    timing = [dict(step=i, target_ms=s.at_ms, actual_ms=s.at_ms, late_ms=0) for i, s in enumerate(probe.steps)]
    report = dict(scenario=probe.model_dump(), input_timing=timing,
                  capture_trial=dict(aligned=True, input_timing=[dict(t) for t in timing]))
    assert paired_play._on_time(report)
    if phase == "missing":
        del report["input_timing"][1]
    elif phase == "unaligned":
        report["capture_trial"]["aligned"] = False
    else:
        trial = report if phase == "input" else report["capture_trial"]
        trial["input_timing"][-1].update(actual_ms=1300, late_ms=150)
    assert not paired_play._on_time(report)
