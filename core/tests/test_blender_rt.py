"""Blender 实时通道：按 dsh-blender-plugin server.mjs 的真实响应格式模拟后端，不需要 Blender。"""
import asyncio
import json
import sys
import types

import httpx
import pytest

from test_api import client
from ruojing.modeling import blender_rt
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError
from ruojing.runtime.agent import Agent
from ruojing.runtime.tools import ToolContext, registry

PNG = b"\x89PNG\r\n\x1a\nfake"


def backend(handler):
    return BlenderRT("http://rt.test", transport=httpx.MockTransport(handler))


async def synthetic_scene_state(self):
    return dict(schema=1, session="synthetic", scene="synthetic", revision=0,
                file_generation=0, mode="OBJECT", scope="local_gui_events")


def test_doctor_reports_backend_fix_when_addon_is_not_connected():
    def handler(request):
        return httpx.Response(200, json={"ok": False, "addon": {"kind": "blender-unreachable",
                                                                "summary": "addon 没有监听", "fix": "在 N 面板点 Connect"}})

    with pytest.raises(BlenderRTError, match="Connect"):
        asyncio.run(backend(handler).doctor())


def test_unreachable_backend_explains_setup():
    def handler(request):
        raise httpx.ConnectError("refused")

    with pytest.raises(BlenderRTError, match="server.mjs"):
        asyncio.run(backend(handler).doctor())


def test_image_uses_frame_for_viewport_and_view_for_custom_camera():
    seen = []

    def handler(request):
        seen.append((request.method, request.url.path, request.content and json.loads(request.content)))
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})

    rt = backend(handler)
    assert asyncio.run(rt.image(size=600)) == PNG
    assert asyncio.run(rt.image(view={"from": "0,-4,1", "look_at": "0,0,1"})) == PNG
    assert seen[0][:2] == ("GET", "/frame.png")
    assert seen[1] == ("POST", "/view", {"from": "0,-4,1", "look_at": "0,0,1", "max_size": 560})


def test_capture_evidence_pairs_metadata_with_the_exact_image_response():
    from urllib.parse import quote
    def handler(request):
        assert request.url.params["evidence"] == "1"
        return httpx.Response(200, content=PNG, headers={"content-type": "image/png",
            "x-dsh-evidence": quote(json.dumps(dict(scene="角色", lens=50, shading="MATERIAL", view_matrix=[[1, 0, 0, 0]])))})
    data, meta = asyncio.run(backend(handler).capture_evidence())
    assert data == PNG and meta["scene"] == "角色" and meta["lens"] == 50
    missing = backend(lambda request: httpx.Response(200, content=PNG, headers={"content-type": "image/png"}))
    assert asyncio.run(missing.capture_evidence())[1]["available"] is False


def test_act_sends_holder_and_keeps_execution_errors_as_data():
    def handler(request):
        body = json.loads(request.content)
        assert body["holder"] == blender_rt.HOLDER and body["timeoutMs"] == 30000
        return httpx.Response(200, json={"ok": False, "executed": True, "error": "NameError", "errorKind": "execution"})

    assert asyncio.run(backend(handler).act("x", timeout_s=30))["error"] == "NameError"


def test_lease_conflict_and_failed_plan_raise():
    rt = backend(lambda request: httpx.Response(409, json={"error": "leased", "holder": "session-A"}))
    with pytest.raises(BlenderRTError, match="session-A"):
        asyncio.run(rt.act("x"))
    rt = backend(lambda request: httpx.Response(200, json={"ok": False, "op": "nope", "error": "unknown op"}))
    with pytest.raises(BlenderRTError, match="unknown op"):
        asyncio.run(rt.plan("nope"))


def test_export_path_is_a_python_literal_not_injected_code(monkeypatch):
    sent, exported = {}, {}

    def handler(request):
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"ok": True, "executed": True, "stdout": ""})

    path = 'D:\\比赛\\a"); import os; os.remove("x'
    asyncio.run(backend(handler).export_glb(path))
    gltf = types.SimpleNamespace(gltf=lambda **kw: exported.update(kw))
    monkeypatch.setitem(sys.modules, "bpy", types.SimpleNamespace(ops=types.SimpleNamespace(export_scene=gltf)))
    exec(sent["code"], {})  # 模拟 Blender 执行：路径必须原样成为参数，不能变成代码
    assert exported["filepath"] == path and exported["use_selection"] is False


def test_export_tool_registers_glb_asset(services, monkeypatch):
    svc = services(lambda m, t: None)
    svc.library.toggle_blender_rt(True, 1)
    pid = svc.storage.create_project("rt", "web", "3d")["id"]

    async def fake_export(self, path, *, selection_only=False):
        with open(path, "wb") as f:
            f.write(b"glTF")

    monkeypatch.setattr(BlenderRT, "export_glb", fake_export)
    monkeypatch.setattr(BlenderRT, "scene_state", synthetic_scene_state)
    ok, output = asyncio.run(registry.call(ToolContext(svc, pid), "blender_rt_export", {"name": "luoxi"},
                                           ["blender_rt_export"]))
    assert ok
    asset = svc.storage.get_asset(pid, json.loads(output.text)["asset_id"])
    assert asset["kind"] == "model" and asset["source"] == "blender_rt" and asset["path"].endswith(".glb")


def test_tool_failure_tells_agent_to_fall_back(services, monkeypatch):
    svc = services(lambda m, t: None)
    svc.library.toggle_blender_rt(True, 1)
    pid = svc.storage.create_project("rt", "web", "3d")["id"]

    async def unavailable(self, code, *, timeout_s=120):
        raise BlenderRTError("无法连接")

    monkeypatch.setattr(BlenderRT, "act", unavailable)
    monkeypatch.setattr(BlenderRT, "scene_state", synthetic_scene_state)
    from ruojing.runtime.permissions import evaluate
    ctx = ToolContext(svc, pid)
    # This tests the authorized transport failure; approval itself is covered by
    # test_permissions. No native code is executed by the mocked transport.
    ctx.approval_target = evaluate(ctx, "blender_rt_do", {"code": "pass", "timeout_s": 120}).target
    ok, output = asyncio.run(registry.call(ctx, "blender_rt_do", {"code": "pass"}, ["blender_rt_do"]))
    assert not ok and "build_parametric_model" in output.text


def test_channel_is_off_by_default_and_hidden_from_the_modeler(services, monkeypatch):
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("rt", "web", "3d")["id"]
    reached = []

    async def act(self, code, *, timeout_s=120):
        reached.append(code)
        return {"ok": True, "executed": True}

    monkeypatch.setattr(BlenderRT, "act", act)
    ctx = ToolContext(svc, pid, role="modeler")
    ok, output = asyncio.run(registry.call(ctx, "blender_rt_do", {"code": "pass"}, ["blender_rt_do"]))
    assert not ok and "扩展" in output.text and not reached
    modeler = svc.roles["modeler"]
    assert not any(name.startswith("blender_rt_") for name in Agent(modeler, svc.model, registry, ctx, system="s").allowed_tools)

    svc.library.toggle_blender_rt(True, 1)
    tools = Agent(modeler, svc.model, registry, ctx, system="s").allowed_tools
    assert {"blender_rt_start", "blender_rt_see", "blender_rt_do", "blender_rt_plan", "blender_rt_export"} <= set(tools)
    # 其他角色不会因为启用而获得这些工具
    assert not any(name.startswith("blender_rt_") for name in
                   Agent(svc.roles["web_engineer"], svc.model, registry, ctx, system="s").allowed_tools)


def test_extension_api_toggles_with_version_check_and_tests_connection(tmp_path, monkeypatch):
    async def healthy(self):
        return {"kind": "ok", "summary": "通道健康", "protocol_label": "flat", "ping_ms": 3}

    monkeypatch.setattr(BlenderRT, "doctor", healthy)
    with client(tmp_path, monkeypatch) as http:
        state = http.get("/api/extensions/blender-rt").json()
        assert state["enabled"] is False and state["backend_url"].endswith(":9877")
        assert http.patch("/api/extensions/blender-rt", json={"enabled": True, "expected_version": 1}).json()["enabled"]
        assert http.patch("/api/extensions/blender-rt", json={"enabled": False, "expected_version": 1}).status_code == 409
        assert http.post("/api/extensions/blender-rt/test").json() == {"summary": "通道健康", "protocol": "flat", "ping_ms": 3}

        async def down(self):
            raise BlenderRTError("无法连接 Blender 实时通道后端")

        monkeypatch.setattr(BlenderRT, "doctor", down)
        failed = http.post("/api/extensions/blender-rt/test")
        assert failed.status_code == 400 and "无法连接" in failed.json()["detail"]
