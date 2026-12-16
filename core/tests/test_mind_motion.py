"""Check that the scene workflow actually reaches the maker within its existing preview budget."""
import base64
from copy import deepcopy
import hashlib
import json

import pytest

from conftest import call, reply
from ruojing.mind_scene import HANDOFF, STAGING
from ruojing.runtime.mind_draft import draft_brief
from ruojing.runtime.playtest_images import _draft_motion
from ruojing.runtime.web_creation import mind_brief, preview_review
from test_mind_delivery import create


def test_scene_workflow_preserves_the_opening_and_preview_switches():
    for silent in (True, False):
        draft = draft_brief(dict(silent=silent))
        assert len(draft) < 400
        assert STAGING in draft and HANDOFF in draft and "burst=true" in draft
        assert "主体、目标和路径" in draft and "同一对象" in draft
        for art in (False, True):
            plain = mind_brief(silent=silent, art_guidance=art)
            assert (STAGING in plain) == art and HANDOFF in plain
        handoff = mind_brief(silent=silent, delivery=True)
        assert STAGING not in handoff and HANDOFF not in handoff
    assert "主体占位" in preview_review(True) and "主体占位" not in preview_review(False)


@pytest.mark.parametrize("case", ["ok", "blocked", "timed", "failed", "short", "crossed",
                                  "missing", "wait_only", "unrequested", "reversed"])
def test_draft_motion_cannot_join_two_actions_or_replace_a_failure(case):
    steps = [dict(action="key"), dict(action="touch", burst=True), dict(action="wait"), dict(action="wait")]
    burst = dict(step_index=1, before={"file":"a"}, sequence=[{"file":str(i)} for i in range(4)])
    data = dict(ok=True, scenario=dict(steps=steps), checks=[],
                screenshots=[dict(step_index=0), dict(step_index=2), dict(step_index=3), burst])
    if case == "blocked":
        data["blocked_inputs"] = [1]
    if case == "timed":
        steps[0]["at_ms"] = 0
    if case == "failed":
        data["checks"] = [dict(step=1, passed=False)]
    if case == "short":
        burst["sequence"].pop()
    if case == "crossed":
        steps[2]["action"] = "key"
    if case == "missing":
        del burst["before"]
    if case == "wait_only":
        steps[1]["action"] = "wait"
    if case == "unrequested":
        steps[1]["burst"] = False
    if case == "reversed":
        data["screenshots"].reverse()
    previous = deepcopy(data)
    panels = _draft_motion(data)
    assert previous == data
    expected = [(1, "motion"), (3, "after wait")] if case in ("ok", "reversed") else (
        [(1, "motion")] if case == "crossed" else [])
    assert [(index, tag) for index, _, tag, _ in panels] == expected


def test_two_device_draft_sends_the_same_action_sequence_and_wait_on_next_turn(services):
    schemas = []

    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("write_file", path="index.html", content="""
                <!doctype html><meta name="viewport" content="width=device-width,initial-scale=1">
                <style>button{padding:20px}#fruit{position:absolute;top:30%;left:10%;font-size:30px}</style>
                <button id="openGame">开始</button><button id="pick" hidden>采摘</button>
                <div id="fruit" hidden>橙</div><script>
                openGame.onclick=()=>{openGame.hidden=true;pick.hidden=fruit.hidden=false};
                pick.onclick=()=>{fruit.animate([{left:'10%'},{left:'70%'}],{duration:600,fill:'forwards'});
                    setTimeout(()=>fruit.textContent='已收获',650)};
                onkeydown=e=>{if(e.key==='Enter')openGame.click();if(e.key==='1')pick.click()};
                </script>"""))
        if n == 2:
            tool = next(t["function"] for t in tools if t["function"]["name"] == "play_game")
            schemas.append(deepcopy(tool))
            def trial(device):
                start, choose = (dict(action="key", key="Enter"), dict(action="key", key="Digit1")) if device == "desktop" else (
                    dict(action="touch", selector="#openGame"), dict(action="touch", selector="#pick"))
                return call("play_game", name="采摘"+device, device=device, steps=[
                    dict(**start, label="开场", capture=True, duration_ms=60),
                    dict(**choose, label="采摘", burst=True, duration_ms=60),
                    dict(action="wait", label="等待落篮", duration_ms=800, capture=True)])
            return reply("", trial("desktop"), trial("mobile"))
        return reply("结束本地试验")

    service = services(script)
    service.settings.update({"llm": {"model":"seer", "model_limits":[
        {"pattern":"seer","context_window":200000,"max_output":4096,"vision":True}]},
        "agent":{"native_image_input":True,"web_game_mind_draft":True}})
    project = service.storage.create_project("采摘", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个采摘水果的静音小游戏。")
    fields = schemas[0]["parameters"]["properties"]["steps"]["items"]["properties"]
    assert "burst" in fields and "purpose" not in fields and "expect" not in fields
    req = service.model.requests[2]["messages"]
    assert STAGING in service.model.requests[0]["messages"][0]["content"]
    parts = [item for m in req if isinstance(m.get("content"), list) for item in m["content"]]
    images = [base64.b64decode(p["image_url"]["url"].split(",",1)[1]) for p in parts if p["type"]=="image_url"]
    assert len(images) == 4
    labels = "".join(p["text"] for p in parts if p["type"]=="text")
    assert labels.count("连续四帧拼图") == 2 and labels.count("等待后实拍") == 2
    assert labels.count("允许多目标") == 2 and labels.count("未拍到的变化保留待确认") == 2
    task = run["tasks"][0]
    previews = task["diagnostics"]["mind_draft"]["previews"]
    assert len(previews) == 2 and not task.get("playtests")
    expected = []
    for info in previews:
        root = service.storage.project_dir(project["id"]) / "runtime/playtests" / info["id"]
        report = json.loads((root/"report.json").read_bytes())
        assert report["ok"] and report["evidence_scope"]=="choice_preview" and report.get("browser_runs",1)==1
        sheet = next(s for s in report["screenshots"] if s.get("sequence"))
        still = next(s for s in report["screenshots"] if s["step_index"]==2)
        assert sheet["before"]["file"] and len(sheet["sequence"])==4
        assert info["motion_sampling"] == report["motion_sampling"]
        assert info["motion_sampling"]["step_index"] == 1
        assert info["motion_sampling"]["samples_ms"] == [
            row["elapsed_ms"] - sheet["sequence"][0]["elapsed_ms"] for row in sheet["sequence"]]
        assert "已收获" in report["steps"][2]["observation"]["text"]
        assert sheet["sequence"][1]["elapsed_ms"] < still["elapsed_ms"]
        expected.extend([sheet["sha256"], still["sha256"]])
    assert [hashlib.sha256(b).hexdigest() for b in images] == expected
