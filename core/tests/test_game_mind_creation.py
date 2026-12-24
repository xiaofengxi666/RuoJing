"""Exercise the native GameMind maker through the ordinary tool and delivery paths."""
import asyncio
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.quality import HIGH_GATES
from ruojing.runtime.team import Team
from ruojing.tools.playtest import creation_playtest_view
from ruojing.world.model import route_insight


def make_game(service, project, goal="从零制作一款寻月游戏。"):
    async def execute():
        team = Team(service)
        run = team.start(project["id"], goal, mode="agent", creation_stage="deliver", quality="high",
                         game_wiki_enabled=False, knowledge_enabled=False,
                         generation_options={"image": False, "model3d": False})
        await team.active[run["id"]]
        return run

    return asyncio.run(execute())


def test_original_game_request_with_a_known_genre_does_not_install_a_template(services):
    service = services(lambda messages, tools: reply("尚未制作。"))
    service.settings.update({"agent": {"web_game_mind": True}})
    project = service.storage.create_project("光斑", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = make_game(service, project, "制作一个节奏游戏，跟着荷叶摇动按键。做成中文原创、可离线部署的网页游戏。")
    assert run["remix_route"]["kind"] == "original"
    assert not run.get("project_baselines")
    assert run["game_production"]["game_mind"]
    assert "# GameMind" in service.model.requests[0]["messages"][0]["content"]
    first = service.model.requests[0]["messages"][0]["content"]
    assert "轨迹、判定和显示共用时钟" in first
    assert "正文和选项间" not in first


@pytest.mark.parametrize("prompt,expected", [
    ("做一款资源调度游戏，要提前分配物资。", ["代价和收益"]),
    ("一段水乡的互动小说。", ["后续人物"]),
    ("绳桥上踩点过河，失误后能接上节拍。", ["判定点"]),
    ("相邻格跟随变色，要能撤销。", ["预览范围"]),
    ("An interactive fiction game with a grid puzzle.", ["后续人物", "预览范围"]),
    ("做一个跳跃游戏《棋盘》，不要分支剧情，也不用音游。", []),
])
def test_mind_uses_only_applicable_interaction_advice(prompt, expected):
    from ruojing.runtime.web_creation import mind_brief

    brief = mind_brief(silent=True, prompt=prompt, art_guidance=True)
    assert [s for s in ("代价和收益", "后续人物", "判定点", "预览范围") if s in brief] == expected
    assert "按要求保持静音" in brief and "收起纯键盘提示" in brief
    assert prompt not in brief


def test_mind_first_write_and_world_in_same_play_receipt(services):
    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("write_file", path="src/main.js", content="""
                let phase = "ready", moons = 0;
                window.__ruojingInspect = () => ({phase, moons});
                window.addEventListener('keydown', e => {
                  if (e.code === 'Space' && !e.repeat) {
                    phase = 'playing';
                    document.body.textContent = String(++moons);
                  }
                });
            """))
        if n == 2:
            return reply("", call("play_game", name="收集月亮", device="desktop",
                                  steps=[dict(action="key", key="Space", label="收集", capture=True)]))
        return reply("不完整的原型。")

    service = services(script)
    assert service.settings.get("agent.web_game_mind") is False
    service.settings.update({"agent": {"web_game_mind": True}})
    project = service.storage.create_project("月色", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = make_game(service, project)
    policy = run["game_production"]
    assert policy["game_mind"] and policy["free_creation"] and policy["auto_visual_review"]
    assert run["runtime_settings"]["web_free_creation"] and not policy.get("autonomous")
    assert set(policy["gates"]) == set(HIGH_GATES) and run["status"] != "completed"
    first, second, third = service.model.requests[:3]
    assert {"write_file", "ask_user", "read_file", "edit_file"} <= set(first["tools"])
    assert "# GameMind" in first["messages"][0]["content"]
    assert service.settings.get("agent.web_game_mind_art_guidance") is False
    assert policy["game_mind_art_guidance"] is False
    assert "保留清晰的终点" not in first["messages"][0]["content"]
    assert "游戏美术与视觉引导" not in first["messages"][0]["content"]
    overview = json.loads(tool_results(first["messages"])[0])
    assert overview["game_mind"]["check"] and not any(p.startswith("vendor/") for p in overview["files"])
    assert len(tool_results(first["messages"])) == 4
    assert "creation_state" not in overview
    assert {"play_game", "read_file", "discover_tools"} <= set(second["tools"])
    assert "save_production_contract" not in second["tools"]
    assert "save_production_contract" in third["tools"]
    from ruojing.runtime.web_creation import MIND_ART_REVIEW

    assert any(MIND_ART_REVIEW in str(row.get("content")) for row in third["messages"])
    assert not any(MIND_ART_REVIEW in str(row.get("content")) for row in first["messages"])
    view = json.loads(tool_results(third["messages"])[-1])
    assert view["page_budget"]["used"] == 1
    assert view["world_model"]["observed"] == 2
    assert {item["field"] for item in view["world_model"]["examples"]} == {"phase", "moons"}
    assert view["world_model"]["examples"][0]["after"] == "playing"
    pair = view["world_model"]["visual_check"]
    assert pair["step_indices"] == [-1, 0] and pair["step"] == 1 and pair["field"] == "moons"
    assert [pair["before_file"], pair["after_file"]] == [s["file"] for s in view["screenshots"]]


@pytest.mark.parametrize("opening,mind", [(True, True), (False, True), (False, False)])
def test_mind_visual_review_reaches_both_delivery_paths_only_once(opening, mind):
    from types import SimpleNamespace
    from ruojing.runtime.web_creation import MIND_ART_REVIEW, begin_delivery

    preview = dict(id="p", run_id="r", device="mobile", revision="current", ok=True,
                   scenario={"entry": "index.html"}, screenshots=[dict(file="first.png")], input_actions=["touch"])
    ctx = SimpleNamespace(run_id="r", project={"initial_scaffold_revision": "blank"},
                          state={"game_production": {"game_mind": mind}, "playtests": {"p": preview}})
    agent = SimpleNamespace(ctx=ctx, execution={"mind_opening": opening, "step": 3},
                            result=SimpleNamespace(diagnostics={}), _history=[])
    begin_delivery(agent)
    begin_delivery(agent)
    message, = agent._history
    assert message["content"].count(MIND_ART_REVIEW) == int(mind)
    assert ("playthrough.json" in message["content"]) is opening
    assert "save_production_contract" in message["content"]


@pytest.mark.parametrize("change", ["no_read", "edited"])
def test_mind_does_not_force_first_write_when_preload_is_unsafe(services, change):
    service = services(lambda *_: reply("留待复核。"))
    service.settings.update({"agent": {"web_game_mind": True}})
    project = service.storage.create_project("月色", "web", "2d")
    service.ensure_scaffold(project["id"])
    goal = "从零制作一款寻月游戏。"
    if change == "edited":
        service.storage.write_game_bytes(project["id"], "style.css", b"/* user */")
    else:
        goal += "禁止读取工程。"
    run = make_game(service, project, goal)
    first = service.model.requests[0]
    assert not tool_results(first["messages"])
    assert "read_file" in first["tools"]
    assert run["status"] != "completed"


def test_mind_feedback_bounded_actual_inputs_only():
    changes = {f"value{i}": i for i in range(35)}
    actions = [dict(action="key", key="Space"), dict(action="wait"), dict(action="touch", selector="#moon")]
    report = dict(id="pt", name="月亮", device="desktop", report_url="local", initial={"state": dict(changes, phase="menu")},
                  scenario={"steps": actions}, ok=True, screenshots=[{}], input_actions=["key", "touch"],
                  steps=[dict(action=actions[0], observation={"state": dict.fromkeys([*changes, "phase"], 1)}),
                         dict(action=actions[1], observation={"state": {"phase": "done", "time": 2}}),
                         dict(action=actions[2], observation={"state": {"phase": "ready", "time": 6}})])
    result = route_insight(report)
    assert result["truncated"] and len(result["examples"]) == 8
    assert {e["step"] for e in result["examples"]} == {1, 3}
    assert result["examples"][1]["before"] == "done"
    for change in (dict(ok=False), dict(blocked_inputs=["missing"]), dict(blocked_requests=["external"]),
                   dict(nonfinite_state=["x"]), dict(errors=["failure"]), dict(visual_setup=True), dict(standalone=True),
                   dict(steps=report["steps"][:1]), dict(screenshots=[]), dict(input_actions=[])):
        assert route_insight({**report, **change})["observed"] == 0
    report["steps"][0]["reloaded"] = report["steps"][2]["reloaded"] = True
    assert not route_insight(report)["observed"]


def test_mind_uses_adjacent_stills_with_matching_states_only():
    actions = [dict(action="key", key="Enter"), dict(action="wait"), dict(action="touch", selector="#pick")]
    states = [dict(phase="menu", count=0), dict(phase="playing", count=0),
              dict(phase="playing", count=1), dict(phase="playing", count=2)]
    shots = [dict(file=f"frame-{i}.png", step_index=i - 1, state=s, sha256="same") for i, s in enumerate(states)]
    report = dict(id="pt", name="采摘", device="mobile", report_url="local", initial={"state": states[0]},
                  scenario={"steps": actions}, ok=True, screenshots=shots, input_actions=["key", "touch"],
                  steps=[dict(action=a, observation={"state": s}) for a, s in zip(actions, states[1:])])
    pair = route_insight(report)["visual_check"]
    assert pair["field"] == "count" and pair["step"] == 3 and pair["step_indices"] == [1, 2]
    assert pair["before_file"] == "frame-2.png" and pair["after_file"] == "frame-3.png"
    assert "完全相同" in pair["hint"]
    # The opening and the end alone cannot isolate the effect of the last action.
    for subset in ([shots[0], shots[-1]], [shots[1], shots[-1]], [shots[2], dict(shots[-1], state=states[2])],
                   [dict(shots[2], state=dict(phase="playing", count=True)), shots[-1]],
                   [dict(shots[2], sequence=[{}]), shots[-1]], [shots[2], dict(shots[-1], state_error="lost")]):
        assert "visual_check" not in route_insight(dict(report, screenshots=subset))


def test_mind_flags_a_possible_double_advance_only_for_actual_inputs():
    key = dict(action="key", key="Enter")
    actions = [key, dict(action="wait"), key, key, key]
    report = dict(id="pt", name="关卡", device="desktop", report_url="local", initial={"state": {"level": 1}},
                  scenario={"steps": actions}, ok=True, screenshots=[{}], input_actions=["key"],
                  steps=[dict(action=action, observation={"state": {"level": n}})
                         for action, n in zip(actions, [3, 5, 6, 1, 4])])
    report["steps"][-1]["reloaded"] = True
    result = route_insight(report)
    assert [(r["step"], r["before"], r["after"]) for r in result["review"]] == [(1, 1, 3)]
    assert report["ok"] and "review" not in report
    report["steps"][0]["observation"]["state"]["level"] = 2
    assert "review" not in route_insight(report)
    report["steps"][2]["observation"]["state"]["level"] = 7
    report["screenshots"] = [dict(file=f"frame-{i}.png", state=row["observation"]["state"], step_index=i)
                             for i, row in enumerate(report["steps"])]
    pair = route_insight(report)["visual_check"]
    assert pair["step_indices"] == [1, 2] and pair["field"] == "level"


def test_mind_reports_only_entirely_offscreen_rendered_controls_and_hud():
    action = dict(action="key", key="Space")
    off = dict(width=100, height=45, visibility="visible", display="block", effective_opacity=1,
               in_viewport=False, enabled=True)
    hidden = dict(off, in_viewport=True, effective_opacity=0)
    observation = dict(state={"score": 0}, controls=[off, hidden], hud=[off])
    report = dict(id="pt", name="节拍", device="desktop", report_url="local", initial=observation,
                  scenario={"steps": [action]}, ok=True, screenshots=[{}], input_actions=["key"],
                  steps=[dict(action=action, observation={**observation, "state": {"score": 1}})])
    result = route_insight(report)
    assert result["observed"] == 1 and len(result["review"]) == 1
    warning = result["review"][0]
    assert warning["field"] == "viewport" and warning["step"] == 0 and warning["controls"] == 1
    report["initial"] = dict(state={"score": 0})
    assert route_insight(report)["review"][0]["step"] == 1
    for change in (dict(hud=[]), dict(hud=[hidden]), dict(controls=[hidden]), dict(controls=[dict(off, enabled=False)]),
                   dict(controls=[off, dict(off, in_viewport=True)]), dict(hud=[dict(off, in_viewport=True)])):
        report["steps"][0]["observation"] = {**observation, **change}
        assert "review" not in route_insight(report)


def test_mind_failed_input_uses_actual_interval_and_keeps_failure():
    timing = [dict(step=0, target_ms=0, actual_ms=0), dict(step=12, target_ms=17700, actual_ms=18184),
              dict(step=13, target_ms=19200, actual_ms=19205)]
    view = dict(ok=False, errors=[], world_model={"observed": 0}, input_timing=timing,
                checks=[dict(step=12, passed=True), dict(step=13, passed=False)])
    output = creation_playtest_view(view, 2)
    assert not output["ok"] and output["world_model"]["observed"] == 0
    assert output["timing_check"]["step_indices"] == [12, 13]
    assert (output["timing_check"]["planned_ms"], output["timing_check"]["actual_ms"]) == (1500, 1021)
    assert "timing_check" not in view
    for other in (dict(view, input_timing=timing[:2]), dict(view, checks=[]), dict(view, ok=True, screenshots=[]),
                  {key: val for key, val in view.items() if key != "world_model"}):
        assert "timing_check" not in creation_playtest_view(other, 2)


def test_mind_resizes_only_after_last_mobile_input_and_does_not_accept_it_as_a_new_route(services):
    def script(messages, tools):
        n = len(service.model.requests)
        if n == 1:
            return reply("", call("write_file", path="src/main.js", content="""
                document.body.innerHTML = '<button id="pick">拿起</button><button id="gone" hidden></button>' +
                    '<button id="hidden" style="opacity:0;pointer-events:none"></button><div id="sun"></div>' +
                    '<div id="carousel"><button id="scroll"></button></div>';
                const css = document.createElement('style');
                css.textContent = 'body{margin:0;overflow:hidden}button{position:absolute;top:60px;left:260px;' +
                    'width:110px;height:52px}#sun{width:180vw}#carousel{position:absolute;top:160px;left:0;' +
                    'width:100%;height:140px;overflow:auto}';
                document.head.append(css);
                let count = 0;
                const pick = document.querySelector('#pick');
                pick.onclick = () => {
                  count++;
                  if (count > 1) pick.style.left = '10px';
                };
                window.__ruojingInspect = () => ({phase:'playing', count, width:innerWidth});
            """))
        if n in (2, 3, 4):
            times = 2 if n == 3 else 1
            options = {"width": 390, "height": 844} if n == 4 else {}
            return reply("", call("play_game", name=f"取物{n}", device="mobile", **options, steps=[
                dict(action="touch", selector="#pick", label=f"拿起{i}", capture=True) for i in range(times)]))
        return reply("原型待验证。")

    service = services(script)
    service.settings.update({"agent": {"web_game_mind": True}})
    project = service.storage.create_project("取物", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("Chromium unavailable")
    run = make_game(service, project)
    assert run["status"] != "completed"
    views = [json.loads(tool_results(req["messages"])[-1]) for req in service.model.requests[2:5]]
    assert len(views) == 3
    for i, view in enumerate(views):
        assert view["ok"], view["errors"]
        assert view["page_budget"]["used"] == i + 1
        observation = view["last_observation"]
        assert observation["viewport"] == {"width": 390, "height": 844}
        assert observation["state"]["width"] == 390
        assert observation["state"]["count"] == (2 if i == 1 else 1)
        assert len(view["screenshots"]) == (3 if i == 1 else 2)
    layout = views[0]["world_model"]["narrow_layout"]
    assert (layout["width"], layout["height"]) == (320, 568)
    assert [(v["id"], v["right"]) for v in layout["cropped"]] == [("pick", 50)]
    assert "narrow_layout" not in views[1]["world_model"]
    assert "narrow_layout" not in views[2]["world_model"]


def test_narrow_layout_failure_never_reports_a_clean_measurement():
    from ruojing.playtesting import _narrow_layout

    class Page:
        errors = []
        blocked = []

        async def send(self, method, params):
            raise ValueError("page already closed")

    assert asyncio.run(_narrow_layout(Page())) == {"unavailable": True}


def test_narrow_layout_measures_vertical_crop_but_leaves_scrollable_lists_alone(services, tmp_path):
    from ruojing.playtesting import PlayScenario, run_scenario

    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("短屏", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html>
      <meta name="viewport" content="width=device-width,initial-scale=1">
      <style>
        body{margin:0;overflow:hidden}
        button{position:absolute;left:20px;top:547px;width:90px;height:54px}
        #high{top:-8px}
        aside{position:relative;left:180px;width:132px;height:550px;overflow-y:scroll}
      </style>
      <button id="play">开始</button>
      <button id="high">设置</button>
      <aside><button id="scroll">更多</button></aside>
      <script>window.__ruojingInspect=()=>({phase:'ready'});</script>""", encoding="utf-8")
    route = PlayScenario(name="短屏试按", device="mobile", steps=[
        dict(action="touch", selector="#play", label="开始")])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "proof", route, narrow_layout=True))
    assert result["ok"], result["errors"]
    clipping = {box["id"]: (box["top"], box["bottom"]) for box in result["narrow_layout"]["cropped"]}
    assert clipping == {"play": (0, 33), "high": (8, 0)}
    assert result["steps"][0]["observation"]["viewport"] == {"width": 390, "height": 844}


def test_wrap_hint_identifies_the_original_frame_and_skips_deliberate_breaks(services, tmp_path):
    from ruojing.playtesting import PlayScenario, run_scenario
    from ruojing.runtime.mind_delivery import _summary

    service = services(lambda *_: pytest.fail("offline test"))
    project = service.storage.create_project("对白", "web", "2d")
    browser = service.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    game = tmp_path / "game"
    game.mkdir()
    (game / "index.html").write_text("""<!doctype html>
      <meta name="viewport" content="width=device-width,initial-scale=1">
      <style>p,span{display:block;width:7em;font:16px/1.6 sans-serif}</style>
      <p hidden style="display:none">月光下有八个汉字</p>
      <p>手动换行的诗句<br>月</p>
      <p aria-hidden="true">月光下有八个汉字</p>
      <p id="line">这把红伞要借给谁</p>
      <button id="next">下一幕</button>
      <script>
        let page = 0;
        next.onclick=()=>{page++; line.textContent="终于等到你了"};
        window.__ruojingInspect=()=>({page});
      </script>""", encoding="utf-8")
    route = PlayScenario(name="对话", device="mobile", steps=[
        dict(action="touch", selector="#next", label="下一幕")])
    result = asyncio.run(run_scenario(browser, game, tmp_path / "proof", route, narrow_layout=True))
    assert result["ok"], result["errors"]
    result.update(id="pt", report_url="local", scenario=route.model_dump())
    first, second = result["screenshots"]
    assert "short_line" not in second and "short_line" not in result["narrow_layout"]
    info = route_insight(result)
    hint = info["short_line"]
    assert (hint["id"], hint["tail"], hint["width"], hint["frame"]) == ("line", "谁", 390, first["file"])
    assert _summary(dict(result, world_model=info))["short_line"] == hint
    del first["short_line"]
    assert "short_line" not in route_insight(result)
    result["narrow_layout"]["short_line"] = dict(width=320, id="next", tail="站")
    resized = route_insight(result)["short_line"]
    assert resized["resized"] and "frame" not in resized


def test_mind_calls_for_a_positive_example_only_when_a_round_has_repeated_losses():
    action = dict(action="touch", selector="#collect")
    states = [dict(phase=phase, hits=0, misses=loss, score=0) for phase, loss in
              [("ready", 0), ("playing", 1), ("playing", 1), ("result", 4), ("playing", 0)]]
    report = dict(id="pt", name="采摘", device="mobile", report_url="local", initial={"state": states[0]},
                  scenario={"steps": [action]*4}, ok=True, screenshots=[{}], input_actions=["touch"],
                  steps=[dict(action=action, observation={"state": s}) for s in states[1:]])
    hint = route_insight(report)["outcome_check"]
    assert (hint["step"], hint["field"], hint["value"], hint["other"], hint["total"]) == (3, "hits", 0, "misses", 4)
    for change in (dict(hits=1), dict(misses=0), dict(misses=True), dict(hits=None)):
        original = states[2].copy()
        states[2].update(change)
        assert "outcome_check" not in route_insight(report)
        states[2].update(original)
    for phase in ("playing", "won"):
        states[3]["phase"] = phase
        assert "outcome_check" not in route_insight(report)
    states[3]["phase"] = "lost"
    assert route_insight(report)["outcome_check"]["total"] == 4
    report["steps"][1]["reloaded"] = True
    assert "outcome_check" not in route_insight(report)
