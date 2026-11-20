"""Launch a dedicated Blender GUI, with the bundled bridge loaded for this session.

The GUI deliberately outlives the creator service. Never terminate it on timeout,
cancellation or app exit: it may already contain the user's unsaved work.
"""
import asyncio
from collections.abc import Callable
from contextlib import AbstractContextManager, AsyncExitStack
import json
import os
from pathlib import Path
import subprocess
import uuid

from ..process_env import child_environment
from .blender import Blender
from .blender_backend import BlenderBackend, ordinary_path, plugin_directory
from .blender_rt import BlenderBackendUnavailable, BlenderRT, BlenderRTError

BOOTSTRAP = Path(__file__).with_name("blender_gui_bootstrap.py").resolve()


def bundled_addon() -> Path:
    plugin = plugin_directory()
    addon = plugin / "addon/dsh_blender_bridge.py"
    if not addon.is_file():
        raise BlenderRTError(f"未找到内置 Blender addon：{addon}。请重新安装完整应用")
    return addon.resolve()


def _local_port(diagnostic: dict) -> int:
    address = str((diagnostic.get("config") or {}).get("addon", ""))
    host, _, port = address.rpartition(":")
    if host not in {"127.0.0.1", "localhost"} or not port.isdecimal() or not 1024 <= int(port) <= 65535:
        raise BlenderRTError(f"自动启动需要本机 addon 地址（当前：{address or '未知'}），请检查后端配置")
    return int(port)


def _result(diagnostic: dict, *, launched: bool, pid: int | None = None) -> dict:
    addon = diagnostic["addon"]
    return {"summary": "Blender 已启动并连接" if launched else "已连接现有 Blender",
            "protocol": addon.get("protocol_label") or addon.get("protocol"), "ping_ms": addon.get("ping_ms"),
            "launched": launched, "pid": pid}


def _ready(diagnostic: dict) -> bool:
    return bool(diagnostic.get("ok") and (diagnostic.get("addon") or {}).get("kind") == "ok")


class BlenderGUI:
    def __init__(self, settings):
        self.settings = settings
        self.backend = BlenderBackend(settings.path.parent)
        self._lock = asyncio.Lock()
        self._child: subprocess.Popen | None = None
        self._status: Path | None = None
        self._log: Path | None = None
        self._port: int | None = None

    async def start(self, *, timeout: float = 90, client: BlenderRT | None = None,
                    launch_scope: Callable[[], AbstractContextManager] | None = None) -> dict:
        # UI and agent requests share this manager, including after settings reload.
        async with self._lock, AsyncExitStack() as scopes:
            rt = client or BlenderRT()
            try:
                diagnostic = await rt.diagnostics(timeout=10)
            except BlenderBackendUnavailable:
                # The explicit button/AI action owns recovery. A read-only test
                # or an unresponsive/busy existing service must never spawn one.
                await self.backend.ensure_running(rt)
                diagnostic = await rt.diagnostics(timeout=10)
            if _ready(diagnostic):
                return _result(diagnostic, launched=False)
            addon = diagnostic.get("addon") or {}
            if addon.get("kind") != "blender-unreachable" or addon.get("tcp"):
                raise BlenderRTError("已有 Blender 通道正在忙或异常，未另开窗口：" +
                                     str(addon.get("summary") or addon.get("kind") or diagnostic.get("error")))
            port = _local_port(diagnostic)
            launched = False
            if self._child is not None and self._child.poll() is None:
                if port != self._port:
                    raise BlenderRTError("后端端口已改变，请先关闭上次由若境打开的 Blender 窗口再重试")
            else:
                # The caller can invalidate source evidence before a new process
                # exists, and keep an interrupted launch observable as uncertain.
                if launch_scope is not None:
                    scopes.enter_context(launch_scope())
                self._spawn(port)
                launched = True
            # Keep the process handle even on failure so a retry cannot open duplicates.
            deadline = asyncio.get_running_loop().time() + timeout
            detail = "addon 尚未连接"
            while asyncio.get_running_loop().time() < deadline:
                boot = self._boot_status()
                if boot.get("error"):
                    raise BlenderRTError(f"Blender addon 加载失败：{boot['error']}。日志：{self._log}。"
                                         "修复后关闭本次打开的 Blender 窗口再重试")
                code = self._child.poll()
                if code is not None:
                    raise BlenderRTError(f"Blender 启动后退出（代码 {code}）。日志：{self._log}")
                remaining = deadline - asyncio.get_running_loop().time()
                try:
                    async with asyncio.timeout(max(0.01, min(5, remaining))):
                        diagnostic = await rt.diagnostics(timeout=max(0.01, min(5, remaining)))
                    if _ready(diagnostic):
                        return _result(diagnostic, launched=launched, pid=self._child.pid)
                    detail = str((diagnostic.get("addon") or {}).get("summary") or "addon 尚未连接")
                except (BlenderRTError, TimeoutError) as error:
                    detail = str(error) or "等待 Blender 响应"
                await asyncio.sleep(min(0.5, max(0, deadline - asyncio.get_running_loop().time())))
            raise BlenderRTError(f"Blender 窗口已启动，但连接等待超时：{detail}。"
                                 f"窗口保持打开，再次点击会继续检测。日志：{self._log}")

    def _spawn(self, port: int) -> None:
        exe = Blender(self.settings).executable()
        if not exe:
            raise BlenderRTError("未找到 Blender，请在「设置 → 引擎路径」填写 Blender 可执行文件路径")
        addon = bundled_addon()
        try:
            run_dir = self.settings.path.parent / "blender-rt/gui" / uuid.uuid4().hex
            run_dir.mkdir(parents=True)
            self._status = run_dir / "status.json"
            self._log = run_dir / "blender.log"
            config = json.dumps({"addon": str(addon), "port": port, "status": str(self._status)}, ensure_ascii=True)
            env = child_environment()
            for key in ("RUOJING_AUTH_TOKEN", "PYTHONPATH", "PYTHONHOME", "BLENDER_USER_SCRIPTS", "BLENDER_USER_CONFIG"):
                env.pop(key, None)
            options = {"start_new_session": True} if os.name != "nt" else {
                "creationflags": subprocess.CREATE_NEW_PROCESS_GROUP |
                    (subprocess.CREATE_BREAKAWAY_FROM_JOB if env.get("RUOJING_GUI_BREAKAWAY") == "1" else 0)}
            # No shell, no background flag, no saved preferences or existing .blend files.
            with self._log.open("ab") as log:
                self._child = subprocess.Popen(
                    [exe, "--factory-startup", "--disable-autoexec", "--python", str(ordinary_path(BOOTSTRAP)), "--", config],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                    env=env, cwd=run_dir, **options)
            self._port = port
        except OSError as error:
            raise BlenderRTError(f"无法启动 Blender：{error}。请检查可执行文件路径和桌面会话权限") from None

    def _boot_status(self) -> dict:
        try:
            value = json.loads(self._status.read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}
