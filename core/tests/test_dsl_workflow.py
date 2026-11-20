import asyncio
import json
from pathlib import Path

import pytest

from conftest import FakeModel, call, reply
from ruojing.dsl_benchmark import CASES, comparison, scenarios
from ruojing.runtime.team import Team
from ruojing.runtime.tools import ToolContext, ToolFailure
from ruojing.services import Services
from ruojing.library import SkillInput, KnowledgeInput
from ruojing.tools.builtin import NoArgs, ReadFileArgs, read_file, list_files
from ruojing.tools.dsl import DslCheckArgs, dsl_check, dsl_outline
from test_api import client


def test_dsl_creation_preferences_and_source_survive_the_http_workflow(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        saved = http.put("/api/settings", json={"creation": {"engine": "dsl", "quality": "medium"}})
        assert saved.status_code == 200, saved.text
        assert saved.json()["creation"]["engine"] == "dsl"
        created = http.post("/api/projects", json={"name": 'My "Coin" Game', "engine": "dsl", "dimension": "3d"})
        assert created.status_code == 200, created.text
        project = created.json()
        source = http.get(f"/api/projects/{project['id']}/file", params={"path": "main.rj"})
        assert source.status_code == 200
        assert source.json()["content"].splitlines()[0] == 'game ' + json.dumps('My "Coin" Game') + ' 3d'
        generated = http.app.state.services.storage.game_dir(project["id"]) / "export/web/index.html"
        generated.parent.mkdir(parents=True)
        generated.write_text("generated output", encoding="utf-8")
        output = http.get(f"/api/projects/{project['id']}/file", params={"path": "export/web/index.html"})
        assert output.status_code == 200
        assert http.put(f"/api/projects/{project['id']}/file", params={"path": "export/web/index.html"},
                        json={"content": "hand edit", "expected_revision": output.json()["revision"]}).status_code == 400
        assert generated.read_text(encoding="utf-8") == "generated output"


def test_dsl_skills_and_knowledge_accept_the_registered_engine():
    skill = SkillInput(name="DSL 规则", description="收集游戏", instructions="使用 .rj 源码",
                       roles=["dsl_engineer"], engines=["dsl"])
    knowledge = KnowledgeInput(title="DSL 参考", content="碰撞处理器计分", engines=["dsl"])
    assert skill.engines == knowledge.engines == ["dsl"]


@pytest.mark.parametrize("tool", [dsl_check, dsl_outline])
@pytest.mark.parametrize("failure", ["missing", "invalid_json", "compiler_error"])
def test_dsl_tools_report_compiler_failures_as_failed_checks(tmp_path, monkeypatch, tool, failure):
    async def run():
        svc = Services.create(tmp_path)
        try:
            project = svc.storage.create_project("pilot", "dsl", "2d")
            engine = svc.engine_for(project)
            monkeypatch.setattr(engine, "compiler_cmd", lambda: None if failure == "missing" else ["node", "rjc.mjs"])

            async def failed_process(*args, **kwargs):
                return 1, "invalid json" if failure == "invalid_json" else '{"ok": false, "error": "compiler unavailable"}'

            svc.ensure_scaffold(project["id"])
            module = "ruojing.engines.dsl" if tool is dsl_check else "ruojing.engines.base"
            monkeypatch.setattr(f"{module}.run_process", failed_process)
            ctx = ToolContext(services=svc, project_id=project["id"], role="dsl_engineer", state={})
            with pytest.raises(ToolFailure):
                await tool(ctx, DslCheckArgs())
        finally:
            await asyncio.to_thread(svc.preview.close)
    asyncio.run(run())


def test_dsl_expert_can_read_and_edit_its_source_and_receives_the_language_guide(tmp_path):
    async def run():
        requests = []

        def script(messages, tools):
            requests.append(messages)
            if len(requests) == 1:
                return reply("", call("read_file", path="main.rj"))
            if len(requests) == 2:
                assert any("game" in item.get("content", "") for item in messages if item["role"] == "tool")
                return reply("", call("write_file", path="main.rj", content="game Updated 2d\nstate score: int = 0"))
            return reply("源码已更新，未进行浏览器验收。")

        svc = Services.create(tmp_path, model=FakeModel(script))
        team = Team(svc)
        try:
            project = svc.storage.create_project("pilot", "dsl", "2d")
            svc.ensure_scaffold(project["id"])
            run = team.start(project["id"], "只把游戏改名为 Updated，保留得分状态", mode="expert", role="dsl_engineer",
                             quality="low", production_route="engine", generation_options={"image": False, "model3d": False})
            await team.active[run["id"]]
            assert requests and "若境 DSL" in requests[0][0]["content"]
            assert "input.axis2" in requests[0][0]["content"]
            assert "game Updated" in (svc.storage.game_dir(project["id"]) / "main.rj").read_text(encoding="utf-8")
        finally:
            await team.shutdown()
            await asyncio.to_thread(svc.preview.close)
    asyncio.run(run())


def test_generated_code_is_hidden_from_agent_reads_but_invalidates_play_evidence(tmp_path):
    async def run():
        svc = Services.create(tmp_path)
        project = svc.storage.create_project("pilot", "dsl", "2d")
        pid = project["id"]
        svc.storage.write_game_file(pid, "main.rj", "game Pilot 2d")
        ctx = ToolContext(services=svc, project_id=pid, role="dsl_engineer", state={})
        source = svc.storage.source_revision(pid)
        revision = svc.storage.game_revision(pid)
        output = svc.storage.game_dir(pid) / "export" / "web"
        output.mkdir(parents=True)
        (output / "main.js").write_text("generated", encoding="utf-8")
        assert svc.storage.source_revision(pid) == source
        assert svc.storage.game_revision(pid) != revision
        assert "export" not in await list_files(ctx, NoArgs())
        with pytest.raises(ToolFailure, match="编译产物"):
            await read_file(ctx, ReadFileArgs(path="export/web/main.js"))
        assert "game Pilot" in await read_file(ctx, ReadFileArgs(path="main.rj"))
        await asyncio.to_thread(svc.preview.close)
    asyncio.run(run())


def test_pilot_scenarios_fit_real_playtest_limits():
    for case in CASES:
        for device in ("desktop", "mobile"):
            assert scenarios(case, device)


def test_dsl_team_accepts_the_browser_playtester(tmp_path):
    async def run():
        svc = Services.create(tmp_path, model=FakeModel(lambda messages, tools: reply("未执行检查")))
        team = Team(svc)
        try:
            project = svc.storage.create_project("pilot", "dsl", "2d")
            run = team.start(project["id"], "检查游戏", mode="team", production_route="engine",
                             expert_roles=["dsl_engineer", "playtester", "qa"], quality="low")
            assert "dsl" in svc.roles["playtester"].engines
            await team.cancel(run["id"])
        finally:
            await team.shutdown()
            await asyncio.to_thread(svc.preview.close)
    asyncio.run(run())


def test_pilot_never_infers_cost_savings_from_missing_prices_or_incomplete_pairs():
    rows = [dict(case=str(i), arm=arm, success=True, run_status="completed", usage_complete=True,
                 usage=dict(prompt_tokens=100 if arm == "web" else 40, completion_tokens=10),
                 cached_prompt_tokens=0, estimated_cost=None)
            for i in range(5) for arm in ("web", "dsl")]
    value = comparison(rows, 5)
    assert value["token_saving"] > .3 and value["cost_saving"] is None and value["gate"] == "pending"
    for row in rows:
        row["estimated_cost"] = 10 if row["arm"] == "web" else 5
    assert comparison(rows, 5)["gate"] == "pass"
    rows[-1]["success"] = False
    assert comparison(rows, 5)["gate"] == "fail"
    rows[-1]["run_status"] = "paused"
    assert comparison(rows, 5)["gate"] == "pending"
    rows[-1]["run_status"] = "incomplete"
    assert comparison(rows, 5)["gate"] == "fail"
    rows[-1]["case"] = "0"
    assert comparison(rows, 5)["gate"] == "pending"
