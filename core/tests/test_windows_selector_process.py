import asyncio
import ctypes
import json
import sys

import pytest

from ruojing.engines.base import run_process


pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows selector subprocess support")


def test_selector_runs_commands_with_input_and_environment(tmp_path):
    async def scenario():
        command = [sys.executable, "-c", "import os,sys; print(os.getenv('RJ_LABEL'),sys.stdin.read());sys.exit(7)"]
        assert await run_process(command, tmp_path, env={"RJ_LABEL": "native"}, input=b"input") == (7, "native input\r\n")
        code, output = await run_process("echo via-shell", tmp_path)
        assert code == 0 and output.strip() == "via-shell"

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(scenario())


@pytest.mark.parametrize("cancel", [True, False])
def test_selector_reaps_children_before_returning(tmp_path, cancel):
    def alive(pid):
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x100000, False, pid)
        if not handle:
            return False
        try:
            return kernel.WaitForSingleObject(handle, 0) == 258
        finally:
            kernel.CloseHandle(handle)

    # Child and grandchild both remain running until run_process kills the process tree.
    script = (
        "import json,os,subprocess,sys,time; from pathlib import Path; "
        "p=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']);"
        "Path('pids.tmp').write_text(json.dumps([os.getpid(),p.pid]));"
        "os.replace('pids.tmp','pids.json'); time.sleep(60)"
    )

    async def scenario():
        job = asyncio.create_task(run_process([sys.executable, "-c", script], tmp_path, timeout=3))
        async with asyncio.timeout(8):
            pid_file = tmp_path / "pids.json"
            while True:
                try:
                    pids = json.loads(pid_file.read_text())
                    break
                except (FileNotFoundError, PermissionError):
                    # Windows can expose the new name before the rename handle closes.
                    await asyncio.sleep(0.01)
            assert all(map(alive, pids))
            if cancel:
                job.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await job
            else:
                code, output = await job
                assert code == -1 and "超时" in output
            assert not any(map(alive, pids))

    with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
        runner.run(scenario())
