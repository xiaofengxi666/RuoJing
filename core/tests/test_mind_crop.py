"""Keep a wide mobile scene as a review hint, separate from visual and asset gates."""
from copy import deepcopy
import json

import pytest

from conftest import reply, tool_results
from ruojing.mind_scene import scene_crop
from ruojing.runtime.mind_delivery import _summary
from test_mind_delivery import create, prototype


def sample():
    def frame(index):
        layer = dict(path="assets/stage.svg", kind="canvas", rect=[-450, 0, 750, 490])
        return dict(step_index=index, width=300, height=640,
                    runtime=dict(assets=["assets/stage.svg"], wide_layers=[layer]))
    return dict(ok=True, device="mobile", id="example", scenario=dict(steps=[dict(action="touch") for _ in range(2)]),
                steps=[{}, {}], screenshots=[frame(-1), frame(0), frame(1)])


def test_wide_scene_hint_uses_two_confirmed_actions_and_no_user_text():
    report = sample()
    original = deepcopy(report)
    hint = scene_crop(report)
    assert report == original and hint["width_percent"] == 25
    assert hint["steps"] == [0, 1] and hint["layer"] == "canvas"
    assert "stage.svg" not in str(hint) and "可保留" in hint["guide"]
    assert _summary(dict(report, scene_crop=hint))["scene_crop"] == hint


@pytest.mark.parametrize("case", ["other_asset", "unconfirmed", "transient", "shift", "narrow", "short",
                                  "one_side", "wait", "timed", "desktop", "failed", "reload", "burst",
                                  "wrong_kind", "invalid", "missing", "bad_size", "old", "blocked", "bad_assets",
                                  "bad_layers"])
def test_no_crop_hint_from_incomplete_or_inconsistent_evidence(case):
    report = sample()
    last = report["screenshots"][-1]
    runtime = last["runtime"]
    layer = runtime["wide_layers"][0]
    if case == "other_asset":
        layer["path"] = "other.png"
        runtime["assets"] = ["other.png"]
    elif case == "unconfirmed":
        runtime["assets"] = []
    elif case == "transient":
        report["screenshots"].pop()
    elif case == "shift":
        layer["rect"] = [-320, 0, 880, 490]
    elif case in ("short", "one_side", "narrow"):
        for frame in report["screenshots"]:
            frame["runtime"]["wide_layers"][0]["rect"] = {
                "one_side": [0, 0, 1200, 490], "short": [-450, 0, 750, 30], "narrow": [-100, 0, 400, 490]}[case]
    elif case == "wait":
        report["scenario"]["steps"][0]["action"] = "wait"
    elif case == "timed":
        report["scenario"]["steps"][1]["at_ms"] = 0
    elif case == "desktop":
        report["device"] = "desktop"
    elif case == "failed":
        report["ok"] = False
    elif case == "reload":
        report["steps"][0]["reloaded"] = True
    elif case == "burst":
        last["sequence"] = [{}]
    elif case == "wrong_kind":
        layer["kind"] = "img"
    elif case == "invalid":
        layer["rect"][0] = float("nan")
    elif case == "missing":
        runtime["wide_layers"] = [None, {}]
    elif case == "bad_size":
        last["width"] = True
    elif case == "bad_assets":
        runtime["assets"] = "assets/stage.svg"
    elif case == "bad_layers":
        runtime["wide_layers"] = None
    elif case == "old":
        del runtime["wide_layers"]
    else:
        report["blocked_inputs"] = [{}]
    assert scene_crop(report) is None


@pytest.mark.parametrize("guidance,covered", [(True, False), (False, False), (True, True)])
def test_automatic_phone_preview_reports_a_wide_picture_only_with_guidance_and_visibility(services, guidance, covered):
    def script(messages, tools):
        if not tools or len(service.model.requests) != 1:
            return reply("结束")
        writes = prototype()
        for call in writes.tool_calls:
            args = json.loads(call.arguments)
            if args["path"] == "src/main.js":
                args["content"] += """
                    const scene = document.createElement('img');
                    scene.src = 'assets/tree.svg';
                    document.body.prepend(scene);
                """
            if args["path"] == "style.css":
                args["content"] += """
                    body {margin:0; overflow:hidden}
                    img {position:fixed; top:180px; width:1280px; height:320px; left:50%; transform:translateX(-50%)}
                    button {position:relative; z-index:2}
                """
                if covered:
                    args["content"] += "body::after{content:'';position:fixed;inset:150px 0 0;background:#fff}"
            if args["path"] == "assets/tree.svg":
                args["content"] = ('<svg xmlns="http://www.w3.org/2000/svg" width="1280" height="320">'
                                   '<rect width="1280" height="320" fill="navy"/></svg>')
            call.arguments = json.dumps(args)
        return writes

    service = services(script)
    service.settings.update({"agent": {"web_game_mind_preview_guidance": guidance}})
    project = service.storage.create_project("手机构图", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    task = create(service, project)["tasks"][0]
    assert task["diagnostics"]["mind_preview"]["ok"]
    view = json.loads(tool_results(service.model.requests[1]["messages"])[-1])
    assert ("scene_crop" in view) == (guidance and not covered)
    if guidance and not covered:
        assert view["scene_crop"]["width_percent"] == 25 and view["page_budget"]["used"] == 1
    assert not task.get("playtests")
