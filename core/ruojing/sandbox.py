"""Launch backend-owned processes and keep their OS resources tied to their owner."""

import asyncio
import logging
import os
import signal
import subprocess
import sys
from hashlib import sha256
from threading import Lock

WINDOWS = sys.platform == "win32"
_log = logging.getLogger(__name__)
_profiles_lock = Lock()

if WINDOWS:
    from . import _windows_sandbox as win


def _low_environment(scope, env, root):
    from .config import home

    profile = (root or home()).resolve() / "process-sandbox" / sha256(scope.encode()).hexdigest()[:32]
    with _profiles_lock:
        profile.parent.mkdir(exist_ok=True)
        win.make_low_directory(profile)

    # Windows and cross-platform CLIs consult different variables for their home and caches.
    path = str(profile)
    env = {name.upper(): value for name, value in (os.environ if env is None else env).items()}
    env.update(dict.fromkeys(("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP"), path))
    env.update(HOMEDRIVE=profile.drive, HOMEPATH=path[len(profile.drive):], NPM_CONFIG_CACHE=str(profile / "npm"),
               UV_CACHE_DIR=str(profile / "uv"), MCP_REMOTE_CONFIG_DIR=str(profile / ".mcp-auth"))
    return env


async def start_process(*args, shell=False, restricted=None, sandbox_root=None, detach=False,
                        keep_descendants=False, **options):
    """Use the same stream API as asyncio, with a Windows job before the first child instruction."""
    if WINDOWS and not detach:
        if restricted and os.environ.get("RUOJING_PROCESS_SANDBOX") != "job":
            try:
                env = _low_environment(restricted, options.get("env"), sandbox_root)
                return await win.start(args, shell=shell, low_integrity=True, keep_descendants=keep_descendants,
                                       **{**options, "env": env})
            except win.LowIntegrityUnavailable as error:
                _log.warning("低完整性子进程不可用（%s），本次使用 Windows Job Object", error)
        return await win.start(args, shell=shell, keep_descendants=keep_descendants, **options)
    spawn = asyncio.create_subprocess_shell if shell else asyncio.create_subprocess_exec
    return await spawn(*args, **options)


def popen(args, **options):
    """Synchronous entry point for managed local processes."""
    if WINDOWS:
        return win.popen(args, **options)
    return subprocess.Popen(args, **options)


def _owned_job(process):
    if WINDOWS:
        if isinstance(process, asyncio.subprocess.Process):
            return process._transport.get_extra_info("ruojing_job")
        if isinstance(process, win._Popen):
            return process._sandbox_job
    return None


def close_job(process):
    """Close the owned job even after the original process handed off or exited."""
    job = _owned_job(process)
    if job is not None:
        job.close()
        return True
    return False


async def stop_job(process):
    job = _owned_job(process)
    if job is not None:
        await job.stop()
        return True
    return False


async def kill_tree(process):
    if await stop_job(process):
        return
    try:
        if WINDOWS:
            if process.returncode is None:
                from .process_env import child_environment

                subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                               capture_output=True, env=child_environment())
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        pass
