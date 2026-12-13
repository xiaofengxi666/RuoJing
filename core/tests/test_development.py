"""Offline authoring and real run admission using explicitly synthetic model replies."""
import asyncio
import json

import pytest

from conftest import FakeModel, reply
from test_api import client
from ruojing.development import Development, DraftCreate, DraftGenerate, DraftRestore, DraftSave, DraftTrial, DraftVersion
from ruojing.library import LibraryConflict, SkillInput
from ruojing.runtime.team import Team


def test_drafts_save_restore_conflicts_and_restart(services):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="skill"))
    original = doc["artifact"]
    changed = dev.save(doc["id"], DraftSave(expected_version=doc["version"],
                                           artifact={**original, "instructions": "先核对重开后的分数与状态。"}))
    assert changed["revision"] == 2 and changed["history"][0]["revision"] == 1
    assert "artifact" not in changed["history"][0]
    with pytest.raises(LibraryConflict):
        dev.save(doc["id"], DraftSave(expected_version=1, artifact=original))
    restored = dev.restore(doc["id"], DraftRestore(expected_version=changed["version"], revision=1))
    assert restored["revision"] == 3 and restored["artifact"] == original
    restarted = Development(svc)
    assert restarted.get(doc["id"])["revision"] == 3
    assert restarted.list()[0]["name"] == original["name"]
    restarted.delete(doc["id"], restored["version"])
    with pytest.raises(KeyError):
        restarted.get(doc["id"])


@pytest.mark.parametrize("kind,library", [("skill", "skills"), ("expert", "teams"), ("plugin", "plugins")])
def test_install_copies_are_idempotent_and_new_drafts_keep_old_copies(services, kind, library):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind=kind))
    installed = dev.install(doc["id"], DraftVersion(expected_version=doc["version"]))
    again = dev.install(doc["id"], DraftVersion(expected_version=installed["version"]))
    assert len(svc.library.entries(library)) == 1
    assert installed["installations"] == again["installations"]
    assert installed["installations"][0]["available"]
    revised = dev.save(doc["id"], DraftSave(expected_version=again["version"],
                                          artifact={**doc["artifact"], "name": "合成夹具的新资源版本"}))
    new_copy = dev.install(doc["id"], DraftVersion(expected_version=revised["version"]))
    assert len(svc.library.entries(library)) == 2
    assert new_copy["installations"][0]["id"] != new_copy["installations"][1]["id"]
    if kind == "plugin":
        plugin = svc.library.entries("plugins")[0]
        assert plugin["canvas"][0]["skill_ids"] == [plugin["id"] + "-0"]
        assert plugin["skills"][0]["activation"] == "on_demand"


def test_install_retry_recovers_receipt_without_duplicate_library_copy(services, monkeypatch):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="skill"))
    commit = dev._commit
    monkeypatch.setattr(dev, "_commit", lambda _: (_ for _ in ()).throw(OSError("synthetic receipt write failure")))
    with pytest.raises(OSError):
        dev.install(doc["id"], DraftVersion(expected_version=doc["version"]))
    assert len(svc.library.entries("skills")) == 1
    monkeypatch.setattr(dev, "_commit", commit)
    recovered = dev.install(doc["id"], DraftVersion(expected_version=doc["version"]))
    assert len(svc.library.entries("skills")) == 1
    assert recovered["installations"][0]["available"]


def test_plugin_references_and_expert_engine_are_validated_before_save(services):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="plugin"))
    artifact = json.loads(json.dumps(doc["artifact"]))
    artifact["canvas"][0]["skill_names"] = ["合成夹具中不存在的技能"]
    with pytest.raises(ValueError, match="不存在"):
        dev.save(doc["id"], DraftSave(expected_version=doc["version"], artifact=artifact))
    assert dev.get(doc["id"])["digest"] == doc["digest"]
    expert = dev.create(DraftCreate(kind="expert"))
    with pytest.raises(ValueError, match="专家"):
        dev.save(expert["id"], DraftSave(expected_version=expert["version"],
                                        artifact={**expert["artifact"], "engine": "godot"}))


@pytest.mark.parametrize("kind", ["skill", "expert", "plugin"])
def test_model_generation_uses_runtime_catalog_and_records_actual_usage(services, kind):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind=kind))
    generated = {**doc["artifact"], "name": "合成测试 · 手机检查"}
    model = FakeModel(lambda *_: reply(json.dumps(dict(artifact=generated, summary="已缩小检查范围。",
                                                       trial_prompt="制作一个按钮小游戏，检查触控与重开。"), ensure_ascii=False)))
    svc.model = model

    async def scenario():
        request = DraftGenerate(expected_version=doc["version"], prompt="补充手机触控检查", request_id="synthetic-call-1")
        started = dev.generate(doc["id"], request)
        assert started["calls"][-1]["status"] == "running"
        with pytest.raises(LibraryConflict):
            dev.save(doc["id"], DraftSave(expected_version=started["version"], artifact=doc["artifact"]))
        await dev._jobs[doc["id"]]
        finished = dev.get(doc["id"])
        assert finished["revision"] == 2 and finished["artifact"] == generated
        assert finished["calls"][-1]["prompt_tokens"] == 10
        assert finished["calls"][-1]["completion_tokens"] == 5
        assert finished["calls"][-1]["status"] == "completed"
        assert finished["trial_prompt"].startswith("制作一个按钮")
        dev.generate(doc["id"], request)
        assert len(model.requests) == 1
        assert model.requests[0]["tools"] == []
        assert '"id": "web_engineer"' in model.requests[0]["messages"][0]["content"]
        assert svc.library.entries("skills") == []
        assert svc.storage.list_projects() == []
        await dev.shutdown()

    asyncio.run(scenario())


def test_plugin_install_and_development_share_validation(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        library = http.app.state.services.library
        dev = http.app.state.services.development
        doc = dev.create(DraftCreate(kind="plugin"))
        artifact = doc["artifact"]
        preset = artifact["canvas"][0]
        for change, expected in [({"skill_names": ["没有这个技能"]}, "没有这个技能"),
                                 ({"data": {"enabled": {"bad": True}}}, "默认数据")]:
            bad = {**artifact, "canvas": [{**preset, **change}]}
            with pytest.raises(ValueError, match=expected) as problem:
                dev.normalize("plugin", bad)
            response = http.post("/api/extensions/plugins", json=bad)
            assert response.status_code == 422
            assert preset["name"] in response.text and str(problem.value) in response.json()["detail"]
            assert library.entries("plugins") == []
        local = http.post("/api/skills", json=artifact["skills"][0]).json()["id"]
        legacy = {**artifact, "canvas": [{**preset, "skill_ids": [local]}]}
        assert http.patch(f"/api/skills/{local}", json={"enabled": False}).is_success
        disabled = http.post("/api/extensions/plugins", json=legacy)
        assert disabled.status_code == 422 and "已停用" in disabled.json()["detail"]
        assert library.entries("plugins") == []
        assert http.patch(f"/api/skills/{local}", json={"enabled": True}).is_success
        installed = http.post("/api/extensions/plugins", json=legacy)
        assert installed.is_success, installed.text
        package = installed.json()
        assert package["canvas"][0]["skill_ids"] == [local, package["id"] + "-0"]


def test_plugin_template_data_uses_real_canvas_schema(services):
    from ruojing.canvas_api import CanvasDoc
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="plugin"))
    preset = doc["artifact"]["canvas"][0]
    canvas = CanvasDoc.model_validate(dict(version=1, nodes=[dict(id="synthetic_rule", type=preset["kind"],
        name=preset["name"], x=0, y=0, data=preset["data"])], edges=[], removed=[]))
    assert canvas.nodes[0].data["when"] and canvas.nodes[0].data["then"]
    bad = {**doc["artifact"], "canvas": [{**preset, "data": {"text": "旧的错误字段"}}]}
    with pytest.raises(ValueError, match="默认数据无效"):
        dev.save(doc["id"], DraftSave(expected_version=doc["version"], artifact=bad))


@pytest.mark.parametrize("response", ["合成的无效 JSON 回复", '{"artifact":{"name":"缺少必要字段"}}'])
def test_failed_generation_preserves_editable_draft(services, response):
    svc = services(lambda *_: reply())
    svc.model = FakeModel(lambda *_: reply(response))
    dev = svc.development
    doc = dev.create(DraftCreate(kind="skill"))

    async def scenario():
        dev.generate(doc["id"], DraftGenerate(expected_version=doc["version"], prompt="修改检查方法", request_id="synthetic-invalid"))
        await dev._jobs[doc["id"]]
        saved = dev.get(doc["id"])
        assert saved["artifact"] == doc["artifact"] and saved["revision"] == 1
        assert saved["calls"][-1]["status"] == "failed" and saved["calls"][-1]["error"]
        assert dev.save(doc["id"], DraftSave(expected_version=saved["version"], artifact=doc["artifact"]))
        await dev.shutdown()

    asyncio.run(scenario())


def test_cancel_before_first_model_step_and_restart_recovery(services):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="skill"))

    async def scenario():
        started = dev.generate(doc["id"], DraftGenerate(expected_version=doc["version"], prompt="生成检查方法", request_id="cancel-immediately"))
        stopped = await dev.cancel(doc["id"], started["version"])
        assert stopped["calls"][-1]["status"] == "cancelled"
        assert stopped["artifact"] == doc["artifact"]
        await dev.shutdown()

    asyncio.run(scenario())
    raw = dev._read(doc["id"])
    raw["calls"][-1]["status"] = "running"
    dev._commit(raw)
    restarted = Development(svc)
    assert restarted.get(doc["id"])["calls"][-1]["status"] == "interrupted"


def test_expert_trial_with_only_team_presets_keeps_methods_on_demand(services):
    svc = services(lambda *_: reply("离线合成回复"))
    dev = svc.development
    draft = dev.create(DraftCreate(kind="expert"))
    doc = dev.save(draft["id"], DraftSave(expected_version=draft["version"],
                   artifact={**draft["artifact"], "skill_presets": ["web-threejs"]}))

    async def scenario():
        team = Team(svc)
        try:
            request = DraftTrial(expected_version=doc["version"], prompt="检查三维场景灯光", engine="web", request_id="team-presets")
            result = dev.trial(doc["id"], request, team)
            run = team.get(result["trials"][0]["run_id"])
            snapshot = run["context"]
            assert any(item["id"] == "gamedev-threejs-materials-lighting" for item in snapshot["skill_catalog"])
            assert not any(item.get("team_presets") for item in snapshot["skills"])
            assert not svc.library.entries("teams")
        finally:
            await team.shutdown()

    asyncio.run(scenario())


@pytest.mark.parametrize("kind", ["skill", "expert", "plugin"])
def test_trial_freezes_resources_in_separate_project_without_installation(services, kind):
    svc = services(lambda *_: reply("离线合成回复"))
    dev = svc.development
    doc = dev.create(DraftCreate(kind=kind))
    if kind == "expert":
        skill = svc.library.save("skills", SkillInput(name="合成绑定技能", description="独立试运行夹具", instructions="记录重开行为。",
                                                     roles=["qa"], engines=["web"]))
        doc = dev.save(doc["id"], DraftSave(expected_version=doc["version"], artifact={**doc["artifact"], "skill_ids": [skill["id"]]}))
    before = {key: svc.library.entries(key) for key in ("skills", "teams", "plugins")}

    async def scenario():
        team = Team(svc)
        try:
            request = DraftTrial(expected_version=doc["version"], prompt="检查测试工程的开始和重开。", engine="web", request_id="synthetic-trial")
            result = dev.trial(doc["id"], request, team)
            trial = result["trials"][0]
            assert trial["run_id"] and trial["status"] == "queued", trial
            run = team.get(trial["run_id"])
            project = svc.storage.get_project(trial["project_id"])
            workspace = svc.workspaces.get(project["id"])
            assert project["name"].startswith("试运行 · ") and project["quality"] == "low"
            assert not any(workspace["policy"].values())
            assert workspace["skills"] and run["context"]["skills"]
            assert all(skill["project_id"] == project["id"] for skill in run["context"]["skills"])
            assert run["knowledge_enabled"] is False and run["permission_mode"] == "ask"
            assert run["submission"]["digest"] == doc["digest"]
            if kind == "expert":
                assert run["context"]["team"]["instructions"] == doc["artifact"]["instructions"]
                assert run["context"]["team"]["skill_ids"] == [skill["id"] for skill in workspace["skills"]]
                assert run["team_id"].startswith(doc["id"])
            repeated = dev.trial(doc["id"], request, team)
            assert repeated["trials"][0]["run_id"] == trial["run_id"]
            assert len(svc.storage.list_projects()) == 1
            assert {key: svc.library.entries(key) for key in before} == before
        finally:
            await team.shutdown()

    asyncio.run(scenario())


def test_trial_preparation_failure_keeps_project_and_error(services, monkeypatch):
    svc = services(lambda *_: reply())
    dev = svc.development
    doc = dev.create(DraftCreate(kind="skill"))
    monkeypatch.setattr(svc, "ensure_scaffold", lambda _: (_ for _ in ()).throw(OSError("synthetic disk unavailable")))
    result = dev.trial(doc["id"], DraftTrial(expected_version=doc["version"], prompt="检查测试工程。", request_id="prepare-failure"), None)
    assert result["trials"][0]["status"] == "failed"
    assert "synthetic disk" in result["trials"][0]["error"]
    assert len(svc.storage.list_projects()) == 1


def test_development_api_catalog_crud_and_install(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        catalog = http.get("/api/development/catalog")
        assert catalog.status_code == 200 and set(catalog.json()["templates"]) == {"skill", "expert", "plugin"}
        created = http.post("/api/development/drafts", json={"kind": "plugin"})
        assert created.status_code == 201
        doc = created.json()
        saved = http.put(f"/api/development/drafts/{doc['id']}", json={"expected_version": doc["version"], "artifact": {**doc["artifact"], "version": "1.1.0"}})
        assert saved.status_code == 200
        installed = http.post(f"/api/development/drafts/{doc['id']}/install", json={"expected_version": saved.json()["version"]})
        assert installed.status_code == 200 and installed.json()["installations"]
        assert http.get("/api/development/drafts").json()[0]["installed"]
        assert http.delete(f"/api/development/drafts/{doc['id']}?version={doc['version']}").status_code == 409
        assert http.delete(f"/api/development/drafts/{doc['id']}?version={installed.json()['version']}").status_code == 200
        assert len(http.get("/api/extensions/plugins").json()) == 1
