"""The same Web creation plan is previewed, installed and used by the game."""
import asyncio

import pytest

from conftest import reply
from ruojing.creation_kits import component_matches, install_components
from ruojing.game_components_api import CATALOG
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.team import Team
from ruojing.skeletons import TIDELINE, WIND, match_template
from ruojing.templates_api import TemplateQuery, creation_plan


TOWER = "制作一个二次元风格的塔防游戏"
HARBOR = "做一款星鲸冒险游戏，包含角色档案、技能栏和祝福三选一"


@pytest.mark.parametrize("prompt,expected", [
    (TOWER, TIDELINE), ("做日系动漫塔防", TIDELINE), ("Make an anime tower defense game", TIDELINE),
    ("做二次元塔防，用风机守住水渠", WIND), ("用《风渠守护》做二次元塔防", WIND),
    ("做二次元塔防，不要干员部署", WIND), ("做塔防，不要二次元", WIND),
    ("做二次元塔防，混合推箱子", None), ("从零制作二次元塔防", None),
])
def test_art_style_only_resolves_compatible_tower_games(prompt, expected):
    assert match_template(prompt, "2d") == expected


def test_preview_resolves_specific_features_and_honours_exclusions():
    get = lambda p: creation_plan(TemplateQuery(prompt=p, dimension="2d"))
    assert not get(TOWER)["free_creation_eligible"]
    assert get(HARBOR)["free_creation_eligible"]
    assert not get(HARBOR + "，需要规则仿真")["free_creation_eligible"]
    assert not get(HARBOR + "，桌面手机 A/B 路线")["free_creation_eligible"]
    assert not get(HARBOR + "\n玩法验收契约：{")["free_creation_eligible"]
    assert get(TOWER)["templates"][0]["id"] == TIDELINE
    assert [row["id"] for row in get(TOWER)["components"]] == ["tideline-crew"]
    named = get(TOWER + "，使用灯港的角色档案")
    assert [row["id"] for row in named["components"]] == ["hero-profile"]
    assert not get(TOWER + "，不使用组件")["components"]
    assert get(TOWER + "，不使用组件")["templates"][0]["id"] == TIDELINE
    kits = get(HARBOR)["components"]
    assert [row["id"] for row in kits] == ["hero-profile", "battle-hud", "relic-draft"]
    assert all(row["family"] == "灯港" and "files" not in row for row in kits)
    assert [row["id"] for row in get("做冒险游戏，装入hero-profile，不要技能栏")["components"]] == ["hero-profile"]
    only = get("做塔防游戏，不用模板，只用组件，加入角色档案，不要技能栏组件")
    assert not only["templates"] and [row["id"] for row in only["components"]] == ["hero-profile"]
    crew = get("做一款探索游戏，只用《潮痕防线》的队员档案组件")
    assert not crew["templates"] and [row["id"] for row in crew["components"]] == ["tideline-crew"]
    assert get(HARBOR + "，不要技能栏组件")["components"] == [kits[0], kits[2]]
    assert not get(HARBOR + "，不要使用任何内置游戏组件")["components"]
    for prompt in ("从零" + HARBOR, HARBOR + "。不使用内置组件。", "做游戏，只参考灯港的角色档案配色",
                   "做一款冒险游戏，有角色、有战斗、有海港", "只修改技能栏", "做塔防游戏，不使用组件"):
        assert not get(prompt)["components"], prompt
    assert component_matches(HARBOR, "3d") == []


def start(services, prompt):
    svc = services(lambda *_: reply("仅检查已安装的组件"))
    if prompt == HARBOR:
        svc.settings.update({"agent": {"web_free_creation": False}})
    project = svc.storage.create_project("组合", "web", "2d")
    pid = project["id"]
    svc.ensure_scaffold(pid)

    async def go():
        team = Team(svc)
        run = team.start(pid, prompt, mode="agent", creation_stage="deliver",
                         game_wiki_enabled=False, knowledge_enabled=False, quality="high")
        await team.active[run["id"]]
        return run
    run = asyncio.run(go())
    assert "component_plan" in run["game_production"], (run.get("error"), run.get("remix_route"))
    plan = run["game_production"]["component_plan"]
    assert plan["status"] == "installed", (plan, run.get("error"))
    assert plan["revision"] == svc.storage.game_revision(pid)
    assert "art_direction" not in run["game_production"]
    assert svc.model.requests[0]["tools"] and "src/ruojing-ui.js" in str(svc.model.requests[0]["messages"])
    assert "data:image/webp;base64" not in str(svc.model.requests[0]["messages"])
    return svc, pid, plan


def test_changed_project_cannot_receive_automatic_components(services):
    svc = services(lambda *_: reply(""))
    store = svc.storage
    pid = store.create_project("手改", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    project = store.get_project(pid)
    plan = dict(status="planned", items=component_matches(HARBOR, "2d"), template=None)
    run = dict(game_production=dict(component_plan=plan), remix_route=dict(kind="original"))
    store.write_game_file(pid, "src/main.js", "const edited=true")
    revision = store.game_revision(pid)
    install_components(store, project, run)
    assert plan["status"] == "skipped" and store.game_revision(pid) == revision
    assert not store.get_project(pid).get("game_components")


def test_batch_registry_failure_restores_entry_and_all_files(services, monkeypatch):
    svc = services(lambda *_: reply(""))
    store = svc.storage
    pid = store.create_project("回滚", "web", "2d")["id"]
    svc.ensure_scaffold(pid)
    version = store.game_revision(pid)
    entry = store.read_game_bytes_snapshot(pid, "index.html")
    def fail(*args, **kwargs):
        raise OSError("registry unavailable")
    monkeypatch.setattr(store, "update_project", fail)
    with pytest.raises(OSError):
        store.install_starter_components(pid, version, [x for x in CATALOG if x["id"] in {"battle-hud", "hero-profile"}],
                                         [("index.html", b"edited", entry[1])])
    assert store.game_revision(pid) == version
    assert not store.get_project(pid).get("game_components")


@pytest.mark.parametrize("prompt", [TOWER, HARBOR], ids=["tideline", "harbor"])
def test_play_bundled_components_in_the_actual_project(services, tmp_path, prompt):
    svc, pid, plan = start(services, prompt)
    store, project = svc.storage, svc.storage.get_project(pid)
    game = store.game_dir(pid)
    assert plan["items"] == creation_plan(TemplateQuery(prompt=prompt, dimension="2d"))["components"]
    assert [row["id"] for row in project["game_components"]] == [row["id"] for row in plan["items"]]
    browser = svc.engine_for(project).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    if prompt == TOWER:
        assert plan["connected"] == ["tideline-crew"]
        assert project["template_source"]["id"] == TIDELINE and len(store.baselines.list(pid)) == 6
        selectors = ["#pause", "#crew-profile", "[data-key=unit-2]", "[data-key=rotate]", "[data-key=choose]"]
        field, value = "selected", 2
    else:
        assert plan["journey"] == "src/harbor-journey.js" and not project.get("template_source")
        assert "mountHarborJourney" in str(svc.model.requests[0]["messages"])
        # The maker supplies only a game rule and state. The kit handles all three panels.
        store.write_game_file(pid, "src/main.js", """
import {mountHarborJourney} from './harbor-journey.js'
const root = document.createElement('div')
document.body.replaceChildren(root)
root.style.cssText='width:100vw;height:100dvh'
document.body.style.margin='0'
let skill='',energy=0
const journey=mountHarborJourney(root,{battleOptions(hero,relic){
  energy=relic==='moon' && hero.id==='fox'?100:0
  return {energy,onCast(id,cost){skill=id;energy-=cost;journey.update({energy})}}
}})
window.__ruojingInspect=()=>({...journey.state(),skill,energy,
  avatar:document.querySelector('.rjh-vitals .rjh-face')?.style.backgroundPositionX})
window.__ruojingReady=true
""")
        selectors = ["[data-key=hero-fox]", "[data-key=depart]", "[data-key=item-moon]",
                     "[data-key=confirm]", "[data-key=cast-tide]"]
        field, value = "skill", "tide"
    for device in ("desktop", "mobile"):
        action = "touch" if device == "mobile" else "click"
        steps = [dict(action="wait", duration_ms=550, label="ready", capture=True)]
        steps.extend(dict(action=action, label=f"press-{i}", selector=selector, duration_ms=300, capture=True)
                     for i, selector in enumerate(selectors))
        steps[-1].update(purpose="core", expect=dict(area="controls", path=field, operator="equals", value=value))
        if prompt == TOWER:
            steps.append(dict(action=action, label="选择地面", selector="#cell-6-4",
                              expect=dict(area="controls", path="aim", value=True)))
            deploy = dict(action="key", key="Enter") if device == "desktop" else dict(action="touch", selector="#dir-3")
            steps.append(dict(**deploy, label="部署砾岸", purpose="core", capture=True,
                              expect=dict(area="controls", path="count", value=3)))
        route = PlayScenario(name="组件操作", device=device, steps=steps)
        result = asyncio.run(run_scenario(browser, game, tmp_path / device, route, production=True))
        assert result["ok"], (device, result["errors"], result["checks"])
        seen = {key for shot in result["screenshots"] for key in shot.get("runtime", {}).get("visible_components", [])}
        assert seen == {row["id"] for row in plan["items"]}
        state = result["steps"][-1]["observation"]["state"]
        if prompt == HARBOR:
            # The pre-laid-out blessing cards must stay hidden until departure.
            screens = {shot["label"]: shot["runtime"]["visible_components"] for shot in result["screenshots"]}
            assert screens["ready"] == ["hero-profile"]
            assert screens["press-1"] == ["relic-draft"]
            assert screens["press-3"] == ["battle-hud"]
            assert state["heroId"] == "fox" and state["relicId"] == "moon" and 0 < state["energy"] < 100
            assert state["avatar"] == "50%"
        else:
            deployed = next(unit for unit in state["crew"] if unit["id"] == 2)
            assert (deployed["x"], deployed["y"], deployed["dir"]) == (6, 4, 3)
            assert state["dp"] == result["initial"]["state"]["dp"] - 15


def test_saved_blessing_resumes_the_battle_without_repeating_the_reward(services, tmp_path):
    svc, pid, _ = start(services, HARBOR)
    browser = svc.engine_for(svc.storage.get_project(pid)).browser()
    if not browser:
        pytest.skip("Chromium unavailable")
    svc.storage.write_game_file(pid, "src/main.js", """
import {mountHarborJourney} from './harbor-journey.js'
const root = document.createElement('div')
document.body.replaceChildren(root)
root.style.cssText='width:100vw;height:100dvh'
document.body.style.margin='0'
let rewards=0
const journey=mountHarborJourney(root,{
  draft:{chosenId:'moon',onChoose(){rewards++}},
  battleOptions(){return {energy:100}}
})
window.__ruojingInspect=()=>({...journey.state(),rewards})
window.__ruojingReady=true
""")
    route = PlayScenario(name="继续战斗", device="desktop", steps=[
        dict(action="click", selector="[data-key=depart]", label="继续", purpose="core", capture=True,
             expect=dict(area="controls", path="phase", value="battle")),
    ])
    result = asyncio.run(run_scenario(browser, svc.storage.game_dir(pid), tmp_path / "resume", route, production=True))
    assert result["ok"], (result["errors"], result["checks"])
    state = result["steps"][-1]["observation"]["state"]
    assert state["relicId"] == "moon" and state["rewards"] == 0
