"""Scope and evidence checks for targeted Web changes use the same plan at both stages."""
from copy import deepcopy

import pytest

from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.maker_scope import increment_contract, revised_acceptance, select_plan
from ruojing.runtime.review_findings import Findings
from ruojing.runtime.target_evidence import target_report


CASES = [
    ("只把首页按钮「开始」改为「出发」，其他别动。", "button", [], ["desktop", "mobile"]),
    ("新增一个可玩的双人合作关卡。", "coop", [], ["desktop"]),
    ("让玩家在落地后立刻可以再次起跳。", "landing_jump", [], ["desktop"]),
    ("确认手机端结算页在小屏也能重开。", "restart", [], ["mobile"]),
    ("让低配手机保持稳定帧率，保留现有玩法。", "performance", ["gameplay"], ["mobile"]),
    ("优化胜利动画，保留一键重开。", "victory_animation", ["restart"], ["desktop"]),
]


def plan_for(prompt, stage="refine"):
    project = dict(engine="web", dimension="2d", source="created")
    run = dict(mode="agent", runtime="native", production_route="engine", harness_id="default",
               creation_stage=stage, prompt=prompt)
    assert not game_contract(project, run)
    return select_plan(project, run)


def route(device="desktop", *, width=360):
    return dict(device=device, entry="index.html", initial=dict(viewport=dict(width=width),
                state=dict(phase="menu", moves=0, score=0)), id="pt_route", ok=True,
                input_actions=[], scenario=dict(seed=7, steps=[]), steps=[], checks=[], screenshots=[dict(step_index=-1)])


def press(report, area, path, previous, actual, state, *, key="Space"):
    index = len(report["steps"])
    action = dict(action="key", key=key) if report["device"] == "desktop" else dict(action="touch")
    check = dict(area=area, source="state", path=path, passed=True, operator="equals",
                 previous=previous, actual=actual, value=actual)
    report["steps"].append(dict(index=index, action=action, check=check, observation=dict(state=state)))
    report["scenario"]["steps"].append(action)
    report["input_actions"].append(action["action"])
    report["checks"].append(dict(step=index, **check))
    report["screenshots"].append(dict(step_index=index))
    return report["steps"][-1]


def matches(plan, report, *, findings=None):
    return target_report(plan, report["device"], [report], findings=findings) is report


@pytest.mark.parametrize("prompt,goal,preserve,devices", CASES)
def test_stage_parity_and_irrelevant_opening(prompt, goal, preserve, devices):
    plan = plan_for(prompt)
    assert plan == plan_for(prompt, "deliver")
    assert plan["goals"] == [goal] and plan["preserve"] == preserve
    assert plan["devices"] == increment_contract(plan, prompt)["web_coverage"]["devices"] == devices
    report = route(devices[0])
    press(report, "start", "phase", "menu", "playing", dict(phase="playing", moves=0))
    assert not matches(plan, report)


def test_preservation_survives_steering_and_quoted_text_is_ignored():
    prompt = "修改标题「重开」为「起跳」，保留一键重开。"
    plan = plan_for(prompt)
    assert plan["scope"] == "edit" and not plan["goals"] and plan["preserve"] == ["restart"]
    assert plan["label"] == "起跳"
    run = dict(prompt=prompt, maker_plan=plan, steering=[dict(seq=1, text="再核对手机端结算页重开")])
    contract = revised_acceptance(run, 1)
    assert run["maker_plan"]["from_ending"] and run["maker_plan"]["preserve"] == ["restart"]
    assert "restart" in contract["criteria"][2]["procedure"]
    assert "restart" not in plan_for("修改标题「重开」为「起跳」。")["goals"]


def test_a_recheck_does_not_authorize_more_source_changes():
    prompt = CASES[0][0]
    run = dict(prompt=prompt, maker_plan=plan_for(prompt),
               steering=[dict(seq=1, text="再核对手机端能否开局，确认修改已经生效。")])
    revised_acceptance(run, 1)
    assert run["maker_plan"]["replace_only"] == "开始"
    run["steering"].append(dict(seq=2, text="请再调整按钮颜色。"))
    revised_acceptance(run, 2)
    assert not run["maker_plan"]["replace_only"]


def test_short_rename_still_needs_the_button_and_its_result():
    prompt = "只修改按钮「开始」为「出发」，其他别动。"
    plan = plan_for(prompt, "deliver")
    assert plan == plan_for(prompt) == plan_for(CASES[0][0])
    assert not matches(plan, route())


@pytest.mark.parametrize("prompt", ["只读检查，不修改", "只改游戏文案，不要运行", "分析游戏首页布局，不修改工程"])
def test_read_only_and_no_play_requests_do_not_start_a_full_delivery(prompt):
    assert plan_for(prompt, "deliver") is None


def test_device_in_preservation_clause_is_not_dropped():
    assert plan_for("优化胜利动画，保留手机端重开。")["devices"] == ["mobile"]


def test_mobile_width_without_other_changes_stays_a_local_edit():
    prompt = "请把手机端按钮最小宽度从64px调整到68px，保留桌面布局。"
    plan = plan_for(prompt, "deliver")
    assert plan == plan_for(prompt) and plan["devices"] == ["mobile"]
    assert plan["scope"] == "edit" and plan["goals"] == ["button_width"]
    assert plan["constraints"] == ["保留桌面布局"]
    report = route("mobile")
    control = dict(visible=True, tag="button", min_width="64px")
    report["initial"]["controls"] = [control]
    assert not matches(plan, report)
    control["min_width"] = "68px"
    assert matches(plan, report)


def test_restart_needs_ending_touch_reset_and_correct_viewport():
    plan = plan_for(CASES[3][0])
    report = route("mobile")
    press(report, "restart", "moves", 0, 0, dict(phase="playing", moves=0))
    assert not matches(plan, report)
    press(report, "ending", "phase", "playing", "won", dict(phase="won", moves=4))
    action = press(report, "restart", "phase", "won", "playing", dict(phase="playing", moves=4))
    assert not matches(plan, report)
    action["observation"]["state"]["moves"] = 0
    assert matches(plan, report)
    assert not matches(plan, dict(report, screenshots=report["screenshots"][:-1]))
    for field, value in (("input_actions", []), ("standalone", True), ("evidence_scope", "choice_preview")):
        assert not matches(plan, {**report, field: value})
    action["blocked_input"] = dict(reason="遮挡")
    assert not matches(plan, report)
    action.pop("blocked_input")
    report["initial"]["viewport"]["width"] = 390
    assert not matches(plan, report)


def test_victory_needs_both_animation_and_preserved_restart():
    plan = plan_for(CASES[5][0])
    report = route()
    press(report, "ending", "phase", "playing", "won", dict(phase="won", moves=4))
    report.update(burst=dict(step_index=0))
    report["screenshots"].append(dict(step_index=0, sequence=[{}] * 4))
    assert not matches(plan, report)
    press(report, "restart", "phase", "won", "playing", dict(phase="playing", moves=0))
    assert not matches(plan, report)
    report["screenshots"][-2]["sequence"] = [dict(sha256=str(n)) for n in range(4)]
    assert matches(plan, report)
    report["burst"]["step_index"] = 1
    assert not matches(plan, report)


def test_restarting_a_loss_cannot_prove_the_victory_overlay_is_clear():
    plan = plan_for(CASES[5][0])
    animation = route()
    press(animation, "ending", "phase", "playing", "won", dict(phase="won", moves=4))
    animation.update(burst=dict(step_index=0))
    animation["screenshots"][-1]["sequence"] = [dict(sha256=str(n)) for n in range(4)]
    replay = route()
    replay["id"] = "pt_replay"
    press(replay, "ending", "phase", "playing", "lost", dict(phase="lost", moves=6))
    press(replay, "restart", "phase", "lost", "playing", dict(phase="playing", moves=0))
    assert not target_report(plan, "desktop", [animation, replay])
    replay["steps"][0]["observation"]["state"]["phase"] = "won"
    replay["steps"][0]["check"].update(actual="won", value="won")
    replay["steps"][1]["check"]["previous"] = "won"
    assert target_report(plan, "desktop", [animation, replay]) is animation


def test_restart_checks_the_playing_counter_even_when_the_menu_has_none():
    plan = plan_for(CASES[3][0])
    report = route("mobile")
    del report["initial"]["state"]["moves"]
    press(report, "start", "phase", "menu", "playing", dict(phase="playing", moves=0))
    press(report, "ending", "phase", "playing", "won", dict(phase="won", moves=3))
    restart = press(report, "restart", "phase", "won", "playing", dict(phase="playing", moves=3))
    assert not matches(plan, report)
    restart["observation"]["state"]["moves"] = 0
    assert matches(plan, report)


def test_restart_uses_an_explicit_start_and_preserves_a_measured_failure():
    plan = plan_for(CASES[3][0])
    report = route("mobile")
    # The first observed play step already advanced the counter.
    press(report, "controls", "moves", 0, 1, dict(phase="playing", moves=1))
    press(report, "ending", "phase", "playing", "won", dict(phase="won", moves=3))
    action = press(report, "restart", "phase", "won", "playing", dict(phase="playing", moves=0))
    assert matches(plan, report)
    later = deepcopy(report)
    later["id"] = "pt_later"
    action["observation"]["state"]["moves"] = 3
    findings = Findings()
    assert not target_report(plan, "mobile", [report, later], findings=findings)
    item, = findings.ordered()
    assert item["level"] == "P0" and item["evidence"] == ["pt_route"]
    assert "moves" in item["detail"] and "实际 3" in item["detail"] and "预期 0" in item["detail"]
    del action["observation"]["state"]["moves"]
    findings = Findings()
    assert not matches(plan, report, findings=findings)
    assert findings.ordered()[0]["level"] == "unverified"


def test_returning_to_a_coordinate_does_not_prove_a_restart():
    plan = plan_for("验证重开逻辑")
    report = route()
    press(report, "start", "phase", "menu", "playing", dict(phase="playing", x=0))
    press(report, "controls", "x", 0, 1, dict(phase="playing", x=1), key="ArrowRight")
    press(report, "restart", "x", 1, 0, dict(phase="playing", x=0), key="ArrowLeft")
    assert not matches(plan, report)


@pytest.mark.parametrize("offset,expected", [(-1, False), (0, True), (1, False)])
def test_timed_jump_requires_landing_input_and_observable_takeoff(offset, expected):
    plan = plan_for(CASES[2][0])
    report = route()
    report.update(input_timing=[], capture_trial=dict(aligned=True))
    for i, at in enumerate([0, 1400]):
        action = press(report, "controls", "grounded", True, False, dict(grounded=False))
        action["input_state"] = dict(frame=0 if not i else 84 + offset, grounded=True, lastLandingFrame=84)
        action["action"]["at_ms"] = at
        report["input_timing"].append(dict(step=i, actual_ms=at, target_ms=at, late_ms=0))
    report["capture_trial"]["input_timing"] = deepcopy(report["input_timing"])
    assert matches(plan, report) is expected
    assert not matches(plan, dict(report, screenshots=report["screenshots"][:-1]))
    lagged = deepcopy(report)
    lagged["capture_trial"]["input_timing"][-1].update(actual_ms=1580, late_ms=180)
    assert not matches(plan, lagged)
    report["input_timing"][-1].update(actual_ms=1580, late_ms=180)
    assert not matches(plan, report)


def test_static_or_unrelated_click_cannot_verify_an_opening_label_change():
    plan = plan_for(CASES[0][0])
    report = route()
    report["initial"]["controls"] = [dict(text="出发", interactable=True, x=0, y=0, width=100, height=48)]
    act = press(report, "start", "phase", "menu", "settings", dict(phase="settings"))
    act.update(input_point=[50, 24], action=dict(action="click"))
    report["input_actions"] = ["click"]
    assert not matches(plan, report)
    act["check"].update(actual="playing", value="playing")
    act["observation"]["state"]["phase"] = "playing"
    assert matches(plan, report)
    assert not matches(plan, dict(report, screenshots=report["screenshots"][:1]))
    act["input_point"] = [250, 24]
    assert not matches(plan, report)


def test_coop_needs_two_players_and_distinct_controls_on_the_same_route():
    plan = plan_for(CASES[1][0])
    report = route()
    press(report, "controls", "p1.x", 0, 1, dict(p1=dict(x=1)), key="KeyD")
    press(report, "controls", "p2.x", 0, 1, dict(p2=dict(x=1)), key="ArrowRight")
    press(report, "progress", "gates", 0, 1, dict(gates=1))
    press(report, "ending", "phase", "playing", "won", dict(phase="won"))
    assert not matches(plan, report)
    press(report, "restart", "phase", "won", "playing", dict(phase="playing"))
    assert matches(plan, report)
    report["steps"][1]["action"]["key"] = "KeyD"
    assert not matches(plan, report)
    report["steps"][1]["action"]["key"] = "ArrowRight"
    report["steps"][-2]["observation"]["state"]["moves"] = 4
    report["steps"][-1]["observation"]["state"]["moves"] = 4
    findings = Findings()
    assert not matches(plan, report, findings=findings)
    failure, = findings.ordered()
    assert failure["level"] == "P0" and "moves" in failure["detail"]


def test_performance_separates_missing_measurement_hardware_and_confirmed_stall():
    low = plan_for(CASES[4][0])
    plan = plan_for("优化手机帧率，达到30 FPS，保留现有玩法。")
    report = route("mobile")
    press(report, "controls", "x", 0, 1, dict(x=1))
    peak = press(report, "progress", "moves", 0, 1, dict(moves=1))
    peak["action"]["purpose"] = "peak"
    report["performance"] = dict(available=True, source_step=1, max_long_task_ms=40,
                                 frames=dict(sufficient_sample=False, sample_count=17, p95_frame_ms=19))
    assert not matches(plan, report)
    report["performance"]["frames"].update(sufficient_sample=True, sample_count=77)
    assert matches(plan, report) and not matches(low, report)
    assert not matches(plan, dict(report, performance=dict(report["performance"], source_step=0)))
    assert not matches(plan, dict(report, performance_trial=dict(ok=False, source_step=1)))
    peak["observation"]["state"]["phase"] = "menu"
    assert not matches(plan, report)
    peak["observation"]["state"]["phase"] = "playing"
    report["performance"]["frames"]["p95_frame_ms"] = 16.7
    assert matches(plan_for("优化手机帧率，达到60 FPS。"), report)
    assert not matches(plan_for("优化手机帧率"), report)
    report["performance"]["frames"]["p95_frame_ms"] = 42
    findings = Findings()
    assert not matches(plan, report, findings=findings)
    assert findings.ordered()[0]["level"] == "P0"
    assert "42ms" in findings.ordered()[0]["detail"]
    later = deepcopy(report)
    later["performance"]["frames"]["p95_frame_ms"] = 20
    assert not target_report(plan, "mobile", [report, later])
