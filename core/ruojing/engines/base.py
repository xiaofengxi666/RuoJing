"""Engine adapters turn a folder of text files into something that can be checked, run and exported.

The experts only ever write files; validation and builds go through the adapter so every engine reports
problems the same way (a log plus ok/failed) and the QA loop can work engine-agnostically."""
import asyncio
import concurrent.futures
import os
import re
import signal
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

from ..operations import OperationError
from ..process_env import child_environment
from .capabilities import export_targets, verification_label


def merge_diagnostics(*groups: list[dict]) -> list[dict]:
    import json
    unique = {}
    for group in groups:
        for diagnostic in group:
            unique.setdefault(json.dumps(diagnostic, sort_keys=True, ensure_ascii=False), diagnostic)
    return list(unique.values())


def format_diagnostic(diagnostic: dict) -> str:
    d = diagnostic
    pos = f"{d.get('file', '')}:{d.get('line', 0)}:{d.get('col', 0)}" if d.get("file") else ""
    hint = f"（提示：{d['hint']}）" if d.get("hint") else ""
    mark = "错误" if d.get("severity") == "error" else "警告"
    return f"{pos} [{d.get('code', 'RJD')}] {mark}：{d.get('message', '')}{hint}".lstrip(": ")


@dataclass
class BuildResult:
    ok: bool
    action: str
    log: str = ""
    artifacts: list[str] = field(default_factory=list)
    url: str | None = None
    target: str | None = None
    error_code: str | None = None
    usage: dict = field(default_factory=dict)
    details: dict = field(default_factory=dict)
    diagnostics: list[dict] = field(default_factory=list)

    def public(self) -> dict:
        return asdict(self)

    def for_model(self, limit: int = 6000) -> str:
        head = f"{'通过' if self.ok else '失败'}（{self.action}）"
        if self.url:
            head += f"\n预览地址：{self.url}"
        if self.artifacts:
            head += "\n产物：" + ", ".join(self.artifacts)
        if self.details.get("verification"):
            head += "\n验证范围：" + verification_label(self.details["verification"])
        if self.diagnostics:
            head += "\n编译诊断：\n" + "\n".join(format_diagnostic(d) for d in self.diagnostics[:40])
        log = self.log if len(self.log) <= limit else "…" + self.log[-limit:]
        return head + ("\n日志：\n" + log if log else "")


class EngineUnavailable(OperationError):
    def __init__(self, message):
        super().__init__(message, error_code="NOT_CONFIGURED")


async def run_process(args: list[str] | str, cwd: Path | None = None, timeout: float = 600,
                      env: dict | None = None, input: bytes | None = None) -> tuple[int, str]:
    """Run a child process, merging stdout/stderr; kill the whole tree on timeout or cancellation."""
    if sys.platform == "win32" and isinstance(asyncio.get_running_loop(), asyncio.SelectorEventLoop):
        # Uvicorn's Windows reload loop cannot spawn processes. Keep its policy for the web
        # server and create a private I/O completion port in a worker for this invocation.
        cancel = concurrent.futures.Future()

        def worker():
            with asyncio.Runner(loop_factory=asyncio.ProactorEventLoop) as runner:
                return runner.run(_run_process(args, cwd, timeout, env, input, cancel))

        job = asyncio.create_task(asyncio.to_thread(worker))
        try:
            return await asyncio.shield(job)
        except asyncio.CancelledError:
            cancel.cancel()
            # Keep the project lease until the worker has killed and reaped the child.
            # Repeated cancellation of the caller must not interrupt worker cleanup.
            while not job.done():
                try:
                    await asyncio.shield(job)
                except asyncio.CancelledError:
                    continue
            raise
    return await _run_process(args, cwd, timeout, env, input)


async def _run_process(args, cwd, timeout, env, input, cancel=None):
    if cancel is not None and cancel.cancelled():
        raise asyncio.CancelledError
    kwargs = {}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    # 字符串按原样交给系统 Shell：Windows 上列表参数会被重新转义，命令里的双引号到 cmd.exe 就坏了。
    spawn, args = (asyncio.create_subprocess_shell, [args]) if isinstance(args, str) else (asyncio.create_subprocess_exec, args)
    process = await spawn(
        *args, cwd=str(cwd) if cwd else None, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        stdin=asyncio.subprocess.PIPE if input is not None else asyncio.subprocess.DEVNULL,
        # env 中值为 None 的键会从子进程环境里移除（例如 ELECTRON_RUN_AS_NODE 会让 Electron 应用退化成 Node）
        env=child_environment(env), **kwargs)
    # Deliver even an early cross-thread cancellation after the PID is available.
    if cancel is not None:
        task = asyncio.current_task()
        cancellation = asyncio.wrap_future(cancel)

        def cancel_process(_):
            task.cancel()

        cancellation.add_done_callback(cancel_process)
    try:
        out, _ = await asyncio.wait_for(process.communicate(input), timeout)
        return process.returncode, out.decode("utf-8", "replace")
    except (asyncio.TimeoutError, asyncio.CancelledError) as error:
        _kill_tree(process.pid)
        await process.wait()
        if isinstance(error, asyncio.CancelledError):
            raise
        return -1, f"进程超时（{timeout:.0f} 秒）已终止"
    finally:
        if cancel is not None:
            cancellation.remove_done_callback(cancel_process)
            cancellation.cancel()


def _kill_tree(pid: int) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, env=child_environment())
        else:
            os.killpg(pid, signal.SIGKILL)
    except (OSError, ProcessLookupError):
        pass


class Engine:
    id = "base"
    name = "Engine"
    dimensions = ("2d", "3d")
    asset_root = "assets"          # where import_asset copies files, relative to the game dir
    guide_file = ""                # prompt guide in engines/guides/

    def __init__(self, settings):
        self.settings = settings

    def executable(self) -> str | None:
        return None

    def availability(self) -> tuple[bool, str]:
        exe = self.executable()
        return (True, exe) if exe else (False, "未找到可执行文件，请在设置中配置路径")

    def public(self) -> dict:
        available, detail = self.availability()
        return dict(id=self.id, name=self.name, dimensions=list(self.dimensions), available=available, detail=detail,
                    export_targets=export_targets(self.id))

    def guide(self, dimension: str) -> str:
        path = Path(__file__).with_name("guides") / self.guide_file
        text = path.read_text("utf-8") if self.guide_file and path.is_file() else ""
        return text.replace("{dimension}", dimension.upper())

    def scaffold(self, game_dir: Path, project: dict) -> None:
        """Write a minimal runnable project when the folder is empty."""

    def asset_reference(self, relative: str) -> str:
        return relative

    def preview_path(self, game_dir: Path) -> str | None:
        """Path relative to the game dir that the in-app player should load, if any."""
        return None

    def map_locations(self, game_dir: Path, text: str) -> str:
        """Rewrite generated-file locations in a log back to author sources (DSL source maps).
        Default is identity: engines without source maps return the text unchanged."""
        return text

    async def validate(self, game_dir: Path) -> BuildResult:
        raise NotImplementedError

    async def run(self, game_dir: Path, seconds: float = 8) -> BuildResult:
        return BuildResult(False, "run", f"{self.name} 暂未实现自动运行冒烟测试；静态校验或编译通过不能证明游戏已运行。",
                           error_code="UNSUPPORTED_OPERATION")

    async def export(self, game_dir: Path, target: str | None = None) -> BuildResult:
        raise NotImplementedError

    def lookup_api(self, query: str) -> str:
        return "此引擎暂未提供本地 API 文档检索。"


ERROR_LINE = re.compile(r"(SCRIPT ERROR|Parse Error|ERROR:|error CS\d+|Error:|FATAL)", re.I)


def error_lines(log: str, limit: int = 60) -> list[str]:
    lines = [line for line in log.splitlines() if ERROR_LINE.search(line)]
    return lines[:limit]


def write_if_missing(path: Path, content: str) -> None:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, "utf-8", newline="\n")
