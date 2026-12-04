import asyncio
import json
from copy import deepcopy

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.delivery import current_delivery
from ruojing.runtime.agent_delivery import device_evidence, game_contract, verify_agent_delivery
from ruojing.runtime.team import Team


@pytest.mark.parametrize("prompt,stage,expected", [
    ("做一款雨夜送信的平台跳跃游戏", "deliver", True),
    ("Make a playable platformer", None, True),
    ("做一个展示角色的网页", "deliver", False),
    ("只改游戏主菜单的颜色", "deliver", False),
    ("为游戏制作一张海报", "deliver", False),
    ("为我做一款守桥塔防", "deliver", True),
    ("做一款可玩的跑酷游戏，需要背景图", "deliver", True),
    ("将这个创意做成一款视觉小说", "deliver", True),
    ("把屋顶送信做成平台跳跃游戏", "deliver", True),
    ("将这个点子做成塔防游戏", "deliver", True),
    ("把这个故事改编成视觉小说", "deliver", True),
    ("把主角改成会射击的角色", "deliver", False),
    ("把这个创意做成，一款塔防", "deliver", True),
    ("将这个故事改编成, 视觉小说", "deliver", True),
    ("把主菜单改成，暖色配色", "deliver", False),
    ("把角色原画做成，一个展示网页", "deliver", False),
    ("把游戏主菜单改成暖色配色", "deliver", False),
    ("把角色原画做成一个展示网页", "deliver", False),
    ("创建游戏的官网", "deliver", False),
    ("做一个完整游戏", "prototype", False),
])
def test_gate_scope(prompt, stage, expected):
    run = dict(prompt=prompt, mode="agent", creation_stage=stage)
    assert bool(game_contract(dict(engine="web", source="created"), run)) is expected


@pytest.mark.parametrize("prompt", [
    "制作一个完整平台跳跃游戏",
    "把屋顶送信的创意做成一款完整的平台跳跃游戏",
])
def test_static_page_cannot_finish_a_full_game(services, prompt):
    def script(messages, _tools):
        count = len(tool_results(messages))
        if count == 0:
            return reply("", call("read_file", path="index.html"))
        if count == 1:
            return reply("", call("write_file", path="index.html", content="<html><title>fixture</title>fixture</html>"))
        return reply("完成")

    svc = services(script)
    project = svc.storage.create_project("静态反例", "web", "2d")

    async def execute():
        team = Team(svc)
        run = team.start(project["id"], prompt, mode="agent", creation_stage="deliver")
        await team.active[run["id"]]
        assert run["status"] == "incomplete"
        retry = team.start(project["id"], "继续制作", mode="agent")
        await team.active[retry["id"]]
        assert retry["acceptance"] == run["acceptance"] and retry["status"] == "incomplete"
        return run

    run = asyncio.run(execute())
    assert run["status"] == "incomplete"
    assert "engine_validate" in run["error"]
    status, missing = verify_agent_delivery(svc.storage, deepcopy(run), deepcopy(run["tasks"]))
    assert status == "incomplete"
    assert all(term in missing for term in ("engine_validate", "engine_run", "desktop", "mobile"))
    assert not current_delivery(svc.storage, project["id"])["accepted"]


@pytest.mark.parametrize("reserved_verification", [False, True])
def test_final_version_requires_real_browser_input_and_intact_reports(services, monkeypatch, reserved_verification):
    calls = [call("engine_validate"), call("engine_run")]
    for device in ("desktop", "mobile"):
        calls.append(call("play_game", **scenarios(device, ["core"])[0].model_dump()))

    def script(messages, _tools):
        count = len(tool_results(messages))
        if reserved_verification:
            if count == 0:
                result = reply("", call("read_file", path="index.html"))
                result.usage = dict(prompt_tokens=2500, completion_tokens=100)
                return result
            count -= 1
        return reply("", calls[count]) if count < len(calls) else reply("已验证")

    if reserved_verification:
        monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *args, **kwargs: 100)
    svc = services(script)
    project = svc.storage.create_project("双端正例", "web", "2d")
    pid = project["id"]
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    svc.ensure_scaffold(pid)
    seed_game(svc.storage.game_dir(pid), "base")
    tuning = {"version": 1, "parameters": [dict(id=f"test_{i}", name=f"Test {i}", value=1, min=0, max=2, step=1)
                                            for i in range(4)]}
    svc.storage.write_game_file(pid, "tuning.json", json.dumps(tuning))
    team = Team(svc)

    async def execute():
        run = team.start(pid, "交付完整游戏并验证开始、操作、进展、结算和重开", mode="agent",
                         creation_stage="deliver", quality="low", max_run_tokens=4000 if reserved_verification else None)
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] == "completed", run["error"]
    assert current_delivery(svc.storage, pid)["accepted"]
    assert any(v["accepted"] for v in svc.storage.history.list(pid))
    task = run["tasks"][0]
    if reserved_verification:
        assert task["termination_reason"] == "verified_delivery"
        assert len(svc.model.requests) == 1 + len(calls)
    desktop, mobile = task["playtests"]
    assert desktop["revision"] == mobile["revision"] == svc.storage.game_revision(pid)
    for changes in ({"contract_hash": "old"}, {"revision": "old"}, {"run_id": "foreign"}):
        broken = deepcopy(run)
        broken["tasks"][0]["playtests"][1].update(changes)
        assert "mobile" in team._delivery_state(broken)[1]
    broken = deepcopy(run)
    broken["tasks"][0]["playtests"].pop()
    assert team._delivery_state(broken)[0] == "incomplete"
    assert device_evidence("mobile", [{**mobile, "input_actions": ["click"]}])
    assert device_evidence("mobile", [{**mobile, "scenario": {**mobile["scenario"], "entry": "test.html"}}])
    assert device_evidence("mobile", [{**mobile, "scenario": {**mobile["scenario"], "visual_setup": {"scene": "win"}}}])
    path = svc.storage.project_dir(pid) / mobile["directory"] / mobile["screenshots"][0]["file"]
    original = path.read_bytes()
    path.write_bytes(b"invalid")
    assert "截图" in team._delivery_state(run)[1]
    assert not current_delivery(svc.storage, pid)["accepted"]
    path.write_bytes(original)
    assert team._delivery_state(run)[0] == "completed"
    (svc.storage.game_dir(pid) / "new.txt").write_text("revision", encoding="utf-8")
    assert team._delivery_state(run)[0] == "incomplete"
