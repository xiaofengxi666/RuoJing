import os
import subprocess
import sys
import time

import pytest

from conftest import TEST_AUTH_TOKEN, creator_client


CORE_PROCESS = """
import os
import sys
from pathlib import Path
from fastapi.testclient import TestClient
from ruojing.app import app

with TestClient(app, base_url="http://127.0.0.1") as client:
    assert client.get("/api/health").json()["ok"]
    Path(sys.argv[1]).touch()
    if sys.stdin.readline().strip() == "crash":
        os._exit(23)
"""


def test_core_profile_ownership_across_process_exit_and_crash(tmp_path, monkeypatch):
    holder, ready = tmp_path / "owner", tmp_path / "ready"
    env = {**os.environ, "RUOJING_HOME": str(holder), "RUOJING_AUTH_TOKEN": TEST_AUTH_TOKEN}
    for crash in (False, True):
        process = subprocess.Popen([sys.executable, "-c", CORE_PROCESS, str(ready)], stdin=subprocess.PIPE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
        try:
            deadline = time.monotonic() + 30
            while not ready.exists() and process.poll() is None and time.monotonic() < deadline:
                time.sleep(.05)
            assert ready.exists(), process.stderr.read() if process.poll() is not None else "Core did not start"
            monkeypatch.setenv("RUOJING_HOME", str(holder))
            with pytest.raises(RuntimeError, match="数据目录已由另一个"):
                with creator_client(monkeypatch):
                    pytest.fail("duplicate Core served requests")
            monkeypatch.setenv("RUOJING_HOME", str(tmp_path / "other"))
            with creator_client(monkeypatch) as client:
                assert client.get("/api/health").json()["ok"]
            _, error = process.communicate(input=b"crash\n" if crash else b"stop\n", timeout=30)
            assert process.returncode == (23 if crash else 0), error
        finally:
            if process.poll() is None:
                process.kill()
                process.communicate(timeout=10)
        monkeypatch.setenv("RUOJING_HOME", str(holder))
        with creator_client(monkeypatch) as client:
            assert client.get("/api/health").json()["ok"]
        ready.unlink()


def test_startup_failure_releases_lease(tmp_path, monkeypatch):
    from ruojing.services import Services

    monkeypatch.setenv("RUOJING_HOME", str(tmp_path))
    with monkeypatch.context() as patch:
        def fail():
            raise RuntimeError("fixture startup failure")
        patch.setattr(Services, "create", fail)
        with pytest.raises(RuntimeError, match="fixture startup failure"):
            with creator_client(patch):
                pass
    with creator_client(monkeypatch) as client:
        assert client.get("/api/health").json()["ok"]
