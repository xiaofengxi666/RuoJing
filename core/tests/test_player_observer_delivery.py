"""Verify the opt-in observer through a real Web delivery and a scripted model."""
import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.delivery import current_delivery
from ruojing.game_production import RUBRIC
from ruojing.llm import LLMError
from ruojing.mind_playthrough import FILE
from ruojing.player_prediction import PROMPT
from ruojing.runtime.team import Team
from ruojing.tools.playtest import verified_playtest_report
from test_mind_delivery import complete_prototype, create, example


@pytest.mark.parametrize("mode", ["enabled", "offline", "disabled"])
def test_observer_at_completed_web_delivery(services, mode):
    step = 0
    observed = []

    def script(messages, tools):
        nonlocal step
        if not tools and isinstance(messages[-1]["content"], list):
            if messages[-1]["content"][0].get("text") == PROMPT:
                observed.append(messages)
                if mode == "offline":
                    raise LLMError("服务不可用", code="quota_exceeded")
                item = dict(key="Space", cue="种树按钮", effect="增加一棵树",
                            number=dict(field="total", before=0, after=1))
                return reply(json.dumps(dict(predictions=[item])))
            scores = {key: dict(score=2, frame="frame-02.png", reason="已种一棵树") for key in RUBRIC}
            return reply(json.dumps(dict(observations="可见树木", limitations="静态图", production_rubric=scores)))
        step += 1
        if step == 1:
            writes = complete_prototype().tool_calls
            main = json.loads(writes[0].arguments)
            main["content"] = main["content"].replace("({phase, trees})", "({phase, trees, total:trees})").replace(
                "start.hidden =", "document.body.style.background = trees ? 'green' : 'white'; start.hidden =")
            writes[0] = call("write_file", **main)
            return reply("", *writes)
        if step == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(example(), ensure_ascii=False)))
        return reply("已完成")

    svc = services(script)
    svc.settings.update({"agent": {"web_player_observer": mode != "disabled", "web_delivery_polish": False},
                         "llm": {"vision_model": "qwen-vl-max"}})
    project = svc.storage.create_project("预测种树", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(svc, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    assert run["status"] == "completed", (run.get("error"), task.get("error"), task.get("result"))
    mobile = next(p for p in task["playtests"] if p["device"] == "mobile" and p.get("visual_review"))
    report = verified_playtest_report(svc.storage, project["id"], mobile["id"], mobile["report_sha"])
    assert ("input_button" in report["steps"][1]) == (mode != "disabled")
    audit = task["diagnostics"].get("player_observer")
    if mode == "disabled":
        assert not observed and not audit
        return
    assert len(observed) == 1, audit
    assert len(observed[0]) == 1 and len(observed[0][0]["content"]) == 2
    if mode == "offline":
        assert audit["reason"] == "model" and "observations" not in audit
        return
    assert audit["source"]["device"] == "desktop" and audit["source"]["frame"] == "before-burst.png"
    assert audit["status"] == "compared" and audit["observations"][0]["status"] == "match", audit
    assert any(p["id"] == audit["source"]["evidence_id"] and p["revision"] == audit["revision"] for p in task["playtests"])


def test_observer_on_default_free_creation_without_gamemind(services):
    from test_free_delivery import GAME, route, run_game

    calls = 0
    observer_requests = []

    def script(messages, tools):
        nonlocal calls
        if not tools:
            if messages[-1]["content"][0]["text"] == PROMPT:
                observer_requests.append(messages)
                return reply('{"predictions":[]}')
            return reply(json.dumps(dict(observations="可见点灯按钮和灯数", limitations="静态图", issues=[])))
        calls += 1
        if calls == 1:
            return reply("", call("write_file", path="src/main.js", content=GAME),
                         call("write_file", path="style.css", content="button{margin:30px;padding:25px}"))
        if calls == 2:
            return reply("", route("desktop"), route("mobile"))
        return reply("点灯后可重开。")

    svc = services(script)
    svc.settings.update(dict(agent=dict(web_player_observer=True, native_image_input=False),
                             llm=dict(model="fixture", vision_model="observer")))
    run = run_game(svc)
    task = run["tasks"][0]
    assert run["status"] == "completed", run.get("error")
    assert run["game_production"]["autonomous"] and current_delivery(svc.storage, run["project_id"])["accepted"]
    audit = task["diagnostics"]["player_observer"]
    assert len(observer_requests) == 1 and audit["status"] == "abstained", audit
    assert len(task["playtests"]) == 2
    assert "predictions" not in task["result"]


@pytest.mark.parametrize("mode", ["enabled", "disabled", "missing_mobile"])
def test_plain_final_response_preserves_text_and_observes_only_accepted_game(services, mode):
    actions = [call("engine_validate"), call("engine_run")]
    for device in ("desktop", "mobile"):
        if device == "mobile" and mode == "missing_mobile":
            continue
        route = scenarios(device, ["core"])[0].model_dump()
        route["steps"][1]["capture"] = True
        actions.append(call("play_game", **route))
    requests = []
    final = "两步向右，再向下两步即可获胜。"

    def script(messages, tools):
        if not tools and isinstance(messages[0]["content"], list):
            requests.append(messages)
            return reply('{"predictions":[]}')
        index = len(tool_results(messages))
        return reply("", actions[index]) if index < len(actions) else reply(final)

    svc = services(script)
    svc.settings.update({"agent": {"web_player_observer": mode != "disabled", "web_delivery_polish": False},
                         "llm": {"vision_model": "qwen-vl-max"}})
    project = svc.storage.create_project("文字收尾", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    seed_game(svc.storage.game_dir(pid), "base")
    tuning = [dict(id=f"test_{i}", name=f"Test {i}", value=1, min=0, max=2, step=1) for i in range(4)]
    svc.storage.write_game_file(pid, "tuning.json", json.dumps(dict(version=1, parameters=tuning)))
    team = Team(svc)

    async def execute():
        run = team.start(pid, "交付完整游戏并验证开始、操作、进展、结算和重开", mode="agent",
                         creation_stage="deliver", quality="low")
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert not run["game_production"].get("autonomous")
    assert task["termination_reason"] == "final_response", (run.get("error"), task.get("error"))
    assert task["result"] == final
    assert (run["status"] == "completed") == (mode != "missing_mobile"), run.get("error")
    assert current_delivery(svc.storage, pid)["accepted"] == (mode != "missing_mobile")
    audit = task["diagnostics"].get("player_observer")
    if mode == "enabled":
        assert len(requests) == 1 and requests[0][0]["content"][0]["text"] == PROMPT, audit
        assert audit["status"] == "abstained"
    else:
        assert not requests and not audit
