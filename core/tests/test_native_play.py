from unittest.mock import Mock

import pytest

from conftest import creator_client
from ruojing import native_play
from ruojing.runtime.rollout import RunLease


def package(root, archive="Build/Windows", binary="Arena.exe"):
    game = root / archive / "Arena"
    executable = game / "Binaries/Win64" / binary
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"fixture")
    pak = game / "Content/Paks/Arena-Windows.pak"
    pak.parent.mkdir(parents=True)
    pak.write_bytes(b"fixture")
    return executable, pak


def test_native_play_api_uses_staged_game_and_reuses_live_process(tmp_path, monkeypatch):
    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with creator_client(monkeypatch) as http:
        store = http.app.state.services.storage
        project = store.create_project("试玩", "unreal", "3d")
        pid = project["id"]
        root = store.game_dir(pid)
        (root / "Arena.uproject").write_text("{}")
        executable, pak = package(root)
        url = f"/api/projects/{pid}/native-play"
        first = Mock(pid=123, poll=Mock(return_value=None))
        second = Mock(pid=234, poll=Mock(return_value=None))
        spawn = Mock(side_effect=[first, second, OSError("failed to start")])
        monkeypatch.setattr(native_play.platform, "system", lambda: "Windows")
        monkeypatch.setattr(native_play.subprocess, "Popen", spawn)
        monkeypatch.setenv("MODEL_API_TOKEN", "fixture")
        assert http.get(url).json() == {"available": True, "reason": ""}
        assert http.post(url, headers={"Authorization": ""}).status_code == 401
        lease = RunLease(store.project_dir(pid) / "runtime/project")
        try:
            assert http.post(url).status_code == 409
        finally:
            lease.close()
        spawn.assert_not_called()
        assert http.post(url).json() == {"ok": True, "already_running": False, "pid": 123}
        assert http.post(url).json() == {"ok": True, "already_running": True, "pid": 123}
        assert spawn.call_count == 1
        assert spawn.call_args.args == ([str(executable)],)
        assert spawn.call_args.kwargs["cwd"] == executable.parent
        assert "MODEL_API_TOKEN" not in spawn.call_args.kwargs["env"]
        first.poll.return_value = 0
        assert http.post(url).json()["pid"] == 234
        second.poll.return_value = 0
        assert "启动 Windows 游戏失败" in http.post(url).json()["detail"]
        pak.unlink()
        assert not http.get(url).json()["available"]
        assert http.post(url).status_code == 409
        assert spawn.call_count == 3
        monkeypatch.setattr(native_play.platform, "system", lambda: "Linux")
        assert "Windows 电脑" in http.get(url).json()["reason"]
        assert http.get("/api/projects/prj_missing/native-play").status_code == 404


def test_archive_platform_subdirectory_and_shipping_target(tmp_path):
    (tmp_path / "Arena.uproject").write_text("{}")
    executable, _ = package(tmp_path, "Build/Windows/Windows", "Arena-Win64-Shipping.exe")
    assert native_play._packaged_game(tmp_path) == executable


def test_unrelated_and_unstaged_executables_are_ignored(tmp_path):
    (tmp_path / "Arena.uproject").write_text("{}")
    package(tmp_path, binary="CrashReportClient.exe")
    (tmp_path / "Binaries/Win64").mkdir(parents=True)
    (tmp_path / "Binaries/Win64/Arena.exe").touch()
    with pytest.raises(ValueError, match="Windows 游戏包"):
        native_play._packaged_game(tmp_path)
