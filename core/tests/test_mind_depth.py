"""Scene geometry is evidence for a review, not a new acceptance gate."""
import asyncio
from copy import deepcopy

import pytest

from conftest import call, reply, tool_results
from ruojing.mind_scene import canvas_scale, scene_frames, scene_reading
from ruojing.playtesting import PlayScenario, PlayStep, run_scenario
from ruojing.runtime.mind_draft import draft_brief
from ruojing.runtime.mind_delivery import _summary
from test_mind_delivery import create


def route():
    def one(a, b):
        return dict(observation=dict(viewport=dict(width=360, height=720),
                                     canvases=[dict(width=100, height=100), dict(width=240, height=360)],
                                     canvas_rects=[dict(x=0, y=0, width=360, height=720, bitmap=[240, 360])]),
                    runtime=dict(scene_labels=dict(values=[a, b], centres=[[40, 62], [76, 32]], elapsed_ms=150)))
    return dict(ok=True, device="mobile", id="local", steps=[one(7, 12), one(12, 6)],
                scenario=dict(steps=[dict(action="touch"), dict(action="touch")]))


@pytest.mark.parametrize("case", ["normal", "blocked", "error", "false", "setup", "reload", "missing", "wait"])
def test_fixed_labels_are_a_question_in_the_maker_recap(case):
    data = route()
    if case == "blocked":
        data["blocked_inputs"] = [{}]
    if case == "error":
        data["errors"] = ["exception"]
    if case == "false":
        data["ok"] = False
    if case == "setup":
        data["visual_setup"] = True
    if case == "reload":
        data["steps"][1]["reloaded"] = True
    if case == "missing":
        data["steps"].pop()
    if case == "wait":
        data["scenario"]["steps"][1]["action"] = "wait"
    before = deepcopy(data)
    reading, scaling = scene_reading(data), canvas_scale(data)
    assert data == before
    if case != "normal":
        assert reading is None and scaling is None
        return
    assert reading["kind"] == "fixed_labels" and reading["values"] == [[7, 12], [12, 6]]
    assert reading["centres_percent"] == [[40, 62], [76, 32]] and "只测到标记" in reading["guide"]
    assert scaling["x_to_y"] == .75 and scaling["bitmap"] == [240, 360] and scaling["display"] == [360, 720]
    data.update(scene_reading=reading, canvas_scale=scaling)
    stills = [dict(step_index=i, file=f"{i}.png") for i in range(2)]
    assert [p[0] for p in scene_frames(data, stills)] == [0, 1]
    assert not scene_frames(data, stills[:1])
    recap = _summary(data)
    assert recap["ok"] and recap["scene_reading"] == reading and recap["canvas_scale"] == scaling


@pytest.mark.parametrize("case", ["no_bitmap", "outside", "tiny", "malformed", "equal", "rounding",
                                  "transient", "pairing", "one_sample", "old"])
def test_do_not_join_unrelated_backing_and_display_measurements(case):
    data = route()
    box = data["steps"][1]["observation"]["canvas_rects"][0]
    if case == "no_bitmap":
        del box["bitmap"]
    if case == "outside":
        box["x"] = -250
    if case == "tiny":
        box.update(width=50, height=35)
    if case == "malformed":
        box["bitmap"] = [True, float("inf")]
    if case == "equal":
        box["bitmap"] = [720, 1440]
    if case == "rounding":
        box["bitmap"] = [181, 360]
    if case == "transient":
        box["bitmap"] = [241, 360]
    if case == "pairing":
        box["bitmap"] = [0, 0]
    if case in ("one_sample", "old"):
        data["steps"][0].pop("observation")
        if case == "one_sample":
            data["steps"][1]["observation"]["canvas_rects"].append(deepcopy(box))
    if case in ("outside", "tiny", "equal", "rounding", "malformed"):
        data["steps"][0]["observation"]["canvas_rects"] = [deepcopy(box)]
    assert canvas_scale(data) is None


@pytest.mark.parametrize("case", ["moving", "same", "counter", "close", "late", "bad", "invalid", "timed"])
def test_label_handoff_needs_two_separated_stationary_labels_over_an_untimed_input(case):
    data = route()
    b = data["steps"][1]["runtime"]["scene_labels"]
    if case == "moving":
        b["centres"][0][0] += 25
    if case == "same":
        b["values"] = [12, 12]
    if case == "counter":
        b["values"] = [8, 13]
    if case == "close":
        b["centres"] = [[40, 42], [40, 45]]
    if case == "late":
        b["elapsed_ms"] = 1200
    if case == "bad":
        b["centres"] = [None, []]
    if case == "invalid":
        b["values"] = [12, float("nan")]
    if case == "timed":
        data["scenario"]["steps"][0]["at_ms"] = 0
    assert not scene_reading(data)


def test_preview_delivers_actual_in_place_changes_and_only_the_visible_canvas(services):
    def script(messages, tools):
        if tools and len(service.model.requests) == 1:
            return reply("", call("write_file", path="index.html", content="""
                <!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
                <style>canvas{position:fixed;inset:0;width:100%;height:100%}
                .item,button{position:fixed;background:white;padding:12px}</style>
                <canvas hidden width="180" height="360"></canvas><canvas width="240" height="360"></canvas>
                <button id="s" onclick="this.hidden=true;game.hidden=false">启动</button>
                <section hidden id="game">
                <div class="item" style="top:40%;left:20%" id="a">余 7</div>
                <div class="item" style="top:23%;left:65%" id="b">余 9</div>
                <button style="top:80%" id="go" onclick="a.textContent='余 9';b.textContent='余 6'">继续</button>
                </section>"""))
        if tools and len(service.model.requests) == 2:
            return reply("", call("play_game", name="观察", device="mobile", width=360, height=720, steps=[
                dict(label="启动", action="touch", selector="#s", duration_ms=60),
                dict(label="前进", action="touch", selector="#go", duration_ms=60)]))
        return reply("交稿")
    service = services(script)
    service.settings.update({"agent": {"web_game_mind_draft": True}})
    project = service.storage.create_project("预告", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    task = create(service, project)["tasks"][0]
    req = service.model.requests[2]
    results = str(tool_results(req["messages"]))
    assert "fixed_labels" in results and "x_to_y" in results and "0.75" in results
    assert "追踪同一个对象" in str(req["messages"])
    assert task["diagnostics"]["mind_draft"]["scene_prompt_step"] == 3
    assert not task.get("playtests")
    assert len(draft_brief({})) < 400


@pytest.mark.parametrize("device", ["mobile", "desktop"])
def test_untimed_mind_core_samples_before_the_full_still(services, tmp_path, device):
    service = services(lambda *_: pytest.fail("offline"))
    project = service.storage.create_project("中途帧", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = service.storage.game_dir(project["id"])
    game.mkdir(parents=True, exist_ok=True)
    (game / "index.html").write_text("""
      <!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
      <button style="padding:24px">Go</button><script>
        let count=0;
        window.__ruojingInspect=()=>({count});
        function act(){count++;document.body.style.background='teal'}
        document.querySelector('button').onclick=act;
        addEventListener('keydown',e=>{if(e.code==='Digit1')act()});
      </script>""", "utf8")
    args = dict(action="touch", selector="button") if device == "mobile" else dict(action="key", key="Digit1")
    scenario = PlayScenario(name="操作中途", device=device, steps=[
        PlayStep(**args, duration_ms=60, label="执行", burst=True, purpose="core", capture=True,
                 expect=dict(area="controls", path="count", value=1))])
    result = asyncio.run(run_scenario(browser, game, tmp_path / device, scenario, production=True,
                                      require_performance=False, require_audio=False, extra_pages=0, mind_loop="delivery"))
    assert result["ok"] and result.get("browser_runs", 1) == 1
    frames = result["burst"]["sequence"]
    assert [f["file"] for f in frames] == [f"burst-{i}.png" for i in range(1, 5)]
    still = next(f for f in result["screenshots"] if f["file"] == result["steps"][0]["screenshot"])
    assert frames[1]["elapsed_ms"] <= still["elapsed_ms"] <= frames[2]["elapsed_ms"]
