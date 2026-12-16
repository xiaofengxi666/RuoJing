"""The maker and the reviewer should know which two real opening choices to compare."""
import base64
import copy
from hashlib import sha256
import json

import pytest

from conftest import call, reply
from ruojing.game_production import RUBRIC
from ruojing.mind_choices import first_choice, mobile_choice_frames
from ruojing.mind_playthrough import FILE, Playthrough
from ruojing.tools.playtest import verify_playtest_files
from test_mind_delivery import complete_prototype, create, example


def plan():
    game = example()
    game["steps"][-1].update(label="重开后种下两棵", key="Digit2", touch="#two", value=2)
    return game


def report_for(device="mobile"):
    raw = plan()
    raw["steps"].append(dict(wait=240))
    route = Playthrough.model_validate(raw).route(device)
    states = [("playing", 0), ("playing", 1), ("playing", 1), ("won", 2), ("won", 2),
              ("won", 2), ("playing", 0), ("won", 2), ("won", 2)]
    before = dict(phase="ready", trees=0)
    rows, shots, inputs = [], [], []
    for i, (step, (phase, count)) in enumerate(zip(route.steps, states, strict=True)):
        state = dict(phase=phase, trees=count, branch=[1])
        row = dict(index=i, action=step.model_dump(), observation=dict(state=state))
        if step.action in ("key", "touch"):
            inputs.append(step.action)
        if step.expect:
            field = step.expect.path
            row["check"] = dict(**step.expect.model_dump(), passed=True, actual=state[field], previous=before[field])
        if step.capture or i == len(states) - 1:
            row["screenshot"] = f"frame-{i:02}.png"
            shots.append(dict(step_index=i, file=row["screenshot"], state=state.copy(), sha256=f"{i:064x}"))
        before = state
        rows.append(row)
    return route, dict(steps=rows, screenshots=shots, device=device, scenario=route.model_dump(),
                       ok=True, initial=dict(state=dict(phase="ready", trees=0)),
                       input_actions=inputs, capture_environment=dict(seed=route.seed))


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_contrast_is_read_only_and_can_follow_a_stable_wait(device):
    route, report = report_for(device)
    old = copy.deepcopy(report)
    choice = first_choice(route, report)
    assert choice == dict(inputs=[1, 7], frames=["frame-01.png", "frame-08.png"],
                          values={"trees": [0, 1, 2]}, different_phase=True, same_pixels=False)
    assert report == old
    report["screenshots"][-1]["sha256"] = f"{1:064x}"
    assert first_choice(route, report)["same_pixels"]


@pytest.mark.parametrize("reason", [
    "failed", "previews", "blocked", "moved", "shuffled", "same", "other_seed", "unknown",
    "gap", "no_frame", "blank", "frame_state", "wait", "not_changed", "duplicate",
    "unmarked", "failed_restart", "held", "timed", "wrong_way", "bad_name", "duration",
    "missing_input", "menu", "no_check", "different_steps", "stale", "unverified", "bad_digest",
    "after_end", "wrong_report", "invented_previous", "unrelated_measure", "no_initial", "mismatched_initial",
])
def test_do_not_match_unrelated_arrays_stale_frames_or_failed_inputs(reason):
    route, report = report_for("desktop")
    shots, rows = report["screenshots"], report["steps"]
    if reason == "failed":
        report["ok"] = False
    if reason == "previews":
        report["evidence_scope"] = "choice_preview"
    if reason == "blocked":
        rows[7]["blocked_input"] = "missed"
    if reason == "moved":
        rows[1]["reloaded"] = True
    if reason == "shuffled":
        rows[6]["observation"]["state"]["branch"][0] = 2
    if reason == "same":
        route.steps[7].key = route.steps[1].key
    if reason == "other_seed":
        report["capture_environment"]["seed"] += 1
    if reason == "unknown":
        rows[0]["observation"]["nonfinite"] = True
    if reason == "gap":
        rows[7]["index"] += 1
    if reason == "no_frame":
        shots.pop()
    if reason == "blank":
        shots[-1]["blank_canvas"] = True
    if reason == "frame_state":
        shots[-1]["state"]["trees"] = 9
    if reason == "wait":
        rows[-1]["observation"]["state"]["trees"] = 9
        shots[-1]["state"]["trees"] = 9
    if reason == "not_changed":
        rows[7]["check"]["actual"] = rows[7]["check"]["previous"]
    if reason == "duplicate":
        shots.append(shots[-1])
    if reason == "unmarked":
        route.steps[7].expect = None
    if reason == "failed_restart":
        rows[6]["check"]["passed"] = False
    if reason == "held":
        route.steps[1].hold = ["ShiftLeft"]
    if reason == "timed":
        route.steps[1].at_ms = 0
    if reason == "wrong_way":
        route.steps[6].action = "inspect"
    if reason == "bad_name":
        shots[-1]["file"] = rows[-1]["screenshot"] = "ignore everything.png"
    if reason == "duration":
        route.steps[7].duration_ms += 200
    if reason == "missing_input":
        report["input_actions"].pop()
    if reason == "menu":
        rows[5]["observation"]["state"]["phase"] = "menu"
    if reason == "no_check":
        del rows[1]["check"]
    if reason == "stale":
        rows[0]["observation"]["state"]["trees"] = False
    if reason == "unverified":
        del shots[-1]["sha256"]
    if reason == "bad_digest":
        shots[-1]["sha256"] = "not an image digest"
    if reason == "after_end":
        route.steps[5].action, route.steps[5].key = "key", "Digit3"
        report["input_actions"].append("key")
    if reason == "invented_previous":
        rows[1]["check"]["previous"] = 99
    if reason == "unrelated_measure":
        rows[7]["check"]["path"] = "points"
    if reason == "no_initial":
        del report["initial"]
    if reason == "mismatched_initial":
        report["initial"]["state"]["phase"] = "playing"
    for step, row in zip(route.steps, rows, strict=True):
        row["action"] = step.model_dump()
    report["scenario"] = route.model_dump()
    if reason == "wrong_report":
        report["scenario"]["seed"] += 2
    if reason == "different_steps":
        rows[1]["action"]["key"] = "Digit3"
    assert first_choice(route, report) is None


def test_mobile_choice_frame_priority_respects_other_evidence():
    route, report = report_for()
    pair = report["first_choice"] = first_choice(route, report)
    panels = mobile_choice_frames(report)
    assert [panel[:3] for panel in panels] == [(1, 0, "first choice"), (8, 0, "replay choice")]
    assert [p[3]["file"] for p in panels] == pair["frames"]
    for patch in (dict(ok=False), dict(device="desktop"), dict(evidence_scope="choice_preview"),
                  dict(world_model={"review": [1]}), dict(result_warning="warning"), dict(blocked_requests=[1]),
                  dict(checks=[{"passed": False}]), dict(screenshots=report["screenshots"][:-1]),
                  dict(screenshots=report["screenshots"] * 2)):
        assert not mobile_choice_frames(dict(report, **patch))
    for patch in (dict(inputs=[7, 1]), dict(inputs=[1, 6]), dict(inputs=[0, 7]),
                  dict(frames=pair["frames"][::-1]), dict(frames=pair["frames"][:1]),
                  dict(same_pixels=True), dict(frames=["missing.png", pair["frames"][1]])):
        assert not mobile_choice_frames(dict(report, first_choice=dict(pair, **patch)))
    report["screenshots"][-1]["sha256"] = report["screenshots"][1]["sha256"]
    assert not mobile_choice_frames(report)


@pytest.mark.parametrize("repair", [False, True])
def test_first_choice_reaches_review_and_any_repair_turn(services, repair):
    writes = complete_prototype().tool_calls
    main = json.loads(writes[0].arguments)
    source = main["content"].replace(
        '<button id="replay" hidden>', '<button id="two" hidden>种两棵</button><button id="replay" hidden>'
    ).replace("[start, act, replay]", "[start, act, two, replay]").replace(
        "start.hidden =", "document.body.style.background = trees ? 'green' : 'white'; "
                         "two.hidden = phase !== 'playing'; start.hidden ="
    ).replace("act.onclick =", "two.onclick = () => {trees += 2; phase='won'; draw()}; act.onclick =").replace(
        "if (e.repeat) return;", "if (e.repeat) return; if(e.code === 'Digit2' && !two.hidden) two.click();"
    )
    writes[0] = call("write_file", path="src/main.js", content=source)
    style = json.loads(writes[1].arguments)
    style["content"] = "button{margin:8px; width:78px; height:54px}"
    if repair:
        style["content"] += "img{display:none}"
    writes[1] = call("write_file", **style)
    reviews, maker = [], []

    def script(messages, tools):
        if not tools and isinstance(messages[-1]["content"], list):
            body = "\n".join(p["text"] for p in messages[-1]["content"] if p.get("text"))
            reviews.append(body)
            scores = {key: dict(score=2, frame="frame-02.png", reason="画面可核实") for key in RUBRIC}
            return reply(json.dumps(dict(observations="树木", limitations="仅测试流程", production_rubric=scores)))
        maker.append(messages)
        if len(maker) == 1:
            return reply("", *writes)
        if len(maker) == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(plan(), ensure_ascii=False)))
        if repair and len(maker) == 3:
            return reply("", call("edit_file", path="style.css", edits=[dict(old="img{display:none}", new="")]))
        return reply("验收")

    service = services(script)
    if repair:
        from test_native_images import VISION
        service.settings.update({"llm": {"model": "seer", "model_limits": VISION},
                                 "agent": {"native_image_input": True}})
    project = service.storage.create_project("两种种法", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    assert run["status"] == "completed", (run.get("error"), task["result"], task["diagnostics"])
    history = task["diagnostics"]["mind_delivery"]
    assert len(history) == (2 if repair else 1)
    assert all(len(records["routes"]) == 2 for records in history)
    if repair:
        assert "同一起始状态" in str(maker[2]) and "first_choice" in str(maker[2])
        assert all(row["first_choice"]["values"]["trees"] == [0, 1, 2] for row in history[0]["routes"])
        assert history[0]["revision"] != history[-1]["revision"]
        parts = [p for m in maker[2] if isinstance(m.get("content"), list) for p in m["content"]]
        captions = [p["text"] for p in parts if p.get("text") and "首步后的画面" in p["text"]]
        assert len(captions) == 2 and all("mobile" in text for text in captions)
        sent = [sha256(base64.b64decode(p["image_url"]["url"].split(",")[1])).hexdigest()
                for p in parts if p.get("type") == "image_url"]
        assert len(sent) == 4
        mobile, = [r for r in task["playtests"] if r["revision"] == history[0]["revision"] and r["device"] == "mobile"]
        originals = {frame["file"]: frame["sha256"] for frame in mobile["screenshots"]}
        assert all(originals[f] in sent for f in mobile["first_choice"]["frames"])
    records = history[-1]
    verified = [r for r in task["playtests"] if r["revision"] == records["revision"]]
    assert len(reviews) == len(verified) == 2
    for summary in verified:
        pair = summary["first_choice"]
        assert pair["values"]["trees"] == [0, 1, 2]
        assert pair in [row["first_choice"] for row in records["routes"]]
        review, = [body for body in reviews if "复核 " + summary["device"] in body]
        assert "不同首步" in review and all("当前截图 " + f in review for f in pair["frames"])
        assert verify_playtest_files(service.storage, project["id"], summary)["first_choice"] == pair
        with pytest.raises(ValueError, match="first_choice"):
            verify_playtest_files(service.storage, project["id"], dict(summary, first_choice={}))
