"""Headless Blender runtime. Arguments travel as JSON data — never interpolated into Python code — and
results come back on a tagged stdout line."""
import json
from pathlib import Path

from ..config import find_executable
from ..engines.base import run_process
from ..operations import OperationError

WORKER = Path(__file__).with_name("blender_worker.py").resolve()
CANDIDATES = ["D:/Blender*/blender.exe", "C:/Program Files/Blender Foundation/Blender*/blender.exe",
              "D:/dev/Blender*/blender.exe", "/Applications/Blender.app/Contents/MacOS/Blender"]
TAG = "__RJ__"


class BlenderError(OperationError):
    pass


class Blender:
    def __init__(self, settings, monitor=None):
        self.settings = settings
        self.monitor = monitor

    def executable(self) -> str | None:
        return find_executable(self.settings.get("engines.blender_path", ""), "BLENDER_EXE", ["blender"], CANDIDATES)

    async def call(self, operation: str, timeout: float = 600, **arguments) -> dict:
        if self.monitor is None:
            return await self._call(operation, timeout, **arguments)
        with self.monitor.track("blender", operation, self.settings.section("engines")) as observation:
            result = await self._call(operation, timeout, observation=observation, **arguments)
            observation["usage"] = {"processes": 1}
            return result

    async def _call(self, operation: str, timeout: float = 600, *, observation=None, **arguments) -> dict:
        exe = self.executable()
        if not exe:
            raise BlenderError("未找到 Blender（需要 4.2+），请在设置中填写 blender.exe 路径", error_code="NOT_CONFIGURED")
        payload = json.dumps({"operation": operation, **arguments}, ensure_ascii=True)
        script = f"import runpy, json\nrunpy.run_path({str(WORKER)!r})['main'](json.loads({payload!r}))\n"
        if observation is not None:
            observation["invoked"] = True
        code, log = await run_process([exe, "--background", "--factory-startup", "--disable-autoexec",
                                       "--python-exit-code", "1", "--python-expr", script], timeout=timeout)
        for line in reversed(log.splitlines()):
            if code == 0 and line.startswith(TAG):
                return json.loads(line[len(TAG):])
        tail = "\n".join(line for line in log.splitlines()[-25:] if line.strip())
        raise BlenderError(f"Blender 执行失败（退出码 {code}）：\n{tail}",
                           error_code="TIMEOUT" if code == -1 else "BLENDER_EXECUTION_FAILED")
