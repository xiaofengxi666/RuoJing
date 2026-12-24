import asyncio
import subprocess
import sys
from pathlib import Path

import pytest

from ruojing import sandbox
from ruojing.engines.base import run_process

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows jobs and mandatory integrity labels")
PYTHON = sys._base_executable


@pytest.mark.usefixtures("restricted_child_workspace")
def test_windows_low_integrity_keeps_stdio_and_denies_medium_directory_writes(tmp_path, monkeypatch):
    monkeypatch.delenv("RUOJING_PROCESS_SANDBOX", raising=False)
    (tmp_path / "fixture.txt").write_text("readable")
    code = """
import os, sys
from pathlib import Path

assert Path("fixture.txt").read_text() == "readable"
cache = Path(os.environ["LOCALAPPDATA"]) / "nested"
cache.mkdir(exist_ok=True)
(cache / "sample.txt").write_text(sys.stdin.readline().strip())
try:
    Path("outside.txt").write_text("unexpected")
except PermissionError:
    print("write denied", flush=True)
print(cache / "sample.txt", flush=True)
"""

    async def check():
        process = await sandbox.start_process(
            PYTHON, "-c", code, cwd=tmp_path, restricted="test",
            sandbox_root=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        out, err = await asyncio.wait_for(process.communicate(b"from stdin\n"), 10)
        assert process.returncode == 0, err
        return out.decode().splitlines()

    denied, cache_path = asyncio.run(check())
    assert denied == "write denied"
    assert not (tmp_path / "outside.txt").exists()
    assert next((tmp_path / "process-sandbox").glob("*/nested/sample.txt")).read_text() == "from stdin"
    assert cache_path.endswith("sample.txt")


@pytest.mark.usefixtures("restricted_child_workspace")
def test_windows_preserves_shell_quoting_with_restricted_token(tmp_path, monkeypatch):
    monkeypatch.delenv("RUOJING_PROCESS_SANDBOX", raising=False)
    command = subprocess.list2cmdline([PYTHON, "-c", "print('shell ok')"])
    code, log = asyncio.run(run_process(command, cwd=tmp_path, restricted="test", sandbox_root=tmp_path))
    assert (code, log.strip()) == (0, "shell ok")


@pytest.mark.parametrize("keep_descendants", [False, True])
def test_windows_job_tracks_child_after_launcher_exit(keep_descendants):
    import _winapi

    code = """
import subprocess, sys
descendant = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"],
                              stdout=sys.stdout, stderr=sys.stderr)
print(descendant.pid, flush=True)
sys.stdin.readline()
"""

    async def check():
        process = await sandbox.start_process(
            PYTHON, "-c", code, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            keep_descendants=keep_descendants,
        )
        try:
            line = await asyncio.wait_for(process.stdout.readline(), 10)
            child = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, int(line))
            try:
                process.stdin.write(b"exit\n")
                # The descendant keeps the pipe open until its job closes.
                if keep_descendants:
                    async with asyncio.timeout(10):
                        while process.returncode is None:
                            await asyncio.sleep(0.02)
                    assert _winapi.WaitForSingleObject(child, 0) == _winapi.WAIT_TIMEOUT
                    assert await sandbox.stop_job(process)
                assert await asyncio.wait_for(process.communicate(), 10) == (b"", b"")
                assert process.returncode == 0
                assert _winapi.WaitForSingleObject(child, 0) == _winapi.WAIT_OBJECT_0
                assert not sandbox._owned_job(process).close.alive
            finally:
                _winapi.CloseHandle(child)
        finally:
            await sandbox.kill_tree(process)
            await process.wait()

    asyncio.run(check())


def test_windows_job_kills_worker_when_its_owner_is_terminated():
    import _winapi

    owner_code = """
import subprocess, sys
from ruojing.sandbox import popen

worker = popen([sys._base_executable, "-c", "import time; time.sleep(30)"],
               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(worker.pid, flush=True)
sys.stdin.buffer.read(1)
"""

    async def check():
        owner = await asyncio.create_subprocess_exec(
            sys.executable, "-c", owner_code, cwd=Path(sandbox.__file__).resolve().parents[1],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        )
        try:
            pid = int(await asyncio.wait_for(owner.stdout.readline(), 10))
            worker = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
            try:
                assert _winapi.WaitForSingleObject(worker, 0) == _winapi.WAIT_TIMEOUT
                owner.kill()  # Abrupt Core exit, bypassing Python finalizers.
                await asyncio.wait_for(owner.wait(), 10)
                assert _winapi.WaitForSingleObject(worker, 5000) == _winapi.WAIT_OBJECT_0
            finally:
                _winapi.CloseHandle(worker)
        finally:
            if owner.returncode is None:
                owner.kill()
            await owner.wait()

    asyncio.run(check())


def test_windows_job_limits_total_processes_and_committed_memory(monkeypatch):
    job = sandbox.win.Job
    monkeypatch.setattr(sandbox.win, "Job", lambda: job(memory_limit_mb=128, process_limit=1))
    fixture = """
import subprocess, sys
try:
    subprocess.run([sys.executable, "-c", "pass"])
except OSError as error:
    print(f"child denied: {error.winerror}")
try:
    bytearray(256 * 2**20)
except MemoryError:
    print("allocation denied")
"""
    code, log = asyncio.run(run_process([PYTHON, "-c", fixture]))
    assert code == 0 and log.splitlines() == ["child denied: 1816", "allocation denied"]


def test_windows_reports_low_integrity_fallback(tmp_path, monkeypatch, caplog):
    monkeypatch.delenv("RUOJING_PROCESS_SANDBOX", raising=False)
    start = sandbox.win.start

    async def no_token(*args, low_integrity=False, **options):
        if low_integrity:
            raise sandbox.win.LowIntegrityUnavailable("fixture")
        return await start(*args, **options)

    monkeypatch.setattr(sandbox.win, "start", no_token)
    code, log = asyncio.run(run_process([PYTHON, "-c", "print('job ok')"], restricted="test", sandbox_root=tmp_path))
    assert code == 0 and log.strip() == "job ok"
    assert "本次使用 Windows Job Object" in caplog.text
