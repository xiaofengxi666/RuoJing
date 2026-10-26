"""Opt-in check of a downloaded EXE's normal interactive window, without Rust on PATH.

python core/scripts/verify_aot_windows.py path/to/game.exe evidence-directory
Only captures the window owned by the child process. No desktop-wide screenshots.
"""
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from PIL import Image


def verify(executable: Path, output: Path) -> dict:
    if sys.platform != "win32":
        raise RuntimeError("Windows x64 is required")
    output.mkdir(parents=True, exist_ok=True)
    user = ct.WinDLL("user32", use_last_error=True)
    gdi = ct.WinDLL("gdi32", use_last_error=True)
    callback_type = ct.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    signatures = [
        (user.EnumWindows, [callback_type, wt.LPARAM], wt.BOOL),
        (user.GetWindowThreadProcessId, [wt.HWND, ct.POINTER(wt.DWORD)], wt.DWORD),
        (user.IsWindowVisible, [wt.HWND], wt.BOOL),
        (user.GetClientRect, [wt.HWND, ct.POINTER(wt.RECT)], wt.BOOL),
        (user.GetDC, [wt.HWND], wt.HDC), (user.ReleaseDC, [wt.HWND, wt.HDC], ct.c_int),
        (user.PrintWindow, [wt.HWND, wt.HDC, wt.UINT], wt.BOOL),
        (user.SendMessageW, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM], wt.LPARAM),
        (user.PostMessageW, [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM], wt.BOOL),
        (user.SetWindowPos, [wt.HWND, wt.HWND, ct.c_int, ct.c_int, ct.c_int, ct.c_int, wt.UINT], wt.BOOL),
        (gdi.CreateCompatibleDC, [wt.HDC], wt.HDC),
        (gdi.CreateDIBSection, [wt.HDC, ct.c_void_p, wt.UINT, ct.POINTER(ct.c_void_p), wt.HANDLE, wt.DWORD], wt.HBITMAP),
        (gdi.SelectObject, [wt.HDC, wt.HANDLE], wt.HANDLE),
        (gdi.DeleteObject, [wt.HANDLE], wt.BOOL), (gdi.DeleteDC, [wt.HDC], wt.BOOL),
    ]
    for function, args, result in signatures:
        function.argtypes, function.restype = args, result
    user.SetProcessDPIAware()

    class BitmapInfo(ct.Structure):
        _fields_ = [("size", wt.DWORD), ("width", wt.LONG), ("height", wt.LONG),
                    ("planes", wt.WORD), ("bits", wt.WORD), ("compression", wt.DWORD),
                    ("image_size", wt.DWORD), ("x", wt.LONG), ("y", wt.LONG),
                    ("used", wt.DWORD), ("important", wt.DWORD), ("colors", wt.DWORD)]

    def capture(hwnd, name):
        rect = wt.RECT()
        assert user.GetClientRect(hwnd, ct.byref(rect))
        width, height = rect.right, rect.bottom
        assert 0 < width < 4096 and 0 < height < 4096
        dc = user.GetDC(hwnd)
        memory = gdi.CreateCompatibleDC(dc)
        info = BitmapInfo(40, width, -height, 1, 32)
        pixels = ct.c_void_p()
        bitmap = gdi.CreateDIBSection(memory, ct.byref(info), 0, ct.byref(pixels), None, 0)
        assert dc and memory and bitmap and pixels.value
        old = gdi.SelectObject(memory, bitmap)
        try:
            assert user.PrintWindow(hwnd, memory, 1), "PrintWindow failed"
            gdi.GdiFlush()
            picture = Image.frombytes("RGB", (width, height), ct.string_at(pixels, width * height * 4), "raw", "BGRX")
            picture.save(output / name)
            points = [(x, y) for y in range(height) for x in range(width) if picture.getpixel((x, y)) == (98, 214, 255)]
            assert points, "player was not drawn"
            center = (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
            return picture, center
        finally:
            gdi.SelectObject(memory, old)
            gdi.DeleteObject(bitmap)
            gdi.DeleteDC(memory)
            user.ReleaseDC(hwnd, dc)

    env = {**os.environ, "PATH": str(Path(os.environ["SystemRoot"]) / "System32")}
    for name in list(env):
        if name.startswith(("RUOJING_", "CARGO_", "RUST")):
            env.pop(name)
    process = subprocess.Popen([str(executable.resolve())], cwd=output, env=env,
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    hwnd = None
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            handles = []

            @callback_type
            def collect(window, _):
                owner = wt.DWORD()
                user.GetWindowThreadProcessId(window, ct.byref(owner))
                if owner.value == process.pid and user.IsWindowVisible(window):
                    handles.append(window)
                return True

            user.EnumWindows(collect, 0)
            if handles:
                hwnd = handles[0]
                break
            if process.poll() is not None:
                raise AssertionError(process.stdout.read().decode("utf-8", "replace"))
            time.sleep(0.05)
        assert hwnd, "normal launch did not create a visible window"

        def key(code, down=True, repeat=False):
            user.SendMessageW(hwnd, 0x100 if down else 0x101, code, (1 << 30) if repeat else 0)

        key(0x52); key(0x52, False)
        initial, before = capture(hwnd, "windows-start.png")
        key(0x27)
        time.sleep(0.4)
        key(0x27, False)
        moved, after = capture(hwnd, "windows-moved.png")
        assert after[0] > before[0] + 40, (before, after)
        assert initial.crop((0, 0, 150, 48)).tobytes() != moved.crop((0, 0, 150, 48)).tobytes(), "score HUD did not change"
        time.sleep(0.15)
        _, released = capture(hwnd, "windows-released.png")
        assert abs(released[0] - after[0]) < 2, "movement continued after key release"
        key(0x50); key(0x50, False)
        paused, _ = capture(hwnd, "windows-paused.png")
        assert paused.crop((0, 0, 640, 48)).tobytes() != moved.crop((0, 0, 640, 48)).tobytes()
        key(0x52); key(0x52, False)
        restarted, reset = capture(hwnd, "windows-restarted.png")
        assert abs(reset[0] - before[0]) < 2 and abs(reset[1] - before[1]) < 2
        assert restarted.crop((0, 0, 150, 48)).tobytes() == initial.crop((0, 0, 150, 48)).tobytes()
        user.SetWindowPos(hwnd, None, 0, 0, 960, 600, 0x16)  # preserve position/z-order/focus
        time.sleep(0.1)
        resized, _ = capture(hwnd, "windows-resized.png")
        assert resized.size != initial.size
        key(0x27)
        user.SendMessageW(hwnd, 0x0008, 0, 0)  # focus loss releases all held actions
        _, blur_before = capture(hwnd, "windows-blurred.png")
        time.sleep(0.2)
        _, blur_after = capture(hwnd, "windows-blurred-stable.png")
        assert blur_before == blur_after
        user.PostMessageW(hwnd, 0x0010, 0, 0)
        assert process.wait(timeout=10) == 0
        result = {"normal_launch": True, "standalone_path": env["PATH"], "before": before, "after": after,
                  "reset": reset, "resized": resized.size,
                  "checks": ["window", "input", "collection_hud", "key_release", "pause_hud", "restart", "resize", "blur", "close"]}
        (output / "windows-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), "utf-8")
        return result
    finally:
        if process.poll() is None:
            if hwnd:
                user.PostMessageW(hwnd, 0x0010, 0, 0)
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)


if __name__ == "__main__":
    print(json.dumps(verify(Path(sys.argv[1]), Path(sys.argv[2])), ensure_ascii=False))
