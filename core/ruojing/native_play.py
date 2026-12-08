"""Interactive play of an Unreal Windows package on the creator's machine."""
import platform
import subprocess
import threading
from pathlib import Path

from .preview import ordinary_file
from .process_env import child_environment
from .runtime.rollout import RunLease
from .sandbox import popen


def _packaged_game(root: Path) -> Path:
    projects = list(root.glob("*.uproject"))
    if len(projects) != 1:
        raise ValueError("工程根目录须有一个 .uproject 文件才能识别 Windows 游戏包")
    name = ordinary_file(root, projects[0].name).stem
    # UAT can append a platform directory below its archive destination.
    for archive in ("Build/Windows", "Build/Windows/Windows"):
        package = f"{archive}/{name}"
        for binary in (f"{name}.exe", f"{name}-Win64-Shipping.exe"):
            try:
                executable = ordinary_file(root, f"{package}/Binaries/Win64/{binary}")
            except ValueError:
                continue
            # The playable target is the staged game with cooked content. The
            # source tree also contains a Binaries/Win64 folder after compiling.
            for pak in (root / package / "Content/Paks").glob("*.pak"):
                try:
                    ordinary_file(root, pak.relative_to(root).as_posix())
                except ValueError:
                    continue
                return executable
    raise ValueError("尚未找到完整的 Windows 游戏包，请先导出 Windows 版本")


class NativePlay:
    def __init__(self, storage):
        self.storage = storage
        self.processes: dict[str, subprocess.Popen] = {}
        self.lock = threading.Lock()

    def _target(self, project: dict) -> Path:
        if project["engine"] != "unreal":
            raise ValueError("此本机试玩入口适用于 Unreal Engine 工程")
        if platform.system() != "Windows":
            raise ValueError("请在运行若境的 Windows 电脑上启动此游戏包")
        return _packaged_game(self.storage.game_dir(project["id"]))

    def status(self, project: dict) -> dict:
        try:
            self._target(project)
        except (ValueError, OSError) as error:
            return {"available": False, "reason": str(error)}
        return {"available": True, "reason": ""}

    def launch(self, project: dict) -> dict:
        pid = project["id"]
        with self.lock:
            self.processes = {key: process for key, process in self.processes.items() if process.poll() is None}
            if pid in self.processes:
                return {"ok": True, "already_running": True, "pid": self.processes[pid].pid}
            lease = RunLease(self.storage.project_dir(pid) / "runtime" / "project")
            try:
                executable = self._target(project)
                process = popen([str(executable)], cwd=executable.parent, env=child_environment(),
                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                self.processes[pid] = process
            finally:
                lease.close()
        return {"ok": True, "already_running": False, "pid": process.pid}
