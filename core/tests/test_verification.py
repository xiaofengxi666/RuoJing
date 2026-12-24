"""Frozen verification exercises production gates with controlled model/browser adapters.

The standalone browser journey separately uses real Chromium interaction.
"""
import asyncio
import copy

import pytest

from conftest import call, reply, role_of, tool_results
from ruojing.acceptance import normalize_contract
from ruojing.delivery import current_delivery
from ruojing.llm import LLMError
from ruojing.runtime.agent import Agent
from ruojing.runtime.team import Team
from ruojing.runtime.tools import registry
from ruojing.storage import FileConflictError
from test_api import client


def contract():
    return normalize_contract(dict(goal="保留当前原型交互", scope="increment", criteria=[
        dict(id="validate", description="工程校验通过", method="engine_validate", procedure="执行当前版本校验并核对结果。"),
        dict(id="run", description="实际启动通过", method="engine_run", procedure="在浏览器运行当前版本并读取错误。"),
    ]), "web")


def qa_model(messages, tools):
    assert role_of(messages).startswith("QA"), "Verification must not call a producer or engineer"
    done = tool_results(messages)
    return (reply("", call("engine_validate"), call("engine_run")) if not done else
            reply("", call("report_qa", passed=True, summary="受控引擎检查通过")))


async def passing_build(pid, action, target=None, **kwargs):
    return dict(ok=True, action=action, log="Controlled engine adapter; not a real browser", artifacts=[], target=target)


def start(team, pid, **extra):
    return team.start(pid, "验证当前原型", mode="team", expert_roles=["playtester", "qa"],
        production_route="engine", persist_project_settings=False, knowledge_enabled=False,
        verification=dict(expected_revision=team.services.storage.game_revision(pid), acceptance=contract()), **extra)


def project(svc):
    pid = svc.storage.create_project("固定版本夹具", "web", "2d")["id"]
    svc.storage.write_game_file(pid, "index.html", "<title>Controlled test fixture</title>")
    svc.storage.update_project(pid, creation_mode="agent", expert_roles=["web_engineer"], production_route="html")
    svc.build = passing_build
    return pid


def test_fixed_pipeline_preserves_source_settings_and_evidence(services, scripted_playtesting, monkeypatch):
    svc = services(qa_model)
    pid = project(svc)
    before = copy.deepcopy(svc.storage.get_project(pid))
    revision = svc.storage.game_revision(pid)
    monkeypatch.setattr(svc, "ensure_scaffold", lambda _: pytest.fail("verification must not scaffold"))

    async def run():
        team = Team(svc)
        monkeypatch.setattr(team, "_recover", lambda *_: pytest.fail("verification must not repair"))
        with svc.bus.subscribe(pid) as events:
            value = start(team, pid)
            await team.active[value["id"]]
        versions = [e["data"] for e in (events.get_nowait() for _ in range(events.qsize()))
                    if e["type"] == "project.version" and e["data"].get("kind") == "run_end"]
        assert [v["purpose"] for v in versions] == ["verification"]
        assert value["status"] == "completed", value["error"]
        assert [t["role"] for t in value["tasks"]] == ["playtester", "qa"]
        assert value["verification"]["contract_origin"] == "post_creation"
        assert value["tasks"][1]["depends_on"] == ["verify_play"]
        return value
    value = asyncio.run(run())
    assert svc.storage.game_revision(pid) == revision
    after = svc.storage.get_project(pid)
    for field in ("creation_mode", "expert_roles", "production_route", "generation_options", "creation_stage", "quality", "validation_brief"):
        assert after.get(field) == before.get(field)
    assert not value.get("history_error")
    assert svc.storage.history.get(pid, value["version_id"])["accepted"]
    verdict = current_delivery(svc.storage, pid)
    assert verdict["state"] == "passed" and verdict["accepted"]
    assert all(set(request["tools"]) <= set(__import__("ruojing.verification", fromlist=["TOOLS"]).TOOLS)
               for request in svc.model.requests)


def test_new_failure_beats_old_pass_and_keeps_editable_repair(services, scripted_playtesting, monkeypatch):
    from ruojing.tools import playtest
    svc = services(qa_model)
    pid = project(svc)

    async def run():
        team = Team(svc)
        passed = start(team, pid)
        await team.active[passed["id"]]
        assert current_delivery(svc.storage, pid)["accepted"]
        async def broken(*args):
            result = await scripted_playtesting(*args)
            result.update(ok=False, errors=["Controlled restart failure"])
            result["checks"][-1]["passed"] = False
            return result
        monkeypatch.setattr(playtest, "run_scenario", broken)
        failed = start(team, pid)
        await team.active[failed["id"]]
        assert failed["status"] == "incomplete" and len(failed["tasks"]) == 2
        assert failed["repair_draft"] and "重开" in failed["repair_draft"]
        verdict = current_delivery(svc.storage, pid)
        assert verdict["state"] == "failed" and not verdict["accepted"]
        assert verdict["run_id"] == failed["id"]
        assert svc.storage.history.get(pid, passed["version_id"])["accepted"]
    asyncio.run(run())


def test_change_while_queued_and_after_pass_invalidates_verification(services, scripted_playtesting):
    svc = services(qa_model)
    pid = project(svc)

    async def run():
        team = Team(svc)
        value = start(team, pid)
        svc.storage.write_game_file(pid, "external.txt", "Edited before acquiring the project lease")
        await team.active[value["id"]]
        assert value["status"] == "incomplete" and value["verification"]["stale"]
        assert not svc.model.requests
        assert current_delivery(svc.storage, pid)["state"] == "stale"
        checked = start(team, pid)
        await team.active[checked["id"]]
        assert current_delivery(svc.storage, pid)["accepted"]
        svc.storage.write_game_file(pid, "external.txt", "Edited after verification")
        assert current_delivery(svc.storage, pid)["state"] == "stale"
    asyncio.run(run())


@pytest.mark.parametrize("tool", ["write_file", "write_files", "delete_file", "import_asset", "engine_export", "delegate_task", "mcp_call_tool", "run_command", "host_write_file"])
def test_verification_cannot_expose_or_execute_mutation_tools(services, monkeypatch, tool):
    svc = services(qa_model)
    pid = project(svc)

    async def run():
        team = Team(svc)
        async def hold(_):
            await asyncio.Event().wait()
        monkeypatch.setattr(team, "_execute", hold)
        value = start(team, pid)
        value["tasks"] = [team._task("attack", "qa", "Read only", "Read only")]
        ctx = team._ctx(value, "attack", "qa")
        agent = Agent(svc.roles["qa"], svc.model, registry, ctx, system="Read only")
        assert tool not in agent.allowed_tools and ctx.delegate_task is None
        ctx.state.update(single_agent=False, verification=None, permission_mode="full")
        ok, result = await registry.call(ctx, tool, {}, [tool])
        assert not ok and result.error_code == "PERMISSION_DENIED"
        await team.shutdown()
    asyncio.run(run())


@pytest.mark.parametrize("edit_after_resume", [False, True])
def test_resume_checks_frozen_revision_before_replaying(services, scripted_playtesting, monkeypatch, edit_after_resume):
    from ruojing.tools import playtest
    svc = services(qa_model)
    pid = project(svc)

    async def disconnected(*args, **kwargs):
        raise LLMError("Lost the model connection after desktop playtesting", transport_error="ReadTimeout")

    async def desktop(*args, **kwargs):
        result = await scripted_playtesting(*args, **kwargs)
        assert result["device"] == "desktop" and result["ok"]
        monkeypatch.setattr(svc.model, "chat", disconnected)
        return result

    monkeypatch.setattr(playtest, "run_scenario", desktop)

    async def run():
        team = Team(svc)
        value = start(team, pid)
        rid = value["id"]
        await team.active[rid]
        assert (value["status"], value["pause_reason"]) == ("interrupted", "model_connection")
        report = value["tasks"][0]["playtests"][0]
        await team.shutdown()
        fresh = services(qa_model)
        recovered = Team(fresh)
        await recovered.restore()
        if edit_after_resume:
            recovered.resume(rid)  # Queued, before _execute acquires the project lease.
        fresh.storage.write_game_file(pid, "external.txt", "changed before verification could continue")
        if edit_after_resume:
            await recovered.active[rid]
        else:
            with pytest.raises(FileConflictError, match=report["id"]):
                recovered.resume(rid)
        result = fresh.storage.find_run(rid)
        assert result["status"] == "incomplete" and result["verification"]["stale"]
        assert all(label in result["error"] for label in ("桌面", report["name"], report["id"]))
        assert not recovered.active and not fresh.model.requests
    asyncio.run(run())


def test_api_retries_same_verification_and_rejects_changed_request(tmp_path, monkeypatch):
    with client(tmp_path, monkeypatch) as http:
        pid = http.post("/api/projects", json=dict(name="API固定版本", engine="web", dimension="2d")).json()["id"]
        current = http.get(f"/api/projects/{pid}/delivery").json()
        body = dict(request_id="same-verification", expected_revision=current["current_revision"], acceptance=contract(), max_run_tokens=1)
        first = http.post(f"/api/projects/{pid}/verifications", json=body)
        assert first.status_code == 201, first.text
        repeated = http.post(f"/api/projects/{pid}/verifications", json=body)
        assert repeated.status_code == 201 and repeated.json()["id"] == first.json()["id"]
        changed = {**body, "max_run_tokens": 20}
        assert http.post(f"/api/projects/{pid}/verifications", json=changed).status_code == 409
        assert http.post(f"/api/runs/{first.json()['id']}/steering", json=dict(text="修复所有问题", request_id="bad-steer")).status_code in {400, 409}
