"""Local developer tools share detection, source files and structured execution results.

These adapters execute on the backend's host. A cloud backend cannot inspect a browser
visitor's computer. Opening an IDE is a separate operation from runtime verification.
"""
import asyncio
import json
import subprocess
import sys
import uuid
from pathlib import Path

from ..storage import safe_join, write_archive
from ..operations import error_code
from ..process_env import child_environment
from ..sandbox import kill_tree, start_process
from .base import BuildResult, Engine, write_if_missing


def command(executable: str, *args: str) -> list[str]:
    """Windows vendor CLIs are often batch files. Never interpolate untrusted shell syntax."""
    values = [str(executable), *map(str, args)]
    if sys.platform == "win32" and Path(executable).suffix.lower() in {".bat", ".cmd"}:
        if any(any(c in value for c in '\r\n"%!?&|^<>') for value in values):
            raise ValueError("Windows 批处理工具路径和参数不能含引号、换行或 shell 控制字符；请更换工程或工具路径。")
        # CreateProcess handles .bat/.cmd through the Windows command processor.
        # Keep argv as a list: prequoting a /c string double-escapes quotes in Python.
    return values


def component(name: str, path: str | None, help: str, url: str = "") -> dict:
    return dict(name=name, configured=bool(path), path=path, help=help, download_url=url)


def read_object(path: Path) -> dict:
    value = json.loads(path.read_text("utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path.name} 必须是 JSON 对象")
    return value


def write_sources(root: Path, files: dict[str, str]) -> None:
    for relative, content in files.items():
        write_if_missing(safe_join(root, relative), content)


def output_path(root: Path, label: str, suffix: str) -> Path:
    path = safe_join(root, f"build/ruojing/{label}-{uuid.uuid4().hex}{suffix}")
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


async def capture(args: list[str], destination: Path, *, timeout: float = 30, detach: bool = False) -> tuple[int, str]:
    """Capture binary screenshots without text decoding; cancellation kills the child tree."""
    options = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP} \
        if sys.platform == "win32" else {"start_new_session": True}
    process = await start_process(*args, detach=detach, stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE, stdin=asyncio.subprocess.DEVNULL, env=child_environment(), **options)
    try:
        data, error = await asyncio.wait_for(process.communicate(), timeout)
        if process.returncode == 0:
            destination.write_bytes(data)
        return process.returncode, error.decode("utf-8", "replace")
    except (TimeoutError, asyncio.CancelledError):
        await kill_tree(process)
        await process.wait()
        raise


class LocalToolchain(Engine):
    dimensions = ("2d",)

    def environment(self) -> dict:
        raise NotImplementedError

    async def execute(self, action: str, game_dir: Path, target: str | None = None) -> BuildResult:
        """One dispatch boundary for UI and expert tools; cancellation still propagates."""
        try:
            return await self.export(game_dir, target) if action == "export" else await getattr(self, action)(game_dir)
        except (OSError, ValueError) as error:
            return BuildResult(False, action, str(error), target=target, error_code=error_code(error))

    def availability(self) -> tuple[bool, str]:
        env = self.environment()
        ready = env["ready"]["build"]
        return ready, ("构建工具已找到；版本、登录和运行状态需执行检查" if ready else
                       "环境未齐备；可先生成工程，再在设置中补齐工具")

    def public(self) -> dict:
        return {**super().public(), "environment": self.environment(),
                "operations": {name: True for name in ("detect", "open", "validate", "run", "export")}}

    async def detect(self, game_dir: Path) -> BuildResult:
        env = self.environment()
        lines = [f"{item['name']}：{item['path'] or item['help']}" for item in env["components"].values()]
        return BuildResult(True, "detect", "\n".join(lines), details={"environment": env,
                           "verification": "environment_detected"})

    async def open(self, game_dir: Path) -> BuildResult:
        raise NotImplementedError

    def source_export(self, game_dir: Path, *, source_subtree: Path | None = None) -> BuildResult:
        path = output_path(game_dir, "source", ".zip")
        write_archive(game_dir, path, exclude=("local.properties", "project.private.config.json", ".jks", ".keystore"),
                      source_subtree=source_subtree)
        return BuildResult(True, "export", "已打包工程源码，可用对应开发工具打开；尚未证明编译或运行通过。",
            [path.relative_to(game_dir).as_posix()], target="source", details={"verification": "source_exported"})

    @staticmethod
    def missing(action: str, message: str) -> BuildResult:
        return BuildResult(False, action, message, error_code="NOT_CONFIGURED")

    @staticmethod
    def failed(action: str, code: int, log: str, **kwargs) -> BuildResult:
        return BuildResult(False, action, log, error_code="TIMEOUT" if code == -1 else "EXECUTION_FAILED", **kwargs)
