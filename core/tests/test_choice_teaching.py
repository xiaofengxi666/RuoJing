import asyncio
import copy
import json

import pytest

from conftest import call, reply, tool_results
from ruojing.choice_teaching import choose, same_play, teaching_result
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.quality_routes import ROUTE_FILE
from ruojing.runtime.strategy_search import check_strategy_search
from ruojing.runtime.team import Team
from ruojing.strategy_search import observation, strategy_plan
from ruojing.tools import playtest
from test_strategy_search import BRIDGE, BRIDGE_PROMPT, bridge_routes, harvest, harvest_report, search_agent


def screen(*lines):
    return dict(lines=list(lines), buttons=[dict(text="等待 1 回合", x=110, y=120), dict(text="→", x=80, y=120)])


def test_cue_follower_needs_an_available_action_and_an_effect_not_a_button_or_hud():
    cue = "按空格或点按「等待 1 回合」，下一滑可捕金鱼"
    visible = screen(cue)
    assert choose(visible, "desktop")["target"] == ["key", "Space"]
    assert choose(visible, "mobile")["target"] == ["point", 110, 120]
    for text in ("冰棱挡路，等一回合下沉", "等待 1 回合", "按空格", "点击→", "不要" + cue, "按空格，不能捉金鱼", "得分 300"):
        for device in ("desktop", "mobile"):
            assert "target" not in choose(screen(text), device)
    assert "target" not in choose(dict(lines=[cue], buttons=[]), "mobile")
    assert "target" not in choose(dict(lines=[cue], buttons=visible["buttons"] * 2), "mobile")
    assert choose(screen(cue, "按向右，可捕金鱼"), "desktop")["policy"] == "ambiguous"


def test_gap_policy_uses_immediate_benefit_not_order_or_largest_number():
    buttons = [dict(text="补气", x=10, y=20, parts=["补气", "氧气 +8"]),
               dict(text="补水", x=40, y=50, parts=["补水", "水源容量 +2"])]
    for order in (buttons, buttons[::-1]):
        def prediction(line):
            return choose(dict(lines=[line], buttons=order), "mobile")

        assert prediction("氧气还缺 1 · 水源还缺 3")["target"] == ["point", 40, 50]
        assert prediction("氧气缺 3 · 水源缺 1")["target"] == ["point", 10, 20]
        assert prediction("氧气缺 1 · 水源缺 1")["policy"] == "ambiguous"
        for text in ("氧气缺 0 · 水源缺 0", "氧气缺 1", "氧气缺 1 · 氧气缺 5 · 水源缺 2"):
            assert "target" not in prediction(text)


@pytest.mark.parametrize(("cue", "first"), [("按 W，可获得果实", "guided"), ("按向下，可获得果实", "misdirected"),
                                             ("果实 100", "unclear"), ("按 A，可获得果实", "unobserved")])
def test_grading_uses_witnessed_inputs_and_keeps_feedback_out_of_first_choice(cue, first):
    scenario = harvest()
    plan = strategy_plan(scenario)
    reports = [harvest_report(), harvest_report()]
    left, right = reports
    for report, key in zip(reports, ["KeyW", "ArrowDown"]):
        page = screen(cue)
        sample = dict(screen=page, first=choose(page, "desktop"),
                      retry=choose(page, "desktop", retry_lines=["下次按 W，可获得果实"]))
        report["steps"][1].update(action=dict(action="key", key=key), teaching=sample)
    right["id"] = "pt_other"

    def diagnose():
        return teaching_result(left, right, 1, observation(left, scenario, plan, original=True), observation(right, scenario, plan))

    assert diagnose() is None
    right["steps"][4]["observation"]["state"]["score"] = right["screenshots"][1]["state"]["score"] = 10
    assert diagnose()["first"] == first and diagnose()["retry"] == "guided"
    right["steps"][4]["observation"]["state"]["score"] = right["screenshots"][1]["state"]["score"] = 30
    assert diagnose()["higher"] == "alternate"
    assert diagnose()["first"] == {"guided": "misdirected", "misdirected": "guided"}.get(first, first)
    right["steps"][4]["observation"]["state"]["score"] = right["screenshots"][1]["state"]["score"] = 10
    right["steps"][4]["observation"]["state"]["lives"] = right["screenshots"][1]["state"]["lives"] = 3
    assert diagnose() is None
    right["steps"][4]["observation"]["state"]["lives"] = right["screenshots"][1]["state"]["lives"] = 2
    right["steps"][1]["teaching"]["screen"]["lines"] = ["另一个开局"]
    assert diagnose() is None
    del right["steps"][1]["teaching"]
    assert diagnose() is None


def test_teaching_recheck_compares_intermediate_states_not_just_end_scores():
    previous = harvest_report()
    current = copy.deepcopy(previous)
    current["steps"][0]["observation"]["text"] = "提示已更新"
    assert same_play(previous, current)
    current["steps"][1]["observation"]["state"]["turn"] = True
    assert not same_play(previous, current)


@pytest.mark.parametrize("mode", ["css", "changed", "corrupted", "quota", "disabled", "wrong"])
def test_teaching_recheck_respects_provenance_budget_and_observed_rules(search_agent, monkeypatch, mode):
    agent = search_agent
    ctx = agent.ctx
    store = ctx.services.storage
    browser = playtest.run_scenario
    edited = False

    async def measured(executable, game, folder, scenario, **options):
        report = await browser(executable, game, folder, scenario, **options)
        if scenario.name == "strategy-4":
            report["steps"][4]["observation"]["state"]["score"] = report["screenshots"][1]["state"]["score"] = 10
        cue = "按向下，可获得果实" if mode == "wrong" else "按 W，可获得果实"
        page = screen(cue if edited else "请选择")
        report["steps"][1].update(action=scenario.steps[1].model_dump(),
                                  teaching=dict(screen=page, first=choose(page, scenario.device)))
        if edited and mode == "changed" and scenario.name == "strategy-2":
            report["steps"][3]["observation"]["state"]["score"] -= 1
        return report

    monkeypatch.setattr(playtest, "run_scenario", measured)
    ctx.state["game_production"]["decision_recheck"] = mode != "disabled"
    store.write_game_file(ctx.project_id, "style.css", "aside {display:none}")
    asyncio.run(playtest.record_playtest(ctx, harvest()))
    asyncio.run(check_strategy_search(agent))
    trial = agent.result.diagnostics["strategy_search"]
    study = trial["teaching"]
    assert trial["status"] == "not_found" and study["first"] == "unclear"
    assert agent.calls == ["strategy-2", "strategy-4"]
    if mode == "disabled":
        assert study["recheck_skipped"] == "disabled" and not study.get("requested")
        return
    assert study["requested"] and "首次选择模拟" in agent._history[-1]["content"]
    store.write_game_file(ctx.project_id, ROUTE_FILE, "{}")
    asyncio.run(check_strategy_search(agent))
    assert study["recheck_skipped"] == "no_teaching_edit" and len(agent.calls) == 2
    if mode == "corrupted":
        ctx.state["choice_previews"][study["alternate_id"]]["report_sha"] = "corrupted"
    if mode == "quota":
        ctx.state["used_playtest_pages"] = 5
    edited = True
    store.write_game_file(ctx.project_id, "style.css", "aside {display:block}")
    asyncio.run(check_strategy_search(agent))
    if mode in {"corrupted", "quota"}:
        assert study["recheck_skipped"] == ("invalid_evidence" if mode == "corrupted" else "page_budget")
        assert "recheck" not in study and len(agent.calls) == 2
        return
    assert study["recheck"]["result"] == {"css": "guided", "wrong": "misdirected", "changed": "changed_play"}[mode]
    store.write_game_file(ctx.project_id, "style.css", "aside {display:flex}")
    asyncio.run(check_strategy_search(agent))
    assert trial["status"] == "stale" and agent.calls[2:] == ["收获", "strategy-2"]
    assert playtest.used_playtest_pages(ctx.state) == 6


def test_real_browser_policy_does_not_read_hidden_controls_state_or_the_answer(tmp_path, services):
    service = services(None)
    browser = service.engine_for(service.storage.create_project("新手", "web", "2d")).browser()
    if not browser:
        pytest.skip("requires Chromium")
    (tmp_path / "index.html").write_text('''<!doctype html><meta charset="utf-8">
        <p hidden>点按等待，可获得星星</p><p style="opacity:0">点按等待，可获得星星</p>
        <p style="position:absolute;left:-1200px">点按等待，可获得星星</p>
        <p>点按跳过，可获得星星</p><button disabled>跳过</button>
        <button aria-label="点按等待，可获得星星" id="best">等待</button>
        <button id="other" onclick="document.querySelector('aside').hidden=false">出发</button>
        <aside hidden>下次点按等待，可获得星星</aside>
        <script>window.__ruojingInspect=()=>({hint:'点按等待，可获得星星'});</script>''', "utf8")
    scenario = PlayScenario(name="操作提示", device="mobile", seed=11,
                            steps=[dict(action="touch", selector="#other", label="点按等待，可获得星星")])
    report = asyncio.run(run_scenario(browser, tmp_path, tmp_path / "report", scenario, teaching_window=(0, 0)))
    assert report["ok"], report["errors"]
    step, = report["steps"]
    teaching = step["teaching"]
    assert teaching["first"] == {"policy": "no_cue"}
    assert [item["text"] for item in teaching["screen"]["buttons"]] == ["等待", "出发"]
    assert teaching["retry"]["target"][1:] != step["input_point"]


@pytest.mark.parametrize("repair_first", [False, True])
def test_real_agent_requests_one_teaching_edit_and_replays_the_same_bridge_decision(services, repair_first):
    edits = []
    repairs = []
    routes = bridge_routes()

    def script(messages, tools):
        prompts = [str(message["content"]) for message in messages if message["role"] == "user"]
        if repair_first and not tool_results(messages):
            return reply("", call("play_game", name="守桥", device="mobile", seed=817, steps=routes["mobile"]["A"]))
        if repair_first and any(text.startswith("发现替代走法") for text in prompts) and len(repairs) < 2:
            if not repairs:
                repairs.append("read")
                return reply("", call("read_file", path="tuning.json"))
            repairs.append("edit")
            old = '"id":"upgrade_gain","name":"升级增量","value":2'
            return reply("", call("edit_file", path="tuning.json", edits=[dict(old=old, new=old[:-1] + "3")]))
        if any(text.startswith("首次选择模拟") for text in prompts):
            if not edits:
                edits.append("read")
                return reply("", call("read_file", path="index.html"))
            if edits == ["read"]:
                edits.append("edit")
                old = "byId('message').textContent = message;"
                new = old + """
  if (state.phase === 'playing') {
    const [main, branch] = waves[state.turn];
    byId('message').textContent = `主河还缺 ${Math.max(0,main-state.main)} · 支流还缺 ${Math.max(0,branch-state.branch)}。` + message;
  }"""
                return reply("", call("edit_file", path="index.html", edits=[dict(old=old, new=new)]))
        return reply("验收当前版本")

    service = services(script)
    store = service.storage
    project = store.create_project("双河教学", "web", "2d")
    if not service.engine_for(project).browser():
        pytest.skip("requires Chromium")
    pid = project["id"]
    for path in ("index.html", "src/main.js", "tuning.json"):
        content = (BRIDGE / path).read_text("utf8")
        if path == "tuning.json" and not repair_first:
            tuning = json.loads(content)
            next(row for row in tuning["parameters"] if row["id"] == "upgrade_gain")["value"] = 3
            content = json.dumps(tuning)
        store.write_game_file(pid, path, content)
    if not repair_first:
        store.write_game_file(pid, ROUTE_FILE, json.dumps(routes))
    team = Team(service)

    async def play():
        prompt = BRIDGE_PROMPT.splitlines()[0] if repair_first else BRIDGE_PROMPT
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver", quality="low", game_wiki_enabled=False)
        await team.active[run["id"]]
        return run

    run = asyncio.run(play())
    task = run["tasks"][0]
    trial = task.get("diagnostics", {}).get("strategy_search")
    assert trial and edits == ["read", "edit"], (run["error"], trial, task.get("result"))
    study = trial["teaching"]
    assert study["first"] == "unclear" and study["requested"]
    check = study["recheck"]
    assert check["revision"] != study["revision"] and check["result"] == "guided", check
    assert check["teaching"]["policy"] == "gap"
    assert check["reference"]["ending"]["score"] == 14 and check["alternative"]["ending"]["score"] == 13
    assert {study["alternate_id"], check["teaching"]["alternate_id"]}.isdisjoint(row["id"] for row in task["playtests"])
    if repair_first:
        assert repairs == ["read", "edit"] and trial["attempts"][0]["outcome"] == "rejoined"
        assert trial["recheck"]["outcome"] == "different" and trial["recheck"]["revision"] == study["revision"]
        assert trial["reference"]["ending"]["score"] == trial["attempts"][0]["observation"]["ending"]["score"] == 13
        assert len(task["playtests"]) == 1 and run["status"] != "completed"
    else:
        assert run["status"] == "completed", run["error"]
        assert json.loads((store.game_dir(pid) / ROUTE_FILE).read_text("utf8")) == routes
