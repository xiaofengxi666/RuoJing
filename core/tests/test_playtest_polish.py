import asyncio
import copy
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.game_production import production_prompt
from ruojing.playtest_polish import loss_transition, polish_card, route_focus, visual_focus
from ruojing.playtesting import PlayScenario
from ruojing.runtime.agent_delivery import game_contract
from ruojing.runtime.rollout import restore_state, saved_state
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.tools import decision_probe, playtest


PROMPT = "制作一款完整的寻路游戏。"


def observation(phase, hud, score=0):
    return dict(state=dict(phase=phase, player=dict(score=score), shield=3), viewport=dict(width=390, height=844),
                hud=[dict(id="hud", text=hud, x=12, y=12, height=32, width=240, visible=True, clipped=False)])


def report():
    scenario = PlayScenario(name="滑行", seed=0, device="mobile", steps=[
        dict(action="touch", label="前进", selector="#move", purpose="core", capture=True,
             expect=dict(area="controls", path="player.score", operator="greater_than", value=0)),
        dict(action="touch", label="落水", selector="#move", expect=dict(area="ending", path="phase", value="lost")),
    ]).model_dump()
    return dict(id="first", revision="original", scenario=scenario, device="mobile", ok=True, entry="index.html",
                input_actions=["touch", "touch"], initial=observation("playing", "冰面 冻结"),
                capture_environment=dict(width=390, height=844, seed=0, touch_emulation_enabled=True),
                steps=[dict(index=0, action=scenario["steps"][0], observation=observation("playing", "冰面 融化", 1),
                            check=dict(passed=True, previous=0, actual=1, source="state", path="player.score"),
                            runtime=dict(response_ms=17, target=dict(width=48, height=48))),
                       dict(index=1, action=scenario["steps"][1], observation=observation("lost", "冰面 冻结", 1))],
                screenshots=[dict(step_index=index, file=f"{index}.png") for index in (-1, 0, 1)])


def test_loss_hud_cites_exact_frames_and_does_not_diagnose_the_rules():
    original = report()
    focus = polish_card(original)["focus"]
    assert focus["kind"] == "loss_hud" and focus["step"] == 1 and focus["frames"] == ["0.png", "1.png"]
    assert (focus["hud_before"], focus["hud_after"]) == ("冰面 融化", "冰面 冻结")
    original["steps"][1]["observation"]["hud"][0].update(visible=False)
    assert loss_transition(original) is None


def test_small_type_advice_is_mobile_only_and_prefers_peak_without_masking_overflow():
    record = report()
    first, peak = record["steps"]
    first["observation"]["mobile_type"] = dict(sampled=1, primary=dict(px=13, text="得分"))
    peak["action"]["purpose"] = "peak"
    peak["observation"]["mobile_type"] = dict(sampled=2, primary=dict(px=16), auxiliary=dict(px=12, text="回合"))
    focus = polish_card(record)["focus"]
    assert (focus["kind"], focus["frames"], focus["px"], focus["recommended_px"]) == ("small_text", ["1.png"], 12, 14)
    peak["observation"]["mobile_type"]["auxiliary"]["px"] = 14
    assert polish_card(record)["focus"]["recommended_px"] == 16
    peak["observation"]["overflow"] = True
    assert polish_card(record)["focus"]["kind"] == "page_overflow"
    peak["observation"]["overflow"] = False
    record["device"] = "desktop"
    assert polish_card(record)["focus"]["kind"] == "loss_hud"


def test_wide_type_advice_needs_an_actual_capture_and_preserves_gameplay_priorities():
    record = report()
    record["device"] = "desktop"
    frame = record["screenshots"][1]
    sample = dict(px=16, text="救回三艘", id="feedback")
    frame.update(width=1440, height=900, desktop_type=dict(primary=sample))
    assert polish_card(record)["focus"]["kind"] == "loss_hud"
    record["steps"][1]["observation"]["state"]["phase"] = "playing"
    focus = polish_card(record)["focus"]
    assert focus["kind"] == "small_text" and focus["viewport"] == [1440, 900]
    assert focus["id"] == "feedback" and focus["frames"] == ["0.png"]
    sample["px"] = 18
    assert "focus" not in (polish_card(record) or {})
    sample["px"] = 14
    record["device"] = "mobile"
    assert "focus" not in (polish_card(record) or {})


def test_visual_polish_preserves_measured_text_at_the_same_wide_frame():
    from copy import deepcopy
    from ruojing.runtime.visual_polish import _no_layout_regression

    original = report()
    original["device"] = "desktop"
    candidate = deepcopy(original)
    assert _no_layout_regression(original, candidate)
    frame = original["screenshots"][1]
    frame["desktop_type"] = dict(sampled=4, primary=dict(px=16))
    assert not _no_layout_regression(original, candidate)
    after = candidate["screenshots"][1]
    after["desktop_type"] = dict(sampled=4, primary=dict(px=18))
    assert _no_layout_regression(original, candidate)
    after["desktop_type"]["sampled"] = 3
    assert not _no_layout_regression(original, candidate)
    after["desktop_type"] = dict(sampled=4, primary=dict(px=15))
    assert not _no_layout_regression(original, candidate)


@pytest.mark.parametrize("difference,accepted", [
    ("same", True), ("improved", True), ("resolved", True), ("missing", False),
    ("smaller_sample", False), ("other_size", False), ("worse", False),
    ("other_side", False), ("new_crop", False), ("different_tag", False),
    ("anonymous", False), ("first_crop", False), ("past_bottom", False), ("past_top", False),
    ("height_improved", True),
])
def test_visual_polish_rechecks_game_mind_narrow_screen(difference, accepted):
    from ruojing.runtime.visual_polish import _no_layout_regression

    original = report()
    original["narrow_layout"] = dict(width=320, height=568, measured=4, cropped=[
        dict(id="basket", tag="button", left=0, right=23)])
    candidate = copy.deepcopy(original)
    layout = candidate["narrow_layout"]
    clipped = layout["cropped"][0]
    if difference == "improved":
        clipped.update(right=5)
    elif difference == "resolved":
        layout["cropped"] = []
    elif difference == "missing":
        candidate.pop("narrow_layout")
    elif difference == "smaller_sample":
        layout.update(measured=3)
    elif difference == "other_size":
        layout.update(height=640)
    elif difference == "worse":
        clipped.update(right=24)
    elif difference == "other_side":
        clipped.update(left=2, right=0)
    elif difference == "new_crop":
        layout["cropped"].append(dict(clipped, id="lantern"))
    elif difference == "different_tag":
        clipped.update(tag="span")
    elif difference == "anonymous":
        clipped.update(id="")
    elif difference == "first_crop":
        original["narrow_layout"]["cropped"] = []
    elif difference == "past_bottom":
        clipped.update(bottom=13)
    elif difference == "past_top":
        clipped.update(top=5)
    elif difference == "height_improved":
        original["narrow_layout"]["cropped"][0].update(bottom=21)
        clipped.update(bottom=8)
    assert _no_layout_regression(original, candidate) is accepted


def test_anonymous_crop_requires_same_identity_geometry_and_one_to_one_matching():
    from ruojing.runtime.visual_polish import _no_layout_regression

    original = report()
    item = dict(id="", index=2, tag="button", label="向右", x=92, y=549, width=64, height=48,
                left=0, right=0, top=0, bottom=29)
    original["narrow_layout"] = dict(width=320, height=568, measured=6, cropped=[item])
    for change in (dict(index=1), dict(label="向左"), dict(width=63), dict(x=93), dict(bottom=30)):
        candidate = copy.deepcopy(original)
        assert _no_layout_regression(original, candidate)
        candidate["narrow_layout"]["cropped"][0].update(change)
        assert not _no_layout_regression(original, candidate)
    candidate["narrow_layout"]["cropped"] = [item, item]
    assert not _no_layout_regression(original, candidate)


def repeated(scores, controls):
    record = report()
    record["steps"] = [dict(index=index, action=dict(action="touch", selector="#" + control, label="点格"),
                            observation=observation("playing", "灯阵", score))
                       for index, (score, control) in enumerate(zip(scores, controls, strict=True))]
    return record


@pytest.mark.parametrize("scores,controls,kind,period", [
    ([0, 0, 0], "abc", "unchanged_inputs", None),
    ([1, 0, 1, 0], "abab", "state_loop", 2),
    ([1, 0, 1, 0], "aaaa", "state_loop", 1),
    ([1, 0, 1, 0, 1, 0], "aaaaaa", "state_loop", 1),
    ([1, 2, 3, 4], "aaaa", "repeated_inputs", 1),
    ([1, 2, 3, 4, 5, 6], "ababab", "repeated_inputs", 2),
])
def test_rhythm_separates_no_visible_progress_loops_and_repetition(scores, controls, kind, period):
    card = polish_card(repeated(scores, controls))
    rhythm = card["rhythm"]
    assert (rhythm["kind"], rhythm["input_period"]) == (kind, period)
    assert rhythm["step"] == 0 and rhythm["end_step"] == len(scores) - 1 and rhythm["actions"] == len(scores)
    assert route_focus({"desktop-A": {"polish": card}}) == ("desktop-A", card)


def test_multiple_segments_keep_distinct_problems_without_double_counting_a_loop():
    record = repeated([0, 0, 0, 1, 0, 1, 0, 2, 3, 4, 5], "abcxyzwdddd")
    issue = polish_card(record)["rhythm"]
    assert issue["kind"] == "unchanged_inputs" and issue["end_step"] == 2
    loop, presses = issue["other_segments"]
    assert (loop["kind"], loop["step"], loop["cycle"], loop["input_period"]) == ("state_loop", 3, 2, None)
    assert (presses["kind"], presses["step"], presses["actions"]) == ("repeated_inputs", 7, 4)


def test_board_loop_counts_moves_but_never_hides_other_state_changes():
    record = repeated([0, 0, 0, 0], "abcd")
    for index, observation in enumerate([record["initial"], *(step["observation"] for step in record["steps"])]):
        observation["state"].update(bits=index % 2, moves=index)
    issue = polish_card(record)["rhythm"]
    assert issue["scope"] == "board" and issue["cycle"] == 2 and "代价" in issue["advice"]
    record["steps"][2]["observation"]["state"]["shield"] -= 1
    assert polish_card(record) is None


@pytest.mark.parametrize("boundary", ["wait", "restart", "phase", "level", "timing", "audio", "missing"])
def test_rhythm_does_not_bridge_different_contexts_or_player_timing(boundary):
    record = repeated([1, 2, 3, 4], "aaaa")
    row = record["steps"][2]
    if boundary == "wait":
        row["action"] = dict(action="wait", label="等一拍")
    elif boundary == "restart":
        row["action"]["expect"] = dict(area="restart")
    elif boundary == "phase":
        row["observation"]["state"]["phase"] = "paused"
    elif boundary == "level":
        row["observation"]["state"]["level"] = 2
    elif boundary == "timing":
        row["action"]["duration_ms"] = 700
    elif boundary == "audio":
        row["action"]["purpose"] = "mute"
    else:
        row["observation"].pop("state")
    assert polish_card(record) is None


def test_replay_keeps_the_first_route_and_catches_wrap_without_clipping():
    original = report()
    later = copy.deepcopy(original)
    later["scenario"]["name"] = "修复后实机"
    hud = later["steps"][1]["observation"]["hud"][0]
    hud.update(text="落水时 融化", y=48.75)
    card = polish_card(later, original)
    assert card["comparison"]["status"] == "matched" and card["comparison"]["samples"] == 6
    assert card["focus"]["kind"] == "hud_shift" and card["focus"]["y"] == [12, 48.75]
    assert card["focus"]["frames"] == card["focus"]["baseline_frames"] == ["1.png"]
    hud["y"] = 12.1
    assert polish_card(later, original)["focus"]["kind"] == "loss_hud"
    hud["visible"] = False
    assert polish_card(later, original)["focus"]["kind"] == "hud_missing"
    assert original == report()


@pytest.mark.parametrize("new_value,status", [(2, "changed"), (True, "changed"), (None, "unverified"), ({}, "unverified")])
def test_compare_intermediate_actual_values_not_only_verdict_or_final_phase(new_value, status):
    later = report()
    later["steps"][0]["observation"]["state"]["player"]["score"] = new_value
    card = polish_card(later, report())
    assert "focus" not in card
    result = card["comparison"]
    assert (result["status"], result["step"], result["field"]) == (status, 0, "player.score")
    if status == "changed":
        assert result["values"] == [1, new_value]


@pytest.mark.parametrize("actual,status", [
    ([2, 1, 0], "matched"), ([2, 0, 0], "changed"), ([2, True], "changed"),
    ([2], "unverified"), ([2, None], "unverified"), ([2, {}], "unverified"),
    ([2, [1]], "unverified"), ([2, float("inf")], "unverified"),
])
def test_array_assertion_is_compared_at_the_exact_observed_offset(actual, status):
    earlier = report()
    first = earlier["steps"][0]
    first["action"]["expect"]["path"] = first["check"]["path"] = "player.remaining.1"
    first["observation"]["state"]["player"]["remaining"] = [2, 1, 0]
    later = copy.deepcopy(earlier)
    later["steps"][0]["observation"]["state"]["player"]["remaining"] = actual
    result = polish_card(later, earlier)["comparison"]
    assert result["status"] == status
    if status != "matched":
        assert (result["step"], result["field"]) == (0, "player.remaining.1")


def test_secondary_integer_drift_does_not_mask_an_ending_change():
    later = report()
    later["initial"]["state"]["shield"] = 2
    result = polish_card(later, report())["comparison"]
    assert (result["status"], result["field"], result["step"]) == ("review", "shield", -1)
    later["steps"][1]["observation"]["state"]["phase"] = "won"
    result = polish_card(later, report())["comparison"]
    assert (result["status"], result["field"], result["values"]) == ("changed", "phase", ["lost", "won"])


@pytest.mark.parametrize("field", ["seed", "device", "width", "duration", "shortened", "blocked", "setup", "error"])
def test_no_positive_comparison_across_incompatible_reports(field):
    earlier = report()
    if field == "seed":
        earlier["scenario"]["seed"] = None
    elif field == "device":
        earlier["device"] = "desktop"
    elif field == "width":
        earlier["capture_environment"]["width"] = 412
    elif field == "duration":
        earlier["scenario"]["steps"][0]["duration_ms"] += 10
    elif field == "shortened":
        earlier["steps"].pop()
    elif field == "blocked":
        earlier["blocked_inputs"] = [1]
    elif field == "setup":
        earlier["capture_environment"]["visual_setup"] = {"scene": "win"}
    else:
        earlier["errors"] = ["error"]
    assert polish_card(report(), earlier)["comparison"]["status"] == "unverified"


def test_select_one_measured_hint_and_compare_the_same_checked_action():
    earlier, later = report(), report()
    step = later["steps"][0]
    step["runtime"].update(response_ms=310, target=dict(width=38, height=60))
    earlier["burst"] = dict(step_index=0, changed_pixel_fraction=.001)
    later["burst"] = dict(step_index=0, changed_pixel_fraction=.03)
    card = polish_card(later, earlier)
    assert card["focus"]["kind"] == "small_touch"
    assert card["comparison"]["action_before_after"] == dict(step=0, response_ms=[17, 310],
        touch_min_px=[48, 38], changed_pixel_fraction=[.001, .03])
    step["runtime"]["target"]["width"] = 44
    assert polish_card(later)["focus"]["kind"] == "late_state"
    step["action"]["duration_ms"] = 500
    assert polish_card(later)["focus"]["kind"] == "loss_hud"
    step["observation"]["overflow"] = True
    assert polish_card(later)["focus"]["kind"] == "page_overflow"
    step["observation"]["hud"][0]["clipped"] = True
    assert polish_card(later)["focus"]["kind"] == "hud_bounds"
    later["blocked_requests"] = ["blocked"]
    assert polish_card(later) is None


def test_visual_focus_uses_existing_frame_verdict_without_rescoring():
    rubric = dict(coherence=dict(score=1, frame="a.png"), layout=dict(score=0, frame="b.png"),
                  assets=dict(score=None), readability=dict(score=2, frame="c.png"))
    review = dict(production_rubric=rubric)
    assert visual_focus(review)["frame"] == "b.png"
    rubric["layout"]["score"] = 2
    assert visual_focus(review)["aspect"] == "coherence"
    rubric["coherence"]["score"] = 2
    assert visual_focus(review) is None and visual_focus({}) is None


def test_saved_routes_surface_state_change_before_layout_before_ordinary_burst():
    reports = {"desktop-A": dict(polish=dict(burst={"step": 1})), "desktop-B": {}}
    assert route_focus(reports)[0] == "desktop-A"
    reports["mobile-A"] = dict(polish=dict(focus={"kind": "hud_shift"}))
    assert route_focus(reports)[0] == "mobile-A"
    reports["mobile-B"] = dict(polish=dict(comparison={"status": "changed"}))
    assert route_focus(reports)[0] == "mobile-B"
    assert route_focus({"desktop-A": {}}) is None


def test_compare_the_repaired_action_even_if_it_was_not_the_first():
    earlier = report()
    first, second = earlier["steps"]
    second["action"]["purpose"] = "core"
    second.update(check=dict(passed=True, actual="lost", previous="playing"), runtime=copy.deepcopy(first["runtime"]))
    second["runtime"]["target"]["width"] = 28
    current = copy.deepcopy(earlier)
    current["steps"][1]["runtime"]["target"]["width"] = 52
    measurement = polish_card(current, earlier)["comparison"]["action_before_after"]
    assert measurement["step"] == 1 and measurement["touch_min_px"] == [28, 48]


def test_first_baseline_must_match_run_contract_and_route(monkeypatch):
    current = dict(report(), id="new", revision="two", run_id="same", contract_hash="contract")
    good = dict(report(), run_id="same", contract_hash="contract")
    earlier = [dict(good, run_id="other"), dict(good, contract_hash="other"), dict(good, revision="two"),
               dict(good, scenario=dict(good["scenario"], seed=5)), good, dict(good, id="later")]
    verified = []

    def verify(storage, pid, row):
        verified.append(row["id"])
        return row

    monkeypatch.setattr(playtest, "verify_playtest_files", verify)
    assert "comparison" not in playtest._polish_observation(None, "pid", current, earlier[:4])
    assert playtest._polish_observation(None, "pid", current, earlier)["comparison"]["status"] == "matched"
    assert verified == ["first"]


def make_grid(service):
    project = service.storage.create_project("实机打磨", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    service.ensure_scaffold(pid)
    seed_game(service.storage.game_dir(pid), "base")
    return project


def grid_route(device):
    scenario = scenarios(device, ["core"])[0]
    scenario.steps = [*scenario.steps[:6], scenario.steps[8]]
    scenario.seed = 123
    scenario.steps[2].purpose = "core"
    scenario.steps[2].capture = True
    return scenario


def test_scripted_maker_repairs_touch_target_then_delivers_only_final_evidence(services):
    mobile = grid_route("mobile").model_dump()
    desktop = grid_route("desktop").model_dump()
    small = "button[data-action=right]{min-width:30px;width:30px;padding:0}"
    fix = small.replace("30px", "60px")
    calls = [call("play_game", **mobile), call("read_file", path="style.css"),
             call("edit_file", path="style.css", edits=[dict(old=small, new=fix)]),
             call("play_game", **mobile), call("play_game", **desktop), call("engine_validate"), call("engine_run")]

    def script(messages, tools):
        done = tool_results(messages)
        if len(done) == 1 and "small_touch" not in done[0]:
            return reply("未发现触区线索")
        return reply("已对照原输入并验证双端") if len(done) >= len(calls) else reply("", calls[len(done)])

    service = services(script)
    pid = make_grid(service)["id"]
    store = service.storage
    store.write_game_file(pid, "style.css", store.read_game_file(pid, "style.css") + small)
    tuning = dict(version=1, parameters=[dict(id=f"cost_{index}", name="代价", value=2, min=1, max=5, step=1)
                                         for index in range(4)])
    store.write_game_file(pid, "tuning.json", json.dumps(tuning))
    team = Team(service)

    async def execute():
        run = team.start(pid, PROMPT, mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert "制作打磨" in production_prompt(run["game_production"])
    assert run["status"] == "completed", (run["error"], task.get("summary"), task.get("playtests"))
    first, repaired, other_device = task["playtests"]
    assert first["polish"]["focus"]["kind"] == "small_touch" and first["polish"]["focus"]["width"] == 30
    comparison = repaired["polish"]["comparison"]
    assert (comparison["status"], comparison["baseline_id"]) == ("matched", first["id"])
    assert comparison["action_before_after"]["touch_min_px"] == [30, 48]
    assert first["revision"] != repaired["revision"] == other_device["revision"]
    assert "comparison" not in other_device.get("polish", {})
    assert task["qa"]["passed"] and set(task["experience"]["evidence_ids"]) == {repaired["id"], other_device["id"]}
    assert len(service.model.requests) == len(calls) + 1 and all(row.get("browser_runs", 1) == 1 for row in task["playtests"])
    assert "touch_min_px" in str(service.model.requests[4]["messages"])


def test_real_desktop_restore_and_tampered_baseline_never_sign_a_comparison(services):
    service = services(lambda *_: pytest.fail("无需模型"))
    project = make_grid(service)
    store, pid = service.storage, project["id"]
    ctx = ToolContext(service, pid, run_id="run_playtest_polish", state=dict(
        acceptance=game_contract(project, dict(mode="agent", prompt=PROMPT)),
        game_production=dict(playtest_polish=True, gates=[], silent=True, mode="agent")))
    page = store.read_game_file(pid, "index.html").replace('id="feedback"', 'id="feedback" data-rj-hud')
    store.write_game_file(pid, "index.html", page)
    route = grid_route("desktop")
    route.steps[2].burst = True

    async def execute():
        first, _ = await playtest.record_playtest(ctx, route)
        assert first["ok"], first["errors"]
        saved = saved_state(ctx)
        ctx.state.pop("playtests")
        restore_state(ctx, saved)
        style = store.read_game_file(pid, "style.css")
        store.write_game_file(pid, "style.css", style + "#feedback{transform:translateY(20px)}")
        second, _ = await playtest.record_playtest(ctx, route)
        card = playtest.verify_playtest_files(store, pid, second)["polish"]
        assert card["burst"]["frames"] == ["before-burst.png", "burst-1.png", "burst-2.png", "burst-3.png", "burst-4.png"]
        assert "advice" not in card["burst"]
        assert card["focus"]["kind"] == "hud_shift"
        assert card["comparison"]["status"] == "matched" and card["comparison"]["baseline_id"] == first["id"]
        assert len(card["comparison"]["action_before_after"]["changed_pixel_fraction"]) == 2
        folder = store.project_dir(pid) / first["directory"]
        (folder / "burst-2.png").write_bytes(b"damaged")
        store.write_game_file(pid, "style.css", style + "#feedback{color:#ff8}")
        third, _ = await playtest.record_playtest(ctx, route)
        assert third["ok"] and third["polish"]["comparison"]["status"] == "unverified"
        assert playtest.verify_playtest_files(store, pid, third)["ok"] and playtest.used_playtest_pages(ctx.state) == 3

    asyncio.run(execute())


@pytest.mark.parametrize("enabled", [True, False])
def test_counterexample_shows_hud_only_when_enabled_and_never_adds_a_playtest(
        enabled, services, scripted_playtesting, monkeypatch):
    from scripts.benchmark_web import agent_overrides

    calls = []

    async def browser(browser, game, output, scenario, **options):
        calls.append(scenario.name)
        options.pop("stop_at_ending", None)
        result = await scripted_playtesting(browser, game, output, scenario, **options)
        result.update(entry="index.html", initial=observation("playing", "冰面 融化"))
        result["steps"] = [dict(index=index, action=step.model_dump(), observation=observation("playing", "冰面 融化"))
                           for index, step in enumerate(scenario.steps)]
        if scenario.name == "decision-omit":
            result["steps"][-1]["observation"] = observation("lost", "冰面 冻结")
        else:
            result["steps"][-1]["observation"] = observation("won", "已抵达")
        return result

    for module in (playtest, decision_probe):
        monkeypatch.setattr(module, "run_scenario", browser)
    route = PlayScenario(name="安全路线", device="mobile", seed=0, steps=[
        dict(action="touch", selector="#start", label="准备"),
        dict(action="touch", selector="#wait", label="wait-turn"),
        dict(action="touch", selector="#go", label="choice-result", capture=True,
             expect=dict(area="ending", path="phase", value="won"))])

    def script(messages, tools):
        return reply("完成观察") if tool_results(messages) else reply("", call("play_game", **route.model_dump()))

    service = services(script)
    if not enabled:
        service.settings.update({"agent": agent_overrides(["web_playtest_polish=false"])})
    pid = service.storage.create_project("分岔打磨", "web", "2d")["id"]
    team = Team(service)

    async def execute():
        run = team.start(pid, "制作一款完整游戏，玩家可以安全绕路或尝试捷径。", mode="agent", creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert calls == ["安全路线", "decision-omit", "decision-repeat"] and len(task["playtests"]) == 1
    assert ("制作打磨" in production_prompt(run["game_production"])) is enabled
    trial = task["diagnostics"]["decision_probe"]["trials"]["baseline"]
    assert trial["status"] == "observed" and ("loss_focus" in trial) is enabled
    assert ("失败前后 HUD" in str(service.model.requests[1]["messages"])) is enabled
    if enabled:
        assert trial["loss_focus"]["branch"] == "omit" and trial["loss_focus"]["hud_after"] == "冰面 冻结"
    assert run["status"] != "completed" and len(service.model.requests) == 2
