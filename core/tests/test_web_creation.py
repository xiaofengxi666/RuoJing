"""The first original Web build keeps the full delivery contract and tool permissions."""
import asyncio
import json
import re
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.engines.web import PRODUCTION_KIT, VENDOR_DIR
from ruojing.engines.web_vendor import MODULES
from ruojing.quality import FREE_GATES, HIGH_GATES, STANDARD_GATES
from ruojing.runtime.agent import Agent
from ruojing.runtime.creation_policy import creator_role
from ruojing.runtime.roles import Role
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolOutput, registry
from ruojing.runtime.web_creation import (PRELOADED, SCAFFOLD, begin_delivery, craft_brief, creation_guide,
                                           focus_web_creation, free_brief, fresh_files)
from ruojing.tools.builtin import LookupArgs, lookup_api

GOAL = "从零做一款月球考古游戏。"


@pytest.mark.parametrize("change", [
    dict(agent_game_gate=None), dict(runtime="codex"), dict(mode="team"), dict(harness_id="local"),
    dict(creation_stage="prototype"), dict(creation_stage="refine"), dict(remix_route={"kind": "template"}),
    dict(game_production={"gates": STANDARD_GATES}),
    dict(game_production={"gates": HIGH_GATES, "choice_routes": {"metric": "result"}}),
    dict(attachments=[{"id": "ref"}]), dict(canvas={"node_ids": ["a"]}),
    dict(context={"canvas_graph": {"nodes": ["a"]}}), dict(project_baselines=[{"id": "r"}]),
    dict(prompt=GOAL + "加入3D部分"), dict(prompt=GOAL + "做三档难度对照"), dict(prompt=GOAL + "提供RJ-Env适配"),
])
def test_first_delivery_scope(change):
    run = dict(prompt=GOAL, mode="agent", runtime="native", harness_id="default", creation_stage="deliver",
               agent_game_gate=1, game_production={"gates": HIGH_GATES}, remix_route={"kind": "original"})
    project = dict(engine="web", dimension="2d")
    assert focus_web_creation(project, run)
    assert not focus_web_creation({**project, "dimension": "3d"}, run)
    assert not focus_web_creation({**project, "engine": "godot"}, run)
    assert not focus_web_creation(project, {**run, **change})


@pytest.mark.parametrize("enabled", [True, False])
def test_focused_maker_reads_then_uses_authorized_tools_without_an_exploration_turn(services, enabled):
    def script(messages, tools):
        if len(service.model.requests) == 1:
            if enabled:
                return reply("", call("discover_tools", query="engine_export"),
                             call("edit_file", path="style.css", edits=[dict(old="#10131a", new="#18222a")]))
            return reply("没有制作完成。")
        return reply("只改了底色。")

    service = services(script)
    service.settings.update(dict(agent=dict(web_free_creation=False, web_creation_focus=enabled, web_art_direction=False)))
    pid = service.storage.create_project("考古", "web", "2d")["id"]

    async def execute():
        team = Team(service)
        run = team.start(pid, GOAL, mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] != "completed"
    assert set(run["game_production"]["gates"]) == set(HIGH_GATES)
    assert run["runtime_settings"]["web_creation_focus"] is enabled
    first = service.model.requests[0]
    tools, messages = set(first["tools"]), first["messages"]
    assert {"read_project", "read_file", "save_production_contract", "play_game", "review_playtest",
            "check_production_quality", "engine_run", "engine_validate", "lookup_api"} <= tools
    assert "generate_image" not in tools
    system = messages[0]["content"]
    if not enabled:
        assert "creation_focus" not in run["game_production"]
        assert "## 3D（three.js）" in system and not tool_results(messages)
        assert "从玩家的第一局" not in system and "engine_export" in tools
        return
    assert run["game_production"]["creation_focus"]
    assert "从玩家的第一局" in system and "## 3D（three.js）" not in system
    assert "Math.random" in system and "### 游戏状态观测" in system
    assert run["tasks"][0]["diagnostics"]["creation_context"] == dict(status="ready", reads=len(SCAFFOLD))
    assert len(tool_results(messages)) == 1 + len(SCAFFOLD)
    assert "async function bootstrapGame(" not in str(tool_results(messages))
    assert all(name in system for name in ("bootstrapGame", "createSynthAudio", "createJuice", "createGameUI", "loadTuning"))
    assert 'lookup_api(query="vendor")' in system and "game-modeling v" not in system
    assert [json.loads(call["function"]["arguments"])["path"] for message in messages
            for call in message.get("tool_calls", []) if call["function"]["name"] == "read_file"] == list(SCAFFOLD)
    assert PRELOADED in messages[-1]["content"]
    assert "discover_tools" in tools and "engine_export" not in tools
    assert "engine_export" in service.model.requests[1]["tools"]
    assert "#18222a" in service.storage.read_game_file(pid, "style.css")
    # Only the automatically attached 3D skill is omitted. Do not mutate the run snapshot.
    assert any(item["id"] == "game-modeling" for item in run["context"]["skills"])
    role = creator_role(service.roles, "web")
    team = Team(service)
    project = service.storage.get_project(pid)
    for override in (dict(skill_ids=["game-modeling"]), dict(generation_options={"model3d": True})):
        assert "game-modeling v" in team._system(role, project, {**run, **override})


def test_creation_receipt_keeps_failures_and_page_count_ahead_of_repeated_states():
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT, creation_playtest_view

    view = dict(ok=True, checks=[dict(passed=True, actual=3)], input_timing=[dict(step=1, late_ms=72)],
                screenshots=[dict(file="frame-00.png", step_index=0, state={"score": 3}, state_error="invalid")],
                audio_trial=dict(ok=False, issue={"stage": "muted_core"}), polish=dict(focus={"kind": "page_overflow"}))
    receipt = creation_playtest_view(view, PLAYTEST_PAGE_LIMIT - 1)
    assert receipt["page_budget"]["remaining"] == 1
    assert list(receipt).index("audio_trial") < list(receipt).index("screenshots")
    assert all(receipt[k] == view[k] for k in ("checks", "audio_trial", "polish", "input_timing"))
    assert receipt["screenshots"] == [dict(file="frame-00.png", step_index=0, state_error="invalid")]
    assert view["screenshots"][0]["state"] == {"score": 3}
    failed = creation_playtest_view(dict(view, ok=False), PLAYTEST_PAGE_LIMIT)
    assert failed["screenshots"] == view["screenshots"] and failed["page_budget"]["remaining"] == 0
    assert "原样重放" in failed["replay_advice"]


@pytest.mark.parametrize("vision", [True, False])
def test_free_creation_expands_only_after_a_new_real_browser_preview(services, vision):
    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("write_file", path="src/main.js",
                                  content='document.body.innerHTML="<p>Moon</p>";'))
        if n == 2:
            return reply("", call("play_game", name="试画", device="desktop",
                                  steps=[dict(action="inspect", label="首屏", capture=True)]))
        if n == 3:
            return reply("", call("read_file", path="style.css"))
        return reply("只画了首屏。")

    service = services(script)
    assert service.settings.get("agent.web_free_creation") is True
    service.settings.update(dict(agent=dict(native_image_input=True),
        llm=dict(model="fixture", model_limits=[dict(pattern="fixture", context_window=128000,
                                                     max_output=16384, vision=vision)])))
    project = service.storage.create_project("月面", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")

    async def execute():
        team = Team(service)
        run = team.start(project["id"], GOAL, mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    run = asyncio.run(execute())
    assert run["status"] != "completed"
    assert run["game_production"]["free_creation"] and run["game_production"]["autonomous"]
    assert run["production"]["gates"] == run["game_production"]["gates"] == list(FREE_GATES)
    diagnostics = run["tasks"][0]["diagnostics"]
    assert diagnostics["creation_context"] == dict(status="ready", reads=3)
    assert diagnostics["free_preview"]["ok"] and diagnostics["free_preview"]["step"] == 3
    first, second, third, fourth = service.model.requests[:4]
    assert "# 自由创作" in first["messages"][0]["content"]
    assert 'lookup_api(query="vendor")' in first["messages"][0]["content"]
    assert "从玩家的第一局" not in first["messages"][0]["content"]
    assert "bootstrapGame({" not in str(tool_results(first["messages"]))
    for request in (first, second):
        assert "discover_tools" in request["tools"] and "play_game" in request["tools"]
        assert "save_production_contract" not in request["tools"]
        assert "generate_image" not in request["tools"]
    for request in (third, fourth):
        assert {"engine_run", "engine_validate",
                "review_playtest", "check_production_quality"} <= set(request["tools"])
        assert "save_production_contract" not in request["tools"]
        assert "PLAN.md" not in str(request["messages"])
        assert "generate_image" not in request["tools"]
        assert str(request["messages"]).count("已取得首版实机截图") == 1
        assert ("data:image/" in str(request["messages"])) is vision


@pytest.mark.parametrize("silent", [False, True])
def test_free_preview_requires_an_actual_game_frame_from_this_run(silent):
    frame = dict(run_id="current", revision="changed", screenshots=[{"file": "frame.png"}],
                 scenario={"entry": "index.html"}, device="desktop", ok=False)
    invalid = [None, {}, dict(frame, run_id="prior"), dict(frame, revision="scaffold"),
               dict(frame, screenshots=[]), dict(frame, screenshots=[{}]),
               *(dict(frame, scenario=s) for s in (None, "invalid", {}, {"entry": "other.html"},
                 {"entry": "index.html", "visual_setup": {"state": 1}}, {"entry": "index.html", "standalone": True}))]
    ctx = SimpleNamespace(run_id="current", project=dict(initial_scaffold_revision="scaffold"),
                          state=dict(playtests=dict(enumerate(invalid)), game_production=dict(silent=silent)))
    agent = SimpleNamespace(ctx=ctx, execution={"step": 7}, result=SimpleNamespace(diagnostics={}), _history=[])
    begin_delivery(agent)
    assert not agent._history and not agent.execution.get("free_preview_seen")
    # A failed trial can still give the maker a real screenshot to debug.
    ctx.state["playtests"]["first"] = frame
    begin_delivery(agent)
    begin_delivery(agent)
    assert len(agent._history) == 1 and agent.execution["free_preview_seen"]
    assert not agent.result.diagnostics["free_preview"]["ok"]
    assert ("rearm_steps" in agent._history[0]["content"]) is not silent
    assert ("WebAudio" in free_brief(silent=silent)) is not silent


def test_free_creation_respects_frozen_custom_guide_and_tool_limits(services):
    from ruojing.runtime.prompts import system_prompt

    service = services(lambda *_: pytest.fail("no model"))
    project = service.storage.create_project("考古", "web", "2d")
    role = Role("agent", "制作", "", "", ["read_file", "play_game", "engine_validate", "engine_run"])
    policy = dict(creation_focus=True, free_creation=True, silent=False)
    team = SimpleNamespace(services=service, _harness=lambda run: SimpleNamespace(
        id="default", guide=lambda *_: "自定义工程指南"))
    prompt = system_prompt(team, role, project, dict(prompt=GOAL, game_production=policy))
    assert "自定义工程指南" in prompt
    ctx = ToolContext(service, project["id"], role="agent", state=dict(single_agent=True, game_production=policy))
    agent = Agent(role, service.model, registry, ctx, system=prompt)
    agent.execution = {"phase": "sample", "step": 1}
    agent._present_tools(agent._tool_specs())
    assert "engine_validate" not in agent._call_scope()
    agent.execution["free_preview_seen"] = True
    assert "engine_validate" not in agent._call_scope()
    agent._present_tools(agent._tool_specs())
    assert "engine_validate" in agent._call_scope()
    ctx.tool_ceiling = {"read_file", "play_game"}
    limited = Agent(role, service.model, registry, ctx, system=prompt)
    limited.execution = {"phase": "sample", "step": 2, "free_preview_seen": True}
    assert {s["function"]["name"] for s in limited._tool_specs()} == ctx.tool_ceiling


def test_gameplay_gap_is_only_closed_by_replaying_the_same_scenario():
    from ruojing.tools.game_assets import _gameplay_gaps

    areas = ("start", "controls", "progress", "ending", "restart")
    steps = [dict(label=area, action="key", key="Space", at_ms=i * 1000) for i, area in enumerate(areas)]
    checks = [dict(step=i, area=area, passed=True, operator="changed", actual=i + 1, previous=i)
              for i, area in enumerate(areas)]
    scenario = dict(steps=steps, name="连击", device="desktop", seed=1)
    passed = dict(ok=True, name="连击", scenario=scenario, screenshots=[{}], checks=checks,
                  device="desktop", input_actions=["key"])
    timing = [dict(step=i, target_ms=i * 1000, actual_ms=i * 1000 + 3, late_ms=3) for i in range(len(steps))]
    passed["input_timing"] = timing
    passed["capture_trial"] = dict(aligned=True, input_timing=timing)
    failed = dict(passed, ok=False, checks=[dict(checks[1], passed=False)],
                  input_timing=[dict(timing[1], actual_ms=1300, late_ms=300)])
    changed_timing = [*timing[:-1], dict(timing[-1], target_ms=5000, actual_ms=5003)]
    changed = dict(passed, scenario=dict(scenario, steps=[*steps[:-1], dict(steps[-1], at_ms=5000)]),
                   input_timing=changed_timing, capture_trial=dict(aligned=True, input_timing=changed_timing))
    assert _gameplay_gaps([failed, changed], ["desktop"]) == ["desktop 试玩失败或缺少截图：连击"]
    assert _gameplay_gaps([failed, changed, passed], ["desktop"]) == []
    assert _gameplay_gaps([failed, passed], ["desktop", "mobile"]) == ["mobile 缺少当前版本的玩法试玩"]
    from ruojing.runtime.evolution import _playtest_metrics
    reduced = dict(passed, scenario=dict(scenario, steps=[dict(s, burst=False, capture=False) for s in steps]))
    assert not _gameplay_gaps([failed, reduced], ["desktop"])
    assert _gameplay_gaps([failed, dict(reduced, capture_trial=None)], ["desktop"])
    assert list(_playtest_metrics([failed, reduced])[0].values()) == ["passed"]
    late_capture = dict(reduced, capture_trial=dict(aligned=True, input_timing=failed["input_timing"]))
    assert _gameplay_gaps([failed, late_capture], ["desktop"])
    assert _gameplay_gaps([failed, dict(reduced, input_timing=timing[:-1])], ["desktop"])
    for genuine in (dict(failed, input_timing=timing), dict(failed, errors=["logic error"]),
                    dict(failed, blocked_inputs=[1])):
        assert _gameplay_gaps([genuine, reduced], ["desktop"])
        assert "failed" in _playtest_metrics([genuine, reduced])[0].values()
    # A success for a different submission cannot clear a delayed input or
    # convert that missing measurement into a confirmed gameplay failure.
    for field in ("revision", "run_id", "contract_hash"):
        unrelated = dict(failed, **{field: "other"})
        assert _gameplay_gaps([unrelated, reduced], ["desktop"])
        assert list(_playtest_metrics([unrelated, reduced])[0].values()) == ["unverified"]


def test_guide_is_frozen_and_unknown_chapters_are_preserved(services):
    service = services(lambda *_: pytest.fail("no model"))
    project = service.storage.create_project("考古", "web", "2d")
    original = service.engine_for(project).guide("2d")
    assert len(creation_guide(original)) < .2 * len(original)
    assert "createSynthAudio" not in creation_guide(original, silent=True)
    assert "按要求保持静音" in creation_guide(original, silent=True)
    three = service.engine_for(project).guide("3d")
    assert creation_guide(three) == three
    assert creation_guide("自订指南") == "自订指南"
    assert "## 附录\n自定义" in creation_guide(original + "\n## 附录\n自定义")
    assert "audio.prepare" not in craft_brief(silent=True)
    ctx = ToolContext(service, project["id"], harness=SimpleNamespace(guide=lambda engine, dim: "冻结文本"))
    assert asyncio.run(lookup_api(ctx, LookupArgs(query=" Web "))) == "冻结文本"
    ctx.harness = None
    assert asyncio.run(lookup_api(ctx, LookupArgs(query="web"))) == original
    assert "drawSprite" in asyncio.run(lookup_api(ctx, LookupArgs(query="drawSprite")))


def test_vendor_lookup_matches_bundled_exports_and_never_grants_edit_access(services):
    svc = services(lambda *_: pytest.fail("no model"))
    pid = svc.storage.create_project("接口", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    ctx = ToolContext(svc, pid)

    def lookup(query):
        return asyncio.run(lookup_api(ctx, LookupArgs(query=query)))

    index = lookup(" vendor ")
    assert len(index) < 900 and "编辑前先 read_file" in index
    names = {f"ruojing-{name}.js" for name in MODULES}
    assert names == {name for name in PRODUCTION_KIT if name.endswith(".js")} | {"ruojing-movement.js"}
    for module, (symbols, _, _) in MODULES.items():
        filename = f"ruojing-{module}.js"
        source = (VENDOR_DIR / filename).read_text(encoding="utf-8")
        exports = re.findall(r"^export (?:async )?function (\w+)\(", source, re.M)
        assert set(exports) == set(symbols)
        page = lookup(module)
        assert module in index and page == lookup("../vendor/" + filename)
        assert len(page) < 650 and "vendor/" + filename in page
        for symbol in exports:
            assert symbol in page and lookup(symbol.upper()) == page
    assert "audio.play" in lookup("createSynthAudio") and "createGameUI" not in lookup("createSynthAudio")
    assert not ctx.state.get("file_revisions")
    ok, output = asyncio.run(registry.call(ctx, "read_file", {"path": "vendor/ruojing-bootstrap.js"}, ["read_file"]))
    assert ok and "async function bootstrapGame(" in output.text and ctx.state["file_revisions"]


@pytest.mark.parametrize("free", [False, True])
@pytest.mark.parametrize("change", ["user", "denied", "stale", "scope", "no_read"])
def test_preload_needs_an_unchanged_scaffold_and_real_reads(services, change, monkeypatch, free):
    service = services(lambda *_: reply("结束"))
    pid = service.storage.create_project("考古", "web", "2d")["id"]
    service.ensure_scaffold(pid)
    ctx = ToolContext(service, pid, role="agent", state=dict(single_agent=True, agent_game_gate=True,
        acceptance=dict(goal=GOAL), game_production={"creation_focus": True, "free_creation": free, "gates": HIGH_GATES}))
    agent = Agent(Role("agent", "制作", "", "", ["read_file", "read_project", "play_game", "edit_file"]),
                  service.model, registry, ctx, system="制作")
    assert fresh_files(ctx) == SCAFFOLD == ("index.html", "style.css", "src/main.js")
    if change == "user":
        service.storage.write_game_bytes(pid, "style.css", b"/* user style */")
    elif change == "scope":
        agent.allowed_tools.remove("read_file")
    elif change == "no_read":
        ctx.review_user_turns = lambda: ["请不要读取项目"]
    original = agent._call

    async def intercept(request, key):
        if change == "denied" and request.name == "read_project":
            return False, ToolOutput("未授权", error_code="PERMISSION_DENIED")
        result = await original(request, key)
        if change == "stale" and json.loads(request.arguments).get("path") == "src/main.js":
            service.storage.write_game_bytes(pid, "src/main.js", b"// user edit")
        return result

    monkeypatch.setattr(agent, "_call", intercept)
    result = asyncio.run(agent.run(GOAL))
    assert PRELOADED not in str(agent.messages)
    if change in {"user", "no_read", "scope"}:
        assert not tool_results(agent.messages)
    else:
        expected = "incomplete" if change == "denied" else "stale"
        assert result.diagnostics["creation_context"]["status"] == expected
