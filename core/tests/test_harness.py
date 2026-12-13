"""Configuration, isolation and checkpoint compatibility; no model/provider calls."""
import asyncio
import hashlib
import json
from dataclasses import replace

import pytest

from conftest import call, reply, tool_results
from ruojing.capabilities import SPECIALIST_SPECS, TeamInput
from ruojing.harness_check import main, validate
from ruojing.llm import SYSTEM_CACHE_SPLIT
from ruojing.runtime.harness import HarnessSnapshot, canonical, export_default, load_harness
from ruojing.runtime.jobs import BACKGROUND_GUIDANCE
from ruojing.runtime.subagents import DELEGATION_GUIDANCE
from ruojing.runtime.team import Team
from ruojing.submissions import RunInput


def bundle(root, name, marker):
    directory = root / "harnesses" / name
    export_default(directory, name)
    path = directory / "roles" / "_shared.md"
    path.write_text(path.read_text("utf-8") + "\n" + marker, encoding="utf-8")
    return directory


def without_runtime_guidance(system: str) -> str:
    """Agent.run appends role-independent delegation/background guidance after Team._system."""
    for guidance in (BACKGROUND_GUIDANCE, DELEGATION_GUIDANCE):
        system = system.removesuffix("\n" + guidance)
    return system


def test_bundle_roundtrip_content_identity_and_detached_views(tmp_path):
    base = load_harness()
    directory = tmp_path / "candidate"
    export_default(directory, "candidate")
    candidate = load_harness("candidate", directory=directory)
    assert candidate.sha256 == base.sha256  # Labels and locations do not alter content identity.
    detached = candidate.to_dict()
    detached["content"]["roles"]["designer"]["prompt"] = "changed"
    candidate.roles["designer"].tools.clear()
    assert candidate.to_dict() == load_harness("candidate", directory=directory).to_dict()
    assert HarnessSnapshot.restore(json.loads(json.dumps(candidate.to_dict()))).sha256 == base.sha256
    guide = directory / "guides" / "web-2d.md"
    guide.write_text(guide.read_text("utf-8") + "\n检查画布尺寸。", encoding="utf-8")
    assert load_harness("candidate", directory=directory).sha256 != base.sha256


def test_default_system_prompts_unchanged_for_every_applicable_role(services):
    svc = services(lambda messages, tools: reply("unused"))
    team = Team(svc)
    frozen = {"harness": svc.load_harness().to_dict()}
    for engine_id, engine in svc.engines.items():
        for dimension in engine.dimensions:
            project = dict(name="默认兼容", engine=engine_id, dimension=dimension, description="")
            for role in svc.roles.values():
                if not role.engines or engine_id in role.engines:
                    assert team._system(role, project, frozen) == team._system(role, project, {})


def test_web_playtester_budget_matches_frozen_role_without_rendering_recipes(services):
    svc = services(lambda *_: reply("unused"))
    team = Team(svc)
    snapshot = svc.load_harness()
    report = validate(snapshot)
    assert report["ok"], report["issues"]
    for dimension in ("2d", "3d"):
        project = dict(name="试玩预算", engine="web", dimension=dimension)
        frozen = dict(harness=snapshot.to_dict())
        prompt = team._system(svc.roles["playtester"], project, frozen)
        engineer = team._system(svc.roles["web_engineer"], project, frozen)
        assert "## 实际试玩与只读观测" in prompt and "## 通用要求" in prompt
        for target, section in (("2d", "## 2D（Canvas 2D）"), ("3d", "## 3D（three.js）")):
            assert section not in prompt and (section in engineer) == (target == dimension)
        assert "## 实际试玩与只读观测" in engineer and "## 通用要求" in engineer
        budget = next(row for row in report["budgets"] if row["engine"] == "web"
                      and row["dimension"] == dimension and row["role"] == "playtester")
        assert len(prompt.partition(SYSTEM_CACHE_SPLIT)[0]) == budget["static_chars"]


def test_engine_guide_is_frozen_with_the_role(services, monkeypatch):
    svc = services(lambda messages, tools: reply("unused"))
    team = Team(svc)
    project = dict(name="引擎指南", engine="web", dimension="2d")
    run = {"harness": svc.load_harness().to_dict()}
    before = team._system(svc.roles["web_engineer"], project, run)
    monkeypatch.setattr(svc.engines["web"], "guide", lambda dimension: "NEW_GUIDE")
    assert team._system(svc.roles["web_engineer"], project, run) == before
    assert "NEW_GUIDE" in team._system(svc.roles["web_engineer"], project, {})


def test_concurrent_variants_keep_prompts_roles_and_guides_isolated(services, tmp_path):
    svc = services(lambda messages, tools: reply("任务说明已完成"))
    a = bundle(tmp_path, "a", "VARIANT_A")
    bundle(tmp_path, "b", "VARIANT_B")
    team = Team(svc)
    projects = [svc.storage.create_project(name, "web", "2d") for name in ("A", "B")]

    async def scenario():
        runs = [team.start(project["id"], "说明制作步骤", "expert", "designer", harness_id=variant)
                for project, variant in zip(projects, ("a", "b"))]
        expected = [team._system(svc.roles["designer"], project, run) for project, run in zip(projects, runs)]
        # Changes after submission must not affect queued work or another run.
        (a / "roles" / "_shared.md").write_text("CHANGED_AFTER_START", encoding="utf-8")
        svc.roles["designer"] = replace(svc.roles["designer"], prompt="LIVE_ROLE_CHANGED", name="新名字", tools=[])
        await asyncio.gather(*(team.active[run["id"]] for run in runs))
        assert all(run["status"] == "completed" for run in runs)
        assert runs[0]["harness_sha"] != runs[1]["harness_sha"]
        assert runs[0]["runtime_sha"] == runs[1]["runtime_sha"]
        assert runs[0]["tool_schema_sha"] == runs[1]["tool_schema_sha"]
        systems = [without_runtime_guidance(request["messages"][0]["content"]) for request in svc.model.requests]
        assert sorted(systems) == sorted(expected)
        assert all("CHANGED_AFTER_START" not in text and "LIVE_ROLE_CHANGED" not in text for text in systems)
        for run in runs:
            assert team._ctx(run, None, "producer").roles["designer"].name != "新名字"
            assert "新名字" not in team._roster(projects[0], run)
            budget = run["tasks"][0]["diagnostics"]["prompt_budget"]
            assert budget["estimated"] and budget["system_and_tools_tokens"] > budget["system_tokens"] > 0
            assert svc.storage.find_run(run["id"])["harness"] == run["harness"]
    asyncio.run(scenario())


def test_resume_uses_saved_bundle_even_when_current_bundle_and_roles_change(services, tmp_path):
    def script(messages, tools):
        count = len(tool_results(messages))
        if count < 2:
            return reply("", call("write_file", path=f"part{count}.txt", content=f"part {count}"))
        return reply("两部分均已完成")

    svc = services(script)
    directory = bundle(tmp_path, "saved", "SAVED_VARIANT")
    lifecycle = directory / "lifecycle.json"
    # This scripted engineer never validates; the default validation hook is out of scope here.
    lifecycle.write_text(json.dumps({**json.loads(lifecycle.read_text("utf-8")), "hooks": []}), encoding="utf-8")
    pid = svc.storage.create_project("快照恢复", "web", "2d")["id"]

    async def scenario():
        ready = asyncio.Event()
        original = svc.model.chat

        async def pause(messages, *args, **kwargs):
            if tool_results(messages):
                ready.set()
                await asyncio.Event().wait()
            return await original(messages, *args, **kwargs)

        svc.model.chat = pause
        team = Team(svc)
        run = team.start(pid, "写入两部分内容", "expert", "web_engineer", harness_id="saved")
        await asyncio.wait_for(ready.wait(), 10)
        stamp = (svc.storage.game_dir(pid) / "part0.txt").stat().st_mtime_ns
        await team.shutdown()
        assert run["status"] == "interrupted"
        (directory / "harness.json").write_text("bundle is no longer available", encoding="utf-8")
        new_svc = services(script)
        new_svc.roles["web_engineer"] = replace(new_svc.roles["web_engineer"], prompt="NEW_DEFAULT", tools=["read_project"])
        restarted = Team(new_svc)
        resumed = restarted.resume(run["id"])
        await restarted.active[run["id"]]
        assert resumed["status"] == "completed", resumed["error"]
        assert resumed["harness_sha"] == run["harness_sha"]
        assert (svc.storage.game_dir(pid) / "part0.txt").stat().st_mtime_ns == stamp
        assert (svc.storage.game_dir(pid) / "part1.txt").read_text("utf-8") == "part 1"
        assert all("SAVED_VARIANT" in r["messages"][0]["content"] for r in new_svc.model.requests)
    asyncio.run(scenario())


def test_snapshot_integrity_and_legacy_loading(services):
    svc = services(lambda messages, tools: reply("unused"))
    team = Team(svc)
    assert team._harness({"runtime_version": 1}) is None
    assert team._roles({}) is svc.roles
    snapshot = svc.load_harness().to_dict()
    snapshot["content"]["shared_md"] += "changed"
    with pytest.raises(ValueError, match="校验和"):
        team._harness({"harness": snapshot})


@pytest.mark.parametrize('version', [1, 2])
def test_pre_specialist_roster_restores_without_expanding_the_checksum(services, version):
    svc = services(lambda *_: reply('unused'))
    content = svc.load_harness().content
    content['version'] = version
    if version == 1:
        for key in ('hooks', 'peer_review', 'tool_guides'):
            del content[key]
    for identity in SPECIALIST_SPECS:
        del content['roles'][identity]
    data = dict(id='old-roster', content=content, sha256=hashlib.sha256(canonical(content).encode()).hexdigest())
    frozen = HarnessSnapshot.restore(data)
    assert frozen.to_dict() == data
    project = svc.storage.create_project('旧配置', 'web', '2d')
    current = svc.library.save('teams', TeamInput(name='关卡组', description='白盒',
        members=[{'role': role} for role in ('producer', 'level_designer', 'web_engineer', 'qa')]))
    with pytest.raises(ValueError, match='未包含专家团成员：level_designer'):
        Team(svc).start(project['id'], '摆放首关', 'team', team_id=current['id'], harness_id=frozen.id, harness_snapshot=frozen)
    assert not svc.model.requests
    del content['roles']['designer']
    with pytest.raises(ValueError, match='内置角色'):
        HarnessSnapshot.create('incomplete', content)


def test_resume_reports_runtime_version_change_before_any_model_call(services, monkeypatch):
    svc = services(lambda messages, tools: reply("unused"))
    pid = svc.storage.create_project("版本变化", "web", "2d")["id"]

    async def scenario():
        ready = asyncio.Event()

        async def pause(*args, **kwargs):
            ready.set()
            await asyncio.Event().wait()

        svc.model.chat = pause
        team = Team(svc)
        run = team.start(pid, "编写说明", "expert", "designer")
        await asyncio.wait_for(ready.wait(), 10)
        await team.shutdown()
        monkeypatch.setattr("ruojing.runtime.team.runtime_fingerprint", lambda: "changed-runtime")
        restarted = Team(svc)
        result = restarted.resume(run["id"])
        assert result["status"] == "interrupted"
        assert "运行时代码或工具定义已变化" in result["recovery_error"]
        assert not restarted.active and not svc.model.requests
    asyncio.run(scenario())


def test_cli_submission_selects_the_requested_harness():
    from ruojing.cli import execute, parser

    class Client:
        def submit(self, pid, payload, **kwargs):
            return payload

    args = parser().parse_args(["submit", "prj_test", "编写说明", "--mode", "expert", "--role", "designer", "--harness-id", "candidate"])
    assert execute(args, Client())["harness_id"] == "candidate"


def test_validator_distinguishes_errors_from_conditional_tool_mentions(tmp_path):
    directory = bundle(tmp_path, "lint", "use_skill read_notes search_knowledge")
    role = directory / "roles" / "designer.md"
    role.write_text(role.read_text("utf-8") + "\nuse_skill search_knowledge read_notes\npython scripts/helper.py", encoding="utf-8")
    snapshot = load_harness("lint", directory=directory)
    report = validate(snapshot, directory=directory)
    assert {i["code"] for i in report["issues"] if i["level"] == "error"} == {"missing_script"}
    assert not any(i["source"] == "roles/designer.md" and i["code"] == "tool_reference" for i in report["issues"])
    (directory / "scripts").mkdir()
    helper = directory / "scripts" / "helper.py"
    helper.write_text("def incomplete(\n", encoding="utf-8")
    assert "script_syntax" in {i["code"] for i in validate(snapshot, directory=directory)["issues"]}
    # Compiling a valid helper must never execute it.
    helper.write_text("raise RuntimeError('must not execute')\n", encoding="utf-8")
    assert validate(snapshot, directory=directory)["ok"]
    content = snapshot.content
    content["roles"]["designer"]["tools"].append("nonexistent_tool")
    content["caps"]["static_chars"] = 1
    content["caps"]["static_tokens"] = 1
    report = validate(HarnessSnapshot.create("lint", content), directory=directory)
    assert {"unknown_tool", "static_char_cap", "static_token_cap"} <= {i["code"] for i in report["issues"]}


def test_cli_offline_json_and_export(tmp_path, capsys):
    assert main(["validate", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["budgets"] and len(report["harness_sha"]) == 64
    directory = tmp_path / "cli"
    assert main(["init", str(directory), "--id", "cli"]) == 0
    capsys.readouterr()
    assert main(["validate", "--directory", str(directory), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["harness_id"] == "cli"
    (directory / "roles" / "designer.md").unlink()
    assert main(["validate", "--directory", str(directory), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)["issues"][0]["code"] == "load_error"


def test_default_gateway_request_identity_remains_compatible(services):
    svc = services(lambda messages, tools: reply("unused"))
    pid = svc.storage.create_project("幂等请求", "web", "2d")["id"]
    team = Team(svc)
    body = RunInput(prompt="编写说明", mode="expert", role="designer")
    # Fixed pre-Harness contract: deriving it from today's model adds later optional fields.
    legacy_payload = {
        "prompt": "编写说明", "mode": "expert", "role": "designer", "team_id": None,
        "skill_ids": None, "quality": None, "review_plan": False, "goal_mode": False,
        "knowledge_enabled": True, "attachments": [], "workflow": "auto",
        "workflow_steps": [], "production_route": None,
    }
    old_hash = hashlib.sha256(json.dumps(legacy_payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()

    async def scenario():
        run = team.gateway.submit(pid, body, channel="cli", request_id="stable")
        assert run["submission"]["fingerprint"] == old_hash
        assert team.gateway.submit(pid, body, channel="cli", request_id="stable") is run
        await team.active[run["id"]]
    asyncio.run(scenario())
