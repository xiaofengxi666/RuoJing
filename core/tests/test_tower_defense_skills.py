import asyncio

import pytest

from conftest import call, reply, tool_results
from test_api import client
from ruojing.game_templates import TemplateRemix
from ruojing.library import Library, catalog_for, planning_skill_prompt
from ruojing.playtesting import PlayScenario, run_scenario
from ruojing.runtime.creation_policy import assignable_experts
from ruojing.runtime.roles import load_roles
from ruojing.runtime.team import Team
from ruojing.skillpacks import pack_skills, read_reference
from ruojing.workspaces import WorkspaceUpdate


TOWER = "gamedev-tower-defense"
ECONOMY = "craft-economy-pacing"
WAVES = "craft-tower-defense-waves"
METHODS = {TOWER, ECONOMY, WAVES, "craft-first-room"}


def test_tower_planning_from_player_requests(tmp_path):
    library = Library(tmp_path)
    library.toggle_pack_skills([item["id"] for item in pack_skills()], True)
    makers = [expert.id for expert in assignable_experts(load_roles(), "web")]
    project = dict(id="bridge", engine="web")

    def shortlist(query):
        snapshot = library.snapshot(project, query, {}, team_roles=["producer", *makers])
        lines = planning_skill_prompt(snapshot, makers, query).splitlines()
        return [line[2:].split("（", 1)[0] for line in lines if line.startswith("- ")]

    for query in ("做个塔防", "做个塔防，玩家要在造塔和升级之间做选择", "第二波老是漏怪，应该先补塔还是攒钱升老塔？",
                  "炮台太贵，第二波就守不住"):
        assert {TOWER, ECONOMY, WAVES} <= set(shortlist(query)), query
    assert shortlist("修复手机暂停菜单的焦点和误触")[0] == "craft-hud-input-flow"
    assert WAVES not in shortlist("请给平台跳跃调一下起跳高度")


def test_project_preset_is_scoped_and_frozen(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        svc = http.app.state.services
        project, other = [svc.storage.create_project(name, "web", "2d") for name in ("塔防", "解谜")]
        pid = project["id"]
        url = f"/api/projects/{pid}/workspace"

        def enabled_methods(project_id=None):
            params = {"project_id": project_id} if project_id else {}
            items = http.get("/api/skills", params=params).json()
            return {item["id"] for item in items if item["enabled"]} & METHODS

        def update(**changes):
            ws = http.get(url).json()
            return http.put(url, json={**ws["policy"], "expected_version": ws["version"], **changes})

        assert not enabled_methods(pid)
        assert update(skill_presets=["unknown"]).status_code == 422
        assert update(skill_presets=["tower-defense", "tower-defense"]).json()["skill_presets"] == ["tower-defense"]
        assert update(auto_dream=False).json()["skill_presets"] == ["tower-defense"]
        assert enabled_methods(pid) == METHODS
        assert not enabled_methods(other["id"]) and not enabled_methods()
        snapshot = svc.context_snapshot(project, "炮台太贵")
        for owner in ("systems_designer", "level_designer"):
            assert {TOWER, WAVES} <= {item["id"] for item in catalog_for(snapshot, owner)}
        assert TOWER not in {item["id"] for item in catalog_for(snapshot, "artist")}
        assert [s["id"] for s in svc.context_snapshot(project, "塔防", [ECONOMY])["skills"]] == [ECONOMY]
        assert not svc.context_snapshot(project, "塔防", [])["skills"]
        svc.library.toggle_skill("craft-first-room", True)
        update(skill_presets=[]).raise_for_status()
        assert enabled_methods(pid) == {"craft-first-room"}
        assert not (METHODS - {"craft-first-room"}) & {s["id"] for s in svc.context_snapshot(project, "塔防")["skill_catalog"]}
        assert METHODS <= {s["id"] for s in snapshot["skill_catalog"]}


def test_level_designer_receives_project_method_and_reference(services):
    def script(messages, tools):
        reads = tool_results(messages)
        if not reads:
            return reply("", call("use_skill", skill_id=WAVES))
        if len(reads) == 1:
            return reply("", call("use_skill", skill_id=WAVES, reference="references/wave-two.md"))
        return reply("已取得两条部署路线。")

    svc = services(script)
    project = svc.storage.create_project("前两波", "web", "2d")
    pid = project["id"]
    svc.workspaces.update(pid, WorkspaceUpdate(expected_version=1, skill_presets=["tower-defense"]))

    async def run_expert():
        team = Team(svc)
        run = team.start(pid, "找出第二波漏怪的路口", "expert", "level_designer")
        await team.active[run["id"]]
        return run

    run = asyncio.run(run_expert())
    assert run["status"] == "completed"
    assert run["skill_reference_reads"][0]["path"] == "references/wave-two.md"
    calls = run["session_model_calls"]["task:task"]
    assert not any(i["skill_id"] == WAVES for i in calls[0]["skill_inputs"])
    assert any(i["skill_id"] == WAVES and i["via"] == "tool" for i in calls[1]["skill_inputs"])


@pytest.mark.parametrize("device", ["desktop", "mobile"])
def test_two_wave_scenarios_on_shipped_game(services, tmp_path, device):
    svc = services(lambda *_: reply("unused"))
    browser = svc.engines["web"].browser()
    if not browser:
        pytest.skip("需要本机 Chromium、Edge 或 Chrome")
    project = svc.templates.remix("tpl_00000000100d", TemplateRemix(name="塔防复验"))["project"]
    game = svc.storage.game_dir(project["id"])
    skill = next(item for item in pack_skills() if item["id"] == WAVES)
    for route, diverted, shield in (("hold-west", 9, 2), ("switch-east", 10, 3)):
        scenario = PlayScenario.model_validate_json(read_reference(skill, f"assets/{route}.json"))
        if device == "mobile":
            scenario.device = device
            for step in scenario.steps:
                if step.action == "click":
                    step.action = "touch"
        result = asyncio.run(run_scenario(browser, game, tmp_path / route, scenario))
        assert result["ok"], result["errors"]
        assert [check["actual"] for check in result["checks"][-2:]] == [diverted, shield]
