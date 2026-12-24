"""Exercise assisted delivery through the standard maker, tools and browser."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from conftest import call, reply, tool_results
from ruojing.mind_playthrough import FILE, Playthrough
from ruojing.playtesting import PlayScenario
from ruojing.runtime import mind_delivery as delivery
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext
from ruojing.storage import content_revision
from ruojing.tools.playtest import digest, verified_playtest_report


def create(service, project, *, mind=True, prompt="从零做一个种树游戏。"):
    service.settings.update({"agent": {"web_game_mind": mind, "web_free_creation": not mind}})

    async def run_agent():
        team = Team(service)
        run = team.start(project["id"], prompt, mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    return asyncio.run(run_agent())


def prototype():
    return reply("", *[call("write_file", path=path, content=content) for path, content in {
        "src/main.js": """
            document.body.innerHTML = '<button data-rj-start>开始</button><button hidden data-rj-act>种树</button>';
            const [start, act] = document.querySelectorAll('button');
            let phase='ready', trees=0;
            start.onclick = () => {phase='playing'; start.hidden=true; act.hidden=false;};
            act.onclick = () => {act.textContent='已种 ' + ++trees;};
            window.__ruojingInspect = () => ({phase,trees});
        """,
        "style.css": "button{margin: 40px; width: 100px; height: 60px}",
        "assets/tree.svg": '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24"><circle r="16"/></svg>',
        "tuning.json": '{"version":1,"parameters":[]}',
    }.items()])


def test_budget_guards_remaining_pages_time_tokens_and_requests():
    from ruojing.runtime.agent import Agent
    from ruojing.tools.playtest import available_playtest_pages
    plan = Playthrough.model_validate(example())
    policy = dict(game_mind=True, gates=["audio", "performance"], auto_visual_review=True)
    cost = delivery.route_reserve(plan, policy)
    assert cost["pages"] == 4 and cost["worst_pages"] == 6
    ctx = SimpleNamespace(state=dict(game_production=policy, used_playtest_pages=8),
                          active_call_key="", token_budget=None, budget_stage_id=None,
                          services=SimpleNamespace(model=SimpleNamespace(limit=24, calls=4)), emit=lambda *_: None)
    agent = SimpleNamespace(ctx=ctx, execution=dict(mind_reserve=cost, mind_opening=True),
                            max_task_seconds=900, _elapsed=lambda: 200, _output_spent=lambda: 300,
                            max_task_output_tokens=70000, result=SimpleNamespace(diagnostics={}), _history=[],
                            allowed_tools=["edit_file", "review_playtest"])
    delivery.protect_delivery(agent)
    assert available_playtest_pages(ctx, {}, "rev") == 0
    assert delivery.page_status(agent) == dict(used=8, remaining=4, minimum=4, peak=6, verify_only=None)
    ctx.polish_candidate = True
    assert available_playtest_pages(ctx, {}, "rev") == 4
    ctx.polish_candidate = False
    ctx.active_call_key = "mind:verify"
    ctx.state["mind_page_hold"] = 2
    assert available_playtest_pages(ctx, {}, "rev") == 2
    ctx.state["used_playtest_pages"] = 9
    delivery.protect_delivery(agent)
    assert Agent._budget_tools(agent) == ["review_playtest"]
    assert agent.execution["mind_verify_only"] == "试玩页数"
    ctx.state["used_playtest_pages"] = 7
    ctx.services.model.calls = 22
    assert delivery.reserve_shortfall(agent, cost) == "模型请求次数"
    ctx.services.model.calls = 10
    agent.max_task_seconds = 203
    assert delivery.reserve_shortfall(agent, cost) == "剩余时间"
    agent.max_task_seconds = 900
    ctx.token_budget = SimpleNamespace(snapshot=lambda: dict(limit=50000, remaining=100, blocked=False))
    assert delivery.reserve_shortfall(agent, cost) == "运行 Token"
    ctx.token_budget = SimpleNamespace(snapshot=lambda: dict(limit=50000, remaining=45000, blocked=False))
    delivery.protect_delivery(agent, next_input=30000)
    assert delivery.page_status(agent)["verify_only"] == "运行 Token"
    delivery.protect_delivery(agent, next_input=9000)
    assert not delivery.page_status(agent)["verify_only"]
    assert agent.execution["mind_reserve"] == cost
    agent.execution["steering_seen"] = True
    delivery.protect_delivery(agent)
    assert delivery.page_status(agent) is None
    assert Agent._budget_tools(agent) == agent.allowed_tools


def test_repair_with_no_pages_shows_only_available_checks_until_steered(services):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.roles import Role
    from ruojing.runtime.tools import registry
    from ruojing.tools.playtest import PLAYTEST_PAGE_LIMIT

    service = services(lambda *_: pytest.fail("no model needed"))
    project = service.storage.create_project("仅补验", "web", "2d")
    policy = dict(creation_focus=True, free_creation=True, game_mind=True)
    ctx = ToolContext(service, project["id"], role="agent", state=dict(
        single_agent=True, game_production=policy, used_playtest_pages=PLAYTEST_PAGE_LIMIT))
    role = Role("agent", "制作", "", "", ["read_file", "edit_file", "write_file", "play_game",
                                      "engine_validate", "review_playtest", "compare_player_strategies"])
    agent = Agent(role, service.model, registry, ctx, system="制作")
    agent.execution = dict(step=8, mind_opening=True, free_preview_seen=True, mind_verify_only="试玩页数")
    agent._enter_budget_phase("verify", announce=False)
    agent._enter_budget_phase("repair", announce=False)

    def present():
        tools = agent._tool_specs()
        agent._present_tools(tools)
        return set(agent._call_scope()), agent._request_tail(tools)

    names, tail = present()
    assert {"review_playtest", "engine_validate"} <= names
    assert not names & {"edit_file", "write_file", "discover_tools", "play_game", "compare_player_strategies"}
    notice = tail[-1]["content"]
    assert all(part in notice for part in ("仅验证", "试玩页数已用完", "禁用写入", "engine_validate", "review_playtest"))
    assert all(part not in notice for part in ("play_game", "engine_run", "compare_player_strategies"))
    assert not agent._request_tail(agent._tool_specs(), "summary")
    assert ctx.budget_phase == "repair"

    agent.execution["steering_seen"] = 1
    names, tail = present()
    assert {"write_file", "edit_file", "discover_tools"} <= names and not tail


def test_mobile_exploration_is_automatic_and_excluded_from_delivery(services):
    def script(messages, tools):
        return prototype() if len(service.model.requests) == 1 else reply("暂未完成。")

    service = services(script)
    project = service.storage.create_project("林地", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project)
    task = run["tasks"][0]
    diag = task["diagnostics"]["mind_preview"]
    view = json.loads(tool_results(service.model.requests[1]["messages"])[-1])
    assert diag["ok"] and view["ok"], view.get("errors")
    assert "save_production_contract" in service.model.requests[1]["tools"]
    assert view["device"] == "mobile" and view["page_budget"]["used"] == 1
    assert view["last_observation"]["viewport"] == {"width": 320, "height": 568}
    assert view["last_observation"]["state"] == {"phase": "playing", "trees": 1}
    assert view["input_actions"] == ["touch", "touch"] and view["world_model"]["observed"] == 2
    assert not task.get("playtests") and run["status"] != "completed"
    folder = service.storage.project_dir(project["id"]) / "runtime" / "playtests" / view["id"]
    args = service.storage, project["id"], view["id"], digest((folder / "report.json").read_bytes())
    assert verified_playtest_report(*args, allow_preview=True)["preview_source"] == "game_mind"
    with pytest.raises(ValueError, match="不能用于交付"):
        verified_playtest_report(*args)


def test_short_phone_wrap_evidence_reaches_the_maker_before_delivery(services):
    def script(messages, tools):
        if len(service.model.requests) == 1:
            writes = prototype()
            main = writes.tool_calls[0]
            args = json.loads(main.arguments)
            args["content"] = args["content"].replace(
                "<button data-rj-start>", '<p id="story" style="width:7em;font:16px/1.6 sans-serif">这把红伞要借给谁</p>'
                "<button data-rj-start>")
            main.arguments = json.dumps(args)
            return writes
        return reply("暂未完成。")

    service = services(script)
    project = service.storage.create_project("短篇", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="原创短篇叙事游戏。")
    view = json.loads(tool_results(service.model.requests[1]["messages"])[-1])
    assert view["ok"] and view["page_budget"]["used"] == 1
    hint = view["world_model"]["short_line"]
    assert (hint["id"], hint["tail"], hint["width"], hint["frame"]) == ("story", "谁", 320, "frame-00.png")
    assert not hint.get("resized") and "narrow_layout" not in view["world_model"]
    assert not run["tasks"][0].get("playtests") and run["status"] != "completed"


def test_short_phone_catches_title_button_below_fold_before_regular_mobile_play(services):
    def script(messages, tools):
        if len(service.model.requests) == 1:
            writes = prototype()
            css = writes.tool_calls[1]
            args = json.loads(css.arguments)
            args["content"] = "button {width:100px;height:54px;position:fixed;left:40px;top:547px}"
            css.arguments = json.dumps(args)
            return writes
        if len(service.model.requests) == 2:
            return reply("", call("play_game", name="常规手机", device="mobile", steps=[
                dict(action="touch", selector="[data-rj-start]", label="开始"),
                dict(action="touch", selector="[data-rj-act]", label="种树")]))
        return reply("窄屏待修复。")

    service = services(script)
    project = service.storage.create_project("短屏测试", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project)
    short, normal = [json.loads(tool_results(r["messages"])[-1]) for r in service.model.requests[1:3]]
    assert not short["ok"] and "目标不可交互" in str(short["errors"])
    assert normal["ok"] and normal["last_observation"]["viewport"] == {"width": 390, "height": 844}
    assert normal["page_budget"]["used"] == 2
    assert not run["tasks"][0]["diagnostics"]["mind_preview"]["ok"]


def test_auto_play_does_not_expand_other_modes(services):
    def script(messages, tools):
        return prototype() if len(service.model.requests) == 1 else reply("暂未完成。")

    service = services(script)
    project = service.storage.create_project("林地", "web", "2d")
    run = create(service, project, mind=False)
    assert "mind_preview" not in run["tasks"][0]["diagnostics"]
    assert "save_production_contract" not in service.model.requests[1]["tools"]


def test_missing_mobile_target_preserves_failure_and_manual_recovery(services):
    def script(messages, tools):
        if len(service.model.requests) == 1:
            writes = prototype()
            writes.tool_calls[0].arguments = writes.tool_calls[0].arguments.replace("data-rj-act", "id=plant")
            return writes
        if len(service.model.requests) == 2:
            return reply("", call("play_game", name="改用实际控件", device="mobile", steps=[
                dict(action="touch", selector="[data-rj-start]", label="开始"),
                dict(action="touch", selector="#plant", label="种树")]))
        return reply("未完成验收。")

    service = services(script)
    project = service.storage.create_project("林地", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project)
    task = run["tasks"][0]
    diag = task["diagnostics"]["mind_preview"]
    assert not diag["ok"] and diag["evidence_id"]
    preview = json.loads(tool_results(service.model.requests[1]["messages"])[-1])
    assert not preview["ok"] and preview["errors"] and preview["screenshots"]
    assert "play_game" in service.model.requests[1]["tools"]
    assert "save_production_contract" not in service.model.requests[1]["tools"]
    assert "save_production_contract" in service.model.requests[2]["tools"]
    assert task["playtests"][0]["id"] != preview["id"] and task["playtests"][0]["ok"]
    assert run["status"] != "completed"


def test_document_versions_preserve_later_hand_edit_and_deletion(services):
    service = services(lambda *_: reply(""))
    store = service.storage
    pid = store.create_project("林地", "web", "2d")["id"]
    ctx = ToolContext(service, pid, role="web_engineer")
    agent = SimpleNamespace(ctx=ctx, execution={})
    files = {"PLAN.md": b"original", "STYLE.md": b"existing"}
    store.write_game_bytes(pid, "STYLE.md", files["STYLE.md"])
    assert delivery._write_needed(agent, files) == {"PLAN.md"}
    store.write_game_bytes(pid, "PLAN.md", files["PLAN.md"])
    agent.execution["mind_generated"] = {"PLAN.md": content_revision(files["PLAN.md"])}
    assert not delivery._write_needed(agent, files)
    assert delivery._write_needed(agent, {"PLAN.md": b"revision"}) == {"PLAN.md"}
    with pytest.raises(ValueError, match="手动修改"):
        delivery._write_needed(agent, {"STYLE.md": b"new"})
    store.write_game_bytes(pid, "PLAN.md", b"hand edit")
    ctx.state["file_revisions"] = {store.game_file_key(pid, "PLAN.md"): content_revision(b"hand edit")}
    with pytest.raises(ValueError, match="手动修改"):
        delivery._write_needed(agent, files)
    agent.execution["mind_generated"]["game-assets.json"] = "b" * 64
    with pytest.raises(ValueError, match="手动修改"):
        delivery._write_needed(agent, {"game-assets.json": b"{}"})


def test_permission_and_version_checks_precede_the_first_automatic_write(services, monkeypatch):
    service = services(lambda *_: reply(""))
    store = service.storage
    pid = store.create_project("林地", "web", "2d")["id"]
    ctx = ToolContext(service, pid, role="web_engineer")
    agent = SimpleNamespace(ctx=ctx, execution={}, _call_scope=lambda: {"write_file"})
    revision = store.game_revision(pid)
    pending = [({"PLAN.md": b"plan"}, "write_file", dict(path="PLAN.md", content="plan")),
               ({"STYLE.md": b"style"}, "save_production_contract", {})]
    with pytest.raises(ValueError, match="权限"):
        asyncio.run(delivery._prepare(agent, None, pending, revision))
    assert store.game_revision(pid) == revision
    monkeypatch.setattr(delivery, "_active", lambda _: True)
    store.write_game_file(pid, "unrelated.js", "1")
    with pytest.raises(ValueError, match="改变"):
        asyncio.run(delivery._prepare(agent, None, pending[:1], revision))
    assert "PLAN.md" not in store.list_game_files(pid)


def test_timed_recheck_requires_first_failed_input_and_ignores_later_delay():
    report = dict(id="p1", ok=False, device="desktop", checks=[dict(step=1, passed=False, actual=0, value=1)],
                  input_timing=[dict(step=1, target_ms=1500, actual_ms=1974, late_ms=474),
                                dict(step=2, target_ms=2500, actual_ms=4295, late_ms=1795)])
    assert delivery._late_failure(report)
    summary = delivery._summary(report)
    assert summary["max_late_ms"] == 474 and summary["last_dispatch"]["actual_ms"] == 1974
    assert not delivery._late_failure(dict(report, errors=["runtime error"]))
    assert not delivery._late_failure(dict(report, ok=True))
    report["input_timing"][0].update(actual_ms=1506, late_ms=6)
    assert not delivery._late_failure(report)
    assert delivery._summary(report)["max_late_ms"] == 6


def example():
    return dict(genre="种树游戏", fun="点两次种两棵树", outcome="种完两棵树可以重玩",
                signature="树影随高度变化", original_art="assets/tree.svg",
                style_en="Pastel trees in a verdant valley", positive="trees",
                steps=[
                    dict(mark="start", label="进入林场", key="Enter", touch="#start", value="playing"),
                    dict(mark="core", label="第一棵树", key="Space", touch="#act", path="trees", op="changed"),
                    dict(mark="peak", label="第一道树影", path="trees", value=1),
                    dict(mark="climax", label="种完两棵树", key="Space", touch="#act", path="trees", value=2),
                    dict(mark="ending", label="完成种植", value="won"),
                    dict(mark="restart", label="重新开始", key="Enter", touch="#replay", value="playing"),
                    dict(mark="again", label="再次种植", key="Space", touch="#act", path="trees", value=1),
                ])


def test_compile_one_walkthrough_to_two_routes_and_an_independent_idle_control():
    raw = example()
    raw.update(idle_ms=12300, idle_phase="done", seed=756, rearm=[dict(key="Enter", touch="#replay")])
    raw["steps"][1].update(at_ms=0, touch=[132, 460])
    raw["steps"][3].update(at_ms=2300, touch=[132, 460])
    plan = Playthrough.model_validate(raw)
    desktop, mobile = [plan.route(device) for device in ("desktop", "mobile")]
    assert desktop.seed == mobile.seed == 756
    for route in (mobile, desktop):
        assert PlayScenario.model_validate_json(route.model_dump_json()).steps == route.steps
        assert [s.expect.area for s in route.steps] == [
            "start", "controls", "progress", "progress", "ending", "progress", "restart", "controls"]
        assert route.steps[1].burst and sum(s.burst for s in route.steps) == 1
        assert [s.at_ms for s in route.steps if s.at_ms is not None] == [0, 2300]
        assert route.steps[5].expect.operator == "greater_than"
        assert route.steps[5].expect.path == "trees"
        assert [s.purpose for s in route.steps[1:4]] == ["core", "peak", "climax"]
    assert mobile.steps[1].x == 132 and mobile.steps[1].action == "touch"
    assert desktop.steps[1].action == "key" and desktop.steps[1].key == "Space"
    assert mobile.audio_check.rearm_steps[0].selector == "#replay"
    assert desktop.audio_check.rearm_steps[0].key == "Enter"
    idle = plan.idle()
    assert idle.seed == desktop.seed and idle.steps[0].key == "Enter"
    assert all(step.action == "wait" for step in idle.steps[1:-1])
    assert sum(step.duration_ms for step in idle.steps[1:-1]) == 12300
    assert idle.steps[-2].expect.value == 0
    assert idle.steps[-2].expect.path == "trees"
    assert idle.steps[0].expect.value == "playing"
    assert idle.steps[-1].action == "inspect" and idle.steps[-1].expect.value == "done"
    assert Playthrough.model_validate(dict(raw, idle_phase="lost")).idle().steps[-1].expect.value == "lost"
    contract, body = plan.documents(["rate", "width", "delay", "size"])
    assert contract.design.climax_label == "种完两棵树" and "第一道树影" in body
    assert contract.assets.slots[0].check_id == "core"
    assert {s.expect.check_id for s in mobile.steps} >= {c.check_id for c in contract.design.failure_conditions}


@pytest.mark.parametrize("bad", [
    dict(key="Tab"), dict(key=None), dict(wait=300), dict(touch=None), dict(mark="start"),
    dict(touch=[-1, 1]), dict(op="changed", value=2), dict(at_ms=3100), dict(label=""),
])
def test_do_not_relax_execution_or_check_rules(bad):
    raw = example()
    raw["steps"][1].update(bad)
    with pytest.raises(ValueError):
        Playthrough.model_validate(raw)


def test_intermediate_assertion_and_last_action_share_the_capture_allowance():
    raw = example()
    raw["steps"].insert(1, dict(wait=250, path="trees", value=0))
    plan = Playthrough.model_validate(raw)
    for device in ("desktop", "mobile"):
        steps = plan.route(device).steps
        assert sum(s.capture for s in steps) == 7
        assert steps[1].capture and steps[1].expect.check_id == "extra_2"
        assert steps[1].expect.value == 0 and steps[1].expect.path == "trees"
        assert all(s.capture for s in steps if s.purpose or s.expect and s.expect.area in ("ending", "restart"))
        assert steps[-1].expect.check_id == "again"
    del raw["steps"][1]["value"]
    with pytest.raises(ValueError, match="缺少预期值"):
        Playthrough.model_validate(raw)


def test_result_text_is_checked_separately_from_score_and_phase():
    plan = Playthrough.model_validate(dict(example(), result_text="两棵树", idle_ms=22000, idle_phase="lost"))
    for device in ("desktop", "mobile"):
        checks = {s.expect.check_id: s.expect for s in plan.route(device).steps if s.expect}
        assert checks["result_text"].source == "text" and checks["result_text"].value == "两棵树"
        assert checks["ending"].path == "phase" and checks["positive"].path == "trees"
    assert sum(s.duration_ms for s in plan.idle().steps if s.action == "wait") == 22000


def test_idle_control_needs_distinct_terminal_evidence_even_when_main_route_checks_score():
    raw = dict(example(), idle_ms=8500)
    raw["steps"][4].update(path="trees", value=2)
    for args in ({}, {"idle_phase": "playing"}):
        with pytest.raises(ValueError, match="idle_phase"):
            Playthrough.model_validate(dict(raw, **args))
    idle = Playthrough.model_validate(dict(raw, idle_phase="empty")).idle()
    assert [(s.expect.path, s.expect.value) for s in idle.steps[-2:]] == [("trees", 0), ("phase", "empty")]
    raw.pop("idle_ms")
    assert Playthrough.model_validate(raw).idle() is None


def test_audio_rearm_allows_an_action_label_but_never_inherits_acceptance_assertions():
    step = dict(key="Enter", touch="#replay", label="再次进入林场")
    plan = Playthrough.model_validate(dict(example(), rearm=[step]))
    for device in ("desktop", "mobile"):
        rearm, = plan.route(device).audio_check.rearm_steps
        assert rearm.label == step["label"] and rearm.expect is None
    with pytest.raises(ValueError):
        Playthrough.model_validate(dict(example(), rearm=[dict(step, value=1)]))


def complete_prototype():
    source = """
        document.body.innerHTML = `<div data-rj-hud id="info"></div>
          <button id="start">开始种植</button><button id="act" hidden>种树</button>
          <button id="replay" hidden>重新开始</button><img src="assets/tree.svg">`;
        let phase = 'ready', trees = 0;
        const [start, act, replay] = document.querySelectorAll('button');
        function draw() {
            start.hidden = phase !== 'ready';
            act.hidden = phase !== 'playing';
            replay.hidden = phase !== 'won';
            document.getElementById("info").textContent = phase + ' ' + trees;
        }
        start.onclick = replay.onclick = () => { phase="playing"; trees=0; draw(); };
        act.onclick = () => { if (++trees === 2) phase="won"; draw(); };
        addEventListener('keydown', e => {
            if (e.repeat) return;
            if (e.code === 'Space' && !act.hidden) act.click();
            if (e.code === 'Enter') (phase === 'won' ? replay : start).click();
        });
        window.__ruojingInspect = () => ({phase, trees});
        draw();
    """
    params = [dict(id=k, name=k, min=1, max=10, value=3, step=1) for k in ("rate", "wind", "sun", "time")]
    writes = prototype().tool_calls
    writes[0] = call("write_file", path="src/main.js", content=source)
    writes[-1] = call("write_file", path="tuning.json", content=json.dumps(dict(version=1, parameters=params)))
    return reply("", *writes)


def test_regular_mind_reviews_only_the_repaired_version_on_both_devices(services):
    from ruojing.game_production import RUBRIC

    writes = complete_prototype().tool_calls
    main = json.loads(writes[0].arguments)
    main["content"] = main["content"].replace("start.hidden =",
        "document.body.style.background = trees ? 'green' : 'white'; start.hidden =")
    writes[0] = call("write_file", **main)
    style = json.loads(writes[1].arguments)
    style["content"] += "img{display:none}"
    writes[1] = call("write_file", **style)
    reviews = []
    maker_step = 0

    def script(messages, tools):
        nonlocal maker_step
        if isinstance(messages[-1]["content"], list) and not tools:
            reviews.append(service.storage.game_revision(project["id"]))
            scores = {key: dict(score=2, frame="frame-02.png", reason="种植后能看到树和计数") for key in RUBRIC}
            return reply(json.dumps(dict(observations="已展示树木", limitations="静态截图", production_rubric=scores)))
        maker_step += 1
        if maker_step == 1:
            return reply("", *writes)
        if maker_step == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(example(), ensure_ascii=False)))
        if maker_step == 3:
            return reply("", call("edit_file", path="style.css", edits=[dict(old="img{display:none}", new="")]))
        return reply("已重新试玩")

    service = services(script)
    project = service.storage.create_project("修复树木", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    diag = task["diagnostics"]
    first, repaired = diag["mind_delivery"]
    assert diag["mind_review_deferred"] == [dict(revision=first["revision"], gates=["production_assets"])]
    assert first["revision"] != repaired["revision"]
    assert reviews == [repaired["revision"]] * 2
    assert {p["device"] for p in task["playtests"] if p.get("visual_review")} == {"desktop", "mobile"}
    assert run["status"] == "completed", run.get("error")
    # The deferred, broken revision must not create a prediction or a sample.
    projection, = diag["review_forecasts"]
    assert projection["revision"] == repaired["revision"] and projection["method"] == "fallback"
    calls = [c for session in run["session_model_calls"].values() for c in session if c["purpose"] == "review_playtest"]
    assert len(calls) == 2 and all(c["budget_phase"] == "verify" for c in calls)
    assert {c["review_evidence_id"] for c in calls} == set(projection["evidence"].values())
    assert {c["request_id"] for c in calls} == {d["request_id"] for d in projection["devices"].values()}
    assert projection["actual"] == dict(tokens=30, output=10, ms=sum(c["elapsed_ms"] for c in calls))
    assert run["experiment_config"]["active"]["game_mind"] and run["web_runtime_sha"]
    events = service.storage.iter_run_events(project["id"], run["id"])
    played = [e["data"] for e in events if e["type"] == "tool.completed" and e["data"]["tool"] == "play_game"]
    preview, = [e for e in played if e["receipt"]["playtest"].get("evidence_scope") == "choice_preview"]
    final = [e for e in played if e is not preview]
    assert {e["receipt"]["playtest"]["id"] for e in final} == {p["id"] for p in task["playtests"]}
    assert all(e["output_truncated"] == (e["output_chars"] > 4000) for e in played)
    assert all(len(e["output"]) == min(e["output_chars"], 4000) for e in played)
    assert all(e["receipt"]["playtest"]["report_sha"] for e in played)


def test_rollback_reuses_the_verified_plan_without_refunding_pages(services):
    step = 0

    def walkthrough(fun):
        return call("write_file", path=FILE, content=json.dumps(dict(example(), fun=fun), ensure_ascii=False))

    def script(messages, tools):
        nonlocal step
        if not tools:  # Independent visual reviews are not maker steps.
            return reply("")
        step += 1
        if step == 1:
            return complete_prototype()
        if step == 2:
            return reply("", walkthrough("在林地种两棵树，观察树荫变化"))
        if step == 3:
            return reply("", walkthrough("在林地种两棵树，让树荫覆盖草地"),
                         call("write_file", path="src/main.js", content="function broken( {"))
        if step == 4:
            return reply("", call("read_file", path=FILE))
        if step == 5:
            return reply("", walkthrough("在林地种两棵树，观察新叶生长"))
        return reply("已复验")

    service = services(script)
    project = service.storage.create_project("林地回退", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    diag = task["diagnostics"]
    assert diag.get("champion_restores") == 1, diag.get("mind_delivery")
    before, failed, after = diag["mind_delivery"]
    assert before["status"] == after["status"] == "played", after
    assert "engine_" in failed["issue"]
    assert after["pages"]["used"] == before["pages"]["used"] + 2
    assert len({x["revision"] for x in (before, failed, after)}) == 3
    assert run["champion"]["restores"][0]["restored_revision"] == before["revision"]
    assert "新叶生长" in service.storage.read_game_file(project["id"], "PLAN.md")


def test_maker_writes_just_the_walkthrough_to_schedule_both_devices(services):
    def script(messages, tools):
        if len(service.model.requests) == 1:
            return complete_prototype()
        if len(service.model.requests) == 2:
            return reply("", call("write_file", path=FILE, content=json.dumps(example(), ensure_ascii=False)))
        return reply("游戏已制作完成。")

    service = services(script)
    project = service.storage.create_project("春林", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = create(service, project, prompt="从零做一个静音游戏，种两棵树。")
    task = run["tasks"][0]
    assert "playthrough.json" in str(service.model.requests[1]["messages"])
    result, = task["diagnostics"]["mind_delivery"]
    assert result["status"] == "played", result
    assert set(result["generated"]) == {"PLAN.md", "game-assets.json", "game-design.json", "STYLE.md"}
    assert len(task["playtests"]) == 2
    mobile, desktop = task["playtests"]
    assert mobile["device"] == "mobile" and desktop["device"] == "desktop"
    assert mobile["revision"] == desktop["revision"] == service.storage.game_revision(project["id"])
    assert mobile["input_actions"] == ["touch"] * 5 and desktop["input_actions"] == ["key"] * 5
    assert all(task["engine_checks"][action]["ok"] for action in ("validate", "run"))
    assert all(x["passed"] for item in (mobile, desktop) for x in item["checks"])
    assert run["status"] != "completed"  # No visual review was supplied.
    checks = run["champion"]["checkpoints"]
    assert any("mind_play" in item["label"] and item["metrics"]["playtest_ok_count"] == 2 for item in checks)
    assert "已制作完成" not in run["summary"]
    assert "未完成" in run["summary"]

    # A lost file invalidates the earlier same-revision checks and must
    # never allow the incomplete receipt to become a fresh best version.
    from ruojing.runtime.evolution import record_agent_champion_checkpoint
    pid = project["id"]
    frame = service.storage.project_dir(pid) / mobile["directory"] / mobile["screenshots"][0]["file"]
    frame.write_bytes(b"damaged")
    updated = record_agent_champion_checkpoint(run, service.storage, pid, label="复核", round_no=42, task=task)
    assert updated["invalidated"] and updated["metrics"]["invalid_evidence"]
    assert not updated["promoted"] and not updated["champion_after"]
    assert not record_agent_champion_checkpoint(run, service.storage, pid, label="重查", round_no=43, task=task)["promoted"]
