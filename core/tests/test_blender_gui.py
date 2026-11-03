"""Launch lifecycle, authentication, and AI permission boundaries without a GUI."""
import asyncio
import json
import os
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from test_api import client
from ruojing.config import Settings
from ruojing.modeling import blender_gui
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError
from ruojing.runtime.tools import ToolContext, registry

DOWN = {"ok": False, "addon": {"kind": "blender-unreachable", "tcp": False},
        "config": {"addon": "127.0.0.1:19876"}}
READY = {"ok": True, "addon": {"kind": "ok", "protocol_label": "flat", "ping_ms": 2}}


def backend(state):
    return BlenderRT("http://bridge.test", transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=state())))


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    manager = blender_gui.BlenderGUI(Settings(tmp_path / "settings.json"))
    executable = tmp_path / "Blender 测试" / "blender.exe"
    monkeypatch.setattr(blender_gui.Blender, "executable", lambda self: str(executable))
    addon = tmp_path / "内置插件.py"
    addon.touch()
    monkeypatch.setattr(blender_gui, "bundled_addon", lambda: addon)
    process = Mock(pid=456)
    process.poll.return_value = None
    spawn = Mock(return_value=process)
    monkeypatch.setattr(blender_gui.subprocess, "Popen", spawn)
    return manager, spawn


def test_reuses_connected_blender_without_local_installation(launcher, monkeypatch):
    manager, spawn = launcher
    monkeypatch.setattr(blender_gui.Blender, "executable", lambda self: None)
    result = asyncio.run(manager.start(client=backend(lambda: READY)))
    assert not result["launched"] and result["protocol"] == "flat"
    spawn.assert_not_called()


def test_simultaneous_ui_and_agent_requests_open_one_window(launcher, monkeypatch):
    manager, spawn = launcher
    monkeypatch.setenv("RUOJING_AUTH_TOKEN", "do-not-inherit")
    monkeypatch.setenv("PYTHONHOME", "core-python")
    rt = backend(lambda: READY if spawn.called else DOWN)

    async def run():
        return await asyncio.gather(manager.start(client=rt), manager.start(client=rt))

    results = asyncio.run(run())
    assert sum(item["launched"] for item in results) == 1
    spawn.assert_called_once()
    args, options = spawn.call_args.args[0], spawn.call_args.kwargs
    config = json.loads(args[args.index("--") + 1])
    assert config["port"] == 19876  # use the backend's actual port, not a second default
    assert "--background" not in args and "--factory-startup" in args
    assert "RUOJING_AUTH_TOKEN" not in options["env"] and "PYTHONHOME" not in options["env"]


def test_timeout_retry_keeps_same_window(launcher):
    manager, spawn = launcher

    async def run():
        for _ in range(2):
            with pytest.raises(BlenderRTError, match="超时"):
                await manager.start(timeout=0.01, client=backend(lambda: DOWN))
        return await manager.start(client=backend(lambda: READY))

    assert not asyncio.run(run())["launched"]
    spawn.assert_called_once()
    spawn.return_value.terminate.assert_not_called()
    spawn.return_value.kill.assert_not_called()


def test_bootstrap_failure_does_not_spawn_replacements(launcher):
    manager, spawn = launcher
    original = manager._spawn

    def broken(port):
        original(port)
        manager._status.write_text(json.dumps({"error": "缺少 requests"}), encoding="utf-8")

    manager._spawn = broken

    async def run():
        for _ in range(2):
            with pytest.raises(BlenderRTError, match="缺少 requests"):
                await manager.start(client=backend(lambda: DOWN))

    asyncio.run(run())
    spawn.assert_called_once()


@pytest.mark.parametrize("diagnostic", [
    {"ok": False, "addon": {"kind": "main-thread-busy", "tcp": True}},
    {"ok": False, "addon": {"kind": "addon-thread-stuck", "tcp": True}},
    {"ok": False, "error": "unknown failure"},
    {**DOWN, "config": {"addon": "192.168.1.10:9876"}},
])
def test_busy_unknown_or_remote_channel_never_opens_another_window(launcher, diagnostic):
    manager, spawn = launcher
    with pytest.raises(BlenderRTError):
        asyncio.run(manager.start(client=backend(lambda: diagnostic)))
    spawn.assert_not_called()


def test_missing_executable_and_backend_failure_do_not_spawn(launcher, monkeypatch):
    manager, spawn = launcher
    monkeypatch.setattr(blender_gui.Blender, "executable", lambda self: None)
    with pytest.raises(BlenderRTError, match="未找到 Blender"):
        asyncio.run(manager.start(client=backend(lambda: DOWN)))

    def offline(request):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(manager.backend, "ensure_running", AsyncMock(side_effect=BlenderRTError("后端无法启动")))
    with pytest.raises(BlenderRTError, match="后端无法启动"):
        asyncio.run(manager.start(client=BlenderRT(transport=httpx.MockTransport(offline))))
    manager.backend.ensure_running.assert_awaited_once()
    spawn.assert_not_called()


def test_start_recovers_missing_backend_then_connects_gui(launcher):
    manager, spawn = launcher
    recovery = AsyncMock()
    manager.backend.ensure_running = recovery

    def handler(request):
        if not recovery.await_count:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json=READY if spawn.called else DOWN)

    rt = BlenderRT(transport=httpx.MockTransport(handler))
    result = asyncio.run(manager.start(client=rt))
    assert result["launched"]
    recovery.assert_awaited_once_with(rt)
    spawn.assert_called_once()


def test_slow_backend_does_not_trigger_recovery(launcher):
    manager, spawn = launcher
    recovery = AsyncMock()
    manager.backend.ensure_running = recovery

    def handler(request):
        raise httpx.ReadTimeout("busy")

    with pytest.raises(BlenderRTError, match="超时"):
        asyncio.run(manager.start(client=BlenderRT(transport=httpx.MockTransport(handler))))
    recovery.assert_not_called()
    spawn.assert_not_called()


def test_child_exit_and_spawn_failure_are_actionable(launcher):
    manager, spawn = launcher
    spawn.side_effect = OSError("access denied")
    with pytest.raises(BlenderRTError, match="无法启动 Blender"):
        asyncio.run(manager.start(client=backend(lambda: DOWN)))
    spawn.side_effect = None
    spawn.return_value.poll.return_value = 3
    with pytest.raises(BlenderRTError, match="代码 3"):
        asyncio.run(manager.start(client=backend(lambda: DOWN)))


@pytest.mark.skipif(os.name != "nt", reason="Windows desktop Job")
def test_desktop_gui_explicitly_breaks_away_from_core_job(launcher, monkeypatch):
    manager, spawn = launcher
    monkeypatch.setenv("RUOJING_GUI_BREAKAWAY", "1")
    asyncio.run(manager.start(client=backend(lambda: READY if spawn.called else DOWN)))
    assert spawn.call_args.kwargs["creationflags"] & blender_gui.subprocess.CREATE_BREAKAWAY_FROM_JOB


def test_start_endpoint_requires_creator_auth_and_does_not_enable_ai(tmp_path, monkeypatch):
    calls = []

    async def start(self, **kwargs):
        calls.append(True)
        return {"summary": "Blender 已启动并连接", "protocol": "flat", "ping_ms": 1, "launched": True, "pid": 123}

    monkeypatch.setattr(blender_gui.BlenderGUI, "start", start)
    with client(tmp_path, monkeypatch) as http:
        denied = http.post("/api/extensions/blender-rt/start", headers={"Authorization": ""})
        assert denied.status_code in (401, 403) and not calls
        response = http.post("/api/extensions/blender-rt/start")
        assert response.status_code == 200 and response.json()["launched"] and len(calls) == 1
        assert not http.get("/api/extensions/blender-rt").json()["enabled"]
        manager = http.app.state.services.blender_gui
        http.app.state.services.reload()
        assert http.app.state.services.blender_gui is manager

        async def fail(self, **kwargs):
            raise BlenderRTError("未找到 Blender")

        monkeypatch.setattr(blender_gui.BlenderGUI, "start", fail)
        assert http.post("/api/extensions/blender-rt/start").status_code == 400


def test_ai_start_is_gated_by_explicit_channel_enable(services, monkeypatch):
    from test_blender_rt import synthetic_scene_state
    monkeypatch.setattr(BlenderRT, "scene_state", synthetic_scene_state)
    svc = services(lambda m, t: None)
    pid = svc.storage.create_project("gui", "web", "3d")["id"]
    calls = []

    async def start(**kwargs):
        calls.append(True)
        return {"summary": "connected"}

    monkeypatch.setattr(svc.blender_gui, "start", start)
    ctx = ToolContext(svc, pid, role="modeler")
    ok, _ = asyncio.run(registry.call(ctx, "blender_rt_start", {}, ["blender_rt_start"]))
    assert not ok and not calls
    svc.library.toggle_blender_rt(True, 1)
    ok, _ = asyncio.run(registry.call(ctx, "blender_rt_start", {}, ["blender_rt_start"]))
    assert ok and calls == [True]
