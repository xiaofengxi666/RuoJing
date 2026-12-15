import asyncio
import json
from copy import deepcopy

import pytest

from conftest import call, reply, tool_results
from ruojing.benchmark import scenarios, seed_game
from ruojing.delivery import current_delivery
from ruojing.runtime.agent_delivery import device_evidence, game_contract, verify_agent_delivery
from ruojing.runtime.team import Team
from ruojing.quality_routes import requested_routes, route_specs
from ruojing.web_quality_benchmark import fixture_routes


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


def test_saved_choices_compare_inputs_not_evidence_labels(tmp_path):
    assert requested_routes("完整游戏，桌面和手机均能玩") is None
    assert requested_routes("mobile A/B routes") is None
    policy = requested_routes('桌面与手机各自走 A、B 路线，expect.path="x"')
    assert policy == {"metric": "x", "seed": 123}
    fixture_routes(tmp_path)
    path = tmp_path / "quality-routes.json"
    data = json.loads(path.read_text("utf-8"))
    path.write_text(json.dumps({"desktop": data["desktop"]}), "utf-8")
    assert set(route_specs(tmp_path, policy, 123, devices=("desktop",))) == {"desktop-A", "desktop-B"}
    with pytest.raises(ValueError, match="mobile"):
        route_specs(tmp_path, policy, 123)
    other = deepcopy(data["desktop"]["A"])
    other[0].update(purpose="core", burst=True)
    other[0]["label"] += " other label"
    data["desktop"]["B"] = other
    path.write_text(json.dumps(data), "utf-8")
    with pytest.raises(ValueError, match="desktop.*相同"):
        route_specs(tmp_path, policy, 123)


def test_manual_replay_uses_saved_seed_and_keeps_pages_for_other_branches(services):
    from ruojing.quality_routes import match_saved_choice
    from ruojing.runtime.tools import ToolContext, ToolFailure
    from ruojing.tools.player_strategies import compare_player_strategies
    from ruojing.tools.playtest import (available_playtest_pages, record_playtest, saved_choices_for_playtest,
                                        verify_playtest_files)
    from scripts.verify_player_strategies import request

    svc = services(lambda *_: pytest.fail("离线路线回放无需模型"))
    project = svc.storage.create_project("保留回放额度", "web", "2d")
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    pid = project["id"]
    svc.ensure_scaffold(pid)
    game = svc.storage.game_dir(pid)
    seed_game(game, "base")
    fixture_routes(game)
    manifest = game / "quality-routes.json"
    data = json.loads(manifest.read_text("utf-8"))
    for pair in data.values():
        pair["A"] = {"steps": pair["A"], "audio_check": {}}
    manifest.write_text(json.dumps(data), "utf-8")
    requirement = dict(metric="x", seed=123)
    routes = route_specs(game, requirement, 123)
    ctx = ToolContext(svc, pid, run_id="run_fixture", state=dict(agent_game_gate=True, used_playtest_pages=6,
        game_production=dict(gates=["audio"], choice_routes=requirement)))
    revision = svc.storage.game_revision(pid)
    manual = routes["desktop-B"].model_copy(update=dict(name="作者自命名的桌面路线", seed=None))
    assert available_playtest_pages(ctx, routes, revision) == 0
    assert available_playtest_pages(ctx, routes, revision, scenario=routes["desktop-A"]) == 2
    for change in (dict(seed=42), dict(width=640), dict(steps=manual.steps[:-1])):
        extra = manual.model_copy(update=change)
        assert match_saved_choice(extra, routes) is extra
        with pytest.raises(ToolFailure, match="预留"):
            asyncio.run(record_playtest(ctx, extra))
    summary, _ = asyncio.run(record_playtest(ctx, manual))
    report = verify_playtest_files(svc.storage, pid, summary)
    assert report["ok"] and report["name"] == "desktop-B" and report["capture_environment"]["seed"] == 123
    assert report["scenario"] == routes["desktop-B"].model_dump()
    assert ctx.state["used_playtest_pages"] == 7
    assert available_playtest_pages(ctx, routes, revision) == 0
    assert available_playtest_pages(ctx, routes, revision, scenario=routes["desktop-A"]) == 2
    assert available_playtest_pages(ctx, routes, revision, scenario=routes["desktop-B"]) == 0
    assert available_playtest_pages(ctx, routes, "different-revision") == 0
    assert available_playtest_pages(ctx, routes, "different-revision", scenario=routes["desktop-A"]) == 2
    ctx.state["used_playtest_pages"] = 11
    with pytest.raises(ToolFailure, match="额度"):
        asyncio.run(record_playtest(ctx, routes["mobile-A"]))
    summary, _ = asyncio.run(record_playtest(ctx, routes["mobile-B"]))
    assert summary["ok"] and ctx.state["used_playtest_pages"] == 12

    manifest.write_text(json.dumps({"desktop": data["desktop"]}), "utf-8")
    ctx = ToolContext(svc, pid, run_id="run_partial", state=dict(agent_game_gate=True, used_playtest_pages=9,
        game_production=dict(gates=["audio"], choice_routes=requirement)))
    partial = saved_choices_for_playtest(ctx, game)
    assert set(partial) == {"desktop-A", "desktop-B"}
    assert available_playtest_pages(ctx, partial, svc.storage.game_revision(pid), scenario=routes["mobile-B"]) == 0
    with pytest.raises(ToolFailure, match="复验保存路线"):
        asyncio.run(compare_player_strategies(ctx, request("mobile")))


@pytest.mark.parametrize("malformed", [False, True])
def test_saved_route_defect_reopens_writes_and_replays_exact_revision(services, tmp_path, monkeypatch, malformed):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.agent_delivery import route_findings
    from ruojing.tools.playtest import verify_playtest_files

    fixture_routes(tmp_path)
    manifest = (tmp_path / "quality-routes.json").read_text("utf-8")
    filename = "quality-routes.json"
    def script(messages, tools):
        results = tool_results(messages)
        if not results:
            first = reply("", call("read_file", path=filename if malformed else "index.html"))
            first.usage = dict(prompt_tokens=2500, completion_tokens=100)
            return first
        if len(results) == 1:
            assert "write_file" in {tool["function"]["name"] for tool in tools}
            assert any(filename in str(m["content"]) and "验收缺项" in str(m["content"]) for m in messages)
            return reply("", call("write_file", path=filename, content=manifest))
        return reply("完成")

    monkeypatch.setattr("ruojing.runtime.budget.estimate_tokens", lambda *a, **kw: 100)
    svc = services(script)
    project = svc.storage.create_project("路线修复", "web", "2d")
    pid = project["id"]
    if not svc.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    svc.ensure_scaffold(pid)
    game = svc.storage.game_dir(pid)
    seed_game(game, "base")
    if malformed:
        (game / filename).write_text("{", "utf-8")
    tuning = {"version": 1, "parameters": [dict(id=f"test_{i}", name=f"Test {i}", value=1, min=0, max=2, step=1)
                                            for i in range(4)]}
    svc.storage.write_game_file(pid, "tuning.json", json.dumps(tuning))
    team = Team(svc)
    executed = []
    original = Agent._call
    async def pause_after_first_replay(agent, request, key):
        receipt = await original(agent, request, key)
        executed.append((request.name, key))
        if not malformed and request.name == "play_game" and sum(n == "play_game" for n, _ in executed) == 1:
            team.pause(agent.ctx.run_id)
        return receipt
    monkeypatch.setattr(Agent, "_call", pause_after_first_replay)

    async def execute():
        run = team.start(pid, '做一款完整游戏。桌面、手机各走 A/B 路线，expect.path="x"。',
                         mode="agent", creation_stage="deliver", quality="low", max_run_tokens=4000)
        await team.active[run["id"]]
        if not malformed:
            assert run.get("pause_reason") == "user_pause", run["error"]
            run = team.resume(run["id"])
            await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    task = run["tasks"][0]
    assert run["status"] == "completed", (run["error"], task.get("result"))
    assert [e["phase"] for e in task["diagnostics"]["budget_phases"]] == ["verify", "repair"]
    assert [e["name"] for e in task["playtests"]] == ["desktop-A", "desktop-B", "mobile-A", "mobile-B"]
    assert sum(n == "play_game" for n, _ in executed) == 4
    assert sum(n == "engine_validate" for n, _ in executed) == 2
    policy = run["game_production"]["choice_routes"]
    routes = route_specs(game, policy, policy["seed"])
    records = [verify_playtest_files(svc.storage, pid, e) for e in task["playtests"]]
    choices, defects = route_findings(routes, records)
    assert not defects and list(choices.values()) == [1, 0, 1, 0]
    broken = dict(records[0], ok=False, errors=["真实玩法错误"])
    assert any("真实玩法错误" in s for s in route_findings(routes, [broken, *records])[1])
    lost = dict(records[0], ok=False, errors=["试玩浏览器连接中断"])
    assert not route_findings(routes, [lost, *records])[1]
    assert next(row for row in task["qa"]["acceptance_results"] if row["id"] == "gameplay")["choice_values"] == choices
    next(c for c in records[1]["checks"] if c["label"] == "choice-result")["actual"] = 1
    assert any("A=1，B=1" in s for s in route_findings(routes, records)[1])
    for change in ({"revision": "old"}, {"report_sha": "wrong"}):
        broken = deepcopy(run)
        broken["tasks"][0]["playtests"][0].update(change)
        assert team._delivery_state(broken)[0] == "incomplete"
    missing_branch = deepcopy(run)
    missing_branch["tasks"][0]["playtests"].pop(1)
    assert "desktop-B" in team._delivery_state(missing_branch)[1]
    task = missing_branch["tasks"][0]
    task.update(status="incomplete", termination_reason="route_delivery", error="desktop-B 未完成")
    task.pop("qa")
    assert team._delivery_state(missing_branch)[0] == "incomplete"
    assert not task["qa"]["passed"] and "desktop-B" in task["qa"]["summary"]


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
