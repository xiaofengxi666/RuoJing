import asyncio
import json

import httpx
import pytest
from pydantic import BaseModel

from conftest import creator_client, reply
from ruojing.capability_status import snapshot
from ruojing.engines.base import BuildResult
from ruojing.operations import OperationError, OperationMonitor
from ruojing.providers.image import GeneratedImage, ImageError
from ruojing.runtime.rollout import RecoveryRequired
from ruojing.runtime.tools import ToolContext, ToolRegistry


def item(svc, key):
    return next(row for row in snapshot(svc)["capabilities"] if row["id"] == key)


def test_inventory_never_calls_a_provider_and_does_not_claim_unsupported_runtime(services):
    svc = services(lambda *_: pytest.fail("inventory cannot call a model"))
    svc.settings.update({"llm": {"api_key": "private-key"}})
    llm = item(svc, "llm")
    assert llm["configured"] and llm["connection"] == "unknown" and llm["last_execution"] is None
    assert llm["operations"] == {"chat": True, "tools": None, "vision": None}
    for engine in ("unity", "unreal", "cocos"):
        assert item(svc, f"engine.{engine}")["operations"]["run"] is False
    assert not item(svc, "model3d.hunyuan3d_local")["operations"]["animate"]
    assert item(svc, "model3d.hunyuan3d_local")["operations"]["text_to_3d"] is None
    assert "private-key" not in json.dumps(snapshot(svc))


def test_model_observation_invalidates_on_settings_change_without_double_accounting(services):
    svc = services(lambda *_: reply("ok"))
    result = asyncio.run(svc.model.chat([{"role": "user", "content": "secret prompt"}]))
    status = item(svc, "llm")
    assert status["connection"] == "reachable"
    assert status["last_execution"]["usage"] == result.usage
    assert "secret prompt" not in json.dumps(status)
    assert len(svc.model.requests) == 1
    svc.settings.update({"llm": {"model": "different-model"}})
    assert item(svc, "llm")["last_execution"] is None
    assert item(svc, "llm")["connection"] == "unknown"


def test_late_old_configuration_cannot_overwrite_current_evidence():
    monitor = OperationMonitor()
    old, new = {"api_key": "old"}, {"api_key": "new"}
    with monitor.track("image", "generate", old, remote=True) as first:
        first["invoked"] = True
        with monitor.track("image", "generate", new, remote=True) as second:
            second["invoked"] = True
            second["artifacts"] = ["new-asset"]
    assert monitor.view("image", new, remote=True)["last_execution"]["artifacts"] == ["new-asset"]


def test_connection_expires_but_execution_history_remains(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("ruojing.operations.time.monotonic", lambda: clock[0])
    monitor = OperationMonitor()
    with monitor.track("image", "generate", {}, remote=True) as observation:
        observation["invoked"] = True
    assert monitor.view("image", {}, remote=True)["connection"] == "reachable"
    clock[0] += 301
    status = monitor.view("image", {}, remote=True)
    assert status["connection"] == "unknown" and status["last_execution"]["status"] == "succeeded"


def test_generation_records_artifacts_then_failure_without_reusing_success(services, monkeypatch):
    svc = services(lambda *_: reply())
    svc.settings.update({"image": {"openai": {"api_key": "secret"}}})
    pid = svc.storage.create_project("images", "web", "2d")["id"]

    async def generate(*_, **__):
        return [GeneratedImage(b"test image")]

    monkeypatch.setattr("ruojing.providers.image.OpenAIImages.generate", generate)
    assets = asyncio.run(svc.generate_image(pid, "prompt", provider="openai"))
    last = item(svc, "image.openai")["last_execution"]
    assert last["artifacts"] == [assets[0]["id"]] and last["usage"] == {"images": 1}

    async def reject(*_, **__):
        raise ImageError("denied body with secret", error_code="AUTHENTICATION_FAILED")

    monkeypatch.setattr("ruojing.providers.image.OpenAIImages.generate", reject)
    with pytest.raises(ImageError):
        asyncio.run(svc.generate_image(pid, "prompt", provider="openai"))
    status = item(svc, "image.openai")
    assert status["connection"] == "reachable"  # HTTP response, not authorization or delivery
    assert status["last_execution"]["status"] == "failed"
    assert status["last_execution"]["artifacts"] == []
    assert "secret" not in json.dumps(status)


@pytest.mark.parametrize("invoked", [False, True])
def test_cancel_propagates_and_remote_uncertainty_depends_on_dispatch(invoked):
    monitor = OperationMonitor()
    with pytest.raises(asyncio.CancelledError):
        with monitor.track("image", "generate", {}, remote=True) as observation:
            observation["invoked"] = invoked
            raise asyncio.CancelledError
    last = monitor.view("image", {}, remote=True)["last_execution"]
    assert last["status"] == "cancelled" and last["uncertain"] == invoked


def test_pending_approval_is_not_a_failed_execution():
    monitor = OperationMonitor()
    with pytest.raises(RecoveryRequired):
        with monitor.track("engine.web", "run", {}):
            raise RecoveryRequired("approval")
    assert monitor.view("engine.web", {})["last_execution"] is None


def test_engine_failed_action_preserves_metadata_and_target(services, monkeypatch):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("aot failure", "aot", "2d")["id"]
    async def export(*_, **__):
        return BuildResult(False, "export", "failed", artifacts=["build/web/index.html"],
                           target="windows", error_code="AOT_BUILD_FAILED", usage={"processes": 1})
    monkeypatch.setattr(svc.engines["aot"], "export", export)
    result = asyncio.run(svc.build(pid, "export", "windows"))
    last = item(svc, "engine.aot")["last_execution"]
    assert not result["ok"] and last["status"] == "failed" and last["target"] == "windows"
    assert last["artifacts"] == result["artifacts"] and last["usage"] == result["usage"]


def test_unconfigured_image_is_not_dispatched(services, monkeypatch):
    svc = services(lambda *_: reply())
    monkeypatch.setattr("ruojing.providers.image.OpenAIImages.generate", lambda *_: pytest.fail("not configured"))
    pid = svc.storage.create_project("missing", "web", "2d")["id"]
    with pytest.raises(ImageError):
        asyncio.run(svc.generate_image(pid, "prompt", provider="openai"))
    last = item(svc, "image.openai")["last_execution"]
    assert last["error_code"] == "NOT_CONFIGURED" and last["error_category"] == "configuration"
    assert not last["uncertain"]


def test_registry_classifies_errors_and_preserves_partial_remote_result(services):
    svc = services(lambda *_: reply())
    pid = svc.storage.create_project("contract", "web", "2d")["id"]
    registry = ToolRegistry()

    class Args(BaseModel):
        count: int

    @registry.register("generate", "test", Args)
    async def generate(ctx, args):
        with svc.operations.track("image", "generate", {}, remote=True) as observation:
            observation["invoked"] = True
            observation["artifacts"] = ["already-saved"]
            observation["usage"] = {"images": 1}
            raise httpx.ReadTimeout("provider stalled")

    ctx = ToolContext(svc, pid)
    ok, output = asyncio.run(registry.call(ctx, "generate", {}, ["generate"]))
    assert not ok and output.error_code == "INVALID_ARGUMENTS" and output.error_category == "input"
    ok, output = asyncio.run(registry.call(ctx, "generate", {"count": 1}, ["generate"]))
    assert not ok and output.error_category == "timeout" and output.timed_out and output.uncertain
    assert output.artifacts == ["already-saved"] and output.usage == {"images": 1}


def test_capabilities_endpoint_is_authenticated_and_read_only(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as client:
        response = client.get("/api/capabilities/status")
        assert response.status_code == 200
        data = response.json()
        assert data["checked_without_generation"] and data["execution_scope"] == "current_process"
        assert client.get("/api/capabilities/status", headers={"Authorization": "Bearer invalid"}).status_code == 401


def test_project_doctor_scopes_checks_and_cli_exit_status(tmp_path, monkeypatch, capsys):
    import json
    from ruojing import cli

    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as http:
        pid = http.post("/api/projects", json={"name": "Doctor", "engine": "web", "dimension": "2d"}).json()["id"]
        path = f"/api/projects/{pid}/doctor"
        assert http.get(path, headers={"Authorization": ""}).status_code == 401
        assert http.get("/api/projects/prj_missing/doctor").status_code == 404
        assert http.get(path + "?task=invalid").status_code == 422
        svc = http.app.state.services
        monkeypatch.setattr(svc.engines["web"], "browser", lambda: None)
        browser = http.get(path).json()
        assert browser["task"] == "playtest" and browser["status"] == "fail"
        assert {c["id"] for c in browser["checks"]} == {"model", "tools", "browser"}
        limit = {"pattern": "fixture", "context_window": 32768, "max_output": 2048, "tools": False}
        svc.settings.update({"llm": {"base_url": "http://localhost/v1", "model": "fixture",
                                     "model_limits": [limit]}})
        svc.storage.update_project(pid, production_route="blender")
        blender = http.get(path).json()
        assert blender["task"] == "blender"
        rows = {c["id"]: c for c in blender["checks"]}
        assert rows["tools"]["status"] == "fail" and rows["bridge"]["settings"] == "extensions"
        assert "browser" not in rows
        class Client:
            def request(self, method, url):
                return http.request(method, url).json()
        monkeypatch.setattr(cli, "CoreClient", lambda url: Client())
        assert cli.main(["doctor", "--project", pid, "--task", "playtest", "--json"]) == 1
        assert json.loads(capsys.readouterr().out)["task"] == "playtest"
        monkeypatch.setattr(svc.engines["web"], "browser", lambda: "browser.exe")
        svc.settings.update({"llm": {"model_limits": [{**limit, "tools": True}]}})
        assert cli.main(["doctor", "--project", pid, "--task", "playtest"]) == 0
        assert "browser.exe" in capsys.readouterr().out


def test_project_doctor_checks_engineer_canvas_and_fusion_request_models(tmp_path, monkeypatch):
    from ruojing.runtime.agent import Agent
    from ruojing.runtime.tools import registry
    from test_canvas import node
    from test_llm import client, event

    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as http:
        svc = http.app.state.services
        pid = http.post("/api/projects", json={"name": "routes", "engine": "web", "dimension": "2d"}).json()["id"]
        cfg = {"base_url": "http://localhost/v1", "model": "default-model", "role_models": {"engineer": "engineer-model"},
               "model_limits": [dict(pattern=name, tools=tools, context_window=32768, max_output=2048)
                                for name, tools in (("default-model", True), ("engineer-model", False), ("node-model", True))]}
        svc.settings.update({"llm": cfg})
        path = f"/api/projects/{pid}"
        report = http.get(path + "/doctor").json()
        assert report["models"][0]["source"] == "llm.role_models.engineer" and report["checks"][1]["status"] == "fail"
        ctx = ToolContext(svc, pid, role="web_engineer")
        model, sent = client(monkeypatch, [httpx.Response(200, text=event({"content": "done"}, "stop"))
                                           for _ in range(1 + len(svc.roles))])
        model._config = lambda: svc.settings.section("llm")
        def dispatch():
            return asyncio.run(Agent(svc.roles[ctx.role], model, registry, ctx, system="fixture").run("check route"))
        assert dispatch().termination_reason == "model_capability" and not sent
        graph = node("rule", "rule", data={"when": "start", "then": "play"})
        graph["exec"] = {"model": "node-model"}
        http.put(path + "/canvas", json={"doc": {"nodes": [graph], "edges": []}}).raise_for_status()
        report = http.get(path + "/doctor?scope=canvas").json()
        ctx.state["model_override"] = "node-model"
        assert dispatch().status == "completed"
        assert report["models"][0] == dict(role="web_engineer", model=sent[-1]["model"], source="canvas.node.model", node_ids=["rule"])
        assert report["checks"][1]["status"] == "ok"
        fusion = dict(enabled=True, lead_model="lead", executor_model="worker")
        svc.settings.update({"llm": {"team_fusion": fusion}})
        ctx.state = {"team_fusion": fusion}
        for item in http.get(path + "/doctor?scope=team").json()["models"]:
            ctx.role = item["role"]
            assert dispatch().status == "completed"
            assert item["model"] == sent[-1]["model"] == ("lead" if ctx.role in {"producer", "qa"} else "worker")


def test_project_doctor_follows_chosen_expert_single_agent_and_custom_team(tmp_path, monkeypatch, capsys):
    from ruojing import cli

    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as http:
        svc = http.app.state.services
        pid = http.post("/api/projects", json={"name": "members", "engine": "web", "dimension": "2d"}).json()["id"]
        svc.settings.update({"llm": {"base_url": "http://localhost/v1", "model": "default-model",
                                     "role_models": {"engineer": "engineer-model", "qa": "qa-model"}}})
        path = f"/api/projects/{pid}/doctor"
        designer = http.get(path + "?role=designer").json()
        assert designer["role"] == "designer"
        assert designer["models"] == [dict(role="designer", model="default-model", source="llm.model", node_ids=[])]
        # Engine-specific engineers are swapped exactly like a single-expert run.
        for requested in ("godot_engineer", "dsl_engineer"):
            swapped = http.get(path, params={"role": requested}).json()["models"][0]
            assert swapped == dict(role="web_engineer", model="engineer-model", source="llm.role_models.engineer", node_ids=[])
        assert http.get(path + "?role=missing").status_code == 422
        assert http.get(path + "?scope=team&role=designer").status_code == 422
        agent = http.get(path + "?scope=agent").json()
        assert agent["models"] == [dict(role="agent", model="engineer-model", source="llm.role_models.engineer", node_ids=[])]
        assert agent["checks"][0]["name"].startswith("创作智能体")

        svc.storage.update_project(pid, expert_roles=["web_engineer", "qa"])
        default = http.get(path + "?scope=team").json()
        assert {item["role"] for item in default["models"]} == {"producer", "web_engineer", "qa"}
        team = http.post("/api/teams", json=dict(name="关卡小队", description="合成夹具", engine="web", instructions="",
                         members=[dict(role=r) for r in ("producer", "web_engineer", "qa", "designer")],
                         skill_ids=[], enabled=True))
        assert team.status_code == 201, team.text
        tid = team.json()["id"]
        custom = http.get(path + f"?scope=team&team_id={tid}").json()
        assert custom["team_id"] == tid
        roles = [item["role"] for item in custom["models"]]
        assert roles[0] == "producer" and set(roles) == {"producer", "web_engineer", "qa", "designer", "playtester"}
        qa = next(item for item in custom["models"] if item["role"] == "playtester")
        assert qa["source"] == "llm.role_models.qa"
        assert next(c for c in custom["checks"] if c["id"] == "team")["detail"].startswith("关卡小队")
        assert http.get(path + "?scope=team&team_id=team_missing").status_code == 422

        class Client:
            def request(self, method, url):
                return http.request(method, url).json()
        monkeypatch.setattr(cli, "CoreClient", lambda url: Client())
        monkeypatch.setattr(svc.engines["web"], "browser", lambda: "browser.exe")
        for flag in ("--team", "--team-id"):
            assert cli.main(["doctor", "--project", pid, "--scope", "team", flag, tid, "--json"]) == 0
            assert json.loads(capsys.readouterr().out)["team_id"] == tid
        assert cli.main(["doctor", "--project", pid, "--role", "designer", "--json"]) == 0
        assert json.loads(capsys.readouterr().out)["role"] == "designer"
        svc.settings.update({"llm": {"team_fusion": dict(enabled=True, lead_model="lead", executor_model="worker")}})
        svc.storage.update_project(pid, expert_roles=["web_engineer"])
        fusion = http.get(path + "?scope=team").json()
        assert fusion["status"] == "fail" and next(c for c in fusion["checks"] if c["id"] == "fusion")["status"] == "fail"


@pytest.mark.parametrize("status", [401, 429, 503])
def test_poll_failure_does_not_claim_a_remote_generation_was_stopped(status):
    from ruojing.providers.model3d import Model3DError, _poll

    async def scenario():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(status))) as client:
            await _poll(client, "https://example.test/task", {}, lambda _: pytest.fail("HTTP failure cannot be success"))

    with pytest.raises(Model3DError) as caught:
        asyncio.run(scenario())
    assert caught.value.uncertain
    assert caught.value.error_code in {"AUTHENTICATION_FAILED", "RATE_LIMITED", "PROVIDER_FAILED"}
