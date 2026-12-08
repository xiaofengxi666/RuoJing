import asyncio
import os
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

from ruojing.modeling import blender_backend as bridge
from ruojing.modeling.blender_rt import BlenderRT, BlenderRTError

HEALTHY = {"ok": True, "provenance": {"pluginVersion": "0.9.6"}}


def client(state):
    def handle(request):
        value = state()
        if value is None:
            raise httpx.ConnectError("refused")
        return httpx.Response(200, json=value)
    return BlenderRT("http://127.0.0.1:19877", transport=httpx.MockTransport(handle))


@pytest.fixture
def manager(tmp_path, monkeypatch):
    plugin = tmp_path / "安装版 程序" / "dsh-blender-plugin"
    plugin.mkdir(parents=True)
    (plugin / "start-server.mjs").write_text("", encoding="utf-8")
    monkeypatch.setenv("RUOJING_BLENDER_PLUGIN", str(plugin))
    monkeypatch.setattr(bridge, "_node", lambda plugin: "node.exe")
    monkeypatch.setattr(bridge, "_listening", lambda port: False)
    process = Mock(pid=12345)
    process.poll.return_value = None
    spawn = Mock(return_value=process)
    monkeypatch.setattr(bridge, "popen", spawn)
    backend = bridge.BlenderBackend(tmp_path / "home")
    yield backend, spawn, plugin
    backend.close()


def test_existing_backend_is_reused_and_not_stopped(manager):
    backend, spawn, _ = manager
    asyncio.run(backend.ensure_running(client(lambda: HEALTHY)))
    backend.close()
    spawn.assert_not_called()
    spawn.return_value.terminate.assert_not_called()


def test_concurrent_recovery_starts_one_owned_backend(manager, monkeypatch):
    backend, spawn, plugin = manager
    monkeypatch.setenv("RUOJING_AUTH_TOKEN", "never-inherit")
    rt = client(lambda: HEALTHY if spawn.called else None)

    async def run():
        await asyncio.gather(backend.ensure_running(rt), backend.ensure_running(rt))

    asyncio.run(run())
    spawn.assert_called_once()
    assert spawn.call_args.args[0] == ["node.exe", "start-server.mjs", "--port", "19877"]
    assert spawn.call_args.kwargs["cwd"] == plugin
    assert "RUOJING_AUTH_TOKEN" not in spawn.call_args.kwargs["env"]
    assert spawn.call_args.kwargs["env"]["DSH_BLENDER_HTTP_PORT"] == "19877"
    backend.close()
    spawn.return_value.terminate.assert_called_once()


def test_occupied_unrelated_or_unresponsive_port_is_not_touched(manager, monkeypatch):
    backend, spawn, _ = manager
    monkeypatch.setattr(bridge, "_listening", lambda port: True)
    with pytest.raises(BlenderRTError, match="端口 19877"):
        asyncio.run(backend.ensure_running(client(lambda: {"ok": True})))
    spawn.assert_not_called()


def test_missing_launcher_is_explained_without_spawning(manager):
    backend, spawn, plugin = manager
    (plugin / "start-server.mjs").unlink()
    with pytest.raises(BlenderRTError, match="缺少.*启动器"):
        asyncio.run(backend.ensure_running(client(lambda: None)))
    spawn.assert_not_called()


def test_early_exit_reports_its_log_and_allows_retry(manager):
    backend, spawn, _ = manager

    def failed(*args, **kwargs):
        kwargs["stdout"].write(b"Error: EISDIR, lstat 'C:'\n")
        spawn.return_value.poll.return_value = 1
        return spawn.return_value

    spawn.side_effect = failed
    with pytest.raises(BlenderRTError, match="EISDIR"):
        asyncio.run(backend.ensure_running(client(lambda: None)))
    assert backend._child is None
    spawn.side_effect = None
    spawn.return_value.poll.return_value = None
    asyncio.run(backend.ensure_running(client(lambda: HEALTHY if spawn.call_count == 2 else None)))
    assert spawn.call_count == 2


def test_startup_timeout_cleans_up_owned_process(manager):
    backend, spawn, _ = manager
    with pytest.raises(BlenderRTError, match="启动超时"):
        asyncio.run(backend.ensure_running(client(lambda: None), timeout=0.01))
    assert backend._child is None
    spawn.return_value.terminate.assert_called_once()


def test_cancelled_recovery_cleans_up_owned_process(manager):
    backend, spawn, _ = manager

    async def run():
        task = asyncio.create_task(backend.ensure_running(client(lambda: None)))
        async with asyncio.timeout(10):
            while not spawn.called:
                await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    spawn.return_value.terminate.assert_called_once()
    assert backend._child is None


def test_spawn_error_is_actionable(manager):
    backend, spawn, _ = manager
    spawn.side_effect = OSError("access denied")
    with pytest.raises(BlenderRTError, match="无法启动 Blender 后端"):
        asyncio.run(backend.ensure_running(client(lambda: None)))


def test_packaged_node_is_preferred_to_path(tmp_path, monkeypatch):
    plugin = tmp_path / "dsh-blender-plugin"
    node = tmp_path / "node" / ("node.exe" if os.name == "nt" else "node")
    node.parent.mkdir()
    node.touch()
    monkeypatch.delenv("RUOJING_NODE", raising=False)
    monkeypatch.setattr(bridge.shutil, "which", lambda name: "unrelated-node")
    assert bridge._node(plugin) == str(node)


@pytest.mark.skipif(os.name != "nt", reason="Windows verbatim paths")
def test_verbatim_install_paths_are_normalized(manager, monkeypatch):
    _, _, plugin = manager
    monkeypatch.setenv("RUOJING_BLENDER_PLUGIN", "\\\\?\\" + str(plugin))
    assert bridge.plugin_directory() == plugin
    assert str(bridge.ordinary_path(Path(r"\\?\UNC\server\share\若境"))) == r"\\server\share\若境"
