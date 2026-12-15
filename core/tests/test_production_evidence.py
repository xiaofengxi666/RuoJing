"""Regression cases for making a consequential move visible on a short playthrough."""
import asyncio
from copy import deepcopy

import pytest
from PIL import Image

from ruojing.acceptance_checks import check_playtest
from ruojing.game_capture import compose_burst, confirm_layered_assets
from ruojing.game_production import RUBRIC, _checked_actions, review_rubric
from ruojing.playtesting import (Expectation, PlayScenario, _infer_audio_route, check_expectation,
                                planned_captures, run_scenario)
from ruojing.route_rehearsal import InputMap, judge


def route():
    return PlayScenario(name="存取", steps=[
        dict(action="key", key="Enter", label="开局", capture=True, expect=dict(area="start", value="playing")),
        dict(action="key", key="KeyS", label="存入", capture=True, burst=True, purpose="core",
             expect=dict(area="controls", path="bag.charge", value=4)),
        dict(action="key", key="KeyD", label="送达", capture=True, purpose="peak",
             expect=dict(area="progress", path="score", value=1, check_id="deliver")),
        dict(action="key", key="KeyD", label="达标", capture=True, purpose="climax",
             expect=dict(area="progress", path="score", value=2)),
        dict(action="key", key="KeyS", label="成功", capture=True, expect=dict(area="ending", value="won")),
        dict(action="key", key="Enter", label="重来", expect=dict(area="restart", value="playing")),
        dict(action="key", key="KeyP", label="暂停", expect=dict(area="controls", value="paused")),
        dict(action="key", key="KeyS", label="冻结", expect=dict(area="controls", operator="unchanged")),
        dict(action="key", key="KeyP", label="恢复", expect=dict(area="controls", value="playing")),
        dict(action="wait", label="超时", expect=dict(area="ending", value="lost")),
        dict(action="key", key="Enter", label="重开", expect=dict(area="restart", value="playing")),
    ])


def observations():
    return [{}, dict(mute_selector="#mute", check=dict(previous=2, actual=4, passed=True),
                     observation=dict(state=dict(phase="playing", bag=dict(charge=4)))),
            dict(check=dict(previous=0, actual=1, passed=True),
                 observation=dict(state=dict(phase="playing", bag=dict(charge=2))))]


def test_two_outcomes_survive_incidental_screenshots_but_never_displace_explicit_frames():
    steps = route().steps
    assert planned_captures(steps) == {0, 1, 2, 3, 4, 9, 10}
    assert planned_captures(steps, reserved=[8]) == {0, 1, 2, 3, 4, 8, 10}
    steps[6].capture = True
    assert planned_captures(steps) == {0, 1, 2, 3, 4, 6, 10}


def test_distinct_story_endings_and_peak_are_not_displaced_by_repeated_core_actions():
    steps = route().steps
    for step in steps:
        step.capture = False
    steps[4].expect.value = "dusk"
    steps[9].expect.value = "daybreak"
    for index in (5, 6, 7, 8):
        steps[index].purpose = "core"
    assert {1, 2, 3, 4, 9, 10} <= planned_captures(steps)


def test_rubrics_only_ask_for_the_device_under_review():
    desktop, mobile = review_rubric("desktop"), review_rubric("mobile")
    assert desktop.keys() == mobile.keys() == RUBRIC.keys()
    assert "手机" not in desktop["layout"] and "桌面" not in mobile["layout"]
    assert "手机" in mobile["layout"] and "桌面" in desktop["layout"]
    assert all(desktop[key] == mobile[key] == RUBRIC[key] for key in RUBRIC if key != "layout")


@pytest.mark.parametrize(("before", "passed"), [([None], True), ([], False), (["红"], False), (["蓝"], True)])
def test_explicit_empty_choice_is_distinct_from_missing_in_play_rehearsal_and_acceptance(before, passed):
    spec = Expectation(area="controls", path="bag.0", operator="changed", criterion_id="choice")
    result = check_expectation(spec, {"state": {"bag": before}}, {"state": {"bag": ["红"]}})
    assert result["passed"] is passed
    assert result.get("previous_null", False) is (before == [None])
    assert not check_expectation(spec, {"state": {"bag": before}}, {"state": {}})["passed"]
    inputs = InputMap(start=["Enter"], state_paths={"bag.0": "token"})
    steps = route().steps[:2]
    steps[1].expect = spec
    rows = [{"values": {"token": {"value": before[0]} if before else {"missing": True}}},
            {"values": {"token": {"value": "红"}}}]
    assert (judge(steps, inputs, rows)[1]["status"] == "passed") is passed
    report = dict(device="mobile", ok=True, report_url="/proof", screenshots=[{}],
                  scenario=dict(steps=[dict(expect=spec.model_dump())]), checks=[dict(result, step=0)])
    criterion = dict(id="choice", expect=spec.model_dump(exclude={"criterion_id", "check_id"}))
    assert (check_playtest(criterion, ["mobile"], [report])[0] == "passed") is passed
    assert bool(list(_checked_actions(dict(steps=[dict(check=result, action=dict(action="touch"))])))) is passed
    if before == [None]:
        report["checks"][0].pop("previous_null")
        assert check_playtest(criterion, ["mobile"], [report])[0] == "failed"


def story():
    scenario = PlayScenario(name="信物", steps=[
        dict(action="key", key="KeyA", label="选择", purpose="core",
             expect=dict(area="controls", path="token", operator="changed")),
        dict(action="key", key="KeyB", label="拜访", expect=dict(area="progress", path="turn", value=2)),
        dict(action="key", key="KeyC", label="道别", expect=dict(area="ending", path="ending", value="归来")),
        dict(action="key", key="Enter", label="重开", expect=dict(area="restart", value="playing"))])
    states = [dict(phase="playing", token=None, turn=0, ending=None),
              dict(phase="playing", token="花", turn=1, ending=None),
              dict(phase="playing", token="花", turn=2, ending=None),
              dict(phase="won", token="花", turn=3, ending="归来")]
    entries = [dict(observation=dict(state=after), mute_selector="#mute",
                    check=check_expectation(step.expect, dict(state=before), dict(state=after)))
               for step, before, after in zip(scenario.steps, states, [*states[1:], states[0]], strict=True)]
    return scenario, entries


@pytest.mark.parametrize("problem", ["", "reload", "failed", "missing", "unchanged", "no_ending", "in_play",
                                     "no_restart", "missing_slot", "wrong_slot", "long", "time"])
def test_single_use_choice_requires_a_real_verified_ending_and_restart(problem):
    scenario, entries = story()
    if problem == "reload":
        entries[2]["reloaded"] = True
    elif problem == "failed":
        entries[2]["check"]["passed"] = False
    elif problem == "missing":
        scenario.steps[1].expect = None
    elif problem == "unchanged":
        entries[1]["check"]["previous"] = entries[1]["check"]["actual"]
    elif problem == "no_ending":
        scenario.steps[2].expect.area = "progress"
    elif problem == "in_play":
        entries[2]["observation"]["state"]["phase"] = "playing"
    elif problem == "no_restart":
        scenario.steps[3].expect.area = "controls"
    elif problem == "missing_slot":
        entries[-1]["observation"]["state"].pop("token")
    elif problem == "wrong_slot":
        entries[-1]["observation"]["state"]["token"] = "花"
    elif problem == "long":
        scenario.steps.extend([scenario.steps[-1]] * 31)
    elif problem == "time":
        scenario.steps.extend([scenario.steps[-1].model_copy(update=dict(duration_ms=5000))] * 11)
    (_, trial), issue = _infer_audio_route(scenario, entries, [0], 1)
    assert issue is None
    assert [s.key for s in trial.steps if s.purpose is None] == ([] if problem else ["KeyB", "KeyC", "Enter"])


def test_layered_assets_need_enough_distinct_visible_pixels_with_source_contrast(tmp_path):
    path = tmp_path / "screen.png"
    im = Image.new("RGB", (96, 96), "#334455")
    samples = []
    for n in range(20):
        x, y = n % 5 * 18, n // 5 * 22
        rgb = (250, 194, 55) if n % 2 else (34, 52, 76)
        samples.append([x, y, *rgb])
        im.putpixel((x, y), rgb)
    im.save(path)
    def identify(points):
        runtime = dict(assets=[], pending=[dict(path="a.svg", points=points)])
        confirm_layered_assets(path, runtime)
        assert "pending" not in runtime
        return runtime
    opaque = [[x, y, 0, 0, 0] for x, y, *_ in samples]
    assert identify(samples[:14] + opaque[14:])["asset_pixels"]["a.svg"] == dict(matched=14, sampled=20)
    assert not identify(samples[:13] + opaque[13:])["assets"]
    assert not identify(samples[:11] * 5)["assets"]
    assert not identify([[x + 1, y, 51, 68, 85] for x, y, *_ in samples])["assets"]
    assert not identify(samples[1:2] + [[x + 1, y, 51, 68, 85] for x, y, *_ in samples[2:]])["assets"]
    assert not identify([[x, y, 260 if red == 250 else red, green, blue]
                         for x, y, red, green, blue in samples])["assets"]
    assert not identify([None, [-1, 90, 42, 34, 89], [False, 0, 1, 2, 3]])["assets"]


def test_empty_string_choice_must_be_restored_to_an_empty_string_and_not_null():
    scenario, entries = story()
    entries[0]["check"].update(previous="", previous_null=False)
    (_, no_return), _ = _infer_audio_route(scenario, entries, [0], 1)
    assert len(no_return.steps) == 4
    entries[-1]["observation"]["state"]["token"] = ""
    (_, replay), _ = _infer_audio_route(scenario, entries, [0], 1)
    assert [s.key for s in replay.steps if s.purpose is None] == ["KeyB", "KeyC", "Enter"]


def test_detected_audio_replays_only_observed_return_move_with_a_fresh_assertion():
    scenario, actual = route(), observations()
    original = deepcopy(scenario)
    (index, cycle), issue = _infer_audio_route(scenario, actual, [1], 1)
    assert not issue and index == 1 and original == scenario
    assert [s.purpose for s in cycle.steps] == [None, "mute", "muted_core", None, "unmute", "core"]
    assert cycle.steps[2].key == cycle.steps[5].key == "KeyS"
    back = cycle.steps[3]
    assert back.key == "KeyD" and not back.capture and not back.burst
    assert (back.expect.path, back.expect.value, back.expect.check_id) == ("bag.charge", 2, None)
    assert scenario.audio_route()[1].steps[3].purpose == "unmute"
    assert _infer_audio_route(scenario, actual, [1], 0)[1]["reason"] == "page_budget"


@pytest.mark.parametrize("problem", ["", "different", "resource", "phase", "missing", "held", "asserted",
                                     "reload", "blocked", "changed_delay", "no_return", "two_waits", "over_budget"])
def test_detected_audio_can_replay_one_verified_settling_wait_before_return(problem):
    scenario, actual = route(), observations()
    wait = scenario.steps[9].model_copy(update=dict(duration_ms=620, expect=None))
    if problem == "held":
        wait.hold = ["Space"]
    elif problem == "asserted":
        wait.expect = Expectation(area="progress", path="score", value=1)
    scenario.steps.insert(2, wait)
    row = dict(index=2, action=wait.model_dump(), observation=deepcopy(actual[1]["observation"]))
    actual.insert(2, row)
    if problem == "different":
        row["observation"]["state"]["score"] = 5
    elif problem == "resource":
        row["observation"]["state"]["bag"]["charge"] = 2
    elif problem == "phase":
        row["observation"]["state"]["phase"] = "paused"
    elif problem == "missing":
        row.pop("observation")
    elif problem == "reload":
        row["reloaded"] = True
    elif problem == "blocked":
        row["blocked_input"] = {"reason": "disabled"}
    elif problem == "changed_delay":
        row["action"]["duration_ms"] = 50
    elif problem == "no_return":
        actual[-1]["check"]["passed"] = False
    elif problem == "two_waits":
        scenario.steps.insert(3, wait)
        actual.insert(3, dict(row, index=3))
    elif problem == "over_budget":
        scenario.steps.extend([scenario.steps[-1]] * (34 - len(scenario.steps)))
    original = deepcopy(scenario)
    (_, trial), issue = _infer_audio_route(scenario, actual, [1], 1)
    assert not issue and scenario == original
    if problem:
        assert trial.steps[3].purpose == "unmute"
    else:
        pause, back = trial.steps[3:5]
        assert (pause.action, pause.duration_ms, pause.expect.operator) == ("wait", 620, "unchanged")
        assert pause.expect.path == back.expect.path == "bag.charge"
        assert back.key == "KeyD" and back.expect.value == 2
        assert trial.steps[5].purpose == "unmute" and trial.steps[6].key == "KeyS"


@pytest.mark.parametrize("device", ["desktop", "mobile"])
@pytest.mark.parametrize("problem", ["", "failed", "no_change", "other_phase", "return_changed_phase",
                                     "observed_only", "terminal", "blocked", "reload", "inspect", "gap"])
def test_custom_play_phase_requires_an_observed_start_for_detected_audio(device, problem):
    scenario, actual = route(), observations()
    scenario.device = device
    if device == "mobile":
        for step in scenario.steps[:3]:
            step.action, step.selector = "touch", "#" + step.key
    phase = "won" if problem == "terminal" else "play"
    start = scenario.steps[0]
    start.expect.value = phase
    actual[0] = dict(observation=dict(state=dict(phase=phase)),
                     check=check_expectation(start.expect, dict(state=dict(phase="title")), dict(state=dict(phase=phase))))
    actual[1]["observation"]["state"]["phase"] = actual[2]["observation"]["state"]["phase"] = phase
    if problem == "failed":
        actual[0]["check"]["passed"] = False
    elif problem == "no_change":
        actual[0]["check"]["previous"] = phase
    elif problem == "other_phase":
        start.expect.value = "intro"
    elif problem == "return_changed_phase":
        actual[2]["observation"]["state"]["phase"] = "playing"
    elif problem == "observed_only":
        start.expect = None
    elif problem == "blocked":
        actual[0]["blocked_input"] = {"reason": "disabled"}
    elif problem == "reload":
        actual[0]["reloaded"] = True
    elif problem == "inspect":
        start.action = "inspect"
    elif problem == "gap":
        scenario.steps.insert(1, start.model_copy(update=dict(action="wait", expect=None)))
        actual.insert(1, dict(observation=dict(state=dict(phase="paused"))))
    index = len(actual) - 2
    (_, trial), issue = _infer_audio_route(scenario, actual, [index], 1)
    assert not issue
    if problem:
        assert trial.steps[index + 2].purpose == "unmute"
    else:
        back = trial.steps[index + 2]
        assert back.action == ("key" if device == "desktop" else "touch")
        assert back.expect.path == "bag.charge" and back.expect.value == 2
        assert trial.steps[-2].purpose == "unmute" and trial.steps[-1].expect.operator == "changed"


@pytest.mark.parametrize("problem", ["ending", "failed", "blocked", "unchanged", "wrong", "no_phase", "bool",
                                     "text", "missing_field", "reload", "limit"])
def test_unverified_return_move_does_not_rewrite_or_expand_audio_trial(problem):
    scenario, actual = route(), observations()
    item = actual[2]
    if problem == "ending":
        item["observation"]["state"]["phase"] = "won"
    elif problem == "failed":
        item["check"]["passed"] = False
    elif problem == "blocked":
        item["blocked_input"] = {"reason": "disabled"}
    elif problem == "unchanged":
        item["check"]["previous"] = 1
    elif problem == "wrong":
        item["observation"]["state"]["bag"]["charge"] = 1
    elif problem == "no_phase":
        item["observation"]["state"].pop("phase")
    elif problem == "text":
        scenario.steps[2].expect.source = "text"
    elif problem == "missing_field":
        actual[1]["observation"]["state"].pop("bag")
    elif problem == "reload":
        item["reloaded"] = True
    elif problem == "bool":
        actual[1]["check"]["previous"] = 1
        item["observation"]["state"]["bag"]["charge"] = True
    else:
        scenario.steps.extend([scenario.steps[-1]] * (35 - len(scenario.steps)))
    (_, cycle), issue = _infer_audio_route(scenario, actual, [1], 1)
    assert not issue and [s.purpose for s in cycle.steps] == [None, "mute", "muted_core", "unmute", "core"]


@pytest.mark.parametrize("size", [(390, 844), (1440, 900)])
def test_burst_includes_real_reference_without_counting_it_as_an_action_sample(tmp_path, size):
    panels = []
    for i in range(5):
        name = f"sample-{i}.png"
        Image.new("RGB", size, (40 * (i + 1), 80, 90)).save(tmp_path / name)
        panels.append(dict(file=name, elapsed_ms=i * 80))
    sheet = compose_burst(tmp_path, panels[1:], "操作", before=panels[0])
    assert sheet["sequence"] == panels[1:]
    with Image.open(tmp_path / sheet["file"]) as im:
        assert im.size == (sheet["width"], sheet["height"])
        colors = {rgb for count, rgb in im.getcolors(1024) if count > 5000}
        assert {(40 * i, 80, 90) for i in range(1, 6)} <= colors


def test_canvas_art_under_clear_hud_requires_a_visible_draw_and_does_not_change_input(services, tmp_path):
    service = services(lambda *_: pytest.fail("离线浏览器探针不需要模型"))
    project = service.storage.create_project("遮挡", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "sprite.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="48" height="48">'
        '<circle cx="24" cy="24" r="23" fill="gold"/></svg>', "utf8")
    (game / "index.html").write_text("""<!doctype html><style>
    canvas,section{position:fixed;inset:0;width:100px;height:100px}
    button{position:absolute;left:0;bottom:0;height:10px}
    .solid{background:#234}.shade{background:linear-gradient(white,black)}
    .generated::before{content:'';position:absolute;inset:0;background:black}
    .child button{inset:0;width:100%;height:100%;pointer-events:none}
    </style><canvas width="100" height="100"></canvas>
    <section><button>?</button></section>
    <script>
    window.__ruojingReady=false;
    const sheet=document.querySelector("section"), canvas=document.querySelector("canvas"),
      ctx=canvas.getContext("2d"), image=new Image();
    image.onload=()=>{ctx.drawImage(image,26,26);window.__ruojingReady=true};
    image.src="sprite.svg";
    const modes=["solid","shade","generated","child","","cleared"];
    sheet.onclick=()=>{sheet.className=modes.shift();if(sheet.className==="cleared")ctx.clearRect(0,0,100,100)};
    window.__ruojingInspect=()=>({mode:sheet.className||"bare"});
    </script>""", "utf8")
    modes = ["solid", "shade", "generated", "child", "bare", "cleared"]
    scenario = PlayScenario(name="透明层", steps=[dict(action="click", x=50, y=50, label=mode,
        capture=True, expect=dict(area="progress", path="mode", value=mode)) for mode in modes])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "capture", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert result["ok"], (result["errors"], result["checks"])
    assert [shot["runtime"]["assets"] for shot in result["screenshots"]] == [
        ["sprite.svg"], [], [], [], [], ["sprite.svg"], []]


def test_cached_art_requires_matching_screen_pixels(services, tmp_path):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("画布缓存", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "badge.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40">'
        '<rect width="40" height="40" fill="#123456"/><rect width="20" height="40" fill="#feca34"/></svg>', "utf8")
    (game / "index.html").write_text("""<!doctype html><canvas width="240" height="240"></canvas>
    <script>
    window.__ruojingReady=false;
    const image=new Image(), cache=document.createElement("canvas");
    const visible=document.querySelector("canvas").getContext("2d");
    cache.width=cache.height=100;
    const art=cache.getContext("2d");
    image.onload=()=>{art.drawImage(image,20,30);window.__ruojingReady=true};
    image.src="badge.svg";
    let n=0;
    window.addEventListener("keydown",()=>{
      n++;
      visible.clearRect(0,0,240,240);
      if (n===4) art.clearRect(0,0,100,100);
      visible.save();
      visible.translate(30,15); visible.scale(1.5,1.5);
      visible.drawImage(cache,0,0,140,140);
      visible.restore();
      if (n===2) visible.fillRect(0,0,240,240);
    });
    </script>""", "utf8")
    scenario = PlayScenario(name="缓存重绘", steps=[dict(action="key", key="Space", label=name,
        capture=True) for name in ("可见", "完全覆盖", "重新显示", "清空缓存")])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "cache", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert report["ok"], report["errors"]
    assert [s["runtime"]["assets"] for s in report["screenshots"]] == [
        [], ["badge.svg"], [], ["badge.svg"], []]


def test_rain_canvas_can_let_art_through_but_opaque_cover_must_hide_it(services, tmp_path):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("雨幕", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "art.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="80" height="80">'
        '<rect width="80" height="80" fill="#164360"/><rect width="40" height="80" fill="#ffe566"/></svg>', "utf8")
    (game / "index.html").write_text("""<!doctype html><style>
    canvas{position:fixed;top:12px;left:20px;width:160px;height:160px}
    </style><canvas id="world" width="160" height="160"></canvas>
    <canvas id="rain" width="160" height="160"></canvas>
    <script>
    window.__ruojingReady=false;
    const layer=document.getElementById("rain"), rain=layer.getContext("2d"), image=new Image();
    const world=document.getElementById("world").getContext("2d");
    let mode=0;
    image.onload=()=>{
      world.translate(80,80);world.rotate(Math.PI/2);
      world.drawImage(image,0,0,80,80,-60,-60,120,120);
      rain.fillStyle="#164360";rain.fillRect(0,78,160,4);
      window.__ruojingReady=true;
    };
    layer.onclick=()=>{
      mode++;
      if(mode===1) rain.fillRect(0,0,160,160);
      else rain.clearRect(0,0,160,160);
    };
    image.src="art.svg";window.__ruojingInspect=()=>({mode});
    </script>""", "utf8")
    scenario = PlayScenario(name="前景雨幕", steps=[dict(action="click", x=100, y=92, label=str(mode),
        capture=True, expect=dict(area="progress", path="mode", value=mode)) for mode in (1, 2)])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "rain", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert result["ok"], (result["errors"], result["checks"])
    shots = [s["runtime"] for s in result["screenshots"]]
    assert [s["assets"] for s in shots] == [["art.svg"], [], ["art.svg"]]
    assert shots[0]["asset_pixels"]["art.svg"]["matched"] > 150
    assert all("pending" not in shot for shot in shots)


def test_modal_controls_are_measured_against_each_other_and_not_the_inert_hud(services, tmp_path):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("结算", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "index.html").write_text("""<!doctype html><style>
    button,#hud{position:fixed;top:50%;left:50%;width:150px;height:56px;font-size:20px}
    </style><div id="hud" data-rj-hud>Level</div><footer style="font-size:13px">Press Enter</footer>
    <dialog><button id="restart">Restart</button><button id="back">Back</button></dialog>
    <script>addEventListener("keydown",()=>document.querySelector("dialog").showModal())</script>""", "utf8")
    scenario = PlayScenario(name="通关结算", steps=[dict(action="key", key="Enter", label="结束", capture=True)])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "dialog", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert result["ok"], result["errors"]
    assert [(p["a"], p["b"]) for p in result["ui_overlaps"]] == [("#restart", "#back")]
    opening, ending = result["screenshots"]
    assert opening["desktop_type"]["primary"]["text"] == "Press Enter"
    assert ending["desktop_type"]["primary"]["px"] == 20


@pytest.mark.parametrize("device", ["mobile", "desktop"])
@pytest.mark.parametrize("surface", ["canvas", "img", "background"])
def test_layered_cover_projection_respects_crop_and_opaque_foreground(services, tmp_path, device, surface):
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("裁切背景", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    stripes = "".join(f'<rect x="{x}" width="90" height="900" fill="rgb({x%251},48,{255-x%251})"/>'
                      for x in range(0, 1440, 90))
    size = 'width="1440" height="900"' if surface == "canvas" else 'viewBox="0 0 1440 900"'
    (game / "scene.svg").write_text(f'<svg xmlns="http://www.w3.org/2000/svg" {size}>'
                                    + stripes + '</svg>', "utf8")
    layer = {
        "canvas": """<canvas width="1440" height="900"></canvas>
        <script>window.__ruojingReady=false;const img=new Image();
        img.onload=()=>{document.querySelector("canvas").getContext("2d").drawImage(img,0,0);
          window.__ruojingReady=true};img.src="scene.svg";</script>""",
        "img": '<img src="scene.svg">',
        "background": '<section style="background:url(scene.svg) 82% 50%/cover"></section>',
    }[surface]
    (game / "index.html").write_text("""<!doctype html><meta name="viewport" content="width=device-width">
    <style>canvas,img,section,main,footer{position:fixed;inset:0;width:100%;height:100%}
    canvas,img,section{object-fit:cover;object-position:82% 50%;pointer-events:none}
    footer{top:55%;background:#fff}</style>
    """ + layer + """<main role="group"><footer></footer></main>
    <script>
    document.onclick=()=>document.querySelector("footer").style.top="0";</script>""", "utf8")
    scenario = PlayScenario(name="叠层", device=device, steps=[
        dict(action="click", x=100, y=100, label="完全遮挡", capture=True)])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "cover", scenario, production=True,
                                       require_performance=False, require_audio=False))
    assert report["ok"], report["errors"]
    assert [s["runtime"]["assets"] for s in report["screenshots"]] == [["scene.svg"], []]
    assert report["screenshots"][0]["runtime"]["asset_pixels"]["scene.svg"]["matched"] >= 12


def pickup_route():
    """A one-way gain: each pickup raises the score, and only a verified restart reopens the first move."""
    keys = ["Digit2", "Digit1", "Digit3"]
    steps = [dict(action="key", key="Enter", label="出发", expect=dict(area="start", value="play"))]
    for n, key in enumerate(keys, 1):
        steps.append(dict(action="key", key=key, label=f"拾取{n}", purpose="core" if n == 1 else None,
                          expect=dict(area="controls" if n == 1 else "progress", path="score", value=n)))
        steps.append(dict(action="wait", label=f"等待{n}"))
    steps.append(dict(action="inspect", label="结算", expect=dict(area="ending", value="end")))
    steps.append(dict(action="key", key="Enter", label="重新出发", expect=dict(area="restart", value="play")))
    scenario = PlayScenario(name="拾叶", steps=steps)
    states = [dict(phase="play", score=0)]
    for n in range(1, 4):
        states += [dict(phase="end" if n == 3 else "play", score=n)] * 2
    states += [dict(phase="end", score=3), dict(phase="play", score=0)]
    entries = []
    for i, (step, after) in enumerate(zip(scenario.steps, states, strict=True)):
        before = states[i - 1] if i else dict(phase="ready", score=0)
        row = dict(index=i, action=step.model_dump(), observation=dict(state=after), mute_selector="#mute")
        if step.expect:
            row["check"] = check_expectation(step.expect, dict(state=before), dict(state=after))
        entries.append(row)
    return scenario, entries


@pytest.mark.parametrize("problem", ["", "no_restart", "failed_restart", "restart_keeps_score", "error",
                                    "no_ending", "wrong_stage", "not_reset", "mistyped", "reload", "blocked",
                                    "changed_input", "plain_repeat", "passive_gain", "unverified", "budget"])
def test_one_way_gain_reuses_the_observed_route_to_the_restart(problem):
    scenario, entries = pickup_route()
    if problem == "no_restart":
        scenario.steps.pop()
        entries.pop()
    elif problem == "failed_restart":
        entries[-1]["check"]["passed"] = False
    elif problem == "restart_keeps_score":
        entries[-1]["observation"]["state"]["score"] = 3
    elif problem == "error":
        entries[4]["error"] = "boom"
    elif problem == "no_ending":
        scenario.steps[-2].expect.area = "progress"
        entries[-2]["action"] = scenario.steps[-2].model_dump()
    elif problem == "wrong_stage":
        entries[-2]["observation"]["state"]["phase"] = "play"
    elif problem == "not_reset":
        entries[-1]["check"]["previous"] = "play"
    elif problem == "mistyped":
        entries[-1]["observation"]["state"]["score"] = False
    elif problem == "reload":
        entries[2]["reloaded"] = True
    elif problem == "blocked":
        entries[3]["blocked_input"] = {"reason": "disabled"}
    elif problem == "changed_input":
        entries[3]["action"]["key"] = "Digit3"
    elif problem == "plain_repeat":
        scenario.steps[3].key = "Digit2"
        entries[3]["action"] = scenario.steps[3].model_dump()
    elif problem == "passive_gain":
        entries[2]["observation"]["state"] = {"phase": "play", "score": 2}
    elif problem == "unverified":
        entries[3]["check"]["passed"] = False
    elif problem == "budget":
        scenario.steps.extend([scenario.steps[-1]] * 22)
    original = deepcopy(scenario)
    (_, trial), issue = _infer_audio_route(scenario, entries, [1], 1)
    assert issue is None and scenario == original
    labels = [s.label for s in trial.steps if s.purpose is None]
    if problem:
        assert labels == ["出发"]
        return
    assert labels == ["出发", "等待1", "拾取2", "等待2", "拾取3", "等待3", "结算", "重新出发"]
    assert trial.steps[-4].expect.area == "ending"
    restart = trial.steps[-3]
    assert restart.expect.path == "score" and restart.expect.value == 0 and not restart.capture
    assert [s.purpose for s in trial.steps[-2:]] == ["unmute", "core"]


@pytest.mark.parametrize("surface", ["canvas", "img", "cover", "background"])
def test_css_color_filter_on_the_scene_keeps_its_asset_visible(services, tmp_path, surface):
    """A brief brighten after an action filters every pixel. The reference copy must use the same filter."""
    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("滤镜", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    stripes = "".join(f'<rect x="{x}" width="90" height="900" fill="rgb({x%251},{120+x%97},{255-x%251})"/>'
                      for x in range(0, 1440, 90))
    (game / "scene.svg").write_text('<svg xmlns="http://www.w3.org/2000/svg" width="1440" height="900">'
                                    + stripes + '</svg>', "utf8")
    layer = {
        "canvas": """<canvas width="1440" height="900"></canvas><script>window.__ruojingReady=false;
        const img=new Image();img.onload=()=>{const c=document.querySelector("canvas").getContext("2d");
        (function loop(){c.drawImage(img,0,0);requestAnimationFrame(loop)})();window.__ruojingReady=true};
        img.src="scene.svg";</script>""",
        "img": '<img src="scene.svg">',
        "cover": '<img src="scene.svg" style="object-fit:cover">',
        "background": '<section style="background:url(scene.svg) center/cover"></section>',
    }[surface]
    (game / "index.html").write_text("""<!doctype html><meta name="viewport" content="width=device-width">
    <style>main,canvas,img,section{position:fixed;inset:0;width:100%;height:100%;pointer-events:none}
    .lit main{filter:invert(1)}
    .lit main>*{filter:sepia(.33) brightness(1.23)}
    #glow{position:fixed;inset:0;background-image:linear-gradient(transparent,transparent)}</style>
    <main>""" + layer + """</main><div id="glow"></div>
    <script>let mode=0;window.__ruojingInspect=()=>({mode});
    document.onclick=()=>{document.body.className="lit";
      if(++mode===2)document.getElementById("glow").style.background="#fff"}</script>""", "utf8")
    scenario = PlayScenario(name="提亮", steps=[
        dict(action="click", x=100, y=100, label="提亮", capture=True,
             expect=dict(area="progress", path="mode", value=1)),
        dict(action="click", x=100, y=100, label="完全遮挡", capture=True)])
    report = asyncio.run(run_scenario(browser, game, tmp_path / "lit", scenario, production=True,
                                      require_performance=False, require_audio=False))
    assert report["ok"], report["errors"]
    lit, covered = [s["runtime"] for s in report["screenshots"][-2:]]
    assert lit["assets"] == ["scene.svg"] and lit["asset_pixels"]["scene.svg"]["matched"] >= 12
    assert covered["assets"] == []
