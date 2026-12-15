import asyncio
import json

import pytest

from conftest import reply
from ruojing.art_comparison import art_review_frames, style_check
from ruojing.art_review import ART_RUBRIC
from ruojing.game_production import RUBRIC
from ruojing.playtesting import PlayScenario
from ruojing.runtime.tools import ToolContext
from ruojing.tools import playtest


def route(phase, device="desktop"):
    def press(label, target, key, **kw):
        action = dict(action="key", key=key) if device == "desktop" else dict(action="touch", selector="#" + target)
        return dict(**action, label=label, **kw)

    scenario = PlayScenario(name="gameplay", device=device, steps=[
        press("start", "start", "Enter", expect=dict(area="start", value=phase)),
        dict(action="wait", label="settle"),
        press("choose", "k1", "Digit1", purpose="core", expect=dict(area="controls", path="n", value=1)),
        dict(action="inspect", label="after", purpose="peak", expect=dict(area="progress", path="n", value=1)),
        press("finish", "k2", "Digit2", purpose="climax", expect=dict(area="progress", path="n", value=2)),
    ]).model_dump()
    steps, shots = [], []
    for i, (action, value, n) in enumerate(zip(scenario["steps"], (phase, phase, phase, phase, "end"),
                                                (0, 0, 1, 1, 2), strict=True)):
        state = dict(phase=value, n=n)
        row = dict(index=i, action=action, observation=dict(state=state))
        if action["expect"]:
            row["check"] = dict(**action["expect"], actual=value if not i else n, passed=True,
                                previous="title" if not i else n - 1)
        steps.append(row)
        shots.append(dict(file=f"{i}.png", step_index=i, state=dict(state)))
    return dict(scenario=scenario), shots, dict(scenario=scenario, steps=steps)


@pytest.mark.parametrize("phase", ["play", "choice", "sailing"])
@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_custom_gameplay_requires_real_start_and_observed_action(phase, device):
    entry, shots, report = route(phase, device)
    valid = art_review_frames(entry, shots, report)
    assert valid == {"2.png", "3.png"}
    assert art_review_frames(entry, [shots[3]], report) == {"3.png"}
    assert not art_review_frames(entry, shots, None)
    layers = {k: dict(status="aligned", frame="2.png", reason="同一组画面细线条") for k in ("ui", "scene")}
    assert style_check(layers, shots)["status"] == "unverified"
    assert style_check(layers, shots, art_frames=valid)["status"] == "partial"
    assert style_check(layers, shots[3:], art_frames=valid)["status"] == "unverified"


@pytest.mark.parametrize("phase", ["title", "menu", "pause", "cover", "ending", "end", "done", "complete", "lost", "won"])
def test_non_gameplay_never_becomes_eligible_by_naming_a_start(phase):
    assert not art_review_frames(*route(phase))


@pytest.mark.parametrize("case", ["unchanged", "start_failed", "state_drift", "step_failed", "reloaded",
                                  "blocked", "missing", "wrong_frame", "error", "blank_canvas", "state_error",
                                  "sequence", "bad_index", "no_start_assertion", "ending"])
def test_unverified_custom_phase_cannot_stand_in_for_gameplay(case):
    entry, shots, report = route("choice")
    rows, shot = report["steps"], shots[2]
    if case == "unchanged":
        rows[0]["check"]["previous"] = "choice"
    elif case == "start_failed":
        rows[0]["check"]["passed"] = False
    elif case == "state_drift":
        rows[1]["observation"]["state"]["phase"] = "menu"
    elif case == "step_failed":
        rows[2]["check"]["passed"] = False
    elif case == "reloaded":
        rows[1]["reloaded"] = True
    elif case == "blocked":
        rows[2]["blocked_input"] = True
    elif case == "missing":
        report["steps"] = rows[:2]
    elif case == "wrong_frame":
        shot["state"]["n"] = 2
    elif case == "error":
        rows[1]["error"] = "interrupted"
    elif case == "bad_index":
        shot["step_index"] = True
    elif case == "no_start_assertion":
        entry["scenario"]["steps"][0]["expect"] = None
    elif case == "ending":
        entry["scenario"]["steps"][2]["expect"]["area"] = "ending"
    else:
        shot[case] = True
    assert not art_review_frames(entry, [shot], report)


def test_standard_phase_still_works_without_a_custom_route_and_rejects_state_error():
    entry, shots, _ = route("playing")
    shots[3]["state_error"] = "bad export"
    assert art_review_frames(entry, shots, None) == {"2.png"}


@pytest.mark.parametrize("phase,device", [("play", "desktop"), ("choice", "mobile")])
def test_real_custom_gameplay_reaches_the_optional_review(services, phase, device):
    target = ""

    def script(messages, tools):
        prompt = messages[0]["content"][0]["text"]
        assert "art_rubric" in prompt and target in prompt
        item = dict(score=2, reason="实机目标清晰", frame=target)
        layer = dict(status="aligned", frame=target, reason="同一组画面细线条")
        return reply(json.dumps(dict(observations="局内选择", limitations="仅测试",
                                     production_rubric={k: item for k in RUBRIC},
                                     style_layers=dict(scene=layer, ui=layer),
                                     art_rubric={k: dict(item, score=4) for k in ART_RUBRIC})))

    service = services(script)
    project = service.storage.create_project("局内选帧", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    page = """<!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
    <style>body{background:#246789;color:white}button{padding:24px}</style>
    <button id="start">Start</button><button id="k1">One</button><button id="k2">End</button>
    <h1 id="status">Ready</h1>
    <script>let phase='title',n=0;
    window.__ruojingInspect=()=>({phase,n});
    for(const [i,key] of ['Enter','Digit1','Digit2'].entries()){
      const button=document.querySelectorAll('button')[i];
      button.onclick=()=>{n=i;phase=i===2?'end':'IN_PLAY';
        document.getElementById('status').textContent=phase+' '+n};
      addEventListener('keydown',e=>{if(e.code===key){e.preventDefault();button.click()}});
    }</script>"""
    service.storage.write_game_file(pid, "index.html", page.replace("IN_PLAY", phase))
    ctx = ToolContext(service, pid, role="web_engineer", run_id="run_art", task_id="task_art", state=dict(
        game_production=dict(mode="agent", gates=["visual"], playtest_polish=True, silent=True)))
    scenario = PlayScenario.model_validate(route(phase, device)[0]["scenario"])
    for step in scenario.steps:
        step.capture = True

    async def execute():
        nonlocal target
        entry, _ = await playtest.record_playtest(ctx, scenario)
        assert entry["ok"], entry["errors"]
        target = next(s["file"] for s in entry["screenshots"] if s["step_index"] == 2)
        await playtest.review_playtest(ctx, playtest.VisualReviewArgs(evidence_id=entry["id"], focus="选择反馈"))
        saved = playtest.verify_playtest_files(service.storage, pid, entry)
        review = saved["visual_review"]
        assert review["style_check"]["status"] == "partial"
        assert review["art_rubric"]["composition"]["frame"] == target
        assert len(service.model.requests) == 1

    asyncio.run(execute())
