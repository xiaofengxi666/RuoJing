"""On-demand recovery of the bundled HTTP bridge for desktop and standalone core."""
import atexit
import asyncio
import os
from pathlib import Path
import shutil
import socket
import subprocess
from urllib.parse import urlsplit

from ..process_env import child_environment
from ..sandbox import close_job, popen
from .blender_rt import BlenderRT, BlenderRTError


def ordinary_path(path: Path) -> Path:
    text = str(path)
    if os.name == "nt":
        if text.startswith("\\\\?\\UNC\\"):
            return Path("\\\\" + text[8:])
        if text.startswith("\\\\?\\") and len(text) > 6 and text[5] == ":":
            return Path(text[4:])
    return path


def plugin_directory() -> Path:
    configured = os.environ.get("RUOJING_BLENDER_PLUGIN", "").strip()
    if configured:
        return ordinary_path(Path(configured)).resolve()
    root = Path(__file__).resolve().parents[3]
    packaged = root / "dsh-blender-plugin"
    return packaged if packaged.is_dir() else root / "integrations/dsh-blender-plugin"


def _node(plugin: Path) -> str:
    explicit = os.environ.get("RUOJING_NODE", "").strip()
    name = "node.exe" if os.name == "nt" else "node"
    candidates = [plugin.parent / "node" / name, plugin.parent.parent / "desktop/.stage/node" / name]
    if explicit:
        return str(ordinary_path(Path(explicit)))
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise BlenderRTError("未找到 Blender 后端所需的 Node.js 20+，请修复安装包或设置 RUOJING_NODE")


def _port(rt: BlenderRT) -> int:
    target = urlsplit(rt.base_url)
    try:
        port = target.port
    except ValueError:
        port = None
    if target.scheme != "http" or target.hostname != "127.0.0.1" or not port or target.path not in ("", "/"):
        raise BlenderRTError("只允许自动启动本机 127.0.0.1 的 Blender 实时后端")
    return port


def _listening(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


class BlenderBackend:
    def __init__(self, home: Path):
        self.home = home
        self._lock = asyncio.Lock()
        self._child: subprocess.Popen | None = None
        self._log: Path | None = None
        self._registered = False

    async def _healthy(self, rt: BlenderRT) -> bool:
        try:
            response = await rt._request("GET", "/health", timeout=1)
            data = response.json()
            return (response.status_code == 200 and isinstance(data, dict) and data.get("ok") is True
                    and isinstance(data.get("provenance"), dict) and bool(data["provenance"].get("pluginVersion")))
        except (BlenderRTError, ValueError):
            return False

    async def ensure_running(self, rt: BlenderRT, *, timeout: float = 12) -> None:
        async with self._lock:
            port = _port(rt)
            if await self._healthy(rt):
                return  # Borrowed backend: never adopt or shut it down.
            if await asyncio.to_thread(_listening, port):
                raise BlenderRTError(f"端口 {port} 已有服务监听但不是健康的 Blender 后端；请查看后端日志或调整 DSH_BLENDER_HTTP_PORT")
            if self._child is not None and self._child.poll() is None:
                raise BlenderRTError(f"Blender 后端进程仍在运行但没有响应。日志：{self._log}")
            plugin = plugin_directory()
            if not (plugin / "start-server.mjs").is_file():
                raise BlenderRTError(f"缺少 Blender 后端启动器：{plugin / 'start-server.mjs'}，请修复安装包")
            node = _node(plugin)
            work = ordinary_path(self.home / "blender-rt").resolve()
            self._log = work / "backend.log"
            try:
                work.mkdir(parents=True, exist_ok=True)
                env = child_environment()
                env.pop("RUOJING_AUTH_TOKEN", None)
                env["DSH_BLENDER_HTTP_PORT"] = str(port)
                if not env.get("DSH_BLENDER_WORKDIR", "").strip():
                    env["DSH_BLENDER_WORKDIR"] = str(work)
                options = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
                with self._log.open("ab") as log:
                    # A relative entrypoint also works with old shells that pass a
                    # verbatim Windows resource directory through the environment.
                    self._child = popen([node, "start-server.mjs", "--port", str(port)],
                        cwd=ordinary_path(plugin), env=env, stdin=subprocess.DEVNULL,
                        stdout=log, stderr=subprocess.STDOUT, **options)
            except OSError as error:
                raise BlenderRTError(f"无法启动 Blender 后端：{error}。日志：{self._log}") from None
            if not self._registered:
                atexit.register(self.close)
                self._registered = True
            deadline = asyncio.get_running_loop().time() + timeout
            try:
                while asyncio.get_running_loop().time() < deadline:
                    code = self._child.poll()
                    if code is not None:
                        raise BlenderRTError(f"Blender 后端启动后退出（代码 {code}）。{self._failure_detail()}")
                    if await self._healthy(rt):
                        return
                    await asyncio.sleep(0.2)
                raise BlenderRTError(f"Blender 后端启动超时。{self._failure_detail()}")
            except BaseException:
                self.close()  # Only the process we just created; GUI is independent.
                raise

    def _failure_detail(self) -> str:
        try:
            with self._log.open("rb") as log:
                log.seek(0, 2)
                log.seek(max(0, log.tell() - 1500))
                tail = log.read().decode("utf-8", errors="replace").strip()
        except OSError:
            tail = ""
        return f"日志：{self._log}" + (f"\n{tail}" if tail else "")

    def close(self) -> None:
        child, self._child = self._child, None
        if child is None:
            return
        if close_job(child):
            child.wait(timeout=3)
        elif child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=3)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=3)
